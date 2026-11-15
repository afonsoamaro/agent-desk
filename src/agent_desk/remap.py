"""`agent-desk remap`: write one of the two maps to the pad, then check every control arrives.

The write changes what the pad types into every app, so it is gated like an install: the daemon
must be stopped (the check presses every key, and a running daemon would read them too), the tool
must be one nobody else can replace, the map must validate, the person must be able to read the
pad and have exactly one plugged in, and they say yes to a table of what will be written. Every
refusal prints one message and returns an outcome; nothing here raises for an expected failure.

`remap_pad` and `verify_controls` are also what `setup` (FN-10) calls.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from agent_desk.console import Console
from agent_desk.core.devices import DeviceInfo
from agent_desk.core.inputs import GenericInput
from agent_desk.inputs.ch57x.driver import Access
from agent_desk.inputs.ch57x.listen import PadListener, Press
from agent_desk.inputs.ch57x.maps import MapName
from agent_desk.inputs.ch57x.tool import Tool

VERIFY_TIMEOUT = 20.0
ATTACH_WAIT = 3.0


class RemapOutcome(StrEnum):
    VERIFIED = "verified"
    WRITTEN_UNVERIFIED = "written_unverified"
    LEAKS = "leaks"
    DRY_RUN_OK = "dry_run_ok"
    DECLINED = "declined"
    TOOL_MISSING = "tool_missing"
    TOOL_UNSAFE = "tool_unsafe"
    INVALID = "invalid"
    UPLOAD_FAILED = "upload_failed"
    NO_PAD = "no_pad"
    SEVERAL_PADS = "several_pads"
    DAEMON_RUNNING = "daemon_running"
    NO_PERMISSION = "no_permission"
    NO_TERMINAL = "no_terminal"


def exit_code(outcome: RemapOutcome) -> int:
    """0 only when the pad was checked, or the map validated in a dry run. Declining is 1 too,
    so a script can tell that nothing was written."""
    return 0 if outcome in (RemapOutcome.VERIFIED, RemapOutcome.DRY_RUN_OK) else 1


@dataclass(frozen=True, slots=True)
class RemapDeps:
    """Everything `remap_pad` touches outside itself, so no test reaches the real tool or pad."""

    tool: Tool | None  # None: not found on PATH
    tool_unsafe: bool  # found, but its file or a folder above it is open to other users
    pads: Callable[[], list[DeviceInfo]]  # the pads plugged in now (opens nothing)
    listener: Callable[[], PadListener]  # a new, not yet started listener
    access: Callable[[], Access]  # the Input Monitoring permission
    daemon_running: Callable[[], bool]
    app: str  # the app to name in the permission message
    keymap_file: Callable[[MapName], str]  # the shipped YAML, for the manual command


@dataclass(frozen=True, slots=True)
class VerifyResult:
    status: Literal["ok", "mismatch", "timeout"]
    expected: GenericInput | None = None  # the control being asked for when it stopped
    got: Press | None = None  # the press that did not match


def default_deps(env: Mapping[str, str]) -> RemapDeps:
    """The real tool, pad and daemon probe. Off macOS no backend enumerates pads, so `no_pad`."""
    raise NotImplementedError


def verify_controls(
    listener: PadListener,
    console: Console,
    expected: tuple[tuple[GenericInput, int, int], ...],
    loc: str,
    *,
    timeout: float = VERIFY_TIMEOUT,
) -> VerifyResult:
    """Ask for each control in order and wait for it from the pad.

    A press with the expected page and usage confirms the control; a repeat of a control already
    confirmed is ignored (a held key repeats); any other press stops with `mismatch`. Nothing in
    `timeout` seconds stops with `timeout`. The listener must already be started.
    """
    raise NotImplementedError


def remap_pad(
    target: MapName,
    console: Console,
    deps: RemapDeps,
    loc: str,
    *,
    dry_run: bool = False,
) -> RemapOutcome:
    """Write `target` to the pad and check it. The order of the gates:

    1. the daemon is not running (`daemon_running`);
    2. the tool is found (`tool_missing`) and safe to run (`tool_unsafe`);
    3. the map validates (`invalid`); a dry run stops here (`dry_run_ok`);
    4. the pad can be read (`no_permission`);
    5. exactly one pad is plugged in (`no_pad`, `several_pads`);
    6. a terminal (`no_terminal`) and a yes to the table, default No (`declined`);
    7. the upload, with one offered retry (`upload_failed`);
    8. the check of the six controls (`verified`, `written_unverified`), and for the agent-desk
       map the question whether anything happened on the Mac (`leaks`).

    The caller holds no listener open: this opens its own after the upload and closes it.
    """
    raise NotImplementedError
