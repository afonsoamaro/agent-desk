"""The live usage view, its host wiring, the daemon's table, the fixture snapshot and privacy."""

import asyncio
import datetime
import logging
import os
import shutil
from collections.abc import Hashable
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from PIL import Image

from agent_desk.core.inputs import InputEvent
from agent_desk.core.usage import (
    EMPTY_PERIOD,
    PeriodUsage,
    ProjectUsage,
    Rates,
    Totals,
    UsageData,
)
from agent_desk.daemon.broker import Broker
from agent_desk.daemon.decision_log import DecisionLog
from agent_desk.daemon.host import NO_QUOTA, NO_RESETS, ViewHost
from agent_desk.daemon.queue import ApprovalQueue
from agent_desk.daemon.server import Daemon, UsageSettings
from agent_desk.providers.transcripts import TranscriptProvider
from agent_desk.theme import get_theme
from agent_desk.views.approval.live import ApprovalLiveView
from agent_desk.views.contract import Consumed, Decide, Defer, QueueSnapshot, ViewState
from agent_desk.views.orientation import SIZES
from agent_desk.views.usage.live import UsageLiveView
from agent_desk.views.usage.model import Period, UsageModel
from agent_desk.views.usage.render import render_usage, usage_bindings
from tests.daemon_helpers import short_dir
from tests.host_helpers import FakeDisplay, _event
from tests.transcript_helpers import FIXTURES, assistant, write

THEME = get_theme("dark")
SAO_PAULO = ZoneInfo("America/Sao_Paulo")
NOW = datetime.datetime(2026, 11, 18, 18, tzinfo=datetime.UTC)  # 15:00 in Sao Paulo


def sao_paulo(ts: float) -> datetime.date:
    return datetime.datetime.fromtimestamp(ts, SAO_PAULO).date()


# The fixture tree, summed by hand (see tests/fixtures/transcripts/README.md).
GOLDEN_TODAY = PeriodUsage(
    (
        ProjectUsage("billing-api", 283, 2),
        ProjectUsage("web-store", 30, 1),
        ProjectUsage("b/api", 22, 1),
        ProjectUsage("a/api", 11, 1),
    ),
    Totals(73, 273, 1300, 5, None),
)
GOLDEN_WEEK = PeriodUsage(
    (
        ProjectUsage("billing-api", 488, 2),
        ProjectUsage("web-store", 100, 1),
        ProjectUsage("b/api", 22, 1),
        ProjectUsage("a/api", 11, 1),
        ProjectUsage("~", 5, 1),
    ),
    Totals(78, 548, 1800, 6, None),
)


def fixture_data(root: Path = FIXTURES) -> UsageData:
    provider = TranscriptProvider(root, home="/home/dev", local_date=sao_paulo)
    return provider.read(NOW)


def state(usage: UsageData | None, loc: str = "en") -> ViewState:
    return ViewState(QueueSnapshot((), 0), THEME, loc, usage=usage)


def pixels(image: Image.Image) -> np.ndarray:
    return np.asarray(image.convert("RGB"))


# --- the snapshot -----------------------------------------------------------------------------


def test_the_fixture_tree_sums_to_the_golden_model() -> None:
    data = fixture_data()
    assert data.status == "ready" and data.read_at == NOW
    assert data.today == GOLDEN_TODAY
    assert data.week == GOLDEN_WEEK


@pytest.mark.parametrize("orientation", list(SIZES))
@pytest.mark.parametrize(("key", "golden"), [("key1", GOLDEN_TODAY), ("key2", GOLDEN_WEEK)])
def test_frames_from_the_fixtures_match_frames_from_the_golden_model(
    orientation: str, key: str, golden: PeriodUsage
) -> None:
    size = SIZES[orientation]  # type: ignore[index]
    view = UsageLiveView()
    current = state(fixture_data())
    view.on_input(key, current)  # type: ignore[arg-type]
    period: Period = "today" if key == "key1" else "week"
    updated = NOW.astimezone().time().replace(second=0, microsecond=0)
    expected = render_usage(
        UsageModel(period, golden.projects, golden.totals, updated),
        size,
        THEME,
        "en",
        NO_QUOTA,
        resets=NO_RESETS,
    )
    assert np.array_equal(pixels(view.render(size, current)), pixels(expected))


# --- keys -------------------------------------------------------------------------------------


def test_key1_and_key2_switch_the_period_and_the_strip() -> None:
    view, current = UsageLiveView(), state(fixture_data())
    assert view.bindings(current) == usage_bindings("today", "en")
    assert view.on_input("key2", current) == Consumed()
    assert view.bindings(current) == usage_bindings("week", "en")
    assert view.on_input("key1", current) == Consumed()
    assert view.bindings(current) == usage_bindings("today", "en")


@pytest.mark.parametrize("control", ["key3", "knob_press", "knob_cw", "knob_ccw"])
def test_other_controls_are_left_to_the_host(control: str) -> None:
    assert UsageLiveView().on_input(control, state(fixture_data())) is None  # type: ignore[arg-type]


def test_no_input_ever_decides_or_defers() -> None:
    view, current = UsageLiveView(), state(fixture_data())
    for control in ("key1", "key2", "key3", "knob_press", "knob_cw", "knob_ccw") * 3:
        action = view.on_input(control, current)
        assert not isinstance(action, Decide | Defer)
    assert view.wants_focus(current) is False


def test_the_state_key_changes_with_the_period_and_the_data_only() -> None:
    view = UsageLiveView()
    first = state(fixture_data())
    key: Hashable = view.state_key(first)
    assert view.state_key(state(fixture_data())) == key  # same data, read again
    view.on_input("key2", first)
    assert view.state_key(first) != key


# --- notices ----------------------------------------------------------------------------------


def _notice_frame(usage: UsageData | None, notice: str, period: str = "today") -> np.ndarray:
    return pixels(
        render_usage(
            None,
            SIZES["landscape"],
            THEME,
            "en",
            NO_QUOTA,
            notice=notice,  # type: ignore[arg-type]
            period=period,  # type: ignore[arg-type]
        )
    )


def test_no_data_yet_draws_the_loading_notice() -> None:
    frame = pixels(UsageLiveView().render(SIZES["landscape"], state(None)))
    assert np.array_equal(frame, _notice_frame(None, "loading"))


def test_an_unavailable_source_draws_its_notice() -> None:
    data = UsageData("unavailable", EMPTY_PERIOD, EMPTY_PERIOD, NOW)
    frame = pixels(UsageLiveView().render(SIZES["landscape"], state(data)))
    assert np.array_equal(frame, _notice_frame(data, "unavailable"))


def test_an_empty_week_draws_its_notice_with_the_week_strip() -> None:
    data = UsageData("ready", EMPTY_PERIOD, EMPTY_PERIOD, NOW)
    view = UsageLiveView()
    view.on_input("key2", state(data))
    frame = pixels(view.render(SIZES["landscape"], state(data)))
    assert np.array_equal(frame, _notice_frame(data, "empty.week", "week"))
    assert not np.array_equal(frame, _notice_frame(data, "empty.week", "today"))


def test_the_three_notices_differ() -> None:
    frames = [_notice_frame(None, n) for n in ("loading", "unavailable", "empty.today")]
    assert not np.array_equal(frames[0], frames[1])
    assert not np.array_equal(frames[1], frames[2])


# --- the host ---------------------------------------------------------------------------------


class Holder:
    def __init__(self) -> None:
        self.value: UsageData | None = None

    def __call__(self) -> UsageData | None:
        return self.value


def host_with_usage(tmp_path: Path) -> tuple[ViewHost, ApprovalQueue, FakeDisplay, Holder]:
    queue = ApprovalQueue(Broker(), DecisionLog(tmp_path / "data"))
    holder = Holder()
    host = ViewHost(
        queue,
        {"approval": ApprovalLiveView(), "usage": UsageLiveView()},
        loc="en",
        usage=holder,
    )
    display = FakeDisplay(supports_partial=False)  # every push is a whole frame
    host.attach_display(display)
    return host, queue, display, holder


def test_the_knob_reaches_the_usage_view_and_a_request_preempts_it(tmp_path: Path) -> None:
    host, queue, display, holder = host_with_usage(tmp_path)
    holder.value = fixture_data()
    host.refresh()
    empty = pixels(display.last)
    host.input(InputEvent("knob_cw", 0.0))
    host.refresh()
    usage_frame = pixels(display.last)
    assert not np.array_equal(empty, usage_frame)

    async def request() -> None:  # the broker needs a running loop to hold a request
        queue.add(_event(0))
        host.refresh()
        assert not np.array_equal(pixels(display.last), usage_frame)  # it took the screen

    asyncio.run(request())


def test_a_data_change_redraws_and_an_unchanged_read_does_not(tmp_path: Path) -> None:
    host, _, display, holder = host_with_usage(tmp_path)
    holder.value = fixture_data()
    host.input(InputEvent("knob_cw", 0.0))
    host.refresh()
    pushes = len(display.pushes)
    holder.value = fixture_data()  # equal data, read again
    host.refresh()
    assert len(display.pushes) == pushes
    holder.value = UsageData("unavailable", EMPTY_PERIOD, EMPTY_PERIOD, NOW)
    host.refresh()
    assert len(display.pushes) == pushes + 1


# --- the daemon -------------------------------------------------------------------------------


class FakeProvider:
    def __init__(self, data: UsageData) -> None:
        self.data = data
        self.closed = 0

    def read(self, now: datetime.datetime) -> UsageData:
        return self.data

    def close(self) -> None:
        self.closed += 1


def test_the_daemon_polls_the_provider_and_the_host_sees_its_data() -> None:
    data = fixture_data()
    provider = FakeProvider(data)
    seen: list[UsageSettings] = []

    def factory(settings: UsageSettings) -> FakeProvider:
        seen.append(settings)
        return provider

    async def body() -> None:
        with short_dir() as base:
            daemon = Daemon(
                base / "run", data_dir=base / "data", web_port=0, usage=factory, usage_interval=0.01
            )
            await daemon.start()
            try:
                for _ in range(100):
                    if daemon._usage_now() is not None:
                        break
                    await asyncio.sleep(0.01)
                assert daemon._usage_now() == data
            finally:
                await daemon.stop()
        assert provider.closed == 1
        assert seen and seen[0].rates() == {}

    asyncio.run(body())


def _views_of(daemon: Daemon) -> list[str]:
    return list(daemon.host._views)


@pytest.mark.parametrize(
    ("enabled", "views"),
    [
        (None, ["approval", "usage"]),
        ('["approval"]', ["approval"]),
        ("[]", ["approval"]),
        ('["usage"]', ["approval", "usage"]),
    ],
)
def test_views_enabled_filters_the_table_and_approval_is_always_kept(
    tmp_path: Path, enabled: str | None, views: list[str]
) -> None:
    config = tmp_path / "config.toml"
    config.write_text("" if enabled is None else f"[views]\nenabled = {enabled}\n")
    config.chmod(0o600)
    daemon = Daemon(tmp_path / "run", data_dir=tmp_path / "data", config_path=config)
    assert _views_of(daemon) == views


def test_a_daemon_without_a_provider_shows_the_loading_notice(tmp_path: Path) -> None:
    daemon = Daemon(tmp_path / "run", data_dir=tmp_path / "data")
    assert daemon._usage_now() is None


# --- privacy ----------------------------------------------------------------------------------

SECRET = "SECRET-PROJECT-123"


def test_no_log_line_or_span_holds_a_name_path_model_or_id(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    root = tmp_path / "projects"
    shutil.copytree(FIXTURES, root)
    write(
        root / f"-work-{SECRET}" / "s.jsonl",
        assistant(
            msg=f"msg_{SECRET}",
            req=f"req_{SECRET}",
            session=f"session-{SECRET}",
            cwd=f"/work/{SECRET}",
            at="2026-11-18T12:00:00Z",
            model=f"claude-{SECRET.lower()}",
        ),
    )
    unreadable = root / "-work-b-api" / "session-e.jsonl"
    exporter = InMemorySpanExporter()
    provider_tracer = TracerProvider()
    provider_tracer.add_span_processor(SimpleSpanProcessor(exporter))
    priced = {"claude-example-1": Rates(1, 1, 1, 1)}
    provider = TranscriptProvider(
        root,
        home="/home/dev",
        local_date=sao_paulo,
        rates=lambda: priced,
        tracer=provider_tracer.get_tracer("test"),
    )
    with caplog.at_level(logging.DEBUG):
        if os.geteuid() != 0:
            unreadable.chmod(0)
        try:
            data = provider.read(NOW)  # an unpriced model, an unreadable file
        finally:
            unreadable.chmod(0o644)
        shutil.rmtree(root)
        provider.read(NOW)  # the directory is gone
    assert any(p.name == SECRET for p in data.week.projects)  # it does reach the frame
    texts = [r.getMessage() for r in caplog.records]
    assert "usage: transcripts directory unavailable" in texts
    for text in texts:
        assert SECRET not in text and SECRET.lower() not in text and str(tmp_path) not in text
    spans = exporter.get_finished_spans()
    assert spans
    for span in spans:
        for value in (span.attributes or {}).values():
            assert isinstance(value, int)
