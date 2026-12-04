"""Run a plugin's calls on a thread and event loop of its own, with limits measured by the daemon.

The daemon loop hands a call over with `run_coroutine_threadsafe` and waits for it on its own
loop, so the time limit fires even when the plugin blocks its thread (`time.sleep`, a blocking
socket, a busy loop). When the limit fires the call is cancelled, which takes effect when the
plugin's loop next awaits; the runner stays `busy` until the call's completion signal comes back,
and its owner sends nothing new meanwhile. A runner that stays busy too long is abandoned: its
thread is a daemon thread and dies with the process.

Nothing here raises into the daemon loop: a plugin's exception becomes `Raised` with the class
name only (its message may hold anything), and a completion that arrives after the daemon loop
closed is dropped. See `docs/decisions/0004-decision-sources-in-process.md`.
"""

import asyncio
import contextlib
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

JOIN_SECONDS = 0.5


@dataclass(frozen=True, slots=True)
class Ok[T]:
    value: T


@dataclass(frozen=True, slots=True)
class Raised:
    error: str  # the exception's class name, never its message


@dataclass(frozen=True, slots=True)
class TimedOut:
    pass


@dataclass(frozen=True, slots=True)
class Busy:
    """The previous call has not finished yet; nothing was sent."""


type CallResult[T] = Ok[T] | Raised | TimedOut | Busy


class _Escaped(Exception):
    """A `SystemExit` or `KeyboardInterrupt` from a plugin, kept from ending its loop."""


class PluginRunner:
    def __init__(self, name: str, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.name = name
        self._clock = clock
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._run, name=f"agent-desk-plugin-{name}", daemon=True
        )
        self._busy_since: float | None = None
        self._calls = 0  # numbers each call, so a late signal of an old one frees nothing
        self._started = False

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        with contextlib.suppress(Exception):
            self.loop.run_forever()

    def start_thread(self) -> None:
        if not self._started:
            self._started = True
            self._thread.start()

    @property
    def busy(self) -> bool:
        return self._busy_since is not None

    def busy_for(self) -> float:
        """Seconds the current call has kept the plugin's thread, or 0 when idle."""
        return 0.0 if self._busy_since is None else self._clock() - self._busy_since

    def _finished(self, call: int) -> None:
        if call == self._calls:
            self._busy_since = None

    async def call[T](self, fn: Callable[[], Awaitable[T]], timeout: float) -> CallResult[T]:
        """Await `fn()` on the plugin's loop for at most `timeout`."""

        async def run() -> T:
            return await fn()

        return await self._submit(run, timeout)

    async def call_sync[T](self, fn: Callable[[], T], timeout: float) -> CallResult[T]:
        """Call a plain function (a factory) on the plugin's thread for at most `timeout`."""

        async def run() -> T:
            return fn()

        return await self._submit(run, timeout)

    async def _submit[T](self, run: Callable[[], Awaitable[T]], timeout: float) -> CallResult[T]:
        if self._busy_since is not None:
            return Busy()
        daemon_loop = asyncio.get_running_loop()
        self._busy_since = self._clock()
        self._calls += 1
        call = self._calls

        async def wrapper() -> T:
            try:
                return await run()
            except (KeyboardInterrupt, SystemExit) as error:
                raise _Escaped(type(error).__name__) from None
            finally:
                with contextlib.suppress(RuntimeError):  # the daemon loop closed meanwhile
                    daemon_loop.call_soon_threadsafe(self._finished, call)

        coroutine = wrapper()
        try:
            future = asyncio.run_coroutine_threadsafe(coroutine, self.loop)
        except RuntimeError:  # the plugin's loop is closed
            coroutine.close()
            self._busy_since = None
            return Raised("RuntimeError")
        try:
            value = await asyncio.wait_for(asyncio.wrap_future(future), timeout)
        except TimeoutError:
            future.cancel()
            return TimedOut()
        except asyncio.CancelledError:
            future.cancel()
            raise
        except _Escaped as error:
            self._done(call)
            return Raised(str(error))
        except Exception as error:
            self._done(call)
            return Raised(type(error).__name__)
        self._done(call)
        return Ok(value)

    def _done(self, call: int) -> None:
        """The call finished on the plugin's side: free the runner now, not when the signal
        sent from the plugin's thread arrives (it can come after the result does)."""
        if call == self._calls:
            self._busy_since = None

    def shutdown(self) -> None:
        """Stop the plugin's loop and wait for its thread at most `JOIN_SECONDS`. Never raises."""
        with contextlib.suppress(RuntimeError):
            self.loop.call_soon_threadsafe(self.loop.stop)
        if self._started:
            self._thread.join(JOIN_SECONDS)
        if not self._thread.is_alive() and not self.loop.is_running():
            with contextlib.suppress(Exception):
                self.loop.close()
