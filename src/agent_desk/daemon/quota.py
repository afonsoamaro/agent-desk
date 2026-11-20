"""The built-in quota source: status line reports pushed over the socket.

`quota_from_wire` rebuilds a report from a wire line, field by field: the socket is the trust
boundary, not the client. `QuotaInbox` keeps the newest reading, stamped with the daemon's own
clock when it arrives. A report whose marker was seen among the last `MARKERS` is ignored: a
status line re-run without a new API response (a mode change, a timer tick, a resumed idle
session) carries the same marker, so it can neither make an old number look new nor replace a
newer reading from another session.
"""

import re
from collections import OrderedDict
from collections.abc import Mapping

from agent_desk.agents.claude_code import StatusReport
from agent_desk.core.quota import QuotaReading, Window, reset_time, used_percent

MARKERS = 256
_MARKER = re.compile(r"[0-9a-f]{16}")
_REPORT_KEYS = frozenset({"session", "week", "marker"})
_WINDOW_KEYS = frozenset({"used", "resets_at"})


class _Bad(Exception):
    """Internal: the wire object is off-contract."""


def _window(value: object) -> Window | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != _WINDOW_KEYS:
        raise _Bad
    used, resets = used_percent(value["used"]), reset_time(value["resets_at"])
    if used is None or resets is None:
        raise _Bad
    return Window(used, float(resets))


def quota_from_wire(message: Mapping[str, object]) -> StatusReport | None:
    """The report in a `{"v": 1, "quota": {...}}` message, or None for anything off-contract."""
    raw = message.get("quota")
    if not isinstance(raw, dict) or set(raw) != _REPORT_KEYS:
        return None
    marker = raw["marker"]
    if marker is not None and not (isinstance(marker, str) and _MARKER.fullmatch(marker)):
        return None
    try:
        return StatusReport(_window(raw["session"]), _window(raw["week"]), marker)
    except _Bad:
        return None


class QuotaInbox:
    def __init__(self) -> None:
        self.latest: QuotaReading | None = None
        self._seen: OrderedDict[str, None] = OrderedDict()

    def offer(self, report: StatusReport, now: float) -> bool:
        """Take a report received at `now`. False when its marker was already seen."""
        marker = report.marker
        if marker is not None:
            if marker in self._seen:
                self._seen.move_to_end(marker)
                return False
            self._seen[marker] = None
            if len(self._seen) > MARKERS:
                self._seen.popitem(last=False)
        self.latest = QuotaReading(report.session, report.week, as_of=now)
        return True

    def read(self) -> QuotaReading | None:
        return self.latest
