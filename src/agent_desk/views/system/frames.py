"""The frames the engine shows outside any view: boot, setup, and a view that failed.

Pure functions that take the display `size`, so they work on any display and in either
orientation (a frame at least as wide as it is tall is landscape). Every color, size and spacing
comes from the theme and every string from the catalogs; the only data that is not ours (a view
name, an error id) is made fully visible first, because a plugin chose it.
"""

from typing import Literal

from PIL import Image, ImageDraw, ImageFont

from agent_desk.core.displays import Box
from agent_desk.i18n import t
from agent_desk.theme import Theme
from agent_desk.views.fonts import font
from agent_desk.views.notch import span, touches_top
from agent_desk.views.notch_text import wrap_in_spans
from agent_desk.views.quota import Quota, draw_compact
from agent_desk.views.strip import Binding, draw_strip
from agent_desk.views.text import columns_for, fit_text, sanitize, wrap_chars

OrientationKey = Literal["landscape", "portrait", "landscapeFlipped", "portraitFlipped"]
ARROW = "▲"
KNOB_HINT = "◀▶"


def _centered(
    draw: ImageDraw.ImageDraw,
    lines: list[str],
    face: ImageFont.FreeTypeFont,
    color: str,
    width: int,
    y: float,
    line_height: int,
) -> float:
    """Draw `lines` centered horizontally from `y`; return the y below the last one."""
    for text in lines:
        draw.text(((width - face.getlength(text)) / 2, y), text, font=face, fill=color)
        y += line_height
    return y


def _centered_around(
    draw: ImageDraw.ImageDraw,
    lines: list[tuple[str, int, int]],
    face: ImageFont.FreeTypeFont,
    color: str,
    y: float,
    line_height: int,
) -> float:
    """Draw each line centered in its own x range from `y`; return the y below the last one."""
    for text, left, right in lines:
        draw.text(((left + right - face.getlength(text)) / 2, y), text, font=face, fill=color)
        y += line_height
    return y


def render_boot(size: tuple[int, int], theme: Theme, loc: str | None, version: str) -> Image.Image:
    """The product name and version, shown for under a second at start."""
    width, height = size
    palette, space, fonts = theme.palette, theme.material.spacing, theme.font_sizes
    image = Image.new("RGB", size, palette.background)
    draw = ImageDraw.Draw(image)
    name_face, small_face = font("bold", fonts.hero), font("regular", fonts.body)
    name = t("app.name", loc)
    name_rows = wrap_chars(name, columns_for(name_face, width - 2 * space.md))
    block = len(name_rows) * (fonts.hero + space.xs) + space.sm + fonts.body
    y = (height - block) / 2
    y = _centered(draw, name_rows, name_face, palette.primary, width, y, fonts.hero + space.xs)
    y += space.sm
    line = fit_text(
        t("system.boot.version", loc, version=sanitize(version, small_face)),
        small_face,
        width - 2 * space.md,
    )
    _centered(draw, [line], small_face, palette.muted_foreground, width, y, fonts.body)
    return image


def render_setup_test(
    size: tuple[int, int],
    theme: Theme,
    loc: str | None,
    orientation: OrientationKey,
    notch: Box | None = None,
) -> Image.Image:
    """ "Is this the screen you want?": big type, an arrow to the top edge, the orientation name.

    The arrow is what tells the user whether the rotation is right, so it always points to the
    top edge of the frame. The question takes the largest type that fits above the strip. With a
    `notch` (frame coordinates) every line is centered in the room it has beside it.
    """
    palette, space, fonts = theme.palette, theme.material.spacing, theme.font_sizes
    image = Image.new("RGB", size, palette.background)
    draw = ImageDraw.Draw(image)
    strip_top = draw_strip(
        draw,
        theme,
        size,
        (
            Binding("1", t("system.key.yes", loc), "success"),
            Binding("2", t("system.key.no", loc), "destructive"),
        ),
        "",
        "",
        notch,
    )

    def room(y: float, height: int) -> tuple[int, int]:
        return span(size, notch, y, y + height, space.md, space.sm)

    y = float(space.sm)
    arrow_face = font("bold", fonts.hero)
    arrow_height = fonts.hero + space.xs
    left, right = room(y, arrow_height)
    y = _centered_around(draw, [(ARROW, left, right)], arrow_face, palette.primary, y, arrow_height)
    label = font("regular", fonts.body)
    label_height = fonts.body + space.md
    left, right = room(y, label_height)
    name = fit_text(t(f"system.orientation.{orientation}", loc), label, right - left)
    y = _centered_around(
        draw, [(name, left, right)], label, palette.muted_foreground, y, label_height
    )
    question = t("system.setup.test.question", loc)
    for pixels in (fonts.hero, fonts.title, fonts.body):
        face = font("bold", pixels)
        rows = wrap_in_spans(question, face, y, pixels + space.xs, size, notch, space.md, space.sm)
        if y + len(rows) * (pixels + space.xs) <= strip_top - space.sm:
            break
    _centered_around(draw, rows, face, palette.foreground, y, pixels + space.xs)
    return image


def render_setup_key(size: tuple[int, int], theme: Theme, loc: str | None) -> Image.Image:
    """ "Press any key on the pad you want to use", above a drawing of the pad."""
    width, height = size
    palette, material, fonts = theme.palette, theme.material, theme.font_sizes
    space = material.spacing
    image = Image.new("RGB", size, palette.background)
    draw = ImageDraw.Draw(image)
    side, gap = fonts.hero, space.md
    pad_width = 3 * side + 3 * gap + side  # three keys, then the knob
    face = font("regular", fonts.title)
    rows = wrap_chars(t("system.setup.key.prompt", loc), columns_for(face, width - 2 * space.md))
    text_height = len(rows) * (fonts.title + space.xs)
    top = (height - (side + space.lg + text_height)) / 2
    x = (width - pad_width) / 2
    for index in range(3):
        box = (x, top, x + side - 1, top + side - 1)
        fill = palette.primary if index == 0 else None
        draw.rounded_rectangle(
            box,
            radius=material.radius,
            fill=fill,
            outline=palette.border,
            width=material.border_width,
        )
        x += side + gap
    draw.ellipse(
        (x, top, x + side - 1, top + side - 1),
        outline=palette.border,
        width=material.border_width,
    )
    _centered(
        draw, rows, face, palette.foreground, width, top + side + space.lg, fonts.title + space.xs
    )
    return image


def render_error(
    size: tuple[int, int],
    theme: Theme,
    loc: str | None,
    view_name: str,
    error_id: str,
    quota: Quota | None = None,
    notch: Box | None = None,
) -> Image.Image:
    """A view failed and was disabled: its name, a short error id, and the knob to move on.
    The user is looking at it mid-session, so it carries the quota indicator when given one.
    With a `notch` (frame coordinates) every row keeps to the room it has beside it, and the
    heading starts below a top notch when it would be left with too little."""
    palette, material, fonts = theme.palette, theme.material, theme.font_sizes
    space = material.spacing
    image = Image.new("RGB", size, palette.background)
    draw = ImageDraw.Draw(image)
    strip_top = draw_strip(
        draw, theme, size, (), f"{KNOB_HINT} {t('approval.knob.next', loc)}", KNOB_HINT, notch
    )
    if quota is not None:
        strip_top = draw_compact(draw, theme, size, strip_top, quota, loc, None, notch)
    heading, body, small = (
        font("bold", fonts.title),
        font("regular", fonts.body),
        font("regular", fonts.small),
    )

    def room(y: float, height: int) -> tuple[int, int]:
        return span(size, notch, y, y + height, space.md, space.sm)

    y = float(space.md)
    left, right = room(y, fonts.title)
    if touches_top(notch) and (right - left) < 8 * heading.getlength("M"):
        y = float(notch[3] + space.sm) if notch is not None else y  # below the notch
        left, right = room(y, fonts.title)
    name = fit_text(sanitize(view_name, heading), heading, right - left)
    draw.text((left, y), name, font=heading, fill=palette.destructive)
    y += fonts.title + space.sm
    for row, left, _ in wrap_in_spans(
        t("system.error.title", loc),
        body,
        y,
        fonts.body + space.xs,
        size,
        notch,
        space.md,
        space.sm,
    ):
        draw.text((left, y), row, font=body, fill=palette.foreground)
        y += fonts.body + space.xs
    y += space.sm
    bottom = min(strip_top - space.sm, y + fonts.small + 2 * space.sm)
    left, right = room(y, round(bottom - y) + 1)
    text = fit_text(
        t("system.error.id", loc, id=sanitize(error_id, small)),
        small,
        right - left - 2 * space.sm,
    )
    panel = (left, y, right - 1, bottom)  # Pillow rectangles include x1: stop one pixel short
    draw.rounded_rectangle(panel, radius=material.radius, fill=palette.muted)
    draw.text((panel[0] + space.sm, y + space.sm), text, font=small, fill=palette.muted_foreground)
    return image
