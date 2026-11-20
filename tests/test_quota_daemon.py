"""The quota on the daemon side: the wire, the inbox, the source the config picks, the host passing
the numbers to every frame, and the logs that never carry them."""

import asyncio
import datetime
import logging
import os
from collections.abc import Callable, Mapping
from importlib.metadata import EntryPoint
from pathlib import Path

import numpy as np
import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from PIL import Image, ImageDraw

from agent_desk.agents.claude_code import StatusReport
from agent_desk.core.inputs import InputEvent
from agent_desk.core.quota import QuotaReading, Window
from agent_desk.daemon.broker import Broker
from agent_desk.daemon.decision_log import DecisionLog
from agent_desk.daemon.host import NO_QUOTA, ViewHost
from agent_desk.daemon.queue import ApprovalQueue
from agent_desk.daemon.quota import MARKERS, QuotaInbox, quota_from_wire
from agent_desk.daemon.server import Daemon
from agent_desk.daemon.transport import UnixTransport
from agent_desk.theme import get_theme
from agent_desk.views.approval.live import ApprovalLiveView
from agent_desk.views.approval.render import approval_bindings
from agent_desk.views.quota import Resets, block_height, draw_block, reset_text, slot
from agent_desk.views.quota_text import Quota
from agent_desk.views.strip import draw_strip
from agent_desk.views.system.frames import render_error
from agent_desk.views.usage.live import UsageLiveView
from tests.daemon_helpers import short_dir
from tests.host_helpers import FakeDisplay, _event
from tests.test_usage_live import fixture_data

NOW = 1_800_000_000.0
LATER = NOW + 3600
THEME = get_theme("dark")
# Distinctive values: none may appear in a log record or a span attribute.
ODD_USED = 23.456
ODD_RESETS = 1_934_567_890
ODD_MARKER = "abcdef0123456789"


def wire(
    session: object = None, week: object = None, marker: object = None, **extra: object
) -> dict[str, object]:
    return {"v": 1, "quota": {"session": session, "week": week, "marker": marker, **extra}}


def window(used: object = 25.0, resets: object = int(LATER)) -> dict[str, object]:
    return {"used": used, "resets_at": resets}


# --- the wire ------------------------------------------------------------------------------


def test_a_well_formed_report_is_rebuilt() -> None:
    report = quota_from_wire(wire(window(25.5), window(87, int(LATER) + 1), ODD_MARKER))
    assert report == StatusReport(Window(25.5, LATER), Window(87.0, LATER + 1), ODD_MARKER)


def test_empty_windows_and_no_marker_are_fine() -> None:
    assert quota_from_wire(wire()) == StatusReport(None, None, None)


@pytest.mark.parametrize(
    "message",
    [
        wire(window(True)),
        wire(window(-1)),
        wire(window(100.5)),
        wire(window("25")),
        wire(window(float("nan"))),
        wire(window(25, True)),
        wire(window(25, 1.5)),
        wire(window(25, -1)),
        wire(window(25, 2**41)),
        wire({"used": 25}),
        wire({"used": 25, "resets_at": 1, "extra": 1}),
        wire([25, 1]),
        wire(extra=1),
        wire(marker="abcdef012345678"),
        wire(marker="abcdef01234567890"),
        wire(marker="abcdef0123456789\n"),
        wire(marker="ABCDEF0123456789"),
        wire(marker=12),
        {"v": 1, "quota": {"session": None, "week": None}},
        {"v": 1, "quota": "25/87"},
        {"v": 1},
    ],
)
def test_anything_off_contract_is_refused(message: Mapping[str, object]) -> None:
    assert quota_from_wire(message) is None


# --- the inbox -----------------------------------------------------------------------------


def report(used: float, marker: str | None) -> StatusReport:
    return StatusReport(Window(used, LATER), Window(used, LATER), marker)


def test_the_inbox_keeps_the_newest_report_with_the_time_it_arrived() -> None:
    inbox = QuotaInbox()
    assert inbox.offer(report(10, "0" * 16), NOW)
    assert inbox.offer(report(20, "1" * 16), NOW + 5)
    assert inbox.latest == QuotaReading(Window(20, LATER), Window(20, LATER), NOW + 5)


def test_a_repeated_marker_neither_refreshes_nor_overwrites() -> None:
    inbox = QuotaInbox()
    inbox.offer(report(10, "a" * 16), NOW)
    inbox.offer(report(30, "b" * 16), NOW + 10)  # another, active session
    assert not inbox.offer(report(10, "a" * 16), NOW + 20)  # the first one re-runs, idle
    assert inbox.latest == QuotaReading(Window(30, LATER), Window(30, LATER), NOW + 10)


def test_a_report_without_a_marker_is_always_taken() -> None:
    inbox = QuotaInbox()
    assert inbox.offer(report(10, None), NOW)
    assert inbox.offer(report(10, None), NOW + 1)
    assert inbox.latest is not None and inbox.latest.as_of == NOW + 1


def test_the_marker_memory_is_bounded_and_forgets_the_oldest() -> None:
    inbox = QuotaInbox()
    for n in range(MARKERS + 1):
        assert inbox.offer(report(1, f"{n:016x}"), NOW + n)
    assert inbox.offer(report(2, f"{0:016x}"), NOW + 1000)  # forgotten, so new again
    assert not inbox.offer(report(3, f"{MARKERS:016x}"), NOW + 1001)  # still remembered


# --- the host --------------------------------------------------------------------------------


class Source:
    def __init__(self, value: Quota = NO_QUOTA) -> None:
        self.value = value
        self.fail = False

    def __call__(self) -> Quota:
        if self.fail:
            raise RuntimeError("source broke")
        return self.value


def host_rig(
    tmp_path: Path, source: Callable[[], Quota], *sizes: tuple[int, int]
) -> tuple[ViewHost, ApprovalQueue, list[FakeDisplay]]:
    queue = ApprovalQueue(Broker(), DecisionLog(tmp_path / "data"))
    host = ViewHost(
        queue, {"approval": ApprovalLiveView(), "usage": UsageLiveView()}, loc="en", quota=source
    )
    displays = [FakeDisplay(size, supports_partial=False) for size in sizes or ((480, 320),)]
    for display in displays:
        host.attach_display(display)
    return host, queue, displays


def pixels(image: Image.Image) -> np.ndarray:
    return np.asarray(image.convert("RGB"), dtype=np.int16)


def changed_box(a: Image.Image, b: Image.Image) -> tuple[int, int, int, int] | None:
    """The smallest box holding every pixel that differs, edges inclusive, or None."""
    diff = np.any(pixels(a) != pixels(b), axis=2)
    if not diff.any():
        return None
    ys, xs = np.nonzero(diff)
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


def inside(box: tuple[int, int, int, int] | None, area: tuple[int, int, int, int]) -> bool:
    return box is None or (
        area[0] <= box[0] and area[1] <= box[1] and box[2] <= area[2] and box[3] <= area[3]
    )


def quota_slot(size: tuple[int, int]) -> tuple[int, int, int, int]:
    """The indicator's row on the empty approval frame and on the error frame."""
    strip = approval_bindings(has_request=False, confirming=False, loc="en")
    probe = ImageDraw.Draw(Image.new("RGB", size))
    top = draw_strip(probe, THEME, size, strip.keys, strip.hint, strip.hint_short)
    return slot(size, top, THEME)


def test_the_numbers_change_only_the_indicator_slot(tmp_path: Path) -> None:
    source = Source()
    host, _, (display,) = host_rig(tmp_path, source)
    host.refresh()
    empty = display.last
    source.value = Quota(25, 87)
    host.refresh()
    assert len(display.pushes) == 2  # the frame key carries the quota: a change redraws
    box = changed_box(empty, display.last)
    assert box is not None and inside(box, quota_slot(display.size))


def test_the_usage_view_and_the_error_frame_carry_the_numbers_too(tmp_path: Path) -> None:
    source = Source(Quota(25, 87))
    host, _, (display,) = host_rig(tmp_path, source)
    host.refresh()
    host.input(InputEvent("knob_cw", 0.0))
    host.refresh()
    with_data = display.last
    source.value = NO_QUOTA
    host.refresh()
    assert changed_box(with_data, display.last) is not None  # the usage view drew the numbers
    a = render_error((480, 320), THEME, "en", "usage", "view:usage#0000", Quota(25, 87))
    b = render_error((480, 320), THEME, "en", "usage", "view:usage#0000", NO_QUOTA)
    box = changed_box(a, b)
    assert box is not None and inside(box, quota_slot((480, 320)))


def test_an_unchanged_quota_does_not_redraw(tmp_path: Path) -> None:
    source = Source(Quota(25, 87))
    host, _, (display,) = host_rig(tmp_path, source)
    host.refresh()
    host.refresh()
    assert len(display.pushes) == 1


def test_every_display_gets_the_same_numbers_in_the_same_refresh(tmp_path: Path) -> None:
    calls: list[Quota] = []
    current = [NO_QUOTA]

    def source() -> Quota:
        calls.append(current[0])
        return current[0]

    host, _, displays = host_rig(tmp_path, source, (480, 320), (320, 480))
    host.refresh()
    before = [display.last for display in displays]
    current[0] = Quota(25, 87)
    calls.clear()
    host.refresh()
    assert calls == [Quota(25, 87)]  # read once per refresh, then drawn on every display
    for display, old in zip(displays, before, strict=True):
        box = changed_box(old, display.last)
        assert box is not None and inside(box, quota_slot(display.size))


def test_a_failing_source_is_no_data(tmp_path: Path) -> None:
    source = Source(Quota(25, 87))
    host, _, _ = host_rig(tmp_path, source)
    source.fail = True
    assert host.quota() == NO_QUOTA
    host.refresh()  # and the frame is still drawn


def test_a_source_that_returns_something_else_is_no_data(tmp_path: Path) -> None:
    host, _, _ = host_rig(tmp_path, lambda: (25, 87))  # type: ignore[arg-type,return-value]
    assert host.quota() == NO_QUOTA


def test_quota_changes_between_a_frame_and_a_key_never_change_the_decision(
    tmp_path: Path,
) -> None:
    async def body() -> None:
        clock = [100.0]
        source = Source(Quota(10, 10))
        queue = ApprovalQueue(Broker(), DecisionLog(tmp_path / "data"))
        host = ViewHost(
            queue, {"approval": ApprovalLiveView()}, loc="en", quota=source, mono=lambda: clock[0]
        )
        display = FakeDisplay()
        host.attach_display(display)
        pending = queue.add(_event(0))
        host.refresh()
        for used in (20, 30, 40):
            source.value = Quota(used, used)
            host.refresh()
        clock[0] += 1.0
        host.input(InputEvent("key1", 0.0))
        decision = pending.future.result()
        assert decision is not None and decision.behavior == "allow"
        assert decision.request_key == "s0:Bash:k0"

    asyncio.run(body())


# --- the daemon ----------------------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> float:
        return self.now


def daemon_at(
    base: Path,
    clock: Clock,
    config: str | None = None,
    eps: list[EntryPoint] | None = None,
    tracer: object | None = None,
) -> Daemon:
    path = None
    if config is not None:
        path = base / "config.toml"
        path.write_text(config)
        path.chmod(0o600)
    return Daemon(
        base / "run",
        data_dir=base / "data",
        env={},
        web_port=0,
        config_path=path,
        clock=clock,
        provider_eps=eps or [],
        quota_interval=0.01,
        tracer=tracer or TracerProvider().get_tracer("test"),  # type: ignore[arg-type]
    )


async def send(daemon: Daemon, message: Mapping[str, object]) -> None:
    link = UnixTransport(daemon.socket_path)
    await asyncio.to_thread(link.send, message)


async def until(check: Callable[[], bool]) -> None:
    for _ in range(300):
        if check():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not reached")


def test_a_report_over_the_socket_reaches_every_frame() -> None:
    async def body() -> None:
        clock = Clock()
        with short_dir() as base:
            daemon = daemon_at(base, clock)
            await daemon.start()
            try:
                assert daemon.host.quota() == NO_QUOTA
                await send(daemon, wire(window(25.9), window(87.2), ODD_MARKER))
                await until(lambda: daemon.host.quota() == Quota(25, 87))
            finally:
                await daemon.stop()

    asyncio.run(body())


def test_a_reading_goes_stale_and_a_window_expires_at_its_reset() -> None:
    async def body() -> None:
        clock = Clock()
        with short_dir() as base:
            daemon = daemon_at(base, clock, "[quota]\nstale_seconds = 60\n")
            await daemon.start()
            try:
                soon = int(NOW) + 30
                await send(daemon, wire(window(25, soon), window(87), ODD_MARKER))
                await until(lambda: daemon.host.quota() == Quota(25, 87))
                clock.now = soon
                assert daemon.host.quota() == Quota(None, 87)
                clock.now = NOW + 60
                assert daemon.host.quota() == Quota(None, 87)
                clock.now = NOW + 61
                assert daemon.host.quota() == NO_QUOTA
            finally:
                await daemon.stop()

    asyncio.run(body())


def test_malformed_reports_are_ignored_and_logged_once(caplog: pytest.LogCaptureFixture) -> None:
    async def body() -> None:
        clock = Clock()
        with short_dir() as base:
            daemon = daemon_at(base, clock)
            await daemon.start()
            try:
                await send(daemon, wire(window(25), window(87), "0" * 16))
                await until(lambda: daemon.host.quota() == Quota(25, 87))
                for bad in (wire(window(150)), wire(extra=1), wire(marker="x")):
                    await send(daemon, bad)
                await send(daemon, wire(window(30), window(90), "1" * 16))
                await until(lambda: daemon.host.quota() == Quota(30, 90))
            finally:
                await daemon.stop()

    with caplog.at_level(logging.WARNING):
        asyncio.run(body())
    lines = [r.getMessage() for r in caplog.records if "quota" in r.getMessage()]
    assert lines == ["quota report ignored: malformed"]


@pytest.mark.parametrize("config", ['[quota]\nprovider = "none"\n'])
def test_none_turns_the_numbers_off(config: str) -> None:
    async def body() -> None:
        clock = Clock()
        with short_dir() as base:
            daemon = daemon_at(base, clock, config)
            await daemon.start()
            try:
                await send(daemon, wire(window(25), window(87), ODD_MARKER))
                await asyncio.sleep(0.1)
                assert daemon.host.quota() == NO_QUOTA
            finally:
                await daemon.stop()

    asyncio.run(body())


class FakeQuotaProvider:
    values: list[object] = []
    closed = 0

    def read(self, now: datetime.datetime) -> object:
        return FakeQuotaProvider.values[0] if FakeQuotaProvider.values else None

    def close(self) -> None:
        FakeQuotaProvider.closed += 1


def fake_quota_factory(kind: str, settings: Mapping[str, object]) -> FakeQuotaProvider | None:
    return FakeQuotaProvider() if kind == "quota" else None


EP = EntryPoint("fakequota", "tests.test_quota_daemon:fake_quota_factory", "agent_desk.providers")


def test_a_plugin_is_polled_its_bad_values_dropped_and_reports_ignored(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def body() -> None:
        clock = Clock()
        with short_dir() as base:
            FakeQuotaProvider.values = [QuotaReading(Window(40.0, LATER), None, NOW)]
            daemon = daemon_at(base, clock, '[quota]\nprovider = "fakequota"\n', [EP])
            await daemon.start()
            try:
                await until(lambda: daemon.host.quota() == Quota(40, None))
                FakeQuotaProvider.values = [QuotaReading(Window(150.0, LATER), None, NOW)]
                await asyncio.sleep(0.1)
                assert daemon.host.quota() == Quota(40, None)  # the last good one is kept
                await send(daemon, wire(window(25), window(87), ODD_MARKER))
                await send(daemon, wire(window(26), window(88), "1" * 16))
                await asyncio.sleep(0.1)
                assert daemon.host.quota() == Quota(40, None)
            finally:
                await daemon.stop()
        assert FakeQuotaProvider.closed >= 1

    with caplog.at_level(logging.WARNING):
        asyncio.run(body())
    lines = [r.getMessage() for r in caplog.records]
    assert lines.count("quota report ignored: another provider is configured") == 1
    assert "quota provider failed: invalid value" in lines


def test_an_unknown_provider_is_no_data_with_one_line(caplog: pytest.LogCaptureFixture) -> None:
    async def body() -> None:
        clock = Clock()
        with short_dir() as base:
            daemon = daemon_at(base, clock, '[quota]\nprovider = "missing"\n')
            await daemon.start()
            try:
                await send(daemon, wire(window(25), window(87), ODD_MARKER))
                await asyncio.sleep(0.1)
                assert daemon.host.quota() == NO_QUOTA
            finally:
                await daemon.stop()

    with caplog.at_level(logging.WARNING):
        asyncio.run(body())
    assert [r.getMessage() for r in caplog.records if r.getMessage().startswith("quota")] == [
        "quota provider not found; the view shows no data",
        "quota report ignored: another provider is configured",
    ]


def test_nothing_sensitive_is_logged_or_traced(caplog: pytest.LogCaptureFixture) -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))

    async def body() -> None:
        clock = Clock()
        with short_dir() as base:
            daemon = daemon_at(base, clock, tracer=provider.get_tracer("test"))
            await daemon.start()
            try:
                good = wire(window(ODD_USED, ODD_RESETS), window(ODD_USED, ODD_RESETS), ODD_MARKER)
                await send(daemon, good)
                await send(daemon, good)  # the repeat
                await send(daemon, wire(window(ODD_USED, -ODD_RESETS), None, ODD_MARKER))
                await until(lambda: daemon.host.quota() == Quota(23, 23))
            finally:
                await daemon.stop()

    with caplog.at_level(logging.DEBUG):
        asyncio.run(body())
    texts = [r.getMessage() for r in caplog.records]
    texts += [str(r.exc_info) for r in caplog.records if r.exc_info]
    for span in exporter.get_finished_spans():
        texts += [f"{k}={v!r}" for k, v in (span.attributes or {}).items()]
        texts += [str(event.attributes) for event in span.events]
    blob = "\n".join(texts)
    for secret in ("23.456", str(ODD_RESETS), ODD_MARKER, os.fspath(Path.home())):
        assert secret not in blob


# --- the reset line (the owner's choice at the FN-18 gate) -----------------------------------


@pytest.mark.parametrize(
    ("loc", "session", "week"),
    [
        ("en", "resets 2:32 PM", "resets Fri 9:05 AM"),
        ("pt-BR", "renova 14:32", "renova sex 09:05"),
        ("es", "se renueva 14:32", "se renueva vie 9:05"),
    ],
)
def test_the_reset_text_per_locale(loc: str, session: str, week: str) -> None:
    moment = datetime.datetime(2026, 11, 20, 14, 32)  # a Friday
    assert reset_text(moment, loc, with_day=False) == session
    assert reset_text(moment.replace(hour=9, minute=5), loc, with_day=True) == week


def test_every_weekday_has_a_name() -> None:
    names = {
        reset_text(datetime.datetime(2026, 11, 16 + n, 8, 0), "en", with_day=True) for n in range(7)
    }
    assert len(names) == 7


def test_the_block_with_resets_keeps_its_height_whether_a_time_is_known_or_not() -> None:
    width = 480
    ends = []
    for resets in ((None, None), (datetime.datetime(2026, 11, 20, 14, 32), None)):
        image = Image.new("RGB", (width, 200), THEME.palette.background)
        ends.append(
            draw_block(ImageDraw.Draw(image), THEME, width, 10, Quota(25, 87), "en", resets)
        )
    assert ends == [10 + block_height(THEME, resets=True)] * 2
    plain = Image.new("RGB", (width, 200), THEME.palette.background)
    end = draw_block(ImageDraw.Draw(plain), THEME, width, 10, Quota(25, 87), "en")
    assert end == 10 + block_height(THEME)


def test_the_usage_frame_shows_the_reset_times(tmp_path: Path) -> None:
    when = datetime.datetime(2026, 11, 20, 14, 32).astimezone()
    resets: list[Resets] = [(None, None)]
    usage = fixture_data()  # the block is drawn only when there is usage to show
    queue = ApprovalQueue(Broker(), DecisionLog(tmp_path / "data"))
    host = ViewHost(
        queue,
        {"approval": ApprovalLiveView(), "usage": UsageLiveView()},
        loc="en",
        quota=lambda: Quota(25, 87),
        quota_resets=lambda: resets[0],
        usage=lambda: usage,
    )
    display = FakeDisplay(supports_partial=False)
    host.attach_display(display)
    host.refresh()
    host.input(InputEvent("knob_cw", 0.0))
    host.refresh()
    before = len(display.pushes)
    resets[0] = (when, when)
    host.refresh()
    assert len(display.pushes) == before + 1  # a new reset time redraws the usage view


def test_a_bad_reset_source_is_no_reset_line(tmp_path: Path) -> None:
    queue = ApprovalQueue(Broker(), DecisionLog(tmp_path / "data"))
    for bad in (lambda: ("14:32", None), lambda: (None,), lambda: 1 / 0):
        host = ViewHost(queue, {"approval": ApprovalLiveView()}, quota_resets=bad)  # type: ignore[arg-type]
        assert host._resets() == (None, None)


def test_the_daemon_gives_the_local_reset_times_of_the_shown_windows() -> None:
    async def body() -> None:
        clock = Clock()
        with short_dir() as base:
            daemon = daemon_at(base, clock)
            await daemon.start()
            try:
                soon = int(NOW) + 30
                await send(daemon, wire(window(25, soon), window(87, int(LATER)), ODD_MARKER))
                await until(lambda: daemon.host.quota() == Quota(25, 87))
                session, week = daemon._quota_resets()
                assert session is not None and week is not None
                assert session.timestamp() == soon and week.timestamp() == int(LATER)
                assert session.tzinfo is not None
                clock.now = soon  # the session window reset: its time goes with its number
                assert daemon._quota_resets()[0] is None
            finally:
                await daemon.stop()
        assert daemon_at(base, Clock())._quota_resets() == (None, None)

    asyncio.run(body())
