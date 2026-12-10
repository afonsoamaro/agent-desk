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

from agent_desk.core.devices import (
    Candidate,
    DeviceInfo,
    Identity,
    Status,
    match,
    needs_location,
)
from agent_desk.core.inputs import InputEvent, InputSink
from agent_desk.inputs.ch57x.block import KeyGuard
from agent_desk.inputs.ch57x.usages import Debouncer, to_input

_log = logging.getLogger("agent_desk.inputs")


class Access(enum.Enum):
    GRANTED = "granted"
    DENIED = "denied"
    UNKNOWN = "unknown"  # the system has not been asked yet: opening would prompt or fail


class InputPermissionError(Exception):
    """The Input Monitoring permission is missing. `app` is what the user has to authorize;
    `access` says whether the system refused it (`DENIED`) or was never asked (`UNKNOWN`)."""

    def __init__(self, app: str, access: Access = Access.DENIED) -> None:
        super().__init__(app)
        self.app = app
        self.access = access

    def __reduce__(self) -> tuple[type[InputPermissionError], tuple[str, Access]]:
        return (type(self), (self.app, self.access))


def permission_app(env: Mapping[str, str] | None = None) -> str:
    """The app that owns the permission: the terminal running the daemon, else the interpreter."""
    e = os.environ if env is None else env
    return e.get("TERM_PROGRAM") or Path(sys.executable).name


# (device id, usage page, usage, value, timestamp in seconds on a monotonic clock)
ValueHandler = Callable[[int, int, int, int, float], None]
AttachHandler = Callable[[DeviceInfo], None]
DetachHandler = Callable[[int], None]  # the device id given on attach

DEFAULT_NAME = "CH57x"


class HidBackend(Protocol):
    """Reads the pads' HID values. Callbacks come from a thread of the backend's own.

    One physical pad is one device, whatever number of HID interfaces it has: `on_attach` fires
    once per pad with an opaque `device_id`, and every value carries the id of the pad it came
    from. `enumerate` lists the pads present now, without starting anything.
    """

    def start(
        self,
        on_value: ValueHandler,
        on_attach: AttachHandler,
        on_detach: DetachHandler,
    ) -> None: ...

    def stop(self) -> None: ...

    def enumerate(self) -> list[DeviceInfo]: ...


class Ch57xDriver:
    """Listens to one pad: the selected one, or the only one present when nothing is selected.

    Two pads that could both be the selected one (or two pads and no selection) mean listening
    to neither: a second pad plugged in later never takes over the first one's role.

    With a `guard`, the keys of the pad listened to are kept from the app in focus.
    """

    name = "ch57x"

    def __init__(
        self,
        backend: HidBackend,
        check_access: Callable[[], Access],
        env: Mapping[str, str] | None = None,
        request_access: Callable[[], bool] | None = None,
        guard: KeyGuard | None = None,
    ) -> None:
        self._backend = backend
        self._check_access = check_access
        self._request_access = request_access
        self._guard = guard
        self._blocked: Identity | None = None
        self._env = env
        self._debounce = Debouncer()
        self._sink: InputSink | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._selected: Identity | None = None
        self._present: dict[int, DeviceInfo] = {}
        self._active: int | None = None
        self._ambiguous = False

    def start(self, sink: InputSink) -> None:
        if self._sink is not None:
            return
        access = self._check_access()
        # Asking registers this binary in the Input Monitoring list, so the user can switch it on
        # there (a LaunchAgent has no terminal that would hold the grant instead).
        asking = access is Access.UNKNOWN and self._request_access is not None
        if asking and self._request_access is not None and self._request_access():
            access = Access.GRANTED
        if access is not Access.GRANTED:
            raise InputPermissionError(permission_app(self._env), access)
        self._loop = asyncio.get_running_loop()
        self._sink = sink
        self._debounce = Debouncer()
        self._present = {}
        self._active = None
        self._ambiguous = False
        self._backend.start(self._on_value, self._on_attach, self._on_detach)

    def stop(self) -> None:
        if self._sink is None:
            return
        self._sink = None  # first: nothing already queued on the loop is delivered
        self._backend.stop()
        self._blocked = None
        if self._guard is not None:
            try:
                self._guard.close()
            except Exception:
                _log.warning("the pad's keys could not be unblocked")

    def select(self, identity: Identity | None) -> None:
        """Listen to `identity` from now on (None: the only pad present). Loop thread only."""
        if identity != self._selected:
            self._selected = identity
            self._rematch()

    def candidates(self, selected: Identity | None) -> list[Candidate]:
        """The pads present now, for `agent-desk devices`. Starts nothing."""
        granted = self._check_access() is Access.GRANTED
        found = self._backend.enumerate()
        identities = [d.identity for d in found]
        chosen = match(selected, identities).identity if selected is not None else None
        out: list[Candidate] = []
        for device in found:
            note: str | None = None
            if not granted:
                status: Status = "unsupported"
                note = "devices.note.permission"
            elif device.identity == chosen:
                status = "selected"
            else:
                status = "available"
                if needs_location(device.identity, identities):
                    note = "devices.note.ambiguous"
            name = device.name or DEFAULT_NAME
            out.append(Candidate(device.identity, name, self.name, "pad", status, note))
        return out

    # --- backend thread -------------------------------------------------------------------

    def _on_value(self, device_id: int, page: int, usage: int, value: int, ts: float) -> None:
        generic = to_input(page, usage, value)
        if generic is not None:
            self._to_loop(self._deliver, device_id, InputEvent(generic, ts))

    def _on_attach(self, device: DeviceInfo) -> None:
        self._to_loop(self._attached, device)

    def _on_detach(self, device_id: int) -> None:
        self._to_loop(self._detached, device_id)

    def _to_loop(self, fn: Callable[..., None], *args: object) -> None:
        loop = self._loop
        if loop is not None:
            with contextlib.suppress(RuntimeError):  # the loop closed while we were stopping
                loop.call_soon_threadsafe(fn, *args)

    # --- loop thread ----------------------------------------------------------------------

    def _attached(self, device: DeviceInfo) -> None:
        self._present[device.device_id] = device
        _log.info("input device connected")
        self._rematch(arrived=device.device_id)

    def _detached(self, device_id: int) -> None:
        if self._present.pop(device_id, None) is not None:
            _log.info("input device disconnected")
            self._rematch()

    def _rematch(self, arrived: int | None = None) -> None:
        devices = list(self._present.values())
        active: int | None = None
        ambiguous = False
        if self._selected is None:
            if len(devices) == 1:
                active = devices[0].device_id
            ambiguous = len(devices) > 1
        else:
            found = match(self._selected, [d.identity for d in devices])
            ambiguous = found.kind == "ambiguous"
            if found.identity is not None:
                active = next(d.device_id for d in devices if d.identity == found.identity)
        if ambiguous and not self._ambiguous:
            _log.warning("two pads could be the selected one: listening to neither")
        self._ambiguous = ambiguous
        self._active = active
        self._guard_active(arrived)

    def _guard_active(self, arrived: int | None) -> None:
        """Block the keys of the active pad only. A pad that just `arrived` lost its block with
        the old connection, so it is blocked again even when it is the same one."""
        if self._guard is None or self._sink is None:  # nothing may be blocked after a stop
            return
        target = None if self._active is None else self._present[self._active].identity
        if target == self._blocked and (target is None or arrived != self._active):
            return
        self._blocked = target
        try:
            if target is None:
                self._guard.clear()
            else:
                self._guard.block(target)
        except Exception:  # reading the pad matters more than blocking its keys
            _log.warning("the pad's keys could not be blocked")

    def _deliver(self, device_id: int, event: InputEvent) -> None:
        sink = self._sink
        if sink is None or device_id != self._active:
            return
        if self._debounce.accept(event.input, event.ts):
            sink.input(event)
