"""Blocking the pad's keys: what is sent to `hidutil`, in which order, and how it fails."""

import json
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from agent_desk.core.devices import Identity
from agent_desk.executable import UnsafeExecutable
from agent_desk.inputs.ch57x.block import HidutilGuard, is_blocked, mapping_json, matching_json
from agent_desk.inputs.ch57x.tool import CompletedRun, Notify
from tests.ch57x_helpers import PAD, PORT_A, PORT_B, TWIN

# Captured on the pad, macOS 27: `hidutil property --matching ... --get UserKeyMapping`.
FIXTURES = Path(__file__).parent / "fixtures" / "hidutil"
BLOCKED = (FIXTURES / "get-blocked.txt").read_text()
CLEARED = (FIXTURES / "get-cleared.txt").read_text()

OK = CompletedRun(0, BLOCKED.encode(), b"")
FAILED = CompletedRun(1, b"", b"no")
WARNING = "could not block the pad's keys"


class Hidutil:
    """A fake `hidutil`. `calls` reads as "set A", "get A", "clear A", by the pad's port."""

    def __init__(self, *results: CompletedRun) -> None:
        self.argvs: list[list[str]] = []
        self.calls: list[str] = []
        self.hold: threading.Event | None = None
        self._results = list(results) or [OK]

    def __call__(
        self,
        argv: Sequence[str],
        stdin: bytes,
        timeout: float,
        /,
        on_interrupt: Notify | None = None,
    ) -> CompletedRun:
        assert stdin == b"" and timeout > 0
        self.argvs.append(list(argv))
        port = {PORT_A: "A", PORT_B: "B"}[json.loads(argv[3])["LocationID"]]
        action = "get" if argv[4] == "--get" else "set"
        self.calls.append(f"{'clear' if argv[-1] == mapping_json(False) else action} {port}")
        if self.hold is not None:
            self.hold.wait(10)
        return self._results.pop(0) if len(self._results) > 1 else self._results[0]


def _trusted(_path: Path) -> None:
    return None


def _guard(hidutil: Hidutil, retries: tuple[float, ...] = ()) -> HidutilGuard:
    return HidutilGuard(hidutil, _trusted, retries)


def _until(done: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 10
    while not done():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.005)


# --- what is sent -----------------------------------------------------------------------------


def test_the_device_is_matched_by_everything_known_about_it() -> None:
    assert matching_json(PAD.identity) == (
        f'{{"VendorID":4489,"ProductID":34960,"LocationID":{PORT_A}}}'
    )
    assert matching_json(Identity(0x1189, 0x8890)) == '{"VendorID":4489,"ProductID":34960}'
    quoted = json.loads(matching_json(Identity(0x1189, 0x8890, serial='a"},{')))
    assert quoted["SerialNumber"] == 'a"},{'


def test_the_six_keys_become_no_key() -> None:
    pairs = json.loads(mapping_json(True))["UserKeyMapping"]
    assert {p["HIDKeyboardModifierMappingSrc"] for p in pairs} == {
        0x700000000 | usage for usage in (0x68, 0x6B, 0x6C, 0x6D, 0x6E, 0x6F)
    }
    assert {p["HIDKeyboardModifierMappingDst"] for p in pairs} == {0x700000000}
    assert mapping_json(False) == '{"UserKeyMapping":[]}'


def test_every_call_is_the_system_hidutil_on_that_one_pad() -> None:
    hidutil = Hidutil()
    guard = _guard(hidutil)
    guard.block(PAD.identity)
    guard.close()
    prefix = ["/usr/bin/hidutil", "property", "--matching", matching_json(PAD.identity)]
    assert hidutil.argvs == [
        [*prefix, "--set", mapping_json(True)],
        [*prefix, "--get", "UserKeyMapping"],
        [*prefix, "--set", mapping_json(False)],
    ]


# --- reading it back --------------------------------------------------------------------------


def test_the_pads_own_answers_are_told_apart() -> None:
    assert is_blocked(BLOCKED)
    assert not is_blocked(CLEARED)


@pytest.mark.parametrize(
    "output",
    [
        "",  # nothing matched: hidutil still exits 0
        "RegistryID  Key                   Value\n",
        "RegistryID  Key  Value\n100024a87   UserKeyMapping   (null)\n",
        BLOCKED + "100024a99   UserKeyMapping   (null)\n",  # one service of the pad left out
        BLOCKED.replace("30064771183", "30064771184"),  # a key that is not ours
        BLOCKED.replace("Dst = 30064771072", "Dst = 30064771076"),  # mapped to another key
    ],
)
def test_anything_short_of_all_six_keys_everywhere_is_not_blocked(output: str) -> None:
    assert not is_blocked(output)


# --- the order of things ----------------------------------------------------------------------


def test_another_pad_is_blocked_only_after_the_first_is_released() -> None:
    hidutil = Hidutil()
    guard = _guard(hidutil)
    guard.block(PAD.identity)
    guard.block(TWIN.identity)
    guard.close()
    assert hidutil.calls == ["set A", "get A", "clear A", "set B", "get B", "clear B"]


def test_a_released_pad_is_not_released_twice() -> None:
    hidutil = Hidutil()
    guard = _guard(hidutil)
    guard.block(PAD.identity)
    guard.clear()
    guard.close()
    guard.close()
    assert hidutil.calls == ["set A", "get A", "clear A"]


def test_the_block_is_set_again_for_the_services_that_show_up_late() -> None:
    hidutil = Hidutil()
    guard = _guard(hidutil, retries=(0.01, 0.01))
    guard.block(PAD.identity)
    _until(lambda: hidutil.calls == ["set A", "get A"] * 3)
    guard.close()
    assert hidutil.calls[-1] == "clear A"


def test_a_pad_released_meanwhile_is_not_blocked_again() -> None:
    hidutil = Hidutil()
    guard = _guard(hidutil, retries=(30.0,))
    guard.block(PAD.identity)
    guard.clear()
    guard.close()
    assert hidutil.calls == ["set A", "get A", "clear A"]


def test_a_guard_never_used_runs_nothing_and_one_closed_can_block_again() -> None:
    hidutil = Hidutil()
    guard = _guard(hidutil)
    guard.clear()
    guard.close()
    assert hidutil.calls == []
    guard.block(PAD.identity)
    guard.close()
    assert hidutil.calls == ["set A", "get A", "clear A"]


def test_the_caller_never_waits_and_a_stuck_hidutil_does_not_hang_the_stop() -> None:
    hidutil = Hidutil()
    hidutil.hold = threading.Event()
    guard = HidutilGuard(hidutil, _trusted, (), close_timeout=0.05)
    guard.block(PAD.identity)
    _until(lambda: hidutil.calls == ["set A"])
    guard.close()
    assert hidutil.calls == ["set A"]  # still stuck, and we are back
    hidutil.hold.set()
    _until(lambda: hidutil.calls[-1] == "clear A")  # it still cleans up once unstuck


# --- failures ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "result",
    [
        FAILED,
        CompletedRun(-1, BLOCKED.encode(), b"", timed_out=True),
        CompletedRun(0, CLEARED.encode(), b""),
        CompletedRun(0, b"", b""),
    ],
)
def test_a_block_that_did_not_take_is_logged_once(
    result: CompletedRun, caplog: pytest.LogCaptureFixture
) -> None:
    guard = _guard(Hidutil(result))
    guard.block(PAD.identity)
    guard.block(PAD.identity)
    guard.close()
    assert caplog.text.count(WARNING) == 1


def test_a_new_failure_after_a_success_is_logged_again(caplog: pytest.LogCaptureFixture) -> None:
    hidutil = Hidutil(FAILED, OK, OK, FAILED)  # a failed set has no get
    guard = _guard(hidutil)
    for _ in range(3):
        guard.block(PAD.identity)
    guard.close()
    assert hidutil.calls == ["set A", "set A", "get A", "set A", "clear A"]
    assert caplog.text.count(WARNING) == 2


def test_a_failure_that_a_later_try_fixes_is_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    hidutil = Hidutil(FAILED, OK)
    guard = _guard(hidutil, retries=(0.01,))
    guard.block(PAD.identity)
    _until(lambda: hidutil.calls == ["set A", "set A", "get A"])
    guard.close()
    assert WARNING not in caplog.text


def test_a_hidutil_somebody_could_replace_is_never_run(caplog: pytest.LogCaptureFixture) -> None:
    def refuse(path: Path) -> None:
        raise UnsafeExecutable(path, "writable")

    hidutil = Hidutil()
    guard = HidutilGuard(hidutil, refuse, ())
    guard.block(PAD.identity)
    guard.close()
    assert hidutil.calls == []
    assert caplog.text.count(WARNING) == 1


def test_a_surprise_in_the_runner_does_not_end_the_guard(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Broken(Hidutil):
        def __call__(
            self,
            argv: Sequence[str],
            stdin: bytes,
            timeout: float,
            /,
            on_interrupt: Notify | None = None,
        ) -> CompletedRun:
            super().__call__(argv, stdin, timeout)
            raise RuntimeError("secret detail")

    hidutil = Broken()
    guard = _guard(hidutil)
    guard.block(PAD.identity)
    guard.block(PAD.identity)
    guard.close()
    assert hidutil.calls == ["set A", "set A", "clear A"]
    assert "secret detail" not in caplog.text
