"""Keep the pad's keys from reaching the app in focus, through macOS's `hidutil`.

The pad is read with a shared open, so its keys still reach every app. A `UserKeyMapping` set on
that one device turns its six keys into "no key" in the event system, while IOKit readers (the
daemon) keep receiving them. It needs no root and dies with the connection: a replugged pad
comes back without it, so it is set again on every attach. A daemon that is killed leaves it
in place until the pad is replugged.

The argv is fixed and only ever names one device. `hidutil` exits 0 even when nothing matches,
so success is read back from the device and never taken from the exit code.
"""

import json
import logging
import queue
import re
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from agent_desk.core.devices import Identity
from agent_desk.executable import UnsafeExecutable, check_not_replaceable
from agent_desk.inputs.ch57x.maps import AGENT_DESK
from agent_desk.inputs.ch57x.tool import Runner, run_process

_log = logging.getLogger("agent_desk.inputs")

HIDUTIL = Path("/usr/bin/hidutil")
TIMEOUT = 2.0
CLOSE_TIMEOUT = 5.0
NO_KEY = 0x700000000
# The pad's HID services show up one by one after the attach, and a mapping only lands on those
# present: set it again after these pauses, in seconds.
RETRIES = (0.5, 1.5)

_SOURCES = frozenset((page << 32) | usage for _, page, usage in AGENT_DESK.expected())
_ROW = re.compile(r"^[0-9a-f]+\s+UserKeyMapping\s", re.MULTILINE)
_PAIR = re.compile(
    r"HIDKeyboardModifierMappingDst = (\d+);\s*HIDKeyboardModifierMappingSrc = (\d+);"
)


class KeyGuard(Protocol):
    """Blocks one pad's keys at a time. `block` and `clear` return at once, in order."""

    def block(self, identity: Identity) -> None: ...

    def clear(self) -> None: ...

    def close(self) -> None:
        """Unblock whatever is blocked and wait, for a bounded time, until it is done."""


def matching_json(identity: Identity) -> str:
    """The one device `hidutil` may touch, by everything known about it."""
    fields: dict[str, int | str] = {
        "VendorID": identity.vendor_id,
        "ProductID": identity.product_id,
    }
    if identity.location is not None:
        fields["LocationID"] = identity.location
    if identity.serial is not None:
        fields["SerialNumber"] = identity.serial
    return json.dumps(fields, separators=(",", ":"))


def mapping_json(block: bool) -> str:
    pairs = [
        {"HIDKeyboardModifierMappingSrc": source, "HIDKeyboardModifierMappingDst": NO_KEY}
        for source in (sorted(_SOURCES) if block else ())
    ]
    return json.dumps({"UserKeyMapping": pairs}, separators=(",", ":"))


def is_blocked(output: str) -> bool:
    """Whether `--get UserKeyMapping` shows all six keys blocked on every service it lists."""
    services = _ROW.split(output)[1:]
    return bool(services) and all(
        {int(src) for dst, src in _PAIR.findall(text) if int(dst) == NO_KEY} >= _SOURCES
        for text in services
    )


class HidutilGuard:
    """The macOS `KeyGuard`. One thread makes every call, so the event loop never waits on it."""

    def __init__(
        self,
        run: Runner = run_process,
        check: Callable[[Path], None] = check_not_replaceable,
        retries: tuple[float, ...] = RETRIES,
        close_timeout: float = CLOSE_TIMEOUT,
    ) -> None:
        self._run = run
        self._check = check
        self._retries = retries
        self._close_timeout = close_timeout
        self._worker: _Worker | None = None

    def block(self, identity: Identity) -> None:
        if self._worker is None:
            self._worker = _Worker(self._run, self._check, self._retries)
            self._worker.start()
        self._worker.requests.put(identity)

    def clear(self) -> None:
        if self._worker is not None:
            self._worker.requests.put(None)

    def close(self) -> None:
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.requests.put(_STOP)
            worker.join(self._close_timeout)


class _Stop:
    pass


_STOP = _Stop()


class _Worker(threading.Thread):
    def __init__(
        self, run: Runner, check: Callable[[Path], None], retries: tuple[float, ...]
    ) -> None:
        super().__init__(name="agent-desk-key-guard", daemon=True)
        self.requests: queue.SimpleQueue[Identity | None | _Stop] = queue.SimpleQueue()
        self._hidutil_run = run
        self._check = check
        self._retries = retries
        self._warned = False

    def run(self) -> None:
        blocked: Identity | None = None
        pauses: list[float] = []
        while True:
            try:
                request = self.requests.get(timeout=pauses[0] if pauses else None)
            except queue.Empty:
                pauses.pop(0)
            else:
                wanted = None if isinstance(request, _Stop) else request
                if blocked is not None and blocked != wanted:
                    self._hidutil(blocked, "--set", mapping_json(False))
                if isinstance(request, _Stop):
                    return
                blocked = wanted
                pauses = list(self._retries) if blocked is not None else []
            if blocked is not None:
                self._apply(blocked, last=not pauses)

    def _apply(self, identity: Identity, *, last: bool) -> None:
        shown = None
        if self._hidutil(identity, "--set", mapping_json(True)) is not None:
            shown = self._hidutil(identity, "--get", "UserKeyMapping")
        if shown is not None and is_blocked(shown):
            self._warned = False
        elif last and not self._warned:
            self._warned = True
            _log.warning("could not block the pad's keys: they still reach the app in focus")

    def _hidutil(self, identity: Identity, *args: str) -> str | None:
        """What `hidutil` printed, or None when it could not run or failed."""
        argv = [str(HIDUTIL), "property", "--matching", matching_json(identity), *args]
        try:
            self._check(HIDUTIL)
            done = self._hidutil_run(argv, b"", TIMEOUT)
        except UnsafeExecutable:
            return None
        except Exception:  # the thread must outlive any surprise: the next replug tries again
            _log.warning("hidutil could not be run")
            return None
        if done.returncode != 0 or done.timed_out:
            return None
        return done.stdout.decode("utf-8", errors="replace")
