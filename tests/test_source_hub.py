"""The source hub against real test sources, a real broker and queue, and a temporary log."""

import asyncio
import contextlib
import dataclasses
import json
import time
from collections.abc import AsyncIterator, Callable, Coroutine, Mapping
from dataclasses import dataclass, field
from importlib.metadata import EntryPoint
from pathlib import Path
from typing import Any

import pytest

from agent_desk.core.events import Decision, Event
from agent_desk.core.sources import SourceLimits, SourceResolved
from agent_desk.daemon.broker import Broker, Pending
from agent_desk.daemon.decision_log import DecisionLog
from agent_desk.daemon.queue import ApprovalQueue
from agent_desk.daemon.source_hub import SourceHub, SourceSpec, frozen, load_source_specs
from tests.daemon_helpers import short_dir
from tests.plugins.sources import (
    BlockingSource,
    EagerSource,
    FloodSource,
    GoodSource,
    HungStopSource,
    RaisingSource,
    RaisingStartSource,
    SlowAsyncSource,
    SlowStartSource,
    SyncMethodsSource,
    WrongLoopSource,
    broken_factory,
)
from tests.timing_helpers import bounded

FAST = SourceLimits(
    call_timeout=5.0,
    start_timeout=5.0,
    stop_timeout=0.3,
    hung_after=30.0,
)
# Only the tests that measure an overrun use these: everything else gets room for a loaded machine.
TIGHT = dataclasses.replace(FAST, call_timeout=0.3, start_timeout=0.5, hung_after=0.8)
LONG_MESSAGE = "do not deploy on friday"


def spec(
    name: str,
    source: object,
    *,
    decide: bool = True,
    settings: Mapping[str, object] | None = None,
) -> SourceSpec:
    return SourceSpec(name, lambda _settings: source, settings or {}, decide)


@dataclass
class Harness:
    base: Path
    queue: ApprovalQueue
    hub: SourceHub
    statuses: list[tuple[str, str, str | None]] = field(default_factory=list)
    count: int = 0

    def lines(self) -> list[dict[str, Any]]:
        files = sorted((self.base / "data").glob("decisions-*.jsonl"))
        return [json.loads(line) for f in files for line in f.read_text().splitlines()]

    def add(self, command: str = "make deploy") -> Pending:
        self.count += 1
        event = Event(
            "permission_requested",
            "claude-code",
            "session-1",
            "/Users/someone/work/billing-api",
            "2026-12-03T10:11:12Z",
            request_key=f"session-1:Bash:{self.count:016x}",
            tool_name="Bash",
            tool_input={"command": command},
            suggestions=None,
        )
        return self.queue.add(event)

    def console(self, pending: Pending, behavior: str = "allow") -> str:
        decision = Decision(pending.request_key, behavior, "console")  # type: ignore[arg-type]
        return self.queue.resolve(pending.id, decision)

    def tickets(self, name: str) -> dict[str, Any]:
        return self.hub._sources[name].tickets


@contextlib.asynccontextmanager
async def harness(
    specs: list[SourceSpec], limits: SourceLimits = FAST, start: bool = True
) -> AsyncIterator[Harness]:
    with short_dir() as base:
        queue = ApprovalQueue(Broker(), DecisionLog(base / "data"))
        statuses: list[tuple[str, str, str | None]] = []
        hub = SourceHub(queue, specs, limits=limits, on_status=lambda *a: statuses.append(a))
        h = Harness(base, queue, hub, statuses)
        if start:
            hub.start()
        try:
            yield h
        finally:
            await bounded(hub.stop(), "hub stop")


async def until(check: Callable[[], object], what: str, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while not check():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        await asyncio.sleep(0.01)


async def shown(h: Harness, source: GoodSource, n: int, name: str = "good") -> str:
    """Wait until `source` has been shown `n` requests and the last ticket is answerable."""
    await until(lambda: len(source.requests) >= n, f"request {n} shown")
    ticket = source.requests[n - 1].ticket
    await until(
        lambda: ticket not in h.tickets(name) or h.tickets(name)[ticket].answerable,
        "ticket answerable",
    )
    return ticket


def run(body: Callable[[], Coroutine[object, object, None]]) -> None:
    asyncio.run(body())


# --- delivery -----------------------------------------------------------------------------------


def test_requests_are_shown_oldest_first_including_the_ones_open_before_start() -> None:
    async def body() -> None:
        good = GoodSource()
        async with harness([spec("good", good)], start=False) as h:
            first, second = h.add("first"), h.add("second")
            h.hub.start()
            await shown(h, good, 2)
            third = h.add("third")
            await shown(h, good, 3)
            assert [r.body for r in good.requests] == [("first",), ("second",), ("third",)]
            assert len({r.ticket for r in good.requests}) == 3
            assert first.id != second.id != third.id

    run(body)


def test_a_request_that_ended_before_delivery_is_never_shown() -> None:
    async def body() -> None:
        good = GoodSource()
        async with harness([spec("good", good)], start=False) as h:
            gone = h.add("gone")
            h.console(gone)
            h.add("kept")
            h.hub.start()
            await shown(h, good, 1)
            await asyncio.sleep(0.1)
            assert [r.body for r in good.requests] == [("kept",)]
            assert good.resolved == []

    run(body)


@pytest.mark.parametrize(
    ("end", "outcome", "by"),
    [
        ("console_allow", "allow", "console"),
        ("console_deny", "deny", "console"),
        ("defer", "pass", "console"),
        ("terminal", "pass", "terminal"),
        ("stop", "pass", "system"),
        ("timeout", "pass", "system"),
    ],
)
def test_every_ending_is_told_with_its_outcome_and_who(end: str, outcome: str, by: str) -> None:
    async def body() -> None:
        good = GoodSource()
        async with harness([spec("good", good)]) as h:
            pending = h.add()
            ticket = await shown(h, good, 1)
            if end == "console_allow":
                h.console(pending, "allow")
            elif end == "console_deny":
                h.console(pending, "deny")
            elif end == "defer":
                h.queue.defer(pending.id)
            elif end == "terminal":
                h.queue.on_terminal_event(pending.request_key)
            elif end == "stop":
                h.queue.on_stop("session-1")
            else:
                h.queue.release_timeout(pending.id)
            await until(lambda: good.resolved, "resolved")
            assert good.resolved == [SourceResolved(ticket, outcome, by, False)]  # type: ignore[arg-type]

    run(body)


# --- answers ------------------------------------------------------------------------------------


def test_an_accepted_allow_decides_by_source_and_logs_the_name() -> None:
    async def body() -> None:
        good = GoodSource()
        async with harness([spec("phone", good)]) as h:
            pending = h.add()
            ticket = await shown(h, good, 1, "phone")
            assert await bounded(good.answer_later(ticket, "allow"), "answer") == "accepted"
            decision = await bounded(pending.future, "decision")
            assert decision is not None
            assert (decision.behavior, decision.by) == ("allow", "source")
            assert decision.updated_permissions is None
            line = h.lines()[-1]
            assert (line["by"], line["source"], line["reason"]) == ("source", "phone", "decided")
            await until(lambda: good.resolved, "resolved")
            assert good.resolved == [SourceResolved(ticket, "allow", "source", True)]

    run(body)


def test_a_deny_carries_its_message_to_the_decision_and_not_to_the_log() -> None:
    async def body() -> None:
        good = GoodSource()
        async with harness([spec("phone", good)]) as h:
            pending = h.add()
            ticket = await shown(h, good, 1, "phone")
            assert (
                await bounded(good.answer_later(ticket, "deny", LONG_MESSAGE), "answer")
                == "accepted"
            )
            decision = await bounded(pending.future, "decision")
            assert decision is not None and decision.message == LONG_MESSAGE
            assert LONG_MESSAGE not in json.dumps(h.lines())

    run(body)


def test_another_source_learns_the_ending_without_the_winner_name() -> None:
    async def body() -> None:
        a, b = GoodSource(), GoodSource()
        async with harness([spec("alpha", a), spec("beta", b)]) as h:
            h.add()
            ticket_a = await shown(h, a, 1, "alpha")
            ticket_b = await shown(h, b, 1, "beta")
            assert ticket_a != ticket_b
            assert await bounded(a.answer_later(ticket_a, "allow"), "answer") == "accepted"
            await until(lambda: b.resolved, "beta told")
            assert b.resolved == [SourceResolved(ticket_b, "allow", "source", False)]
            assert "alpha" not in repr(b.resolved)

    run(body)


def test_tickets_are_per_source() -> None:
    async def body() -> None:
        a, b = GoodSource(), GoodSource()
        async with harness([spec("alpha", a), spec("beta", b)]) as h:
            pending = h.add()
            ticket_a = await shown(h, a, 1, "alpha")
            await shown(h, b, 1, "beta")
            assert await bounded(b.answer_later(ticket_a, "allow"), "answer") == "unknown"
            assert not pending.future.done()
            line = h.lines()[-1]
            assert (line["reason"], line["source"], line["session_id"]) == (
                "unknown_key",
                "beta",
                None,
            )

    run(body)


def test_a_made_up_ticket_is_unknown_and_logged() -> None:
    async def body() -> None:
        good = GoodSource()
        async with harness([spec("good", good)]) as h:
            h.add()
            await shown(h, good, 1)
            assert await bounded(good.answer_later("f" * 32, "deny"), "answer") == "unknown"
            assert h.lines()[-1]["reason"] == "unknown_key"

    run(body)


def test_a_second_answer_to_one_ticket_is_late() -> None:
    async def body() -> None:
        good = GoodSource()
        async with harness([spec("good", good)]) as h:
            h.add()
            ticket = await shown(h, good, 1)
            assert await bounded(good.answer_later(ticket, "allow"), "answer") == "accepted"
            assert await bounded(good.answer_later(ticket, "deny"), "answer") == "late"
            reasons = [(x["reason"], x["source"]) for x in h.lines()]
            assert reasons == [("decided", "good"), ("late", "good")]

    run(body)


def test_an_answer_after_the_console_is_late_and_logged() -> None:
    async def body() -> None:
        good = GoodSource()
        async with harness([spec("good", good)]) as h:
            pending = h.add()
            ticket = await shown(h, good, 1)
            assert h.console(pending) == "decided"
            assert await bounded(good.answer_later(ticket, "deny"), "answer") == "late"
            late = h.lines()[-1]
            assert (late["reason"], late["by"], late["source"]) == ("late", "source", "good")
            assert late["session_id"] == "session-1"

    run(body)


def test_the_console_and_a_source_race_and_exactly_one_wins_every_round() -> None:
    async def body() -> None:
        good = GoodSource()
        async with harness([spec("good", good)]) as h:
            for round_ in range(20):
                pending = h.add(f"round {round_}")
                ticket = await shown(h, good, round_ + 1)
                before = len(h.lines())
                if round_ % 2:
                    answer = good.answer_later(ticket, "deny")
                    console = h.console(pending)
                else:
                    console = h.console(pending)
                    answer = good.answer_later(ticket, "deny")
                result = await bounded(answer, "answer")
                lines = h.lines()[before:]
                reasons = sorted(x["reason"] for x in lines)
                assert reasons == ["decided", "late"], f"round {round_}: {reasons}"
                assert (console, result) in (("decided", "late"), ("late", "accepted")), round_

    run(body)


def test_an_answer_from_inside_on_request_is_not_ready() -> None:
    async def body() -> None:
        eager = EagerSource()
        async with harness([spec("eager", eager)]) as h:
            pending = h.add()
            await until(lambda: eager.results, "eager answered")
            assert eager.results == ["not_ready"]
            assert not pending.future.done()
            line = h.lines()[-1]
            assert (line["reason"], line["session_id"]) == ("not_ready", "session-1")

    run(body)


def test_allow_on_a_cut_request_is_incomplete_and_deny_is_accepted() -> None:
    async def body() -> None:
        good = GoodSource()
        small = dataclasses.replace(FAST, detail_lines=2)
        async with harness([spec("good", good)], small) as h:
            pending = h.add("one\ntwo\nthree")
            ticket = await shown(h, good, 1)
            assert good.requests[0].complete is False
            assert await bounded(good.answer_later(ticket, "allow"), "answer") == "incomplete"
            assert not pending.future.done()
            assert h.lines()[-1]["reason"] == "incomplete_detail"
            assert await bounded(good.answer_later(ticket, "deny"), "answer") == "accepted"
            decision = await bounded(pending.future, "decision")
            assert decision is not None and decision.behavior == "deny"

    run(body)


def test_an_observing_source_sees_requests_and_every_answer_is_read_only() -> None:
    async def body() -> None:
        watcher = GoodSource()
        async with harness([spec("watch", watcher, decide=False)]) as h:
            pending = h.add()
            ticket = await shown(h, watcher, 1, "watch")
            assert watcher.requests[0].body == ("make deploy",)
            for behavior in ("allow", "deny"):
                assert (
                    await bounded(watcher.answer_later(ticket, behavior), "answer") == "read_only"
                )
            assert not pending.future.done()
            assert [x["reason"] for x in h.lines()] == ["read_only", "read_only"]

    run(body)


@pytest.mark.parametrize(
    ("behavior", "message"),
    [
        ("pass", None),
        ("ALLOW", None),
        ("allow", "a message on allow"),
        ("deny", "x" * 281),
        ("deny", "two\nlines"),
        ("deny", "hidden ‮ override"),
        ("deny", ""),
    ],
)
def test_every_bad_shape_is_invalid_and_logged_without_the_message(
    behavior: str, message: str | None
) -> None:
    async def body() -> None:
        good = GoodSource()
        async with harness([spec("good", good)]) as h:
            pending = h.add()
            ticket = await shown(h, good, 1)
            assert (
                await bounded(good.answer_later(ticket, behavior, message), "answer") == "invalid"
            )
            assert not pending.future.done()
            line = h.lines()[-1]
            assert (line["reason"], line["source"]) == ("invalid_answer", "good")
            if message:
                assert message[:20] not in json.dumps(line)

    run(body)


@pytest.mark.parametrize("ticket", [42, None, "A" * 32, "a" * 31])
def test_a_bad_ticket_is_invalid(ticket: object) -> None:
    async def body() -> None:
        good = GoodSource()
        async with harness([spec("good", good)]) as h:
            h.add()
            await shown(h, good, 1)
            assert await bounded(good.answer_later(ticket, "allow"), "answer") == "invalid"
            assert h.lines()[-1]["reason"] == "invalid_answer"

    run(body)


def test_answer_from_another_loop_raises_there_and_decides_nothing() -> None:
    async def body() -> None:
        wrong = WrongLoopSource()
        async with harness([spec("wrong", wrong)]) as h:
            pending = h.add()
            ticket = await shown(h, wrong, 1, "wrong")
            error = await bounded(
                asyncio.to_thread(wrong.answer_elsewhere, ticket), "answer elsewhere"
            )
            assert isinstance(error, RuntimeError)
            assert not pending.future.done() and h.lines() == []

    run(body)


# --- breakers -----------------------------------------------------------------------------------


def test_a_flood_is_rate_limited_and_disables_the_source_and_spares_the_others() -> None:
    async def body() -> None:
        flood, good = FloodSource(), GoodSource()
        limits = dataclasses.replace(FAST, answer_burst=5, answer_rate=1.0, refusal_limit=30)
        async with harness([spec("flood", flood), spec("good", good)], limits) as h:
            h.add()
            await until(lambda: h.hub.state("flood") == "disabled", "flood disabled", 10.0)
            assert ("flood", "disabled", "flood") in h.statuses
            assert ("flood", "rate_limited", None) in h.statuses
            assert "rate_limited" in flood.results
            assert len([x for x in h.lines() if x["source"] == "flood"]) <= 6
            pending = h.add("after the flood")
            ticket = await shown(h, good, 2)
            assert await bounded(good.answer_later(ticket, "allow"), "answer") == "accepted"
            assert (await bounded(pending.future, "decision")) is not None

    run(body)


def test_three_raises_in_a_row_disable_a_source_and_a_success_resets_the_count() -> None:
    async def body() -> None:
        raising = RaisingSource()
        async with harness([spec("raising", raising)]) as h:
            h.add("one")
            h.add("two")
            await until(lambda: len(raising.requests) == 2, "two raises")
            raising.failing = False
            h.add("three")
            await until(lambda: len(raising.requests) == 3, "a success")
            raising.failing = True
            h.add("four")
            h.add("five")
            await until(lambda: len(raising.requests) == 5, "two more raises")
            await asyncio.sleep(0.1)
            assert h.hub.state("raising") == "running"
            h.add("six")
            await until(lambda: h.hub.state("raising") == "disabled", "disabled")
            assert ("raising", "disabled", "failures") in h.statuses

    run(body)


def test_a_raising_call_revokes_its_ticket() -> None:
    async def body() -> None:
        raising = RaisingSource()
        async with harness([spec("raising", raising)]) as h:
            pending = h.add()
            await until(lambda: raising.requests, "shown")
            ticket = raising.requests[0].ticket
            await until(lambda: ticket not in h.tickets("raising"), "revoked")
            assert await bounded(raising.answer_later(ticket, "allow"), "answer") == "unknown"
            assert not pending.future.done()

    run(body)


def test_a_slow_async_source_times_out_and_is_disabled_and_the_good_one_keeps_working() -> None:
    async def body() -> None:
        slow, good = SlowAsyncSource(), GoodSource()
        async with harness([spec("slow", slow), spec("good", good)], TIGHT) as h:
            for n in range(3):
                h.add(f"r{n}")
            await until(lambda: h.hub.state("slow") == "disabled", "slow disabled", 5.0)
            assert ("slow", "disabled", "failures") in h.statuses
            pending = h.add("still answered")
            ticket = await shown(h, good, 4)
            assert await bounded(good.answer_later(ticket, "allow"), "answer") == "accepted"
            assert (await bounded(pending.future, "decision")) is not None

    run(body)


def test_a_blocked_source_is_disabled_as_hung_and_the_good_one_keeps_working() -> None:
    async def body() -> None:
        blocking, good = BlockingSource(), GoodSource()
        async with harness([spec("blocked", blocking), spec("good", good)], TIGHT) as h:
            h.add()
            await until(blocking.entered.is_set, "blocked")
            pending = h.add("next")
            ticket = await shown(h, good, 2)
            assert await bounded(good.answer_later(ticket, "allow"), "answer") == "accepted"
            assert (await bounded(pending.future, "decision")) is not None
            await until(lambda: h.hub.state("blocked") == "disabled", "hung", 5.0)
            assert ("blocked", "disabled", "hung") in h.statuses
            blocking.release.set()

    run(body)


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        (RaisingStartSource(), "start_failed"),
        (SlowStartSource(), "start_timeout"),
        (SyncMethodsSource(), "contract"),
    ],
)
def test_a_bad_start_disables_at_once_with_its_reason(source: object, reason: str) -> None:
    async def body() -> None:
        async with harness([spec("bad", source)], TIGHT) as h:
            await until(lambda: h.hub.state("bad") == "disabled", "disabled")
            assert h.statuses == [("bad", "disabled", reason)]

    run(body)


def test_a_broken_factory_disables_at_once() -> None:
    async def body() -> None:
        broken = SourceSpec("broken", broken_factory, {}, True)
        async with harness([broken]) as h:
            await until(lambda: h.hub.state("broken") == "disabled", "disabled")
            assert h.statuses == [("broken", "disabled", "start_failed")]

    run(body)


def test_disable_revokes_before_stop_so_a_racing_answer_never_lands() -> None:
    async def body() -> None:
        good = GoodSource()
        async with harness([spec("good", good)]) as h:
            pending = h.add()
            ticket = await shown(h, good, 1)
            h.hub.apply([], [])  # removed: revoked at once
            assert h.tickets("good") == {}
            assert await bounded(good.answer_later(ticket, "allow"), "answer") == "disabled"
            assert not pending.future.done()
            await until(lambda: good.stopped, "stopped")
            assert ("good", "disabled", "removed") in h.statuses

    run(body)


# --- reload -------------------------------------------------------------------------------------


def test_moving_a_source_to_observe_makes_its_next_answer_read_only() -> None:
    async def body() -> None:
        good = GoodSource()
        async with harness([spec("good", good)]) as h:
            pending = h.add()
            ticket = await shown(h, good, 1)
            h.hub.apply([], ["good"])
            assert await bounded(good.answer_later(ticket, "allow"), "answer") == "read_only"
            assert not pending.future.done()

    run(body)


def test_a_reload_never_grants_or_starts_anything() -> None:
    async def body() -> None:
        watcher = GoodSource()
        async with harness([spec("watch", watcher, decide=False)]) as h:
            await until(lambda: h.hub.state("watch") == "running", "running")
            h.hub.apply(["watch", "newcomer"], [])
            assert not h.hub.can_decide("watch")
            assert h.hub.state("newcomer") is None
            assert ("watch", "restart_to_enable", None) in h.statuses
            assert ("newcomer", "restart_to_enable", None) in h.statuses

    run(body)


# --- stopping -----------------------------------------------------------------------------------


def test_stop_returns_in_time_with_a_hung_stop() -> None:
    async def body() -> None:
        hung, good = HungStopSource(), GoodSource()
        async with harness([spec("hung", hung), spec("good", good)]) as h:
            await until(lambda: h.hub.state("good") == "running", "running")
            started = time.monotonic()
            await bounded(h.hub.stop(), "hub stop")
            assert time.monotonic() - started < FAST.stop_timeout + 1.5
            assert good.stopped

    run(body)


def test_after_stop_no_answer_lands_and_no_ending_is_told() -> None:
    async def body() -> None:
        good = GoodSource()
        async with harness([spec("good", good)]) as h:
            pending = h.add()
            ticket = await shown(h, good, 1)
            await bounded(h.hub.stop(), "hub stop")
            source = h.hub._sources["good"]
            assert (
                await bounded(h.hub.verdict(source, ticket, "allow", None), "verdict") == "disabled"
            )
            assert good.loop is not None and good.loop.is_closed()  # nothing can even be sent
            h.queue.shutdown()
            await asyncio.sleep(0.05)
            assert good.resolved == [] and (await bounded(pending.future, "decision")) is None

    run(body)


# --- loading --------------------------------------------------------------------------------------

GROUP = "agent_desk.sources"


def entry(name: str, target: str) -> EntryPoint:
    return EntryPoint(name, target, GROUP)


def test_only_named_sources_are_imported() -> None:
    eps = [
        entry("good", "tests.plugins.sources:GoodSource"),
        entry("broken", "tests.plugins.broken:factory"),
    ]
    loaded = load_source_specs(["good"], [], {}, eps)
    assert [(s.name, s.can_decide) for s in loaded.specs] == [("good", True)]
    assert loaded.problems == ()


def test_a_named_broken_source_is_skipped_with_a_log(caplog: pytest.LogCaptureFixture) -> None:
    eps = [entry("broken", "tests.plugins.broken:factory")]
    loaded = load_source_specs(["broken"], [], {}, eps)
    assert loaded.specs == () and loaded.problems == (("broken", "failed"),)
    assert any("failed to load" in r.getMessage() for r in caplog.records)


def test_a_name_provided_twice_loads_neither(caplog: pytest.LogCaptureFixture) -> None:
    eps = [
        entry("good", "tests.plugins.sources:GoodSource"),
        entry("good", "tests.plugins.sources:EagerSource"),
    ]
    loaded = load_source_specs(["good"], [], {}, eps)
    assert loaded.specs == () and loaded.problems == (("good", "ambiguous"),)
    assert any("provided twice" in r.getMessage() for r in caplog.records)


def test_an_enabled_source_that_is_not_installed_is_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    loaded = load_source_specs(["absent"], ["missing"], {}, [])
    assert loaded.problems == (("absent", "not_installed"), ("missing", "not_installed"))
    assert len([r for r in caplog.records if "not installed" in r.getMessage()]) == 2


def test_observe_names_load_without_decide_rights_and_settings_arrive() -> None:
    eps = [entry("watch", "tests.plugins.sources:GoodSource")]
    loaded = load_source_specs([], ["watch"], {"watch": {"dir": "/tmp/x"}}, eps)
    assert [(s.name, s.can_decide, dict(s.settings)) for s in loaded.specs] == [
        ("watch", False, {"dir": "/tmp/x"})
    ]


def test_settings_reach_the_source_read_only() -> None:
    async def body() -> None:
        good = GoodSource()
        received: list[Mapping[str, object]] = []

        def factory(settings: Mapping[str, object]) -> GoodSource:
            received.append(settings)
            return good

        original: dict[str, object] = {"dir": "/tmp/x", "nested": {"list": [1, 2]}}
        async with harness([SourceSpec("good", factory, original, True)]) as h:
            await until(lambda: h.hub.state("good") == "running", "running")
            settings = received[0]
            with pytest.raises(TypeError):
                settings["dir"] = "/elsewhere"  # type: ignore[index]
            nested = settings["nested"]
            assert isinstance(nested, Mapping)
            assert nested["list"] == (1, 2)
            assert original == {"dir": "/tmp/x", "nested": {"list": [1, 2]}}

    run(body)


def test_frozen_copies_deeply() -> None:
    value: dict[str, object] = {"a": {"b": [1, {"c": 2}]}}
    copy = frozen(value)
    assert isinstance(copy, Mapping)
    inner = copy["a"]
    assert isinstance(inner, Mapping)
    items = inner["b"]
    assert isinstance(items, tuple) and isinstance(items[1], Mapping) and items[1]["c"] == 2


def test_answers_waiting_for_a_verdict_are_capped() -> None:
    async def body() -> None:
        good = GoodSource()
        limits = dataclasses.replace(FAST, answers_in_flight=2, answer_burst=100, call_timeout=10.0)
        async with harness([spec("good", good)], limits) as h:
            h.add()
            await shown(h, good, 1)
            answers = [good.answer_later("f" * 32, "deny") for _ in range(5)]
            time.sleep(0.5)  # hold the daemon loop: every answer is waiting for its verdict
            results = sorted(
                await bounded(asyncio.gather(*answers), "capped answers", timeout=20.0)
            )
            assert results == ["rate_limited"] * 3 + ["unknown"] * 2

    run(body)


def test_too_many_refused_answers_disable_a_source_as_flood() -> None:
    async def body() -> None:
        good, other = GoodSource(), GoodSource()
        limits = dataclasses.replace(FAST, refusal_limit=5, answer_burst=100, answer_rate=100.0)
        async with harness([spec("good", good), spec("other", other)], limits) as h:
            h.add()
            await shown(h, good, 1)
            for _ in range(5):
                assert await bounded(good.answer_later("f" * 32, "deny"), "answer") == "unknown"
            assert h.hub.state("good") == "running"
            assert await bounded(good.answer_later("f" * 32, "deny"), "answer") == "unknown"
            assert h.hub.state("good") == "disabled"
            assert ("good", "disabled", "flood") in h.statuses
            assert not any(event == "rate_limited" for _, event, _ in h.statuses)
            assert h.hub.state("other") == "running"

    run(body)


def test_a_failing_status_callback_logs_the_type_and_not_the_message(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def boom(*_args: object) -> None:
        raise RuntimeError("MARKER-7f3a")

    with short_dir() as base:
        queue = ApprovalQueue(Broker(), DecisionLog(base / "data"))
        hub = SourceHub(queue, [], limits=FAST, on_status=boom)
        with caplog.at_level("ERROR", logger="agent_desk.sources"):
            hub._status("phone", "started")
    assert "source status callback failed" in caplog.text
    assert "RuntimeError" in caplog.text
    assert "MARKER-7f3a" not in caplog.text
