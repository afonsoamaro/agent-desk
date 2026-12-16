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
number, never alone. The values and their texts live in `quota_text.py` (no Pillow); this module
draws them. Frames take the numbers as an argument; the host passes them (FN-18).
"""

import datetime
import math
from typing import Literal

from PIL import ImageDraw

from agent_desk.core.displays import Box
from agent_desk.i18n import t
from agent_desk.theme import Theme
from agent_desk.views.fonts import font
from agent_desk.views.notch import span
from agent_desk.views.numbers import format_percent, format_time
from agent_desk.views.quota_text import (
    CRITICAL_AT,
    WARN_AT,
    Quota,
    Segment,
    State,
    compact_text,
    quota_sentence,
    segments,
    state,
)
from agent_desk.views.quota_text import value as _value

__all__ = [
    "CRITICAL_AT",
    "Resets",
    "MOCK",
    "MOCK_STATES",
    "WARN_AT",
    "Quota",
    "Segment",
    "State",
    "block_height",
    "color",
    "compact_text",
    "compact_width",
    "draw_block",
    "draw_compact",
    "quota_sentence",
    "reset_text",
    "row_height",
    "segments",
    "slot",
    "state",
]


def color(theme: Theme, of: State | Literal["label"]) -> str:
    palette = theme.palette
    return {
        "normal": palette.foreground,
        "warning": palette.warning,
        "critical": palette.destructive,
        "none": palette.muted_foreground,
        "label": palette.muted_foreground,
    }[of]


def row_height(theme: Theme) -> int:
    return theme.font_sizes.small + theme.material.spacing.xs


def slot(
    size: tuple[int, int], strip_top: int, theme: Theme, notch: Box | None = None
) -> tuple[int, int, int, int]:
    """The reserved row, edges inclusive: the width between the margins (or beside `notch`),
    right above the strip divider. The compact element never draws outside it. The right edge is
    the margin itself: right-aligned text ends at the margin, and the antialiasing of its last
    glyph can reach that one column, as the strip's hint does."""
    space = theme.material.spacing
    top = strip_top - row_height(theme)
    left, right = span(size, notch, top, strip_top, space.md, space.sm)
    return (left, top, right, strip_top - 1)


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
    notch: Box | None = None,
) -> int:
    """Draw the compact element right-aligned on the row above the strip; return the row's top,
    which is where the view's content now has to end.

    `room` is the width the element may use (the whole row by default, beside `notch` when the
    row meets it); the labeled form is drawn when it fits, the short one otherwise.
    """
    x0, y0, x1, _ = slot(size, strip_top, theme, notch)
    room = x1 - x0 if room is None else min(room, x1 - x0)
    labeled = compact_width(quota, loc, theme, labeled=True) <= room
    face = font("regular", theme.font_sizes.small)
    pieces = segments(quota, loc, labeled=labeled)
    x = x1 - sum(face.getlength(text) for text, _ in pieces)
    for text, of in pieces:
        draw.text((x, y0), text, font=face, fill=color(theme, of))
        x += face.getlength(text)
    return y0


Resets = tuple[datetime.datetime | None, datetime.datetime | None]  # local times, session, week
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def block_height(theme: Theme, *, resets: bool = False) -> int:
    rows = theme.font_sizes.small + theme.material.spacing.sm
    if resets:
        rows += theme.font_sizes.small + theme.material.spacing.xs
    return 2 * rows


def reset_text(moment: datetime.datetime, loc: str | None, *, with_day: bool) -> str:
    """`resets 14:32` for the session window, `resets Fri 09:00` for the week."""
    when = format_time(moment.time(), loc)
    if with_day:
        when = f"{t(f'quota.day.{_DAYS[moment.weekday()]}', loc)} {when}"
    return t("quota.resets", loc, when=when)


def draw_block(
    draw: ImageDraw.ImageDraw,
    theme: Theme,
    width: int,
    y: int,
    quota: Quota,
    loc: str | None,
    resets: Resets | None = None,
    notch: Box | None = None,
) -> int:
    """The complete form: one labeled bar per window, the percent on the right. Returns the y
    under the block.

    With `resets` (the live view; the owner's choice at the FN-18 gate), each bar has a line
    under it saying when the window resets. The line's room is kept even when a time is not
    known, so the rows below never move."""
    palette, space, fonts = theme.palette, theme.material.spacing, theme.font_sizes
    face = font("regular", fonts.small)
    rows = ((t("quota.session", loc), quota.session), (t("quota.week", loc), quota.week))
    label_w = max(face.getlength(label) for label, _ in rows)
    value_w = max(face.getlength(format_percent(100, loc)), face.getlength(t("quota.none", loc)))
    inset = (fonts.small - fonts.small // 2) // 2
    whens = (None, None) if resets is None else resets
    bar_height = fonts.small + space.sm
    if resets is not None:
        bar_height += fonts.small + space.xs
    for (label, percent), when, with_day in zip(rows, whens, (False, True), strict=True):
        # the rows of this bar, its reset line included, take the span beside `notch`
        left, right = span((width, 0), notch, y, y + bar_height, space.md, space.sm)
        bar_left, bar_right = left + label_w + space.sm, right - value_w - space.sm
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
            filled = round(percent / 100 * (track[2] - track[0] + 1))  # edges inclusive
            if filled:
                draw.rectangle(
                    (track[0], track[1], track[0] + filled - 1, track[3]), fill=color(theme, of)
                )
        draw.text((right - face.getlength(text), y), text, font=face, fill=color(theme, of))
        if resets is not None:
            y += fonts.small + space.xs
            if when is not None:
                line = reset_text(when, loc, with_day=with_day)
                draw.text((track[0], y), line, font=face, fill=palette.muted_foreground)
        y += fonts.small + space.sm
    return y


# Mock values for the previews: no data is read anywhere in this module.
MOCK = Quota(25, 68)  # normal and warning
MOCK_STATES: dict[str, Quota] = {
    "quota-none": Quota(None, None),
    "quota-low": Quota(0, 0),
    "quota-full": Quota(100, 100),
}
