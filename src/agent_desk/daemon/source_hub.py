"""The decision source hub: shows waiting requests to the enabled sources and checks their answers.

Each source runs on a `PluginRunner` of its own. The hub keeps every bit of its state on the
daemon loop: per source, a table of tickets (one per request it was shown), the endings still to
tell it, and a breaker. One dispatcher task per source compares the broker's open requests with
the source's tickets whenever the queue changes and delivers what is missing, oldest first, one
call at a time; endings go before new requests. Delivery is level-triggered: there is no event
queue to overflow, and a request that ended before delivery is never shown.

An answer is checked in a fixed order (`docs/plugins.md`, "Answer results"), each refusal with its
own result, and only then forwarded to `ApprovalQueue.resolve` with the source's name. The broker
keeps first-answer-wins. Disabling a source revokes its tickets before anything else, so no answer
can land afterwards. Logs carry fixed texts and the validated source name: never a ticket, a
message, a tool input or an exception message.
"""

import asyncio
import contextlib
import copy
import inspect
import logging
import re
import secrets
import threading
import time
import types
from collections import OrderedDict, deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib.metadata import EntryPoint
from typing import Literal, cast

from agent_desk.core.events import Decision
from agent_desk.core.registry import load_enabled
from agent_desk.core.sources import (
    NAME_PATTERN,
    AnswerResult,
    DecisionSource,
    ResolvedBy,
    ResolvedOutcome,
    SourceLimits,
    SourceResolved,
)
from agent_desk.daemon.broker import Pending
from agent_desk.daemon.plugin_runner import Busy, Ok, PluginRunner, Raised, TimedOut
from agent_desk.daemon.queue import ApprovalQueue
from agent_desk.daemon.source_answer import RefusalWindow, TokenBucket, check_answer
from agent_desk.daemon.source_request import build_request

GROUP = "agent_desk.sources"
METHODS = ("start", "on_request", "on_resolved", "stop")
BUSY_POLL = 0.05

DisableReason = Literal[
    "start_failed", "start_timeout", "contract", "failures", "hung", "flood", "removed"
]
StatusEvent = Literal["started", "disabled", "rate_limited", "restart_to_enable"]
StatusCallback = Callable[[str, StatusEvent, str | None], None]

_NAME = re.compile(NAME_PATTERN)
_log = logging.getLogger("agent_desk.sources")


@dataclass(frozen=True, slots=True)
class SourceSpec:
    """An enabled source: its name, the loaded factory, its settings and its rights."""

    name: str
    factory: Callable[..., object]
    settings: Mapping[str, object]
    can_decide: bool


def frozen(value: object) -> object:
    """A read-only copy: mappings become `MappingProxyType`, lists become tuples."""
    if isinstance(value, Mapping):
        return types.MappingProxyType({str(k): frozen(v) for k, v in value.items()})
    if isinstance(value, list | tuple):
        return tuple(frozen(v) for v in value)
    return copy.deepcopy(value)


@dataclass(frozen=True, slots=True)
class LoadedSources:
    specs: tuple[SourceSpec, ...]
    problems: tuple[tuple[str, str], ...]  # (name, not_installed | ambiguous | failed)


def load_source_specs(
    decide: Sequence[str],
    observe: Sequence[str],
    settings: Mapping[str, Mapping[str, object]],
    eps: Iterable[EntryPoint] | None = None,
) -> LoadedSources:
    """Import the sources the config names, and only those; see `registry.load_enabled`."""
    names = [*decide, *observe]
    problems: list[tuple[str, str]] = []
    loaded = load_enabled(GROUP, names, eps, lambda n, c: problems.append((n, c)))
    specs: list[SourceSpec] = []
    for name in names:
        factory = loaded.get(name)
        if factory is None:
            continue
        if not callable(factory):
            problems.append((name, "failed"))
            continue
        specs.append(SourceSpec(name, factory, settings.get(name, {}), name in decide))
    return LoadedSources(tuple(specs), tuple(problems))


@dataclass(slots=True)
class _Ticket:
    pending_id: str
    request_key: str
    complete: bool
    answerable: bool = False


@dataclass(eq=False)
class _Source:
    spec: SourceSpec
    runner: PluginRunner
    bucket: TokenBucket
    floods: RefusalWindow  # rate-limited attempts, counted on the source's thread
    refusals: RefusalWindow
    can_decide: bool
    state: Literal["starting", "running", "disabled", "stopped"] = "starting"
    plugin: DecisionSource | None = None
    stop_called: bool = False
    tickets: dict[str, _Ticket] = field(default_factory=dict)
    by_pending: dict[str, str] = field(default_factory=dict)  # pending id -> ticket
    shown: set[str] = field(default_factory=set)  # pending ids ever given a ticket
    ended: OrderedDict[str, tuple[str, str]] = field(default_factory=OrderedDict)
    resolutions: deque[SourceResolved] = field(default_factory=deque)
    failures: int = 0
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task[None] | None = None
    in_flight: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)
    told_rate_limited: bool = False

    @property
    def name(self) -> str:
        return self.spec.name


class _Context:
    """What a source gets in `start`: its name and `answer`. Used from the source's thread."""

    def __init__(self, hub: SourceHub, source: _Source, daemon_loop: asyncio.AbstractEventLoop):
        self._hub = hub
        self._source = source
        self._daemon_loop = daemon_loop

    @property
    def name(self) -> str:
        return self._source.name

    async def answer(
        self, ticket: str, behavior: Literal["allow", "deny"], message: str | None = None
    ) -> AnswerResult:
        source = self._source
        if asyncio.get_running_loop() is not source.runner.loop:
            raise RuntimeError("answer must be awaited on the source's own event loop")
        if source.state != "running":
            return "disabled"
        limits = self._hub.limits
        with source.lock:
            allowed = source.in_flight < limits.answers_in_flight and source.bucket.take()
            if allowed:
                source.in_flight += 1
            else:
                flooding = source.floods.add()
                first = not source.told_rate_limited
                source.told_rate_limited = True
        if not allowed:
            if first:
                _log.warning(
                    "decision source %s is answering too fast; answers dropped", source.name
                )
                self._post(self._hub.report_rate_limited, source)
            if flooding:
                self._post(self._hub.disable_from_thread, source)
            return "rate_limited"
        try:
            verdict = self._hub.verdict(source, ticket, behavior, message)
            try:
                future = asyncio.run_coroutine_threadsafe(verdict, self._daemon_loop)
            except RuntimeError:
                verdict.close()
                return "disabled"
            try:
                return await asyncio.wait_for(asyncio.wrap_future(future), limits.call_timeout)
            except TimeoutError, RuntimeError:
                future.cancel()
                return "disabled"
            except asyncio.CancelledError:
                future.cancel()
                raise
        finally:
            with source.lock:
                source.in_flight -= 1

    def _post(self, callback: Callable[[_Source], None], source: _Source) -> None:
        with contextlib.suppress(RuntimeError):
            self._daemon_loop.call_soon_threadsafe(callback, source)


def _ended_by(released_by: str) -> ResolvedBy:
    if released_by in ("console", "deferred"):
        return "console"
    if released_by == "terminal":
        return "terminal"
    if released_by == "source":
        return "source"
    return "system"


class SourceHub:
    def __init__(
        self,
        queue: ApprovalQueue,
        specs: Sequence[SourceSpec],
        *,
        limits: SourceLimits | None = None,
        on_status: StatusCallback | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._queue = queue
        self.limits = limits or SourceLimits()
        self._on_status = on_status
        self._clock = clock
        self._tag_key = secrets.token_bytes(32)
        self._deciding: str | None = None  # the source whose answer is being forwarded
        self._closing = False
        self._sources: dict[str, _Source] = {}
        self._starting: set[asyncio.Task[None]] = set()
        self._stopping: set[asyncio.Task[None]] = set()
        for spec in list(specs)[: self.limits.max_sources]:
            if spec.name in self._sources or _NAME.fullmatch(spec.name) is None:
                continue
            self._sources[spec.name] = _Source(
                spec,
                PluginRunner(spec.name, clock=clock),
                TokenBucket(self.limits.answer_rate, self.limits.answer_burst, clock),
                RefusalWindow(self.limits.refusal_limit, self.limits.refusal_window, clock),
                RefusalWindow(self.limits.refusal_limit, self.limits.refusal_window, clock),
                spec.can_decide,
            )
        queue.subscribe_changes(self._wake_all)
        queue.broker.subscribe(self._on_complete)

    # --- what the daemon sees --------------------------------------------------------------

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(self._sources)

    def state(self, name: str) -> str | None:
        source = self._sources.get(name)
        return None if source is None else source.state

    def can_decide(self, name: str) -> bool:
        source = self._sources.get(name)
        return source is not None and source.can_decide

    def _status(self, name: str, event: StatusEvent, reason: str | None = None) -> None:
        if self._on_status is None:
            return
        try:
            self._on_status(name, event, reason)
        except Exception as err:
            _log.error("source status callback failed (%s)", type(err).__name__)

    # --- lifecycle -------------------------------------------------------------------------

    def start(self) -> None:
        """Start every source in the background; returns at once."""
        for source in self._sources.values():
            task = asyncio.get_running_loop().create_task(self._start_source(source))
            self._starting.add(task)
            task.add_done_callback(self._starting.discard)

    async def _start_source(self, source: _Source) -> None:
        source.runner.start_thread()
        deadline = self._clock() + self.limits.start_timeout
        settings = frozen(source.spec.settings)
        made = await source.runner.call_sync(
            lambda: source.spec.factory(settings), self.limits.start_timeout
        )
        if not isinstance(made, Ok):
            _log.warning("decision source %s: factory %s", source.name, _what(made))
            self.disable(source, "start_timeout" if isinstance(made, TimedOut) else "start_failed")
            return
        if not all(inspect.iscoroutinefunction(getattr(made.value, m, None)) for m in METHODS):
            self.disable(source, "contract")
            return
        plugin = cast(DecisionSource, made.value)
        source.plugin = plugin
        context = _Context(self, source, asyncio.get_running_loop())
        remaining = max(0.0, deadline - self._clock())
        started = await source.runner.call(lambda: plugin.start(context), remaining)
        if source.state != "starting":
            return
        if not isinstance(started, Ok):
            _log.warning("decision source %s: start %s", source.name, _what(started))
            self.disable(
                source, "start_timeout" if isinstance(started, TimedOut) else "start_failed"
            )
            return
        source.state = "running"
        _log.info("decision source %s started", source.name)
        self._status(source.name, "started")
        source.task = asyncio.get_running_loop().create_task(self._dispatch(source))
        source.wake.set()

    def disable(self, source: _Source, reason: DisableReason) -> None:
        """Out for the rest of the run: tickets revoked first, then `stop` is attempted."""
        if source.state in ("disabled", "stopped"):
            return
        source.state = "disabled"
        self._revoke(source)
        _log.warning("decision source %s disabled: %s", source.name, reason)
        self._status(source.name, "disabled", reason)
        if not self._closing:
            task = asyncio.get_running_loop().create_task(self._stop_source(source))
            self._stopping.add(task)
            task.add_done_callback(self._stopping.discard)

    def disable_from_thread(self, source: _Source) -> None:
        self.disable(source, "flood")

    def report_rate_limited(self, source: _Source) -> None:
        self._status(source.name, "rate_limited")

    def _revoke(self, source: _Source) -> None:
        source.tickets.clear()
        source.by_pending.clear()
        source.resolutions.clear()
        if source.task is not None and source.task is not asyncio.current_task():
            source.task.cancel()

    async def _stop_source(self, source: _Source) -> None:
        if source.stop_called:
            return
        source.stop_called = True
        plugin = source.plugin
        if plugin is not None and not source.runner.busy:
            result = await source.runner.call(plugin.stop, self.limits.stop_timeout)
            if isinstance(result, Raised | TimedOut):
                _log.warning("decision source %s: stop %s", source.name, _what(result))
        await asyncio.to_thread(source.runner.shutdown)

    async def stop(self) -> None:
        """Revoke every ticket, then stop every source in parallel within `stop_timeout`."""
        self._closing = True
        for task in list(self._starting):
            task.cancel()
        for source in self._sources.values():
            if source.state in ("starting", "running"):
                source.state = "stopped"
            self._revoke(source)
        pending = [*self._stopping, *(self._stop_source(s) for s in self._sources.values())]
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(
                asyncio.gather(*pending, return_exceptions=True),
                self.limits.stop_timeout + 1.0,
            )

    def apply(self, decide: Sequence[str], observe: Sequence[str]) -> None:
        """A config reload: take rights away at once; never grant or start anything."""
        for source in self._sources.values():
            if source.state not in ("starting", "running"):
                continue
            if source.name not in decide and source.name not in observe:
                self.disable(source, "removed")
            elif source.name in observe:
                source.can_decide = False
        for name in [*decide, *observe]:
            known = self._sources.get(name)
            if known is None or (name in decide and not known.can_decide):
                self._status(name, "restart_to_enable")

    # --- delivery --------------------------------------------------------------------------

    def _wake_all(self) -> None:
        for source in self._sources.values():
            if source.state == "running":
                source.wake.set()

    def _on_complete(self, pending: Pending, outcome: str, released_by: str) -> None:
        by = _ended_by(released_by)
        shown_outcome: ResolvedOutcome = (
            "allow" if outcome == "allow" else "deny" if outcome == "deny" else "pass"
        )
        for source in self._sources.values():
            source.shown.discard(pending.id)
            ticket = source.by_pending.pop(pending.id, None)
            if ticket is None or source.state != "running":
                continue
            source.tickets.pop(ticket, None)
            source.ended[ticket] = (pending.id, pending.request_key)
            while len(source.ended) > self.limits.tombstones:
                source.ended.popitem(last=False)
            mine = by == "source" and self._deciding == source.name
            source.resolutions.append(SourceResolved(ticket, shown_outcome, by, mine))
            source.wake.set()

    async def _dispatch(self, source: _Source) -> None:
        try:
            while source.state == "running":
                await source.wake.wait()
                source.wake.clear()
                while source.state == "running" and await self._step(source):
                    pass
        except asyncio.CancelledError:
            pass

    async def _idle(self, source: _Source) -> bool:
        """Wait until the source's thread is free; False when it hung and was disabled."""
        while source.runner.busy:
            if source.runner.busy_for() > self.limits.hung_after:
                self.disable(source, "hung")
                return False
            await asyncio.sleep(BUSY_POLL)
        return source.state == "running"

    async def _step(self, source: _Source) -> bool:
        """Deliver one ending or one request; False when there is nothing to deliver."""
        if not await self._idle(source):
            return False
        if source.resolutions:
            resolved = source.resolutions.popleft()
            await self._call(source, "on_resolved", resolved)
            return True
        for pending in self._queue.broker.pending():
            if pending.id not in source.shown:
                await self._deliver(source, pending)
                return True
        return False

    async def _deliver(self, source: _Source, pending: Pending) -> None:
        ticket = secrets.token_hex(16)
        request = build_request(pending, ticket, self._tag_key, self.limits)
        source.shown.add(pending.id)
        source.tickets[ticket] = _Ticket(pending.id, pending.request_key, request.complete)
        source.by_pending[pending.id] = ticket
        if await self._call(source, "on_request", request):
            entry = source.tickets.get(ticket)
            if entry is not None:
                entry.answerable = True
            return
        # a raise or an overrun never answers: the ticket is gone, answers to it are unknown
        source.tickets.pop(ticket, None)
        if source.by_pending.get(pending.id) == ticket:
            del source.by_pending[pending.id]

    async def _call(self, source: _Source, method: str, argument: object) -> bool:
        result = await source.runner.call(
            lambda: getattr(source.plugin, method)(argument), self.limits.call_timeout
        )
        if isinstance(result, Ok):
            source.failures = 0
            return True
        if isinstance(result, Busy):
            return False
        _log.warning("decision source %s: %s %s", source.name, method, _what(result))
        source.failures += 1
        if source.failures >= self.limits.max_failures:
            self.disable(source, "failures")
        return False

    # --- answers ---------------------------------------------------------------------------

    async def verdict(
        self, source: _Source, ticket: object, behavior: object, message: object
    ) -> AnswerResult:
        """Check an answer in the documented order and forward it. Runs on the daemon loop."""
        result = self._check(source, ticket, behavior, message)
        if result not in ("accepted", "disabled") and source.refusals.add():
            self.disable(source, "flood")
        return result

    def _refuse(
        self,
        source: _Source,
        pending_id: str | None,
        behavior: object,
        reason: str,
        result: AnswerResult,
    ) -> AnswerResult:
        shown = behavior if isinstance(behavior, str) else ""
        self._queue.record_refused(pending_id, shown, reason, source=source.name)
        return result

    def _check(
        self, source: _Source, ticket: object, behavior: object, message: object
    ) -> AnswerResult:
        if source.state != "running" or self._closing:
            return "disabled"
        known = source.tickets.get(ticket) if isinstance(ticket, str) else None
        known_id = known.pending_id if known is not None else None
        if check_answer(ticket, behavior, message, self.limits) is not None:
            return self._refuse(source, known_id, behavior, "invalid_answer", "invalid")
        if not source.can_decide:
            return self._refuse(source, known_id, behavior, "read_only", "read_only")
        ticket = cast(str, ticket)
        decided: Literal["allow", "deny"] = "allow" if behavior == "allow" else "deny"
        if known is None:
            ended = source.ended.get(ticket)
            if ended is None:
                return self._refuse(source, None, behavior, "unknown_key", "unknown")
            pending_id, request_key = ended
            return self._forward(source, pending_id, request_key, decided, message)
        if not known.answerable:
            return self._refuse(source, known_id, behavior, "not_ready", "not_ready")
        if decided == "allow" and not known.complete:
            return self._refuse(source, known_id, behavior, "incomplete_detail", "incomplete")
        return self._forward(source, known.pending_id, known.request_key, decided, message)

    def _forward(
        self,
        source: _Source,
        pending_id: str,
        request_key: str,
        behavior: Literal["allow", "deny"],
        message: object,
    ) -> AnswerResult:
        text = message if isinstance(message, str) else None
        decision = Decision(request_key, behavior, "source", text)
        self._deciding = source.name
        try:
            resolution = self._queue.resolve(pending_id, decision, source=source.name)
        finally:
            self._deciding = None
        return "accepted" if resolution == "decided" else "late"


def _what(result: object) -> str:
    if isinstance(result, Raised):
        return f"raised {result.error}"
    if isinstance(result, Busy):
        return "found the thread busy"
    return "timed out"
