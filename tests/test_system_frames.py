import json
from importlib.metadata import entry_points
from importlib.resources import files
from pathlib import Path

import pytest
from PIL import Image

from agent_desk.cli import main
from agent_desk.i18n import LOCALES
from agent_desk.theme import get_theme
from agent_desk.views.approval.mock import mock_models
from agent_desk.views.approval.render import render
from agent_desk.views.orientation import SIZES, Orientation, orientation_of
from agent_desk.views.system import SystemFrames
from agent_desk.views.system.banner import band, compose_banner
from agent_desk.views.system.frames import OrientationKey, render_error, render_setup_test

THEME = get_theme("dark")
SPACE = THEME.material.spacing
SITUATIONS = {"boot", "setup-key", "view-error", "banner", "setup-test"}
NAMES = {f"{n}-{o}" for n in SITUATIONS for o in SIZES} | {f"setup-test-{o}-flipped" for o in SIZES}


def _rgb(color: str) -> tuple[int, int, int]:
    return (int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16))


def _count(image: Image.Image, color: str, rows: range) -> int:
    target = _rgb(color)
    return sum(1 for y in rows for x in range(image.width) if image.getpixel((x, y)) == target)


def _banner_text(loc: str = "en") -> str:
    from agent_desk.i18n import t

    return t("system.banner.padDisconnected", loc)


def test_there_are_exactly_the_twelve_frames_at_the_right_size() -> None:
    frames = SystemFrames().mock_frames()
    assert set(frames) == NAMES
    for name, image in frames.items():
        orientation: Orientation = "landscape" if "landscape" in name else "portrait"
        assert image.size == SIZES[orientation], name
        assert image.mode == "RGB", name


def test_orientation_follows_the_size() -> None:
    assert orientation_of((480, 320)) == "landscape"
    assert orientation_of((320, 480)) == "portrait"
    assert orientation_of((320, 320)) == "landscape"


def test_no_frame_draws_into_the_margins() -> None:
    background = _rgb(THEME.palette.background)
    for loc in LOCALES:
        for name, image in SystemFrames(loc=loc).mock_frames().items():
            width, height = image.size
            for x in [*range(SPACE.sm), *range(width - SPACE.sm, width)]:
                for y in range(height):
                    assert image.getpixel((x, y)) == background, (loc, name, x, y)


@pytest.mark.parametrize("orientation", list(SIZES))
def test_the_banner_changes_only_its_band(orientation: Orientation) -> None:
    original = render(mock_models("en")["short"], orientation, THEME, "en")
    before = original.tobytes()
    composed = compose_banner(original, _banner_text(), THEME)
    top, bottom = band(THEME)
    assert original.tobytes() == before  # the input is not mutated
    width, height = original.size
    for rows in (range(0, top), range(bottom, height)):
        for y in rows:
            for x in range(width):
                assert composed.getpixel((x, y)) == original.getpixel((x, y)), (x, y)
    assert composed.tobytes() != original.tobytes()


@pytest.mark.parametrize("orientation", list(SIZES))
def test_the_band_never_covers_the_command(orientation: Orientation) -> None:
    original = render(mock_models("en")["short"], orientation, THEME, "en")
    _, bottom = band(THEME)
    # the card is the only `muted` area: none of it starts inside the band
    assert _count(original, THEME.palette.muted, range(0, bottom)) == 0
    assert _count(original, THEME.palette.muted, range(bottom, original.height)) > 0


def test_the_banner_drops_the_guidance_when_the_sentence_does_not_fit() -> None:
    sizes = {o: render(mock_models("en")["short"], o, THEME, "en") for o in SIZES}
    full, head = _banner_text(), _banner_text().split(" · ")[0]
    # landscape has room for the whole sentence; portrait shows only the head
    landscape = sizes["landscape"]
    assert (
        compose_banner(landscape, full, THEME).tobytes()
        != compose_banner(landscape, head, THEME).tobytes()
    )
    portrait = sizes["portrait"]
    assert (
        compose_banner(portrait, full, THEME).tobytes()
        == compose_banner(portrait, head, THEME).tobytes()
    )


@pytest.mark.parametrize("orientation", list(SIZES))
def test_the_setup_test_arrow_points_at_the_top_edge(orientation: Orientation) -> None:
    frames = SystemFrames().mock_frames()
    top = range(0, 70)
    bottom = range(SIZES[orientation][1] - 70, SIZES[orientation][1])
    primary = THEME.palette.primary
    upright = frames[f"setup-test-{orientation}"]
    flipped = frames[f"setup-test-{orientation}-flipped"]
    assert _count(upright, primary, top) > 0 and _count(upright, primary, bottom) == 0
    assert _count(flipped, primary, bottom) > 0 and _count(flipped, primary, top) == 0


def test_the_four_setup_test_frames_differ_and_name_their_orientation() -> None:
    frames = SystemFrames().mock_frames()
    names = [n for n in NAMES if n.startswith("setup-test-")]
    assert len({frames[n].tobytes() for n in names}) == len(names) == 4
    keys: tuple[OrientationKey, ...] = (
        "landscape",
        "portrait",
        "landscapeFlipped",
        "portraitFlipped",
    )
    size = SIZES["landscape"]
    assert len({render_setup_test(size, THEME, "en", k).tobytes() for k in keys}) == 4


HOSTILE = [
    "rm‮ -rf /",
    "echo \x1b[31mred\x1b[0m",
    "nul\x00byte",
    "日本語 テスト",
    "😀",
    "zero​width",
    "x" * 10_000,
    "a\ud800b",
    "",
]


@pytest.mark.parametrize("text", HOSTILE)
@pytest.mark.parametrize("orientation", list(SIZES))
def test_a_hostile_view_name_or_error_id_renders_inside_the_margins(
    text: str, orientation: Orientation
) -> None:
    image = render_error(SIZES[orientation], THEME, "en", text, text)
    background = _rgb(THEME.palette.background)
    width, height = image.size
    for x in [*range(SPACE.sm), *range(width - SPACE.sm, width)]:
        for y in range(height):
            assert image.getpixel((x, y)) == background


@pytest.mark.parametrize("orientation", list(SIZES))
def test_hidden_characters_in_a_view_name_are_made_visible(orientation: Orientation) -> None:
    size = SIZES[orientation]
    hostile = render_error(size, THEME, "en", "us‮age\x1b", "view:us#a3f9")
    escaped = render_error(size, THEME, "en", "us<U+202E>age^[", "view:us#a3f9")
    assert hostile.tobytes() == escaped.tobytes()


def test_every_frame_changes_with_the_language() -> None:
    en = SystemFrames(loc="en").mock_frames()
    for loc in ("pt-BR", "es"):
        other = SystemFrames(loc=loc).mock_frames()
        for name in NAMES:
            assert en[name].tobytes() != other[name].tobytes(), (loc, name)


def test_light_and_dark_render_and_differ() -> None:
    dark = SystemFrames(mode="dark").mock_frames()
    light = SystemFrames(mode="light").mock_frames()
    for name in NAMES:
        assert dark[name].tobytes() != light[name].tobytes(), name


def test_every_system_message_exists_in_english() -> None:
    raw = files("agent_desk").joinpath("messages", "en.json").read_text(encoding="utf-8")
    keys = set(json.loads(raw))
    needed = {
        "app.name",
        "system.boot.version",
        "system.setup.test.question",
        "system.key.yes",
        "system.key.no",
        "system.orientation.landscape",
        "system.orientation.portrait",
        "system.orientation.landscapeFlipped",
        "system.orientation.portraitFlipped",
        "system.setup.key.prompt",
        "system.banner.padDisconnected",
        "system.error.title",
        "system.error.id",
    }
    assert needed <= keys


def test_the_system_frames_are_previewable_without_being_a_view(tmp_path: Path) -> None:
    out = tmp_path / "frames"
    assert main(["preview", "system", "--out", str(out)], eps=[]) == 0
    assert len(list(out.glob("*.png"))) == 12
    # an entry point named `system` would put them in the host's knob navigation
    assert "system" not in {ep.name for ep in entry_points(group="agent_desk.views")}


def test_an_unknown_name_still_fails(tmp_path: Path) -> None:
    assert main(["preview", "ghost", "--out", str(tmp_path)], eps=[]) == 1
