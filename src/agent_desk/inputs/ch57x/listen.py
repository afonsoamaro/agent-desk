"""A short-lived listener for commands that ask the user to press the pad (remap, setup).

It reads the same backend as the driver, with no asyncio loop: each press goes on a thread-safe
queue that the command reads with a timeout. A press of a usage the driver does not know still
arrives (with `input=None`), so a pad with somebody else's map is still seen.
"""

import queue
import threading
from dataclasses import dataclass
from types import TracebackType

from agent_desk.core.devices import DeviceInfo
from agent_desk.core.inputs import GenericInput
from agent_desk.inputs.ch57x.driver import HidBackend
from agent_desk.inputs.ch57x.maps import MapKind, kind_of
from agent_desk.inputs.ch57x.usages import KEYBOARD_PAGE, Debouncer, to_input

# The pad reports every press twice more as array bookkeeping: usage 0 with value 1, and the
# array element (usage 0xFFFFFFFF, value equal to the key's usage). Neither is a key, and neither
# are the keyboard page's rollover and error codes (1 to 3).
_MAX_USAGE = 0xFFFF
_KEYBOARD_ERRORS = 3


@dataclass(frozen=True, slots=True)
class Press:
    device: DeviceInfo | None  # None when the value came from a device not seen attaching
    page: int
    usage: int
    input: GenericInput | None
    kind: MapKind
    ts: float


def _is_key(page: int, usage: int, value: int) -> bool:
    if value != 1 or not 0 < usage <= _MAX_USAGE:
        return False
    return not (page == KEYBOARD_PAGE and usage <= _KEYBOARD_ERRORS)


class PadListener:
    def __init__(self, backend: HidBackend) -> None:
        self._backend = backend
        self._presses: queue.Queue[Press] = queue.Queue()
        self._devices: dict[int, DeviceInfo] = {}
        self._lock = threading.Lock()
        self._debounce = Debouncer()
        self._running = False

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            self._running = True
        self._backend.start(self._on_value, self._on_attach, self._on_detach)

    def stop(self) -> None:
        with self._lock:
            if not self._running:
                return
            self._running = False
        self._backend.stop()

    def __enter__(self) -> PadListener:
        self.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.stop()

    def devices(self) -> list[DeviceInfo]:
        with self._lock:
            return list(self._devices.values())

    def next_press(self, timeout: float) -> Press | None:
        try:
            return self._presses.get(timeout=timeout)
        except queue.Empty:
            return None

    def _on_attach(self, device: DeviceInfo) -> None:
        with self._lock:
            self._devices[device.device_id] = device

    def _on_detach(self, device_id: int) -> None:
        with self._lock:
            self._devices.pop(device_id, None)

    def _on_value(self, device_id: int, page: int, usage: int, value: int, ts: float) -> None:
        if not _is_key(page, usage, value):
            return
        generic = to_input(page, usage, value)
        with self._lock:
            if not self._running:
                return
            device = self._devices.get(device_id)
            # The firmware doubles a report about 16 ms apart; known controls are debounced like
            # the driver does. An unknown usage has no control to debounce on.
            if generic is not None and not self._debounce.accept(generic, ts):
                return
        self._presses.put(Press(device, page, usage, generic, kind_of(page, usage), ts))
