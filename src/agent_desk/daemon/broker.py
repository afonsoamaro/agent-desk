"""Pending permission requests, and the single door through which one can be allowed or denied.

The daemon never answers a request on its own. `Broker.decide` is the only way a request
completes with `allow` or `deny`, and it is called by inputs and decision sources. Every other
way out (terminal answered first, session stopped, wait limit, shutdown, capacity) completes
the request with `None`, which the hook turns into "no output": the terminal prompt carries on.
"""

import asyncio
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from agent_desk.core.events import Decision, Event

DEFAULT_CAPACITY = 256

_log = logging.getLogger("agent_desk.broker")

# (pending request, outcome "allow" | "deny" | "pass", released_by)
#
# `released_by` says how a request ended: `console` or `source` (a decision), `deferred` (left to
# the terminal on purpose), `terminal` (answered there, or the hook went away), `stop`,
# `abandoned` (the session ended), `timeout`, `shutdown`, `capacity`.
CompleteCallback = Callable[["Pending", str, str], None]


@dataclass(eq=False)
class Pending:
    event: Event
    future: asyncio.Future[Decision | None]
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    submitted_ns: int = field(default_factory=time.time_ns)

    @property
    def request_key(self) -> str:
        return self.event.request_key or ""

    @property
    def session_id(self) -> str:
        return self.event.session_id


class Broker:
    def __init__(
        self, *, capacity: int = DEFAULT_CAPACITY, on_complete: CompleteCallback | None = None
    ) -> None:
        self._capacity = capacity
        self._observers: list[CompleteCallback] = [] if on_complete is None else [on_complete]
        self._pending: dict[str, Pending] = {}

    def subscribe(self, callback: CompleteCallback) -> None:
        """Be told about every completion, in subscription order."""
        self._observers.append(callback)

    def get(self, pending_id: str) -> Pending | None:
        return self._pending.get(pending_id)

    def pending(self) -> list[Pending]:
        """Open requests, oldest first."""
        return list(self._pending.values())

    def submit(self, event: Event) -> Pending:
        """Register a `permission_requested` event. Must run inside the event loop."""
        if event.kind != "permission_requested" or not event.request_key:
            raise ValueError("only permission_requested events with a request_key can be pending")
        pending = Pending(event, asyncio.get_running_loop().create_future())
        if len(self._pending) >= self._capacity:
            self._finish(pending, None, "pass", "capacity")
            return pending
        self._pending[pending.id] = pending
        return pending

    def decide(self, pending_id: str, decision: Decision) -> bool:
        """Complete a request with an explicit decision. False if it is gone or mismatched."""
        pending = self._pending.get(pending_id)
        if pending is None or decision.request_key != pending.request_key:
            return False
        if decision.behavior == "pass":
            self._finish(pending, None, "pass", decision.by)
        else:
            self._finish(pending, decision, decision.behavior, decision.by)
        return True

    def release(self, pending_id: str, released_by: str) -> bool:
        """Complete a request with no decision (`pass`)."""
        pending = self._pending.get(pending_id)
        if pending is None:
            return False
        self._finish(pending, None, "pass", released_by)
        return True

    def release_key(self, request_key: str, released_by: str) -> bool:
        """Release the oldest open request with this key (the terminal handled it)."""
        for pending in self._pending.values():
            if pending.request_key == request_key:
                self._finish(pending, None, "pass", released_by)
                return True
        return False

    def release_session(self, session_id: str, released_by: str) -> int:
        matching = [p for p in self._pending.values() if p.session_id == session_id]
        for pending in matching:
            self._finish(pending, None, "pass", released_by)
        return len(matching)

    def release_all(self, released_by: str) -> int:
        everything = list(self._pending.values())
        for pending in everything:
            self._finish(pending, None, "pass", released_by)
        return len(everything)

    def _finish(
        self, pending: Pending, result: Decision | None, outcome: str, released_by: str
    ) -> None:
        self._pending.pop(pending.id, None)
        if not pending.future.done():
            pending.future.set_result(result)
        for observer in self._observers:
            try:
                observer(pending, outcome, released_by)
            except Exception as err:
                # one broken observer must not skip the others or undo the completion
                _log.error("completion observer failed (%s)", type(err).__name__)
