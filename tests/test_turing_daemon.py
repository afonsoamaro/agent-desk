"""A real daemon with the Turing driver on fakes: the safety rule end to end.

A key answers a request only once a display accepted a frame showing it. For the Turing screen,
accepted means queued on a live link, so: no selection, no answer; selected and drawn, the key
answers; once the link fails, no answer again. No browser tab is open in these tests, so the
Turing screen is the only display.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from opentelemetry.sdk.trace import TracerProvider

from agent_desk.config import Config
from agent_desk.config import write as write_config
from agent_desk.core.devices import Identity
from agent_desk.core.events import Decision
from agent_desk.core.inputs import InputEvent
from agent_desk.core.reserved import Reserved
from agent_desk.daemon.host import QUIET_AFTER_CHANGE
from agent_desk.daemon.server import Daemon
from agent_desk.displays.turing.driver import TuringDriver
from agent_desk.displays.turing.link import LinkError
from agent_desk.displays.turing.ports import PRODUCT_ID, SERIAL, VENDOR_ID
from tests.daemon_helpers import short_dir
from tests.test_input_daemon import FakeDriver
from tests.test_web_integration import _hook, _pending, _reply
from tests.turing_helpers import FakePort, Opener, decode_stream

SCREEN = Identity(VENDOR_ID, PRODUCT_ID, SERIAL)


def _turing(opener: Opener, comports: Callable[[], list[FakePort]] | None = None) -> TuringDriver:
    return TuringDriver(
        comports=comports or (lambda: [FakePort()]),
        open_port=opener,
        platform="linux",
        loc="en",
        poll_interval=0.05,
    )


def _daemon(base: Path, pad: FakeDriver, screen: TuringDriver, selected: bool) -> Daemon:
    config = base / "config.toml"
    write_config(config, Config(devices={"display": SCREEN} if selected else {}))
    return Daemon(
        base / "run",
        data_dir=base / "data",
        env={"AGENT_DESK_LOCALE": "en"},
        tracer=TracerProvider().get_tracer("test"),
        web_port=0,
        drivers=(pad,),
        displays=(screen,),
        config_path=config,
    )


async def _until(check: Callable[[], object], what: str, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not check():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        await asyncio.sleep(0.01)


def _frames(opener: Opener) -> int:
    return sum(1 for op, _, _ in decode_stream(opener.last.data) if op == 0xC5)


def _press(pad: FakeDriver) -> None:
    assert pad.sink is not None
    pad.sink.input(InputEvent("key1", 0.0))


def test_without_a_selection_the_screen_never_joins_and_a_key_decides_nothing() -> None:
    async def body() -> None:
        with short_dir() as base:
            pad, opener = FakeDriver(), Opener()
            daemon = _daemon(base, pad, _turing(opener), selected=False)
            await daemon.start()
            try:
                reader, writer = await _hook(daemon)
                await _pending(daemon)
                await asyncio.sleep(QUIET_AFTER_CHANGE + 0.1)
                _press(pad)
                with pytest.raises(TimeoutError):
                    await _reply(reader, timeout=0.3)
                assert opener.opened == []
                writer.close()
            finally:
                await daemon.stop()

    asyncio.run(body())


def test_a_selected_screen_showing_the_request_lets_a_key_answer_it() -> None:
    async def body() -> None:
        with short_dir() as base:
            pad, opener = FakeDriver(), Opener()
            daemon = _daemon(base, pad, _turing(opener), selected=True)
            await daemon.start()
            try:
                await _until(lambda: opener.transports and _frames(opener) >= 1, "first frame")
                reader, writer = await _hook(daemon)
                await _pending(daemon)
                await _until(lambda: _frames(opener) >= 2, "the request on the screen")
                await asyncio.sleep(QUIET_AFTER_CHANGE + 0.1)
                _press(pad)
                reply = (await _reply(reader))["decision"]
                assert isinstance(reply, dict) and reply["behavior"] == "allow"
                writer.close()
            finally:
                await daemon.stop()
            assert opener.last.closed == 1

    asyncio.run(body())


def test_after_the_link_fails_a_key_decides_nothing_again(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def body() -> None:
        with short_dir() as base:
            pad, opener = FakeDriver(), Opener()
            daemon = _daemon(base, pad, _turing(opener), selected=True)
            await daemon.start()
            try:
                await _until(lambda: opener.transports and _frames(opener) >= 1, "first frame")
                transport = opener.last
                transport.fail_after(len(transport.data))  # the next frame breaks the link
                opener.fail = LinkError("turing display busy")  # and it stays unreachable
                reader, writer = await _hook(daemon)
                await _pending(daemon)
                await _until(lambda: transport.closed == 1, "the link closed")
                await asyncio.sleep(QUIET_AFTER_CHANGE + 0.1)
                _press(pad)
                with pytest.raises(TimeoutError):
                    await _reply(reader, timeout=0.3)
                assert daemon.queue.count() == 1
                writer.close()
            finally:
                await daemon.stop()

    with caplog.at_level(logging.INFO, logger="agent_desk.displays"):
        asyncio.run(body())
    assert "turing display write failed: LinkError" in caplog.text


def test_the_hook_round_trip_works_with_a_screen_driver_whose_listing_raises() -> None:
    def broken() -> list[FakePort]:
        raise OSError("ioreg failed")

    async def body() -> None:
        with short_dir() as base:
            pad, opener = FakeDriver(), Opener()
            daemon = _daemon(base, pad, _turing(opener, broken), selected=True)
            await daemon.start()
            try:
                reader, writer = await _hook(daemon)
                await _pending(daemon)
                (pending,) = daemon.broker.pending()
                daemon.queue.resolve(pending.id, Decision(pending.request_key, "deny", "console"))
                reply = (await _reply(reader))["decision"]
                assert isinstance(reply, dict) and reply["behavior"] == "deny"
                writer.close()
            finally:
                await daemon.stop()

    asyncio.run(body())


def test_a_reload_that_clears_the_selection_detaches_the_screen() -> None:
    async def body() -> None:
        with short_dir() as base:
            pad, opener = FakeDriver(), Opener()
            config = base / "config.toml"
            write_config(config, Config(devices={"display": SCREEN}))
            daemon = Daemon(
                base / "run",
                data_dir=base / "data",
                env={"AGENT_DESK_LOCALE": "en"},
                tracer=TracerProvider().get_tracer("test"),
                web_port=0,
                drivers=(pad,),
                displays=(_turing(opener),),
                config_path=config,
                config_poll=0.05,
            )
            await daemon.start()
            try:
                await _until(lambda: opener.transports and _frames(opener) >= 1, "first frame")
                write_config(config, Config(rotation=90))
                await _until(lambda: opener.last.closed == 1, "the link closed")
            finally:
                await daemon.stop()

    asyncio.run(body())


def test_a_reload_that_sets_a_reserved_area_redraws_the_screen_with_a_whole_frame() -> None:
    async def body() -> None:
        with short_dir() as base:
            pad, opener = FakeDriver(), Opener()
            screen = _turing(opener)
            config = base / "config.toml"
            write_config(config, Config(devices={"display": SCREEN}))
            daemon = Daemon(
                base / "run",
                data_dir=base / "data",
                env={"AGENT_DESK_LOCALE": "en"},
                tracer=TracerProvider().get_tracer("test"),
                web_port=0,
                drivers=(pad,),
                displays=(screen,),
                config_path=config,
                config_poll=0.05,
            )
            await daemon.start()
            try:
                await _until(lambda: opener.transports and _frames(opener) >= 1, "first frame")
                before = _frames(opener)
                reserved = Reserved("bottom-right", 60, 40)
                write_config(config, Config(devices={"display": SCREEN}, reserved=reserved))
                await _until(lambda: _frames(opener) > before, "a frame after the reload")
                display = screen._display
                assert display is not None and display.reserved == (420, 280, 480, 320)
                bitmaps = [box for op, box, _ in decode_stream(opener.last.data) if op == 0xC5]
                assert bitmaps[before] == (0, 0, 320, 480)  # the first frame after it is whole
                assert len(opener.transports) == 1  # the same link: only the display was replaced
            finally:
                await daemon.stop()

    asyncio.run(body())
