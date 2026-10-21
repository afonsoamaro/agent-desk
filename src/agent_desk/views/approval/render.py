"""Draws the approval view. The only module here that touches Pillow drawing.

Layout: a one-line header (counter, session, task, waiting time) over a divider, the command in
a highlighted card, and the binding strip along the bottom. Portrait cannot fit the header on one
line, so the task moves to a second row. Every color, size and spacing comes from the theme.
"""

from dataclasses import replace

from PIL import Image, ImageDraw, ImageFont

from agent_desk.i18n import t
from agent_desk.theme import Theme
from agent_desk.views.approval.content import format_age
from agent_desk.views.approval.layout import layout_body
from agent_desk.views.approval.model import SIZES, ApprovalModel, Orientation
from agent_desk.views.fonts import Weight, font
from agent_desk.views.strip import Binding, draw_strip
from agent_desk.views.text import columns_for, fit_text, sanitize, wrap_chars

Segment = tuple[str, str]  # (text, color)


def _bindings(model: ApprovalModel | None, loc: str | None) -> tuple[Binding, ...]:
    if model is None:
        return ()
    if model.confirming:
        return (
            Binding("1", t("approval.key.confirm", loc), "success"),
            Binding("2", t("approval.key.back", loc), "muted"),
        )
    return (
        Binding("1", t("approval.key.allow", loc), "success"),
        Binding("2", t("approval.key.deny", loc), "destructive"),
        Binding("3", t("approval.key.terminal", loc), "muted"),
    )


def _draw_header(
    draw: ImageDraw.ImageDraw,
    model: ApprovalModel,
    orientation: Orientation,
    theme: Theme,
    loc: str | None,
) -> int:
    """Draw the header and its divider; return the y where the content starts."""
    width = SIZES[orientation][0]
    palette, space, fonts = theme.palette, theme.material.spacing, theme.font_sizes
    bold, regular = font("bold", fonts.small), font("regular", fonts.small)
    row = fonts.small + space.xs
    left, right = space.md, width - space.md
    counter = t("approval.counter", loc, index=model.index, count=model.count)
    age = t("approval.waiting", loc, age=format_age(model.age_seconds))
    age_x = right - regular.getlength(age)
    y = space.sm

    draw.text((left, y), counter, font=bold, fill=palette.primary)
    x = left + bold.getlength(counter) + space.md
    session = fit_text(model.session_label, bold, max(0.0, age_x - space.sm - x))
    draw.text((x, y), session, font=bold, fill=palette.foreground)
    draw.text((age_x, y), age, font=regular, fill=palette.muted_foreground)
    x += bold.getlength(session)

    if model.description:
        if orientation == "landscape":
            room = age_x - space.sm - x - regular.getlength(" · ")
            if room > regular.getlength("…"):
                task = fit_text(model.description, regular, room)
                draw.text((x, y), " · ", font=regular, fill=palette.muted_foreground)
                draw.text(
                    (x + regular.getlength(" · "), y),
                    task,
                    font=regular,
                    fill=palette.muted_foreground,
                )
        else:
            y += row
            task = fit_text(model.description, regular, right - left)
            draw.text((left, y), task, font=regular, fill=palette.muted_foreground)
    y += row + space.sm
    draw.line((left, y, right, y), fill=palette.border)
    return y + space.sm


def _line_segments(text: str, style: str, first: bool, theme: Theme) -> list[Segment]:
    palette = theme.palette
    if style == "shell" and first:
        return [("$ ", palette.primary), (text[2:], palette.foreground)]
    if style == "diff":
        if text.startswith("+ "):
            return [(text, palette.success)]
        if text.startswith("- "):
            return [(text, palette.destructive)]
    return [(text, palette.foreground)]


def _clean(model: ApprovalModel, face: ImageFont.FreeTypeFont) -> ApprovalModel:
    """Every string that came from the agent is made fully visible before it is laid out."""

    def one(text: str) -> str:
        return sanitize(text, face)

    return replace(
        model,
        session_label=one(model.session_label),
        tool_name=one(model.tool_name),
        description=None if model.description is None else one(model.description),
        target=None if model.target is None else one(model.target),
        body=tuple(one(line) for line in model.body),
        suggestion=None
        if model.suggestion is None
        else tuple(one(line) for line in model.suggestion),
    )


def render(
    model: ApprovalModel | None, orientation: Orientation, theme: Theme, loc: str | None = None
) -> Image.Image:
    size = SIZES[orientation]
    width, height = size
    palette, space, fonts = theme.palette, theme.material.spacing, theme.font_sizes
    image = Image.new("RGB", size, palette.background)
    draw = ImageDraw.Draw(image)
    regular = font("regular", fonts.small)
    row = fonts.small + space.xs

    if model is not None:
        model = _clean(model, regular)
    hint = f"◀▶ {t('approval.knob.next', loc)}"
    strip_top = draw_strip(draw, theme, size, _bindings(model, loc), hint, "◀▶")

    if model is None:
        title = font("regular", fonts.title)
        message = wrap_chars(t("approval.empty", loc), columns_for(title, width - 2 * space.md))
        line_height = fonts.title + space.xs
        y = (strip_top - line_height * len(message)) / 2
        for text in message:
            x = (width - title.getlength(text)) / 2
            draw.text((x, y), text, font=title, fill=palette.muted_foreground)
            y += line_height
        return image

    content_top = _draw_header(draw, model, orientation, theme, loc)
    # Pillow rectangles include their last pixel, so the right edge is one short of the margin.
    card = (space.sm, content_top, width - space.sm - 1, strip_top - space.sm)
    draw.rounded_rectangle(card, radius=theme.material.radius, fill=palette.muted)
    x0, x1 = card[0] + space.sm, card[2] - space.sm
    columns = columns_for(regular, x1 - x0)
    y = card[1] + space.sm
    rows_fit = max(1, int((card[3] - space.sm - y) // row))

    pinned: list[tuple[str, str, Weight]] = []
    if model.confirming:
        pinned.append((t("approval.confirm.title", loc), palette.warning, "bold"))
        body_lines: tuple[str, ...] = model.suggestion or ()
        kind = "text"
    else:
        if model.kind != "shell":
            pinned.append((model.tool_name, palette.primary, "bold"))
            if model.target:
                pinned.extend(
                    (r, palette.foreground, "regular") for r in wrap_chars(model.target, columns)
                )
        body_lines = model.body
        kind = model.kind
    if kind == "shell":
        body_lines = tuple(
            [f"$ {body_lines[0]}"] + [f"  {line}" for line in body_lines[1:]]
            if body_lines
            else ["$ "]
        )

    for text, color, weight in pinned:
        draw.text((x0, y), text, font=font(weight, fonts.small), fill=color)
        y += row
    shown = layout_body(
        body_lines,
        columns,
        max(1, rows_fit - len(pinned)),
        model.scroll,
        lambda n: t("approval.overflow", loc, count=n),
    )
    for i, text in enumerate(shown.visible):
        # only the first wrapped row of a shell command carries the prompt
        segments = _line_segments(
            text, kind, first=(i == 0 and shown.hidden_above == 0), theme=theme
        )
        x = float(x0)
        for part, color in segments:
            draw.text((x, y), part, font=regular, fill=color)
            x += regular.getlength(part)
        y += row
    for text in shown.indicator:
        draw.text((x0, y), text, font=regular, fill=palette.warning)
        y += row
    return image
