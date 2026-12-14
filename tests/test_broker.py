import asyncio
import re
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest

import agent_desk.daemon
from agent_desk.core.events import Decision, Event
from agent_desk.daemon.broker import Broker, Pending


def _event(key: str = "s1:Bash:aaaa", session: str = "s1") -> Event:
    return Event(
        "permission_requested",
        "claude-code",
        session,
        "/w",
        "2026-01-02T03:04:05Z",
        request_key=key,
        tool_name="Bash",
        tool_input={"command": "ls"},
        suggestions=None,
    )


def _run(body: Callable[[], Awaitable[None]]) -> None:
    asyncio.run(body())


def test_decide_allow_deny_and_pass_complete_the_right_way() -> None:
    async def body() -> None:
        broker = Broker()
        a, d, p = (broker.submit(_event()) for _ in range(3))
        allow = Decision("s1:Bash:aaaa", "allow", "console")
        deny = Decision("s1:Bash:aaaa", "deny", "source", "no")
        assert broker.decide(a.id, allow)
        assert broker.decide(d.id, deny)
        assert broker.decide(p.id, Decision("s1:Bash:aaaa", "pass", "console"))
        assert a.future.result() == allow
        assert d.future.result() == deny
        assert p.future.result() is None
        assert broker.pending() == []

    _run(body)


def test_a_late_or_mismatched_decision_is_ignored() -> None:
    async def body() -> None:
        broker = Broker()
        pending = broker.submit(_event())
        wrong = Decision("other-key", "allow", "console")
        assert not broker.decide(pending.id, wrong)
        assert not pending.future.done()
        assert broker.release(pending.id, "terminal")
        assert not broker.decide(pending.id, Decision("s1:Bash:aaaa", "allow", "console"))
        assert pending.future.result() is None

    _run(body)


def test_identical_requests_are_decided_independently_and_released_oldest_first() -> None:
    async def body() -> None:
        broker = Broker()
        first, second = broker.submit(_event()), broker.submit(_event())
        assert first.id != second.id
        assert broker.release_key("s1:Bash:aaaa", "terminal")
        assert first.future.done() and not second.future.done()
        assert broker.decide(second.id, Decision("s1:Bash:aaaa", "deny", "console"))
        assert second.future.result() is not None

    _run(body)


def test_release_session_only_touches_that_session() -> None:
    async def body() -> None:
        broker = Broker()
        mine = [broker.submit(_event(f"s1:Bash:{i}", "s1")) for i in range(2)]
        other = broker.submit(_event("s2:Bash:x", "s2"))
        assert broker.release_session("s1", "stop") == 2
        assert all(p.future.done() for p in mine)
        assert not other.future.done()

    _run(body)


def test_capacity_overflow_passes_immediately() -> None:
    async def body() -> None:
        outcomes: list[tuple[str, str]] = []
        broker = Broker(capacity=2, on_complete=lambda p, o, by: outcomes.append((o, by)))
        broker.submit(_event("k1"))
        broker.submit(_event("k2"))
        third = broker.submit(_event("k3"))
        assert third.future.result() is None
        assert outcomes == [("pass", "capacity")]
        assert len(broker.pending()) == 2

    _run(body)


def test_non_permission_events_cannot_be_submitted() -> None:
    async def body() -> None:
        broker = Broker()
        stopped = Event("stopped", "claude-code", "s1", "/w", "2026-01-02T03:04:05Z")
        try:
            broker.submit(stopped)
        except ValueError:
            return
        raise AssertionError("expected ValueError")

    _run(body)


def test_every_observer_runs_and_a_failing_one_changes_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def body() -> None:
        seen: list[str] = []

        def broken(p: Pending, o: str, by: str) -> None:
            raise RuntimeError("MARKER-7f3a")

        broker = Broker(on_complete=lambda p, o, by: seen.append("first"))
        broker.subscribe(broken)
        broker.subscribe(lambda p, o, by: seen.append("last"))
        pending = broker.submit(_event())
        assert broker.release(pending.id, "timeout")
        assert seen == ["first", "last"]
        assert pending.future.result() is None
        assert broker.pending() == []

    with caplog.at_level("ERROR", logger="agent_desk.broker"):
        _run(body)
    assert "completion observer failed" in caplog.text
    assert "RuntimeError" in caplog.text
    assert "MARKER-7f3a" not in caplog.text  # the type is logged, never the message


def test_never_decides_alone_every_exit_without_decide_is_a_pass() -> None:
    async def body() -> None:
        outcomes: list[str] = []
        broker = Broker(on_complete=lambda p, o, by: outcomes.append(o))
        items: list[Pending] = [broker.submit(_event(f"k{i}", "s1")) for i in range(5)]
        broker.release(items[0].id, "timeout")
        broker.release_key("k1", "terminal")
        broker.release_session("s1", "stop")  # frees k2..k4
        assert broker.release_all("shutdown") == 0
        assert [p.future.result() for p in items] == [None] * 5
        assert outcomes == ["pass"] * 5

    _run(body)


def test_never_decides_alone_no_daemon_code_builds_an_allow_or_deny() -> None:
    root = Path(agent_desk.daemon.__file__).parent
    offenders: list[str] = []
    construct = re.compile(r"Decision\([^)]*[\"'](allow|deny)[\"']")
    literal = re.compile(r"[\"']behavior[\"']\s*:\s*[\"'](allow|deny)[\"']")
    for path in root.glob("*.py"):
        text = path.read_text()
        if construct.search(text) or literal.search(text):
            offenders.append(path.name)
    assert offenders == []
