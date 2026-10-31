"""The approval queue: ordered open requests, a cursor for the knob, and the decision log.

A thin layer over `Broker`. The broker owns the ordered list and the first-resolution-wins rule;
the queue adds navigation, tells a late answer from an unknown one, and writes one log line for
every way a request can end, by observing the broker (so no path escapes the log).

Like the broker, the queue never decides anything: `resolve` forwards a caller's decision to
`Broker.decide` unchanged, and every other way out completes the request with no decision.
Log records are built from a fixed list of fields; the raw tool input is never copied.

Anything that watches the queue (the view host) subscribes with `subscribe_changes` and is told,
with no arguments, after a request is added, after any request completes, and after the cursor
moves. It then reads whatever it needs from the queue.
"""

import logging
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from agent_desk.core.events import Decision, Event, input_digest
from agent_desk.daemon.broker import Broker, Pending
from agent_desk.daemon.decision_log import DecisionLog, utc_now

Resolution = Literal["decided", "late", "unknown", "mismatch"]

_log = logging.getLogger("agent_desk.queue")

TOMBSTONES = 1024

_REASONS = {
    "abandoned": "abandoned",
    "stop": "stopped",
    "timeout": "timeout",
    "shutdown": "shutdown",
    "capacity": "capacity",
}


@dataclass(frozen=True, slots=True)
class _Seen:
    """What the log may know about a request. Deliberately not the event itself."""

    agent: str
    session_id: str
    cwd: str
    tool_name: str | None
    input_hash: str | None

    @classmethod
    def of(cls, pending: Pending) -> _Seen:
        event = pending.event
        digest = input_digest(event.tool_input) if event.tool_input is not None else None
        return cls(event.agent, event.session_id, event.cwd, event.tool_name, digest)


def _classify(outcome: str, released_by: str) -> tuple[str | None, str, str]:
    """(decision, by, reason) for the log, from how the broker completed a request."""
    if released_by in ("console", "source"):
        if outcome in ("allow", "deny"):
            return outcome, released_by, "decided"
        return "pass", released_by, "deferred"
    if released_by == "deferred":
        return "pass", "console", "deferred"
    if released_by == "terminal":
        return None, "terminal", "terminal"
    return "pass", "system", _REASONS.get(released_by, released_by)


class ApprovalQueue:
    def __init__(
        self,
        broker: Broker,
        log: DecisionLog,
        *,
        mono: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = utc_now,
    ) -> None:
        self.broker = broker
        self._log = log
        self._mono = mono
        self._now = now
        self._added: dict[str, float] = {}
        self._seen: OrderedDict[str, _Seen] = OrderedDict()
        self._cursor: str | None = None
        self._listeners: list[Callable[[], None]] = []
        broker.subscribe(self._on_complete)

    def subscribe_changes(self, callback: Callable[[], None]) -> None:
        """Be told, in subscription order, whenever what the queue shows may have changed."""
        self._listeners.append(callback)

    def _changed(self) -> None:
        for listener in list(self._listeners):
            try:
                listener()
            except Exception:
                # one broken listener must not skip the others or undo what just happened
                _log.exception("change listener failed")

    # --- adding and resolving -------------------------------------------------------------

    def add(self, event: Event) -> Pending:
        pending = self.broker.submit(event)
        if not pending.future.done():
            self._added[pending.id] = self._mono()
            self._changed()
        return pending

    def resolve(self, pending_id: str, decision: Decision) -> Resolution:
        """Forward an explicit decision. Only the first resolution of a request counts."""
        pending = self.broker.get(pending_id)
        if pending is None:
            seen = self._seen.get(pending_id)
            self._log_attempt(seen, decision, "late" if seen else "unknown_key")
            return "late" if seen else "unknown"
        if decision.request_key != pending.request_key:
            self._log_attempt(_Seen.of(pending), decision, "key_mismatch")
            return "mismatch"
        self.broker.decide(pending_id, decision)
        return "decided"

    def defer(self, pending_id: str) -> bool:
        """Leave a request to the terminal: it leaves the queue and the hook gets `pass`."""
        return self.broker.release(pending_id, "deferred")

    def on_terminal_event(self, request_key: str) -> bool:
        return self.broker.release_key(request_key, "terminal")

    def on_stop(self, session_id: str) -> int:
        return self.broker.release_session(session_id, "stop")

    def on_session_end(self, session_id: str) -> int:
        return self.broker.release_session(session_id, "abandoned")

    def release_timeout(self, pending_id: str) -> bool:
        return self.broker.release(pending_id, "timeout")

    def release_gone(self, pending_id: str) -> bool:
        """The hook went away while waiting: the terminal carried on without us."""
        return self.broker.release(pending_id, "terminal")

    def shutdown(self) -> int:
        return self.broker.release_all("shutdown")

    # --- navigation -----------------------------------------------------------------------

    def count(self) -> int:
        return len(self.broker.pending())

    def head(self) -> Pending | None:
        entries = self.broker.pending()
        return entries[0] if entries else None

    def current(self) -> Pending | None:
        for pending in self.broker.pending():
            if pending.id == self._cursor:
                return pending
        return self.head()

    def index(self) -> int:
        """1-based position of `current()`, or 0 when the queue is empty."""
        current = self.current()
        if current is None:
            return 0
        return [p.id for p in self.broker.pending()].index(current.id) + 1

    def next(self) -> Pending | None:
        return self._step(1)

    def previous(self) -> Pending | None:
        return self._step(-1)

    def _step(self, delta: int) -> Pending | None:
        entries = self.broker.pending()
        if len(entries) < 2:
            return self.current()
        target = entries[(self.index() - 1 + delta) % len(entries)]
        self._cursor = target.id
        self._changed()  # with two or more requests the target is never the current one
        return target

    # --- logging --------------------------------------------------------------------------

    def _stamp(self) -> str:
        return self._now().astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    def _write(
        self,
        seen: _Seen | None,
        decision: str | None,
        by: str,
        reason: str,
        latency_ms: int | None,
    ) -> None:
        self._log.append(
            {
                "ts": self._stamp(),
                "agent": seen.agent if seen else None,
                "session_id": seen.session_id if seen else None,
                "cwd": seen.cwd if seen else None,
                "tool_name": seen.tool_name if seen else None,
                "input_hash": seen.input_hash if seen else None,
                "decision": decision,
                "by": by,
                "reason": reason,
                "latency_ms": latency_ms,
            }
        )

    def _log_attempt(self, seen: _Seen | None, decision: Decision, reason: str) -> None:
        self._write(seen, decision.behavior, decision.by, reason, None)

    def _on_complete(self, pending: Pending, outcome: str, released_by: str) -> None:
        started = self._added.pop(pending.id, None)
        latency = 0 if started is None else round((self._mono() - started) * 1000)
        seen = _Seen.of(pending)
        decision, by, reason = _classify(outcome, released_by)
        self._write(seen, decision, by, reason, latency)
        self._seen[pending.id] = seen
        while len(self._seen) > TOMBSTONES:
            self._seen.popitem(last=False)
        self._changed()
