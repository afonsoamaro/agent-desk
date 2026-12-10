"""Fakes for the CH57x pad shared by the driver, listener and remap tests."""

import threading
from collections.abc import Callable

from agent_desk.core.devices import DeviceInfo, Identity
from agent_desk.inputs.ch57x.driver import AttachHandler, DetachHandler, ValueHandler

PORT_A, PORT_B, PORT_C = 0x01100000, 0x00100000, 0x00200000
PAD = DeviceInfo(1, Identity(0x1189, 0x8890, location=PORT_A))
TWIN = DeviceInfo(2, Identity(0x1189, 0x8890, location=PORT_B))


def _on_thread(fn: Callable[[], None]) -> None:
    errors: list[BaseException] = []

    def call() -> None:
        try:
            fn()
        except BaseException as exc:  # a thread would swallow it and the test would pass
            errors.append(exc)

    t = threading.Thread(target=call)
    t.start()
    t.join()
    if errors:
        raise errors[0]


class FakeGuard:
    """Records what the driver asks to block: an identity, "clear" or "close"."""

    def __init__(self, fail: bool = False) -> None:
        self.calls: list[Identity | str] = []
        self._fail = fail

    def _record(self, call: Identity | str) -> None:
        self.calls.append(call)
        if self._fail:
            raise RuntimeError("guard")

    def block(self, identity: Identity) -> None:
        self._record(identity)

    def clear(self) -> None:
        self._record("clear")

    def close(self) -> None:
        self._record("close")


class FakeBackend:
    """Stands in for IOKit: tests push values from a thread of their own, like the real one.

    The devices in `devices` are attached as soon as the driver starts, like a pad that was
    already plugged in; `plug` and `unplug` change the set while it runs.
    """

    def __init__(self, devices: tuple[DeviceInfo, ...] = (PAD,)) -> None:
        self.devices = list(devices)
        self.on_value: ValueHandler | None = None
        self.on_attach: AttachHandler | None = None
        self.on_detach: DetachHandler | None = None
        self.started = 0
        self.stopped = 0

    def start(
        self,
        on_value: ValueHandler,
        on_attach: AttachHandler,
        on_detach: DetachHandler,
    ) -> None:
        self.on_value, self.on_attach, self.on_detach = on_value, on_attach, on_detach
        self.started += 1
        for device in self.devices:
            on_attach(device)

    def stop(self) -> None:
        self.stopped += 1

    def enumerate(self) -> list[DeviceInfo]:
        return list(self.devices)

    def plug(self, device: DeviceInfo) -> None:
        self.devices.append(device)
        attach = self.on_attach
        assert attach is not None
        _on_thread(lambda: attach(device))

    def unplug(self, device: DeviceInfo) -> None:
        self.devices.remove(device)
        detach = self.on_detach
        assert detach is not None
        _on_thread(lambda: detach(device.device_id))

    def press(
        self, page: int, usage: int, ts: float, value: int = 1, device: DeviceInfo = PAD
    ) -> None:
        on_value = self.on_value
        assert on_value is not None
        _on_thread(lambda: on_value(device.device_id, page, usage, value, ts))
