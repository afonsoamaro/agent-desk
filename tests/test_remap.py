import io
import logging
from collections.abc import Sequence
from pathlib import Path

import pytest

from agent_desk import remap
from agent_desk.cli import main
from agent_desk.core.devices import DeviceInfo
from agent_desk.inputs.ch57x.driver import Access
from agent_desk.inputs.ch57x.listen import PadListener
from agent_desk.inputs.ch57x.maps import AGENT_DESK, FACTORY, MapName, PadMap, render_yaml
from agent_desk.inputs.ch57x.tool import CompletedRun, Notify, Tool
from agent_desk.inputs.ch57x.usages import CONSUMER_PAGE, KEYBOARD_PAGE
from agent_desk.remap import RemapDeps, RemapOutcome, exit_code, remap_pad
from tests.ch57x_helpers import PAD, TWIN, FakeBackend
from tests.console_helpers import ScriptedConsole

LOC = "en"
OK = CompletedRun(0, b"done\n", b"")
VERSION = CompletedRun(0, b"ch57x-keyboard-tool 1.7.0\n", b"")
ASK_MARKERS = {"«remap.verify.press»", "«remap.verify.turn»"}
FAILED = CompletedRun(1, b"", b"Error: device not found\n")
TOOL_PATH = Path("/opt/bin/ch57x-keyboard-tool")
SHIPPED = "/pkg/keymaps/{name}.yaml"

type Plan = list[list[tuple[int, int]]]


def plan_for(pad_map: PadMap) -> Plan:
    """One press of the expected control at each prompt."""
    return [[(page, usage)] for _, page, usage in pad_map.expected()]


class FakeRunner:
    def __init__(
        self,
        *,
        version: CompletedRun = VERSION,
        validate: CompletedRun = OK,
        uploads: Sequence[CompletedRun] = (OK,),
    ) -> None:
        self.version = version
        self.validate = validate
        self.uploads = list(uploads)
        self.calls: list[tuple[list[str], bytes]] = []

    def __call__(
        self,
        argv: Sequence[str],
        stdin: bytes,
        timeout: float,
        /,
        on_interrupt: Notify | None = None,
    ) -> CompletedRun:
        self.calls.append((list(argv), stdin))
        command = argv[-1]
        if command == "--version":
            return self.version
        if command == "validate":
            return self.validate
        assert command == "upload"
        return self.uploads.pop(0) if len(self.uploads) > 1 else self.uploads[0]

    def subcommands(self) -> list[str]:
        return [argv[-1] for argv, _ in self.calls]

    def uploaded(self) -> list[str]:
        return [stdin.decode() for argv, stdin in self.calls if argv[-1] == "upload"]


class Rig:
    def __init__(
        self,
        *,
        pads: tuple[DeviceInfo, ...] = (PAD,),
        seen: tuple[DeviceInfo, ...] | None = None,
        daemon: bool = False,
        access: Access = Access.GRANTED,
        tool: bool = True,
        unsafe: bool = False,
        runner: FakeRunner | None = None,
        plan: Plan | None = None,
    ) -> None:
        self.pads = pads
        self.backend = FakeBackend(pads if seen is None else seen)
        self.daemon = daemon
        self.access = access
        self.tool = tool
        self.unsafe = unsafe
        self.runner = runner or FakeRunner()
        self.plan = list(plan) if plan is not None else plan_for(AGENT_DESK)
        self.listeners = 0
        self._ts = 100.0

    def _listener(self) -> PadListener:
        self.listeners += 1
        return PadListener(self.backend)

    def deps(self) -> RemapDeps:
        return RemapDeps(
            tool=Tool(TOOL_PATH, self.runner) if self.tool else None,
            tool_unsafe=self.unsafe,
            pads=lambda: list(self.pads),
            listener=self._listener,
            access=lambda: self.access,
            daemon_running=lambda: self.daemon,
            app="Terminal",
            keymap_file=lambda name: SHIPPED.format(name=name),
        )

    def on_say(self, text: str) -> None:
        # "Press <control>..." or "Turn ...", or their markers when the catalog is replaced
        asks = text.startswith(("Press ", "Turn ")) or text in ASK_MARKERS
        if asks and self.plan:
            for page, usage in self.plan.pop(0):
                self._ts += 1.0
                self.backend.press(page, usage, self._ts)

    def console(self, *answers: bool | None, interactive: bool = True) -> ScriptedConsole:
        return ScriptedConsole(list(answers), interactive=interactive, on_say=self.on_say)

    def run(
        self, target: MapName = "agent-desk", *answers: bool | None, dry_run: bool = False
    ) -> tuple[RemapOutcome, ScriptedConsole]:
        console = self.console(*answers)
        return remap_pad(target, console, self.deps(), LOC, dry_run=dry_run), console


@pytest.fixture(autouse=True)
def _fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(remap, "VERIFY_TIMEOUT", 0.5)
    monkeypatch.setattr(remap, "ATTACH_WAIT", 0.2)


# --- the gates, each paired with the same rig one condition away -------------------------


GATES: list[tuple[str, dict[str, object], RemapOutcome, str]] = [
    ("daemon", {"daemon": True}, RemapOutcome.DAEMON_RUNNING, "agent-desk is running"),
    (
        "tool missing",
        {"tool": False},
        RemapOutcome.TOOL_MISSING,
        "kriomant/ch57x-keyboard-tool/releases",
    ),
    ("tool unsafe", {"unsafe": True}, RemapOutcome.TOOL_UNSAFE, "can be changed by other users"),
    (
        "invalid",
        {"runner": FakeRunner(validate=CompletedRun(1, b"", b"missing field"))},
        RemapOutcome.INVALID,
        "The tool refused the map",
    ),
    ("no permission", {"access": Access.DENIED}, RemapOutcome.NO_PERMISSION, "Input Monitoring"),
    ("permission unknown", {"access": Access.UNKNOWN}, RemapOutcome.NO_PERMISSION, "Terminal"),
    ("no pad", {"pads": ()}, RemapOutcome.NO_PAD, "No pad found"),
    ("two pads", {"pads": (PAD, TWIN)}, RemapOutcome.SEVERAL_PADS, "2 pads are connected"),
]


@pytest.mark.parametrize(
    ("name", "condition", "outcome", "message"), GATES, ids=[g[0] for g in GATES]
)
def test_each_gate_refuses_before_writing_and_its_twin_writes(
    name: str, condition: dict[str, object], outcome: RemapOutcome, message: str
) -> None:
    refused = Rig(**condition)  # type: ignore[arg-type]
    got, console = refused.run("agent-desk", True, False)
    assert got is outcome
    assert message in console.text
    assert refused.runner.uploaded() == []
    assert console.questions == []  # refused before asking anything

    twin = Rig()
    got, _ = twin.run("agent-desk", True, False)
    assert got is RemapOutcome.VERIFIED
    assert twin.runner.uploaded() == [render_yaml(AGENT_DESK)]


def test_the_gates_run_in_order_daemon_first() -> None:
    rig = Rig(daemon=True, tool=False, access=Access.DENIED, pads=())
    assert rig.run()[0] is RemapOutcome.DAEMON_RUNNING
    rig = Rig(tool=False, access=Access.DENIED, pads=())
    assert rig.run()[0] is RemapOutcome.TOOL_MISSING
    rig = Rig(access=Access.DENIED, pads=())
    assert rig.run()[0] is RemapOutcome.NO_PERMISSION


def test_validate_runs_before_any_upload_and_on_the_same_yaml() -> None:
    rig = Rig()
    rig.run("agent-desk", True, False)
    assert rig.runner.subcommands() == ["--version", "validate", "upload"]
    validated = [s.decode() for a, s in rig.runner.calls if a[-1] == "validate"]
    assert validated == rig.runner.uploaded() == [render_yaml(AGENT_DESK)]


def test_the_invalid_output_is_shown_escaped_and_capped() -> None:
    hostile = ("\x1b[31mred‮evil\r\n" + "x" * 10_000 + "\n") * 30
    rig = Rig(runner=FakeRunner(validate=CompletedRun(1, hostile.encode(), b"")))
    got, console = rig.run()
    assert got is RemapOutcome.INVALID
    shown = console.lines[console.lines.index("The tool refused the map:") + 1 :]
    assert 0 < len(shown) <= remap.OUTPUT_LINES
    assert all("\x1b" not in line and "‮" not in line and "\r" not in line for line in shown)
    assert sum(len(line) for line in shown) < remap.OUTPUT_CHARS + 100
    assert "\\x1b[31mred\\u202eevil" in shown[0]


# --- no write without a yes ---------------------------------------------------------------


@pytest.mark.parametrize("answer", [False, None], ids=["no", "empty"])
def test_no_answer_but_yes_writes_nothing(answer: bool | None) -> None:
    rig = Rig()
    got, console = rig.run("agent-desk", answer)
    assert got is RemapOutcome.DECLINED
    assert rig.runner.uploaded() == [] and "Nothing was written." in console.lines


def test_the_end_of_input_writes_nothing() -> None:
    rig = Rig()
    got, _ = rig.run("agent-desk")  # no answers left: the default, which is No
    assert got is RemapOutcome.DECLINED and rig.runner.uploaded() == []


def test_without_a_terminal_nothing_is_written_and_nothing_is_asked() -> None:
    rig = Rig()
    console = rig.console(True, interactive=False)
    got = remap_pad("agent-desk", console, rig.deps(), LOC)
    assert got is RemapOutcome.NO_TERMINAL
    assert rig.runner.uploaded() == [] and console.questions == []
    assert "needs a terminal" in console.text


def test_a_yes_writes_the_chosen_map_once() -> None:
    rig = Rig(plan=plan_for(FACTORY))
    got, _ = rig.run("factory", True)
    assert got is RemapOutcome.VERIFIED
    assert rig.runner.uploaded() == [render_yaml(FACTORY)]


def test_the_table_shows_what_will_be_written_before_the_question() -> None:
    _, console = Rig().run("agent-desk", False)
    question = console.lines.index("Write this map to the pad now?")
    before = console.lines[:question]
    assert "This will be written to the pad (agent-desk map):" in before
    for row in ("  key 1: F13", "  key 2: F19", "  key 3: F20", "  knob left: F16"):
        assert row in before
    assert "  knob right: F17" in before and "  knob press: F18" in before
    assert any("cannot be read back" in line for line in before)
    assert not any("factory map every key" in line for line in before)


def test_the_factory_table_says_media_and_warns() -> None:
    _, console = Rig().run("factory", False)
    assert "  key 2: play (media)" in console.lines
    assert "With the factory map every key also controls media on this Mac." in console.lines


# --- dry run ------------------------------------------------------------------------------


def test_a_dry_run_validates_and_never_uploads_even_with_a_yes() -> None:
    rig = Rig(pads=(), access=Access.DENIED)  # needs no pad and no permission
    got, console = rig.run("agent-desk", True, dry_run=True)
    assert got is RemapOutcome.DRY_RUN_OK
    assert rig.runner.subcommands() == ["--version", "validate"]
    assert console.questions == []
    assert "  key 1: F13" in console.lines
    assert console.lines[-1] == "The map is valid. Nothing was written (--dry-run)."


def test_a_dry_run_of_an_invalid_map_is_invalid() -> None:
    rig = Rig(runner=FakeRunner(validate=FAILED))
    assert rig.run(dry_run=True)[0] is RemapOutcome.INVALID


def test_the_twin_of_a_dry_run_uploads() -> None:
    rig = Rig()
    assert rig.run("agent-desk", True, False, dry_run=False)[0] is RemapOutcome.VERIFIED
    assert len(rig.runner.uploaded()) == 1


# --- upload -------------------------------------------------------------------------------


def test_a_failed_write_is_retried_once_when_asked_and_then_checked() -> None:
    rig = Rig(runner=FakeRunner(uploads=[FAILED, OK]))
    got, console = rig.run("agent-desk", True, True, False)
    assert got is RemapOutcome.VERIFIED
    assert len(rig.runner.uploaded()) == 2
    assert any("part of the old map" in line for line in console.lines)
    assert "Try writing again?" in console.questions


def test_two_failed_writes_print_the_manual_command() -> None:
    rig = Rig(runner=FakeRunner(uploads=[FAILED, FAILED]))
    got, console = rig.run("agent-desk", True, True)
    assert got is RemapOutcome.UPLOAD_FAILED
    assert len(rig.runner.uploaded()) == 2
    assert console.lines[-1].endswith("upload /pkg/keymaps/agent-desk.yaml")
    assert rig.listeners == 0


def test_a_declined_retry_writes_once_and_prints_the_manual_command() -> None:
    rig = Rig(runner=FakeRunner(uploads=[FAILED]))
    got, console = rig.run("factory", True, False)
    assert got is RemapOutcome.UPLOAD_FAILED
    assert len(rig.runner.uploaded()) == 1
    assert console.lines[-1].endswith("upload /pkg/keymaps/factory.yaml")


def test_a_write_that_times_out_failed() -> None:
    timed_out = CompletedRun(-1, b"", b"", timed_out=True)
    rig = Rig(runner=FakeRunner(uploads=[timed_out]))
    assert rig.run("agent-desk", True, False)[0] is RemapOutcome.UPLOAD_FAILED


def test_a_ctrl_c_during_the_write_skips_the_check() -> None:
    rig = Rig(runner=FakeRunner(uploads=[CompletedRun(0, b"", b"", interrupted=True)]))
    got, console = rig.run("agent-desk", True)
    assert got is RemapOutcome.WRITTEN_UNVERIFIED
    assert rig.listeners == 0
    assert "Run agent-desk remap again to check it" in console.lines[-1]


def test_a_failed_write_interrupted_by_ctrl_c_is_not_retried() -> None:
    interrupted = CompletedRun(1, b"", b"", interrupted=True)
    rig = Rig(runner=FakeRunner(uploads=[interrupted, OK]))
    got, console = rig.run("agent-desk", True, True)
    assert got is RemapOutcome.UPLOAD_FAILED
    assert len(rig.runner.uploaded()) == 1 and "Try writing again?" not in console.questions


@pytest.mark.parametrize(
    ("runner", "answers", "noted"),
    [
        (FakeRunner(), (True, False), True),
        (FakeRunner(uploads=[CompletedRun(0, b"", b"", interrupted=True)]), (True,), True),
        (FakeRunner(uploads=[FAILED]), (True, False), False),
        (FakeRunner(), (False,), False),
    ],
    ids=["verified", "unverified", "failed", "declined"],
)
def test_the_led_note_follows_every_successful_write(
    runner: FakeRunner, answers: tuple[bool, ...], noted: bool
) -> None:
    _, console = Rig(runner=runner).run("agent-desk", *answers)
    assert any("toggles the pad's lights" in line for line in console.lines) is noted


# --- version --------------------------------------------------------------------------------


def test_another_version_warns_and_carries_on() -> None:
    rig = Rig(runner=FakeRunner(version=CompletedRun(0, b"ch57x-keyboard-tool 1.8.0\n", b"")))
    got, console = rig.run("agent-desk", True, False)
    assert got is RemapOutcome.VERIFIED
    assert any("1.8.0 has not been tested" in line for line in console.lines)


def test_a_tool_without_a_version_says_nothing_about_it() -> None:
    rig = Rig(runner=FakeRunner(version=CompletedRun(2, b"", b"unknown flag")))
    _, console = rig.run("agent-desk", True, False)
    assert not any("has not been tested" in line for line in console.lines)


# --- the check ----------------------------------------------------------------------------


def test_six_presses_verify_and_the_leak_question_follows() -> None:
    rig = Rig()
    got, console = rig.run("agent-desk", True, False)
    assert got is RemapOutcome.VERIFIED
    assert "All six controls arrive." in console.lines
    assert console.questions[-1].startswith("Did anything happen on the Mac")
    assert "still reach the app in focus" in console.lines[-1]
    assert rig.listeners == 1 and rig.backend.stopped == 1


def test_a_yes_to_the_leak_question_is_leaks() -> None:
    got, console = Rig().run("agent-desk", True, True)
    assert got is RemapOutcome.LEAKS
    assert "F13 and F16 to F20" in console.lines[-1]


def test_the_factory_map_is_checked_on_the_consumer_page_without_the_leak_question() -> None:
    rig = Rig(plan=plan_for(FACTORY))
    got, console = rig.run("factory", True)
    assert got is RemapOutcome.VERIFIED
    assert console.questions == ["Write this map to the pad now?"]


def test_a_control_still_on_the_factory_page_says_the_write_did_not_take() -> None:
    plan = plan_for(AGENT_DESK)
    plan[1] = [(CONSUMER_PAGE, 0xCD)]  # key 2 still sends play
    rig = Rig(plan=plan)
    got, console = rig.run("agent-desk", True)
    assert got is RemapOutcome.WRITTEN_UNVERIFIED
    assert "That control still sends the media key: the write did not take." in console.text


def test_a_held_key_repeating_while_the_next_control_is_asked_is_ignored() -> None:
    plan = plan_for(AGENT_DESK)
    plan[1] = [(KEYBOARD_PAGE, 0x68), (KEYBOARD_PAGE, 0x68), (KEYBOARD_PAGE, 0x6E)]
    got, _ = Rig(plan=plan).run("agent-desk", True, False)
    assert got is RemapOutcome.VERIFIED


def test_the_wrong_control_is_a_mismatch_naming_both() -> None:
    plan = plan_for(AGENT_DESK)
    plan[1] = [(KEYBOARD_PAGE, 0x6F)]  # key 3 where key 2 was asked
    got, console = Rig(plan=plan).run("agent-desk", True)
    assert got is RemapOutcome.WRITTEN_UNVERIFIED
    assert "Expected key 2, received key 3." in console.lines


def test_an_unknown_key_is_a_mismatch() -> None:
    plan = plan_for(AGENT_DESK)
    plan[0] = [(KEYBOARD_PAGE, 0x04)]
    _, console = Rig(plan=plan).run("agent-desk", True)
    assert "Expected key 1, received another key." in console.lines


def test_nothing_pressed_is_a_timeout_and_unverified() -> None:
    rig = Rig(plan=[])
    got, console = rig.run("agent-desk", True)
    assert got is RemapOutcome.WRITTEN_UNVERIFIED
    assert "key 1 did not arrive in time." in console.lines


def test_a_pad_that_does_not_come_back_after_the_write_is_unverified() -> None:
    rig = Rig(seen=())
    got, console = rig.run("agent-desk", True)
    assert got is RemapOutcome.WRITTEN_UNVERIFIED
    assert not any(line.startswith(("Press ", "Turn ")) for line in console.lines)


def test_the_keys_are_pressed_and_the_knob_is_turned() -> None:
    _, console = Rig().run("agent-desk", True, False)
    asks = [line for line in console.lines if line.startswith(("Press ", "Turn "))]
    assert asks == [
        "Press key 1...",
        "Press key 2...",
        "Press key 3...",
        "Turn the knob left...",
        "Turn the knob right...",
        "Press knob press...",
    ]


def test_typing_is_hidden_while_the_controls_are_pressed_and_only_then() -> None:
    rig = Rig()
    hidden_when_asked: list[bool] = []
    console = ScriptedConsole([True, False])

    def on_say(text: str) -> None:
        if text.startswith(("Press ", "Turn ")):
            hidden_when_asked.append(console.hidden)
        rig.on_say(text)

    console._on_say = on_say
    assert remap_pad("agent-desk", console, rig.deps(), LOC) is RemapOutcome.VERIFIED
    assert hidden_when_asked == [True] * 6
    assert console.hid_typing == 1 and console.hidden is False


def test_a_ctrl_c_during_the_check_is_unverified_and_closes_the_listener() -> None:
    rig = Rig()

    def interrupt(text: str) -> None:
        if text.startswith("Press "):
            raise KeyboardInterrupt

    console = ScriptedConsole([True], on_say=interrupt)
    got = remap_pad("agent-desk", console, rig.deps(), LOC)
    assert got is RemapOutcome.WRITTEN_UNVERIFIED
    assert rig.backend.stopped == 1
    assert console.hidden is False  # the echo comes back after a Ctrl+C


# --- exit codes, logs, catalog --------------------------------------------------------------


@pytest.mark.parametrize("outcome", list(RemapOutcome))
def test_only_verified_and_a_valid_dry_run_exit_zero(outcome: RemapOutcome) -> None:
    ok = {RemapOutcome.VERIFIED, RemapOutcome.DRY_RUN_OK}
    assert exit_code(outcome) == (0 if outcome in ok else 1)


def test_the_log_has_only_fixed_texts(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="agent_desk.remap")
    Rig(runner=FakeRunner(uploads=[FAILED, OK])).run("agent-desk", True, True, False)
    Rig(plan=[]).run("agent-desk", True)
    messages = {r.getMessage() for r in caplog.records if r.name == "agent_desk.remap"}
    assert messages == {
        "pad remap uploaded",
        "pad remap upload failed",
        "pad remap verified",
        "pad remap not verified",
    }


def test_every_line_the_flow_says_comes_from_the_catalog(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(remap, "t", lambda key, loc=None, **params: f"«{key}»")
    for target, answers in (("agent-desk", (True, False)), ("factory", (True,))):
        pad_map = AGENT_DESK if target == "agent-desk" else FACTORY
        rig = Rig(plan=plan_for(pad_map), runner=FakeRunner(uploads=[FAILED, OK]))
        _, console = rig.run(target, True, *answers)  # type: ignore[arg-type]
        tool_output = {"  Error: device not found"}
        for line in console.lines:
            assert (line.startswith("«") and line.endswith("»")) or line in tool_output, line


def test_default_deps_find_the_tool_and_judge_it(tmp_path: Path) -> None:
    folder = tmp_path / "bin"
    folder.mkdir(mode=0o755)
    exe = folder / "ch57x-keyboard-tool"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    deps = remap.default_deps({"PATH": str(folder)})
    assert deps.tool is not None and deps.tool.path == exe and deps.tool_unsafe is False
    exe.chmod(0o777)
    assert remap.default_deps({"PATH": str(folder)}).tool_unsafe is True
    assert remap.default_deps({}).tool is None
    shipped = Path(deps.keymap_file("agent-desk"))
    assert shipped.read_text(encoding="utf-8") == render_yaml(AGENT_DESK)


# --- the CLI ------------------------------------------------------------------------------


def _cli(monkeypatch: pytest.MonkeyPatch, rig: Rig, stdin: str) -> None:
    monkeypatch.setattr(remap, "default_deps", lambda env: rig.deps())
    monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
    monkeypatch.setenv("AGENT_DESK_LOCALE", "en")


def test_the_cli_dry_run_exits_zero_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    rig = Rig()
    _cli(monkeypatch, rig, "y\n")
    assert main(["remap", "--dry-run"]) == 0
    assert rig.runner.uploaded() == []
    assert "Nothing was written (--dry-run)" in capsys.readouterr().out


def test_the_cli_factory_dry_run_shows_the_factory_table(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _cli(monkeypatch, Rig(), "")
    assert main(["remap", "--factory", "--dry-run"]) == 0
    assert "(factory map)" in capsys.readouterr().out


def test_the_cli_without_a_terminal_exits_one_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    rig = Rig()
    _cli(monkeypatch, rig, "y\n")  # a StringIO is not a terminal
    assert main(["remap"]) == 1
    assert rig.runner.uploaded() == []
    assert "needs a terminal" in capsys.readouterr().out


def test_a_ctrl_c_at_a_question_exits_130(monkeypatch: pytest.MonkeyPatch) -> None:
    def interrupted(*args: object, **kwargs: object) -> RemapOutcome:
        raise KeyboardInterrupt

    _cli(monkeypatch, Rig(), "")
    monkeypatch.setattr(remap, "remap_pad", interrupted)
    assert main(["remap"]) == 130
