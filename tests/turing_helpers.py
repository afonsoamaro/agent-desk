"""Fakes and decoders for the Turing screen tests."""

from agent_desk.core.displays import Box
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
