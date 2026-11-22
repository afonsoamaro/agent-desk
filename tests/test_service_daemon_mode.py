"""`run --service`: the log trim, the capped handler, and the exits launchd must not respawn."""

import io
import logging
import os
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from agent_desk import cli
from agent_desk.daemon.server import Daemon
from agent_desk.daemon.transport import AlreadyRunningError, RuntimeDirError
from agent_desk.service.daemon_mode import (
    LIMIT_LINE,
    CappedHandler,
    configure_service_logging,
    hold_until,
    trim_log_fd,
)

MIB = 1024 * 1024


def lines(count: int, width: int = 99) -> bytes:
    return b"".join(f"{i:08d} ".encode() + b"x" * (width - 10) + b"\n" for i in range(count))


# --- trim_log_fd -----------------------------------------------------------------------------


def test_a_big_log_keeps_its_last_part_from_a_line_start(tmp_path: Path) -> None:
    path = tmp_path / "err.log"
    body = lines(3 * MIB // 100)
    path.write_bytes(body)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND)
    try:
        assert trim_log_fd(fd, path)
        os.write(fd, b"after\n")  # launchd's fd keeps appending at the new end
    finally:
        os.close(fd)
    kept = path.read_bytes()
    assert kept.endswith(b"after\n")
    tail = kept[: -len(b"after\n")]
    assert 0 < len(tail) <= 256 * 1024
    assert body.endswith(tail)
    assert body[len(body) - len(tail) - 1] == ord("\n")  # cut right after a line break


def test_a_small_log_is_left_alone(tmp_path: Path) -> None:
    path = tmp_path / "err.log"
    body = lines(100)
    path.write_bytes(body)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND)
    try:
        assert not trim_log_fd(fd, path)
    finally:
        os.close(fd)
    assert path.read_bytes() == body


def test_a_pipe_and_dev_null_are_left_alone() -> None:
    read, write = os.pipe()
    try:
        assert not trim_log_fd(write, Path(os.devnull), limit=0)
    finally:
        os.close(read)
        os.close(write)
    fd = os.open(os.devnull, os.O_WRONLY)
    try:
        assert not trim_log_fd(fd, Path(os.devnull), limit=0)
    finally:
        os.close(fd)


def test_a_log_owned_by_someone_else_is_left_alone(tmp_path: Path) -> None:
    path = tmp_path / "err.log"
    path.write_bytes(lines(100))
    fd = os.open(path, os.O_WRONLY)
    try:
        assert not trim_log_fd(fd, path, limit=10, uid=os.getuid() + 1)
    finally:
        os.close(fd)
    assert len(path.read_bytes()) == 9900


def test_a_path_that_is_another_file_is_left_alone(tmp_path: Path) -> None:
    path = tmp_path / "err.log"
    path.write_bytes(lines(100))
    other = tmp_path / "other.log"
    other.write_bytes(lines(100))
    fd = os.open(path, os.O_WRONLY | os.O_APPEND)
    try:
        assert not trim_log_fd(fd, other, limit=10)
    finally:
        os.close(fd)
    assert len(path.read_bytes()) == 9900


# --- CappedHandler ---------------------------------------------------------------------------


def _record(message: str) -> logging.LogRecord:
    return logging.LogRecord("agent_desk.test", logging.WARNING, __file__, 1, message, None, None)


def test_under_the_cap_everything_is_written() -> None:
    out = io.StringIO()
    handler = CappedHandler(out, cap=1000)
    for i in range(5):
        handler.emit(_record(f"line {i}"))
    assert out.getvalue().splitlines() == [f"line {i}" for i in range(5)]


def test_past_the_cap_one_fixed_line_then_nothing() -> None:
    out = io.StringIO()
    handler = CappedHandler(out, cap=30)
    for i in range(10):
        handler.emit(_record(f"record number {i}"))
    assert out.getvalue().splitlines() == ["record number 0", LIMIT_LINE]


def test_service_logging_goes_through_one_capped_handler() -> None:
    out = io.StringIO()
    logger = logging.getLogger("agent_desk")
    before = (list(logger.handlers), logger.level, logger.propagate)
    try:
        configure_service_logging(out)
        configure_service_logging(out)  # twice: still one handler
        assert sum(isinstance(h, CappedHandler) for h in logger.handlers) == 1
        logging.getLogger("agent_desk.daemon").warning("config check failed")
        assert out.getvalue().rstrip().endswith("WARNING agent_desk.daemon: config check failed")
    finally:
        logger.handlers[:] = before[0]
        logger.setLevel(before[1])
        logger.propagate = before[2]


# --- hold_until and the exits ----------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = 100.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def test_hold_until_waits_the_rest_of_the_ten_seconds() -> None:
    clock = Clock()
    clock.now = 103.0
    hold_until(100.0, clock.monotonic, clock.sleep)
    assert clock.now == 110.0 and clock.slept == [7.0]


def test_hold_until_does_not_wait_after_ten_seconds() -> None:
    clock = Clock()
    clock.now = 125.0
    hold_until(100.0, clock.monotonic, clock.sleep)
    assert clock.slept == []


@pytest.fixture
def isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    """No real runtime, data or config directory, and the root logger restored."""
    for name in ("XDG_DATA_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(name, str(tmp_path / name.lower()))
    runtime = Path(tempfile.mkdtemp(dir="/tmp", prefix="ad-"))  # short enough for the socket
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr("agent_desk.inputs.ch57x.create_driver", lambda **_kw: None)
    logger = logging.getLogger("agent_desk")
    saved = (list(logger.handlers), logger.level, logger.propagate)
    yield runtime
    shutil.rmtree(runtime, ignore_errors=True)
    logger.handlers[:] = saved[0]
    logger.setLevel(saved[1])
    logger.propagate = saved[2]


@pytest.mark.parametrize("error", [AlreadyRunningError, RuntimeDirError])
def test_in_service_mode_an_unfixable_start_exits_0_after_ten_seconds(
    isolated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    error: type[Exception],
) -> None:
    async def fail(_self: Daemon) -> None:
        raise error("x")

    monkeypatch.setattr(Daemon, "start", fail)
    clock = Clock()
    assert cli._run("en", service=True, monotonic=clock.monotonic, sleep=clock.sleep) == 0
    assert clock.now == 110.0
    err = capsys.readouterr().err
    assert str(isolated) not in err and err.strip()


@pytest.mark.parametrize("error", [AlreadyRunningError, RuntimeDirError])
def test_in_the_foreground_the_same_start_exits_1_at_once(
    isolated: Path, monkeypatch: pytest.MonkeyPatch, error: type[Exception]
) -> None:
    async def fail(_self: Daemon) -> None:
        raise error("x")

    monkeypatch.setattr(Daemon, "start", fail)
    clock = Clock()
    assert cli._run("en", monotonic=clock.monotonic, sleep=clock.sleep) == 1
    assert clock.slept == []


def test_the_foreground_message_names_the_runtime_dir_and_the_service_one_does_not(
    isolated: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fail(_self: Daemon) -> None:
        raise RuntimeDirError("x")

    monkeypatch.setattr(Daemon, "start", fail)
    clock = Clock()
    cli._run("en", monotonic=clock.monotonic, sleep=clock.sleep)
    assert str(isolated) in capsys.readouterr().err
    cli._run("en", service=True, monotonic=clock.monotonic, sleep=clock.sleep)
    assert str(isolated) not in capsys.readouterr().err


def test_the_service_flag_is_hidden_from_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        cli.main(["run", "--help"])
    assert "--service" not in capsys.readouterr().out
    assert cli.build_parser("en").parse_args(["run", "--service"]).service is True
