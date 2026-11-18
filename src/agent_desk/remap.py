"""`agent-desk remap`: write one of the two maps to the pad, then check every control arrives.

The write changes what the pad types into every app, so it is gated like an install: the daemon
must be stopped (the check presses every key, and a running daemon would read them too), the tool
must be one nobody else can replace, the map must validate, the person must be able to read the
pad and have exactly one plugged in, and they say yes to a table of what will be written. Every
refusal prints one message and returns an outcome; nothing here raises for an expected failure.

`remap_pad` and `verify_controls` are also what `setup` (FN-10) calls.
"""

import logging
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from importlib.resources import files
from typing import Literal

from agent_desk import paths
from agent_desk.console import Console, PressSource
from agent_desk.core.devices import DeviceInfo
from agent_desk.core.inputs import GenericInput
from agent_desk.daemon.transport import is_running
from agent_desk.executable import UnsafeExecutable, check_not_replaceable
from agent_desk.i18n import t
from agent_desk.inputs.ch57x.driver import (
    Access,
    AttachHandler,
    DetachHandler,
    HidBackend,
    ValueHandler,
    permission_app,
)
from agent_desk.inputs.ch57x.listen import PadListener, Press
from agent_desk.inputs.ch57x.maps import AGENT_DESK, MapName, PadMap, by_name, kind_of, render_yaml
from agent_desk.inputs.ch57x.tool import TESTED_VERSION, Tool, ToolResult, find_tool
from agent_desk.safe_text import visible

VERIFY_TIMEOUT = 20.0
ATTACH_WAIT = 3.0
OUTPUT_CHARS = 2000
OUTPUT_LINES = 20

_log = logging.getLogger(__name__)

_CONTROL_KEYS: dict[GenericInput, str] = {
    "key1": "remap.control.key1",
    "key2": "remap.control.key2",
    "key3": "remap.control.key3",
    "knob_ccw": "remap.control.knobCcw",
    "knob_cw": "remap.control.knobCw",
    "knob_press": "remap.control.knobPress",
}

_TURNS: frozenset[GenericInput] = frozenset({"knob_ccw", "knob_cw"})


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


class _NoBackend:
    """Off macOS no backend reads pads yet: nothing attaches and nothing is enumerated."""

    def start(
        self, on_value: ValueHandler, on_attach: AttachHandler, on_detach: DetachHandler
    ) -> None:
        return None

    def stop(self) -> None:
        return None

    def enumerate(self) -> list[DeviceInfo]:
        return []


def _keymap_file(name: MapName) -> str:
    return str(files("agent_desk.inputs.ch57x").joinpath("keymaps", f"{name}.yaml"))


def default_deps(env: Mapping[str, str]) -> RemapDeps:
    """The real tool, pad and daemon probe. Off macOS no backend enumerates pads, so `no_pad`."""
    path = find_tool(env)
    unsafe = False
    if path is not None:
        try:
            check_not_replaceable(path)
        except UnsafeExecutable:
            unsafe = True
    backend: Callable[[], HidBackend] = _NoBackend
    access: Callable[[], Access] = lambda: Access.GRANTED  # noqa: E731
    if sys.platform == "darwin":
        from agent_desk.inputs.ch57x.iokit import IOKitBackend, check_listen_access

        backend, access = IOKitBackend, check_listen_access
    return RemapDeps(
        tool=Tool(path) if path is not None else None,
        tool_unsafe=unsafe,
        pads=lambda: backend().enumerate(),
        listener=lambda: PadListener(backend()),
        access=access,
        daemon_running=lambda: is_running(paths.socket_path(env)),
        app=permission_app(env),
        keymap_file=_keymap_file,
    )


def control_name(control: GenericInput, loc: str) -> str:
    """The name of a control as the person reads it ("key 1", "knob left")."""
    return t(_CONTROL_KEYS[control], loc)


def _say_output(console: Console, output: str) -> None:
    """Another program's output: escaped, capped, never logged."""
    for line in visible(output, OUTPUT_CHARS, keep_newlines=True).splitlines()[:OUTPUT_LINES]:
        console.say(f"  {line}")


def _say_table(console: Console, pad_map: PadMap, loc: str) -> None:
    console.say(t("remap.table.header", loc, map=pad_map.name))
    for control, token in pad_map.controls():
        key = token.upper() if pad_map is AGENT_DESK else t("remap.kind.media", loc, name=token)
        console.say(t("remap.table.row", loc, control=control_name(control, loc), name=key))


def _say_mismatch(
    console: Console, want: tuple[GenericInput, int, int], got: Press, loc: str
) -> None:
    control, page, usage = want
    expected_kind = kind_of(page, usage)
    if got.kind not in (expected_kind, "unknown"):
        console.say(t("remap.verify.otherMap", loc, kind=t(f"remap.kindName.{got.kind}", loc)))
        return
    got_name = control_name(got.input, loc) if got.input else t("remap.verify.unknownKey", loc)
    console.say(t("remap.verify.mismatch", loc, expected=control_name(control, loc), got=got_name))


def verify_controls(
    listener: PressSource,
    console: Console,
    expected: tuple[tuple[GenericInput, int, int], ...],
    loc: str,
    *,
    timeout: float = VERIFY_TIMEOUT,
) -> VerifyResult:
    """Ask for each control in order and wait for it from the pad.

    A press with the expected page and usage confirms the control; a repeat of a control already
    confirmed is ignored (a held key repeats); any other press stops with `mismatch`. Nothing in
    `timeout` seconds stops with `timeout`. The listener must already be started. The terminal's
    echo is off meanwhile, so what the pad types does not land between the lines.
    """
    with console.hide_typing():
        return _verify(listener, console, expected, loc, timeout)


def _verify(
    listener: PressSource,
    console: Console,
    expected: tuple[tuple[GenericInput, int, int], ...],
    loc: str,
    timeout: float,
) -> VerifyResult:
    confirmed: set[tuple[int, int]] = set()
    for want in expected:
        control, page, usage = want
        ask = "remap.verify.turn" if control in _TURNS else "remap.verify.press"
        console.say(t(ask, loc, control=control_name(control, loc)))
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            press = listener.next_press(remaining) if remaining > 0 else None
            if press is None:
                if time.monotonic() < deadline:
                    continue
                console.say(t("remap.verify.timeout", loc, control=control_name(control, loc)))
                return VerifyResult("timeout", control)
            if (press.page, press.usage) == (page, usage):
                console.say(t("remap.verify.ok", loc, control=control_name(control, loc)))
                confirmed.add((page, usage))
                break
            if (press.page, press.usage) in confirmed:
                continue
            _say_mismatch(console, want, press, loc)
            return VerifyResult("mismatch", control, press)
    console.say(t("remap.verify.done", loc))
    return VerifyResult("ok")


def _gate(
    target: MapName, console: Console, deps: RemapDeps, loc: str, dry_run: bool
) -> RemapOutcome | Tool:
    """Steps 1 to 5: every check that needs no answer. Returns the tool when all pass."""
    if deps.daemon_running():
        console.say(t("remap.daemonRunning", loc))
        return RemapOutcome.DAEMON_RUNNING
    tool = deps.tool
    if tool is None:
        console.say(t("remap.toolMissing", loc))
        return RemapOutcome.TOOL_MISSING
    if deps.tool_unsafe:
        console.say(t("remap.toolUnsafe", loc, path=visible(str(tool.path))))
        return RemapOutcome.TOOL_UNSAFE
    version = tool.version()
    if version is not None and version != TESTED_VERSION:
        console.say(t("remap.toolVersion", loc, version=version, tested=TESTED_VERSION))
    checked = tool.validate(render_yaml(by_name(target)))
    if not checked.ok:
        console.say(t("remap.invalid", loc))
        _say_output(console, checked.output)
        return RemapOutcome.INVALID
    if dry_run:
        _say_table(console, by_name(target), loc)
        console.say(t("remap.dryRunOk", loc))
        return RemapOutcome.DRY_RUN_OK
    if deps.access() is not Access.GRANTED:
        console.say(t("input.permissionMissing", loc, app=deps.app))
        return RemapOutcome.NO_PERMISSION
    pads = deps.pads()
    if not pads:
        console.say(t("remap.noPad", loc))
        return RemapOutcome.NO_PAD
    if len(pads) > 1:
        console.say(t("remap.severalPads", loc, count=len(pads)))
        return RemapOutcome.SEVERAL_PADS
    return tool


def _upload(
    tool: Tool, yaml: str, console: Console, deps: RemapDeps, target: MapName, loc: str
) -> ToolResult:
    """One write, and one offered retry: every upload rewrites every binding, so a retry repairs
    a write that stopped halfway."""
    for attempt in range(2):
        console.say(t("remap.uploading", loc))
        result = tool.upload(yaml, on_interrupt=lambda: console.say(t("remap.waitForUpload", loc)))
        if result.ok:
            _log.info("pad remap uploaded")
            return result
        _log.info("pad remap upload failed")
        console.say(t("remap.uploadFailed", loc))
        _say_output(console, result.output)
        if (
            result.interrupted
            or attempt == 1
            or not console.confirm(t("remap.retry", loc), default=False)
        ):
            break
    console.say(t("remap.manual", loc, file=deps.keymap_file(target)))
    return result


def _wait_for_pad(listener: PadListener) -> bool:
    deadline = time.monotonic() + ATTACH_WAIT
    while not listener.devices():
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)
    return True


def _check(pad_map: PadMap, console: Console, deps: RemapDeps, loc: str) -> RemapOutcome:
    """Step 8, after a successful write: a fresh listener, because one opened before the write
    did not see the new keys on the pad."""
    try:
        with deps.listener() as listener:
            result = VerifyResult("timeout")
            if _wait_for_pad(listener):
                console.say(t("remap.verify.intro", loc))
                expected = pad_map.expected()
                result = verify_controls(listener, console, expected, loc, timeout=VERIFY_TIMEOUT)
    except KeyboardInterrupt:
        result = VerifyResult("timeout")
    if result.status != "ok":
        _log.info("pad remap not verified")
        console.say(t("remap.unverified", loc))
        return RemapOutcome.WRITTEN_UNVERIFIED
    _log.info("pad remap verified")
    if pad_map is not AGENT_DESK:
        return RemapOutcome.VERIFIED
    if console.confirm(t("remap.leakQuestion", loc), default=False):
        console.say(t("remap.leaks", loc))
        return RemapOutcome.LEAKS
    console.say(t("remap.keysStillReachApps", loc))
    return RemapOutcome.VERIFIED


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
    pad_map = by_name(target)
    gate = _gate(target, console, deps, loc, dry_run)
    if isinstance(gate, RemapOutcome):
        return gate
    if not console.interactive:
        console.say(t("remap.noTerminal", loc))
        return RemapOutcome.NO_TERMINAL
    _say_table(console, pad_map, loc)
    console.say(t("remap.cannotReadBack", loc))
    if pad_map is not AGENT_DESK:
        console.say(t("remap.factoryWarning", loc))
    if not console.confirm(t("remap.confirm", loc), default=False):
        console.say(t("remap.declined", loc))
        return RemapOutcome.DECLINED
    written = _upload(gate, render_yaml(pad_map), console, deps, target, loc)
    if not written.ok:
        return RemapOutcome.UPLOAD_FAILED
    console.say(t("remap.ledNote", loc))
    if written.interrupted:
        console.say(t("remap.unverified", loc))
        return RemapOutcome.WRITTEN_UNVERIFIED
    return _check(pad_map, console, deps, loc)
