import ast
import os
import signal
import stat
import sys
import threading
import time
from collections.abc import Sequence
from pathlib import Path

import pytest

from agent_desk.executable import UnsafeExecutable, check_not_replaceable
from agent_desk.inputs.ch57x.tool import (
    QUICK_TIMEOUT,
    UPLOAD_TIMEOUT,
    CompletedRun,
    Notify,
    Tool,
    find_tool,
    run_process,
)

YAML = "orientation: normal\n"


class FakeRunner:
    def __init__(self, *results: CompletedRun) -> None:
        self.calls: list[tuple[list[str], bytes, float]] = []
        self._results = list(results) or [CompletedRun(0, b"ok\n", b"")]

    def __call__(
        self,
        argv: Sequence[str],
        stdin: bytes,
        timeout: float,
        /,
        on_interrupt: Notify | None = None,
    ) -> CompletedRun:
        self.calls.append((list(argv), stdin, timeout))
        return self._results.pop(0) if len(self._results) > 1 else self._results[0]


def test_validate_sends_the_yaml_on_stdin_with_a_fixed_argv() -> None:
    run = FakeRunner()
    result = Tool(Path("/opt/tool"), run).validate(YAML)
    assert run.calls == [(["/opt/tool", "validate"], YAML.encode(), QUICK_TIMEOUT)]
    assert result.ok and not result.timed_out and result.output == "ok\n"


def test_upload_always_pins_the_vendor_and_product_in_decimal() -> None:
    run = FakeRunner()
    Tool(Path("/opt/tool"), run).upload(YAML)
    argv, stdin, timeout = run.calls[0]
    assert argv == ["/opt/tool", "--vendor-id", "4489", "--product-id", "34960", "upload"]
    assert stdin == YAML.encode() and timeout == UPLOAD_TIMEOUT


def test_a_non_zero_exit_is_not_ok_and_keeps_both_streams() -> None:
    run = FakeRunner(CompletedRun(1, b"out ", b"Error: missing field"))
    result = Tool(Path("/opt/tool"), run).validate(YAML)
    assert not result.ok and not result.timed_out
    assert result.output == "out Error: missing field"


def test_a_timeout_is_reported_and_is_not_ok() -> None:
    run = FakeRunner(CompletedRun(0, b"", b"", timed_out=True))
    result = Tool(Path("/opt/tool"), run).upload(YAML)
    assert not result.ok and result.timed_out


def test_invalid_utf8_from_the_tool_does_not_raise() -> None:
    run = FakeRunner(CompletedRun(1, b"\xff\xfe", b""))
    assert "�" in Tool(Path("/opt/tool"), run).validate(YAML).output


@pytest.mark.parametrize(
    ("result", "version"),
    [
        (CompletedRun(0, b"ch57x-keyboard-tool 1.7.0\n", b""), "1.7.0"),
        (CompletedRun(0, b"ch57x-keyboard-tool 1.8.0", b""), "1.8.0"),
        (CompletedRun(0, b"ch57x-keyboard-tool 1.7.0\nextra\n", b""), None),
        (CompletedRun(0, b"something else 1.7.0\n", b""), None),
        (CompletedRun(2, b"ch57x-keyboard-tool 1.7.0\n", b""), None),
    ],
)
def test_the_version_is_read_only_in_the_exact_form(result: CompletedRun, version: str) -> None:
    run = FakeRunner(result)
    assert Tool(Path("/opt/tool"), run).version() == version
    assert run.calls[0][0] == ["/opt/tool", "--version"]


def test_find_tool_uses_the_path_it_is_given(tmp_path: Path) -> None:
    exe = tmp_path / "ch57x-keyboard-tool"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    assert find_tool({"PATH": str(tmp_path)}) == exe
    assert find_tool({"PATH": str(tmp_path / "elsewhere")}) is None


def test_find_tool_without_a_path_finds_nothing() -> None:
    assert find_tool({}) is None
    assert find_tool({"PATH": ""}) is None


def _script(
    tmp_path: Path, code: int, *, sleep: float = 0.0, wait_for_go: Path | None = None
) -> tuple[Path, Path]:
    """An executable that records its argv, stdin and session id, then exits with `code`.

    With `wait_for_go`, it first writes `record.txt.started`, then waits (10 s at most) for that
    file to exist before it reads its input: the test decides when the write ends.
    """
    record = tmp_path / "record.txt"
    exe = tmp_path / "fake-tool"
    wait = ""
    if wait_for_go is not None:
        wait = (
            f"open({str(record) + '.started'!r}, 'w').close()\n"
            "deadline = time.monotonic() + 10\n"
            f"while not os.path.exists({str(wait_for_go)!r}) and time.monotonic() < deadline:\n"
            "    time.sleep(0.01)\n"
        )
    exe.write_text(
        f"#!{sys.executable}\n"
        "import os, sys, time\n" + wait + f"time.sleep({sleep})\n"
        "data = sys.stdin.read()\n"
        f"open({str(record)!r}, 'w').write(repr((sys.argv[1:], data, os.getsid(0))))\n"
        "print('written')\n"
        f"sys.exit({code})\n"
    )
    exe.chmod(0o755)
    return exe, record


def test_the_production_runner_runs_the_tool_end_to_end(tmp_path: Path) -> None:
    exe, record = _script(tmp_path, 0)
    result = Tool(exe).upload(YAML)
    argv, data, sid = ast.literal_eval(record.read_text())
    assert argv == ["--vendor-id", "4489", "--product-id", "34960", "upload"]
    assert data == YAML
    assert result.ok and result.output == "written\n"
    # its own session: a Ctrl+C sent to the terminal's process group does not reach it
    assert sid != os.getsid(0)


@pytest.mark.skipif(sys.platform == "win32", reason="needs POSIX signals")
def test_a_ctrl_c_during_the_write_lets_the_tool_finish(tmp_path: Path) -> None:
    # Ordered by files, not by time: the Ctrl+C comes once the tool is running, and the tool ends
    # only after the interrupt was handled. A real SIGINT on the main thread, as a terminal sends,
    # wakes the wait the runner is blocked in.
    go = tmp_path / "go"
    exe, record = _script(tmp_path, 0, wait_for_go=go)
    started = Path(f"{record}.started")
    main = threading.main_thread().ident
    assert main is not None
    sent = threading.Event()

    def ctrl_c() -> None:
        deadline = time.monotonic() + 10
        while not started.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        if started.exists():
            sent.set()
            signal.pthread_kill(main, signal.SIGINT)

    told: list[str] = []

    def on_interrupt() -> None:
        told.append("wait")
        go.touch()

    # A process started in the background by a script inherits SIGINT ignored, and then no
    # Ctrl+C arrives at all: the test installs Python's own handler, as a terminal session has.
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    watcher = threading.Thread(target=ctrl_c)
    watcher.start()
    try:
        result = Tool(exe).upload(YAML, on_interrupt=on_interrupt)
    finally:
        watcher.join(15)
        signal.signal(signal.SIGINT, previous)
    assert sent.is_set(), "the tool never started"
    assert told == ["wait"]
    assert result.ok and result.interrupted
    argv, data, _ = ast.literal_eval(record.read_text())  # the tool ran to the end
    assert data == YAML


def test_without_a_ctrl_c_the_result_is_not_interrupted(tmp_path: Path) -> None:
    exe, _ = _script(tmp_path, 0)
    assert not Tool(exe).upload(YAML).interrupted


def test_the_production_runner_reports_the_exit_code(tmp_path: Path) -> None:
    exe, _ = _script(tmp_path, 3)
    assert run_process([str(exe)], b"", 10).returncode == 3


def test_the_production_runner_kills_a_tool_that_hangs(tmp_path: Path) -> None:
    exe, _ = _script(tmp_path, 0, sleep=30)
    done = run_process([str(exe)], b"", 0.5)
    assert done.timed_out and done.returncode == -1


def test_the_production_runner_reports_a_missing_tool(tmp_path: Path) -> None:
    done = run_process([str(tmp_path / "gone")], b"", 1)
    assert done.returncode == -1 and not done.timed_out and done.stderr


def _tool_file(folder: Path, mode: int) -> Path:
    folder.mkdir(mode=0o755, exist_ok=True)
    exe = folder / "ch57x-keyboard-tool"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(mode)
    return exe


def test_a_tool_closed_to_others_is_accepted(tmp_path: Path) -> None:
    check_not_replaceable(_tool_file(tmp_path / "bin", 0o755))


def test_a_group_writable_tool_is_refused(tmp_path: Path) -> None:
    exe = _tool_file(tmp_path / "bin", 0o775)
    exe.chmod(0o775)
    with pytest.raises(UnsafeExecutable) as err:
        check_not_replaceable(exe)
    assert err.value.reason == "writable"


def test_a_tool_in_an_other_writable_folder_is_refused(tmp_path: Path) -> None:
    exe = _tool_file(tmp_path / "bin", 0o755)
    (tmp_path / "bin").chmod(0o757)
    try:
        with pytest.raises(UnsafeExecutable) as err:
            check_not_replaceable(exe)
        assert err.value.reason == "parent_writable"
    finally:
        (tmp_path / "bin").chmod(0o755)


def test_a_tool_owned_by_somebody_else_is_refused(tmp_path: Path) -> None:
    exe = _tool_file(tmp_path / "bin", 0o755)
    assert stat.S_IMODE(exe.stat().st_mode) == 0o755
    with pytest.raises(UnsafeExecutable) as err:
        check_not_replaceable(exe, uid=os.getuid() + 1)
    assert err.value.reason == "owner"
