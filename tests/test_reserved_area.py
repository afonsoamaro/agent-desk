"""The reserved area: where it lands at each rotation, and that no frame draws into it."""

import asyncio
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest
from PIL import Image, ImageChops

from agent_desk.core.displays import Box, Rotation
from agent_desk.core.reserved import (
    CORNERS,
    MIN_CONTENT,
    Corner,
    Reserved,
    content_box,
    fits,
    frame_box,
    frame_size_at,
)
from agent_desk.core.usage import PeriodUsage, ProjectUsage, Totals, UsageData
from agent_desk.daemon.broker import Broker
from agent_desk.daemon.decision_log import DecisionLog
from agent_desk.daemon.host import ViewHost
from agent_desk.daemon.queue import ApprovalQueue
from agent_desk.displays.turing.geometry import frame_size, native_box, to_native
from agent_desk.theme import get_theme
from agent_desk.views.approval.live import ApprovalLiveView
from agent_desk.views.approval.mock import mock_models
from agent_desk.views.approval.render import render_frame
from agent_desk.views.contract import LiveView
from agent_desk.views.quota_text import Quota
from agent_desk.views.reserved import mark, place
from agent_desk.views.system.frames import render_error
from agent_desk.views.usage.live import UsageLiveView
from tests.host_helpers import MOMENT, FakeDisplay, StubView, _event

ROTATIONS: tuple[Rotation, ...] = (0, 90, 180, 270)
THEME = get_theme("dark")
BACKGROUND = THEME.palette.background
BLEMISH = Reserved("bottom-right", 60, 40)


def _rgb(color: str) -> tuple[int, int, int]:
    image = Image.new("RGB", (1, 1), color)
    pixel = image.getpixel((0, 0))
    assert isinstance(pixel, tuple)
    return (int(pixel[0]), int(pixel[1]), int(pixel[2]))


def _only(image: Image.Image, box: Box, color: str) -> bool:
    """True when every pixel of `box` is `color`."""
    colors = image.crop(box).getcolors(maxcolors=1 << 20)
    return colors is not None and {c for _, c in colors} == {_rgb(color)}


# --- where it lands ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("rotation", "box"),
    [
        (0, (420, 280, 480, 320)),  # bottom-right, plug on top
        (90, (0, 420, 40, 480)),  # bottom-left, portrait
        (180, (0, 0, 60, 40)),  # top-left, plug at the bottom
        (270, (280, 0, 320, 60)),  # top-right, portrait flipped
    ],
)
def test_the_blemish_lands_where_the_measured_table_says(rotation: Rotation, box: Box) -> None:
    assert frame_box(BLEMISH, rotation, frame_size_at(rotation)) == box


@pytest.mark.parametrize("corner", CORNERS)
@pytest.mark.parametrize("rotation", ROTATIONS)
def test_the_spot_stays_on_the_same_pixels_of_the_glass(corner: Corner, rotation: Rotation) -> None:
    """The proof it belongs to the panel: turned to native, the box is the same at every
    rotation, both as a box and as drawn pixels."""
    reserved = Reserved(corner, 50, 30)
    reference = native_box(frame_box(reserved, 0, frame_size(0)), frame_size(0), 0)
    size = frame_size(rotation)
    box = frame_box(reserved, rotation, size)
    assert native_box(box, size, rotation) == reference
    drawn = Image.new("RGB", size, "black")
    drawn.paste("white", box)
    expected = Image.new("RGB", frame_size(0), "black")
    expected.paste("white", frame_box(reserved, 0, frame_size(0)))
    difference = ImageChops.difference(to_native(drawn, rotation), to_native(expected, 0))
    assert difference.getbbox() is None


@pytest.mark.parametrize("corner", CORNERS)
@pytest.mark.parametrize("rotation", ROTATIONS)
def test_the_content_box_avoids_the_spot_and_keeps_the_minimum(
    corner: Corner, rotation: Rotation
) -> None:
    size = frame_size_at(rotation)
    box = frame_box(Reserved(corner, 60, 40), rotation, size)
    content = content_box(size, box)
    assert content is not None
    left, top, right, bottom = content
    assert right - left >= MIN_CONTENT[0] and bottom - top >= MIN_CONTENT[1]
    overlap_w = min(right, box[2]) - max(left, box[0])
    overlap_h = min(bottom, box[3]) - max(top, box[1])
    assert overlap_w <= 0 or overlap_h <= 0


def test_the_rows_win_a_tie_and_the_smaller_loss_otherwise() -> None:
    # 48 columns of 320 and 32 rows of 480 both lose 15360 pixels: the rows go
    assert content_box((480, 320), (432, 288, 480, 320)) == (0, 0, 480, 288)
    # 40 columns lose 12800, 40 rows 19200: the columns go
    assert content_box((480, 320), (440, 280, 480, 320)) == (0, 0, 440, 320)
    # 100 columns lose 32000, 60 rows 28800: the rows go
    assert content_box((480, 320), (0, 0, 100, 60)) == (0, 60, 480, 320)


def test_no_content_box_when_neither_band_leaves_enough() -> None:
    assert content_box((480, 320), (0, 0, 200, 100)) is None


def test_what_fits_at_every_rotation() -> None:
    assert fits(BLEMISH)
    assert not fits(Reserved("top-left", 200, 100))  # rows leave 220 tall, columns 280 wide
    # fine in landscape (rows leave 280), refused in portrait: rows leave 230, columns 280
    assert not fits(Reserved("top-left", 250, 40))


# --- what the host draws ----------------------------------------------------------------------

USAGE = UsageData(
    "ready",
    PeriodUsage((ProjectUsage("billing-api", 283, 2),), Totals(73, 273, 1300, 5, None)),
    PeriodUsage((ProjectUsage("billing-api", 488, 2),), Totals(78, 548, 1800, 6, None)),
    MOMENT,
)


def _host(tmp_path: Path, views: Mapping[str, LiveView]) -> tuple[ViewHost, ApprovalQueue]:
    queue = ApprovalQueue(
        Broker(), DecisionLog(tmp_path / "data", now=lambda: MOMENT), now=lambda: MOMENT
    )
    host = ViewHost(
        queue,
        views,
        loc="en",
        mono=lambda: 100.0,
        usage=lambda: USAGE,
        quota=lambda: Quota(42, 71),
    )
    return host, queue


def _failing() -> StubView:
    view = StubView()
    view.fail_in.add("render")
    return view


# name -> (views, whether a request waits)
SCENES: dict[str, tuple[Callable[[], Mapping[str, LiveView]], bool]] = {
    "approval": (lambda: {"approval": ApprovalLiveView()}, True),
    "approval-empty": (lambda: {"approval": ApprovalLiveView()}, False),
    "usage": (lambda: {"usage": UsageLiveView()}, False),
    "error": (lambda: {"broken": _failing()}, False),
}


def _frame(tmp_path: Path, scene: str, size: tuple[int, int], box: Box | None) -> Image.Image:
    async def body() -> Image.Image:
        views, request = SCENES[scene]
        host, queue = _host(tmp_path, views())
        if request:
            queue.add(_event(0, "git push --force origin main"))
        display = FakeDisplay(size, reserved=box)
        host.attach_display(display)
        return display.last

    return asyncio.run(body())


@pytest.mark.parametrize("scene", list(SCENES))
@pytest.mark.parametrize("rotation", ROTATIONS)
def test_no_frame_draws_in_the_reserved_area(
    tmp_path: Path, scene: str, rotation: Rotation
) -> None:
    size = frame_size(rotation)
    box = frame_box(BLEMISH, rotation, size)
    image = _frame(tmp_path, scene, size, box)
    assert image.size == size
    assert _only(image, box, BACKGROUND)
    content = content_box(size, box)
    assert content is not None
    assert not _only(image, content, BACKGROUND)  # the view is drawn, reflowed, beside it


@pytest.mark.parametrize("scene", list(SCENES))
@pytest.mark.parametrize("rotation", ROTATIONS)
def test_without_a_reserved_area_the_frame_is_the_views_own(
    tmp_path: Path, scene: str, rotation: Rotation
) -> None:
    """Golden: the host's frame with no reserved area equals a frame drawn the way it was
    before this feature (the view at the full size, as a host with no `place` drew it)."""
    size = frame_size(rotation)
    composed = _frame(tmp_path / "a", scene, size, None)

    async def body() -> Image.Image:
        views, request = SCENES[scene]
        host, queue = _host(tmp_path / "b", views())
        if request:
            queue.add(_event(0, "git push --force origin main"))
        state = host._state()
        if scene == "error":
            host.attach_display(FakeDisplay(size))  # disables the view, as the composed run did
            failed, error_id = host._error or ("", "")
            return render_error(size, THEME, "en", failed, error_id, state.quota)
        name = next(iter(views()))
        return host._views[name].render(size, state)

    reference = asyncio.run(body())
    assert ImageChops.difference(composed, reference.convert("RGB")).getbbox() is None


def test_place_without_a_box_returns_the_drawn_image_itself() -> None:
    drawn = Image.new("RGB", (480, 320), "red")
    assert place((480, 320), None, BACKGROUND, lambda size: drawn) is drawn


def test_place_refuses_a_drawing_of_the_wrong_size() -> None:
    with pytest.raises(ValueError):
        place((480, 320), (440, 280, 480, 320), BACKGROUND, lambda size: Image.new("RGB", (1, 1)))


def test_mark_fills_exactly_the_box() -> None:
    image = Image.new("RGB", (480, 320), BACKGROUND)
    mark(image, (420, 280, 480, 320), THEME.palette.warning)
    assert _only(image, (420, 280, 480, 320), THEME.palette.warning)
    assert _only(image, (0, 0, 480, 280), BACKGROUND)
    assert _only(image, (0, 280, 420, 320), BACKGROUND)


# --- the minimum room -------------------------------------------------------------------------


@pytest.mark.parametrize("loc", ["en", "pt-BR", "es"])
@pytest.mark.parametrize("size", [MIN_CONTENT, (MIN_CONTENT[0], 320)])
def test_the_minimum_room_shows_a_request_with_its_three_key_labels(
    loc: str, size: tuple[int, int]
) -> None:
    """At the smallest content box the strip's labels stay inside the margin (a label that did
    not fit would run into it) and the short request is shown whole. 288x320 is the narrowest
    box a landscape frame can leave, laid out as portrait."""
    model = mock_models(loc)["short"]
    frame = render_frame(model, size, THEME, loc, Quota(42, 71))
    margin = THEME.material.spacing.sm
    width, height = size
    assert _only(frame.image, (width - margin, 0, width, height), BACKGROUND)
    assert frame.hidden_below == 0
    long = render_frame(mock_models(loc)["long"], size, THEME, loc, Quota(42, 71))
    assert _only(long.image, (width - margin, 0, width, height), BACKGROUND)
