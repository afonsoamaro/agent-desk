"""A live link to one screen: the open sequence, paced frame writes, the dim on the way out.

The link writes through a `Transport` (raw USB on macOS, the serial port elsewhere, a fake in
tests), so nothing here imports pyusb or pyserial. One transfer at a time: the header, then the
pixels in chunks of whole rows, and at least `min_gap` between the end of one transfer and the
start of the next.
"""

import time
from collections.abc import Callable
from typing import Protocol

from PIL import Image

from agent_desk.core.displays import Box
from agent_desk.displays.turing.protocol import (
    BYTES_PER_PIXEL,
    COMMAND_LENGTH,
    NATIVE_SIZE,
    bitmap_header,
    brightness,
    hello,
    packet_chunks,
    rgb565,
    row_chunks,
)

MIN_GAP = 0.05  # cheap insurance: the raw USB path needed none in the spike
HELLO_TIMEOUT = 0.5
LEVEL = 0.88  # the MIT source's level
WHOLE: Box = (0, 0, *NATIVE_SIZE)


class LinkError(Exception):
    """The screen could not be opened, written or read. The message is fixed text."""


class Transport(Protocol):
    """Bytes to and from one screen. Every failure raises `LinkError`."""

    chunk_bytes: int
    packet_bytes: int | None  # USB: chunks are whole packets; None: chunks are whole rows

    def write(self, data: bytes) -> None: ...

    def read(self, size: int, timeout: float) -> bytes: ...

    def close(self) -> None: ...


class TuringLink:
    def __init__(
        self,
        transport: Transport,
        *,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        min_gap: float = MIN_GAP,
    ) -> None:
        self._transport = transport
        self._sleep = sleep
        self._monotonic = monotonic
        self._min_gap = min_gap
        self._last_end: float | None = None
        self._closed = False

    def handshake(self) -> bool:
        """HELLO, then brightness. True when the screen answered HELLO (the reply is not read)."""
        self._transport.write(hello())
        answered = bool(self._transport.read(COMMAND_LENGTH, HELLO_TIMEOUT))
        self._transport.write(brightness(LEVEL))
        self._last_end = self._monotonic()
        return answered

    def send(self, native: Image.Image, box: Box | None) -> None:
        """Write `box` of the native frame (None: all of it) as one paced transfer."""
        window = WHOLE if box is None else box
        header = bitmap_header(window)  # refuses a window outside the panel before any write
        left, _, right, _ = window
        payload = rgb565(native.crop(window))
        self._pace()
        self._transport.write(header)
        row = (right - left) * BYTES_PER_PIXEL
        size, packet = self._transport.chunk_bytes, self._transport.packet_bytes
        if packet is None:
            chunks = row_chunks(payload, row, size)
        else:
            chunks = packet_chunks(payload, size, packet)
        for chunk in chunks:
            self._transport.write(chunk)
        self._last_end = self._monotonic()

    def dim(self) -> None:
        self._pace()
        self._transport.write(brightness(0.0))
        self._last_end = self._monotonic()

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._transport.close()

    def _pace(self) -> None:
        if self._last_end is None:
            return
        wait = self._last_end + self._min_gap - self._monotonic()
        if wait > 0:
            self._sleep(wait)
