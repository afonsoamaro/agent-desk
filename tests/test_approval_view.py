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
from agent_desk.views.approval.layout import layout_body
from agent_desk.views.approval.mock import mock_models
from agent_desk.views.approval.model import SIZES, ApprovalModel, Orientation
from agent_desk.views.approval.render import render
from agent_desk.views.fonts import font
from agent_desk.views.text import columns_for

FRAMES = {"short", "long", "edit", "mcp", "always-allow", "empty"}
THEME = get_theme("dark")


def _overflow(count: int) -> str:
    return f"▼ {count} more lines · press knob to scroll"


def test_layout_shows_everything_when_it_fits() -> None:
    layout = layout_body(["a", "b", "c"], 20, 5, 0, _overflow)
    assert layout.visible == ("a", "b", "c")
    assert (layout.hidden_above, layout.hidden_below, layout.indicator) == (0, 0, ())


def test_layout_counts_exactly_what_is_hidden_and_reserves_a_row_for_the_indicator() -> None:
    lines = [f"line {i}" for i in range(30)]
    layout = layout_body(lines, 40, 10, 0, _overflow)
    assert len(layout.visible) + len(layout.indicator) <= 10
    assert layout.hidden_above == 0
    assert len(layout.visible) + layout.hidden_below == 30  # nothing vanishes
    assert layout.indicator == (_overflow(layout.hidden_below),)


def test_layout_scrolls_and_reports_what_is_above() -> None:
    lines = [f"line {i}" for i in range(30)]
    layout = layout_body(lines, 40, 10, 5, _overflow)
    assert layout.visible[0] == "line 5"
    assert layout.hidden_above == 5
    assert layout.hidden_above + len(layout.visible) + layout.hidden_below == 30


def test_scroll_past_the_end_is_clamped_to_the_last_window() -> None:
    lines = [f"line {i}" for i in range(30)]
    layout = layout_body(lines, 40, 10, 999, _overflow)
    assert layout.visible[-1] == "line 29" and layout.hidden_below == 0
    assert layout.indicator == ()


def test_wrapped_rows_count_toward_the_hidden_lines() -> None:
    layout = layout_body(["x" * 100], 10, 4, 0, _overflow)  # ten rows of ten characters
    assert len(layout.visible) + layout.hidden_below == 10


def test_a_tiny_window_still_shows_one_row() -> None:
    layout = layout_body(["a", "b", "c"], 20, 1, 0, _overflow)
    assert len(layout.visible) == 1


def test_mock_frames_are_the_twelve_expected_names_and_sizes() -> None:
    frames = ApprovalView().mock_frames()
    assert set(frames) == {f"{n}-{o}" for n in FRAMES for o in SIZES}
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
        assert layout_body(long_model.body, columns, 8, 0, _overflow).hidden_below > 0, orientation
        assert layout_body(short_model.body, columns, 8, 0, _overflow).hidden_below == 0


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


def test_the_preview_command_writes_twelve_pngs_from_the_installed_entry_point(
    tmp_path: Path,
) -> None:
    out = tmp_path / "frames"
    assert main(["preview", "approval", "--out", str(out)]) == 0
    written = sorted(out.glob("*.png"))
    assert len(written) == 12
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
