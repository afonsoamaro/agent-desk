"""Draws the usage view. The only module here that touches Pillow drawing.

Layout: a header (view name, period) over a divider, a summary of cells (total tokens, input,
output, cache, sessions, cost), one row per project (name, a bar relative to the largest, tokens,
sessions), the update time, and the binding strip along the bottom. The summary flows onto a
second row when a locale's words or the money do not fit one row; the project rows show as many
projects as fit (at most five) and fold the rest into `+N more`. Every color, size and spacing
comes from the theme, and every project name is made fully visible before it is laid out.
"""

from typing import Literal

from PIL import Image, ImageDraw, ImageFont

from agent_desk.core.displays import Box
from agent_desk.i18n import t
from agent_desk.theme import Theme
from agent_desk.views.contract import Bindings, with_knob_hint
from agent_desk.views.fonts import font
from agent_desk.views.notch import span, touches_top
from agent_desk.views.numbers import (
    format_compact,
    format_count,
    format_money,
    format_time,
)
from agent_desk.views.quota import Quota, Resets, compact_width, draw_block, draw_compact
from agent_desk.views.quota import slot as quota_slot
from agent_desk.views.strip import Binding, draw_strip
from agent_desk.views.text import columns_for, fit_text, sanitize, wrap_chars
from agent_desk.views.usage.model import Period, ProjectUsage, Totals, UsageModel

Notice = Literal["empty.today", "empty.week", "loading", "unavailable"]

MAX_ROWS = 5
MIN_BAR = 40  # narrowest bar column worth drawing, in pixels


def usage_bindings(period: Period, loc: str | None) -> Bindings:
    """The strip of the usage view: the active period is green. One definition, used by the
    frame and by the live view, so what is on screen and what the keys do cannot drift apart."""
    return with_knob_hint(
        (
            Binding("1", t("usage.key.today", loc), "success" if period == "today" else "muted"),
            Binding("2", t("usage.key.week", loc), "success" if period == "week" else "muted"),
            Binding("3", t("usage.key.none", loc), "muted"),
        ),
        loc,
    )


def _cells(totals: Totals, loc: str | None) -> list[tuple[str, str]]:
    cells = [
        (t("usage.total.tokens", loc), format_compact(totals.tokens, loc)),
        (t("usage.total.input", loc), format_compact(totals.input_tokens, loc)),
        (t("usage.total.output", loc), format_compact(totals.output_tokens, loc)),
        (t("usage.total.cache", loc), format_compact(totals.cache_read_tokens, loc)),
        (t("usage.total.sessions", loc), format_count(totals.sessions, loc)),
    ]
    if totals.cost is not None:
        cells.append((t("usage.total.cost", loc), format_money(totals.cost, loc)))
    return cells


def _draw_summary(
    draw: ImageDraw.ImageDraw,
    theme: Theme,
    size: tuple[int, int],
    y: int,
    cells: list[tuple[str, str]],
    notch: Box | None = None,
) -> int:
    """Flow the cells left to right, wrapping when one would pass the right edge of its row,
    which is the margin, or the notch when the row meets it."""
    palette, space, fonts = theme.palette, theme.material.spacing, theme.font_sizes
    label_font, value_font = font("regular", fonts.small), font("bold", fonts.body)
    row_height = fonts.small + fonts.body + space.sm
    left, right = span(size, notch, y, y + row_height, space.md, space.sm)
    x: float = left
    for label, value in cells:
        cell = max(label_font.getlength(label), value_font.getlength(value))
        if x > left and x + cell > right:
            y += row_height
            left, right = span(size, notch, y, y + row_height, space.md, space.sm)
            x = left
        draw.text((x, y), label, font=label_font, fill=palette.muted_foreground)
        draw.text((x, y + fonts.small + 2), value, font=value_font, fill=palette.foreground)
        x += cell + space.md
    return y + row_height


def _clean(projects: tuple[ProjectUsage, ...], face: ImageFont.FreeTypeFont) -> list[ProjectUsage]:
    return [
        ProjectUsage(sanitize(p.name, face), max(0, p.tokens), max(0, p.sessions)) for p in projects
    ]


def _draw_rows(
    draw: ImageDraw.ImageDraw,
    theme: Theme,
    size: tuple[int, int],
    y: int,
    bottom: int,
    projects: list[ProjectUsage],
    loc: str | None,
    notch: Box | None = None,
) -> None:
    palette, space, fonts = theme.palette, theme.material.spacing, theme.font_sizes
    face = font("regular", fonts.small)
    row = fonts.small + space.sm
    ranked = sorted(projects, key=lambda p: (-p.tokens, p.name))
    fit = max(0, int((bottom - y) // row))
    shown = min(MAX_ROWS, len(ranked), fit)
    if shown < len(ranked) and shown + 1 > fit:
        shown = max(0, fit - 1)  # keep a line for `+N more`
    visible = ranked[:shown]
    tokens_text = [format_compact(p.tokens, loc) for p in visible]
    sessions_text = [format_count(p.sessions, loc) for p in visible]
    tokens_w = max((face.getlength(s) for s in tokens_text), default=0.0)
    sessions_w = max((face.getlength(s) for s in sessions_text), default=0.0)
    largest = max((p.tokens for p in ranked), default=0)
    inset = (fonts.small - fonts.small // 2) // 2
    for p, tok, ses in zip(visible, tokens_text, sessions_text, strict=True):
        # each row has the room beside the notch when it meets it: the numbers stay right-aligned
        # to that room and the bar takes what is left
        left, right = span(size, notch, y, y + row, space.md, space.sm)
        name_w = min(
            max((face.getlength(q.name) for q in visible), default=0.0), (right - left) * 0.34
        )
        bar_w = (right - left) - name_w - tokens_w - sessions_w - 3 * space.sm
        if bar_w < MIN_BAR:
            name_w = max(0.0, name_w - (MIN_BAR - bar_w))
            bar_w = MIN_BAR
        bar_left = left + name_w + space.sm
        tokens_right = right - sessions_w - space.sm
        color = palette.foreground if p.tokens else palette.muted_foreground
        draw.text((left, y), fit_text(p.name, face, name_w), font=face, fill=color)
        track = (
            round(bar_left),
            y + inset + 1,
            round(bar_left + bar_w),
            y + fonts.small - inset - 1,
        )
        draw.rectangle(track, fill=palette.muted)
        if p.tokens and largest:
            filled = max(1, round(p.tokens / largest * (track[2] - track[0] + 1)))  # inclusive
            draw.rectangle(
                (track[0], track[1], track[0] + filled - 1, track[3]), fill=palette.primary
            )
        draw.text((tokens_right - face.getlength(tok), y), tok, font=face, fill=color)
        draw.text((right - face.getlength(ses), y), ses, font=face, fill=palette.muted_foreground)
        y += row
    if shown < len(ranked):
        left, right = span(size, notch, y, y + row, space.md, space.sm)
        more = fit_text(t("usage.more", loc, count=len(ranked) - shown), face, right - left)
        draw.text((left, y), more, font=face, fill=palette.warning)


def render_usage(
    model: UsageModel | None,
    size: tuple[int, int],
    theme: Theme,
    loc: str | None = None,
    quota: Quota | None = None,
    *,
    notice: Notice = "empty.today",
    period: Period = "today",
    resets: Resets | None = None,
    notch: Box | None = None,
) -> Image.Image:
    """Draw a frame at any display size. With no model the frame is one centred `notice` (the
    empty day or week, the data still loading, no transcripts), and the strip marks `period`.

    With a `quota`, the row above the strip carries the compact indicator on the right (the
    update time moves to the left of that row) and the complete block sits under the summary;
    the project rows keep whatever height is left, by their capacity rule. With `resets` the
    block also says when each window resets (the live view passes them).

    With a `notch` (frame coordinates) every row draws in the room it has beside the notch, and
    a title row that does not fit beside a top notch starts below it."""
    width, _ = size
    palette, space, fonts = theme.palette, theme.material.spacing, theme.font_sizes
    image = Image.new("RGB", size, palette.background)
    draw = ImageDraw.Draw(image)
    regular, bold = font("regular", fonts.small), font("bold", fonts.small)
    row = fonts.small + space.xs
    period = model.period if model is not None else period

    strip = usage_bindings(period, loc)
    strip_top = draw_strip(draw, theme, size, strip.keys, strip.hint, strip.hint_short, notch)
    quota_row = strip_top - row

    title = t("usage.title", loc)
    period_name = t(f"usage.period.{period}", loc)
    title_y = space.sm
    left, right = span(size, notch, title_y, title_y + row, space.md, space.sm)
    needed = bold.getlength(title) + space.md + regular.getlength(period_name)
    if notch is not None and touches_top(notch) and right - left < needed:
        title_y = notch[3] + space.sm  # below the notch, where the row has the full width
        left, right = span(size, notch, title_y, title_y + row, space.md, space.sm)
    draw.text((left, title_y), title, font=bold, fill=palette.primary)
    draw.text(
        (left + bold.getlength(title) + space.md, title_y),
        period_name,
        font=regular,
        fill=palette.muted_foreground,
    )
    y = title_y + row + space.sm
    left, right = span(size, notch, y, y + 1, space.md, space.sm)
    draw.line((left, y, right, y), fill=palette.border)
    y += space.sm

    if model is None:
        if quota is not None:
            strip_top = draw_compact(draw, theme, size, strip_top, quota, loc, None, notch)
        big = font("regular", fonts.title)
        line_height = fonts.title + space.xs
        top, lines = _notice_rows(
            t(f"usage.{notice}", loc), big, size, notch, y, strip_top, line_height, theme
        )
        for text, left, right in lines:
            draw.text(
                ((left + right - big.getlength(text)) / 2, top),
                text,
                font=big,
                fill=palette.muted_foreground,
            )
            top += line_height
        return image

    clock = format_time(model.updated_at, loc)
    updated = t("usage.updated", loc, time=clock)
    slot_left, _, slot_right, _ = quota_slot(size, strip_top, theme, notch)
    if quota is not None:
        # The indicator keeps its short form and the update time takes the rest: the sentence,
        # else the bare time, else nothing. A time is never cut, a partial one would be wrong.
        room = slot_right - slot_left - compact_width(quota, loc, theme, labeled=False) - space.md
        fitting = [text for text in (updated, clock) if regular.getlength(text) <= room]
        updated = fitting[0] if fitting else ""
    updated_w = regular.getlength(updated)
    if quota is None:
        updated_x = slot_right - updated_w
    else:
        updated_x = slot_left
        room = slot_right - slot_left - updated_w - space.md
        draw_compact(draw, theme, size, strip_top, quota, loc, room, notch)
    draw.text((updated_x, quota_row), updated, font=regular, fill=palette.muted_foreground)
    y = _draw_summary(draw, theme, size, y, _cells(model.totals, loc), notch) + space.xs
    if quota is not None:
        y = draw_block(draw, theme, width, y, quota, loc, resets, notch) + space.xs
    _draw_rows(
        draw,
        theme,
        size,
        y,
        strip_top - row - space.sm,
        _clean(model.projects, regular),
        loc,
        notch,
    )
    return image


def _notice_rows(
    text: str,
    face: ImageFont.FreeTypeFont,
    size: tuple[int, int],
    notch: Box | None,
    y: int,
    bottom: int,
    line_height: int,
    theme: Theme,
) -> tuple[float, list[tuple[str, int, int]]]:
    """The notice centered between `y` and `bottom`, one x range per row. Where the block sits
    decides which rows meet the notch, and which rows meet it decides the wrap width, so the wrap
    narrows until the block stops growing."""
    space = theme.material.spacing
    columns = columns_for(face, size[0] - 2 * space.md)
    while True:
        lines = wrap_chars(text, columns)
        top = y + (bottom - y - line_height * len(lines)) / 2
        ranges = [
            span(
                size,
                notch,
                top + i * line_height,
                top + (i + 1) * line_height,
                space.md,
                space.sm,
            )
            for i in range(len(lines))
        ]
        narrowest = columns_for(face, min(r - lo for lo, r in ranges))
        if narrowest >= columns:
            return top, [(ln, lo, r) for ln, (lo, r) in zip(lines, ranges, strict=True)]
        columns = narrowest
