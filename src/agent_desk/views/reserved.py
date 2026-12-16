"""Drawing a frame around a reserved area (see `core.reserved`).

Views draw around the reserved box themselves (`ViewState.notch`, `views.notch`), and `clear`
checks they did. `place` is the fallback for a view that does not: it draws the view in the
content box and leaves the rest of the frame, the reserved spot included, as plain background,
so the view lays itself out for the smaller size and nothing is painted over. With no reserved
area it returns the view's own frame untouched.
"""

from collections.abc import Callable

from PIL import Image

from agent_desk.core.displays import Box
from agent_desk.core.reserved import content_box


def place(
    size: tuple[int, int],
    box: Box | None,
    background: str,
    draw: Callable[[tuple[int, int]], Image.Image],
) -> Image.Image:
    """A frame of `size` with `draw` laid out in the content box left by `box`."""
    if box is None:
        return draw(size)
    content = content_box(size, box)
    if content is None:  # config validation refuses such an area; never draw into it
        raise ValueError("reserved area leaves no room")
    left, top, right, bottom = content
    inner = draw((right - left, bottom - top))
    if inner.size != (right - left, bottom - top):
        raise ValueError("frame size")
    frame = Image.new("RGB", size, background)
    frame.paste(inner if inner.mode == "RGB" else inner.convert("RGB"), (left, top))
    return frame


def mark(image: Image.Image, box: Box, color: str) -> None:
    """Fill `box` with `color`, to show where the reserved area falls (setup only)."""
    image.paste(color, box)


def clear(image: Image.Image, box: Box, background: str) -> bool:
    """True when every pixel of `box` in `image` is `background`."""
    colors = image.crop(box).convert("RGB").getcolors(maxcolors=_area(box))
    if colors is None:
        return False
    return {color for _, color in colors} == {Image.new("RGB", (1, 1), background).getpixel((0, 0))}


def _area(box: Box) -> int:
    return max(1, (box[2] - box[0]) * (box[3] - box[1]))
