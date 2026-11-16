"""The contract of a display: a surface that shows the engine's frames.

`DisplayProbe` is the part of a physical display driver that setup needs: list what is plugged
in, and open one device at a rotation to show it a test frame.
"""

from typing import TYPE_CHECKING, Literal, Protocol, runtime_checkable

from agent_desk.core.devices import DeviceLister, Identity

if TYPE_CHECKING:
    from PIL.Image import Image

# (left, top, right, bottom), the same convention as `Image.getbbox()`: right and bottom are
# exclusive.
Box = tuple[int, int, int, int]


class Display(Protocol):
    """A physical or virtual screen.

    `size` is what the display shows, already rotated: the engine renders at exactly that size
    and never rotates. `push` always receives the whole frame; `region` is the box that changed
    since the previous push, or `None` for "all of it". A display that cannot update a part
    sets `supports_partial` to False and then always receives `None`.
    """

    name: str
    size: tuple[int, int]
    supports_partial: bool

    def push(self, image: Image, region: Box | None) -> None: ...


# Degrees clockwise the driver turns what it is pushed. The same values as `[display] rotation`.
Rotation = Literal[0, 90, 180, 270]


class OpenedDisplay(Display, Protocol):
    """A display opened by a probe. `close` releases the device; calling it twice is harmless."""

    def close(self) -> None: ...


@runtime_checkable
class DisplayProbe(DeviceLister, Protocol):
    """A physical display driver as setup sees it.

    `open` returns the device with `identity` turned by `rotation`: its `size` is already the
    rotated one, and the driver rotates every pushed frame itself, so the caller never does.
    It raises when the device is gone or cannot be opened.
    """

    def open(self, identity: Identity, rotation: Rotation) -> OpenedDisplay: ...
