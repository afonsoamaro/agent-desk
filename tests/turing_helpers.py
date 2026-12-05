"""Fakes and decoders for the Turing screen tests."""

from dataclasses import dataclass, field

from PIL import Image

from agent_desk.core.displays import Box, Display
from agent_desk.displays.turing.link import LinkError
from agent_desk.displays.turing.ports import PRODUCT_ID, SERIAL, VENDOR_ID, Present
from agent_desk.displays.turing.protocol import (
    BYTES_PER_PIXEL,
    COMMAND_LENGTH,
    DISPLAY_BITMAP,
)

Decoded = tuple[int, Box | None, bytes]


def header_box(header: bytes) -> Box:
    """The exclusive native box a 6-byte bitmap header names."""
    b0, b1, b2, b3, b4, _ = header
    x = (b0 << 2) | (b1 >> 6)
    y = ((b1 & 0x3F) << 4) | (b2 >> 4)
    ex = ((b2 & 0x0F) << 6) | (b3 >> 2)
    ey = ((b3 & 0x03) << 8) | b4
    return (x, y, ex + 1, ey + 1)


def decode_stream(data: bytes) -> list[Decoded]:
    """Split written bytes into `(opcode, box, payload)`: a bitmap carries its box and pixels."""
    out: list[Decoded] = []
    i = 0
    while i < len(data):
        head = data[i : i + COMMAND_LENGTH]
        if len(head) < COMMAND_LENGTH:
            raise AssertionError("truncated command")
        i += COMMAND_LENGTH
        if head[-1] != DISPLAY_BITMAP:
            out.append((head[-1], None, head))
            continue
        box = header_box(head)
        size = (box[2] - box[0]) * (box[3] - box[1]) * BYTES_PER_PIXEL
        payload = data[i : i + size]
        if len(payload) < size:
            raise AssertionError("truncated bitmap")
        i += size
        out.append((DISPLAY_BITMAP, box, payload))
    return out


# --- fakes ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class FakePort:
    """A pyserial `ListPortInfo` as the listing reads it."""

    device: str = "/dev/cu.usbmodemUSB35INCHIPSV21"
    vid: int | None = VENDOR_ID
    pid: int | None = PRODUCT_ID
    serial_number: str | None = SERIAL
    location: str | None = "20-2.1"
    product: str | None = "USB35INCHIPSV2"


class FakeTransport:
    """Records every write. `fail_after(n)` raises `LinkError` once n bytes went through."""

    def __init__(
        self, chunk_bytes: int = 2560, reply: bytes = b"", packet_bytes: int | None = None
    ) -> None:
        self.chunk_bytes = chunk_bytes
        self.packet_bytes = packet_bytes
        self.writes: list[bytes] = []
        self.closed = 0
        self.reply = reply
        self._fail_at: int | None = None

    def fail_after(self, n: int) -> None:
        self._fail_at = n

    @property
    def data(self) -> bytes:
        return b"".join(self.writes)

    def write(self, data: bytes) -> None:
        if self._fail_at is not None and len(self.data) + len(data) > self._fail_at:
            raise LinkError("turing display write failed")
        self.writes.append(bytes(data))

    def read(self, size: int, timeout: float) -> bytes:
        return self.reply[:size]

    def close(self) -> None:
        self.closed += 1


@dataclass
class Opener:
    """The driver's `open_port`: hands out fresh fake transports and records each open."""

    opened: list[tuple[Present, str]] = field(default_factory=list)
    transports: list[FakeTransport] = field(default_factory=list)
    fail: Exception | None = None
    reply: bytes = b""

    def __call__(self, present: Present, platform: str) -> FakeTransport:
        if self.fail is not None:
            raise self.fail
        self.opened.append((present, platform))
        transport = FakeTransport(reply=self.reply)
        self.transports.append(transport)
        return transport

    @property
    def last(self) -> FakeTransport:
        return self.transports[-1]


class FakeDisplayHost:
    """Attaches like the view host: a whole frame at once, and records what it was given."""

    def __init__(self) -> None:
        self.attached: list[Display] = []
        self.detached: list[Display] = []
        self.failed: list[Exception] = []

    def attach_display(self, display: Display) -> None:
        self.attached.append(display)
        try:
            display.push(Image.new("RGB", display.size, (10, 20, 30)), None)
        except Exception as exc:
            self.failed.append(exc)

    def detach_display(self, display: Display) -> None:
        self.detached.append(display)

    @property
    def current(self) -> Display | None:
        live = [d for d in self.attached if d not in self.detached]
        return live[-1] if live else None


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds
