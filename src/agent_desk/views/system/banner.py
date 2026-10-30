"""A one-line banner composed over any frame, without hiding what is below it.

The banner covers exactly one band: from `space.sm` down to `space.sm + row`, the row of the
first header line. It never touches a pixel outside that band, so the content of the view under
it (the command, in the approval view) stays fully visible. That only holds while every view keeps
its first band as chrome, which the approval view does; keep it that way in the views to come.
"""

from PIL import Image, ImageDraw, ImageFont

from agent_desk.theme import Theme
from agent_desk.views.fonts import font
from agent_desk.views.text import fit_text, sanitize

SEPARATOR = " · "


def band(theme: Theme) -> tuple[int, int]:
    """The rows the banner covers: first inclusive, last exclusive."""
    space = theme.material.spacing
    return space.sm, space.sm + theme.font_sizes.small + space.xs


def _fit(text: str, width: float, face: ImageFont.FreeTypeFont) -> str:
    """The whole text when it fits; else what comes before the first separator (the guidance
    after it is the part that can go); else that head with an ellipsis."""
    if face.getlength(text) <= width:
        return text
    return fit_text(text.split(SEPARATOR)[0], face, width)


def compose_banner(frame: Image.Image, text: str, theme: Theme) -> Image.Image:
    """Return a copy of `frame` with `text` in a rounded warning bar over the first header row."""
    palette, space, fonts = theme.palette, theme.material.spacing, theme.font_sizes
    result = frame.copy()
    top, bottom = band(theme)
    box = (space.sm, top, frame.width - space.sm - 1, bottom - 1)
    draw = ImageDraw.Draw(result)
    draw.rounded_rectangle(box, radius=theme.material.radius, fill=palette.warning)
    face = font("bold", fonts.small)
    shown = _fit(sanitize(text, face), box[2] - box[0] - 2 * space.sm, face)
    y = top + (bottom - top - fonts.small) / 2 - 1
    draw.text((box[0] + space.sm, y), shown, font=face, fill=palette.background)
    return result
