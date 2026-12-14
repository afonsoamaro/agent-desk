"""The daemon: accepts hook connections, routes events, and closes the loop on shutdown.

Logging is fixed-text only. Tool input, request keys and project paths never reach a log
line or a span attribute.
"""

import asyncio
import contextlib
import dataclasses
import datetime
import json
import logging
import os
import socket
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from importlib.metadata import EntryPoint, entry_points
from pathlib import Path
from typing import cast, get_args

from opentelemetry.trace import Tracer

from agent_desk import paths
from agent_desk.config import Config, ConfigError, ConfigStore, unknown_views
from agent_desk.config import read as read_config
from agent_desk.core.devices import DeviceSelector
from agent_desk.core.displays import DisplayDriver
from agent_desk.core.events import Decision, Event, EventKind
from agent_desk.core.inputs import GenericInput, InputDriver, InputEvent, InputSink
from agent_desk.core.providers import DataProvider
from agent_desk.core.quota import QuotaReading, check_quota, percents
from agent_desk.core.sources import SourceLimits
from agent_desk.core.usage import Rates, UsageData, check_usage
from agent_desk.daemon.broker import Broker, Pending
from agent_desk.daemon.decision_log import DecisionLog
from agent_desk.daemon.host import ViewHost
from agent_desk.daemon.providers import NONE, ProviderPoller, resolve_provider
from agent_desk.daemon.queue import ApprovalQueue
from agent_desk.daemon.quota import QuotaInbox, quota_from_wire
from agent_desk.daemon.source_hub import SourceHub, SourceSpec, StatusEvent
from agent_desk.daemon.status import (
    DaemonStatus,
    InputState,
    Mode,
    WebState,
    remove_status,
    write_status,
)
from agent_desk.daemon.transport import (
    WIRE_VERSION,
    bind_unix_socket,
    encode_line,
    peer_uid,
    permission_wait,
    prepare_runtime_dir,
)
from agent_desk.displays.virtual.display import VirtualDisplay
from agent_desk.displays.virtual.security import new_token
from agent_desk.displays.virtual.server import VirtualDisplayServer
from agent_desk.displays.virtual.session import remove_session, write_session
from agent_desk.executable import process_image
from agent_desk.i18n import resolve_locale, t
from agent_desk.inputs.ch57x import Access, InputPermissionError
from agent_desk.setup.model import as_rotation
from agent_desk.telemetry import setup_telemetry
from agent_desk.views.approval.live import ApprovalLiveView
from agent_desk.views.contract import LiveView
from agent_desk.views.quota import Resets
from agent_desk.views.quota_text import Quota
from agent_desk.views.usage.live import UsageLiveView

SOCKET_NAME = "d.sock"
DEFAULT_WEB_PORT = 4230
REQUEST_LINE_TIMEOUT = 10.0
# Slightly above the adapter's 8 MiB payload cap, to leave room for the envelope.
MAX_LINE_BYTES = 9 * 1024 * 1024
SHUTDOWN_GRACE = 2.0
CONFIG_POLL = 1.0

_log = logging.getLogger("agent_desk.daemon")
_KINDS = frozenset(get_args(EventKind))
_RESOLVED_BY = frozenset({"console", "terminal", "source"})


def _str(raw: Mapping[str, object], name: str) -> str | None:
    value = raw.get(name)
    return value if isinstance(value, str) and value else None


def _opt_str(raw: Mapping[str, object], name: str) -> str | None:
    value = raw.get(name)
    return value if isinstance(value, str) else None


def web_port_from(env: Mapping[str, str]) -> int:
    """`AGENT_DESK_WEB_PORT` (1024 to 65535), else the default. A bad value is logged, not used."""
    raw = env.get("AGENT_DESK_WEB_PORT")
    if raw is None:
        return DEFAULT_WEB_PORT
    if raw.isascii() and raw.isdigit() and 1024 <= int(raw) <= 65535:
        return int(raw)
    _log.warning("AGENT_DESK_WEB_PORT is not a port from 1024 to 65535: using %d", DEFAULT_WEB_PORT)
    return DEFAULT_WEB_PORT


def message_from_line(line: bytes) -> dict[str, object] | None:
    """The JSON object of one request line in this wire version, or None."""
    try:
        message = json.loads(line)
    except ValueError:
        return None
    if not isinstance(message, dict) or message.get("v") != WIRE_VERSION:
        return None
    return message


def event_from_wire(line: bytes) -> Event | None:
    """Rebuild an event from a request line, field by field. None for anything off-contract."""
    message = message_from_line(line)
    return None if message is None else event_from_message(message)


def event_from_message(message: Mapping[str, object]) -> Event | None:
    raw = message.get("event")
    if not isinstance(raw, dict):
        return None
    kind = raw.get("kind")
    agent, session_id, cwd, ts = (_str(raw, n) for n in ("agent", "session_id", "cwd", "ts"))
    if kind not in _KINDS or not (agent and session_id and cwd and ts):
        return None
    head = (agent, session_id, cwd, ts)
    if kind == "permission_requested":
        key, tool_name = _str(raw, "request_key"), _str(raw, "tool_name")
        tool_input, suggestions = raw.get("tool_input"), raw.get("suggestions")
        if not (key and tool_name and isinstance(tool_input, dict)):
            return None
        if suggestions is not None and not (
            isinstance(suggestions, list) and all(isinstance(s, dict) for s in suggestions)
        ):
            return None
        return Event(
            kind,
            *head,
            request_key=key,
            tool_name=tool_name,
            tool_input=tool_input,
            suggestions=suggestions,
        )
    if kind == "permission_resolved":
        key, by = _str(raw, "request_key"), raw.get("by")
        if not key or by not in _RESOLVED_BY:
            return None
        return Event(kind, *head, request_key=key, by=by, tool_name=_opt_str(raw, "tool_name"))
    if kind == "needs_input":
        return Event(kind, *head, message=_opt_str(raw, "message"))
    if kind == "session_started":
        return Event(kind, *head, source=_opt_str(raw, "source"))
    if kind == "session_ended":
        return Event(kind, *head, reason=_opt_str(raw, "reason"))
    return Event(cast(EventKind, kind), *head)


class RemapSink:
    """Sits between the input drivers and the host and applies `[bindings]`.

    It only swaps one generic input for another (the config made the map a permutation), so it
    can never name an action, and the host's rules (a key acts only on a request a display
    accepted a frame for, the quiet window) apply to what comes out of it.
    """

    def __init__(self, target: InputSink) -> None:
        self._target = target
        self.acting: Mapping[GenericInput, GenericInput] = Config().binding_map()

    def input(self, event: InputEvent) -> None:
        acting = self.acting.get(event.input, event.input)
        self._target.input(
            event if acting == event.input else dataclasses.replace(event, input=acting)
        )


@dataclass(frozen=True, slots=True)
class UsageSettings:
    """What a usage provider factory gets when the daemon starts: the config read at start, the
    live price table (a price change applies at the next read) and the daemon's tracer."""

    config: Config
    rates: Callable[[], Mapping[str, Rates]]
    tracer: Tracer


type UsageFactory = Callable[[UsageSettings], DataProvider[object] | None]

USAGE_TIMEOUT = 300.0  # seconds: a first read of a large week took 46 s in FN-13's spike
STATUSLINE = "statusline"  # the built-in quota source: reports pushed by `agent-desk statusline`
QUOTA_INTERVAL = 15.0  # seconds between reads of a quota provider plugin
QUOTA_TIMEOUT = 10.0


def _views(enabled: tuple[str, ...] | None) -> dict[str, LiveView]:
    """The live views, in knob order. `views.enabled` filters them; approval is always kept:
    without it a pending request would be invisible."""
    views: dict[str, LiveView] = {"approval": ApprovalLiveView(), "usage": UsageLiveView()}
    if enabled is None:
        return views
    return {name: view for name, view in views.items() if name == "approval" or name in enabled}


class Daemon:
    def __init__(
        self,
        runtime_dir: Path,
        *,
        uid: int | None = None,
        wait_limit: float | None = None,
        data_dir: Path | None = None,
        env: Mapping[str, str] | None = None,
        tracer: Tracer | None = None,
        web_port: int | None = None,
        drivers: Sequence[InputDriver] = (),
        displays: Sequence[DisplayDriver] = (),
        config_path: Path | None = None,
        config_poll: float = CONFIG_POLL,
        usage: UsageFactory | None = None,
        usage_interval: float | None = None,
        provider_eps: Iterable[EntryPoint] | None = None,
        clock: Callable[[], float] = time.time,
        quota_interval: float = QUOTA_INTERVAL,
        mode: Mode = "foreground",
        sources: Sequence[SourceSpec] = (),
        source_limits: SourceLimits | None = None,
    ) -> None:
        e = os.environ if env is None else env
        self._runtime_dir = runtime_dir
        self._uid = os.getuid() if uid is None else uid
        self._wait_limit = permission_wait(e) if wait_limit is None else wait_limit
        self._tracer = tracer or setup_telemetry(e).get_tracer("agent_desk.daemon")
        self.broker = Broker()
        self.broker.subscribe(self._record_decision_span)
        log = DecisionLog(paths.data_dir(e) if data_dir is None else data_dir)
        self.queue = ApprovalQueue(self.broker, log)
        self._source_specs = tuple(sources)
        # Always present, even with no source: a reload that names one is then told to restart.
        self.sources = SourceHub(
            self.queue, self._source_specs, limits=source_limits, on_status=self._source_status
        )
        # No displays or inputs yet: the pad, the virtual display and the screen drivers attach
        # themselves to the host as they come.
        locale = resolve_locale(e)
        enabled = self._initial_config(config_path).views_enabled  # applies at startup only
        self.host = ViewHost(
            self.queue,
            _views(enabled),
            loc=locale,
            usage=self._usage_now,
            quota=self._quota_now,
            quota_resets=self._quota_resets,
        )
        self._usage_factory = usage
        self._usage_interval = usage_interval
        self._usage_poller: ProviderPoller[UsageData] | None = None
        self._provider_eps = provider_eps
        self._clock = clock
        self._quota_interval = quota_interval
        self._quota_source = STATUSLINE  # until the config is read at start
        self._quota_inbox = QuotaInbox()
        self._quota_poller: ProviderPoller[QuotaReading] | None = None
        self._said_quota_malformed = False
        self._said_quota_elsewhere = False
        self._host_task: asyncio.Task[None] | None = None
        self._locale = locale
        self._web_port = web_port_from(e) if web_port is None else web_port
        self._web: VirtualDisplayServer | None = None
        self._drivers = tuple(drivers)
        self._displays = tuple(displays)
        self._inputs = RemapSink(self.host)
        self._mode: Mode = mode
        self._input_state: InputState = "none"
        self._web_state: WebState = "on"
        self._wrote_status = False
        # No path: the defaults, and no file is read (tests never touch the user's config).
        self._config_store = None if config_path is None else ConfigStore(config_path, self._uid)
        self._config_poll = config_poll
        self._config_task: asyncio.Task[None] | None = None
        self.config = Config()
        self._server: asyncio.Server | None = None
        self._sock: socket.socket | None = None
        self._socket_ino: int | None = None
        self._stopped = asyncio.Event()
        self._handlers: set[asyncio.Task[None]] = set()

    def _initial_config(self, path: Path | None) -> Config:
        if path is None:
            return Config()
        try:
            return read_config(path, self._uid)
        except ConfigError:
            return Config()

    def _usage_now(self) -> UsageData | None:
        poller = self._usage_poller
        if poller is None or poller.latest is None:
            return None
        return poller.latest.value

    def _start_usage(self) -> None:
        """Start the usage provider. Never fatal: approvals do not depend on it."""
        if self._usage_factory is None:
            return
        settings = UsageSettings(self.config, lambda: self.config.usage.prices, self._tracer)
        try:
            provider = self._usage_factory(settings)
        except Exception as exc:
            _log.warning("usage provider failed to start: %s", type(exc).__name__)
            return
        if provider is None:
            return
        interval = self._usage_interval or float(self.config.usage.refresh_seconds)
        self._usage_poller = ProviderPoller(
            "usage", provider, check_usage, interval=interval, timeout=USAGE_TIMEOUT
        )
        self._usage_poller.start()

    def _quota_reading(self) -> QuotaReading | None:
        if self._quota_source == STATUSLINE:
            return self._quota_inbox.latest
        poller = self._quota_poller
        if poller is None or poller.latest is None:
            return None
        return poller.latest.value

    def _quota_now(self) -> Quota:
        stale = float(self.config.quota.stale_seconds)
        return Quota.of(*percents(self._quota_reading(), self._clock(), stale))

    def _quota_resets(self) -> Resets:
        """When each window the screen shows resets, in local time; None for a hidden window."""
        reading = self._quota_reading()
        if reading is None:
            return (None, None)
        shown = percents(reading, self._clock(), float(self.config.quota.stale_seconds))
        windows = (reading.session, reading.week)
        resets: list[datetime.datetime | None] = []
        for percent, window in zip(shown, windows, strict=True):
            if percent is None or window is None or window.resets_at is None:
                resets.append(None)
            else:
                moment = datetime.datetime.fromtimestamp(window.resets_at, datetime.UTC)
                resets.append(moment.astimezone())
        return resets[0], resets[1]

    def _start_quota(self) -> None:
        """Pick the quota source from the config read at start. Never fatal: a plugin that is
        missing or fails leaves the indicator at no data."""
        name = self.config.quota.provider
        self._quota_source = name
        if name in (STATUSLINE, NONE):
            return
        provider = resolve_provider(name, "quota", self.config.plugins, {}, self._provider_eps)
        if provider is None:
            return
        self._quota_poller = ProviderPoller(
            "quota",
            provider,
            lambda value: check_quota(value, self._clock()),
            interval=self._quota_interval,
            timeout=QUOTA_TIMEOUT,
        )
        self._quota_poller.start()

    def _quota_report(self, message: Mapping[str, object]) -> None:
        report = quota_from_wire(message)
        if report is None:
            if not self._said_quota_malformed:
                self._said_quota_malformed = True
                _log.warning("quota report ignored: malformed")
            return
        if self._quota_source != STATUSLINE:
            if not self._said_quota_elsewhere:
                self._said_quota_elsewhere = True
                _log.warning("quota report ignored: another provider is configured")
            return
        self._quota_inbox.offer(report, self._clock())

    @property
    def socket_path(self) -> Path:
        return self._runtime_dir / SOCKET_NAME

    async def start(self) -> None:
        prepare_runtime_dir(self._runtime_dir, self._uid)
        self._sock = bind_unix_socket(self.socket_path, self._uid)
        self._socket_ino = os.lstat(self.socket_path).st_ino
        self._server = await asyncio.start_unix_server(
            self._handle, sock=self._sock, limit=MAX_LINE_BYTES
        )
        self._host_task = asyncio.create_task(self.host.run())
        await self._start_web()
        self._poll_config(first=True)  # before the drivers: the selection is known when they start
        self._start_inputs()
        self._start_displays()
        self._start_usage()
        self._start_quota()
        self._write_status()
        self._start_sources()
        if self._config_store is not None:
            self._config_task = asyncio.create_task(self._watch_config())

    def _start_sources(self) -> None:
        """Say what every enabled source may do, then start them in the background."""
        for spec in self._source_specs:
            key = "sources.enabled_decide" if spec.can_decide else "sources.enabled_observe"
            print(t(key, self._locale, name=spec.name), file=sys.stderr)
        self.sources.start()

    def _source_status(self, name: str, event: StatusEvent, reason: str | None) -> None:
        if event == "disabled":
            why = t(f"sources.reason.{reason}", self._locale)
            print(t("sources.disabled", self._locale, name=name, reason=why), file=sys.stderr)
        elif event in ("rate_limited", "restart_to_enable"):
            print(t(f"sources.{event}", self._locale, name=name), file=sys.stderr)

    def _poll_config(self, *, first: bool = False) -> None:
        store = self._config_store
        if store is None:
            return
        changed = store.poll()
        if store.new_error and store.error is not None:
            reason = store.error.message(store.path, self._locale)
            key = "config.invalidDefaults" if first else "config.invalidKept"
            print(t(key, self._locale, reason=reason), file=sys.stderr)
        if changed:
            self._apply_config(store.current)
            if not first:
                _log.info("config reloaded")
                sources = store.current.sources  # rights only ever go away on a reload
                self.sources.apply(sources.decide, sources.observe)

    def _apply_config(self, config: Config) -> None:
        """What a reload changes today: the selected pad, the selected screen with its rotation and
        reserved area, and the bindings. The other settings are published on `self.config` for the
        issues that use them."""
        self.config = config
        self._inputs.acting = config.binding_map()
        pad = config.devices.get("pad")
        for driver in self._drivers:
            if isinstance(driver, DeviceSelector):
                driver.select(pad)
        for display in self._displays:
            self._configure_display(display)
        installed = frozenset(e.name for e in entry_points(group="agent_desk.views"))
        if unknown_views(config, installed):
            _log.warning("config enables a view that is not installed")

    async def _watch_config(self) -> None:
        while True:
            await asyncio.sleep(self._config_poll)
            try:
                self._poll_config()
            except Exception:
                _log.warning("config check failed")

    def _write_status(self) -> None:
        """Tell `agent-desk service status` how this daemon runs. Never fatal."""
        try:
            status = DaemonStatus(
                os.getpid(), self._mode, self._input_state, self._web_state, str(process_image())
            )
            write_status(self._runtime_dir, status, self._uid)
        except Exception:
            _log.warning("status file not written")
            return
        self._wrote_status = True

    def _configure_display(self, display: DisplayDriver) -> None:
        """Hand a display driver its selection, rotation and reserved area. Never fatal."""
        try:
            display.select(self.config.devices.get("display"))
            display.set_rotation(as_rotation(self.config.rotation))
            display.set_reserved(self.config.reserved)
        except Exception:
            _log.warning("display driver rejected the config")

    def _start_displays(self) -> None:
        """Start the physical display drivers. Never fatal: a screen only ever joins the host
        when the config selects it, and the virtual display does not depend on any of them."""
        for display in self._displays:
            self._configure_display(display)
            try:
                display.start(self.host)
            except Exception:
                _log.warning("display driver failed to start")

    def _start_inputs(self) -> None:
        """Start the input drivers. Never fatal: the page and the hooks do not depend on a pad."""
        states: list[InputState] = []
        for driver in self._drivers:
            try:
                driver.start(self._inputs)
                states.append("granted")
            except InputPermissionError as exc:
                states.append("unknown" if exc.access is Access.UNKNOWN else "denied")
                _log.warning("input driver unavailable: permission")
                if self._mode == "service":  # no path in the service's log
                    print(t("service.log.permissionMissing", self._locale), file=sys.stderr)
                else:
                    print(t("input.permissionMissing", self._locale, app=exc.app), file=sys.stderr)
            except Exception:
                states.append("failed")
                _log.warning("input driver failed to start")
        worst = [state for state in states if state != "granted"]
        self._input_state = worst[0] if worst else ("granted" if states else "none")

    async def _start_web(self) -> None:
        """Serve the virtual display. Never fatal: a hook round trip does not depend on it."""
        token = new_token()
        # The display is attached to the host only while a browser tab is watching.
        server = VirtualDisplayServer(
            self.host, VirtualDisplay(self.host), token, port=self._web_port, loc=self._locale
        )
        try:
            await server.start()
        except OSError:
            _log.warning("virtual display disabled: port unavailable")
            self._web_state = "port_unavailable"
            return
        try:
            write_session(self._runtime_dir, server.port, token, self._uid)
        except OSError:
            _log.warning("virtual display disabled: session file not written")
            self._web_state = "session_failed"
            await server.stop()
            return
        self._web = server

    async def serve_forever(self) -> None:
        await self._stopped.wait()
        await self.stop()

    def request_stop(self) -> None:
        self._stopped.set()

    async def stop(self) -> None:
        self._stopped.set()
        if self._config_task is not None:
            self._config_task.cancel()  # first: a reload must not reach a driver that is stopping
            with contextlib.suppress(asyncio.CancelledError):
                await self._config_task
            self._config_task = None
        if self._wrote_status:
            remove_status(self._runtime_dir)  # first: `service status` must not report a dead pid
            self._wrote_status = False
        for driver in self._drivers:
            driver.stop()  # first: a key must not reach a host that is shutting down
        for display in self._displays:
            try:
                display.stop()  # detaches, then dims the screen: no stale approval on the glass
            except Exception:
                _log.warning("display driver failed to stop")
        await self.sources.stop()  # before the queue's shutdown: no answer lands after this
        if self._usage_poller is not None:
            await self._usage_poller.stop()
            self._usage_poller = None
        if self._quota_poller is not None:
            await self._quota_poller.stop()
            self._quota_poller = None
        if self._web is not None:
            remove_session(self._runtime_dir)  # first: `agent-desk open` must not find a dead token
            await self._web.stop()
            self._web = None
        if self._host_task is not None:
            self._host_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._host_task
            self._host_task = None
        self.queue.shutdown()
        if self._server is not None:
            self._server.close()
            self._server = None
        if self._handlers:
            _, still = await asyncio.wait(set(self._handlers), timeout=SHUTDOWN_GRACE)
            for task in still:
                task.cancel()
        if self._sock is not None:
            self._sock.close()
            self._sock = None
        try:
            if os.lstat(self.socket_path).st_ino == self._socket_ino:
                os.unlink(self.socket_path)
        except OSError:
            pass

    def _record_decision_span(self, pending: Pending, outcome: str, released_by: str) -> None:
        span = self._tracer.start_span("daemon.time_to_decision", start_time=pending.submitted_ns)
        span.set_attribute("agent_desk.outcome", outcome)
        span.set_attribute("agent_desk.released_by", released_by)
        span.end()

    def _record_round_trip_span(self, started_ns: int, kind: str | None) -> None:
        span = self._tracer.start_span("daemon.hook_round_trip", start_time=started_ns)
        if kind is not None:
            span.set_attribute("agent_desk.event_kind", kind)
        span.end()

    def _peer_is_us(self, writer: asyncio.StreamWriter) -> bool:
        transport_sock = writer.get_extra_info("socket")
        if transport_sock is None:
            return False
        with socket.fromfd(transport_sock.fileno(), socket.AF_UNIX, socket.SOCK_STREAM) as dup:
            return peer_uid(dup) == self._uid

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._handlers.add(task)
        started_ns = time.time_ns()
        kind: str | None = None
        probe = False
        try:
            if not self._peer_is_us(writer):
                _log.warning("connection from another user rejected")
                return
            try:
                line = await asyncio.wait_for(reader.readline(), REQUEST_LINE_TIMEOUT)
            except TimeoutError, ValueError, ConnectionError:
                _log.warning("request line missing, too long or interrupted")
                return
            if not line:  # closed without sending anything: a liveness probe (`is_running`)
                probe = True
                return
            message = message_from_line(line)
            if message is not None and "quota" in message:
                self._quota_report(message)  # no reply: the status line does not wait
                return
            event = None if message is None else event_from_message(message)
            if event is None:
                _log.warning("request off-contract; dropped")
                return
            kind = event.kind
            await self._route(event, reader, writer)
        except asyncio.CancelledError:
            raise
        except Exception as err:
            _log.error("connection handler failed (%s)", type(err).__name__)
        finally:
            if not probe:
                self._record_round_trip_span(started_ns, kind)
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
            if task is not None:
                self._handlers.discard(task)

    async def _route(
        self, event: Event, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        if event.kind == "permission_requested":
            await self._permission(event, reader, writer)
        elif event.kind == "permission_resolved" and event.request_key:
            self.queue.on_terminal_event(event.request_key)
        elif event.kind == "stopped":
            self.queue.on_stop(event.session_id)
        elif event.kind == "session_ended":
            self.queue.on_session_end(event.session_id)
        # Other kinds have no effect yet: no view uses them.

    async def _permission(
        self, event: Event, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        pending = self.queue.add(event)
        eof = asyncio.create_task(reader.read())  # resolves when the hook goes away
        try:
            waiting: set[asyncio.Future[Decision | None] | asyncio.Task[bytes]] = {
                pending.future,
                eof,
            }
            done, _ = await asyncio.wait(
                waiting, timeout=self._wait_limit, return_when=asyncio.FIRST_COMPLETED
            )
            if pending.future not in done:
                if eof in done:
                    self.queue.release_gone(pending.id)
                else:
                    self.queue.release_timeout(pending.id)
        finally:
            eof.cancel()
        if eof.done() and not eof.cancelled():
            return  # the hook is gone; nobody to answer
        decision: Decision | None = pending.future.result()
        writer.write(
            encode_line(
                {"v": WIRE_VERSION, "decision": None if decision is None else decision.to_dict()}
            )
        )
        await writer.drain()
