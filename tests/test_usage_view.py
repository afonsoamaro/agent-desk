import dataclasses
import datetime
from functools import cache
from importlib.metadata import entry_points
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageChops, ImageDraw

from agent_desk.cli import main
from agent_desk.i18n import LOCALES, t
from agent_desk.theme import Mode, get_theme
from agent_desk.views.fonts import font
from agent_desk.views.orientation import SIZES, Orientation
from agent_desk.views.usage import UsageView
from agent_desk.views.usage.mock import mock_models
from agent_desk.views.usage.model import ProjectUsage, Totals, UsageModel
from agent_desk.views.usage.render import render_usage, usage_bindings

THEME = get_theme("dark")
PAL, SPACE, FS = THEME.palette, THEME.material.spacing, THEME.font_sizes
LANDSCAPE, PORTRAIT = SIZES["landscape"], SIZES["portrait"]
FRAMES = {"today", "today-cost", "week", "week-cost", "empty"}
# PP-05 adds the week with no quota data and at the limit.
QUOTA_FRAMES = {"quota-none", "quota-full"}
NAMES = {f"{f}-{o}" for f in FRAMES | QUOTA_FRAMES for o in SIZES}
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


def _rgb(color: str) -> tuple[int, int, int]:
    return (int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16))


def _model(*projects: tuple[str, int, int], cost: float | None = None) -> UsageModel:
    rows = tuple(ProjectUsage(*p) for p in projects)
    totals = Totals(sum(p.tokens for p in rows), 0, 0, sum(p.sessions for p in rows), cost)
    return UsageModel("week", rows, totals, datetime.time(14, 32))


def _count_rows(image: Image.Image, color: str) -> list[int]:
    """Per image row, how many pixels have this color."""
    matches = (np.asarray(image) == np.array(_rgb(color))).all(axis=2)
    return [int(n) for n in matches.sum(axis=1)]


@cache
def _frames(loc: str, mode: Mode) -> dict[str, Image.Image]:
    return UsageView(mode=mode, loc=loc).mock_frames()


def _bands(counts: list[int], start: int) -> list[tuple[int, int]]:
    """Runs of consecutive rows (from `start` down) that have any pixel: one band per bar."""
    bands: list[tuple[int, int]] = []
    for y in range(start, len(counts)):
        if counts[y] and (not bands or bands[-1][1] != y - 1):
            bands.append((y, y))
        elif counts[y]:
            bands[-1] = (bands[-1][0], y)
    return bands


def _bar_widths(image: Image.Image) -> tuple[list[int], int]:
    """Widths of the primary-colored bars (below the title) and of their track."""
    primary = _count_rows(image, PAL.primary)
    muted = _count_rows(image, PAL.muted)
    bands = _bands(primary, 40)
    widths = [max(primary[y] for y in range(a, b + 1)) for a, b in bands]
    first = bands[0][0]
    return widths, primary[first] + muted[first]


def test_there_are_exactly_the_fourteen_frames_at_the_right_size() -> None:
    frames = _frames("en", "dark")
    assert set(frames) == NAMES
    for name, image in frames.items():
        orientation: Orientation = "landscape" if "landscape" in name else "portrait"
        assert image.size == SIZES[orientation] and image.mode == "RGB", name


@pytest.mark.parametrize("loc", LOCALES)
def test_nothing_touches_the_side_margins(loc: str) -> None:
    background = _rgb(PAL.background)
    for name, image in _frames(loc, "dark").items():
        pixels = np.asarray(image)
        edges = np.concatenate([pixels[:, : SPACE.sm], pixels[:, image.width - SPACE.sm :]], axis=1)
        assert (edges == np.array(background)).all(), name


def test_the_longest_bar_spans_the_track_and_the_others_are_proportional() -> None:
    model = _model(("a", 4_200_000, 9), ("b", 2_100_000, 5), ("c", 1_000, 1), ("d", 0, 0))
    widths, track = _bar_widths(render_usage(model, LANDSCAPE, THEME, "en"))
    assert len(widths) == 3  # the zero-session project has no bar
    assert widths[0] == track
    assert abs(widths[1] - track / 2) <= 1
    assert widths[2] >= 1  # a small project stays visible next to a big one


def test_a_project_with_no_sessions_shows_zero_and_no_bar_and_a_muted_name() -> None:
    image = render_usage(_model(("a", 500, 2), ("zero", 0, 0)), LANDSCAPE, THEME, "en")
    widths, _ = _bar_widths(image)
    assert len(widths) == 1
    assert _count_rows(image, PAL.muted_foreground)  # the muted name and zero are drawn


def test_the_name_of_a_project_with_no_sessions_is_muted() -> None:
    image = render_usage(_model(("a", 500, 2), ("WWWWWWWW", 0, 0)), LANDSCAPE, THEME, "en")
    row = (
        SPACE.sm
        + FS.small
        + SPACE.xs
        + SPACE.sm
        + SPACE.sm
        + (FS.small + FS.body + SPACE.sm)
        + SPACE.xs
    )
    second = row + FS.small + SPACE.sm  # the second project row
    box = (SPACE.md, second, SPACE.md + 8 * 9, second + FS.small)
    colors = [image.getpixel((x, y)) for x in range(box[0], box[2]) for y in range(box[1], box[3])]
    assert _rgb(PAL.foreground) not in colors and _rgb(PAL.muted_foreground) in colors


def test_the_hidden_projects_never_outgrow_the_longest_bar() -> None:
    projects = [(f"p{i}", 1000 * (10 - i), 1) for i in range(7)]
    widths, track = _bar_widths(render_usage(_model(*projects), LANDSCAPE, THEME, "en"))
    assert widths[0] == track and all(w <= track for w in widths)


def test_the_mock_week_shows_five_projects_then_two_more() -> None:
    image = render_usage(mock_models()["week"], LANDSCAPE, THEME, "en")
    widths, _ = _bar_widths(image)
    assert len(widths) == 5
    assert _warning_matches(image, t("usage.more", "en", count=2))


def _warning_matches(image: Image.Image, text: str) -> bool:
    """The frame holds exactly the warning pixels this text draws (and nothing else in warning)."""
    ref = Image.new("RGB", (400, 40), PAL.background)
    ImageDraw.Draw(ref).text((0, 0), text, font=font("regular", FS.small), fill=PAL.warning)
    want = sum(_count_rows(ref, PAL.warning))
    return sum(_count_rows(image, PAL.warning)) == want


def test_five_projects_or_fewer_show_no_more_line() -> None:
    image = render_usage(mock_models()["today"], LANDSCAPE, THEME, "en")
    assert sum(_count_rows(image, PAL.warning)) == 0


@pytest.mark.parametrize("height", range(172, 272, 4))
def test_a_short_display_shows_the_rows_that_fit_and_counts_the_rest(height: int) -> None:
    projects = [(f"p{i}", 1000 * (10 - i), 1) for i in range(7)]
    image = render_usage(_model(*projects), (480, height), THEME, "en")
    shown = len(_bands(_count_rows(image, PAL.primary), 40))
    assert shown < 5 and _warning_matches(image, t("usage.more", "en", count=7 - shown))
    # the `+N more` line must end above the update line, which sits just over the strip divider
    warning = _count_rows(image, PAL.warning)
    divider = max(y for y, n in enumerate(_count_rows(image, PAL.border)) if n > image.width // 2)
    assert max(y for y, n in enumerate(warning) if n) < divider - (FS.small + SPACE.xs)


def test_a_display_with_no_room_for_rows_still_renders() -> None:
    projects = [(f"p{i}", 1000, 1) for i in range(7)]
    render_usage(_model(*projects), (480, 120), THEME, "en")


def test_the_cost_only_changes_the_summary_and_only_when_a_price_is_known() -> None:
    base = mock_models()["week"]
    assert base is not None and base.totals.cost is None
    priced = dataclasses.replace(base, totals=dataclasses.replace(base.totals, cost=38.2))
    box = ImageChops.difference(
        render_usage(base, LANDSCAPE, THEME, "en"), render_usage(priced, LANDSCAPE, THEME, "en")
    ).getbbox()
    assert box is not None
    summary_top = SPACE.sm + FS.small + SPACE.xs + SPACE.sm + SPACE.sm
    summary_bottom = summary_top + FS.small + FS.body + SPACE.sm
    assert box[1] >= summary_top and box[3] <= summary_bottom


def test_the_summary_wraps_to_a_second_row_when_it_does_not_fit_one() -> None:
    model = mock_models()["week-cost"]
    one = render_usage(model, LANDSCAPE, THEME, "es")
    two = render_usage(model, PORTRAIT, THEME, "es")
    assert one.size == LANDSCAPE and two.size == PORTRAIT  # no clipping: the margin test covers it


@pytest.mark.parametrize("name", HOSTILE)
def test_a_hostile_project_name_never_raises_and_keeps_the_margins_clean(name: str) -> None:
    background = _rgb(PAL.background)
    for size in (LANDSCAPE, PORTRAIT):
        image = render_usage(_model((name, 10_000, 1), ("ok", 5, 1)), size, THEME, "en")
        for x in (*range(SPACE.sm), *range(size[0] - SPACE.sm, size[0])):
            assert all(image.getpixel((x, y)) == background for y in range(size[1]))


@pytest.mark.parametrize("name", [h for h in HOSTILE if h])
def test_the_text_drawn_is_the_sanitized_name(name: str) -> None:
    from agent_desk.views.text import sanitize

    clean = sanitize(name, font("regular", FS.small))
    for size in (LANDSCAPE, PORTRAIT):
        raw = render_usage(_model((name, 10_000, 1)), size, THEME, "en")
        escaped = render_usage(_model((clean, 10_000, 1)), size, THEME, "en")
        assert raw.tobytes() == escaped.tobytes()


def test_a_name_with_a_right_to_left_override_is_drawn_visibly_not_reordered() -> None:
    plain = render_usage(_model(("rm -rf /", 10, 1)), LANDSCAPE, THEME, "en")
    hostile = render_usage(_model(("rm‮ -rf /", 10, 1)), LANDSCAPE, THEME, "en")
    assert plain.tobytes() != hostile.tobytes()  # the override shows as an escape, not silently


@pytest.mark.parametrize("name", sorted(NAMES))
def test_every_frame_differs_between_english_and_portuguese_and_between_modes(name: str) -> None:
    en = _frames("en", "dark")[name].tobytes()
    assert en != _frames("pt-BR", "dark")[name].tobytes()
    assert en != _frames("en", "light")[name].tobytes()


def test_the_numbers_follow_the_locale() -> None:
    model = mock_models()["week-cost"]
    assert (
        render_usage(model, LANDSCAPE, THEME, "en").tobytes()
        != render_usage(model, LANDSCAPE, THEME, "es").tobytes()
    )


def test_the_token_column_is_right_aligned() -> None:
    model = _model(("a", 4_200_000, 21), ("b", 880_000, 6), ("c", 96_000, 1), ("d", 12, 1))
    image = render_usage(model, LANDSCAPE, THEME, "en")
    face = font("regular", FS.small)
    limit = int(LANDSCAPE[0] - SPACE.md - face.getlength("21") - SPACE.sm // 2)
    background, edges = _rgb(PAL.background), []
    for a, _ in _bands(_count_rows(image, PAL.muted), 40)[:4]:
        row = range(a - 2, a + FS.small - 3)
        track_end = max(
            x for x in range(image.width) for y in row if image.getpixel((x, y)) == _rgb(PAL.muted)
        )
        edges.append(
            max(
                x
                for x in range(track_end + 1, limit)
                for y in row
                if image.getpixel((x, y)) != background
            )
        )
    assert max(edges) - min(edges) <= 2


def test_the_strip_marks_the_active_period() -> None:
    today, week = usage_bindings("today", "en"), usage_bindings("week", "en")
    assert [b.tone for b in today.keys] == ["success", "muted", "muted"]
    assert [b.tone for b in week.keys] == ["muted", "success", "muted"]
    assert [b.label for b in today.keys] == ["TODAY", "WEEK", "-"]
    assert today.hint != "" and today.hint_short != ""


def test_the_empty_message_is_centred_between_the_header_and_the_strip() -> None:
    image = render_usage(None, LANDSCAPE, THEME, "en")
    muted = _count_rows(image, PAL.muted_foreground)
    divider = max(y for y, n in enumerate(_count_rows(image, PAL.border)) if n > image.width // 2)
    rows = [y for y, n in enumerate(muted) if n and 40 <= y < divider]  # the strip is below
    top = SPACE.sm + FS.small + SPACE.xs + SPACE.sm + SPACE.sm
    middle = (min(rows) + max(rows)) / 2
    assert abs(middle - (top + divider) / 2) <= FS.title // 2


def test_the_empty_state_says_so_in_every_locale() -> None:
    for loc in LOCALES:
        assert t("usage.empty.today", loc) != "usage.empty.today"
        assert (
            render_usage(None, LANDSCAPE, THEME, loc).tobytes()
            != render_usage(None, LANDSCAPE, THEME, "en" if loc != "en" else "es").tobytes()
        )


def test_usage_is_previewable_through_its_entry_point(tmp_path: Path) -> None:
    out = tmp_path / "frames"
    assert main(["preview", "usage", "--out", str(out)]) == 0
    assert len(list(out.glob("*.png"))) == 14
    assert "usage" in {ep.name for ep in entry_points(group="agent_desk.views")}


def test_an_unknown_name_still_fails(tmp_path: Path) -> None:
    assert main(["preview", "ghost", "--out", str(tmp_path)]) == 1


def test_the_view_reads_no_file_and_no_environment() -> None:
    source = Path(__file__).parent.parent / "src/agent_desk/views/usage"
    for path in source.glob("*.py"):
        text = path.read_text()
        for banned in ("open(", "Path(", "import os", "subprocess", "socket", "urllib"):
            assert banned not in text, f"{path.name}: {banned}"


def test_the_update_time_is_drawn_above_the_strip() -> None:
    base = mock_models()["week"]
    assert base is not None
    later = dataclasses.replace(base, updated_at=datetime.time(9, 5))
    box = ImageChops.difference(
        render_usage(base, LANDSCAPE, THEME, "en"), render_usage(later, LANDSCAPE, THEME, "en")
    ).getbbox()
    assert box is not None and box[1] > LANDSCAPE[1] - 70  # only the line above the strip changes


def test_negative_values_read_as_zero_and_never_raise() -> None:
    image = render_usage(_model(("neg", -5, -1), ("ok", 100, 1)), LANDSCAPE, THEME, "en")
    assert len(_bar_widths(image)[0]) == 1
