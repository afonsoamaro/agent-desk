"""The quota indicator as text: the values, their states, the compact text and the sentence a
screen reader hears. No drawing and no Pillow: the status line client imports this module.

A value outside 0..100, or anything that is not an integer, is "no data" and reads `-`: a broken
source never shows a number it did not mean. `views/quota.py` draws these pieces on a frame.
"""

from dataclasses import dataclass
from typing import Literal

from agent_desk.i18n import t
from agent_desk.views.numbers import format_percent

WARN_AT = 60  # used from here on is a warning (owner's value at the PP-05 gate)
CRITICAL_AT = 75  # used from here on is critical

State = Literal["normal", "warning", "critical", "none"]
Segment = tuple[str, State | Literal["label"]]


@dataclass(frozen=True, slots=True)
class Quota:
    """Percent of the allowance used: the session window and the week. None is no data."""

    session: int | None = None
    week: int | None = None

    @classmethod
    def of(cls, session: object, week: object) -> Quota:
        """A quota from untrusted values: anything but an integer in 0..100 becomes None."""
        return cls(_percent(session), _percent(week))


def _percent(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100:
        return None
    return value


def state(percent: int | None) -> State:
    if percent is None:
        return "none"
    if percent >= CRITICAL_AT:
        return "critical"
    if percent >= WARN_AT:
        return "warning"
    return "normal"


def value(percent: int | None, loc: str | None) -> Segment:
    text = t("quota.none", loc) if percent is None else format_percent(percent, loc)
    return text, state(percent)


def segments(quota: Quota, loc: str | None, *, labeled: bool) -> list[Segment]:
    """The compact text as colored pieces: labels and separators muted, each value by state."""
    session, week = value(quota.session, loc), value(quota.week, loc)
    if not labeled:
        return [session, (" / ", "label"), week]
    return [
        (f"{t('quota.session', loc)} ", "label"),
        session,
        (" · ", "label"),
        (f"{t('quota.week', loc)} ", "label"),
        week,
    ]


def compact_text(quota: Quota, loc: str | None, *, labeled: bool = True) -> str:
    """The compact element as plain text, as the status line command prints it."""
    return "".join(text for text, _ in segments(quota, loc, labeled=labeled))


def quota_sentence(quota: Quota, loc: str | None) -> str:
    """What a screen reader hears: one sentence per window, `no data` where there is none."""
    parts = []
    for key, percent in (("quota.sr.session", quota.session), ("quota.sr.week", quota.week)):
        if percent is None:
            parts.append(t(f"{key}.none", loc))
        else:
            parts.append(t(key, loc, percent=format_percent(percent, loc)))
    return " ".join(parts)
