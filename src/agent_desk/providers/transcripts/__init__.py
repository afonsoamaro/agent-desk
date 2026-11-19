"""The built-in usage provider: Claude Code's local session transcripts, read only.

`TranscriptProvider.read(now)` scans what is new under the projects directory, prunes what fell
out of the week, and sums today and this week. Nothing is written anywhere and nothing is cached
on disk: a restart reads the week again. Log lines and span attributes are fixed texts and
counts only, never a path, a project name, a model or an id.
"""

import datetime
import logging
import time
from collections.abc import Callable, Mapping
from pathlib import Path

from opentelemetry.trace import Span, Tracer

from agent_desk.core.providers import DataProvider, ProviderKind
from agent_desk.core.usage import EMPTY_PERIOD, Rates, UsageData
from agent_desk.providers.transcripts.aggregate import (
    SLOT,
    Ledger,
    LocalDate,
    WeekStart,
    summarize,
    system_local_date,
    week_start,
)
from agent_desk.providers.transcripts.reader import ScanStats, TranscriptReader

NAME = "transcripts"

_log = logging.getLogger("agent_desk.usage")


def _no_rates() -> Mapping[str, Rates]:
    return {}


class TranscriptProvider:
    def __init__(
        self,
        root: Path,
        *,
        home: str = "",
        rates: Callable[[], Mapping[str, Rates]] = _no_rates,
        start: WeekStart = "monday",
        local_date: LocalDate = system_local_date,
        reader: TranscriptReader | None = None,
        tracer: Tracer | None = None,
    ) -> None:
        self._root = root
        self._home = home
        self._rates = rates
        self._start = start
        self._local_date = local_date
        self._reader = reader or TranscriptReader()
        self._ledger = Ledger(home)
        self._tracer = tracer
        self._unavailable = False
        self._said_unreadable = False
        self._said_unpriced = False
        self.last_stats: ScanStats | None = None  # counts of the last read, for the debug tool

    def read(self, now: datetime.datetime) -> UsageData:
        if self._tracer is None:
            return self._read(now, None)
        with self._tracer.start_as_current_span("usage.read") as span:
            return self._read(now, span)

    def _read(self, now: datetime.datetime, span: Span | None) -> UsageData:
        began = time.monotonic()
        today = self._local_date(now.timestamp())
        first = week_start(today, self._start)
        # A day of margin either side of the local calendar: a file is read when it can count.
        window = now.timestamp() - ((today - first).days + 2) * 86_400
        ledger = self._ledger
        stats = self._reader.scan(self._root, window, ledger.add, ledger.drop_file)
        self.last_stats = stats
        if not stats.available:
            if not self._unavailable:
                self._unavailable = True
                _log.warning("usage: transcripts directory unavailable")
            return UsageData("unavailable", EMPTY_PERIOD, EMPTY_PERIOD, now)
        self._unavailable = False
        if stats.unreadable and not self._said_unreadable:
            self._said_unreadable = True
            _log.warning("usage: a transcript file could not be read")
        local_date = self._local_date
        ledger.prune(lambda slot: local_date(slot * SLOT) >= first)
        rates = self._rates()
        data = summarize(ledger, now, local_date=local_date, start=self._start, rates=rates)
        if rates and data.week.totals.cost is None and not self._said_unpriced:
            self._said_unpriced = True
            _log.warning("usage: a model has no price; the cost is hidden")
        if span is not None:
            span.set_attribute("agent_desk.usage.files_opened", stats.files_opened)
            span.set_attribute("agent_desk.usage.bytes_read", stats.bytes_read)
            span.set_attribute("agent_desk.usage.lines_skipped", stats.lines_skipped)
            span.set_attribute("agent_desk.usage.responses", len(ledger))
            duration = round((time.monotonic() - began) * 1000)
            span.set_attribute("agent_desk.usage.duration_ms", duration)
        return data

    def close(self) -> None:
        self._reader.cursors.clear()
        self._ledger = Ledger(self._home)


def create_provider(
    kind: ProviderKind,
    settings: Mapping[str, object],
    *,
    root: Path,
    home: str,
    rates: Callable[[], Mapping[str, Rates]],
    start: WeekStart,
    tracer: Tracer | None = None,
) -> DataProvider[object] | None:
    """The transcript provider for `usage`; it supplies no other kind."""
    if kind != "usage":
        return None
    return TranscriptProvider(root, home=home, rates=rates, start=start, tracer=tracer)
