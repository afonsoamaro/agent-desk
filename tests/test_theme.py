import re
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

import agent_desk
from agent_desk.theme import DARK, LIGHT, Palette, Weight, font_path, get_theme

COLOR_LITERAL = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgb|rgba|hsl|hsla)\(")


def test_theme_is_the_only_module_with_color_literals() -> None:
    root = Path(agent_desk.__file__).parent
    offenders = [
        p.relative_to(root).as_posix()
        for p in root.rglob("*.py")
        if p.name != "theme.py" and COLOR_LITERAL.search(p.read_text())
    ]
    assert offenders == []


def _luminance(color: str) -> float:
    def channel(i: int) -> float:
        v = int(color[1 + 2 * i : 3 + 2 * i], 16) / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    return 0.2126 * channel(0) + 0.7152 * channel(1) + 0.0722 * channel(2)


def _contrast(a: str, b: str) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("palette", [LIGHT, DARK], ids=["light", "dark"])
def test_text_pairs_are_readable(palette: Palette) -> None:
    assert _contrast(palette.foreground, palette.background) >= 4.5
    assert _contrast(palette.primary_foreground, palette.primary) >= 4.5
    assert _contrast(palette.muted_foreground, palette.muted) >= 4.5
    assert _contrast(palette.primary, palette.background) >= 3.0
    assert _contrast(palette.destructive, palette.background) >= 3.0


def test_light_and_dark_are_different_palettes() -> None:
    assert get_theme("light").palette != get_theme("dark").palette


@pytest.mark.parametrize("weight", ["regular", "bold"])
def test_bundled_font_loads_and_draws(weight: Weight) -> None:
    font = ImageFont.truetype(font_path(weight), 24)
    img = Image.new("RGB", (64, 40), "white")
    ImageDraw.Draw(img).text((4, 4), "Aa", font=font, fill="black")
    assert img.getextrema() != ((255, 255), (255, 255), (255, 255))
