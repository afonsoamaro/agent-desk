"""A reserved area: a corner of a physical panel that must show no information.

A cheap screen can have a dead or stained spot. `Reserved` names it in the panel's own terms: a
corner and a size in pixels, as seen at `rotation = 0` (landscape, 480x320). Those values never
change with `rotation`, because the spot belongs to the glass. At rotation `r` the spot is the
rotation-0 box turned `r` degrees clockwise, the same way the mounting turns.

The frame keeps its full size and every view draws around the spot as a notch (`views.notch`).
A view that draws in it anyway falls back to dropping one whole band (the rows or the columns
that hold it) and drawing in what is left, the content box. `MIN_CONTENT` is the smallest
content box that still shows a request with its three key labels in every locale; config
refuses an area that leaves less, which also guarantees that an element too wide to sit beside
the notch always fits clear of its rows. Boxes
use the convention of `core.displays.Box`: right and bottom are exclusive. Pure, no Pillow.
"""

from dataclasses import dataclass
from typing import Literal, get_args

from agent_desk.core.displays import Box, Rotation

Corner = Literal["top-left", "top-right", "bottom-left", "bottom-right"]
CORNERS: tuple[Corner, ...] = get_args(Corner)

# The frame at rotation 0, the reference the sizes are measured in. The same as the landscape
# size in `views.orientation.SIZES`; repeated here so the core does not import a view module.
LANDSCAPE = (480, 320)

# Measured: the approval strip with its three key labels takes 232 px in en, 264 in pt-BR and
# 280 in es (labels, gaps and margins); 288 keeps one more small margin. 240 tall holds the
# header, at least three body rows, the quota row and a two-row strip.
MIN_CONTENT = (288, 240)


@dataclass(frozen=True, slots=True)
class Reserved:
    """A corner of the panel and its size in pixels, as seen at rotation 0."""

    corner: Corner
    width: int
    height: int


def _turn_once(box: Box, size: tuple[int, int]) -> tuple[Box, tuple[int, int]]:
    """`box` of a frame of `size` after turning the frame 90 degrees clockwise."""
    left, top, right, bottom = box
    _, height = size
    return (height - bottom, left, height - top, right), (size[1], size[0])


def frame_size_at(rotation: Rotation) -> tuple[int, int]:
    """The frame size at `rotation` for a panel whose rotation-0 frame is `LANDSCAPE`."""
    return LANDSCAPE if rotation in (0, 180) else (LANDSCAPE[1], LANDSCAPE[0])


def frame_box(reserved: Reserved, rotation: Rotation, size: tuple[int, int]) -> Box:
    """Where the reserved spot lies in a frame of `size` drawn at `rotation`."""
    reference = size if rotation in (0, 180) else (size[1], size[0])
    width, height = reference
    w, h = min(reserved.width, width), min(reserved.height, height)
    left = 0 if reserved.corner.endswith("left") else width - w
    top = 0 if reserved.corner.startswith("top") else height - h
    box: Box = (left, top, left + w, top + h)
    current = reference
    for _ in range(rotation // 90):
        box, current = _turn_once(box, current)
    return box


def content_box(size: tuple[int, int], box: Box) -> Box | None:
    """The part of the frame a view is drawn in: the frame minus the rows or the columns that
    hold `box`. Of the two, only those at least `MIN_CONTENT` count, and the larger one wins,
    the rows on a tie (the strip keeps the whole width). None when neither fits."""
    width, height = size
    left, top, right, bottom = box
    rows: Box = (0, bottom, width, height) if top == 0 else (0, 0, width, top)
    columns: Box = (right, 0, width, height) if left == 0 else (0, 0, left, height)
    best: Box | None = None
    best_area = -1
    for candidate in (rows, columns):
        w, h = candidate[2] - candidate[0], candidate[3] - candidate[1]
        if w < MIN_CONTENT[0] or h < MIN_CONTENT[1]:
            continue
        if w * h > best_area:
            best, best_area = candidate, w * h
    return best


def fits(reserved: Reserved) -> bool:
    """True when every rotation keeps a content box of at least `MIN_CONTENT`."""
    rotations: tuple[Rotation, ...] = (0, 90, 180, 270)
    for rotation in rotations:
        size = frame_size_at(rotation)
        if content_box(size, frame_box(reserved, rotation, size)) is None:
            return False
    return True
