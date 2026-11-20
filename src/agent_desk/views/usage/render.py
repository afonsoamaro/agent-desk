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

from agent_desk.i18n import t
from agent_desk.theme import Theme
from agent_desk.views.contract import Bindings, with_knob_hint
from agent_desk.views.fonts import font
from agent_desk.views.numbers import (
    format_compact,
    format_count,
    format_money,
    format_time,
)
from agent_desk.views.quota import Quota, Resets, draw_block, draw_compact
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
    draw: ImageDraw.ImageDraw, theme: Theme, width: int, y: int, cells: list[tuple[str, str]]
) -> int:
    """Flow the cells left to right, wrapping when one would pass the right margin."""
    palette, space, fonts = theme.palette, theme.material.spacing, theme.font_sizes
    label_font, value_font = font("regular", fonts.small), font("bold", fonts.body)
    left, right = space.md, width - space.md
    x: float = left
    row_height = fonts.small + fonts.body + space.sm
    for label, value in cells:
        cell = max(label_font.getlength(label), value_font.getlength(value))
        if x > left and x + cell > right:
            x, y = left, y + row_height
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
    width: int,
    y: int,
    bottom: int,
    projects: list[ProjectUsage],
    loc: str | None,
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
    left, right = space.md, width - space.md
    tokens_text = [format_compact(p.tokens, loc) for p in visible]
    sessions_text = [format_count(p.sessions, loc) for p in visible]
    tokens_w = max((face.getlength(s) for s in tokens_text), default=0.0)
    sessions_w = max((face.getlength(s) for s in sessions_text), default=0.0)
    name_w = min(max((face.getlength(p.name) for p in visible), default=0.0), (right - left) * 0.34)
    bar_w = (right - left) - name_w - tokens_w - sessions_w - 3 * space.sm
    if bar_w < MIN_BAR:
        name_w = max(0.0, name_w - (MIN_BAR - bar_w))
        bar_w = MIN_BAR
    bar_left = left + name_w + space.sm
    tokens_right = right - sessions_w - space.sm
    largest = max((p.tokens for p in ranked), default=0)
    inset = (fonts.small - fonts.small // 2) // 2
    for p, tok, ses in zip(visible, tokens_text, sessions_text, strict=True):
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
            span = max(1, round(p.tokens / largest * (track[2] - track[0] + 1)))  # edges inclusive
            draw.rectangle(
                (track[0], track[1], track[0] + span - 1, track[3]), fill=palette.primary
            )
        draw.text((tokens_right - face.getlength(tok), y), tok, font=face, fill=color)
        draw.text((right - face.getlength(ses), y), ses, font=face, fill=palette.muted_foreground)
        y += row
    if shown < len(ranked):
        more = t("usage.more", loc, count=len(ranked) - shown)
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
) -> Image.Image:
    """Draw a frame at any display size. With no model the frame is one centred `notice` (the
    empty day or week, the data still loading, no transcripts), and the strip marks `period`.

    With a `quota`, the row above the strip carries the compact indicator on the right (the
    update time moves to the left of that row) and the complete block sits under the summary;
    the project rows keep whatever height is left, by their capacity rule. With `resets` the
    block also says when each window resets (the live view passes them)."""
    width, _ = size
    palette, space, fonts = theme.palette, theme.material.spacing, theme.font_sizes
    image = Image.new("RGB", size, palette.background)
    draw = ImageDraw.Draw(image)
    regular, bold = font("regular", fonts.small), font("bold", fonts.small)
    row = fonts.small + space.xs
    period = model.period if model is not None else period

    strip = usage_bindings(period, loc)
    strip_top = draw_strip(draw, theme, size, strip.keys, strip.hint, strip.hint_short)
    quota_row = strip_top - row

    title = t("usage.title", loc)
    draw.text((space.md, space.sm), title, font=bold, fill=palette.primary)
    draw.text(
        (space.md + bold.getlength(title) + space.md, space.sm),
        t(f"usage.period.{period}", loc),
        font=regular,
        fill=palette.muted_foreground,
    )
    y = space.sm + row + space.sm
    draw.line((space.md, y, width - space.md, y), fill=palette.border)
    y += space.sm

    if model is None:
        if quota is not None:
            strip_top = draw_compact(draw, theme, size, strip_top, quota, loc)
        big = font("regular", fonts.title)
        lines = wrap_chars(t(f"usage.{notice}", loc), columns_for(big, width - 2 * space.md))
        line_height = fonts.title + space.xs
        top = y + (strip_top - y - line_height * len(lines)) / 2
        for text in lines:
            x = (width - big.getlength(text)) / 2
            draw.text((x, top), text, font=big, fill=palette.muted_foreground)
            top += line_height
        return image

    updated = t("usage.updated", loc, time=format_time(model.updated_at, loc))
    updated_w = regular.getlength(updated)
    if quota is None:
        updated_x = width - space.md - updated_w
    else:
        updated_x = space.md
        room = width - 2 * space.md - updated_w - space.md
        draw_compact(draw, theme, size, strip_top, quota, loc, room)
    draw.text((updated_x, quota_row), updated, font=regular, fill=palette.muted_foreground)
    y = _draw_summary(draw, theme, width, y, _cells(model.totals, loc)) + space.xs
    if quota is not None:
        y = draw_block(draw, theme, width, y, quota, loc, resets) + space.xs
    _draw_rows(
        draw, theme, width, y, strip_top - row - space.sm, _clean(model.projects, regular), loc
    )
    return image
