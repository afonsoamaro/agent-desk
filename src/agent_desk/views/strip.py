"""The binding strip: what each key does, drawn along the bottom of a view.

Shared by every view and by the system frames. Plain colored text, a divider above, the knob
hint on the right. When the labels of a locale do not fit one row the strip shortens the hint,
then flows onto a second row; it never clips.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from PIL import ImageDraw

from agent_desk.theme import Theme
from agent_desk.views.fonts import font

Tone = Literal["success", "destructive", "muted"]


@dataclass(frozen=True, slots=True)
class Binding:
    key: str
    label: str
    tone: Tone


def _color(theme: Theme, tone: Tone) -> str:
    palette = theme.palette
    return {
        "success": palette.success,
        "destructive": palette.destructive,
        "muted": palette.muted_foreground,
    }[tone]


def draw_strip(
    draw: ImageDraw.ImageDraw,
    theme: Theme,
    size: tuple[int, int],
    bindings: Sequence[Binding],
    hint: str,
    hint_short: str,
) -> int:
    """Draw the strip at the bottom of the frame and return the y of its divider."""
    width, height = size
    space, fonts = theme.material.spacing, theme.font_sizes
    regular, bold = font("regular", fonts.small), font("bold", fonts.small)
    row_height = fonts.small + space.xs
    available = width - 2 * space.md

    def item_width(b: Binding) -> float:
        return bold.getlength(b.key) + regular.getlength(f" {b.label}")

    items = sum(item_width(b) for b in bindings)
    rows, gap, shown_hint = 2, space.sm, hint
    for candidate_gap in (space.md, space.sm):
        for candidate_hint in (hint, hint_short):
            used = items + candidate_gap * max(0, len(bindings) - 1)
            used += regular.getlength(candidate_hint) + (space.md if bindings else 0)
            if used <= available:
                rows, gap, shown_hint = 1, candidate_gap, candidate_hint
                break
        if rows == 1:
            break
    top = height - space.sm - rows * row_height - space.sm
    draw.line((space.md, top, width - space.md, top), fill=theme.palette.border)
    y = top + space.sm
    x = float(space.md)
    for b in bindings:
        color = _color(theme, b.tone)
        draw.text((x, y), b.key, font=bold, fill=color)
        draw.text((x + bold.getlength(b.key), y), f" {b.label}", font=regular, fill=color)
        x += item_width(b) + gap
    hint_y = y if rows == 1 else y + row_height
    hint_x = width - space.md - regular.getlength(shown_hint)
    draw.text((hint_x, hint_y), shown_hint, font=regular, fill=theme.palette.muted_foreground)
    return top
