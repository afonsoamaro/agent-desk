"""The binding strip: what each key does, drawn along the bottom of a view.

Shared by every view and by the system frames. Plain colored text, a divider above, the knob
hint on the right. When the labels of a locale do not fit one row the strip shortens the hint,
then flows onto a second row; it never clips.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from PIL import ImageDraw

from agent_desk.core.displays import Box
from agent_desk.theme import Theme
from agent_desk.views.fonts import font
from agent_desk.views.notch import span, touches_bottom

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
    notch: Box | None = None,
) -> int:
    """Draw the strip at the bottom of the frame and return the y of its divider.

    Beside a bottom `notch` the strip takes the width the notch leaves; when its keys or its hint
    do not fit there even on two rows, it sits at the full width right above the notch."""
    width, height = size
    space, fonts = theme.material.spacing, theme.font_sizes
    regular, bold = font("regular", fonts.small), font("bold", fonts.small)
    row_height = fonts.small + space.xs

    def item_width(b: Binding) -> float:
        return bold.getlength(b.key) + regular.getlength(f" {b.label}")

    items = sum(item_width(b) for b in bindings)

    def arrange(left: int, right: int) -> tuple[int, float, str, bool]:
        """Rows, gap and hint for the room from `left` to `right`, and whether it all fits."""
        available = right - left
        for candidate_gap in (space.md, space.sm):
            for candidate_hint in (hint, hint_short):
                used = items + candidate_gap * max(0, len(bindings) - 1)
                used += regular.getlength(candidate_hint) + (space.md if bindings else 0)
                if used <= available:
                    return 1, candidate_gap, candidate_hint, True
        keys = items + space.sm * max(0, len(bindings) - 1)
        return 2, space.sm, hint, keys <= available and regular.getlength(hint) <= available

    bottom = height
    left, right = space.md, width - space.md
    rows, gap, shown_hint, _ = arrange(left, right)
    if notch is not None and touches_bottom(notch, height):
        tall = height - space.sm - 2 * row_height - space.sm
        beside = span(size, notch, tall, height, space.md, space.sm)
        rows, gap, shown_hint, fits = arrange(*beside)
        if fits:
            left, right = beside
        else:
            bottom = notch[1] - space.sm
            rows, gap, shown_hint, _ = arrange(left, right)
    top = bottom - space.sm - rows * row_height - space.sm
    draw.line((left, top, right, top), fill=theme.palette.border)
    y = top + space.sm
    x = float(left)
    for b in bindings:
        color = _color(theme, b.tone)
        draw.text((x, y), b.key, font=bold, fill=color)
        draw.text((x + bold.getlength(b.key), y), f" {b.label}", font=regular, fill=color)
        x += item_width(b) + gap
    hint_y = y if rows == 1 else y + row_height
    hint_x = right - regular.getlength(shown_hint)
    draw.text((hint_x, hint_y), shown_hint, font=regular, fill=theme.palette.muted_foreground)
    return top
