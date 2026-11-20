"""Dedupe, periods in several time zones, sessions, projects, cost and pruning."""

import datetime
from collections.abc import Callable
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from agent_desk.core.usage import Rates, UsageData
from agent_desk.providers.transcripts.aggregate import (
    SLOT,
    Ledger,
    price_for,
    summarize,
    week_start,
)
from agent_desk.providers.transcripts.records import UsageRecord, parse_line
from tests.transcript_helpers import assistant, encode

SAO_PAULO = ZoneInfo("America/Sao_Paulo")


def zone(name: str) -> Callable[[float], datetime.date]:
    tz = ZoneInfo(name)
    return lambda ts: datetime.datetime.fromtimestamp(ts, tz).date()


def rec(**spec: object) -> UsageRecord:
    record = parse_line(encode(assistant(**spec)))  # type: ignore[arg-type]
    assert isinstance(record, UsageRecord), record
    return record


def at(stamp: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(stamp)


def ledger_of(*records: UsageRecord, path: str = "f1", home: str = "/home/dev") -> Ledger:
    ledger = Ledger(home)
    for record in records:
        ledger.add(path, record)
    return ledger


NOW = at("2026-11-18T18:00:00+00:00")  # Wednesday, 15:00 in Sao Paulo


def week_of(
    ledger: Ledger, now: datetime.datetime = NOW, tz: str = "America/Sao_Paulo", **kw: Any
) -> UsageData:
    return summarize(ledger, now, local_date=zone(tz), **kw)


# --- dedupe -----------------------------------------------------------------------------------


def test_streamed_repeats_count_once_with_the_final_output() -> None:
    ledger = ledger_of(rec(output=40), rec(output=80), rec(output=120))
    data = week_of(ledger)
    assert data.today.totals.output_tokens == 120
    assert data.today.totals.input_tokens == 10 + 50  # input with cache writes
    assert data.today.totals.cache_read_tokens == 1000


def test_a_lower_repeat_never_subtracts() -> None:
    ledger = ledger_of(rec(output=120), rec(output=40))
    assert week_of(ledger).today.totals.output_tokens == 120


def test_a_response_copied_into_another_file_counts_once() -> None:
    ledger = Ledger()
    ledger.add("original", rec(output=100))
    ledger.add("resumed", rec(output=100))
    assert week_of(ledger).today.totals.output_tokens == 100
    assert len(ledger) == 1


def test_different_responses_add_up() -> None:
    ledger = ledger_of(rec(msg="m1", output=1), rec(msg="m2", output=2), rec(req="r3", output=4))
    assert week_of(ledger).today.totals.output_tokens == 7


def test_dropping_a_file_removes_exactly_what_it_contributed() -> None:
    ledger = Ledger()
    ledger.add("a", rec(msg="m1", output=10))
    ledger.add("b", rec(msg="m2", output=20))
    ledger.add("b", rec(msg="m1", output=15))  # a repeat seen in b: m1 stays a's
    ledger.drop_file("a")
    assert week_of(ledger).today.totals.output_tokens == 20
    ledger.drop_file("b")
    assert week_of(ledger).today.totals.output_tokens == 0 and not ledger.buckets


# --- periods and time zones -------------------------------------------------------------------


def test_a_session_crossing_local_midnight_splits_and_counts_in_both_days() -> None:
    ledger = ledger_of(
        rec(msg="m1", session="s1", at="2026-11-18T02:50:00Z", output=70),  # 23:50 on the 17th
        rec(msg="m2", session="s1", at="2026-11-18T03:10:00Z", output=30),  # 00:10 on the 18th
    )
    data = week_of(ledger)
    assert data.today.totals.output_tokens == 30 and data.today.totals.sessions == 1
    assert data.week.totals.output_tokens == 100 and data.week.totals.sessions == 1
    yesterday = week_of(ledger, now=at("2026-11-18T02:59:00Z"))
    assert yesterday.today.totals.output_tokens == 70


@pytest.mark.parametrize(
    ("tz", "before", "after"),
    [
        ("Asia/Kolkata", "2026-11-17T18:29:59Z", "2026-11-17T18:30:00Z"),  # +05:30
        ("Pacific/Kiritimati", "2026-11-18T09:59:59Z", "2026-11-18T10:00:00Z"),  # +14: the 19th
        ("America/Sao_Paulo", "2026-11-18T02:59:59Z", "2026-11-18T03:00:00Z"),  # -03
    ],
)
def test_local_midnight_in_odd_offsets(tz: str, before: str, after: str) -> None:
    ledger = ledger_of(rec(msg="m1", at=before, output=1), rec(msg="m2", at=after, output=2))
    data = week_of(ledger, now=at("2026-11-18T12:00:00Z"), tz=tz)
    assert data.today.totals.output_tokens == 2
    assert data.week.totals.output_tokens == 3


def test_berlin_spring_forward_puts_each_response_on_its_own_day() -> None:
    ledger = ledger_of(
        rec(msg="m1", at="2026-03-28T22:30:00Z", output=1),  # 23:30 CET, Saturday
        rec(msg="m2", at="2026-03-28T23:30:00Z", output=2),  # 00:30 CET, Sunday
        rec(msg="m3", at="2026-03-29T01:30:00Z", output=4),  # 03:30 CEST, Sunday
    )
    data = week_of(ledger, now=at("2026-03-29T12:00:00Z"), tz="Europe/Berlin")
    assert data.today.totals.output_tokens == 6 and data.week.totals.output_tokens == 7


def test_berlin_fall_back_uses_the_offset_of_each_instant_not_of_now() -> None:
    # At 00:30 on Sunday the offset is still +2; "now" (Sunday noon) is +1. A fixed offset
    # taken from now would put this response on Saturday.
    ledger = ledger_of(rec(msg="m1", at="2026-10-24T22:30:00Z", output=5))
    data = week_of(ledger, now=at("2026-10-25T12:00:00Z"), tz="Europe/Berlin")
    assert data.today.totals.output_tokens == 5


def test_the_week_starts_on_monday_and_a_second_earlier_is_out() -> None:
    monday = at("2026-11-16T03:00:00Z")  # 00:00 on Monday in Sao Paulo
    ledger = ledger_of(
        rec(msg="m1", at="2026-11-16T02:59:59Z", output=1),
        rec(msg="m2", at=monday.isoformat(), output=2),
    )
    assert week_of(ledger).week.totals.output_tokens == 2


def test_the_week_can_start_on_sunday() -> None:
    ledger = ledger_of(rec(msg="m1", at="2026-11-15T15:00:00Z", output=1))  # Sunday
    assert week_of(ledger).week.totals.output_tokens == 0
    assert week_of(ledger, start="sunday").week.totals.output_tokens == 1


@pytest.mark.parametrize(
    ("today", "start", "first"),
    [
        (datetime.date(2026, 11, 18), "monday", datetime.date(2026, 11, 16)),
        (datetime.date(2026, 11, 16), "monday", datetime.date(2026, 11, 16)),
        (datetime.date(2026, 11, 22), "monday", datetime.date(2026, 11, 16)),
        (datetime.date(2026, 11, 18), "sunday", datetime.date(2026, 11, 15)),
        (datetime.date(2026, 11, 15), "sunday", datetime.date(2026, 11, 15)),
    ],
)
def test_week_start(today: datetime.date, start: str, first: datetime.date) -> None:
    assert week_start(today, start) == first  # type: ignore[arg-type]


def test_a_response_in_the_future_is_not_counted() -> None:
    ledger = ledger_of(rec(msg="m1", at="2026-11-20T12:00:00Z", output=1))
    assert week_of(ledger).week.totals.output_tokens == 0


# --- sessions and projects --------------------------------------------------------------------


def test_subagent_responses_add_tokens_not_sessions() -> None:
    ledger = ledger_of(
        rec(msg="m1", session="s1", output=10),
        rec(msg="m2", session="s1", output=5, sidechain=True),
    )
    data = week_of(ledger)
    assert data.today.totals.sessions == 1 and data.today.totals.output_tokens == 15


def test_one_session_in_two_projects_counts_in_both() -> None:
    ledger = ledger_of(
        rec(msg="m1", session="s1", cwd="/work/billing-api"),
        rec(msg="m2", session="s1", cwd="/work/web-store"),
        rec(msg="m3", session="s2", cwd="/work/web-store"),
    )
    data = week_of(ledger)
    sessions = {p.name: p.sessions for p in data.today.projects}
    assert sessions == {"billing-api": 1, "web-store": 2}
    assert data.today.totals.sessions == 2


def test_rows_are_sorted_by_tokens_and_collisions_get_their_parent() -> None:
    ledger = ledger_of(
        rec(msg="m1", cwd="/work/a/api", output=10, input_tokens=0, cache_write=0),
        rec(msg="m2", cwd="/work/b/api", output=30, input_tokens=0, cache_write=0),
        rec(
            msg="m3",
            cwd="/work/web-store/.claude/worktrees/x",
            output=20,
            input_tokens=0,
            cache_write=0,
        ),
        rec(msg="m4", cwd="/home/dev", output=5, input_tokens=0, cache_write=0),
    )
    rows = [(p.name, p.tokens) for p in week_of(ledger).today.projects]
    assert rows == [("b/api", 30), ("web-store", 20), ("a/api", 10), ("~", 5)]


def test_the_project_measure_is_input_with_cache_writes_plus_output() -> None:
    ledger = ledger_of(rec(input_tokens=3, cache_write=40, output=500, cache_read=9000))
    (row,) = week_of(ledger).today.projects
    assert row.tokens == 543
    assert week_of(ledger).today.totals.tokens == 543


# --- cost -------------------------------------------------------------------------------------

RATES = {
    "claude-example-1": Rates(input=3.0, output=15.0, cache_read=0.3, cache_write=3.75),
    "claude-example-2": Rates(input=1.0, output=5.0, cache_read=0.1, cache_write=1.25),
}


def test_no_price_table_means_no_cost() -> None:
    data = week_of(ledger_of(rec()))
    assert data.today.totals.cost is None and data.week.totals.cost is None
    assert week_of(ledger_of(rec()), rates={}).today.totals.cost is None


def test_every_model_priced_gives_the_exact_sum() -> None:
    ledger = ledger_of(
        rec(msg="m1", input_tokens=1_000_000, output=0, cache_read=0, cache_write=0),
        rec(
            msg="m2",
            input_tokens=0,
            output=1_000_000,
            cache_read=2_000_000,
            cache_write=1_000_000,
            model="claude-example-2",
        ),
    )
    cost = week_of(ledger, rates=RATES).today.totals.cost
    assert cost == pytest.approx(3.0 + 5.0 + 0.2 + 1.25)


def test_one_unpriced_model_hides_only_that_periods_cost() -> None:
    ledger = ledger_of(
        rec(msg="m1", output=1_000_000, input_tokens=0, cache_read=0, cache_write=0),
        rec(msg="m2", at="2026-11-17T12:00:00Z", model="claude-unknown-9"),  # yesterday
    )
    data = week_of(ledger, rates=RATES)
    assert data.today.totals.cost == pytest.approx(15.0)
    assert data.week.totals.cost is None


def test_a_dated_model_uses_its_prefix_row_and_an_exact_key_wins() -> None:
    assert price_for("claude-example-1-20261101", RATES) is RATES["claude-example-1"]
    assert price_for("claude-example-10", RATES) is None  # a prefix must end at a dash
    both = {**RATES, "claude-example-1-20261101": Rates(9, 9, 9, 9)}
    assert price_for("claude-example-1-20261101", both) is both["claude-example-1-20261101"]
    longer = {"claude": Rates(1, 1, 1, 1), "claude-example": Rates(2, 2, 2, 2)}
    assert price_for("claude-example-1", longer) is longer["claude-example"]


def test_a_price_change_applies_at_the_next_summary() -> None:
    ledger = ledger_of(rec(output=1_000_000, input_tokens=0, cache_read=0, cache_write=0))
    assert week_of(ledger, rates=RATES).today.totals.cost == pytest.approx(15.0)
    cheaper = {"claude-example-1": Rates(0, 1.0, 0, 0)}
    assert week_of(ledger, rates=cheaper).today.totals.cost == pytest.approx(1.0)


# --- pruning ----------------------------------------------------------------------------------


def test_pruning_forgets_what_is_before_the_week() -> None:
    ledger = ledger_of(
        rec(msg="old", at="2026-11-10T12:00:00Z", cwd="/work/old-project"),
        rec(msg="new", at="2026-11-18T12:00:00Z"),
    )
    assert len(ledger) == 2
    cutoff = int(at("2026-11-16T03:00:00Z").timestamp()) // SLOT
    ledger.prune(lambda slot: slot >= cutoff)
    assert len(ledger) == 1
    assert all(b.slot >= cutoff for b in ledger.buckets)
    assert "/work/old-project" not in ledger.names
    assert week_of(ledger).week.totals.sessions == 1


def test_the_summary_is_aware_and_ready() -> None:
    data = week_of(ledger_of(rec()))
    assert data.status == "ready" and data.read_at == NOW and data.read_at.tzinfo is not None
