"""Print what the pad sends: `python -m agent_desk.inputs.ch57x [--raw]`.

The tool for the manual hardware check. Each press is one line with the generic input and the
milliseconds since the previous line. `--raw` prints every HID value (page, usage, value) before
the mapping, to see what a pad with an unknown map sends.
"""

import asyncio
import contextlib
import sys
import time
from collections.abc import Callable

from agent_desk.core.inputs import InputEvent
from agent_desk.inputs.ch57x.driver import Access, Ch57xDriver, HidBackend, ValueHandler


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


class _RawBackend:
    """Wraps a backend to print every HID value before the mapping sees it."""

    def __init__(self, inner: HidBackend) -> None:
        self._inner = inner

    def start(
        self,
        on_value: ValueHandler,
        on_attach: Callable[[], None],
        on_detach: Callable[[], None],
    ) -> None:
        def show(page: int, usage: int, value: int, ts: float) -> None:
            print(
                f"raw page=0x{page:02X} usage=0x{usage:02X} value={value} ts={ts:.4f}", flush=True
            )
            on_value(page, usage, value, ts)

        self._inner.start(show, on_attach, on_detach)

    def stop(self) -> None:
        self._inner.stop()


async def _main(raw: bool) -> int:
    if sys.platform != "darwin":
        print("this tool reads the pad through IOKit, which only exists on macOS", file=sys.stderr)
        return 1
    from agent_desk.inputs.ch57x.iokit import IOKitBackend, check_listen_access

    backend: HidBackend = IOKitBackend()
    if raw:
        backend = _RawBackend(backend)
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
