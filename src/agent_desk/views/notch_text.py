"""Wrapping text into rows that each have their own room beside a notch (see `views.notch`).

A block of text taller than the gap between the notch's rows has rows with different widths: the
rows that meet the notch are narrower. The block is wrapped at the narrowest row it crosses, so a
row never has to be cut, and each row keeps its own span for alignment. Pure apart from the font
metrics.
"""

from PIL import ImageFont

from agent_desk.core.displays import Box
from agent_desk.views.notch import span
from agent_desk.views.text import columns_for, wrap_chars


def wrap_in_spans(
    text: str,
    face: ImageFont.FreeTypeFont,
    top: float,
    line_height: int,
    size: tuple[int, int],
    notch: Box | None,
    margin: int,
    vertical: int,
) -> list[tuple[str, int, int]]:
    """Wrap `text` for rows of `line_height` pixels starting at `top`; each row comes with the x
    range it may draw in. The wrap width is the narrowest span among the rows used, found by
    wrapping again until the number of rows stops growing. Without a notch every row spans the
    width between the margins, so the result is `wrap_chars` at that width."""

    def spans(count: int) -> list[tuple[int, int]]:
        return [
            span(size, notch, top + i * line_height, top + (i + 1) * line_height, margin, vertical)
            for i in range(count)
        ]

    columns = columns_for(face, size[0] - 2 * margin)
    rows = wrap_chars(text, columns)
    while True:
        ranges = spans(len(rows))
        narrowest = columns_for(face, min(right - left for left, right in ranges))
        if narrowest >= columns:
            return [(row, left, right) for row, (left, right) in zip(rows, ranges, strict=True)]
        columns = narrowest
        rows = wrap_chars(text, columns)
