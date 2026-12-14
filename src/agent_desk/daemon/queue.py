"""The approval queue: ordered open requests, a cursor for the knob, and the decision log.

A thin layer over `Broker`. The broker owns the ordered list and the first-resolution-wins rule;
the queue adds navigation, tells a late answer from an unknown one, and writes one log line for
every way a request can end, by observing the broker (so no path escapes the log).

Like the broker, the queue never decides anything: `resolve` forwards a caller's decision to
`Broker.decide` unchanged, and every other way out completes the request with no decision. The one
thing it refuses is a permission update that the agent did not suggest for that very request, or
that is not offerable: whoever decides (the console or a decision source), a rule can only be one
of the request's own suggestions, echoed whole, on `allow`, and only of the kinds that grant what
their words say (`core.events.offerable`).

A decision source is named in the log: `by` stays the closed value `source` and a separate
`source` column carries the name (null on every other line). `resolve` refuses a call where the
two disagree, and `record_refused` writes the answers a source gave that never reached the broker
(a bad shape, an unknown ticket, an observe-only source), so every attempt is visible afterwards.

Log records are built from a fixed list of fields; the raw tool input is never copied. An accepted
rule is logged as a summary (type, behavior, destination, mode, tool names, a count of
directories, a digest), never the rule's content or its paths: for a shell command the suggested
rule can be the whole command.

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

from agent_desk.core.events import Decision, Event, input_digest, is_acceptable
from agent_desk.daemon.broker import Broker, Pending
from agent_desk.daemon.decision_log import DecisionLog, utc_now

Resolution = Literal["decided", "late", "unknown", "mismatch", "refused"]
_SHORT = 64
_MAX_TOOLS = 8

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


def _short(value: object) -> str | None:
    return value if isinstance(value, str) and len(value) <= _SHORT else None


def _rule_summary(entry: object) -> dict[str, object] | None:
    """What the log keeps of a permission update: enough to find it in the settings file Claude
    Code wrote, nothing that can hold a command or a path."""
    if not isinstance(entry, dict):
        return None
    rules = entry.get("rules")
    tools = sorted(
        {
            tool
            for rule in (rules if isinstance(rules, list) else [])
            if isinstance(rule, dict) and (tool := _short(rule.get("toolName"))) is not None
        }
    )[:_MAX_TOOLS]
    directories = entry.get("directories")
    try:
        digest: str | None = input_digest(entry)
    except TypeError, ValueError:
        digest = None
    return {
        "type": _short(entry.get("type")),
        "behavior": _short(entry.get("behavior")),
        "destination": _short(entry.get("destination")),
        "mode": _short(entry.get("mode")),
        "tools": tools,
        "directories": len(directories) if isinstance(directories, list) else None,
        "digest": digest,
    }


def _first_rule(decision: Decision | None) -> dict[str, object] | None:
    updates = None if decision is None else decision.updated_permissions
    return _rule_summary(updates[0]) if updates else None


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
        self._source_of: dict[str, str] = {}  # pending id -> the source whose answer is in flight
        broker.subscribe(self._on_complete)

    def subscribe_changes(self, callback: Callable[[], None]) -> None:
        """Be told, in subscription order, whenever what the queue shows may have changed."""
        self._listeners.append(callback)

    def _changed(self) -> None:
        for listener in list(self._listeners):
            try:
                listener()
            except Exception as err:
                # one broken listener must not skip the others or undo what just happened
                _log.error("change listener failed (%s)", type(err).__name__)

    # --- adding and resolving -------------------------------------------------------------

    def add(self, event: Event) -> Pending:
        pending = self.broker.submit(event)
        if not pending.future.done():
            self._added[pending.id] = self._mono()
            self._changed()
        return pending

    def resolve(
        self, pending_id: str, decision: Decision, *, source: str | None = None
    ) -> Resolution:
        """Forward an explicit decision. Only the first resolution of a request counts.

        `source` is the decision source's name, given exactly when `decision.by` is `source`.
        """
        if (source is not None) != (decision.by == "source"):
            raise ValueError("a source name goes with by='source' and only with it")
        pending = self.broker.get(pending_id)
        if pending is None:
            seen = self._seen.get(pending_id)
            self._log_attempt(seen, decision, "late" if seen else "unknown_key", source)
            return "late" if seen else "unknown"
        if decision.request_key != pending.request_key:
            self._log_attempt(_Seen.of(pending), decision, "key_mismatch", source)
            return "mismatch"
        if decision.updated_permissions is not None and not (
            decision.behavior == "allow"
            and is_acceptable(decision.updated_permissions, pending.event.suggestions)
        ):
            _log.warning("decision refused: the rule is not a suggestion of that request")
            self._log_attempt(_Seen.of(pending), decision, "rule_mismatch", source)
            return "refused"
        if source is not None:
            self._source_of[pending_id] = source
        try:
            self.broker.decide(pending_id, decision)
        finally:
            self._source_of.pop(pending_id, None)
        return "decided"

    def record_refused(
        self, pending_id: str | None, behavior: str, reason: str, *, source: str
    ) -> None:
        """Log an answer from `source` that was refused before it reached the broker.

        `pending_id` is the request it was meant for, when the source's ticket still names one;
        `behavior` is logged only when it is `allow` or `deny`. No message text is ever logged.
        """
        seen: _Seen | None = None
        if pending_id is not None:
            pending = self.broker.get(pending_id)
            seen = _Seen.of(pending) if pending is not None else self._seen.get(pending_id)
        shown = behavior if behavior in ("allow", "deny") else None
        self._write(seen, shown, "source", reason, None, source=source)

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
        rule: dict[str, object] | None = None,
        *,
        source: str | None = None,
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
                "source": source,
                "reason": reason,
                "latency_ms": latency_ms,
                "rule": rule,
            }
        )

    def _log_attempt(
        self, seen: _Seen | None, decision: Decision, reason: str, source: str | None
    ) -> None:
        if decision.updated_permissions is not None:
            label = "always_allow"
            rule = _first_rule(decision)
            self._write(seen, label, decision.by, reason, None, rule, source=source)
            return
        self._write(seen, decision.behavior, decision.by, reason, None, source=source)

    def _on_complete(self, pending: Pending, outcome: str, released_by: str) -> None:
        started = self._added.pop(pending.id, None)
        latency = 0 if started is None else round((self._mono() - started) * 1000)
        seen = _Seen.of(pending)
        decision, by, reason = _classify(outcome, released_by)
        given = (
            pending.future.result()
            if pending.future.done() and not pending.future.cancelled()
            else None
        )
        rule = _first_rule(given) if outcome == "allow" else None
        if rule is not None:
            decision = "always_allow"
        source = self._source_of.get(pending.id) if released_by == "source" else None
        self._write(seen, decision, by, reason, latency, rule, source=source)
        self._seen[pending.id] = seen
        while len(self._seen) > TOMBSTONES:
            self._seen.popitem(last=False)
        self._changed()
