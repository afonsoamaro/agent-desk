import json
from importlib.metadata import entry_points
from importlib.resources import files
from pathlib import Path

import pytest
from PIL import Image

from agent_desk.cli import main
from agent_desk.i18n import LOCALES
from agent_desk.theme import Mode, get_theme
from agent_desk.views.approval import ApprovalView
from agent_desk.views.approval.content import describe_tool
from agent_desk.views.approval.layout import Line, layout_body
from agent_desk.views.approval.mock import mock_models
from agent_desk.views.approval.model import SIZES, ApprovalModel, Orientation
from agent_desk.views.approval.render import render
from agent_desk.views.fonts import font
from agent_desk.views.text import columns_for

FRAMES = {"short", "long", "edit", "mcp", "offer", "always-allow", "empty"}
# PP-05 adds one frame per quota state, and a long header next to the indicator.
QUOTA_FRAMES = {"quota-none", "quota-low", "quota-full", "quota-header"}
THEME = get_theme("dark")


def _overflow(count: int) -> str:
    return f"▼ {count} more lines · press knob to scroll"


def _lines(count: int) -> list[Line]:
    return [Line(f"line {i}") for i in range(count)]


def test_layout_shows_everything_when_it_fits() -> None:
    layout = layout_body([Line("a"), Line("b"), Line("c")], 20, 5, 0, _overflow)
    assert [row.text for row in layout.visible] == ["a", "b", "c"]
    assert (layout.hidden_above, layout.hidden_below, layout.indicator) == (0, 0, ())


def test_layout_counts_exactly_what_is_hidden_and_reserves_a_row_for_the_indicator() -> None:
    layout = layout_body(_lines(30), 40, 10, 0, _overflow)
    assert len(layout.visible) + len(layout.indicator) <= 10
    assert layout.hidden_above == 0
    assert len(layout.visible) + layout.hidden_below == 30  # nothing vanishes
    assert layout.indicator == (_overflow(layout.hidden_below),)


def test_layout_scrolls_and_reports_what_is_above() -> None:
    layout = layout_body(_lines(30), 40, 10, 5, _overflow)
    assert layout.visible[0].text == "line 5"
    assert layout.hidden_above == 5
    assert layout.hidden_above + len(layout.visible) + layout.hidden_below == 30


def test_scroll_past_the_end_is_clamped_to_the_last_window() -> None:
    layout = layout_body(_lines(30), 40, 10, 999, _overflow)
    assert layout.visible[-1].text == "line 29" and layout.hidden_below == 0
    assert layout.indicator == ()


def test_wrapped_rows_count_toward_the_hidden_lines() -> None:
    layout = layout_body([Line("x" * 100)], 10, 4, 0, _overflow)  # ten rows of ten characters
    assert len(layout.visible) + layout.hidden_below == 10


def test_a_tiny_window_still_shows_one_row() -> None:
    assert len(layout_body(_lines(3), 20, 1, 0, _overflow).visible) == 1


def test_continuation_rows_keep_their_lines_style_and_are_flagged() -> None:
    # a removed line whose wrapped tail starts with "+ " must not pass for an added line
    removed = Line("- " + "a" * 8 + " + looks like an added line", "remove")
    layout = layout_body([removed, Line("+ real addition", "add")], 10, 20, 0, _overflow)
    rows = layout.visible
    assert [r.continued for r in rows[:4]] == [False, True, True, True]
    assert {r.style for r in rows[:4]} == {"remove"}
    added = [r for r in rows if r.style == "add"]
    assert added and not added[0].continued  # the real addition starts a new line
    assert any(r.text.startswith("+ ") and r.continued for r in rows)


def test_a_long_tool_name_and_target_wrap_and_are_counted() -> None:
    name, target = "mcp__" + "n" * 100, "/very/" + "long/" * 60 + "file.py"
    layout = layout_body([Line(name, "tool"), Line(target, "target")], 30, 40, 0, _overflow)
    assert "".join(r.text for r in layout.visible if r.style == "tool") == name
    assert "".join(r.text for r in layout.visible if r.style == "target") == target


def test_mock_frames_are_the_twenty_two_expected_names_and_sizes() -> None:
    frames = ApprovalView().mock_frames()
    assert set(frames) == {f"{n}-{o}" for n in FRAMES | QUOTA_FRAMES for o in SIZES}
    for name, image in frames.items():
        orientation = name.rsplit("-", 1)[1]
        assert image.size == SIZES["landscape" if orientation == "landscape" else "portrait"]
        assert image.mode == "RGB"


@pytest.mark.parametrize("loc", LOCALES)
@pytest.mark.parametrize("mode", ["dark", "light"])
def test_nothing_touches_the_left_and_right_edges(loc: str, mode: Mode) -> None:
    theme = get_theme(mode)
    margin = theme.material.spacing.sm
    background = _rgb(theme.palette.background)
    for name, image in ApprovalView(mode=mode, loc=loc).mock_frames().items():
        width, height = image.size
        for x in [*range(margin), *range(width - margin, width)]:
            for y in range(height):
                assert image.getpixel((x, y)) == background, (name, loc, x, y)


def _rgb(color: str) -> tuple[int, int, int]:
    return (int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16))


def test_the_long_command_overflows_and_the_short_one_does_not() -> None:
    models = mock_models("en")
    fonts = THEME.font_sizes
    for orientation, (width, _height) in SIZES.items():
        columns = columns_for(font("regular", fonts.small), width - 4 * THEME.material.spacing.sm)
        long_model, short_model = models["long"], models["short"]
        assert long_model is not None and short_model is not None
        long_lines = [Line(text) for text in long_model.body]
        short_lines = [Line(text) for text in short_model.body]
        assert layout_body(long_lines, columns, 8, 0, _overflow).hidden_below > 0, orientation
        assert layout_body(short_lines, columns, 8, 0, _overflow).hidden_below == 0


def test_light_and_dark_render_and_differ() -> None:
    dark = ApprovalView(mode="dark").mock_frames()["short-landscape"]
    light = ApprovalView(mode="light").mock_frames()["short-landscape"]
    assert dark.tobytes() != light.tobytes()


def test_the_language_changes_the_frame() -> None:
    en = ApprovalView(loc="en").mock_frames()["short-landscape"]
    pt = ApprovalView(loc="pt-BR").mock_frames()["short-landscape"]
    assert en.tobytes() != pt.tobytes()


def test_each_frame_differs_from_the_others() -> None:
    frames = ApprovalView().mock_frames()
    assert len({image.tobytes() for image in frames.values()}) == len(frames)


def test_every_approval_message_exists_in_english() -> None:
    raw = files("agent_desk").joinpath("messages", "en.json").read_text(encoding="utf-8")
    keys = set(json.loads(raw))
    needed = {
        "approval.counter",
        "approval.waiting",
        "approval.overflow",
        "approval.key.allow",
        "approval.key.deny",
        "approval.key.terminal",
        "approval.key.confirm",
        "approval.key.back",
        "approval.knob.next",
        "approval.knob.always",
        "approval.knob.cancel",
        "approval.confirm.title",
        "approval.empty",
        "approval.dest.session",
        "approval.dest.localSettings",
        "approval.dest.projectSettings",
        "approval.dest.userSettings",
    }
    assert needed <= keys


def test_the_view_is_registered_as_an_entry_point() -> None:
    names = {ep.name for ep in entry_points(group="agent_desk.views")}
    assert "approval" in names


def test_the_preview_command_writes_twenty_two_pngs_from_the_installed_entry_point(
    tmp_path: Path,
) -> None:
    out = tmp_path / "frames"
    assert main(["preview", "approval", "--out", str(out)]) == 0
    written = sorted(out.glob("*.png"))
    assert len(written) == 22
    assert {"offer-landscape.png", "offer-portrait.png"} <= {p.name for p in written}
    sizes = set()
    for path in written:
        with Image.open(path) as image:
            sizes.add(image.size)
    assert sizes == {(480, 320), (320, 480)}


HOSTILE_COMMANDS = [
    "a\r\nb",
    "a\rb",
    "echo \x1b[31mred\x1b[0m",
    "tab\there\tand there",
    "nul\x00byte",
    "echo 日本語 テスト",
    "echo 😀 done",
    "rm\u202e -rf /",
    "zero\u200bwidth",
    "nbsp\u00a0here",
    "x" * 10_000,
    ("é" * 30 + " ") * 400,
    "\n" * 500,
    "a\ud800b",
]


@pytest.mark.parametrize("command", HOSTILE_COMMANDS)
@pytest.mark.parametrize("orientation", list(SIZES))
def test_a_hostile_command_renders_without_raising_and_inside_the_margins(
    command: str, orientation: Orientation
) -> None:
    content = describe_tool("Bash", {"command": command, "description": command})
    model = ApprovalModel(
        index=1,
        count=1,
        session_label=command,
        age_seconds=5,
        tool_name="Bash",
        kind=content.kind,
        body=content.body,
        description=content.description,
        target=command,
    )
    image = render(model, orientation, THEME, "en")
    margin = THEME.material.spacing.sm
    background = _rgb(THEME.palette.background)
    width, height = image.size
    for x in [*range(margin), *range(width - margin, width)]:
        for y in range(height):
            assert image.getpixel((x, y)) == background


@pytest.mark.parametrize("tool", ["Bash", "Edit", "Write", "mcp__x__y", "Other"])
@pytest.mark.parametrize("bad", [None, 5, "text", ["a"], {"x": object()}])
def test_a_malformed_tool_input_renders_without_raising(tool: str, bad: object) -> None:
    content = describe_tool(tool, bad)  # type: ignore[arg-type]
    model = ApprovalModel(
        1, 1, "s", 1, tool, content.kind, content.body, content.description, content.target
    )
    render(model, "landscape", THEME, "en")


def _strip_pixels(image: Image.Image) -> bytes:
    width, height = image.size
    return image.crop((0, height - 40, width, height)).tobytes()


@pytest.mark.parametrize("orientation", list(SIZES))
def test_a_huge_target_or_tool_name_cannot_draw_over_the_binding_strip(
    orientation: Orientation,
) -> None:
    def model(tool: str, target: str) -> ApprovalModel:
        return ApprovalModel(1, 1, "s", 5, tool, "diff", ("- a", "+ b"), None, target)

    calm = render(model("Edit", "src/a.py"), orientation, THEME, "en")
    huge = render(model("mcp__" + "t" * 5000, "/p" * 5000), orientation, THEME, "en")
    assert _strip_pixels(calm) == _strip_pixels(huge)


def test_every_input_field_the_card_does_not_show_is_disclosed() -> None:
    plain = ApprovalModel(1, 1, "s", 5, "Bash", "shell", ("ls",))
    flagged = ApprovalModel(
        1, 1, "s", 5, "Bash", "shell", ("ls",), extras=("dangerouslyDisableSandbox: true",)
    )
    assert (
        render(plain, "landscape", THEME, "en").tobytes()
        != render(flagged, "landscape", THEME, "en").tobytes()
    )


def test_the_mock_edit_frame_discloses_replace_all() -> None:
    model = mock_models("en")["edit"]
    assert model is not None and model.extras == ("replace_all: true",)


@pytest.mark.parametrize("orientation", list(SIZES))
def test_hostile_characters_in_option_keys_and_values_are_made_visible(
    orientation: Orientation,
) -> None:
    def model(extra: str) -> ApprovalModel:
        return ApprovalModel(1, 1, "s", 5, "Bash", "shell", ("ls",), extras=(extra,))

    hostile = render(model("timeout‮: 5\x1b[2J"), orientation, THEME, "en")
    escaped = render(model("timeout<U+202E>: 5^[[2J"), orientation, THEME, "en")
    assert hostile.tobytes() == escaped.tobytes()


def test_slots_none_matches_the_plain_layout() -> None:
    lines = _lines(30)
    plain = layout_body(lines, 40, 10, 5, _overflow)
    assert plain.positions == ()
    assert layout_body(lines, 40, 10, 5, _overflow, None) == plain


def test_slots_skip_a_slot_that_cannot_hold_the_row() -> None:
    lines = [Line("a" * 30), Line("short"), Line("b" * 30)]
    layout = layout_body(lines, 40, 5, 0, _overflow, [40, 10, 40, 40, 40])
    assert [row.text for row in layout.visible] == ["a" * 30, "short", "b" * 30]
    assert layout.positions == (0, 1, 2)
    layout = layout_body([Line("x" * 30), Line("y" * 30)], 40, 4, 0, _overflow, [40, 10, 40, 40])
    assert layout.positions == (0, 2)
    assert layout.hidden_below == 0


def test_slots_keep_row_order_and_cut_at_the_first_row_that_fits_nowhere() -> None:
    lines = [Line("a" * 30), Line("b" * 30), Line("c" * 30)]
    layout = layout_body(lines, 40, 4, 0, _overflow, [40, 10, 10, 40])
    assert [row.text[0] for row in layout.visible] == ["a"]
    assert layout.hidden_below == 2
    assert layout.positions == (0,)


def test_slots_indicator_fits_the_narrowest_slot_it_uses() -> None:
    message = _overflow(99)
    slots = [40, 40, 40, 12, 12]
    layout = layout_body(_lines(30), 40, len(slots), 0, _overflow, slots)
    assert layout.hidden_below > 0
    assert layout.indicator
    first = layout.indicator_at
    assert first is not None
    assert all(len(text) <= slots[first + i] for i, text in enumerate(layout.indicator))
    assert "".join(layout.indicator).replace(" ", "") != ""
    assert len(layout.indicator) == 1 and len(message) <= slots[first]  # moved to a wide slot
    assert max(layout.positions, default=-1) < first
    assert len(layout.visible) + layout.hidden_below + layout.hidden_above == 30


def test_with_slots_the_indicator_is_one_line_right_after_the_last_row() -> None:
    lines = [Line("x" * 30) for _ in range(10)]
    shown = layout_body(
        lines, 40, 5, 0, lambda n: f"more {n} rows below", slots=[40, 40, 40, 12, 12]
    )
    assert len(shown.indicator) == 1
    assert shown.indicator_at == shown.positions[-1] + 1
    assert shown.indicator_at is not None and shown.indicator_at <= 2


def test_with_slots_and_no_slot_wide_enough_the_indicator_wraps_into_the_last_slots() -> None:
    lines = [Line("x" * 5) for _ in range(10)]
    shown = layout_body(lines, 8, 4, 0, lambda n: f"more {n} rows", slots=[8, 8, 8, 8])
    assert len(shown.indicator) == 2
    assert shown.indicator_at == 2
