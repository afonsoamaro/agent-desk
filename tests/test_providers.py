"""The provider contract: the poller, `resolve_provider`, `load_enabled` and `check_usage`."""

import asyncio
import dataclasses
import datetime
import itertools
import logging
import threading
import time
from collections.abc import Mapping
from importlib.metadata import EntryPoint

import pytest

from agent_desk.core.providers import PROVIDER_GROUP, ProviderKind
from agent_desk.core.registry import GROUPS, load_enabled
from agent_desk.core.usage import (
    EMPTY_PERIOD,
    MAX_NAME,
    MAX_PROJECTS,
    PeriodUsage,
    ProjectUsage,
    Totals,
    UsageData,
    check_usage,
)
from agent_desk.daemon.providers import ProviderPoller, Reading, resolve_provider
from tests.timing_helpers import bounded

NOW = datetime.datetime(2026, 11, 18, 12, tzinfo=datetime.UTC)
GOOD = UsageData(
    "ready",
    PeriodUsage((ProjectUsage("billing-api", 10, 1),), Totals(5, 5, 100, 1, 1.5)),
    EMPTY_PERIOD,
    NOW,
)


class FakeProvider:
    def __init__(self, *values: object) -> None:
        self.values = list(values)
        self.reads = 0
        self.closed = 0
        self.gate: threading.Event | None = None
        self.read_at: list[float] = []

    def read(self, now: datetime.datetime) -> object:
        self.reads += 1
        self.read_at.append(time.monotonic())
        if self.gate is not None:
            self.gate.wait(5)
        value = self.values.pop(0) if self.values else None
        if isinstance(value, BaseException):
            raise value
        return value

    def close(self) -> None:
        self.closed += 1


def poller(provider: FakeProvider, timeout: float = 1.0) -> ProviderPoller[UsageData]:
    return ProviderPoller("usage", provider, check_usage, interval=0.01, timeout=timeout)


def test_a_valid_value_becomes_latest() -> None:
    p = poller(FakeProvider(GOOD))
    asyncio.run(p.poll_once())
    assert isinstance(p.latest, Reading) and p.latest.value is GOOD


def test_none_keeps_the_last_value() -> None:
    p = poller(FakeProvider(GOOD, None))

    async def go() -> None:
        await p.poll_once()
        await p.poll_once()

    asyncio.run(go())
    assert p.latest is not None and p.latest.value is GOOD


def test_an_invalid_value_is_dropped_and_logged_once(caplog: pytest.LogCaptureFixture) -> None:
    bad = dataclasses.replace(GOOD, status="whatever")  # type: ignore[arg-type]
    p = poller(FakeProvider(GOOD, bad, bad, "not usage"))

    async def go() -> None:
        for _ in range(4):
            await p.poll_once()

    with caplog.at_level(logging.WARNING, "agent_desk.providers"):
        asyncio.run(go())
    assert p.latest is not None and p.latest.value is GOOD
    assert [r.getMessage() for r in caplog.records] == ["usage provider failed: invalid value"]


def test_a_raise_keeps_the_last_value_and_logs_only_the_class_name(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = OSError("/Users/someone/SECRET-PROJECT-123 cannot be read")
    p = poller(FakeProvider(GOOD, secret, secret, ValueError("x"), GOOD))

    async def go() -> None:
        for _ in range(5):
            await p.poll_once()

    with caplog.at_level(logging.WARNING, "agent_desk.providers"):
        asyncio.run(go())
    assert p.latest is not None and p.latest.value is GOOD
    messages = [r.getMessage() for r in caplog.records]
    assert messages == ["usage provider failed: OSError", "usage provider failed: ValueError"]
    assert not any("SECRET" in m for m in messages)


def test_a_timeout_keeps_the_value_and_the_next_tick_skips_while_the_read_runs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = FakeProvider(GOOD, GOOD)
    p = poller(provider, timeout=0.05)

    async def go() -> None:
        await p.poll_once()
        provider.gate = threading.Event()
        await p.poll_once()  # times out; the thread keeps running
        await p.poll_once()  # skipped: the read is still running
        assert provider.reads == 2
        provider.gate.set()
        await asyncio.sleep(0.1)
        provider.gate = None
        await p.poll_once()  # the old read is done: a new one starts
        assert provider.reads == 3

    with caplog.at_level(logging.WARNING, "agent_desk.providers"):
        asyncio.run(go())
    assert p.latest is not None
    assert [r.getMessage() for r in caplog.records] == ["usage provider failed: TimeoutError"]


def test_the_loop_reads_at_most_once_per_interval() -> None:
    # Proved by the gaps between reads, not by a count in a window, so a loaded machine that
    # slows the loop down can't fail it. asyncio may fire a timer one clock tick early.
    interval = 0.05
    provider = FakeProvider(*[GOOD] * 100)
    p = ProviderPoller("usage", provider, check_usage, interval=interval, timeout=1.0)

    async def four_reads() -> None:
        while provider.reads < 4:
            await asyncio.sleep(0.01)

    async def go() -> None:
        p.start()
        try:
            await bounded(four_reads(), "4 reads")
        finally:
            await p.stop()

    asyncio.run(go())
    tick = time.get_clock_info("monotonic").resolution
    gaps = [b - a for a, b in itertools.pairwise(provider.read_at)]
    assert all(gap >= interval - tick for gap in gaps), gaps


def test_stop_closes_the_provider_once() -> None:
    provider = FakeProvider(GOOD)
    p = poller(provider)

    async def go() -> None:
        p.start()
        await asyncio.sleep(0)
        await p.stop()
        await p.stop()

    asyncio.run(go())
    assert provider.closed == 1


def test_a_poller_never_started_still_closes_on_stop() -> None:
    provider = FakeProvider()
    asyncio.run(poller(provider).stop())
    assert provider.closed == 1


# --- resolve_provider and load_enabled -------------------------------------------------------

BUILT: list[tuple[ProviderKind, Mapping[str, object]]] = []


def plugin_factory(kind: ProviderKind, settings: Mapping[str, object]) -> FakeProvider:
    BUILT.append((kind, settings))
    return FakeProvider(GOOD)


def raising_factory(kind: ProviderKind, settings: Mapping[str, object]) -> FakeProvider:
    raise RuntimeError("/secret/path")


def none_factory(kind: ProviderKind, settings: Mapping[str, object]) -> None:
    return None


def ep(name: str, target: str) -> EntryPoint:
    return EntryPoint(name, f"tests.test_providers:{target}", PROVIDER_GROUP)


EPS = [
    ep("plugin", "plugin_factory"),
    ep("raises", "raising_factory"),
    ep("nothing", "none_factory"),
    EntryPoint("broken", "tests.no_such_module:factory", PROVIDER_GROUP),
]


def test_the_group_is_registered() -> None:
    assert PROVIDER_GROUP == "agent_desk.providers" and PROVIDER_GROUP in GROUPS


def test_none_switches_the_data_off() -> None:
    assert resolve_provider("none", "usage", {}, {"none": plugin_factory}, EPS) is None


def test_a_builtin_wins_and_gets_its_plugin_table() -> None:
    BUILT.clear()
    provider = resolve_provider(
        "plugin", "usage", {"plugin": {"a": 1}}, {"plugin": plugin_factory}, eps=[]
    )
    assert isinstance(provider, FakeProvider)
    assert BUILT == [("usage", {"a": 1})]


def test_an_entry_point_is_loaded_by_name_only(caplog: pytest.LogCaptureFixture) -> None:
    BUILT.clear()
    provider = resolve_provider("plugin", "quota", {}, {}, EPS)
    assert isinstance(provider, FakeProvider)
    assert BUILT == [("quota", {})]


@pytest.mark.parametrize("name", ["unknown", "raises", "nothing", "broken"])
def test_a_provider_that_cannot_be_built_is_none_with_a_fixed_line(
    name: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        assert resolve_provider(name, "usage", {}, {}, EPS) is None
    assert caplog.records
    assert not any("secret" in r.getMessage() for r in caplog.records)


def test_load_enabled_never_imports_a_plugin_it_was_not_asked_for() -> None:
    loaded = load_enabled(PROVIDER_GROUP, ["plugin"], EPS)
    assert list(loaded) == ["plugin"]  # `broken` would raise on import: it was never touched


def test_load_enabled_loads_neither_of_a_duplicate() -> None:
    eps = [ep("plugin", "plugin_factory"), ep("plugin", "raising_factory")]
    assert load_enabled(PROVIDER_GROUP, ["plugin"], eps) == {}


def test_load_enabled_counts_one_entry_point_listed_twice_as_one() -> None:
    eps = [ep("plugin", "plugin_factory"), ep("plugin", "plugin_factory")]
    assert load_enabled(PROVIDER_GROUP, ["plugin"], eps)["plugin"] is plugin_factory


# --- check_usage -------------------------------------------------------------------------------


def test_a_good_value_passes() -> None:
    assert check_usage(GOOD) is GOOD


def _period(**totals: object) -> PeriodUsage:
    base: dict[str, object] = {
        "input_tokens": 1,
        "output_tokens": 1,
        "cache_read_tokens": 1,
        "sessions": 1,
        "cost": None,
    }
    base.update(totals)
    return PeriodUsage((), Totals(**base))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad",
    [
        "not usage",
        dataclasses.replace(GOOD, status="stale"),  # type: ignore[arg-type]
        dataclasses.replace(GOOD, read_at=NOW.replace(tzinfo=None)),
        dataclasses.replace(GOOD, read_at="2026-11-18"),  # type: ignore[arg-type]
        dataclasses.replace(GOOD, today=_period(input_tokens=-1)),
        dataclasses.replace(GOOD, today=_period(output_tokens=10**15 + 1)),
        dataclasses.replace(GOOD, today=_period(cache_read_tokens=True)),
        dataclasses.replace(GOOD, today=_period(sessions=10**9 + 1)),
        dataclasses.replace(GOOD, today=_period(cost=float("nan"))),
        dataclasses.replace(GOOD, today=_period(cost=float("inf"))),
        dataclasses.replace(GOOD, today=_period(cost=-0.01)),
        dataclasses.replace(GOOD, today=_period(cost=10**9 + 1)),
        dataclasses.replace(GOOD, today=_period(cost="1")),
        dataclasses.replace(GOOD, week=PeriodUsage([], EMPTY_PERIOD.totals)),  # type: ignore[arg-type]
        dataclasses.replace(GOOD, week=PeriodUsage((ProjectUsage("", 1, 1),), EMPTY_PERIOD.totals)),
        dataclasses.replace(
            GOOD, week=PeriodUsage((ProjectUsage("x" * (MAX_NAME + 1), 1, 1),), EMPTY_PERIOD.totals)
        ),
        dataclasses.replace(
            GOOD, week=PeriodUsage((ProjectUsage("a", -1, 1),), EMPTY_PERIOD.totals)
        ),
        dataclasses.replace(
            GOOD,
            week=PeriodUsage(
                tuple(ProjectUsage(f"p{i}", 1, 1) for i in range(MAX_PROJECTS + 1)),
                EMPTY_PERIOD.totals,
            ),
        ),
        dataclasses.replace(GOOD, week=PeriodUsage(("project",), EMPTY_PERIOD.totals)),  # type: ignore[arg-type]
    ],
)
def test_anything_out_of_shape_or_bounds_is_refused(bad: object) -> None:
    assert check_usage(bad) is None


def test_the_bounds_themselves_pass() -> None:
    edge = dataclasses.replace(
        GOOD,
        today=_period(output_tokens=10**15, sessions=10**9, cost=10**9),
        week=PeriodUsage(
            tuple(ProjectUsage("x" * MAX_NAME, 10**15, 10**9) for _ in range(MAX_PROJECTS)),
            EMPTY_PERIOD.totals,
        ),
    )
    assert check_usage(edge) is edge
