"""Diagnostic patterns for the screen, at the panel's native size, each with what it should show.

Built so a fault shows as a shape: small windows against whole frames (bytes lost on long
transfers), stripes that slant (a stride mismatch), a checkerboard that turns into colored noise
(a one-byte shift), corner colors (byte order and BGR), and an arrow with an asymmetric F (the
effective orientation and any mirror). Pure Pillow and numpy, no I/O.
"""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageColor, ImageDraw

from agent_desk.core.displays import Box, Rotation
from agent_desk.displays.turing.geometry import frame_size, to_native
from agent_desk.displays.turing.protocol import NATIVE_SIZE
from agent_desk.setup.model import rotation_label
from agent_desk.theme import CALIBRATION, get_theme
from agent_desk.views.system.frames import render_setup_test

W, H = NATIVE_SIZE
SQUARE = 16


@dataclass(frozen=True, slots=True)
class Pattern:
    """`frame` is a whole native frame; only the `windows` of it are sent (None: all of it)."""

    name: str
    frame: Image.Image
    windows: tuple[Box | None, ...]
    expected: str


def _rgb(color: str) -> tuple[int, int, int]:
    red, green, blue = ImageColor.getrgb(color)[:3]
    return red, green, blue


RED, GREEN, BLUE = _rgb(CALIBRATION.red), _rgb(CALIBRATION.green), _rgb(CALIBRATION.blue)
WHITE, BLACK = _rgb(CALIBRATION.white), _rgb(CALIBRATION.black)
CORNERS: tuple[tuple[Box, tuple[int, int, int]], ...] = (
    ((0, 0, SQUARE, SQUARE), RED),
    ((W - SQUARE, 0, W, SQUARE), GREEN),
    ((0, H - SQUARE, SQUARE, H), BLUE),
    ((W - SQUARE, H - SQUARE, W, H), WHITE),
)
BANDS = {8: (60, RED), 40: (200, GREEN), 120: (300, BLUE)}


def _canvas(color: tuple[int, int, int] = BLACK) -> Image.Image:
    return Image.new("RGB", NATIVE_SIZE, color)


def _fill(image: Image.Image, box: Box, color: tuple[int, int, int]) -> None:
    left, top, right, bottom = box
    ImageDraw.Draw(image).rectangle((left, top, right - 1, bottom - 1), fill=color)  # x1 inclusive


def _corners(image: Image.Image) -> None:
    for box, color in CORNERS:
        _fill(image, box, color)


def tiny() -> Pattern:
    frame = _canvas()
    _fill(frame, (0, 0, SQUARE, SQUARE), RED)
    return Pattern(
        "tiny",
        frame,
        ((0, 0, SQUARE, SQUARE),),
        "a 16x16 red square at the native top-left corner; the rest unchanged",
    )


def corners() -> Pattern:
    frame = _canvas()
    _corners(frame)
    return Pattern(
        "corners",
        frame,
        tuple(box for box, _ in CORNERS),
        "four 16x16 squares: red native top-left, green top-right, blue bottom-left,"
        " white bottom-right",
    )


def band(rows: int) -> Pattern:
    top, color = BANDS[rows]
    box = (0, top, W, top + rows)
    frame = _canvas()
    _fill(frame, box, color)
    return Pattern(
        f"band-{rows}",
        frame,
        (box,),
        f"a full-width solid band {rows} rows tall starting at native row {top}",
    )


def solid(name: str, color: tuple[int, int, int], what: str) -> Pattern:
    return Pattern(name, _canvas(color), (None,), f"the whole screen {what}")


def stripes() -> Pattern:
    frame = _canvas()
    for x in range(0, W, 16):
        _fill(frame, (x, 0, x + 8, H), WHITE)
    _fill(frame, (0, 0, 1, H), RED)
    _fill(frame, (W - 1, 0, W, H), GREEN)
    return Pattern(
        "stripes",
        frame,
        (None,),
        "vertical stripes 8 px wide, straight (not slanted); a 1 px red column at the native"
        " left edge, green at the right edge",
    )


def checker() -> Pattern:
    level = (np.indices((H, W)).sum(axis=0) % 2 * 255).astype(np.uint8)
    frame = Image.fromarray(np.stack([level, level, level], axis=-1))
    return Pattern(
        "checker",
        frame,
        (None,),
        "a fine 1 px checkerboard that looks evenly gray (no colored noise, no bands)",
    )


def gradient() -> Pattern:
    rgb = np.zeros((H, W, 3), dtype=np.uint8)
    rgb[..., 0] = (np.arange(W) * 32 // W * 8)[None, :]
    rgb[..., 1] = (np.arange(H) * 64 // H * 4)[:, None]
    return Pattern(
        "gradient",
        Image.fromarray(rgb),
        (None,),
        "red grows left to right, green grows top to bottom (black at the native top-left,"
        " yellow at the bottom-right)",
    )


def marks() -> Pattern:
    frame = _canvas()
    draw = ImageDraw.Draw(frame)
    draw.polygon([(160, 20), (110, 90), (210, 90)], fill=WHITE)  # arrow head to the native top
    _fill(frame, (150, 90, 170, 201), WHITE)
    # an F: a bar on the left and two arms to the right, so a mirror shows
    _fill(frame, (100, 260, 120, 421), WHITE)
    _fill(frame, (100, 260, 221, 280), WHITE)
    _fill(frame, (100, 330, 181, 350), WHITE)
    _corners(frame)
    return Pattern(
        "marks",
        frame,
        (None,),
        "a white arrow pointing to the native top, a readable (not mirrored) F below it,"
        " corner squares red, green, blue, white",
    )


def odd_region() -> Pattern:
    box = (7, 9, 40, 26)
    frame = _canvas()
    _fill(frame, box, WHITE)
    return Pattern(
        "odd-region",
        frame,
        (box,),
        "a small 33x17 white rectangle near the native top-left (7 px in, 9 px down);"
        " the rest unchanged",
    )


def setup_test(rotation: Rotation = 0) -> Pattern:
    size = frame_size(rotation)
    label = rotation_label(size, rotation)
    frame = render_setup_test(size, get_theme("dark"), "en", label)
    return Pattern(
        "setup-test",
        to_native(frame, rotation),
        (None,),
        f"the setup test frame at rotation {rotation}: an arrow to the top edge as mounted,"
        f" and the name {label}",
    )


_BUILDERS: dict[str, Callable[[], Pattern]] = {
    "tiny": tiny,
    "corners": corners,
    "band-8": lambda: band(8),
    "band-40": lambda: band(40),
    "band-120": lambda: band(120),
    "solid-black": lambda: solid("solid-black", BLACK, "black"),
    "solid-white": lambda: solid("solid-white", WHITE, "white"),
    "stripes": stripes,
    "checker": checker,
    "gradient": gradient,
    "marks": marks,
    "odd-region": odd_region,
    "setup-test": setup_test,
}
NAMES = tuple(_BUILDERS)  # the series, in the order the diagnosis reads them


def pattern(name: str, rotation: Rotation = 0) -> Pattern:
    """One pattern by name. `rotation` only changes `setup-test`. KeyError for an unknown name."""
    if name == "setup-test":
        return setup_test(rotation)
    return _BUILDERS[name]()
