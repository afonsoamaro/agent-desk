"""The quota reading: how much of the agent's session window and weekly quota is used.

`Window.used` is percent already used, 0 to 100, as the source reports it (Claude Code sends an
integer or a float). `resets_at` is when the window resets, in seconds since the epoch, or None
when the source does not say. `QuotaReading.as_of` is when the numbers were current, in the same
seconds; the built-in status line provider stamps it on receipt.

`percents` turns a reading into what the screen shows: two whole numbers rounded down, or None
for "no data". No reading, one older than `stale_after`, one dated in the future, and a window
past its reset are all "no data": an old number is never shown as current.

`check_quota` is the validator for a provider's output, so a plugin's value meets the same
bounds as the status line parser. Stdlib only: the status line client imports this module.
"""

import math
import time
from dataclasses import dataclass

FUTURE_SLACK = 60.0  # seconds a reading may be dated ahead of the daemon's clock
MAX_RESETS_AT = 2**40


@dataclass(frozen=True, slots=True)
class Window:
    used: float
    resets_at: float | None = None


@dataclass(frozen=True, slots=True)
class QuotaReading:
    session: Window | None
    week: Window | None
    as_of: float


def used_percent(value: object) -> float | None:
    """A used percentage from untrusted data: a finite int or float in 0..100, never a bool."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if 0 <= number <= 100 else None  # NaN and the infinities fail the range


def reset_time(value: object) -> int | None:
    """A reset time from untrusted data: an int in 0..2**40, never a bool."""
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_RESETS_AT:
        return None
    return value


class _Malformed(Exception):
    """Internal: a window that is present but not well formed."""


def _check_window(value: object) -> Window | None:
    """The window rebuilt, or None for a window with no data; raises `_Malformed`."""
    if value is None:
        return None
    if not isinstance(value, Window):
        raise _Malformed
    used = used_percent(value.used)
    if used is None:
        raise _Malformed
    resets = value.resets_at
    if resets is None:
        return Window(used, None)
    if isinstance(resets, bool) or not isinstance(resets, int | float):
        raise _Malformed
    if not 0 <= resets <= MAX_RESETS_AT:  # NaN and the infinities fail the range
        raise _Malformed
    return Window(used, float(resets))


def check_quota(value: object, now: float | None = None) -> QuotaReading | None:
    """`value` if it is a well-formed reading, rebuilt; else None (the poller logs it)."""
    if not isinstance(value, QuotaReading):
        return None
    as_of = value.as_of
    # finite first: NaN would pass both comparisons below
    if isinstance(as_of, bool) or not isinstance(as_of, int | float) or not math.isfinite(as_of):
        return None
    current = time.time() if now is None else now
    if as_of < 0 or as_of > current + FUTURE_SLACK:
        return None
    try:
        return QuotaReading(_check_window(value.session), _check_window(value.week), float(as_of))
    except _Malformed:
        return None


def _floor(window: Window | None, now: float) -> int | None:
    if window is None:
        return None
    if window.resets_at is not None and window.resets_at <= now:
        return None  # the window reset; the new number is unknown until the next response
    return math.floor(window.used)


def percents(
    reading: QuotaReading | None, now: float, stale_after: float
) -> tuple[int | None, int | None]:
    """(session, week) as shown: whole numbers rounded down, None for no data."""
    if reading is None:
        return None, None
    age = now - reading.as_of
    if age > stale_after or age < -FUTURE_SLACK:
        return None, None
    return _floor(reading.session, now), _floor(reading.week, now)
