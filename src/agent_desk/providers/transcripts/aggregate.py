"""Turns usage records into today's and this week's numbers.

**Dedupe.** One API response is written as several lines (one per content block, with growing
output while it streams), and a resumed session copies earlier lines into a new file. So records
are keyed by response (`UsageRecord.key`) across every file: a new key adds its counts, a repeat
adds only what it has above what was already added, field by field, and never subtracts.

**Buckets.** Counts are kept per 15-minute slot of UTC, project, session and model. Every UTC
offset in use is a multiple of 15 minutes, so a slot never straddles a local midnight, and the
local date of each slot is decided when the periods are summed, through an injected function
(the C library's local rules by default, so a DST change inside the week lands on the right
day). Nothing local is stored, so a time-zone change is picked up at the next read.

**Files.** The ledger remembers which keys each file contributed first, so dropping a file (it
was truncated, replaced or aged out) removes exactly those contributions.

**Cost** is shown only when every counted response of a period has a price row; one model
without a price hides that period's cost, because a partial sum would understate it silently.
"""

import datetime
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal

from agent_desk.core.usage import PeriodUsage, ProjectUsage, Rates, Totals, UsageData
from agent_desk.providers.transcripts.naming import display_names, project_of
from agent_desk.providers.transcripts.records import UsageRecord

SLOT = 900  # seconds: 15 minutes
WeekStart = Literal["monday", "sunday"]
LocalDate = Callable[[float], datetime.date]


def system_local_date(ts: float) -> datetime.date:
    """The local date of an instant by the C library's rules for that instant (DST included)."""
    return datetime.datetime.fromtimestamp(ts).date()


@dataclass(frozen=True, slots=True)
class BucketKey:
    slot: int
    project: str  # the grouping key: the project's root path, in memory only
    session: str
    model: str


@dataclass(slots=True)
class _Seen:
    bucket: BucketKey
    counts: list[int]  # input, output, cache_read, cache_write already added


class Ledger:
    def __init__(self, home: str = "") -> None:
        self.home = home
        self.seen: dict[bytes, _Seen] = {}
        self.buckets: dict[BucketKey, list[int]] = {}
        self.names: dict[str, str] = {}
        self._by_file: dict[str, set[bytes]] = defaultdict(set)

    def add(self, path: str, record: UsageRecord) -> None:
        counts = [record.input, record.output, record.cache_read, record.cache_write]
        known = self.seen.get(record.key)
        if known is None:
            project, name = project_of(record.cwd, self.home)
            self.names[project] = name
            bucket = BucketKey(int(record.at) // SLOT, project, record.session, record.model)
            self.seen[record.key] = _Seen(bucket, counts)
            self._by_file[path].add(record.key)
            total = self.buckets.setdefault(bucket, [0, 0, 0, 0])
            for index, value in enumerate(counts):
                total[index] += value
            return
        total = self.buckets.setdefault(known.bucket, [0, 0, 0, 0])
        for index, value in enumerate(counts):
            more = value - known.counts[index]
            if more > 0:
                known.counts[index] = value
                total[index] += more

    def _remove(self, key: bytes) -> None:
        known = self.seen.pop(key, None)
        if known is None:
            return
        total = self.buckets.get(known.bucket)
        if total is None:
            return
        for index, value in enumerate(known.counts):
            total[index] -= value
        if not any(total):
            del self.buckets[known.bucket]

    def drop_file(self, path: str) -> None:
        for key in self._by_file.pop(path, set()):
            self._remove(key)

    def prune(self, keep: Callable[[int], bool]) -> None:
        """Forget every response whose slot `keep` refuses (before the week)."""
        old = [key for key, known in self.seen.items() if not keep(known.bucket.slot)]
        for key in old:
            self._remove(key)
        gone = set(old)
        for path in list(self._by_file):
            keys = self._by_file[path]
            keys -= gone
            if not keys:
                del self._by_file[path]
        for bucket in [b for b in self.buckets if not keep(b.slot)]:
            del self.buckets[bucket]
        used = {bucket.project for bucket in self.buckets}
        for project in [p for p in self.names if p not in used]:
            del self.names[project]

    def __len__(self) -> int:
        return len(self.seen)


def price_for(model: str, rates: Mapping[str, Rates]) -> Rates | None:
    """The row for `model`: an exact key, else the longest key it extends with `-` (a dated
    snapshot id uses its model's row)."""
    exact = rates.get(model)
    if exact is not None:
        return exact
    best: str | None = None
    for key in rates:
        if model.startswith(key + "-") and (best is None or len(key) > len(best)):
            best = key
    return None if best is None else rates[best]


def week_start(today: datetime.date, start: WeekStart) -> datetime.date:
    back = today.weekday() if start == "monday" else (today.weekday() + 1) % 7
    return today - datetime.timedelta(days=back)


def _cost(counts: list[int], row: Rates) -> float:
    input_tokens, output, cache_read, cache_write = counts
    return (
        input_tokens * row.input
        + output * row.output
        + cache_read * row.cache_read
        + cache_write * row.cache_write
    ) / 1_000_000


class _Period:
    def __init__(self, priced: bool) -> None:
        self.tokens: dict[str, int] = defaultdict(int)
        self.sessions: dict[str, set[str]] = defaultdict(set)
        self.all_sessions: set[str] = set()
        self.counts = [0, 0, 0, 0]
        self.cost: float | None = 0.0 if priced else None

    def add(self, bucket: BucketKey, counts: list[int], row: Rates | None) -> None:
        input_tokens, output, _, cache_write = counts
        self.tokens[bucket.project] += input_tokens + cache_write + output
        self.sessions[bucket.project].add(bucket.session)
        self.all_sessions.add(bucket.session)
        for index, value in enumerate(counts):
            self.counts[index] += value
        if self.cost is not None:
            self.cost = None if row is None else self.cost + _cost(counts, row)

    def usage(self, names: Mapping[str, str]) -> PeriodUsage:
        projects = sorted(
            (
                ProjectUsage(names[key], tokens, len(self.sessions[key]))
                for key, tokens in self.tokens.items()
            ),
            key=lambda p: (-p.tokens, p.name),
        )
        input_tokens, output, cache_read, cache_write = self.counts
        totals = Totals(
            input_tokens + cache_write, output, cache_read, len(self.all_sessions), self.cost
        )
        return PeriodUsage(tuple(projects), totals)


def summarize(
    ledger: Ledger,
    now: datetime.datetime,
    *,
    local_date: LocalDate = system_local_date,
    start: WeekStart = "monday",
    rates: Mapping[str, Rates] | None = None,
) -> UsageData:
    """Today and this week from the ledger, in the local calendar of `local_date`."""
    today = local_date(now.timestamp())
    first = week_start(today, start)
    priced = bool(rates)
    day, week = _Period(priced), _Period(priced)
    for bucket, counts in ledger.buckets.items():
        date = local_date(bucket.slot * SLOT)
        if not first <= date <= today:
            continue
        row = price_for(bucket.model, rates or {})
        week.add(bucket, counts, row)
        if date == today:
            day.add(bucket, counts, row)
    names = display_names(ledger.names.items())
    return UsageData("ready", day.usage(names), week.usage(names), now)
