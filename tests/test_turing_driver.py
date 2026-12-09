"""The Turing driver and display with fakes: no port, no sleep, one thread in a smoke test."""

import asyncio
import dataclasses
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import pytest
from PIL import Image

from agent_desk.core.devices import Identity
from agent_desk.core.displays import DisplayDriver, DisplayProbe
from agent_desk.core.reserved import Reserved
from agent_desk.displays.turing import create_driver
from agent_desk.displays.turing.display import DisplayGone, TuringDisplay
from agent_desk.displays.turing.driver import POLL_INTERVAL, TuringDriver
from agent_desk.displays.turing.geometry import native_box
from agent_desk.displays.turing.link import MIN_GAP, LinkError, TuringLink
from agent_desk.displays.turing.ports import PRODUCT_ID, SERIAL, VENDOR_ID
from agent_desk.displays.turing.protocol import (
    DISPLAY_BITMAP,
    HELLO,
    SET_BRIGHTNESS,
    brightness,
)
from agent_desk.i18n import t
from tests.turing_helpers import (
    Clock,
    FakeDisplayHost,
    FakePort,
    FakeTransport,
    Opener,
    decode_stream,
)

SCREEN = Identity(VENDOR_ID, PRODUCT_ID, SERIAL)
WHOLE_NATIVE = (0, 0, 320, 480)
FRAME_BYTES = 320 * 480 * 2


@dataclass
class Rig:
    driver: TuringDriver
    host: FakeDisplayHost
    clock: Clock
    opener: Opener
    ports: list[FakePort]
    said: list[str] = field(default_factory=list)

    def poll(self) -> None:
        """Let the poll interval pass, then run one writer round."""
        self.clock.now += POLL_INTERVAL
        self.driver.step()

    @property
    def display(self) -> TuringDisplay:
        current = self.host.current
        assert isinstance(current, TuringDisplay)
        return current


def _rig(
    platform: str = "linux",
    ports: list[FakePort] | None = None,
    libusb: bool = True,
    loc: str = "en",
    comports: Callable[[], list[FakePort]] | None = None,
) -> Rig:
    clock = Clock()
    opener = Opener()
    listing = [FakePort()] if ports is None else ports
    said: list[str] = []
    driver = TuringDriver(
        comports=comports or (lambda: listing),
        open_port=opener,
        platform=platform,
        loc=loc,
        libusb=lambda: libusb,
        sleep=clock.sleep,
        monotonic=clock,
        threaded=False,
        call_soon=lambda fn, *args: fn(*args),
        say=said.append,
    )
    rig = Rig(driver, FakeDisplayHost(), clock, opener, listing, said)
    driver.start(rig.host)
    return rig


def _selected(platform: str = "linux", libusb: bool = True, loc: str = "en") -> Rig:
    rig = _rig(platform=platform, libusb=libusb, loc=loc)
    rig.driver.select(SCREEN)
    rig.driver.step()
    return rig


def _frame(size: tuple[int, int], color: tuple[int, int, int] = (10, 20, 30)) -> Image.Image:
    return Image.new("RGB", size, color)


def _bitmaps(transport: FakeTransport) -> list[tuple[tuple[int, int, int, int], bytes]]:
    out = []
    for opcode, box, payload in decode_stream(transport.data):
        if opcode == DISPLAY_BITMAP:
            assert box is not None
            out.append((box, payload))
    return out


def test_it_is_a_display_driver_and_a_probe() -> None:
    driver = create_driver()
    assert isinstance(driver, DisplayDriver)
    assert isinstance(driver, DisplayProbe)


# --- joining only by selection ---------------------------------------------------------------


def test_without_a_selection_nothing_is_opened_or_attached() -> None:
    rig = _rig()
    rig.driver.step()
    rig.poll()
    assert rig.opener.opened == []
    assert rig.host.attached == []


def test_with_a_selection_the_screen_opens_and_attaches_with_a_whole_frame() -> None:
    rig = _selected()
    (present, platform) = rig.opener.opened[0]
    assert (present.identity.serial, platform) == (SERIAL, "linux")
    stream = decode_stream(rig.opener.last.data)
    assert [s[0] for s in stream] == [HELLO, SET_BRIGHTNESS, DISPLAY_BITMAP]
    assert stream[1][2] == brightness(0.88)
    ((box, payload),) = _bitmaps(rig.opener.last)
    assert box == WHOLE_NATIVE
    assert len(payload) == FRAME_BYTES
    assert rig.display.size == (480, 320)


def test_a_screen_that_is_another_model_is_never_opened() -> None:
    rig = _rig(ports=[FakePort(serial_number="USB5INCH")])
    rig.driver.select(dataclasses.replace(SCREEN, serial="USB5INCH"))
    rig.driver.step()
    assert rig.opener.opened == []


# --- partial updates, coalescing, pacing ---------------------------------------------------


def test_a_change_in_a_small_box_sends_only_that_box() -> None:
    rig = _selected()
    before = len(rig.opener.last.data)
    frame = _frame((480, 320))
    frame.paste((200, 0, 0), (100, 50, 110, 60))
    rig.display.push(frame, (100, 50, 110, 60))
    rig.driver.step()
    sent = rig.opener.last.data[before:]
    ((opcode, box, payload),) = decode_stream(sent)
    assert opcode == DISPLAY_BITMAP
    assert box == native_box((100, 50, 110, 60), (480, 320), 0)
    assert len(payload) == 200


def test_pushes_between_transfers_coalesce_into_one() -> None:
    rig = _selected()
    before = len(rig.opener.last.writes)
    size = (480, 320)
    rig.display.push(_frame(size, (1, 0, 0)), (0, 0, 10, 10))
    rig.display.push(_frame(size, (2, 0, 0)), (50, 50, 60, 60))
    newest = _frame(size, (255, 255, 255))
    rig.display.push(newest, (20, 20, 30, 30))
    rig.driver.step()
    after = FakeTransport()
    after.writes = rig.opener.last.writes[before:]
    ((box, payload),) = _bitmaps(after)
    assert box == native_box((0, 0, 60, 60), size, 0)
    assert set(payload) == {0xFF}  # the newest pixels only


def test_transfers_are_paced_and_cut_in_whole_rows() -> None:
    rig = _selected()
    rig.clock.slept.clear()
    rig.display.push(_frame((480, 320), (9, 9, 9)), None)
    rig.driver.step()
    assert rig.clock.slept and rig.clock.slept[0] == pytest.approx(MIN_GAP)
    row = 320 * 2
    for chunk in rig.opener.last.writes[3:]:
        if len(chunk) != 6:
            assert len(chunk) % row == 0


def test_a_partial_window_over_usb_is_cut_in_whole_packets() -> None:
    # the staircase seen on the screen: chunks of whole rows of an odd-width window ended in
    # short packets mid-bitmap, and the panel lost its place at each one
    link = TuringLink(FakeTransport(chunk_bytes=16384, packet_bytes=64), sleep=lambda _: None)
    native = Image.new("RGB", (320, 480), (1, 2, 3))
    link.send(native, (7, 0, 40, 300))  # 33 px wide: a row is 66 bytes
    transport = link._transport
    assert isinstance(transport, FakeTransport)
    header, *chunks = transport.writes
    assert len(header) == 6
    assert [len(c) for c in chunks] == [16384, 33 * 300 * 2 - 16384]
    assert all(len(c) % 64 == 0 for c in chunks[:-1])


def test_a_late_transfer_is_not_delayed() -> None:
    rig = _selected()
    rig.clock.slept.clear()
    rig.clock.now += 1.0
    rig.display.push(_frame((480, 320), (9, 9, 9)), None)
    rig.driver.step()
    assert rig.clock.slept == []


# --- platforms -----------------------------------------------------------------------------


def test_macos_without_libusb_opens_nothing_and_says_so_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, "agent_desk.displays")
    rig = _selected(platform="darwin", libusb=False)
    rig.poll()
    assert rig.opener.opened == []
    assert rig.host.attached == []
    assert caplog.text.count("turing display needs libusb") == 1
    assert rig.said == [t("turing.libusbMissing", "en")]


def test_macos_with_libusb_opens_the_screen() -> None:
    rig = _selected(platform="darwin", libusb=True)
    assert [p for _, p in rig.opener.opened] == ["darwin"]


@pytest.mark.parametrize("loc", ["en", "pt-BR", "es"])
def test_the_experimental_warning_comes_once_per_run_on_macos(
    loc: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, "agent_desk.displays")
    rig = _selected(platform="darwin", loc=loc)
    rig.ports.clear()
    rig.poll()
    rig.ports.append(FakePort())
    rig.poll()
    assert len(rig.opener.opened) == 2  # two link-ups
    assert caplog.text.count("experimental on macOS") == 1
    assert rig.said == [t("turing.experimentalMac", loc)]


def test_no_experimental_warning_on_linux(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, "agent_desk.displays")
    rig = _selected(platform="linux")
    assert rig.host.attached
    assert "experimental" not in caplog.text
    assert rig.said == []


# --- failure and hot-plug ------------------------------------------------------------------


def test_a_write_failure_closes_detaches_and_refuses_later_pushes() -> None:
    rig = _selected()
    display = rig.display
    rig.opener.last.fail_after(len(rig.opener.last.data) + 1000)
    display.push(_frame((480, 320), (5, 5, 5)), None)
    rig.driver.step()
    assert rig.opener.last.closed == 1
    assert rig.host.detached == [display]
    with pytest.raises(DisplayGone):
        display.push(_frame((480, 320)), None)
    assert not rig.driver._slot.has_pending()


def test_a_push_after_the_link_is_lost_raises_even_before_the_loop_hears() -> None:
    signals: list[tuple[Callable[..., None], tuple[object, ...]]] = []
    rig = _selected()
    display = rig.display
    rig.driver._call_soon = lambda fn, *args: signals.append((fn, args))
    rig.ports.clear()
    rig.poll()
    assert rig.host.detached == []  # the loop has not run the signal yet
    with pytest.raises(DisplayGone):
        display.push(_frame((480, 320)), None)


def test_a_screen_that_disappears_is_detached_and_comes_back_whole() -> None:
    rig = _selected()
    first = rig.display
    rig.ports.clear()
    rig.poll()
    assert rig.host.detached == [first]
    assert rig.host.current is None
    rig.ports.append(FakePort(location="20-3"))
    rig.poll()
    assert rig.display is not first
    ((box, payload),) = _bitmaps(rig.opener.last)
    assert (box, len(payload)) == (WHOLE_NATIVE, FRAME_BYTES)


def test_two_identical_screens_without_a_location_detach(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, "agent_desk.displays")
    rig = _selected()
    first = rig.display
    rig.ports.append(FakePort(location="20-3"))
    rig.poll()
    rig.poll()
    assert rig.host.detached == [first]
    assert caplog.text.count("turing display ambiguous") == 1


def test_with_a_stored_location_the_right_screen_stays() -> None:
    rig = _rig()
    rig.driver.select(dataclasses.replace(SCREEN, location=0x14210000))
    rig.driver.step()
    first = rig.display
    rig.ports.append(FakePort(location="20-3"))
    rig.poll()
    assert rig.host.detached == []
    assert rig.display is first


def test_an_open_failure_is_logged_once_and_retried(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, "agent_desk.displays")
    rig = _rig()
    rig.opener.fail = LinkError("turing display busy")
    rig.driver.select(SCREEN)
    rig.driver.step()
    rig.poll()
    assert caplog.text.count("could not be opened: LinkError") == 1
    rig.opener.fail = None
    rig.poll()
    assert rig.host.current is not None


def test_a_listing_that_raises_does_not_stop_the_driver(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, "agent_desk.displays")

    def broken() -> list[FakePort]:
        raise OSError("ioreg failed")

    rig = _rig(comports=broken)
    rig.driver.select(SCREEN)
    rig.driver.step()
    rig.poll()
    assert caplog.text.count("turing display listing failed") == 1
    assert rig.host.attached == []


# --- selection, rotation, stop -------------------------------------------------------------


def test_selecting_another_screen_closes_the_link() -> None:
    rig = _selected()
    display = rig.display
    rig.driver.select(dataclasses.replace(SCREEN, serial="SOMETHINGELSE"))
    rig.driver.step()
    assert rig.opener.last.closed == 1
    assert rig.host.detached == [display]


def test_clearing_the_selection_closes_the_link() -> None:
    rig = _selected()
    rig.driver.select(None)
    rig.driver.step()
    assert rig.opener.last.closed == 1
    assert rig.host.current is None


def test_a_rotation_change_replaces_the_display_with_a_whole_frame() -> None:
    rig = _selected()
    first = rig.display
    before = len(rig.opener.last.writes)
    rig.driver.set_rotation(90)
    rig.driver.step()
    assert rig.host.detached == [first]
    assert rig.display.size == (320, 480)
    after = FakeTransport()
    after.writes = rig.opener.last.writes[before:]
    ((box, payload),) = _bitmaps(after)
    assert (box, len(payload)) == (WHOLE_NATIVE, FRAME_BYTES)
    with pytest.raises(DisplayGone):
        first.push(_frame((480, 320)), None)


def test_a_reserved_change_replaces_the_display_with_a_whole_frame() -> None:
    rig = _selected()
    first = rig.display
    assert first.reserved is None
    before = len(rig.opener.last.writes)
    rig.driver.set_reserved(Reserved("bottom-right", 60, 40))
    rig.driver.step()
    assert rig.host.detached == [first]
    assert rig.display.reserved == (420, 280, 480, 320)
    after = FakeTransport()
    after.writes = rig.opener.last.writes[before:]
    ((box, payload),) = _bitmaps(after)
    assert (box, len(payload)) == (WHOLE_NATIVE, FRAME_BYTES)
    with pytest.raises(DisplayGone):
        first.push(_frame((480, 320)), None)


def test_the_same_reserved_area_again_keeps_the_display() -> None:
    rig = _selected()
    rig.driver.set_reserved(Reserved("bottom-right", 60, 40))
    second = rig.display
    rig.driver.set_reserved(Reserved("bottom-right", 60, 40))
    assert rig.display is second


def test_a_rotation_change_moves_the_reserved_area_with_it() -> None:
    rig = _selected()
    rig.driver.set_reserved(Reserved("bottom-right", 60, 40))
    rig.driver.set_rotation(180)
    assert rig.display.reserved == (0, 0, 60, 40)


def test_stop_dims_the_screen_last_and_closes_once() -> None:
    rig = _selected()
    display = rig.display
    display.push(_frame((480, 320), (3, 3, 3)), None)
    rig.driver.step()
    sent = len(rig.opener.last.writes)
    rig.driver.stop()
    assert rig.opener.last.writes[-1] == brightness(0.0)
    assert len(rig.opener.last.writes) == sent + 1
    assert rig.opener.last.closed == 1
    assert rig.host.detached == [display]
    rig.driver.stop()
    assert rig.opener.last.closed == 1
    with pytest.raises(DisplayGone):
        display.push(_frame((480, 320)), None)
    rig.driver.step()
    assert len(rig.opener.last.writes) == sent + 1  # nothing after the dim


def test_stop_without_a_link_writes_nothing() -> None:
    rig = _rig()
    rig.driver.stop()
    assert rig.opener.opened == []


# --- setup's probe -------------------------------------------------------------------------


def test_open_gives_setup_a_standalone_display_that_writes_at_once() -> None:
    rig = _rig()
    opened = rig.driver.open(SCREEN, 270)
    assert opened.size == (320, 480)
    opened.push(_frame((320, 480)), None)
    ((box, payload),) = _bitmaps(rig.opener.last)
    assert (box, len(payload)) == (WHOLE_NATIVE, FRAME_BYTES)
    assert rig.host.attached == []  # never part of the approval rule
    opened.close()
    opened.close()
    assert rig.opener.last.closed == 1


def test_open_refuses_a_missing_screen_and_macos_without_libusb() -> None:
    with pytest.raises(LinkError):
        _rig(ports=[]).driver.open(SCREEN, 0)
    with pytest.raises(LinkError):
        _rig(platform="darwin", libusb=False).driver.open(SCREEN, 0)


def test_candidates_list_without_opening() -> None:
    rig = _rig(platform="darwin")
    (one,) = rig.driver.candidates(SCREEN)
    assert (one.status, one.note) == ("selected", "devices.note.experimentalMac")
    assert rig.opener.opened == []


# --- logs ----------------------------------------------------------------------------------


def test_logs_carry_no_device_detail(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    path = "/dev/cu.usbmodemPATHMARK"
    rig = _rig(ports=[FakePort(device=path, location="20-2.1")])
    rig.opener.reply = b"\xaa\xbb"
    rig.driver.select(SCREEN)
    rig.driver.step()
    rig.opener.last.fail_after(len(rig.opener.last.data))
    rig.display.push(_frame((480, 320), (1, 2, 3)), None)
    rig.driver.step()
    rig.ports[0] = FakePort(device=path, serial_number="\x1b[31mEVIL‮")
    rig.poll()
    text = caplog.text
    assert "hello answered" in text and "turing display write failed" in text
    for secret in ("PATHMARK", SERIAL, "20-2.1", "EVIL", "aa", "\\xaa"):
        assert secret not in text


# --- one real thread -----------------------------------------------------------------------


def test_the_threaded_driver_attaches_and_stops() -> None:
    async def body() -> None:
        opener = Opener()
        driver = TuringDriver(
            comports=lambda: [FakePort()],
            open_port=opener,
            platform="linux",
            loc="en",
            poll_interval=0.05,
        )
        host = FakeDisplayHost()
        driver.select(SCREEN)
        driver.start(host)
        deadline = time.monotonic() + 2.0
        while not (opener.transports and _bitmaps(opener.last)):
            assert time.monotonic() < deadline, "no frame within 2 s"
            await asyncio.sleep(0.01)
        assert host.current is not None
        driver.stop()
        assert opener.last.writes[-1] == brightness(0.0)
        assert opener.last.closed == 1
        assert driver._thread is None

    asyncio.run(body())
