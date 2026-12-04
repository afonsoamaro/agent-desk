"""Rotation in software: from the frame the engine renders to the panel's native portrait frame.

`rotation` is `[display] rotation`. 0 is landscape (480x320, the default, like the virtual
display), 90 portrait, 180 and 270 their flipped variants. The frame is turned clockwise by
`(90 - rotation) % 360` degrees to reach native, so rotation 0 is the mounting where the panel's
native top is on the physical left. A changed box maps with the same turn. Pure Pillow, no I/O.
"""

from PIL import Image

from agent_desk.core.displays import Box, Rotation
from agent_desk.displays.turing.protocol import NATIVE_SIZE
from agent_desk.views.orientation import SIZES

# Clockwise turn in degrees -> the Pillow transpose that does it.
_TRANSPOSE: dict[int, Image.Transpose | None] = {
    0: None,
    90: Image.Transpose.ROTATE_270,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}


def turn(rotation: Rotation) -> int:
    """Degrees clockwise that take a frame at `rotation` to the native frame."""
    return (90 - rotation) % 360


def frame_size(rotation: Rotation) -> tuple[int, int]:
    """The size the engine renders at for this rotation."""
    return SIZES["landscape"] if rotation in (0, 180) else SIZES["portrait"]


def to_native(image: Image.Image, rotation: Rotation) -> Image.Image:
    """The frame turned to the panel's native orientation."""
    transpose = _TRANSPOSE[turn(rotation)]
    native = image if transpose is None else image.transpose(transpose)
    if native.size != NATIVE_SIZE:
        raise ValueError("frame does not fit the panel")
    return native


def native_box(box: Box, size: tuple[int, int], rotation: Rotation) -> Box:
    """Where `box` of a frame of `size` lands on the native frame. Exclusive ends both sides."""
    left, top, right, bottom = box
    width, height = size
    degrees = turn(rotation)
    if degrees == 90:
        return (height - bottom, left, height - top, right)
    if degrees == 180:
        return (width - right, height - bottom, width - left, height - top)
    if degrees == 270:
        return (top, width - right, bottom, width - left)
    return box
