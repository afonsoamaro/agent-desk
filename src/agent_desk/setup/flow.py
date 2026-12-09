"""`run_setup`: the steps in order over injectables, and the one write at the end.

Order: preflight, the device list, pad, remap (only right after the pad, so the rest of the pad
answers do not also play music), display, rotation, bindings, views, summary and write. Ctrl+C
or the end of input before the write changes nothing; the listener and every opened display are
closed whatever happens. Logs are fixed texts: no identity, path, name or answer.
"""

import logging
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from agent_desk import config, paths
from agent_desk.config import Config, ConfigError
from agent_desk.console import Console, PressSource, SetupConsole, TerminalConsole
from agent_desk.core.devices import DeviceLister
from agent_desk.core.displays import DisplayProbe
from agent_desk.devices_report import DEVICE_GROUPS, group_lines, listers
from agent_desk.i18n import t
from agent_desk.inputs.ch57x.driver import Access, HidBackend, permission_app
from agent_desk.inputs.ch57x.listen import PadListener
from agent_desk.remap import RemapOutcome
from agent_desk.setup import display, finish, pad
from agent_desk.setup.answers import FromDevice, NoPresses
from agent_desk.setup.model import (
    as_rotation,
    with_bindings,
    with_device,
    with_rotation,
    with_views,
)
from agent_desk.theme import Theme, get_theme

_log = logging.getLogger("agent_desk.setup")


@dataclass(frozen=True, slots=True)
class Timeouts:
    """Yes or no on a display waits with no limit; these are the waits for a pad press."""

    press: float | None = 60.0  # the pad's first press, or a re-learn press


@dataclass(frozen=True, slots=True)
class SetupDeps:
    """Everything setup touches outside itself, so no test reaches a real device or file."""

    console: SetupConsole
    loc: str
    config_path: Path
    daemon_running: Callable[[], bool]
    pad_backend: Callable[[], HidBackend] | None  # None: no pad backend on this platform
    access: Callable[[], Access]  # the Input Monitoring permission
    app: str  # the app the permission belongs to
    input_listers: Sequence[tuple[str, DeviceLister]]
    display_listers: Sequence[tuple[str, DeviceLister]]  # the `DisplayProbe` ones are offered
    view_names: Sequence[str]
    remap: Callable[[Console], RemapOutcome]
    theme: Theme
    timeouts: Timeouts = field(default_factory=Timeouts)
    uid: int | None = None


def default_setup_deps(env: Mapping[str, str], loc: str) -> SetupDeps:
    """The real terminal, pad, displays, views and remap."""
    from agent_desk.core.registry import load_group
    from agent_desk.daemon.transport import is_running
    from agent_desk.remap import default_deps, remap_pad

    backend: Callable[[], HidBackend] | None = None
    access: Callable[[], Access] = lambda: Access.GRANTED  # noqa: E731
    if sys.platform == "darwin":
        from agent_desk.inputs.ch57x.iokit import IOKitBackend, check_listen_access

        backend, access = IOKitBackend, check_listen_access
    remap_deps = default_deps(env)
    return SetupDeps(
        console=TerminalConsole(sys.stdin, sys.stdout, loc, eof_cancels=True),
        loc=loc,
        config_path=paths.config_file(env),
        daemon_running=lambda: is_running(paths.socket_path(env)),
        pad_backend=backend,
        access=access,
        app=permission_app(env),
        input_listers=listers("agent_desk.inputs"),
        display_listers=listers("agent_desk.displays"),
        view_names=sorted(load_group("agent_desk.views")),
        remap=lambda console: remap_pad("agent-desk", console, remap_deps, loc),
        theme=get_theme("dark"),
    )


class _Run:
    def __init__(self, deps: SetupDeps, old: Config) -> None:
        self.deps = deps
        self.old = old
        self.listener: PadListener | None = None
        self.opened: display.DisplayPick | None = None
        self.remap: RemapOutcome | None = None

    def close(self) -> None:
        if self.opened is not None:
            display.close(self.opened.opened)
        if self.listener is not None:
            self.listener.stop()

    def _listen(self, backend: HidBackend) -> PadListener:
        self.listener = PadListener(backend)
        self.listener.start()
        return self.listener

    def _pad(self, physical: Sequence[display.Physical]) -> pad.PadState:
        deps, loc = self.deps, self.deps.loc
        current = self.old.devices.get("pad")
        if deps.pad_backend is None:
            deps.console.say(t("setup.pad.notSupported", loc))
            return pad.PadState(current)
        if deps.access() is not Access.GRANTED:
            deps.console.say(t("input.permissionMissing", loc, app=deps.app))
            return pad.PadState(current)
        backend = deps.pad_backend()
        listener = self._listen(backend)
        rotation = as_rotation(self.old.rotation)
        configured = self.old.devices.get("display")
        with display.key_frames(physical, configured, rotation, deps.theme, loc):
            state = pad.pick_pad(deps.console, backend, listener, current, loc, deps.timeouts.press)
        factory = deps.pad_backend

        def reopen() -> PadListener:
            return self._listen(factory())

        state, _, self.remap = pad.offer_remap(
            deps.console, state, listener, reopen, deps.remap, loc
        )
        return state

    def steps(self, existed: bool) -> int:
        deps, console, loc, old = self.deps, self.deps.console, self.deps.loc, self.old
        console.say(t("setup.intro", loc))
        console.say(t("setup.candidates.header", loc))
        drivers = {"pad": deps.input_listers, "display": deps.display_listers}
        for _, role, title in DEVICE_GROUPS:
            for line in group_lines(title, drivers[role], old.devices.get(role), loc):
                console.say(line)
        probes = [d for _, d in deps.display_listers if isinstance(d, DisplayProbe)]
        configured = old.devices.get("display")
        physical, unsupported = display.find_physical(probes, configured)

        state = self._pad(physical)
        answers: PressSource = NoPresses()
        if self.listener is not None and state.device is not None:
            answers = FromDevice(self.listener, state.device.device_id)
        new = with_device(old, "pad", state.identity)

        rotation = as_rotation(old.rotation)
        self.opened = display.pick_display(
            console,
            answers,
            physical,
            unsupported,
            configured,
            rotation,
            deps.theme,
            loc,
            old.reserved,
        )
        new = with_device(new, "display", self.opened.identity)
        if self.opened.opened is not None:
            chosen = display.pick_rotation(console, answers, self.opened, rotation, deps.theme, loc)
            new = with_rotation(new, chosen)

        bindings = pad.check_bindings(
            console, answers, state, old.bindings, loc, deps.timeouts.press
        )
        new = with_bindings(new, bindings)
        new = with_views(new, finish.pick_views(console, deps.view_names, old.views_enabled, loc))

        result = finish.confirm_and_write(console, old, new, deps.config_path, existed, loc)
        if result == "declined":
            self.say_cancelled()
            return 1
        if result == "written":
            _log.info("setup wrote config")
            finish.say_notes(console, new, self.remap, deps.app, loc)
        return 0

    def say_cancelled(self) -> None:
        _log.info("setup cancelled")
        self.deps.console.say(t("setup.cancelled", self.deps.loc))
        if self.remap in pad.WROTE_PAD:
            self.deps.console.say(t("setup.remapped.beforeCancel", self.deps.loc))


def run_setup(deps: SetupDeps) -> int:
    """0 when the config was written or nothing needed to change; 1 when setup refused, was
    cancelled or the write was declined, and the file is as it was."""
    console, loc = deps.console, deps.loc
    if not console.interactive:
        console.say(t("setup.noTerminal", loc))
        return 1
    if deps.daemon_running():
        console.say(t("setup.daemonRunning", loc))
        return 1
    path = deps.config_path
    existed = os.path.lexists(path)
    try:
        old = config.read(path, deps.uid)
    except ConfigError as exc:
        console.say(t("setup.configError", loc, detail=exc.message(path, loc)))
        return 1
    _log.info("setup started")
    run = _Run(deps, old)
    try:
        return run.steps(existed)
    except KeyboardInterrupt, EOFError:
        run.say_cancelled()
        return 1
    finally:
        run.close()
