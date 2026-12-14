import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from opentelemetry.sdk.trace import TracerProvider

from agent_desk.core.events import Event
from agent_desk.core.inputs import InputEvent
from agent_desk.daemon.host import QUIET_AFTER_CHANGE
from agent_desk.daemon.server import Daemon
from agent_desk.daemon.transport import WIRE_VERSION, encode_line
from agent_desk.views.approval.live import ApprovalLiveView
from tests.daemon_helpers import short_dir
from tests.host_helpers import FakeDisplay

TS = datetime(2026, 5, 6, tzinfo=UTC).isoformat()


def _event() -> Event:
    return Event(
        "permission_requested",
        "claude-code",
        "s1",
        "/work/billing-api",
        TS,
        request_key="s1:Bash:k1",
        tool_name="Bash",
        tool_input={"command": "touch notes.txt"},
    )


def _daemon(base: Path) -> Daemon:
    return Daemon(
        base / "run",
        data_dir=base / "data",
        env={},
        tracer=TracerProvider().get_tracer("test"),
        web_port=0,
    )


def test_the_daemon_runs_a_host_with_the_approval_view() -> None:
    async def body() -> None:
        with short_dir() as base:
            daemon = _daemon(base)
            assert daemon.host.active_name == "approval" and daemon.host.displays == ()
            assert isinstance(daemon.host._views["approval"], ApprovalLiveView)

    asyncio.run(body())


def test_stopping_the_daemon_stops_the_host() -> None:
    async def body() -> None:
        with short_dir() as base:
            daemon = _daemon(base)
            await daemon.start()
            task = daemon._host_task
            assert task is not None and not task.done()
            await daemon.stop()
            assert task.done() and daemon._host_task is None

    asyncio.run(body())


def test_a_hook_round_trip_is_answered_from_the_desk() -> None:
    """The whole path: the hook asks over the socket, the host draws it, a key answers it."""

    async def body() -> None:
        with short_dir() as base:
            daemon = _daemon(base)
            await daemon.start()
            display = FakeDisplay()
            daemon.host.attach_display(display)
            reader, writer = await asyncio.open_unix_connection(daemon.socket_path)
            writer.write(encode_line({"v": WIRE_VERSION, "event": _event().to_dict()}))
            await writer.drain()
            for _ in range(200):  # until the request is on screen
                await asyncio.sleep(0.01)
                if len(display.pushes) > 1:
                    break
            assert len(display.pushes) > 1
            await asyncio.sleep(QUIET_AFTER_CHANGE + 0.05)  # past the quiet window
            daemon.host.input(InputEvent("key1", 0.0))
            reply = json.loads(await asyncio.wait_for(reader.readline(), 5))
            assert reply["decision"]["behavior"] == "allow" and reply["decision"]["by"] == "console"
            writer.close()
            await daemon.stop()

    asyncio.run(body())


def test_the_daemon_host_drops_a_repeat_right_after_a_decision() -> None:
    """Pins that the production window is wired: no seam can turn it off."""

    async def body() -> None:
        with short_dir() as base:
            daemon = _daemon(base)
            await daemon.start()
            display = FakeDisplay()
            daemon.host.attach_display(display)
            first = await asyncio.open_unix_connection(daemon.socket_path)
            second = await asyncio.open_unix_connection(daemon.socket_path)
            for _, writer in (first, second):
                writer.write(encode_line({"v": WIRE_VERSION, "event": _event().to_dict()}))
                await writer.drain()
            for _ in range(200):
                await asyncio.sleep(0.01)
                if daemon.queue.count() == 2 and len(display.pushes) > 1:
                    break
            await asyncio.sleep(QUIET_AFTER_CHANGE + 0.05)
            daemon.host.input(InputEvent("key1", 0.0))
            reply = json.loads(await asyncio.wait_for(first[0].readline(), 5))
            assert reply["decision"]["behavior"] == "allow"
            daemon.host.input(InputEvent("key1", 0.0))  # the repeat
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(second[0].readline(), 0.3)
            daemon.host.input(
                InputEvent("key1", 0.0)
            )  # still inside the window: the drop restarted it
            await asyncio.sleep(QUIET_AFTER_CHANGE + 0.05)
            daemon.host.input(InputEvent("key1", 0.0))
            reply = json.loads(await asyncio.wait_for(second[0].readline(), 5))
            assert reply["decision"]["behavior"] == "allow"
            for _, writer in (first, second):
                writer.close()
            await daemon.stop()

    asyncio.run(body())


def test_a_failing_connection_handler_logs_the_type_and_not_the_message(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def body() -> None:
        with short_dir() as base:
            daemon = _daemon(base)

            async def route(*_args: object) -> None:
                raise RuntimeError("MARKER-7f3a")

            monkeypatch.setattr(daemon, "_route", route)
            await daemon.start()
            reader, writer = await asyncio.open_unix_connection(daemon.socket_path)
            writer.write(encode_line({"v": WIRE_VERSION, "event": _event().to_dict()}))
            await writer.drain()
            await asyncio.wait_for(reader.read(), 5)  # the daemon closes the connection
            writer.close()
            await daemon.stop()

    with caplog.at_level("ERROR", logger="agent_desk.server"):
        asyncio.run(body())
    assert "connection handler failed" in caplog.text
    assert "RuntimeError" in caplog.text
    assert "MARKER-7f3a" not in caplog.text
