import asyncio
import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from agent_desk.core.events import Behavior, DecidedBy, Decision, Event, input_digest
from agent_desk.daemon.broker import Broker
from agent_desk.daemon.decision_log import DecisionLog
from agent_desk.daemon.queue import TOMBSTONES, ApprovalQueue, _classify
from tests.daemon_helpers import short_dir

MOMENT = datetime(2026, 5, 6, 7, 8, 9, 123000, tzinfo=UTC)
MARKER = "SECRET-CMD-123"


class Clock:
    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        return self.t


def _event(n: int = 0, session: str = "s1", command: str = "ls", key: str | None = None) -> Event:
    tool_input: dict[str, object] = {"command": command}
    return Event(
        "permission_requested",
        "claude-code",
        session,
        "/Users/dev/billing-api",
        "2026-01-02T03:04:05Z",
        request_key=key or f"{session}:Bash:k{n}",
        tool_name="Bash",
        tool_input=tool_input,
        suggestions=[{"type": "addRules", "note": MARKER}],
    )


def _decide(pending_key: str, behavior: Behavior = "allow", by: DecidedBy = "console") -> Decision:
    return Decision(pending_key, behavior, by)


def _lines(base: Path) -> list[dict[str, object]]:
    path = base / "data" / "decisions-2026-05.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def _run(body: Callable[[Path, Clock], Awaitable[None]]) -> None:
    async def wrapper() -> None:
        with short_dir() as base:
            await body(base, Clock())

    asyncio.run(wrapper())


def _queue(base: Path, clock: Clock, capacity: int = 256) -> ApprovalQueue:
    log = DecisionLog(base / "data", now=lambda: MOMENT)
    return ApprovalQueue(Broker(capacity=capacity), log, mono=clock, now=lambda: MOMENT)


def test_requests_are_listed_oldest_first_with_a_counter() -> None:
    async def body(base: Path, clock: Clock) -> None:
        q = _queue(base, clock)
        items = [q.add(_event(n)) for n in range(3)]
        assert [p.id for p in q.broker.pending()] == [p.id for p in items]
        assert q.count() == 3
        head = q.head()
        assert head is not None and head.id == items[0].id
        assert q.index() == 1

    _run(body)


def test_navigation_wraps_and_stays_put_when_there_is_nothing_to_move_to() -> None:
    async def body(base: Path, clock: Clock) -> None:
        q = _queue(base, clock)
        assert q.current() is None and q.index() == 0
        assert q.next() is None and q.previous() is None
        first = q.add(_event(0))
        assert q.next() is first and q.previous() is first
        second, third = q.add(_event(1)), q.add(_event(2))
        assert q.next() is second and q.index() == 2
        assert q.next() is third and q.index() == 3
        assert q.next() is first and q.index() == 1  # wraps
        assert q.previous() is third  # wraps back

    _run(body)


def test_cursor_falls_back_to_head_and_new_requests_do_not_move_it() -> None:
    async def body(base: Path, clock: Clock) -> None:
        q = _queue(base, clock)
        first, second = q.add(_event(0)), q.add(_event(1))
        q.next()
        assert q.current() is second
        q.add(_event(2))
        assert q.current() is second  # a new arrival does not steal the cursor
        q.resolve(second.id, _decide(second.request_key))
        assert q.current() is first  # its item is gone: back to the oldest

    _run(body)


def test_first_resolution_wins_and_a_second_is_logged_as_late() -> None:
    async def body(base: Path, clock: Clock) -> None:
        q = _queue(base, clock)
        p = q.add(_event(0))
        assert q.resolve(p.id, _decide(p.request_key, "allow")) == "decided"
        assert q.resolve(p.id, _decide(p.request_key, "deny", "source")) == "late"
        assert q.on_terminal_event(p.request_key) is False
        assert (await p.future) is not None
        lines = _lines(base)
        assert [(x["reason"], x["decision"], x["by"]) for x in lines] == [
            ("decided", "allow", "console"),
            ("late", "deny", "source"),
        ]

    _run(body)


def test_a_late_console_answer_after_a_terminal_answer_is_refused() -> None:
    async def body(base: Path, clock: Clock) -> None:
        q = _queue(base, clock)
        p = q.add(_event(0))
        assert q.on_terminal_event(p.request_key)
        assert q.resolve(p.id, _decide(p.request_key, "allow")) == "late"
        assert (await p.future) is None  # the hook was released with pass, never allowed
        assert [(x["reason"], x["by"], x["decision"]) for x in _lines(base)] == [
            ("terminal", "terminal", None),
            ("late", "console", "allow"),
        ]

    _run(body)


def test_session_end_abandons_only_that_session_and_stop_is_its_own_reason() -> None:
    async def body(base: Path, clock: Clock) -> None:
        q = _queue(base, clock)
        mine = [q.add(_event(n, "s1")) for n in range(2)]
        other = q.add(_event(0, "s2"))
        third = q.add(_event(5, "s3"))
        assert q.on_session_end("s1") == 2
        assert q.on_stop("s3") == 1
        assert all(p.future.done() for p in mine) and third.future.done()
        assert not other.future.done()
        reasons = sorted(str(x["reason"]) for x in _lines(base))
        assert reasons == ["abandoned", "abandoned", "stopped"]
        assert {x["by"] for x in _lines(base)} == {"system"}

    _run(body)


def test_defer_removes_the_request_and_passes() -> None:
    async def body(base: Path, clock: Clock) -> None:
        q = _queue(base, clock)
        p = q.add(_event(0))
        assert q.defer(p.id) is True
        assert (await p.future) is None
        assert q.count() == 0
        assert q.defer(p.id) is False
        (line,) = _lines(base)
        assert (line["decision"], line["by"], line["reason"]) == ("pass", "console", "deferred")

    _run(body)


def test_an_explicit_pass_decision_is_logged_as_deferred() -> None:
    async def body(base: Path, clock: Clock) -> None:
        q = _queue(base, clock)
        p = q.add(_event(0))
        assert q.resolve(p.id, _decide(p.request_key, "pass", "source")) == "decided"
        (line,) = _lines(base)
        assert (line["decision"], line["by"], line["reason"]) == ("pass", "source", "deferred")

    _run(body)


def test_decisions_survive_a_log_that_cannot_be_written() -> None:
    async def body(base: Path, clock: Clock) -> None:
        blocked = base / "data"
        blocked.write_text("a file where the log directory should be")
        log = DecisionLog(blocked, now=lambda: MOMENT)
        q = ApprovalQueue(Broker(), log, mono=clock, now=lambda: MOMENT)
        p = q.add(_event(0))
        decision = _decide(p.request_key, "allow")
        assert q.resolve(p.id, decision) == "decided"
        assert (await p.future) == decision
        assert q.resolve(p.id, decision) == "late"

    _run(body)


def test_a_late_line_takes_its_fields_from_the_resolved_request() -> None:
    async def body(base: Path, clock: Clock) -> None:
        q = _queue(base, clock)
        p = q.add(_event(0, "s9", "make deploy"))
        q.on_terminal_event(p.request_key)
        q.resolve(p.id, _decide(p.request_key, "allow", "source"))
        late = _lines(base)[-1]
        assert late["reason"] == "late"
        assert (late["agent"], late["session_id"], late["tool_name"]) == (
            "claude-code",
            "s9",
            "Bash",
        )
        assert late["cwd"] == "/Users/dev/billing-api"
        assert late["input_hash"] == input_digest({"command": "make deploy"})
        assert (late["decision"], late["by"]) == ("allow", "source")

    _run(body)


def test_unknown_and_mismatched_attempts_are_logged_and_change_nothing() -> None:
    async def body(base: Path, clock: Clock) -> None:
        q = _queue(base, clock)
        p = q.add(_event(0))
        assert q.resolve("nope", _decide("whatever")) == "unknown"
        assert q.resolve(p.id, _decide("s1:Bash:other")) == "mismatch"
        assert not p.future.done() and q.count() == 1
        unknown, mismatch = _lines(base)
        assert unknown["reason"] == "unknown_key" and unknown["session_id"] is None
        assert mismatch["reason"] == "key_mismatch" and mismatch["session_id"] == "s1"
        assert mismatch["latency_ms"] is None

    _run(body)


def test_capacity_and_shutdown_are_logged() -> None:
    async def body(base: Path, clock: Clock) -> None:
        q = _queue(base, clock, capacity=1)
        q.add(_event(0))
        q.add(_event(1))  # over capacity: passes immediately
        assert q.shutdown() == 1
        assert [x["reason"] for x in _lines(base)] == ["capacity", "shutdown"]

    _run(body)


def test_latency_comes_from_the_injected_clock_and_timestamps_are_utc() -> None:
    async def body(base: Path, clock: Clock) -> None:
        q = _queue(base, clock)
        p = q.add(_event(0))
        clock.t += 2.5
        q.resolve(p.id, _decide(p.request_key))
        (line,) = _lines(base)
        assert line["latency_ms"] == 2500
        assert line["ts"] == "2026-05-06T07:08:09.123Z"

    _run(body)


def test_tombstones_are_bounded() -> None:
    async def body(base: Path, clock: Clock) -> None:
        q = _queue(base, clock, capacity=TOMBSTONES + 100)
        items = [q.add(_event(n)) for n in range(TOMBSTONES + 50)]
        for p in items:
            q.resolve(p.id, _decide(p.request_key))
        assert q.resolve(items[0].id, _decide(items[0].request_key)) == "unknown"
        assert q.resolve(items[-1].id, _decide(items[-1].request_key)) == "late"

    _run(body)


def test_the_log_never_contains_the_raw_tool_input() -> None:
    async def body(base: Path, clock: Clock) -> None:
        q = _queue(base, clock)
        command = f"curl -H 'Authorization: {MARKER}' https://example.invalid"
        events = [_event(n, "s1", command) for n in range(7)]
        pend = [q.add(e) for e in events]
        q.resolve(pend[0].id, _decide(pend[0].request_key, "allow"))
        q.resolve(pend[1].id, _decide(pend[1].request_key, "deny", "source"))
        q.defer(pend[2].id)
        q.on_terminal_event(pend[3].request_key)
        q.on_stop("s1")  # frees the rest
        q.resolve(pend[0].id, _decide(pend[0].request_key))  # late
        q.resolve("ghost", _decide("x"))  # unknown
        text = (base / "data" / "decisions-2026-05.jsonl").read_text()
        assert MARKER not in text and "curl" not in text and "example.invalid" not in text
        assert all(
            x["input_hash"] in (input_digest({"command": command}), None) for x in _lines(base)
        )
        assert "suggestions" not in text and "addRules" not in text

    _run(body)


@pytest.mark.parametrize(
    ("outcome", "released_by", "expected"),
    [
        ("allow", "console", ("allow", "console", "decided")),
        ("deny", "source", ("deny", "source", "decided")),
        ("pass", "console", ("pass", "console", "deferred")),
        ("pass", "source", ("pass", "source", "deferred")),
        ("pass", "deferred", ("pass", "console", "deferred")),
        ("pass", "terminal", (None, "terminal", "terminal")),
        ("pass", "abandoned", ("pass", "system", "abandoned")),
        ("pass", "stop", ("pass", "system", "stopped")),
        ("pass", "timeout", ("pass", "system", "timeout")),
        ("pass", "shutdown", ("pass", "system", "shutdown")),
        ("pass", "capacity", ("pass", "system", "capacity")),
    ],
)
def test_how_a_request_ended_maps_to_the_log_columns(
    outcome: str, released_by: str, expected: tuple[str | None, str, str]
) -> None:
    assert _classify(outcome, released_by) == expected
