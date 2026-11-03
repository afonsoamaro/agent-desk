"""The CH57x input driver: turns the pad's HID values into generic inputs for the engine.

The device side is a `HidBackend` (on macOS, IOKit through ctypes; in tests, a fake), so the
mapping, the debounce, the permission check and the hand-off to the asyncio loop run on any OS.
Values arrive on the backend's own thread and are delivered on the loop thread.
"""

import asyncio
import contextlib
import enum
import logging
import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Protocol

from agent_desk.core.inputs import InputEvent, InputSink
from agent_desk.inputs.ch57x.usages import Debouncer, to_input

_log = logging.getLogger("agent_desk.inputs")


class Access(enum.Enum):
    GRANTED = "granted"
    DENIED = "denied"
    UNKNOWN = "unknown"  # the system has not been asked yet: opening would prompt or fail


class InputPermissionError(Exception):
    """The Input Monitoring permission is missing. `app` is what the user has to authorize."""

    def __init__(self, app: str) -> None:
        super().__init__(app)
        self.app = app

    def __reduce__(self) -> tuple[type[InputPermissionError], tuple[str]]:
        return (type(self), (self.app,))


def permission_app(env: Mapping[str, str] | None = None) -> str:
    """The app that owns the permission: the terminal running the daemon, else the interpreter."""
    e = os.environ if env is None else env
    return e.get("TERM_PROGRAM") or Path(sys.executable).name


# (usage page, usage, value, timestamp in seconds on a monotonic clock)
ValueHandler = Callable[[int, int, int, float], None]


class HidBackend(Protocol):
    """Reads the pad's HID values. Callbacks come from a thread of the backend's own."""

    def start(
        self,
        on_value: ValueHandler,
        on_attach: Callable[[], None],
        on_detach: Callable[[], None],
    ) -> None: ...

    def stop(self) -> None: ...


class Ch57xDriver:
    name = "ch57x"

    def __init__(
        self,
        backend: HidBackend,
        check_access: Callable[[], Access],
        env: Mapping[str, str] | None = None,
    ) -> None:
        self._backend = backend
        self._check_access = check_access
        self._env = env
        self._debounce = Debouncer()
        self._sink: InputSink | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def start(self, sink: InputSink) -> None:
        if self._sink is not None:
            return
        if self._check_access() is not Access.GRANTED:
            raise InputPermissionError(permission_app(self._env))
        self._loop = asyncio.get_running_loop()
        self._sink = sink
        self._debounce = Debouncer()
        self._backend.start(self._on_value, self._on_attach, self._on_detach)

    def stop(self) -> None:
        if self._sink is None:
            return
        self._sink = None  # first: nothing already queued on the loop is delivered
        self._backend.stop()

    # --- backend thread -------------------------------------------------------------------

    def _on_value(self, page: int, usage: int, value: int, ts: float) -> None:
        generic = to_input(page, usage, value)
        if generic is not None:
            self._to_loop(self._deliver, InputEvent(generic, ts))

    def _on_attach(self) -> None:
        self._to_loop(_log.info, "input device connected")

    def _on_detach(self) -> None:
        self._to_loop(_log.info, "input device disconnected")

    def _to_loop(self, fn: Callable[..., None], *args: object) -> None:
        loop = self._loop
        if loop is not None:
            with contextlib.suppress(RuntimeError):  # the loop closed while we were stopping
                loop.call_soon_threadsafe(fn, *args)

    # --- loop thread ----------------------------------------------------------------------

    def _deliver(self, event: InputEvent) -> None:
        sink = self._sink
        if sink is not None and self._debounce.accept(event.input, event.ts):
            sink.input(event)
