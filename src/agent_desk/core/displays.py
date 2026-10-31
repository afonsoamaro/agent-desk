"""The contract of a display: a surface that shows the engine's frames."""

from typing import TYPE_CHECKING, Protocol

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
