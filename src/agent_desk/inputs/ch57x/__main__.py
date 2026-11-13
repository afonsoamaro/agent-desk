"""Print what the pad sends: `python -m agent_desk.inputs.ch57x [--raw]`.

The tool for the manual hardware check. Each press is one line with the generic input and the
milliseconds since the previous line. `--raw` prints every HID value (page, usage, value) before
the mapping, to see what a pad with an unknown map sends.
"""

import asyncio
import contextlib
import sys
import time

from agent_desk.core.devices import DeviceInfo
from agent_desk.core.inputs import InputEvent
from agent_desk.inputs.ch57x.driver import (
    Access,
    AttachHandler,
    Ch57xDriver,
    DetachHandler,
    HidBackend,
    ValueHandler,
)
from agent_desk.safe_text import visible


def describe(device: DeviceInfo) -> str:
    identity = device.identity
    serial = visible(identity.serial, 64) if identity.serial is not None else "-"
    location = f"0x{identity.location:08x}" if identity.location is not None else "-"
    return f"device {identity.id_text()} serial {serial} location {location}"


class _Printer:
    def __init__(self) -> None:
        self._last = time.monotonic()

    def input(self, event: InputEvent) -> None:
        now = time.monotonic()
        # `ts` is on the same clock as `time.monotonic()` on macOS: the gap is device to delivery.
        lag = (now - event.ts) * 1000
        gap = (now - self._last) * 1000
        print(f"{event.input:<11} +{gap:7.1f} ms  lag {lag:5.1f} ms", flush=True)
        self._last = now


class _ShowingBackend:
    """Wraps a backend to print each pad that connects and, with `raw`, every HID value."""

    def __init__(self, inner: HidBackend, raw: bool) -> None:
        self._inner = inner
        self._raw = raw

    def start(
        self,
        on_value: ValueHandler,
        on_attach: AttachHandler,
        on_detach: DetachHandler,
    ) -> None:
        def show(device_id: int, page: int, usage: int, value: int, ts: float) -> None:
            if self._raw:
                print(
                    f"raw page=0x{page:02X} usage=0x{usage:02X} value={value} ts={ts:.4f}",
                    flush=True,
                )
            on_value(device_id, page, usage, value, ts)

        def attached(device: DeviceInfo) -> None:
            print(f"connected: {describe(device)}", flush=True)
            on_attach(device)

        self._inner.start(show, attached, on_detach)

    def stop(self) -> None:
        self._inner.stop()

    def enumerate(self) -> list[DeviceInfo]:
        return self._inner.enumerate()


async def _main(raw: bool) -> int:
    if sys.platform != "darwin":
        print("this tool reads the pad through IOKit, which only exists on macOS", file=sys.stderr)
        return 1
    from agent_desk.inputs.ch57x.iokit import IOKitBackend, check_listen_access

    backend = _ShowingBackend(IOKitBackend(), raw)
    access = check_listen_access()
    print(f"input monitoring: {access.value}", flush=True)
    driver = Ch57xDriver(
        backend, lambda: access if access is not Access.UNKNOWN else Access.GRANTED
    )
    driver.start(_Printer())
    print("press the keys and turn the knob (Ctrl+C to stop)", flush=True)
    try:
        await asyncio.Event().wait()
    finally:
        driver.stop()
    return 0


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        sys.exit(asyncio.run(_main("--raw" in sys.argv[1:])))
