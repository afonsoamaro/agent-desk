"""Usage data: what a usage provider returns and what the usage view draws.

Shared by the provider side (`providers/`) and the view (`views/usage/`), so neither imports the
other. The measure, decided with the owner at FN-13's gate: input counts cache writes (uncached
input alone is almost nil), output is output, and cache reads stay apart, in their own cell,
because they are hundreds of times the rest and would flatten every bar.

`check_usage` is the daemon's guard against a provider (a plugin's included): anything that is
not exactly this shape, within these bounds, is dropped as if the read returned nothing.
"""

import datetime
import math
from dataclasses import dataclass
from typing import Literal

MAX_TOKENS = 10**15
MAX_SESSIONS = 10**9
MAX_PROJECTS = 1000
MAX_NAME = 256
MAX_COST = 10**9


@dataclass(frozen=True, slots=True)
class ProjectUsage:
    name: str
    tokens: int  # input (with cache writes) plus output
    sessions: int


@dataclass(frozen=True, slots=True)
class Totals:
    input_tokens: int  # uncached input plus cache writes
    output_tokens: int
    cache_read_tokens: int
    sessions: int
    cost: float | None  # US dollars; None when no price is known: the cell is not drawn

    @property
    def tokens(self) -> int:
        """Input plus output: the same measure as the project rows, so the bars add up to it."""
        return self.input_tokens + self.output_tokens


@dataclass(frozen=True, slots=True)
class PeriodUsage:
    projects: tuple[ProjectUsage, ...]
    totals: Totals


EMPTY_PERIOD = PeriodUsage((), Totals(0, 0, 0, 0, None))


@dataclass(frozen=True, slots=True)
class UsageData:
    """One read: today and this week, and when it was read (an aware datetime)."""

    status: Literal["ready", "unavailable"]
    today: PeriodUsage
    week: PeriodUsage
    read_at: datetime.datetime


@dataclass(frozen=True, slots=True)
class Rates:
    """US dollars per million tokens, the four rates Claude Code's own price override uses."""

    input: float
    output: float
    cache_read: float
    cache_write: float


def _count(value: object, limit: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= limit


def _period(value: object) -> bool:
    if not isinstance(value, PeriodUsage) or not isinstance(value.projects, tuple):
        return False
    if len(value.projects) > MAX_PROJECTS:
        return False
    for project in value.projects:
        if not isinstance(project, ProjectUsage):
            return False
        if not isinstance(project.name, str) or not 0 < len(project.name) <= MAX_NAME:
            return False
        if not _count(project.tokens, MAX_TOKENS) or not _count(project.sessions, MAX_SESSIONS):
            return False
    totals = value.totals
    if not isinstance(totals, Totals):
        return False
    counts = (totals.input_tokens, totals.output_tokens, totals.cache_read_tokens)
    if not all(_count(n, MAX_TOKENS) for n in counts) or not _count(totals.sessions, MAX_SESSIONS):
        return False
    cost = totals.cost
    if cost is None:
        return True
    if isinstance(cost, bool) or not isinstance(cost, int | float):
        return False
    return math.isfinite(cost) and 0 <= cost <= MAX_COST


def check_usage(value: object) -> UsageData | None:
    """`value` when it is a well-formed `UsageData` within the bounds, else None."""
    if not isinstance(value, UsageData) or value.status not in ("ready", "unavailable"):
        return None
    read_at = value.read_at
    if not isinstance(read_at, datetime.datetime) or read_at.tzinfo is None:
        return None
    if not (_period(value.today) and _period(value.week)):
        return None
    return value
