"""Display orientation and the frame size each one renders at. Shared by every view and by the
system frames, so none of them owns it."""

from typing import Literal

Orientation = Literal["landscape", "portrait"]

SIZES: dict[Orientation, tuple[int, int]] = {
    "landscape": (480, 320),
    "portrait": (320, 480),
}


def orientation_of(size: tuple[int, int]) -> Orientation:
    """A frame at least as wide as it is tall is landscape."""
    width, height = size
    return "landscape" if width >= height else "portrait"
