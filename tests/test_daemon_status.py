"""The daemon's status file: writer, trusted reader, and what a real daemon puts in it."""

import asyncio
import json
import os
import socket
from collections.abc import Callable
from pathlib import Path

import pytest
from opentelemetry.sdk.trace import TracerProvider

from agent_desk.daemon.server import Daemon
from agent_desk.daemon.status import (
    MAX_SIZE,
    STATUS_NAME,
    DaemonStatus,
    read_status,
    remove_status,
    write_status,
)
from agent_desk.executable import process_image
from agent_desk.inputs.ch57x import Access, InputPermissionError
from tests.daemon_helpers import short_dir
from tests.test_input_daemon import FakeDriver
from tests.test_web_integration import _hook, _pending

UID = os.getuid()
STATUS = DaemonStatus(1234, "service", "denied", "on", "/opt/example/bin/python3.14")


def private_dir(base: Path) -> Path:
    run = base / "run"
    run.mkdir(mode=0o700)
    return run


def raw(run: Path, data: object, mode: int = 0o600) -> None:
    path = run / STATUS_NAME
    path.write_text(json.dumps(data))
    path.chmod(mode)


GOOD = {"v": 1, "pid": 1234, "mode": "service", "input": "denied", "web": "on", "app": "/x/py"}


def test_write_then_read(tmp_path: Path) -> None:
    run = private_dir(tmp_path)
    write_status(run, STATUS, UID)
    assert read_status(run, UID) == STATUS
    assert (run / STATUS_NAME).stat().st_mode & 0o777 == 0o600


def test_a_missing_file_reads_as_none(tmp_path: Path) -> None:
    assert read_status(private_dir(tmp_path), UID) is None


def test_a_good_raw_file_is_read(tmp_path: Path) -> None:
    run = private_dir(tmp_path)
    raw(run, GOOD)
    assert read_status(run, UID) == DaemonStatus(1234, "service", "denied", "on", "/x/py")


@pytest.mark.parametrize(
    "change",
    [
        {"extra": 1},
        {"pid": True},
        {"pid": 0},
        {"pid": "1"},
        {"v": 2},
        {"mode": "daemon"},
        {"input": "maybe"},
        {"web": "off"},
        {"app": "relative/py"},
        {"app": "/x/\x1b[31mpy"},
        {"app": 1},
    ],
)
def test_an_off_contract_file_is_refused(tmp_path: Path, change: dict[str, object]) -> None:
    run = private_dir(tmp_path)
    raw(run, {**GOOD, **change})
    assert read_status(run, UID) is None


def test_a_file_with_a_missing_key_is_refused(tmp_path: Path) -> None:
    run = private_dir(tmp_path)
    raw(run, {k: v for k, v in GOOD.items() if k != "web"})
    assert read_status(run, UID) is None


def test_a_group_readable_file_is_refused(tmp_path: Path) -> None:
    run = private_dir(tmp_path)
    raw(run, GOOD, mode=0o640)
    assert read_status(run, UID) is None


def test_a_symlink_is_refused(tmp_path: Path) -> None:
    run = private_dir(tmp_path)
    target = tmp_path / "elsewhere.json"
    target.write_text(json.dumps(GOOD))
    target.chmod(0o600)
    (run / STATUS_NAME).symlink_to(target)
    assert read_status(run, UID) is None


def test_a_file_owned_by_another_uid_is_refused(tmp_path: Path) -> None:
    run = private_dir(tmp_path)
    raw(run, GOOD)
    assert read_status(run, UID + 1) is None


def test_an_oversized_file_is_refused(tmp_path: Path) -> None:
    run = private_dir(tmp_path)
    raw(run, {**GOOD, "app": "/" + "a" * MAX_SIZE})
    assert read_status(run, UID) is None


def test_a_shared_runtime_dir_is_refused(tmp_path: Path) -> None:
    run = private_dir(tmp_path)
    raw(run, GOOD)
    run.chmod(0o755)
    assert read_status(run, UID) is None


def test_remove_keeps_another_daemons_file_and_removes_its_own(tmp_path: Path) -> None:
    run = private_dir(tmp_path)
    write_status(run, STATUS, UID)
    remove_status(run, pid=999)
    assert (run / STATUS_NAME).exists()
    remove_status(run, pid=1234)
    assert not (run / STATUS_NAME).exists()
    remove_status(run, pid=1234)  # gone already: fine


# --- a real daemon ---------------------------------------------------------------------------


def _daemon(base: Path, *drivers: FakeDriver, port: int = 0, mode: str = "foreground") -> Daemon:
    return Daemon(
        base / "run",
        data_dir=base / "data",
        env={},
        tracer=TracerProvider().get_tracer("test"),
        web_port=port,
        drivers=drivers,
        mode=mode,  # type: ignore[arg-type]
    )


def _status_while_running(daemon_of: Callable[[Path], Daemon]) -> DaemonStatus | None:
    async def run() -> DaemonStatus | None:
        with short_dir() as base:
            daemon = daemon_of(base)
            await daemon.start()
            try:
                status = read_status(base / "run", UID)
                reader, writer = await _hook(daemon)  # the hooks keep working either way
                await _pending(daemon)
                writer.close()
            finally:
                await daemon.stop()
            assert not (base / "run" / STATUS_NAME).exists()  # gone after stop
            return status

    return asyncio.run(run())


def test_a_daemon_with_a_working_pad_reports_granted() -> None:
    status = _status_while_running(lambda base: _daemon(base, FakeDriver()))
    assert status is not None
    assert status.pid == os.getpid() and status.mode == "foreground"
    assert (status.input, status.web) == ("granted", "on")
    assert status.app == str(process_image())


def test_a_daemon_without_drivers_reports_none() -> None:
    status = _status_while_running(lambda base: _daemon(base))
    assert status is not None and status.input == "none"


@pytest.mark.parametrize(
    ("access", "state"), [(Access.DENIED, "denied"), (Access.UNKNOWN, "unknown")]
)
def test_a_missing_permission_is_reported_and_the_hooks_still_answer(
    access: Access, state: str
) -> None:
    error = InputPermissionError("python3.14", access)
    status = _status_while_running(lambda base: _daemon(base, FakeDriver(error)))
    assert status is not None and status.input == state


def test_a_driver_that_fails_is_reported_as_failed() -> None:
    status = _status_while_running(lambda base: _daemon(base, FakeDriver(OSError("x"))))
    assert status is not None and status.input == "failed"


def test_a_taken_port_is_reported_and_the_daemon_stays_up() -> None:
    taken = socket.socket()
    taken.bind(("127.0.0.1", 0))
    taken.listen()
    port = taken.getsockname()[1]
    try:
        status = _status_while_running(lambda base: _daemon(base, port=port))
    finally:
        taken.close()
    assert status is not None and status.web == "port_unavailable"


def test_the_service_mode_is_recorded() -> None:
    status = _status_while_running(lambda base: _daemon(base, mode="service"))
    assert status is not None and status.mode == "service"


def test_in_service_mode_the_permission_message_names_no_app(
    capsys: pytest.CaptureFixture[str],
) -> None:
    error = InputPermissionError("python3.14", Access.UNKNOWN)
    _status_while_running(lambda base: _daemon(base, FakeDriver(error), mode="service"))
    service_err = capsys.readouterr().err
    assert "python3.14" not in service_err and "agent-desk service status" in service_err
    _status_while_running(lambda base: _daemon(base, FakeDriver(error)))  # paired: foreground
    assert "python3.14" in capsys.readouterr().err
