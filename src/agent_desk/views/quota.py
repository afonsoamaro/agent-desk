"""The quota indicator: how much of the agent's allowance is already used, on every frame.

Two percentages, the session window and the week, each 0 to 100 and growing toward the limit.
Every view draws them through this module, in two forms:

- **compact**: one row right above the strip divider, right-aligned (the owner's choice at the
  PP-05 gate). `sessão 25% · semana 68%` where the row has room, `25% / 68%` where it does not.
  The row is reserved whenever a frame is drawn with a quota, data or not, so nothing shifts
  when the numbers appear or vanish;
- **complete**: two labeled bars, on the usage view only.

A value outside 0..100, or anything that is not an integer, is "no data" and draws `-` muted:
a broken source never prints a number it did not mean. The state color always comes with the
number, never alone. Where the numbers come from is FN-18's job; frames take them as an argument.
"""

import math
from dataclasses import dataclass
from typing import Literal

from PIL import ImageDraw

from agent_desk.i18n import t
from agent_desk.theme import Theme
from agent_desk.views.fonts import font
from agent_desk.views.numbers import format_percent

WARN_AT = 60  # used from here on is a warning (owner's value at the PP-05 gate)
CRITICAL_AT = 75  # used from here on is critical

State = Literal["normal", "warning", "critical", "none"]
Segment = tuple[str, State | Literal["label"]]


@dataclass(frozen=True, slots=True)
class Quota:
    """Percent of the allowance used: the session window and the week. None is no data."""

    session: int | None = None
    week: int | None = None

    @classmethod
    def of(cls, session: object, week: object) -> Quota:
        """A quota from untrusted values: anything but an integer in 0..100 becomes None."""
        return cls(_percent(session), _percent(week))


def _percent(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100:
        return None
    return value


def state(percent: int | None) -> State:
    if percent is None:
        return "none"
    if percent >= CRITICAL_AT:
        return "critical"
    if percent >= WARN_AT:
        return "warning"
    return "normal"


def color(theme: Theme, of: State | Literal["label"]) -> str:
    palette = theme.palette
    return {
        "normal": palette.foreground,
        "warning": palette.warning,
        "critical": palette.destructive,
        "none": palette.muted_foreground,
        "label": palette.muted_foreground,
    }[of]


def _value(percent: int | None, loc: str | None) -> Segment:
    text = t("quota.none", loc) if percent is None else format_percent(percent, loc)
    return text, state(percent)


def segments(quota: Quota, loc: str | None, *, labeled: bool) -> list[Segment]:
    """The compact text as colored pieces: labels and separators muted, each value by state."""
    session, week = _value(quota.session, loc), _value(quota.week, loc)
    if not labeled:
        return [session, (" / ", "label"), week]
    return [
        (f"{t('quota.session', loc)} ", "label"),
        session,
        (" · ", "label"),
        (f"{t('quota.week', loc)} ", "label"),
        week,
    ]


def row_height(theme: Theme) -> int:
    return theme.font_sizes.small + theme.material.spacing.xs


def slot(size: tuple[int, int], strip_top: int, theme: Theme) -> tuple[int, int, int, int]:
    """The reserved row, edges inclusive: the width between the margins, right above the strip
    divider. The compact element never draws outside it. The right edge is the margin itself:
    right-aligned text ends at the margin, and the antialiasing of its last glyph can reach that
    one column, as the strip's hint does."""
    space = theme.material.spacing
    return (space.md, strip_top - row_height(theme), size[0] - space.md, strip_top - 1)


def compact_width(quota: Quota, loc: str | None, theme: Theme, *, labeled: bool) -> float:
    face = font("regular", theme.font_sizes.small)
    return sum(face.getlength(text) for text, _ in segments(quota, loc, labeled=labeled))


def draw_compact(
    draw: ImageDraw.ImageDraw,
    theme: Theme,
    size: tuple[int, int],
    strip_top: int,
    quota: Quota,
    loc: str | None,
    room: float | None = None,
) -> int:
    """Draw the compact element right-aligned on the row above the strip; return the row's top,
    which is where the view's content now has to end.

    `room` is the width the element may use (the whole row by default); the labeled form is
    drawn when it fits, the short one otherwise.
    """
    space = theme.material.spacing
    x0, y0, x1, _ = slot(size, strip_top, theme)
    room = x1 - x0 if room is None else room
    labeled = compact_width(quota, loc, theme, labeled=True) <= room
    face = font("regular", theme.font_sizes.small)
    pieces = segments(quota, loc, labeled=labeled)
    x = size[0] - space.md - sum(face.getlength(text) for text, _ in pieces)
    for text, of in pieces:
        draw.text((x, y0), text, font=face, fill=color(theme, of))
        x += face.getlength(text)
    return y0


def block_height(theme: Theme) -> int:
    return 2 * (theme.font_sizes.small + theme.material.spacing.sm)


def draw_block(
    draw: ImageDraw.ImageDraw, theme: Theme, width: int, y: int, quota: Quota, loc: str | None
) -> int:
    """The complete form: one labeled bar per window, the percent on the right. Returns the y
    under the block."""
    palette, space, fonts = theme.palette, theme.material.spacing, theme.font_sizes
    face = font("regular", fonts.small)
    rows = ((t("quota.session", loc), quota.session), (t("quota.week", loc), quota.week))
    left, right = space.md, width - space.md
    label_w = max(face.getlength(label) for label, _ in rows)
    value_w = max(face.getlength(format_percent(100, loc)), face.getlength(t("quota.none", loc)))
    bar_left, bar_right = left + label_w + space.sm, right - value_w - space.sm
    inset = (fonts.small - fonts.small // 2) // 2
    for label, percent in rows:
        text, of = _value(percent, loc)
        draw.text((left, y), label, font=face, fill=palette.muted_foreground)
        track = (
            math.ceil(bar_left),
            y + inset + 1,
            math.floor(bar_right),
            y + fonts.small - inset - 1,
        )
        draw.rectangle(track, fill=palette.muted)
        if percent:
            span = round(percent / 100 * (track[2] - track[0] + 1))  # edges inclusive
            if span:
                draw.rectangle(
                    (track[0], track[1], track[0] + span - 1, track[3]), fill=color(theme, of)
                )
        draw.text((right - face.getlength(text), y), text, font=face, fill=color(theme, of))
        y += fonts.small + space.sm
    return y


# Mock values for the previews: no data is read anywhere in this module.
MOCK = Quota(25, 68)  # normal and warning
MOCK_STATES: dict[str, Quota] = {
    "quota-none": Quota(None, None),
    "quota-low": Quota(0, 0),
    "quota-full": Quota(100, 100),
}
