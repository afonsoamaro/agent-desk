"""Runs data providers for the daemon: one poller per provider, off the event loop.

`ProviderPoller` calls `provider.read` on a worker thread every `interval` seconds, with a
timeout. A read still running at the next tick (a timed-out thread cannot be cancelled) makes
that tick skip, so a slow provider never piles up threads. Only a value that passes the kind's
validator becomes `latest`; a raise, a timeout or an invalid value keeps the last good one and
logs one fixed line per failure class (the exception's class name, never its message: a
provider's error could carry a path or a name).

`resolve_provider` turns the configured name into a provider: a built-in, or the one entry point
of that name in `agent_desk.providers` (an installed plugin the user did not name never runs).
"""

import asyncio
import contextlib
import datetime
import logging
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from importlib.metadata import EntryPoint

from agent_desk.core.providers import PROVIDER_GROUP, DataProvider, ProviderFactory, ProviderKind
from agent_desk.core.registry import load_enabled

_log = logging.getLogger("agent_desk.providers")

NONE = "none"


@dataclass(frozen=True, slots=True)
class Reading[T]:
    value: T
    at_ns: int  # monotonic, when the value was read


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


async def _to_thread[T](fn: Callable[[], T | None]) -> T | None:
    return await asyncio.to_thread(fn)


class ProviderPoller[T]:
    def __init__(
        self,
        kind: ProviderKind,
        provider: DataProvider[object],
        validate: Callable[[object], T | None],
        *,
        interval: float,
        timeout: float,
        call: Callable[[Callable[[], object]], Awaitable[object]] = _to_thread,
        clock: Callable[[], datetime.datetime] = _now,
        monotonic_ns: Callable[[], int] = time.monotonic_ns,
    ) -> None:
        self.kind = kind
        self.latest: Reading[T] | None = None
        self._provider = provider
        self._validate = validate
        self._interval = interval
        self._timeout = timeout
        self._call = call
        self._clock = clock
        self._monotonic_ns = monotonic_ns
        self._running: asyncio.Future[object] | None = None
        self._task: asyncio.Task[None] | None = None
        self._last_failure: str | None = None
        self._closed = False

    def _failed(self, what: str) -> None:
        if what != self._last_failure:
            self._last_failure = what
            _log.warning("%s provider failed: %s", self.kind, what)

    async def poll_once(self) -> None:
        """One read, unless the previous one is still running."""
        if self._running is not None and not self._running.done():
            return
        now = self._clock()
        provider = self._provider
        running = asyncio.ensure_future(self._call(lambda: provider.read(now)))
        self._running = running
        try:
            value = await asyncio.wait_for(asyncio.shield(running), self._timeout)
        except TimeoutError:
            self._failed("TimeoutError")
            return
        except Exception as exc:
            self._failed(type(exc).__name__)
            return
        if value is None:
            return
        checked = self._validate(value)
        if checked is None:
            self._failed("invalid value")
            return
        self._last_failure = None
        self.latest = Reading(checked, self._monotonic_ns())

    async def run(self) -> None:
        while True:
            try:
                await self.poll_once()
            except Exception as exc:  # never let the poller die
                self._failed(type(exc).__name__)
            await asyncio.sleep(self._interval)

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self.run())

    async def stop(self) -> None:
        """Stop polling and close the provider, once."""
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        if not self._closed:
            self._closed = True
            try:
                self._provider.close()
            except Exception as exc:
                self._failed(type(exc).__name__)


def resolve_provider(
    name: str,
    kind: ProviderKind,
    plugins: Mapping[str, Mapping[str, object]],
    builtins: Mapping[str, ProviderFactory],
    eps: Iterable[EntryPoint] | None = None,
) -> DataProvider[object] | None:
    """The provider configured under `name` for `kind`, or None (logged once, fixed text).

    `none` switches the data off. A built-in wins over an entry point of the same name.
    """
    if name == NONE:
        return None
    factory = builtins.get(name)
    if factory is None:
        loaded = load_enabled(PROVIDER_GROUP, [name], eps).get(name)
        if not callable(loaded):
            _log.warning("%s provider not found; the view shows no data", kind)
            return None
        factory = loaded
    try:
        provider = factory(kind, plugins.get(name, {}))
    except Exception as exc:
        _log.warning("%s provider failed to start: %s", kind, type(exc).__name__)
        return None
    if provider is None:
        _log.warning("%s provider does not supply this kind; the view shows no data", kind)
    return provider
