"""Draws the approval view. The only module here that touches Pillow drawing.

Layout: a one-line header (counter, session, task, waiting time) over a divider, the command in
a highlighted card, and the binding strip along the bottom. Portrait cannot fit the header on one
line, so the task moves to a second row. Every color, size and spacing comes from the theme.
"""

from dataclasses import dataclass, replace

from PIL import Image, ImageDraw, ImageFont

from agent_desk.i18n import t
from agent_desk.theme import Theme
from agent_desk.views.approval.content import format_age
from agent_desk.views.approval.layout import Line, layout_body
from agent_desk.views.approval.model import ApprovalModel
from agent_desk.views.contract import KNOB, Bindings, with_knob_hint
from agent_desk.views.fonts import font
from agent_desk.views.orientation import SIZES, Orientation, orientation_of
from agent_desk.views.quota import Quota, draw_compact
from agent_desk.views.strip import Binding, draw_strip
from agent_desk.views.text import columns_for, fit_text, sanitize, wrap_chars

Segment = tuple[str, str]  # (text, color)


GUTTER_COLUMNS = 2
CONTINUATION = "↪"
BOLD_STYLES = frozenset({"tool", "heading"})


def _style_colors(theme: Theme) -> dict[str, str]:
    palette = theme.palette
    return {
        "plain": palette.foreground,
        "prompt": palette.foreground,
        "add": palette.success,
        "remove": palette.destructive,
        "tool": palette.primary,
        "target": palette.foreground,
        "option": palette.warning,
        "heading": palette.warning,
    }


def _lines(model: ApprovalModel, loc: str | None) -> list[Line]:
    """Everything the card shows, as one list of logical lines (styles fixed here, once)."""
    if model.confirming:
        heading = [Line(t("approval.confirm.title", loc), "heading")]
        return heading + [Line(text) for text in model.suggestion or ()]
    lines: list[Line] = []
    if model.kind != "shell":
        lines.append(Line(model.tool_name, "tool"))
    if model.target:
        lines.append(Line(model.target, "target"))
    lines.extend(Line(text, "option") for text in model.extras)
    for index, text in enumerate(model.body):
        if model.kind == "shell":
            lines.append(Line(text, "prompt" if index == 0 else "plain"))
        elif model.kind == "diff" and text.startswith("+ "):
            lines.append(Line(text, "add"))
        elif model.kind == "diff" and text.startswith("- "):
            lines.append(Line(text, "remove"))
        else:
            lines.append(Line(text))
    return lines


def approval_bindings(
    *, has_request: bool, confirming: bool, loc: str | None, offered: bool = False
) -> Bindings:
    """The strip of the approval view. The one place it is defined: `render_frame` draws it and
    the live view reports it, so what is on screen and what the keys do cannot drift apart.

    `offered`: the whole card is on screen and the request has a rule that can be always allowed,
    so the knob hint says the next press offers it. While confirming, the knob only cancels."""
    if not has_request:
        return with_knob_hint((), loc)
    keys: tuple[Binding, ...]
    if confirming:
        keys = (
            Binding("1", t("approval.key.confirm", loc), "success"),
            Binding("2", t("approval.key.back", loc), "muted"),
        )
        return Bindings(keys, f"{KNOB} {t('approval.knob.cancel', loc)}", KNOB)
    keys = (
        Binding("1", t("approval.key.allow", loc), "success"),
        Binding("2", t("approval.key.deny", loc), "destructive"),
        Binding("3", t("approval.key.terminal", loc), "muted"),
    )
    if offered:
        hint = f"{KNOB} {t('approval.knob.next', loc)} · ● {t('approval.knob.always', loc)}"
        return Bindings(keys, hint, f"{KNOB} · ●")
    return with_knob_hint(keys, loc)


def _draw_header(
    draw: ImageDraw.ImageDraw,
    model: ApprovalModel,
    size: tuple[int, int],
    theme: Theme,
    loc: str | None,
) -> int:
    """Draw the header and its divider; return the y where the content starts."""
    width = size[0]
    orientation = orientation_of(size)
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
        extras=tuple(one(line) for line in model.extras),
        suggestion=None
        if model.suggestion is None
        else tuple(one(line) for line in model.suggestion),
    )


@dataclass(frozen=True, slots=True)
class RenderedFrame:
    image: Image.Image
    hidden_below: int  # rows of the card that did not fit; 0 when everything is visible
    offered: bool = False  # the strip on this frame says the knob press offers "always allow"


def render(
    model: ApprovalModel | None,
    orientation: Orientation,
    theme: Theme,
    loc: str | None = None,
    quota: Quota | None = None,
) -> Image.Image:
    return render_frame(model, SIZES[orientation], theme, loc, quota).image


def render_frame(
    model: ApprovalModel | None,
    size: tuple[int, int],
    theme: Theme,
    loc: str | None = None,
    quota: Quota | None = None,
) -> RenderedFrame:
    """Draw a frame at any display size, and say how much of the card did not fit.

    A request with a rule to offer gets the "always" hint on its strip only when the whole card is
    on screen. The strip's height can depend on its hint, and the card's on the strip, so such a
    frame is drawn with the plain hint first and with the "always" hint only when that still
    leaves nothing hidden.

    With a `quota`, the row right above the strip holds the quota indicator and the card ends
    above it; without one (until FN-18 wires the numbers) the frame is as before."""
    if model is not None and model.offer and not model.confirming:
        plain = _draw(model, size, theme, loc, quota, offered=False)
        if plain.hidden_below == 0:
            hinted = _draw(model, size, theme, loc, quota, offered=True)
            if hinted.hidden_below == 0:
                return hinted
        return plain
    return _draw(model, size, theme, loc, quota, offered=False)


def _draw(
    model: ApprovalModel | None,
    size: tuple[int, int],
    theme: Theme,
    loc: str | None,
    quota: Quota | None,
    *,
    offered: bool,
) -> RenderedFrame:
    width, height = size
    palette, space, fonts = theme.palette, theme.material.spacing, theme.font_sizes
    image = Image.new("RGB", size, palette.background)
    draw = ImageDraw.Draw(image)
    regular = font("regular", fonts.small)
    row = fonts.small + space.xs

    if model is not None:
        model = _clean(model, regular)
    strip = approval_bindings(
        has_request=model is not None,
        confirming=model is not None and model.confirming,
        loc=loc,
        offered=offered,
    )
    strip_top = draw_strip(draw, theme, size, strip.keys, strip.hint, strip.hint_short)
    if quota is not None:
        strip_top = draw_compact(draw, theme, size, strip_top, quota, loc)

    if model is None:
        title = font("regular", fonts.title)
        message = wrap_chars(t("approval.empty", loc), columns_for(title, width - 2 * space.md))
        line_height = fonts.title + space.xs
        y = (strip_top - line_height * len(message)) / 2
        for text in message:
            x = (width - title.getlength(text)) / 2
            draw.text((x, y), text, font=title, fill=palette.muted_foreground)
            y += line_height
        return RenderedFrame(image, 0)

    content_top = _draw_header(draw, model, size, theme, loc)
    # Pillow rectangles include their last pixel, so the right edge is one short of the margin.
    card = (space.sm, content_top, width - space.sm - 1, strip_top - space.sm)
    draw.rounded_rectangle(card, radius=theme.material.radius, fill=palette.muted)
    x0, x1 = card[0] + space.sm, card[2] - space.sm
    advance = regular.getlength("M")
    gutter = GUTTER_COLUMNS * advance
    columns = columns_for(regular, x1 - x0 - gutter)
    y = card[1] + space.sm
    rows_fit = max(1, int((card[3] - space.sm - y) // row))

    shown = layout_body(
        _lines(model, loc),
        columns,
        rows_fit,
        model.scroll,
        lambda n: t("approval.overflow", loc, count=n),
    )
    colors = _style_colors(theme)
    for item in shown.visible:
        face = font("bold" if item.style in BOLD_STYLES else "regular", fonts.small)
        if item.continued:
            draw.text((x0, y), CONTINUATION, font=regular, fill=palette.muted_foreground)
        elif item.style == "prompt":
            draw.text((x0, y), "$", font=font("bold", fonts.small), fill=palette.primary)
        draw.text((x0 + gutter, y), item.text, font=face, fill=colors[item.style])
        y += row
    for text in shown.indicator:
        draw.text((x0, y), text, font=regular, fill=palette.warning)
        y += row
    return RenderedFrame(image, shown.hidden_below, offered)
