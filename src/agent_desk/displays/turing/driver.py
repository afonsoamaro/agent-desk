"""The Turing display driver: finds the selected screen, keeps a link to it, feeds it frames.

A writer thread owns the link. Every `POLL_INTERVAL` it lists the ports and runs `match()` against
the selection: found and no link opens one; the identity gone or ambiguous closes it; a write
error closes it too. Link changes cross to the event loop through `call_soon`, and only the loop
touches the host: "link up" attaches a new `TuringDisplay` (which gets a whole frame), "link
lost" detaches it. A screen that is merely present is never attached: it joins only by selection,
because a display decides which requests a key can answer.

Nothing here raises for a missing or broken screen; the driver keeps polling. Logs are fixed text:
no serial, location, device path or reply bytes.
"""

import asyncio
import contextlib
import logging
import sys
import threading
import time
from collections.abc import Callable, Sequence

from serial.tools import list_ports

from agent_desk.core.devices import Candidate, Identity, match
from agent_desk.core.displays import DisplayHost, OpenedDisplay, Rotation
from agent_desk.core.reserved import Reserved
from agent_desk.displays.turing.display import (
    FrameSlot,
    StandaloneDisplay,
    TuringDisplay,
)
from agent_desk.displays.turing.link import MIN_GAP, LinkError, Transport, TuringLink
from agent_desk.displays.turing.ports import (
    DRIVER_NAME,
    EXPERIMENTAL_ON,
    PortInfoLike,
    Present,
    candidates,
    list_present,
    supported,
)
from agent_desk.displays.turing.transports import USB_PLATFORMS, libusb_available, open_transport
from agent_desk.i18n import t

_log = logging.getLogger("agent_desk.displays")

POLL_INTERVAL = 2.0
STOP_JOIN = 3.0

CallSoon = Callable[..., None]


def _stderr(text: str) -> None:
    print(text, file=sys.stderr)


class TuringDriver:
    name = DRIVER_NAME

    def __init__(
        self,
        *,
        comports: Callable[[], Sequence[PortInfoLike]] = list_ports.comports,
        open_port: Callable[[Present, str], Transport] = open_transport,
        platform: str = sys.platform,
        loc: str | None = None,
        libusb: Callable[[], bool] = libusb_available,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        threaded: bool = True,
        call_soon: CallSoon | None = None,
        say: Callable[[str], None] = _stderr,
        poll_interval: float = POLL_INTERVAL,
        min_gap: float = MIN_GAP,
    ) -> None:
        self._comports = comports
        self._open_port = open_port
        self._platform = platform
        self._loc = loc
        self._libusb = libusb
        self._sleep = sleep
        self._monotonic = monotonic
        self._threaded = threaded
        self._given_call_soon = call_soon
        self._call_soon: CallSoon | None = None
        self._say = say
        self._poll_interval = poll_interval
        self._min_gap = min_gap
        self._slot = FrameSlot()
        # shared with the writer thread, always under the slot's condition
        self._selected: Identity | None = None
        self._poll_now = False
        self._stopping = False
        self._gen = 0
        # loop thread only
        self._host: DisplayHost | None = None
        self._display: TuringDisplay | None = None
        self._rotation: Rotation = 0
        self._reserved: Reserved | None = None
        self._warned_experimental = False
        # writer thread only
        self._thread: threading.Thread | None = None
        self._link: TuringLink | None = None
        self._link_identity: Identity | None = None
        self._next_poll = 0.0
        self._warned_libusb = False
        self._ambiguous = False
        self._open_failed = False
        self._list_failed = False

    # --- lifecycle, selection, rotation, reserved area (loop thread) --------------------------

    def start(self, host: DisplayHost) -> None:
        if self._host is not None:
            return
        self._call_soon = self._given_call_soon or self._loop_call_soon()
        self._host = host
        with self._slot.cond:
            self._stopping = False
            self._poll_now = True
        if self._threaded:
            self._thread = threading.Thread(target=self._run, name="turing-display", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        """Detach first (the host stops pushing), then dim the screen and close the link."""
        host = self._host
        if host is None:
            return
        self._host = None
        display, self._display = self._display, None
        if display is not None:
            display.dead = True
            host.detach_display(display)
        with self._slot.cond:
            self._stopping = True
            self._slot.cond.notify_all()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(STOP_JOIN)
        else:
            self._shutdown_link()

    def select(self, identity: Identity | None) -> None:
        with self._slot.cond:
            if identity != self._selected:
                self._selected = identity
                self._poll_now = True
                self._slot.cond.notify_all()

    def set_rotation(self, rotation: Rotation) -> None:
        if rotation == self._rotation:
            return
        self._rotation = rotation
        if self._display is not None:
            self._replace_display(self._display.link)

    def set_reserved(self, reserved: Reserved | None) -> None:
        if reserved == self._reserved:
            return
        self._reserved = reserved
        if self._display is not None:
            self._replace_display(self._display.link)

    # --- what setup and `devices` use ---------------------------------------------------------

    def candidates(self, selected: Identity | None) -> list[Candidate]:
        return candidates(selected, list_present(self._comports), self._platform)

    def open(self, identity: Identity, rotation: Rotation) -> OpenedDisplay:
        """A standalone display on `identity`, for setup's test frame. Raises when it cannot."""
        target = self._find(identity, list_present(self._comports))
        if target is None:
            raise LinkError("turing display not found")
        if self._platform in USB_PLATFORMS and not self._libusb():
            raise LinkError("turing display needs libusb")
        link = TuringLink(
            self._open_port(target, self._platform), sleep=self._sleep, monotonic=self._monotonic
        )
        try:
            link.handshake()
        except Exception:
            link.close()
            raise
        return StandaloneDisplay(link, rotation)

    # --- writer thread ------------------------------------------------------------------------

    def step(self) -> None:
        """One round of the writer: poll when due, then send what is pending."""
        with self._slot.cond:
            due = self._poll_now or self._monotonic() >= self._next_poll
            self._poll_now = False
            selected = self._selected
        if due:
            self._next_poll = self._monotonic() + self._poll_interval
            self._poll(selected)
        pending = self._slot.take()
        link = self._link
        if pending is None or link is None:
            return
        try:
            link.send(*pending)
        except Exception as exc:
            _log.warning("turing display write failed: %s", type(exc).__name__)
            self._lose()

    def _run(self) -> None:
        while True:
            with self._slot.cond:
                wait = max(0.0, self._next_poll - self._monotonic())
                self._slot.cond.wait_for(
                    lambda: self._stopping or self._poll_now or self._slot.has_pending(), wait
                )
                if self._stopping:
                    break
            self.step()
        self._shutdown_link()

    def _poll(self, selected: Identity | None) -> None:
        if selected is None:
            if self._link is not None:
                self._lose()
            return
        try:
            present = list_present(self._comports)
        except Exception:
            if not self._list_failed:
                self._list_failed = True
                _log.warning("turing display listing failed")
            return
        self._list_failed = False
        ours = [p.identity for p in present if supported(p)]
        found = match(selected, ours)
        if found.kind == "ambiguous" and not self._ambiguous:
            _log.warning(
                "turing display ambiguous: two identical screens and no location in the config"
            )
        self._ambiguous = found.kind == "ambiguous"
        target = self._find(selected, present)
        if target is None:
            if self._link is not None:
                self._lose()
            return
        if self._link is not None:
            if target.identity == self._link_identity:
                return
            self._lose()  # the same screen on another port: start over there
        self._connect(target)

    def _find(self, selected: Identity, present: Sequence[Present]) -> Present | None:
        ours = [p for p in present if supported(p)]
        found = match(selected, [p.identity for p in ours])
        if found.kind != "found":
            return None
        return next(p for p in ours if p.identity == found.identity)

    def _connect(self, target: Present) -> None:
        if self._platform in USB_PLATFORMS and not self._libusb():
            if not self._warned_libusb:
                self._warned_libusb = True
                _log.warning("turing display needs libusb")
                self._say(t("turing.libusbMissing", self._loc))
            return  # never the serial port here: it garbles frames, and they would count
        try:
            link = TuringLink(
                self._open_port(target, self._platform),
                sleep=self._sleep,
                monotonic=self._monotonic,
                min_gap=self._min_gap,
            )
        except Exception as exc:
            self._open_failure(exc)
            return
        try:
            answered = link.handshake()
        except Exception as exc:
            link.close()
            self._open_failure(exc)
            return
        self._open_failed = False
        if answered:
            _log.info("hello answered")
        else:
            _log.info("hello not answered")
        _log.info("turing display connected")
        self._link, self._link_identity = link, target.identity
        with self._slot.cond:
            self._gen += 1
            gen = self._gen
        self._slot.set_link(gen)
        self._signal(self._link_up, gen)

    def _open_failure(self, exc: Exception) -> None:
        if not self._open_failed:
            self._open_failed = True
            _log.warning("turing display could not be opened: %s", type(exc).__name__)

    def _lose(self) -> None:
        link, self._link, self._link_identity = self._link, None, None
        if link is not None:
            link.close()
            _log.info("turing display disconnected")
        with self._slot.cond:
            self._gen += 1
            gen = self._gen
        self._slot.set_link(None)
        self._signal(self._link_lost, gen)

    def _shutdown_link(self) -> None:
        link, self._link, self._link_identity = self._link, None, None
        self._slot.set_link(None)
        if link is None:
            return
        with contextlib.suppress(Exception):
            link.dim()  # an approval frame must not look live after the daemon exits
        link.close()
        _log.info("turing display disconnected")

    def _signal(self, fn: Callable[[int], None], gen: int) -> None:
        call_soon = self._call_soon
        if call_soon is not None:
            call_soon(fn, gen)

    # --- loop thread, from the writer's signals ------------------------------------------------

    def _link_up(self, gen: int) -> None:
        if self._host is None or gen != self._gen:
            return  # stopped, or the link changed again since
        if self._platform in EXPERIMENTAL_ON and not self._warned_experimental:
            self._warned_experimental = True
            _log.warning(
                "turing display is experimental on macOS: it talks to the screen over raw USB;"
                " the virtual display is the supported screen"
            )
            self._say(t("turing.experimentalMac", self._loc))
        self._replace_display(gen)

    def _link_lost(self, gen: int) -> None:
        display, host = self._display, self._host
        if display is None or host is None or display.link >= gen:
            return
        display.dead = True
        self._display = None
        host.detach_display(display)

    def _replace_display(self, gen: int) -> None:
        host = self._host
        if host is None:
            return
        old = self._display
        if old is not None:
            old.dead = True
            host.detach_display(old)
        self._display = TuringDisplay(self._slot, gen, self._rotation, self._reserved)
        host.attach_display(self._display)

    @staticmethod
    def _loop_call_soon() -> CallSoon:
        loop = asyncio.get_running_loop()

        def call_soon(fn: Callable[..., None], *args: object) -> None:
            with contextlib.suppress(RuntimeError):  # the loop closed while we were stopping
                loop.call_soon_threadsafe(fn, *args)

        return call_soon
