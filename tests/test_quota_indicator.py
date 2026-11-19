"""The quota indicator: the model, the states, the compact row and the complete block, and how
the views carry them without moving anything else."""

import numpy as np
import pytest
from PIL import Image, ImageDraw

from agent_desk.i18n import LOCALES, t
from agent_desk.theme import Mode, Theme, get_theme
from agent_desk.views.approval.mock import mock_models
from agent_desk.views.approval.render import approval_bindings, render_frame
from agent_desk.views.fonts import font
from agent_desk.views.numbers import NBSP
from agent_desk.views.orientation import SIZES
from agent_desk.views.quota import (
    CRITICAL_AT,
    MOCK,
    WARN_AT,
    Quota,
    State,
    block_height,
    color,
    compact_width,
    draw_block,
    draw_compact,
    row_height,
    segments,
    slot,
    state,
)
from agent_desk.views.strip import draw_strip
from agent_desk.views.system.banner import compose_banner
from agent_desk.views.system.frames import render_error
from agent_desk.views.text import has_glyph
from agent_desk.views.usage.mock import mock_models as usage_models
from agent_desk.views.usage.render import render_usage, usage_bindings

THEME = get_theme("dark")
PAL = THEME.palette
SPACE = THEME.material.spacing
SHORT = mock_models("en")["short"]
WEEK = usage_models()["week-cost"]


def _rgb(value: str) -> tuple[int, int, int]:
    return (int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16))


def _pixels(image: Image.Image) -> np.ndarray:
    return np.asarray(image.convert("RGB"), dtype=np.int16)


def _count(image: Image.Image, value: str, box: tuple[int, int, int, int] | None = None) -> int:
    array = _pixels(image)
    if box is not None:
        x0, y0, x1, y1 = box
        array = array[y0 : y1 + 1, x0 : x1 + 1]
    return int(np.all(array == _rgb(value), axis=-1).sum())


def _approval_strip_top(size: tuple[int, int], theme: Theme = THEME) -> int:
    strip = approval_bindings(has_request=True, confirming=False, loc="en")
    probe = ImageDraw.Draw(Image.new("RGB", size))
    return draw_strip(probe, theme, size, strip.keys, strip.hint, strip.hint_short)


def _usage_strip_top(size: tuple[int, int]) -> int:
    strip = usage_bindings("week", "en")
    probe = ImageDraw.Draw(Image.new("RGB", size))
    return draw_strip(probe, THEME, size, strip.keys, strip.hint, strip.hint_short)


# --- the model ----------------------------------------------------------------------------


@pytest.mark.parametrize("value", [-1, 101, 25.0, True, False, "25", None, [25], 10**9])
def test_anything_but_an_integer_in_0_to_100_is_no_data(value: object) -> None:
    assert Quota.of(value, value) == Quota(None, None)


@pytest.mark.parametrize("value", [0, 1, 50, 99, 100])
def test_integers_in_0_to_100_are_kept(value: int) -> None:
    assert Quota.of(value, 0) == Quota(value, 0)


@pytest.mark.parametrize(
    ("percent", "expected"),
    [
        (0, "normal"),
        (WARN_AT - 1, "normal"),
        (WARN_AT, "warning"),
        (CRITICAL_AT - 1, "warning"),
        (CRITICAL_AT, "critical"),
        (100, "critical"),
        (None, "none"),
    ],
)
def test_the_state_follows_the_thresholds(percent: int | None, expected: State) -> None:
    assert state(percent) == expected


def test_the_thresholds_are_the_owners_values() -> None:
    assert (WARN_AT, CRITICAL_AT) == (60, 75)


def test_each_state_has_its_own_theme_color() -> None:
    colors = {s: color(THEME, s) for s in ("normal", "warning", "critical", "none")}
    assert colors == {
        "normal": PAL.foreground,
        "warning": PAL.warning,
        "critical": PAL.destructive,
        "none": PAL.muted_foreground,
    }


# --- the compact text ---------------------------------------------------------------------


def _text(quota: Quota, loc: str, labeled: bool) -> str:
    return "".join(text for text, _ in segments(quota, loc, labeled=labeled))


@pytest.mark.parametrize(
    ("loc", "short", "labeled"),
    [
        ("en", "25% / 68%", "session 25% · week 68%"),
        ("pt-BR", "25% / 68%", "sessão 25% · semana 68%"),
        ("es", f"25{NBSP}% / 68{NBSP}%", f"sesión 25{NBSP}% · semana 68{NBSP}%"),
    ],
)
def test_the_two_forms_of_the_compact_text(loc: str, short: str, labeled: str) -> None:
    assert _text(MOCK, loc, False) == short
    assert _text(MOCK, loc, True) == labeled


def test_no_data_is_a_muted_dash_never_a_number() -> None:
    pieces = segments(Quota(None, None), "en", labeled=False)
    assert pieces == [("-", "none"), (" / ", "label"), ("-", "none")]
    assert t("quota.none", "pt-BR") == "-"


@pytest.mark.parametrize("loc", LOCALES)
def test_every_character_of_the_indicator_has_a_glyph(loc: str) -> None:
    face = font("regular", THEME.font_sizes.small)
    for quota in (MOCK, Quota(100, 0), Quota(None, None)):
        for labeled in (True, False):
            assert all(has_glyph(face, ch) for ch in _text(quota, loc, labeled))


# --- drawing the compact row --------------------------------------------------------------


@pytest.mark.parametrize("orientation", list(SIZES))
@pytest.mark.parametrize("loc", LOCALES)
@pytest.mark.parametrize("quota", [MOCK, Quota(100, 100), Quota(0, 0), Quota(None, None)])
def test_the_compact_element_draws_only_inside_its_row(
    orientation: str, loc: str, quota: Quota
) -> None:
    size = SIZES[orientation]  # type: ignore[index]
    strip_top = size[1] - 40
    image = Image.new("RGB", size, PAL.background)
    top = draw_compact(ImageDraw.Draw(image), THEME, size, strip_top, quota, loc)
    assert top == strip_top - row_height(THEME)
    x0, y0, x1, y1 = slot(size, strip_top, THEME)
    drawn = np.any(_pixels(image) != _rgb(PAL.background), axis=-1)
    ys, xs = np.nonzero(drawn)
    assert len(xs) > 0
    assert xs.min() >= x0 and xs.max() <= x1 and ys.min() >= y0 and ys.max() <= y1


@pytest.mark.parametrize(
    ("quota", "expected"),
    [(Quota(40, 40), "normal"), (Quota(65, 65), "warning"), (Quota(90, 90), "critical")],
)
def test_the_numbers_are_drawn_in_their_state_color(quota: Quota, expected: State) -> None:
    size = SIZES["landscape"]
    image = Image.new("RGB", size, PAL.background)
    draw_compact(ImageDraw.Draw(image), THEME, size, 280, quota, "en")
    others = {"warning": PAL.warning, "critical": PAL.destructive}
    assert _count(image, color(THEME, expected)) > 0
    for name, value in others.items():
        if name != expected:
            assert _count(image, value) == 0, name


def test_the_labeled_form_is_used_only_when_it_fits_the_room() -> None:
    size = SIZES["portrait"]
    labeled = compact_width(MOCK, "en", THEME, labeled=True)
    for room, expect_labeled in ((labeled, True), (labeled - 1, False)):
        image = Image.new("RGB", size, PAL.background)
        draw_compact(ImageDraw.Draw(image), THEME, size, 440, MOCK, "en", room)
        drawn = np.nonzero(np.any(_pixels(image) != _rgb(PAL.background), axis=-1))[1]
        width = drawn.max() - drawn.min() + 1
        short = compact_width(MOCK, "en", THEME, labeled=False)
        assert bool(width > short + 1) is expect_labeled


# --- the complete block -------------------------------------------------------------------


def _block(quota: Quota, width: int = 480) -> tuple[Image.Image, int]:
    image = Image.new("RGB", (width, 80), PAL.background)
    end = draw_block(ImageDraw.Draw(image), THEME, width, 10, quota, "en")
    return image, end


def _bar_spans(image: Image.Image) -> list[int]:
    """Per bar, the longest run of fill color on the bar's middle row. Text glyphs make short
    runs only, so the longest run is the bar."""
    array = _pixels(image)
    fills = [_rgb(PAL.foreground), _rgb(PAL.warning), _rgb(PAL.destructive)]
    row = THEME.font_sizes.small + SPACE.sm
    spans: list[int] = []
    for top in (10, 10 + row):
        middle = array[top + THEME.font_sizes.small // 2]
        filled = np.zeros(len(middle), dtype=bool)
        for fill in fills:
            filled |= np.all(middle == fill, axis=-1)
        best = run = 0
        for value in filled:
            run = run + 1 if value else 0
            best = max(best, run)
        spans.append(best)
    return spans


def _track_width() -> int:
    image, _ = _block(Quota(None, None))
    middle = _pixels(image)[10 + THEME.font_sizes.small // 2]
    return int(np.all(middle == _rgb(PAL.muted), axis=-1).sum())


def test_the_block_returns_the_y_under_its_two_rows() -> None:
    _, end = _block(MOCK)
    assert end == 10 + block_height(THEME)


def test_a_full_bar_fills_its_track_and_the_others_are_proportional() -> None:
    track = _track_width()
    full, _ = _block(Quota(100, 100))
    assert _bar_spans(full) == [track, track]
    image, _ = _block(Quota(25, 68))
    session, week = _bar_spans(image)
    assert abs(session - round(0.25 * track)) <= 1
    assert abs(week - round(0.68 * track)) <= 1


def test_no_data_draws_an_empty_track_and_a_dash() -> None:
    image, _ = _block(Quota(None, None))
    assert _bar_spans(image) == [0, 0]
    assert _track_width() > 100
    assert _count(image, PAL.foreground) == 0  # no number, no fill


def test_zero_draws_no_fill() -> None:
    image, _ = _block(Quota(0, 0))
    assert _bar_spans(image) == [0, 0]


# --- the views ----------------------------------------------------------------------------


@pytest.mark.parametrize("orientation", list(SIZES))
@pytest.mark.parametrize("mode", ["dark", "light"])
def test_the_approval_frame_moves_nothing_but_the_card_bottom(orientation: str, mode: Mode) -> None:
    theme = get_theme(mode)
    size = SIZES[orientation]  # type: ignore[index]
    plain = _pixels(render_frame(SHORT, size, theme, "en").image)
    shown = _pixels(render_frame(SHORT, size, theme, "en", MOCK).image)
    strip_top = _approval_strip_top(size, theme)
    slot_top = strip_top - row_height(theme)
    space = theme.material.spacing
    changed = np.nonzero(np.any(plain != shown, axis=-1))[0]
    # The card ends one row higher: the change starts at its new rounded bottom, never above.
    assert changed.min() >= slot_top - space.sm - theme.material.radius - 1
    assert changed.max() < strip_top
    # The command line at the top of the card is untouched.
    assert np.array_equal(
        plain[: slot_top - 2 * theme.material.radius], shown[: slot_top - 2 * theme.material.radius]
    )


@pytest.mark.parametrize("loc", LOCALES)
def test_the_long_command_keeps_its_first_lines_and_says_how_many_are_hidden(loc: str) -> None:
    model = mock_models(loc)["long"]
    plain = render_frame(model, SIZES["landscape"], THEME, loc)
    shown = render_frame(model, SIZES["landscape"], THEME, loc, MOCK)
    assert shown.hidden_below >= plain.hidden_below  # the card lost a row, it says so


def test_the_empty_approval_frame_carries_the_indicator() -> None:
    size = SIZES["landscape"]
    image = render_frame(None, size, THEME, "en", Quota(90, 90)).image
    strip_top = _approval_strip_top(size)
    assert _count(image, PAL.destructive, slot(size, strip_top, THEME)) > 0


@pytest.mark.parametrize("orientation", list(SIZES))
def test_the_usage_view_shows_both_forms_and_the_rows_stay_below_the_block(
    orientation: str,
) -> None:
    size = SIZES[orientation]  # type: ignore[index]
    image = render_usage(WEEK, size, THEME, "en", Quota(100, 100))
    strip_top = _usage_strip_top(size)
    row = slot(size, strip_top, THEME)
    assert _count(image, PAL.destructive, row) > 0  # the compact numbers
    array = _pixels(image)[: row[1]]
    critical = np.nonzero(np.all(array == _rgb(PAL.destructive), axis=-1))[0]
    bars = np.nonzero(np.all(array == _rgb(PAL.primary), axis=-1))[0]
    bars = bars[bars > SPACE.sm + THEME.font_sizes.small + SPACE.xs]  # below the title
    assert len(critical) and len(bars)
    assert critical.max() < bars.min()  # the project rows start under the block


def test_without_a_quota_the_usage_frame_is_unchanged_and_the_update_time_is_right_aligned() -> (
    None
):
    size = SIZES["landscape"]
    plain = render_usage(WEEK, size, THEME, "en")
    shown = render_usage(WEEK, size, THEME, "en", MOCK)
    strip_top = _usage_strip_top(size)
    x0, y0, x1, _ = slot(size, strip_top, THEME)
    left = _pixels(plain)[y0:strip_top, x0 : x0 + 40]
    assert not np.any(left != _rgb(PAL.background))  # the update time sits on the right
    moved = _pixels(shown)[y0:strip_top, x0 : x0 + 40]
    assert np.any(moved != _rgb(PAL.background))  # and moves left next to the indicator
    assert np.array_equal(_pixels(plain)[strip_top:], _pixels(shown)[strip_top:])  # strip intact


def test_the_error_frame_shows_the_indicator_and_keeps_its_strip() -> None:
    size = SIZES["landscape"]
    plain = render_error(size, THEME, "en", "usage", "view:usage#a3f9")
    shown = render_error(size, THEME, "en", "usage", "view:usage#a3f9", Quota(90, 10))
    strip = draw_strip(
        ImageDraw.Draw(Image.new("RGB", size)), THEME, size, (), "x", "x"
    )  # an error strip has no keys, only the hint: one row, like any knob-only strip
    assert _count(shown, PAL.destructive, slot(size, strip, THEME)) > 0
    assert _count(plain, PAL.destructive, slot(size, strip, THEME)) == 0


@pytest.mark.parametrize("orientation", list(SIZES))
def test_the_banner_and_the_indicator_are_both_visible(orientation: str) -> None:
    size = SIZES[orientation]  # type: ignore[index]
    frame = render_frame(SHORT, size, THEME, "en", Quota(90, 90)).image
    with_banner = compose_banner(frame, "Pad disconnected · reconnect it", THEME)
    box = slot(size, _approval_strip_top(size), THEME)
    x0, y0, x1, y1 = box
    assert np.array_equal(
        _pixels(frame)[y0 : y1 + 1, x0 : x1 + 1], _pixels(with_banner)[y0 : y1 + 1, x0 : x1 + 1]
    )
    assert _count(with_banner, PAL.warning) > 0  # the banner bar


def test_light_and_dark_differ() -> None:
    size = SIZES["landscape"]
    dark = render_frame(SHORT, size, get_theme("dark"), "en", MOCK).image
    light = render_frame(SHORT, size, get_theme("light"), "en", MOCK).image
    assert _pixels(dark).tolist() != _pixels(light).tolist()


def test_the_virtual_page_frames_carry_the_indicator() -> None:
    from agent_desk.displays.virtual.preview import VirtualDisplayPreview

    for image in VirtualDisplayPreview("en").mock_frames().values():
        strip_top = _approval_strip_top(image.size)
        assert _count(image, PAL.warning, slot(image.size, strip_top, THEME)) > 0  # 68% warns


def test_on_a_short_screen_the_error_panel_ends_above_the_indicator_row() -> None:
    # 150 px high: the error id panel would reach the strip, so it is the reserved row that
    # stops it. Without the reservation the panel's fill would run under the numbers.
    size = (480, 150)
    shown = render_error(size, THEME, "en", "usage", "view:usage#a3f9", Quota(90, 10))
    strip_top = draw_strip(ImageDraw.Draw(Image.new("RGB", size)), THEME, size, (), "x", "x")
    box = slot(size, strip_top, THEME)
    assert _count(shown, PAL.muted, box) == 0
    assert _count(shown, PAL.muted) > 0  # the panel is there, above the row
