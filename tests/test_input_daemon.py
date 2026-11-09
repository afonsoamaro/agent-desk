import asyncio
import logging

import pytest
from opentelemetry.sdk.trace import TracerProvider

from agent_desk.core.inputs import InputSink
from agent_desk.daemon.host import QUIET_AFTER_CHANGE
from agent_desk.daemon.server import Daemon
from agent_desk.displays.virtual.session import read_session
from agent_desk.inputs.ch57x import InputPermissionError
from tests.daemon_helpers import short_dir
from tests.test_web_integration import UID, _hook, _pending, _reply
from tests.web_helpers import Stream


class FakeDriver:
    name = "fake"

    def __init__(self, fail: Exception | None = None) -> None:
        self.fail = fail
        self.sink: InputSink | None = None
        self.stopped = 0

    def start(self, sink: InputSink) -> None:
        if self.fail is not None:
            raise self.fail
        self.sink = sink

    def stop(self) -> None:
        self.stopped += 1


def _daemon(base, *drivers: FakeDriver) -> Daemon:  # type: ignore[no-untyped-def]
    return Daemon(
        base / "run",
        data_dir=base / "data",
        env={},
        tracer=TracerProvider().get_tracer("test"),
        web_port=0,
        drivers=drivers,
    )


def test_a_pad_key_answers_a_request_a_display_is_showing() -> None:
    from agent_desk.core.inputs import InputEvent

    async def run() -> None:
        with short_dir() as base:
            driver = FakeDriver()
            daemon = _daemon(base, driver)
            await daemon.start()
            try:
                session = read_session(base / "run", UID)
                assert session is not None and driver.sink is not None
                stream = await Stream.open(session.port)  # a tab is watching: a display exists
                await stream.state()
                reader, writer = await _hook(daemon)
                await stream.state(timeout=1.0)
                await asyncio.sleep(QUIET_AFTER_CHANGE + 0.05)  # past the quiet window
                driver.sink.input(InputEvent("key1", 0.0))
                body = (await _reply(reader))["decision"]
                assert isinstance(body, dict) and body["behavior"] == "allow"
                writer.close()
                await stream.close()
            finally:
                await daemon.stop()

    asyncio.run(run())


def test_a_pad_key_decides_nothing_while_no_display_shows_the_request() -> None:
    from agent_desk.core.inputs import InputEvent

    async def run() -> None:
        with short_dir() as base:
            driver = FakeDriver()
            daemon = _daemon(base, driver)
            await daemon.start()
            try:
                assert driver.sink is not None
                reader, writer = await _hook(daemon)
                await _pending(daemon)
                driver.sink.input(InputEvent("key1", 0.0))
                with pytest.raises(TimeoutError):
                    await _reply(reader, timeout=0.3)
                assert daemon.queue.count() == 1
                writer.close()
            finally:
                await daemon.stop()

    asyncio.run(run())


def test_a_missing_permission_does_not_stop_the_daemon_and_tells_the_user(
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    async def run() -> None:
        with short_dir() as base:
            daemon = _daemon(base, FakeDriver(InputPermissionError("Warp")))
            await daemon.start()  # does not raise
            try:
                assert read_session(base / "run", UID) is not None  # the page still runs
                reader, writer = await _hook(daemon)
                await _pending(daemon)
                writer.close()
            finally:
                await daemon.stop()

    with caplog.at_level(logging.WARNING, logger="agent_desk.daemon"):
        asyncio.run(run())
    assert "input driver unavailable: permission" in caplog.text
    assert "Warp" not in caplog.text  # the app name goes to the user, not to the log
    assert "Warp" in capsys.readouterr().err


def test_a_driver_that_crashes_on_start_does_not_stop_the_daemon_or_the_next_driver(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def run() -> FakeDriver:
        with short_dir() as base:
            good = FakeDriver()
            daemon = _daemon(base, FakeDriver(OSError("secret path /dev/x")), good)
            await daemon.start()
            await daemon.stop()
            return good

    with caplog.at_level(logging.WARNING, logger="agent_desk.daemon"):
        good = asyncio.run(run())
    assert good.sink is not None and good.stopped == 1
    assert "input driver failed to start" in caplog.text
    assert "secret" not in caplog.text


def test_stopping_the_daemon_stops_every_driver_once() -> None:
    async def run() -> list[FakeDriver]:
        with short_dir() as base:
            drivers = [FakeDriver(), FakeDriver()]
            daemon = _daemon(base, *drivers)
            await daemon.start()
            await daemon.stop()
            return drivers

    assert [d.stopped for d in asyncio.run(run())] == [1, 1]
