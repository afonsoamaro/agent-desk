"""The reserved area as a notch: frames keep their full size and draw around it."""

import asyncio
import logging
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest
from PIL import Image, ImageChops

from agent_desk.core.displays import Box, Rotation
from agent_desk.core.reserved import CORNERS, Reserved, fits, frame_box
from agent_desk.core.usage import PeriodUsage, ProjectUsage, Totals, UsageData
from agent_desk.daemon.broker import Broker
from agent_desk.daemon.decision_log import DecisionLog
from agent_desk.daemon.host import ViewHost
from agent_desk.daemon.queue import ApprovalQueue
from agent_desk.displays.turing.geometry import frame_size
from agent_desk.setup.model import rotation_label
from agent_desk.theme import get_theme
from agent_desk.views.approval.live import ApprovalLiveView
from agent_desk.views.approval.mock import mock_models
from agent_desk.views.approval.render import render_frame
from agent_desk.views.contract import LiveView
from agent_desk.views.notch import overlaps, span, touches_bottom, touches_top
from agent_desk.views.quota_text import Quota
from agent_desk.views.reserved import clear, mark, place
from agent_desk.views.system.frames import render_setup_test
from agent_desk.views.usage.live import UsageLiveView
from tests.host_helpers import MOMENT, FakeDisplay, StubView, _event

ROTATIONS: tuple[Rotation, ...] = (0, 90, 180, 270)
THEME = get_theme("dark")
BACKGROUND = THEME.palette.background
OWNER = Reserved("bottom-right", 50, 100)
MEASURED = Reserved("bottom-right", 90, 100)
NOTCHES = [OWNER, MEASURED, *(Reserved(corner, 60, 40) for corner in CORNERS)]


def _rgb(color: str) -> tuple[int, int, int]:
    pixel = Image.new("RGB", (1, 1), color).getpixel((0, 0))
    assert isinstance(pixel, tuple)
    return (int(pixel[0]), int(pixel[1]), int(pixel[2]))


def _only(image: Image.Image, box: Box, color: str) -> bool:
    """True when every pixel of `box` is `color`."""
    colors = image.crop(box).getcolors(maxcolors=1 << 20)
    return colors is not None and {c for _, c in colors} == {_rgb(color)}


# --- the geometry -----------------------------------------------------------------------------

NOTCH: Box = (430, 220, 480, 320)  # the owner's area at rotation 0


def test_a_row_away_from_the_notch_has_the_whole_width() -> None:
    assert span((480, 320), None, 300, 320, 16, 8) == (16, 464)
    assert span((480, 320), NOTCH, 0, 18, 16, 8) == (16, 464)


def test_a_row_beside_a_right_notch_ends_a_margin_before_it() -> None:
    assert span((480, 320), NOTCH, 290, 310, 16, 8) == (16, 414)


def test_a_row_beside_a_left_notch_starts_a_margin_after_it() -> None:
    assert span((480, 320), (0, 0, 60, 40), 10, 20, 16, 8) == (76, 464)


def test_the_vertical_margin_counts_and_float_rows_work() -> None:
    assert overlaps(NOTCH, 200.0, 212.5, 8)  # ends inside the margin above the notch
    assert not overlaps(NOTCH, 200.0, 212.0, 8)  # ends exactly where the margin starts
    assert not overlaps(None, 0, 320, 8)


def test_which_edge_the_notch_touches() -> None:
    assert touches_bottom(NOTCH, 320) and not touches_top(NOTCH)
    assert touches_top((0, 0, 60, 40)) and not touches_bottom((0, 0, 60, 40), 320)
    assert not touches_top(None) and not touches_bottom(None, 320)


def test_the_owners_area_and_the_measured_blemish_are_accepted() -> None:
    assert fits(OWNER) and fits(MEASURED)


def test_clear_sees_one_foreground_pixel() -> None:
    image = Image.new("RGB", (480, 320), BACKGROUND)
    assert clear(image, NOTCH, BACKGROUND)
    image.putpixel((479, 319), (255, 255, 255))
    assert not clear(image, NOTCH, BACKGROUND)


# --- what the host draws ----------------------------------------------------------------------

USAGE = UsageData(
    "ready",
    PeriodUsage(
        tuple(ProjectUsage(f"project-{n}", 1000 * (6 - n), n) for n in range(1, 7)),
        Totals(73, 273, 1300, 5, None),
    ),
    PeriodUsage((ProjectUsage("billing-api", 488, 2),), Totals(78, 548, 1800, 6, None)),
    MOMENT,
)


def _host(
    tmp_path: Path, views: Mapping[str, LiveView], usage: UsageData | None = USAGE
) -> tuple[ViewHost, ApprovalQueue]:
    queue = ApprovalQueue(
        Broker(), DecisionLog(tmp_path / "data", now=lambda: MOMENT), now=lambda: MOMENT
    )
    host = ViewHost(
        queue,
        views,
        loc="en",
        mono=lambda: 100.0,
        usage=lambda: usage,
        quota=lambda: Quota(42, 71),
    )
    return host, queue


def _failing() -> StubView:
    view = StubView()
    view.fail_in.add("render")
    return view


LONG = "git push --force origin main && " + " ".join(f"step-{n}" for n in range(60))

# name -> (views, the request that waits or None, usage data)
SCENES: dict[str, tuple[Callable[[], Mapping[str, LiveView]], str | None, UsageData | None]] = {
    "approval": (lambda: {"approval": ApprovalLiveView()}, LONG, USAGE),
    "approval-short": (lambda: {"approval": ApprovalLiveView()}, "ls", USAGE),
    "approval-empty": (lambda: {"approval": ApprovalLiveView()}, None, USAGE),
    "usage": (lambda: {"usage": UsageLiveView()}, None, USAGE),
    "usage-notice": (lambda: {"usage": UsageLiveView()}, None, None),
    "error": (lambda: {"broken": _failing()}, None, USAGE),
}


def _frame(tmp_path: Path, scene: str, size: tuple[int, int], box: Box | None) -> Image.Image:
    async def body() -> Image.Image:
        views, request, usage = SCENES[scene]
        host, queue = _host(tmp_path, views(), usage)
        if request is not None:
            queue.add(_event(0, request))
        display = FakeDisplay(size, reserved=box)
        host.attach_display(display)
        return display.last

    return asyncio.run(body())


@pytest.mark.parametrize("reserved", NOTCHES, ids=lambda r: f"{r.corner}-{r.width}x{r.height}")
@pytest.mark.parametrize("scene", list(SCENES))
@pytest.mark.parametrize("rotation", ROTATIONS)
def test_no_frame_draws_in_the_notch(
    tmp_path: Path, scene: str, rotation: Rotation, reserved: Reserved
) -> None:
    size = frame_size(rotation)
    box = frame_box(reserved, rotation, size)
    image = _frame(tmp_path, scene, size, box)
    assert image.size == size
    assert _only(image, box, BACKGROUND)
    assert not _only(image, (0, 0, *size), BACKGROUND)  # the pair: the frame is drawn


def _beside(size: tuple[int, int], box: Box) -> Box:
    """The rows the notch spans, outside its columns."""
    return (box[2], box[1], size[0], box[3]) if box[0] == 0 else (0, box[1], box[0], box[3])


def _above(size: tuple[int, int], box: Box) -> Box:
    """The columns the notch spans, outside its rows."""
    return (box[0], box[3], box[2], size[1]) if box[1] == 0 else (box[0], 0, box[2], box[1])


@pytest.mark.parametrize("scene", ["approval", "approval-short", "usage", "error"])
@pytest.mark.parametrize("rotation", [0, 180])
def test_landscape_keeps_content_beside_and_above_the_notch(
    tmp_path: Path, scene: str, rotation: Rotation
) -> None:
    """No band is given up: the rows beside the notch and the columns over it both draw."""
    size = frame_size(rotation)
    box = frame_box(OWNER, rotation, size)
    image = _frame(tmp_path, scene, size, box)
    assert not _only(image, _beside(size, box), BACKGROUND)
    assert not _only(image, _above(size, box), BACKGROUND)


def _divider(image: Image.Image, color: str) -> int:
    """The y of the lowest row that holds the strip divider color across 100 pixels."""
    target = _rgb(color)
    for y in range(image.height - 1, -1, -1):
        run = sum(1 for x in range(image.width) if image.getpixel((x, y)) == target)
        if run >= 100:
            return y
    raise AssertionError("no divider")


@pytest.mark.parametrize("loc", ["en", "pt-BR", "es"])
def test_the_strip_sits_beside_the_owners_notch_in_every_locale(loc: str) -> None:
    size = frame_size(0)
    box = frame_box(OWNER, 0, size)
    for model in mock_models(loc).values():
        image = render_frame(model, size, THEME, loc, Quota(42, 71), notch=box).image
        assert _only(image, box, BACKGROUND)
        assert _divider(image, THEME.palette.border) > box[1]  # beside, not pushed above


def test_a_narrow_portrait_frame_moves_the_strip_above_the_notch() -> None:
    """At 90 the owner's area is 100 wide in a 320-wide frame: the keys do not fit beside it."""
    size = frame_size(90)
    box = frame_box(OWNER, 90, size)
    image = render_frame(mock_models("es")["short"], size, THEME, "es", None, notch=box).image
    assert _only(image, box, BACKGROUND)
    assert _divider(image, THEME.palette.border) < box[1]


def test_the_setup_test_frame_marks_the_notch_and_draws_around_it() -> None:
    size = frame_size(0)
    box = frame_box(OWNER, 0, size)
    image = render_setup_test(size, THEME, "en", rotation_label(size, 0), notch=box)
    assert _only(image, box, BACKGROUND)
    mark(image, box, THEME.palette.warning)
    assert _only(image, box, THEME.palette.warning)
    assert not _only(image, (0, 0, size[0], box[1]), BACKGROUND)


# --- a view that ignores the notch ------------------------------------------------------------


def test_a_view_that_draws_in_the_notch_is_laid_out_beside_it(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    size = frame_size(0)
    box = frame_box(OWNER, 0, size)
    view = StubView("red")

    async def body() -> tuple[Image.Image, Image.Image, int]:
        host, _ = _host(tmp_path, {"plugin": view})
        first = FakeDisplay(size, reserved=box)
        host.attach_display(first)
        renders = view.renders
        second = FakeDisplay(size, reserved=box, name="other")
        host.attach_display(second)
        return first.last, second.last, view.renders - renders

    with caplog.at_level(logging.WARNING):
        first, second, again = asyncio.run(body())
    banded = place(size, box, BACKGROUND, lambda s: Image.new("RGB", s, "red"))
    assert ImageChops.difference(first, banded).getbbox() is None
    assert ImageChops.difference(second, banded).getbbox() is None
    assert _only(first, box, BACKGROUND)
    assert again == 1  # once banded, the view is drawn once per frame, not twice
    warnings = [r for r in caplog.records if "reserved area" in r.getMessage()]
    assert len(warnings) == 1


def test_a_view_that_leaves_the_notch_empty_keeps_the_full_frame(tmp_path: Path) -> None:
    size = frame_size(0)
    box = frame_box(OWNER, 0, size)
    view = StubView(BACKGROUND)
    view.patch = 10

    async def body() -> Image.Image:
        host, _ = _host(tmp_path, {"plugin": view})
        display = FakeDisplay(size, reserved=box)
        host.attach_display(display)
        return display.last

    image = asyncio.run(body())
    assert image.getpixel((10, 10)) == (255, 255, 255)  # drawn at the full size, not moved


# --- round 2: the header keeps the session name, the indicator follows the rows ------------


def test_a_header_too_narrow_beside_a_top_notch_moves_below_it() -> None:
    """At 270 the owner's area leaves about 200 px beside it: the counter, a readable part of
    the session name and the age do not fit, so the header starts below the notch."""
    size = frame_size(270)
    box = frame_box(OWNER, 270, size)
    image = render_frame(mock_models("pt-BR")["long"], size, THEME, "pt-BR", None, notch=box).image
    assert _only(image, (0, 0, size[0], box[3]), BACKGROUND)
    assert not _only(image, (0, box[3], size[0], box[3] + 30), BACKGROUND)


@pytest.mark.parametrize("reserved", [OWNER, MEASURED], ids=["owner", "measured"])
def test_the_overflow_indicator_is_one_line_right_after_the_rows(reserved: Reserved) -> None:
    size = frame_size(0)
    box = frame_box(reserved, 0, size)
    model = mock_models("pt-BR")["long"]
    assert model is not None
    frame = render_frame(model, size, THEME, "pt-BR", Quota(25, 68), notch=box)
    assert frame.hidden_below > 0
    assert _only(frame.image, box, BACKGROUND)
