"""Run `ch57x-keyboard-tool`, the external program that writes a map to the pad.

The argv is fixed and the YAML goes on stdin, so no text from the user or the config reaches the
command line. The product id is always pinned: without it the tool programs any CH57x model it
finds, including a different board plugged in next to the pad. The tool runs in its own session,
so a Ctrl+C in the terminal does not stop it halfway through a write.
"""

import re
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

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


type Runner = Callable[[Sequence[str], bytes, float], CompletedRun]


@dataclass(frozen=True, slots=True)
class ToolResult:
    ok: bool
    timed_out: bool
    output: str


def run_process(argv: Sequence[str], stdin: bytes, timeout: float) -> CompletedRun:
    """The production runner. A timeout kills the tool and is reported, never raised."""
    try:
        done = subprocess.run(
            list(argv),
            input=stdin,
            capture_output=True,
            timeout=timeout,
            check=False,
            start_new_session=True,
        )
    except subprocess.TimeoutExpired as expired:
        # subprocess.run already killed and reaped the child before raising.
        return CompletedRun(-1, expired.stdout or b"", expired.stderr or b"", timed_out=True)
    except OSError as err:
        return CompletedRun(-1, b"", str(err).encode(), timed_out=False)
    return CompletedRun(done.returncode, done.stdout, done.stderr)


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

    def _call(self, args: Sequence[str], stdin: bytes, timeout: float) -> ToolResult:
        done = self._run([str(self.path), *args], stdin, timeout)
        output = (done.stdout + done.stderr).decode("utf-8", errors="replace")
        return ToolResult(done.returncode == 0 and not done.timed_out, done.timed_out, output)

    def version(self) -> str | None:
        """The version the tool reports, or None when it does not say in the expected form."""
        result = self._call(["--version"], b"", QUICK_TIMEOUT)
        if not result.ok:
            return None
        match = _VERSION.fullmatch(result.output)
        return match.group(1) if match else None

    def validate(self, yaml: str) -> ToolResult:
        return self._call(["validate"], yaml.encode(), QUICK_TIMEOUT)

    def upload(self, yaml: str) -> ToolResult:
        device = ["--vendor-id", str(VENDOR_ID), "--product-id", str(PRODUCT_ID)]
        return self._call([*device, "upload"], yaml.encode(), UPLOAD_TIMEOUT)
