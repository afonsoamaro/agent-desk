"""The bundled monospace font, loaded once per weight and size."""

from functools import cache
from typing import Literal

from PIL import ImageFont

from agent_desk.theme import font_path

Weight = Literal["regular", "bold"]


@cache
def font(weight: Weight, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(font_path(weight), size)
