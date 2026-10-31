import asyncio
import hashlib
import json
import time
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path

import pytest
from PIL import Image, ImageChops, ImageDraw

from agent_desk.core.events import Event
from agent_desk.core.inputs import GenericInput
from agent_desk.daemon.broker import Broker, Pending
from agent_desk.daemon.decision_log import DecisionLog
from agent_desk.daemon.host import ViewHost
from agent_desk.daemon.queue import ApprovalQueue
from agent_desk.theme import get_theme
from agent_desk.views.approval.live import ApprovalLiveView
from agent_desk.views.contract import (
    Consumed,
    Decide,
    Defer,
    LiveView,
    ViewState,
    default_bindings,
)
from agent_desk.views.strip import draw_strip
from agent_desk.views.system.frames import render_error
from tests.host_helpers import MARKER, FakeDisplay, FakeInput, StubView

MOMENT = datetime(2026, 5, 6, 7, 8, 9, 123000, tzinfo=UTC)
THEME = get_theme("dark")
SIZE = (480, 320)


def _event(n: int = 0, command: str = "ls") -> Event:
    return Event(
        "permission_requested",
        "claude-code",
        f"s{n}",
        "/work/billing-api",
        "2026-01-02T03:04:05Z",
        request_key=f"s{n}:Bash:k{n}",
        tool_name="Bash",
        tool_input={"command": command},
    )


class CountingApproval(ApprovalLiveView):
    def __init__(self) -> None:
        super().__init__()
        self.renders = 0

    def render(self, size: tuple[int, int], state: ViewState) -> Image.Image:
        self.renders += 1
        return super().render(size, state)


class Rig:
    """A real broker and queue, a real host, a fake driver and a fake display."""

    def __init__(
        self,
        base: Path,
        views: Mapping[str, LiveView] | None = None,
        *,
        display: bool = True,
    ) -> None:
        self.base = base
        self.seconds = [0]  # added to the host's clock, to age the requests
        self.queue = ApprovalQueue(
            Broker(), DecisionLog(base / "data", now=lambda: MOMENT), now=lambda: MOMENT
        )
        self.host = ViewHost(
            self.queue,
            {"approval": ApprovalLiveView()} if views is None else views,
            loc="en",
            now_ns=lambda: time.time_ns() + self.seconds[0] * 1_000_000_000,
        )
        self.input = FakeInput()
        self.input.start(self.host)
        self.display = FakeDisplay()
        if display:
            self.host.attach_display(self.display)

    def add(self, n: int = 0, command: str = "ls") -> Pending:
        return self.queue.add(_event(n, command))

    def log(self) -> list[dict[str, object]]:
        path = self.base / "data" / "decisions-2026-05.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


async def _settle() -> None:
    for _ in range(3):
        await asyncio.sleep(0)


def _run(body: Callable[[], Awaitable[None]]) -> None:
    asyncio.run(body())


def _error_frame(
    name: str, method: str, exc: str = "RuntimeError", size: tuple[int, int] = SIZE
) -> Image.Image:
    digest = hashlib.sha256(f"{name}:{method}:{exc}".encode()).hexdigest()
    return render_error(size, THEME, "en", name, f"view:{name}#{digest[:4]}")


def _same(a: Image.Image, b: Image.Image) -> bool:
    return a.size == b.size and ImageChops.difference(a, b).getbbox() is None


# --- the keys decide, and only the keys ----------------------------------------------------


@pytest.mark.parametrize(("key", "behavior"), [("key1", "allow"), ("key2", "deny")])
def test_a_key_answers_the_request_on_screen(
    tmp_path: Path, key: GenericInput, behavior: str
) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        pending = rig.add()
        await _settle()
        rig.input.press(key)
        decision = pending.future.result()
        assert decision is not None
        assert (decision.behavior, decision.by, decision.request_key) == (
            behavior,
            "console",
            "s0:Bash:k0",
        )
        assert [(r["decision"], r["by"]) for r in rig.log()] == [(behavior, "console")]
        assert rig.queue.count() == 0

    _run(body)


def test_key_three_leaves_the_request_to_the_terminal(tmp_path: Path) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        pending = rig.add()
        await _settle()
        rig.input.press("key3")
        assert pending.future.result() is None  # the hook falls through to the terminal
        assert [(r["decision"], r["reason"]) for r in rig.log()] == [("pass", "deferred")]

    _run(body)


def test_without_a_display_nothing_is_drawn_and_so_no_key_decides(tmp_path: Path) -> None:
    async def body() -> None:
        rig = Rig(tmp_path, display=False)
        pending = rig.add()
        await _settle()
        for key in ("key1", "key2", "key3"):
            rig.input.press(key)
        assert not pending.future.done() and rig.queue.count() == 1

    _run(body)


def test_a_key_never_acts_on_a_request_no_display_accepted(tmp_path: Path) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        first = rig.add(0, "ls")
        await _settle()
        second = rig.add(1, "rm -rf build")  # a different command: a different picture
        rig.display.fail = True  # the screen stops taking frames
        rig.queue.on_terminal_event(first.request_key)  # the terminal answered the first one
        await _settle()
        shown = len(rig.display.pushes)
        for key in ("key1", "key2", "key3"):
            rig.input.press(key)
        assert not second.future.done() and rig.queue.count() == 1  # never seen, never decided
        assert len(rig.display.pushes) == shown
        rig.display.fail = False
        rig.host.refresh()  # the frame nobody accepted is tried again
        rig.input.press("key1")
        assert second.future.result() is not None

    _run(body)


def test_a_display_that_never_took_a_frame_means_no_key_decides(tmp_path: Path) -> None:
    async def body() -> None:
        rig = Rig(tmp_path, display=False)
        broken = FakeDisplay(name="broken")
        broken.fail = True
        rig.host.attach_display(broken)
        pending = rig.add()
        await _settle()
        for key in ("key1", "key2", "key3"):
            rig.input.press(key)
        assert not pending.future.done() and rig.log() == []
        broken.fail = False
        rig.host.refresh()
        rig.input.press("key2")
        decision = pending.future.result()
        assert decision is not None and decision.behavior == "deny"

    _run(body)


def test_one_display_that_accepts_is_enough_for_a_key_to_decide(tmp_path: Path) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        broken = FakeDisplay(name="broken")
        rig.host.attach_display(broken)
        broken.fail = True
        pending = rig.add()
        await _settle()
        rig.input.press("key1")
        assert pending.future.result() is not None

    _run(body)


def test_a_decision_naming_a_request_no_display_shows_is_refused(tmp_path: Path) -> None:
    async def body() -> None:
        stub = StubView()
        rig = Rig(tmp_path, {"stub": stub})
        pending = rig.add()
        await _settle()
        stub.key = 1  # this view draws again now that a request is at the cursor
        rig.host.refresh()
        for action in (Decide("ghost", "k", "allow"), Defer("ghost")):
            stub.action = action
            rig.input.press("key1")
        assert not pending.future.done() and rig.log() == []
        stub.action = Decide(pending.id, pending.request_key, "allow")  # the one on screen
        rig.input.press("key1")
        assert pending.future.result() is not None

    _run(body)


def test_nothing_decides_without_an_input(tmp_path: Path) -> None:
    async def body() -> None:
        rig = Rig(tmp_path, {"idle": StubView(), "approval": ApprovalLiveView()})
        items = [rig.add(n) for n in range(3)]
        await _settle()
        rig.queue.next()
        rig.queue.previous()
        rig.host.attach_display(FakeDisplay(size=(320, 480)))
        for _ in range(5):
            rig.host.refresh()
            await _settle()
        task = asyncio.create_task(rig.host.run(0.005))
        rig.seconds[0] = 200
        await asyncio.sleep(0.03)
        task.cancel()
        assert not any(p.future.done() for p in items)
        assert rig.log() == [] and rig.queue.count() == 3

    _run(body)


def test_a_key_the_view_does_not_take_does_nothing(tmp_path: Path) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        pending = rig.add()
        await _settle()
        rig.input.press("knob_press")  # scrolls, decides nothing
        assert not pending.future.done()

    _run(body)


# --- what the screen shows ----------------------------------------------------------------


def test_a_request_takes_the_screen_and_the_previous_view_returns(tmp_path: Path) -> None:
    async def body() -> None:
        idle = StubView("blue")
        rig = Rig(tmp_path, {"idle": idle, "approval": ApprovalLiveView()})
        assert rig.host.active_name == "idle"
        pending = rig.add()
        await _settle()
        assert rig.host.active_name == "approval"
        rig.input.press("key1")
        await _settle()
        assert pending.future.done()
        assert rig.host.active_name == "idle"
        assert _same(rig.display.last, Image.new("RGB", SIZE, "blue"))

    _run(body)


def test_a_background_view_that_fails_never_covers_a_request(tmp_path: Path) -> None:
    async def body() -> None:
        idle = StubView()
        rig = Rig(tmp_path, {"idle": idle, "approval": ApprovalLiveView()})
        pending = rig.add()
        await _settle()
        on_screen = rig.display.last.copy()
        idle.fail_in = {"wants_focus"}
        rig.host.refresh()
        assert rig.host.disabled == ("idle",)
        assert rig.host.active_name == "approval"
        assert _same(rig.display.last, on_screen)  # the request is still what is on screen
        rig.input.press("key1")
        assert pending.future.result() is not None  # and it can still be answered

    _run(body)


def test_when_the_previous_view_was_disabled_the_first_enabled_one_returns(
    tmp_path: Path,
) -> None:
    async def body() -> None:
        idle = StubView()
        rig = Rig(tmp_path, {"idle": idle, "approval": ApprovalLiveView()})
        rig.add()
        await _settle()
        idle.fail_in = {"wants_focus"}  # the view to return to fails while the request waits
        rig.host.refresh()
        rig.input.press("key3")
        await _settle()
        assert rig.host.disabled == ("idle",) and rig.host.active_name == "approval"

    _run(body)


def test_knob_rotation_switches_views_when_the_active_one_does_not_take_it(
    tmp_path: Path,
) -> None:
    async def body() -> None:
        a, b = StubView("red"), StubView("blue")
        rig = Rig(tmp_path, {"a": a, "b": b})
        rig.input.press("knob_cw")
        assert rig.host.active_name == "b" and _same(
            rig.display.last, Image.new("RGB", SIZE, "blue")
        )
        rig.input.press("knob_cw")
        assert rig.host.active_name == "a"  # wraps
        rig.input.press("knob_ccw")
        assert rig.host.active_name == "b"
        rig.input.press("key1")
        assert rig.host.active_name == "b" and b.inputs[-1] == "key1"  # keys never switch

    _run(body)


def test_a_view_that_takes_the_knob_keeps_it(tmp_path: Path) -> None:
    async def body() -> None:
        a, b = StubView(), StubView()
        a.action = Consumed()
        rig = Rig(tmp_path, {"a": a, "b": b})
        rig.input.press("knob_cw")
        assert rig.host.active_name == "a"

    _run(body)


def test_with_requests_waiting_the_knob_moves_the_cursor_not_the_view(tmp_path: Path) -> None:
    async def body() -> None:
        rig = Rig(tmp_path, {"idle": StubView(), "approval": ApprovalLiveView()})
        rig.add(0)
        rig.add(1)
        await _settle()
        assert rig.queue.index() == 1
        rig.input.press("knob_cw")
        assert rig.queue.index() == 2 and rig.host.active_name == "approval"
        rig.input.press("knob_ccw")
        assert rig.queue.index() == 1

    _run(body)


def test_the_screen_follows_the_cursor_and_the_key_follows_the_screen(tmp_path: Path) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        first, second = rig.add(0), rig.add(1)
        await _settle()
        rig.input.press("knob_cw")
        await _settle()
        rig.input.press("key2")  # the user is looking at the second one
        assert second.future.result() is not None and not first.future.done()

    _run(body)


# --- failures stay contained --------------------------------------------------------------


@pytest.mark.parametrize("method", ["render", "state_key", "wants_focus", "on_input", "bindings"])
def test_a_failing_view_is_disabled_and_replaced_by_the_error_frame(
    tmp_path: Path, method: str
) -> None:
    async def body() -> None:
        bad, good = StubView("red", focus=False), StubView("blue")
        rig = Rig(tmp_path, {"bad": bad, "good": good})
        bad.fail_in = {method}
        bad.key = 1  # so a draw is needed
        if method == "on_input":
            rig.input.press("key1")
        elif method == "bindings":
            assert rig.host.bindings() is None
        else:
            rig.host.refresh()
        assert rig.host.disabled == ("bad",) and rig.host.active_name is None
        assert _same(rig.display.last, _error_frame("bad", method))
        # the host carries on: any input dismisses the frame and does nothing else
        seen = list(good.inputs)
        rig.input.press("key2")
        assert rig.host.active_name == "good" and good.inputs == seen
        assert _same(rig.display.last, Image.new("RGB", SIZE, "blue"))
        rig.input.press("key2")
        assert good.inputs == [*seen, "key2"]

    _run(body)


def test_a_failing_view_never_answers_a_request(tmp_path: Path) -> None:
    class Broken(ApprovalLiveView):
        def render(self, size: tuple[int, int], state: ViewState) -> Image.Image:
            raise RuntimeError(MARKER)

    async def body() -> None:
        rig = Rig(tmp_path, {"approval": Broken()})
        pending = rig.add()
        await _settle()
        assert rig.host.disabled == ("approval",)
        assert not pending.future.done() and rig.queue.count() == 1
        rig.input.press("key1")  # dismisses the error frame
        rig.input.press("key1")
        assert not pending.future.done()  # nothing left to answer with: it falls to the terminal

    _run(body)


def test_a_view_that_draws_the_wrong_size_is_disabled(tmp_path: Path) -> None:
    async def body() -> None:
        bad = StubView()
        bad.wrong_size = True
        rig = Rig(tmp_path, {"bad": bad})
        assert rig.host.disabled == ("bad",)
        assert _same(rig.display.last, _error_frame("bad", "render", "ValueError"))

    _run(body)


def test_failures_are_logged_without_what_the_exception_said(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async def body() -> None:
        bad = StubView()
        bad.fail_in = {"render"}
        broken_display = FakeDisplay()
        broken_display.fail = True
        with caplog.at_level("ERROR", logger="agent_desk.host"):
            rig = Rig(tmp_path, {"bad": bad}, display=False)
            rig.host.attach_display(broken_display)
            await _settle()

    _run(body)
    assert "view disabled: view:bad#" in caplog.text and "RuntimeError" in caplog.text
    assert "did not accept a frame" in caplog.text and "OSError" in caplog.text
    assert MARKER not in caplog.text


def test_a_host_with_no_views_shows_a_blank_frame_and_ignores_input(tmp_path: Path) -> None:
    async def body() -> None:
        rig = Rig(tmp_path, {})
        rig.input.press("key1")
        rig.input.press("knob_cw")
        assert rig.host.active_name is None
        assert _same(rig.display.last, Image.new("RGB", SIZE, THEME.palette.background))

    _run(body)


# --- drawing only what changed ------------------------------------------------------------


def test_nothing_is_drawn_again_when_nothing_changed(tmp_path: Path) -> None:
    async def body() -> None:
        stub = StubView()
        rig = Rig(tmp_path, {"stub": stub})
        assert stub.renders == 1
        for _ in range(4):
            rig.host.refresh()
        await _settle()
        assert stub.renders == 1 and len(rig.display.pushes) == 1
        stub.key = 1
        rig.host.refresh()
        assert stub.renders == 2

    _run(body)


def test_each_display_is_drawn_once_per_change_at_its_own_size(tmp_path: Path) -> None:
    async def body() -> None:
        stub = StubView()
        rig = Rig(tmp_path, {"stub": stub})
        tall = FakeDisplay(size=(320, 480))
        rig.host.attach_display(tall)
        assert stub.renders == 2 and tall.last.size == (320, 480)
        stub.key = 1
        rig.host.refresh()
        assert stub.renders == 4
        assert rig.display.last.size == SIZE and tall.last.size == (320, 480)

    _run(body)


def test_the_age_on_screen_redraws_only_when_its_text_changes(tmp_path: Path) -> None:
    async def body() -> None:
        approval = CountingApproval()
        rig = Rig(tmp_path, {"approval": approval})
        rig.add()
        await _settle()
        drawn = approval.renders
        rig.seconds[0] = 125  # "2m"
        rig.host.refresh()
        assert approval.renders == drawn + 1
        rig.seconds[0] = 135  # still "2m"
        rig.host.refresh()
        assert approval.renders == drawn + 1
        rig.seconds[0] = 185  # "3m"
        rig.host.refresh()
        assert approval.renders == drawn + 2

    _run(body)


def test_the_clock_redraws_by_itself(tmp_path: Path) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        rig.add()
        await _settle()
        before = len(rig.display.pushes)
        task = asyncio.create_task(rig.host.run(0.005))
        rig.seconds[0] = 61
        await asyncio.sleep(0.05)
        task.cancel()
        assert len(rig.display.pushes) == before + 1

    _run(body)


def test_a_queue_change_redraws_without_anyone_asking(tmp_path: Path) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        assert len(rig.display.pushes) == 1  # the empty frame
        rig.add()
        await _settle()
        assert len(rig.display.pushes) == 2
        rig.add(1)
        rig.add(2)
        await _settle()
        assert len(rig.display.pushes) == 3  # two changes in a row, one redraw

    _run(body)


def test_only_the_changed_box_goes_to_a_display_that_takes_parts(tmp_path: Path) -> None:
    async def body() -> None:
        stub = StubView()
        stub.patch = 10
        rig = Rig(tmp_path, {"stub": stub})
        assert rig.display.pushes[0][1] is None  # the first frame is whole
        stub.patch, stub.key = 100, 1
        rig.host.refresh()
        region = rig.display.pushes[-1][1]
        assert region is not None
        left, top, right, bottom = region
        assert (left, top) == (10, 10) and (right, bottom) == (120, 120)  # old and new square
        assert (right - left) * (bottom - top) < SIZE[0] * SIZE[1] // 4

    _run(body)


def test_a_display_that_cannot_take_parts_always_gets_the_whole_frame(tmp_path: Path) -> None:
    async def body() -> None:
        stub = StubView()
        rig = Rig(tmp_path, {"stub": stub}, display=False)
        whole = FakeDisplay(supports_partial=False)
        rig.host.attach_display(whole)
        stub.patch, stub.key = 50, 1
        rig.host.refresh()
        assert [region for _, region in whole.pushes] == [None, None]

    _run(body)


def test_an_identical_frame_is_not_sent(tmp_path: Path) -> None:
    async def body() -> None:
        stub = StubView()
        rig = Rig(tmp_path, {"stub": stub})
        stub.key = 1  # the key changed but the picture did not
        rig.host.refresh()
        assert stub.renders == 2 and len(rig.display.pushes) == 1

    _run(body)


def test_a_display_that_fails_does_not_stop_the_others_and_is_tried_again(
    tmp_path: Path,
) -> None:
    async def body() -> None:
        stub = StubView()
        stub.patch = 10
        rig = Rig(tmp_path, {"stub": stub})
        flaky = FakeDisplay(name="flaky")
        rig.host.attach_display(flaky)
        flaky.fail = True
        stub.patch, stub.key = 60, 1
        rig.host.refresh()
        assert len(rig.display.pushes) == 2 and len(flaky.pushes) == 1  # the other one got it
        flaky.fail = False
        stub.patch, stub.key = 70, 2
        rig.host.refresh()
        assert len(flaky.pushes) == 2
        assert flaky.pushes[-1][1] is None  # after a failure it gets the whole frame

    _run(body)


def test_a_new_display_gets_a_whole_frame_at_once_and_a_removed_one_gets_nothing(
    tmp_path: Path,
) -> None:
    async def body() -> None:
        stub = StubView()
        rig = Rig(tmp_path, {"stub": stub}, display=False)
        late = FakeDisplay()
        rig.host.attach_display(late)
        assert len(late.pushes) == 1 and late.pushes[0][1] is None
        rig.host.detach_display(late)
        stub.key = 1
        stub.patch = 30
        rig.host.refresh()
        assert len(late.pushes) == 1 and rig.host.displays == ()

    _run(body)


# --- the strip and the bindings ----------------------------------------------------------


def test_the_strip_on_screen_is_what_the_host_reports(tmp_path: Path) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        for command in (None, "touch notes.txt"):
            if command is not None:
                rig.add(command=command)
                await _settle()
            bindings = rig.host.bindings()
            assert bindings is not None
            blank = Image.new("RGB", SIZE, THEME.palette.background)
            top = draw_strip(
                ImageDraw.Draw(blank),
                THEME,
                SIZE,
                bindings.keys,
                bindings.hint,
                bindings.hint_short,
            )
            box = (0, top, SIZE[0], SIZE[1])
            assert rig.display.last.crop(box).tobytes() == blank.crop(box).tobytes()

    _run(body)


def test_a_view_that_does_not_override_gets_yes_no_cancel(tmp_path: Path) -> None:
    async def body() -> None:
        rig = Rig(tmp_path, {"stub": StubView()})
        assert rig.host.bindings() == default_bindings("en")
        assert [b.label for b in default_bindings("en").keys] == ["YES", "NO", "CANCEL"]

    _run(body)


def test_the_error_frame_has_no_bindings_to_report(tmp_path: Path) -> None:
    async def body() -> None:
        bad = StubView()
        bad.fail_in = {"render"}
        rig = Rig(tmp_path, {"bad": bad})
        assert rig.host.bindings() is None

    _run(body)
