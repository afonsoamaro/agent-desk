"""Every visual token lives here: colors, fonts, sizes, spacing and material.

This is the only module allowed to contain color literals (a test enforces it). The three
axes are independent on purpose: `Mode` picks light or dark, `Palette` is the color scheme
for that mode, and `Material` is everything that is not color (radius, border, spacing).
"""

from dataclasses import dataclass
from importlib.resources import as_file, files
from typing import Literal

Mode = Literal["light", "dark"]
Weight = Literal["regular", "bold"]


@dataclass(frozen=True, slots=True)
class Palette:
    background: str
    foreground: str
    primary: str
    primary_foreground: str
    muted: str
    muted_foreground: str
    destructive: str
    border: str
    success: str
    warning: str


@dataclass(frozen=True, slots=True)
class Spacing:
    xs: int = 4
    sm: int = 8
    md: int = 16
    lg: int = 24


@dataclass(frozen=True, slots=True)
class Material:
    radius: int = 8
    border_width: int = 1
    spacing: Spacing = Spacing()


@dataclass(frozen=True, slots=True)
class FontSizes:
    small: int = 14
    body: int = 18
    title: int = 28
    hero: int = 48


@dataclass(frozen=True, slots=True)
class Theme:
    mode: Mode
    palette: Palette
    material: Material
    font_sizes: FontSizes


# Both palettes are written by hand. The dark accent is lighter than the light one to keep
# contrast; deriving it by inverting or lightening a fixed percentage gets the accent wrong.
LIGHT = Palette(
    background="#f7f6f2",
    foreground="#1d1c1a",
    primary="#1f6f5c",
    primary_foreground="#ffffff",
    muted="#e9e7e0",
    muted_foreground="#5c5a55",
    destructive="#b3261e",
    border="#d4d1c7",
    success="#2e7d32",
    warning="#8a5a00",
)

DARK = Palette(
    background="#15171a",
    foreground="#ebe9e4",
    primary="#5cc2a6",
    primary_foreground="#0e1a16",
    muted="#23262b",
    muted_foreground="#a3a199",
    destructive="#ff8a80",
    border="#3a3e45",
    success="#7fd18a",
    warning="#f2b84b",
)

_PALETTES: dict[Mode, Palette] = {"light": LIGHT, "dark": DARK}


@dataclass(frozen=True, slots=True)
class Calibration:
    """Pure colors for the screen test patterns. Diagnostic only: no view uses them."""

    red: str = "#ff0000"
    green: str = "#00ff00"
    blue: str = "#0000ff"
    white: str = "#ffffff"
    black: str = "#000000"


CALIBRATION = Calibration()

_FONT_FILES: dict[Weight, str] = {
    "regular": "JetBrainsMono-Regular.ttf",
    "bold": "JetBrainsMono-Bold.ttf",
}


def get_theme(mode: Mode = "dark") -> Theme:
    return Theme(mode=mode, palette=_PALETTES[mode], material=Material(), font_sizes=FontSizes())


def font_path(weight: Weight = "regular") -> str:
    """Filesystem path of the bundled monospace font (SIL OFL, see assets/fonts/OFL.txt)."""
    resource = files("agent_desk").joinpath("assets", "fonts", _FONT_FILES[weight])
    # The package is installed unzipped, so the resource is already a real file.
    with as_file(resource) as path:
        return str(path)
