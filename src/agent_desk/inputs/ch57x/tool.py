"""Run `ch57x-keyboard-tool`, the external program that writes a map to the pad.

The argv is fixed and the YAML goes on stdin, so no text from the user or the config reaches the
command line. The product id is always pinned: without it the tool programs any CH57x model it
finds, including a different board plugged in next to the pad. The tool runs in its own session,
so a Ctrl+C in the terminal does not stop it halfway through a write.
"""

import re
import shutil
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from agent_desk.inputs.ch57x.usages import PRODUCT_ID, VENDOR_ID

NAME = "ch57x-keyboard-tool"
TESTED_VERSION = "1.7.0"
QUICK_TIMEOUT = 10.0
UPLOAD_TIMEOUT = 30.0

_VERSION = re.compile(r"ch57x-keyboard-tool (\d+\.\d+\.\d+)\n?")


@dataclass(frozen=True, slots=True)
class CompletedRun:
    returncode: int
    stdout: bytes
    stderr: bytes
    timed_out: bool = False
    interrupted: bool = False  # a Ctrl+C arrived while the tool ran; it was let finish


type Notify = Callable[[], None]


class Runner(Protocol):
    def __call__(
        self,
        argv: Sequence[str],
        stdin: bytes,
        timeout: float,
        /,
        on_interrupt: Notify | None = None,
    ) -> CompletedRun: ...


@dataclass(frozen=True, slots=True)
class ToolResult:
    ok: bool
    timed_out: bool
    output: str
    interrupted: bool = False


def run_process(
    argv: Sequence[str],
    stdin: bytes,
    timeout: float,
    /,
    on_interrupt: Notify | None = None,
) -> CompletedRun:
    """The production runner. A timeout kills the tool and is reported, never raised.

    A Ctrl+C does not stop the tool: `subprocess.run` would kill it halfway through a write, so
    this keeps waiting (telling `on_interrupt` each time) and reports `interrupted` at the end.
    """
    try:
        process = subprocess.Popen(
            list(argv),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except OSError as err:
        return CompletedRun(-1, b"", str(err).encode())
    deadline = time.monotonic() + timeout
    interrupted = False
    # Input may be given to the first call only; a later call keeps feeding what is left.
    send: bytes | None = stdin
    while True:
        try:
            pending, send = send, None
            out, errors = process.communicate(
                pending, timeout=max(0.0, deadline - time.monotonic())
            )
        except subprocess.TimeoutExpired:
            process.kill()
            out, errors = process.communicate()
            return CompletedRun(-1, out, errors, timed_out=True, interrupted=interrupted)
        except KeyboardInterrupt:
            interrupted = True
            if on_interrupt is not None:
                on_interrupt()
            continue
        return CompletedRun(process.returncode, out, errors, interrupted=interrupted)


def find_tool(env: Mapping[str, str]) -> Path | None:
    """The tool on the PATH given, or None. No PATH means not found, never the process's own."""
    search = env.get("PATH")
    if not search:
        return None
    found = shutil.which(NAME, path=search)
    return Path(found) if found else None


class Tool:
    def __init__(self, path: Path, run: Runner = run_process) -> None:
        self.path = path
        self._run = run

    def _call(
        self,
        args: Sequence[str],
        stdin: bytes,
        timeout: float,
        on_interrupt: Notify | None = None,
    ) -> ToolResult:
        done = self._run([str(self.path), *args], stdin, timeout, on_interrupt=on_interrupt)
        output = (done.stdout + done.stderr).decode("utf-8", errors="replace")
        ok = done.returncode == 0 and not done.timed_out
        return ToolResult(ok, done.timed_out, output, done.interrupted)

    def version(self) -> str | None:
        """The version the tool reports, or None when it does not say in the expected form."""
        result = self._call(["--version"], b"", QUICK_TIMEOUT)
        if not result.ok:
            return None
        match = _VERSION.fullmatch(result.output)
        return match.group(1) if match else None

    def validate(self, yaml: str) -> ToolResult:
        return self._call(["validate"], yaml.encode(), QUICK_TIMEOUT)

    def upload(self, yaml: str, on_interrupt: Notify | None = None) -> ToolResult:
        """Write the map. A Ctrl+C meanwhile calls `on_interrupt` and lets the write finish."""
        device = ["--vendor-id", str(VENDOR_ID), "--product-id", str(PRODUCT_ID)]
        return self._call([*device, "upload"], yaml.encode(), UPLOAD_TIMEOUT, on_interrupt)
