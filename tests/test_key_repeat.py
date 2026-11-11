"""A held key must not answer the next request: the quiet window after a change on screen."""

import logging
from pathlib import Path

import pytest

from agent_desk.core.inputs import GenericInput
from agent_desk.daemon.host import QUIET_AFTER_CHANGE
from agent_desk.views.approval.live import ApprovalLiveView
from agent_desk.views.contract import Bindings, Decide
from agent_desk.views.strip import Binding
from tests.host_helpers import MARKER, Rig, StubView, _run, _settle


def test_a_repeat_right_after_a_decision_does_not_decide_the_next_request(tmp_path: Path) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        a, b = rig.add(0), rig.add(1)
        await _settle()
        rig.press("key1")
        assert a.future.done()
        rig.press("key1", after=0.08)
        assert not b.future.done()
        assert len(rig.log()) == 1

    _run(body)


@pytest.mark.parametrize("offset", [0.0, 0.016, 0.055, 0.080, 0.100, 0.149])
@pytest.mark.parametrize("key", ["key1", "key2", "key3"])
def test_an_input_within_150_ms_of_a_decision_never_decides_the_next_request(
    tmp_path: Path, key: GenericInput, offset: float
) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        rig.add(0)
        b = rig.add(1)
        await _settle()
        rig.press("key1")
        rig.press(key, after=offset)
        assert not b.future.done()
        assert len(rig.log()) == 1

    _run(body)


@pytest.mark.parametrize(("key", "behavior"), [("key1", "allow"), ("key2", "deny"), ("key3", None)])
def test_the_same_input_a_second_later_decides_the_next_request(
    tmp_path: Path, key: GenericInput, behavior: str | None
) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        rig.add(0)
        b = rig.add(1)
        await _settle()
        rig.press("key1")
        rig.press(key, after=1.0)
        assert b.future.done()
        if behavior is not None:
            decision = b.future.result()
            assert decision is not None
            assert decision.behavior == behavior

    _run(body)


def test_a_press_two_seconds_later_decides_the_next_request(tmp_path: Path) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        a, b = rig.add(0), rig.add(1)
        await _settle()
        rig.press("key1")
        rig.press("key1", after=2.0)
        assert a.future.done()
        assert b.future.done()
        assert len(rig.log()) == 2

    _run(body)


@pytest.mark.parametrize("cadence", [0.080, 0.090, 0.100])
@pytest.mark.parametrize("first_gap", [0.100, 0.250])
def test_a_key_held_for_one_second_decides_one_request(
    tmp_path: Path, cadence: float, first_gap: float
) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        a, b, c = rig.add(0), rig.add(1), rig.add(2)
        await _settle()
        rig.press("key1")
        held = first_gap
        rig.press("key1", after=first_gap)
        while held < 1.0:
            rig.press("key1", after=cadence)
            held += cadence
        assert a.future.done()
        assert not b.future.done()
        assert not c.future.done()
        assert len(rig.log()) == 1
        rig.press("key1", after=1.0)  # let go, then a deliberate press
        assert b.future.done()
        assert not c.future.done()

    _run(body)


def test_knob_ticks_at_the_fastest_measured_gap_still_switch_requests(tmp_path: Path) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        rig.add(0)
        rig.add(1)
        rig.add(2)
        await _settle()
        rig.press("key1")
        seen: list[int] = []
        frames = len(rig.display.pushes)
        for _ in range(6):
            rig.press("knob_cw", after=0.048)
            seen.append(rig.queue.index())
            assert len(rig.display.pushes) > frames  # each tick drew the request at the cursor
            frames = len(rig.display.pushes)
        assert seen == [2, 1, 2, 1, 2, 1]
        cursor = rig.queue.index()
        shown = rig.queue.broker.pending()[cursor - 1]
        rig.press("key2", after=1.0)
        assert shown.future.result().behavior == "deny"  # type: ignore[union-attr]

    _run(body)


def test_turning_the_knob_does_not_keep_the_window_closed(tmp_path: Path) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        rig.add(0)
        rig.add(1)
        rig.add(2)
        await _settle()
        rig.press("key1")
        for _ in range(19):
            rig.press("knob_cw", after=0.055)
        cursor = rig.queue.broker.pending()[rig.queue.index() - 1]
        rig.press("key1", after=QUIET_AFTER_CHANGE + 0.01)
        assert cursor.future.done()

    _run(body)


@pytest.mark.parametrize(("after", "decided"), [(0.05, False), (1.0, True)])
def test_a_request_the_terminal_answered_does_not_hand_its_successor_to_a_press(
    tmp_path: Path, after: float, decided: bool
) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        a, b = rig.add(0), rig.add(1)
        await _settle()
        rig.queue.on_terminal_event(a.request_key)
        rig.host.refresh()
        rig.press("key1", after=after)
        assert b.future.done() is decided

    _run(body)


@pytest.mark.parametrize(("after", "decided"), [(0.05, False), (1.0, True)])
def test_a_request_that_takes_the_screen_from_another_view_is_not_decided_at_once(
    tmp_path: Path, after: float, decided: bool
) -> None:
    async def body() -> None:
        rig = Rig(tmp_path, {"stub": StubView(), "approval": ApprovalLiveView()})
        rig.press("knob_cw")  # nothing to show yet: the stub is on screen
        b = rig.add(1)
        await _settle()
        rig.press("key1", after=after)
        assert b.future.done() is decided

    _run(body)


@pytest.mark.parametrize(("after", "decided"), [(0.05, False), (1.0, True)])
def test_a_change_of_the_keys_alone_closes_the_window(
    tmp_path: Path, after: float, decided: bool
) -> None:
    async def body() -> None:
        stub = StubView(focus=True)
        rig = Rig(tmp_path, {"stub": stub})
        pending = rig.add(0)
        stub.key = 1  # the stub redraws only when its key changes
        rig.host.refresh()  # the request is on screen now
        rig.clock[0] += 1.0  # that frame is long past: only the strip changes next
        stub.action = Decide(pending.id, pending.request_key, "allow")
        stub.keys = Bindings((Binding("1", "Confirm", "success"),), "", "")
        stub.key = 2
        rig.host.refresh()  # the same request, a new strip
        rig.press("key1", after=after)
        assert pending.future.done() is decided

    _run(body)


def test_scrolling_a_long_command_is_not_slowed(tmp_path: Path) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        rig.add(0, "\n".join(f"echo line {n}" for n in range(60)))
        await _settle()
        rig.press("knob_press")
        for _ in range(2):
            before = len(rig.display.pushes)
            rig.press("knob_press", after=0.1)
            assert len(rig.display.pushes) > before  # it scrolled again

    _run(body)


def test_a_display_that_never_accepted_the_next_frame_decides_nothing(tmp_path: Path) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        a, b = rig.add(0), rig.add(1)
        await _settle()
        rig.display.fail = True
        rig.queue.on_terminal_event(a.request_key)
        rig.host.refresh()
        rig.press("key1", after=1.0)
        assert not b.future.done()
        rig.display.fail = False
        rig.host.refresh()
        rig.press("key1", after=0.05)  # a fresh accept starts the window
        assert not b.future.done()
        rig.press("key1", after=1.0)
        assert b.future.done()

    _run(body)


@pytest.mark.parametrize("ts", [-1e9, 0.0, 1e12])
def test_the_window_runs_on_the_host_clock_not_the_inputs(tmp_path: Path, ts: float) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        rig.add(0)
        b = rig.add(1)
        await _settle()
        rig.press("key1", ts=ts)
        rig.press("key1", after=0.05, ts=ts + 5.0)
        assert not b.future.done()
        rig.press("key1", after=1.0, ts=ts)
        assert b.future.done()

    _run(body)


def test_a_dropped_input_logs_fixed_text_only(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        rig.add(0, MARKER)
        rig.add(1, MARKER)
        await _settle()
        with caplog.at_level(logging.DEBUG, logger="agent_desk.host"):
            rig.press("key1")
            rig.press("key1", after=0.05)
        dropped = [r for r in caplog.records if "dropped" in r.getMessage()]
        assert [r.getMessage() for r in dropped] == [
            "input dropped: the screen changed a moment ago"
        ]
        assert all(
            MARKER not in r.getMessage() and "key1" not in r.getMessage() for r in caplog.records
        )

    _run(body)


@pytest.mark.parametrize(("after", "scrolls"), [(0.05, False), (1.0, True)])
def test_the_knob_press_is_dropped_right_after_a_change_and_scrolls_later(
    tmp_path: Path, after: float, scrolls: bool
) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        rig.add(0, "\n".join(f"echo line {n}" for n in range(60)))
        await _settle()
        before = len(rig.display.pushes)
        rig.press("knob_press", after=after)
        assert (len(rig.display.pushes) > before) is scrolls

    _run(body)
