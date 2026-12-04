"""Checks on what a decision source answers. Pure apart from the clocks, which are injected.

`check_answer` is the shape check, one refusal per rule so a missing rule is caught by its own
test. `TokenBucket` limits how fast a source may answer, on the source's own thread, before any
answer crosses to the daemon loop. `RefusalWindow` counts refused answers and says when a source
has been refused too often to keep running.
"""

import re
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Literal

from agent_desk.core.sources import SourceLimits
from agent_desk.daemon.source_request import reveal

Problem = Literal["ticket", "behavior", "message"]

_TICKET = re.compile(r"[0-9a-f]{32}")


def check_answer(
    ticket: object, behavior: object, message: object, limits: SourceLimits
) -> Problem | None:
    """What is wrong with an answer's shape, or None. Every problem is refused as `invalid`."""
    if not isinstance(ticket, str) or _TICKET.fullmatch(ticket) is None:
        return "ticket"
    if behavior not in ("allow", "deny") or not isinstance(behavior, str):
        return "behavior"
    if message is None:
        return None
    if behavior != "deny" or not isinstance(message, str):
        return "message"
    if not message or len(message) > limits.message_chars or reveal(message) != message:
        return "message"
    return None


class TokenBucket:
    """`burst` answers at once, then `rate` per second. Safe to use from any thread."""

    def __init__(
        self, rate: float, burst: int, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._rate = rate
        self._burst = float(burst)
        self._clock = clock
        self._tokens = float(burst)
        self._at = clock()
        self._lock = threading.Lock()

    def take(self) -> bool:
        with self._lock:
            now = self._clock()
            elapsed = max(0.0, now - self._at)
            self._at = now
            self._tokens = min(self._burst, self._tokens + elapsed * self._rate)
            if self._tokens < 1.0:
                return False
            self._tokens -= 1.0
            return True


class RefusalWindow:
    """Counts refusals; `add` returns True once there are more than `limit` within `window`."""

    def __init__(
        self, limit: int, window: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._limit = limit
        self._window = window
        self._clock = clock
        self._times: deque[float] = deque()

    def add(self) -> bool:
        now = self._clock()
        self._times.append(now)
        while self._times and now - self._times[0] >= self._window:
            self._times.popleft()
        return len(self._times) > self._limit
