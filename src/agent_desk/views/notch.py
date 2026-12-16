"""Laying a row out around a notch: the reserved box in a corner of the frame (see
`core.reserved`).

A frame with a reserved area keeps its full size; the area becomes a notch every view draws
around. A row that does not reach the notch's rows has the whole width between the margins; a
row beside it has the width on the other side, with the same margin kept from the notch as from
the frame edge. An element whose minimum width does not fit beside the notch moves clear of its
rows instead (above a bottom notch, below a top one). Boxes use the convention of
`core.displays.Box`: right and bottom are exclusive. Pure, no Pillow.
"""

from agent_desk.core.displays import Box


def overlaps(notch: Box | None, top: float, bottom: float, vertical: int) -> bool:
    """True when a row from `top` to `bottom` (exclusive) meets `notch` grown by `vertical`
    pixels above and below."""
    if notch is None:
        return False
    return top < notch[3] + vertical and bottom > notch[1] - vertical


def span(
    size: tuple[int, int],
    notch: Box | None,
    top: float,
    bottom: float,
    margin: int,
    vertical: int,
) -> tuple[int, int]:
    """The x range, right exclusive, a row from `top` to `bottom` may draw in: `margin` from the
    frame edges and from the notch, when the row meets the notch grown by `vertical`."""
    width = size[0]
    if notch is None or not overlaps(notch, top, bottom, vertical):
        return margin, width - margin
    if notch[0] == 0:
        return notch[2] + margin, width - margin
    return margin, notch[0] - margin


def touches_top(notch: Box | None) -> bool:
    return notch is not None and notch[1] == 0


def touches_bottom(notch: Box | None, height: int) -> bool:
    return notch is not None and notch[3] == height
