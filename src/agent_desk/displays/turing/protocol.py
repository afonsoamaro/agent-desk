# Protocol encoding adapted from usb-lcd-dashboard (MIT):
#   https://github.com/viktorkav/usb-lcd-dashboard
#   read at commit 6f2470c5779c1ffaeed01fb83ac6d067c5698835 (shared.py, "Screen driver")
#
# MIT License
#
# Copyright (c) 2026 ViktorKav
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
"""The Turing 3.5" screen's wire format: commands and pixels. Pure: no port, no clock.

A command is 6 bytes: four 10-bit fields packed big-end first, then the opcode. Only the three
opcodes the MIT source uses can be built; cheap firmware does unknown things with unknown
commands. Pixels are RGB565, little-endian, by truncation, row-major inside the window.
"""

from collections.abc import Sequence

import numpy as np
from PIL import Image

from agent_desk.core.displays import Box

HELLO = 0x45
SET_BRIGHTNESS = 0x6E
DISPLAY_BITMAP = 0xC5
OPCODES = frozenset({HELLO, SET_BRIGHTNESS, DISPLAY_BITMAP})

NATIVE_SIZE = (320, 480)  # the panel is portrait
FIELD_MAX = 1023  # 10 bits
COMMAND_LENGTH = 6
BYTES_PER_PIXEL = 2


def command(x: int, y: int, ex: int, ey: int, opcode: int) -> bytes:
    """One 6-byte command. Raises ValueError for a field outside 0..1023 or another opcode."""
    if opcode not in OPCODES:
        raise ValueError("opcode not allowed")
    for field in (x, y, ex, ey):
        if not 0 <= field <= FIELD_MAX:
            raise ValueError("field out of range")
    return bytes(
        (
            x >> 2,
            ((x & 3) << 6) | (y >> 4),
            ((y & 15) << 4) | (ex >> 6),
            ((ex & 63) << 2) | (ey >> 8),
            ey & 0xFF,
            opcode,
        )
    )


def hello() -> bytes:
    return bytes([HELLO] * COMMAND_LENGTH)


def brightness(level: float) -> bytes:
    """Brightness from 0.0 (dark) to 1.0. The panel takes it inverted: a lower value is brighter."""
    if not 0.0 <= level <= 1.0:
        raise ValueError("brightness out of range")
    return command(255 - int(level * 255), 0, 0, 0, SET_BRIGHTNESS)


def bitmap_header(box: Box) -> bytes:
    """The header for a native window. `box` has exclusive ends; the wire takes inclusive ones."""
    left, top, right, bottom = box
    width, height = NATIVE_SIZE
    if not (0 <= left < right <= width and 0 <= top < bottom <= height):
        raise ValueError("window outside the panel")
    return command(left, top, right - 1, bottom - 1, DISPLAY_BITMAP)


def rgb565(image: Image.Image) -> bytes:
    """The image's pixels as RGB565 little-endian, row-major. Truncates, never rounds."""
    rgb = np.asarray(image.convert("RGB"), dtype=np.uint16)
    red, green, blue = rgb[..., 0] >> 3, rgb[..., 1] >> 2, rgb[..., 2] >> 3
    packed = (red << 11) | (green << 5) | blue
    return packed.astype("<u2").tobytes()


def packet_chunks(payload: bytes, chunk_bytes: int, packet: int) -> Sequence[bytes]:
    """The payload cut into chunks that are whole USB packets; only the last may be short.

    On raw USB a transfer that ends in a short packet makes the panel lose its place in the
    window: a partial window whose chunks were not packet-aligned drew as a staircase.
    """
    if chunk_bytes < packet or chunk_bytes % packet:
        raise ValueError("chunk is not whole packets")
    return [payload[i : i + chunk_bytes] for i in range(0, len(payload), chunk_bytes)]


def row_chunks(payload: bytes, row_bytes: int, chunk_bytes: int) -> Sequence[bytes]:
    """The payload cut into chunks of whole rows: as many as fit in `chunk_bytes`, at least one."""
    if row_bytes <= 0 or len(payload) % row_bytes:
        raise ValueError("payload is not whole rows")
    step = max(1, chunk_bytes // row_bytes) * row_bytes
    return [payload[i : i + step] for i in range(0, len(payload), step)]
