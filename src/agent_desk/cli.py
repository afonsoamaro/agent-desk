"""The `agent-desk` command line. Every string comes from the message catalogs.

Imports are lazy on purpose: `agent-desk hook` runs on every Claude Code hook and must start
fast, so it is dispatched before the parser, the registry or the catalogs are loaded.
"""

import sys
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import argparse
    from importlib.metadata import EntryPoint

    from agent_desk.core.devices import Role

COMMANDS = (
    "run",
    "hook",
    "devices",
    "setup",
    "open",
    "remap",
    "install-hooks",
    "uninstall-hooks",
    "service",
    "preview",
)

# Exit code of a stubbed subcommand: "usage-level" failure, distinct from 1 (runtime error).
EXIT_NOT_IMPLEMENTED = 2
EXIT_INTERRUPTED = 130


def build_parser(loc: str | None = None) -> argparse.ArgumentParser:
    import argparse

    from agent_desk import __version__
    from agent_desk.i18n import t

    def tr(key: str, **params: object) -> str:
        return t(key, loc, **params)

    parser = argparse.ArgumentParser(prog="agent-desk", description=tr("cli.description"))
    version = tr("cli.version", version=__version__)
    parser.add_argument("--version", action="version", version=version)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in COMMANDS:
        p = sub.add_parser(name, help=tr(f"cli.cmd.{name}.help"))
        if name == "hook":
            p.add_argument("event", help=tr("cli.arg.event"))
        elif name == "remap":
            p.add_argument("--factory", action="store_true", help=tr("cli.arg.factory"))
            p.add_argument("--dry-run", action="store_true", help=tr("cli.arg.remap_dry_run"))
        elif name == "service":
            p.add_argument("action", choices=["install", "uninstall"], help=tr("cli.arg.action"))
        elif name in ("install-hooks", "uninstall-hooks"):
            p.add_argument("--project", action="store_true", help=tr("cli.arg.project"))
            p.add_argument("--yes", action="store_true", help=tr("cli.arg.yes"))
            p.add_argument("--dry-run", action="store_true", help=tr("cli.arg.dry_run"))
            if name == "install-hooks":
                p.add_argument(
                    "--permission-hook",
                    choices=["keep", "skip"],
                    help=tr("cli.arg.permission_hook"),
                )
        elif name == "preview":
            p.add_argument("view", help=tr("cli.arg.view"))
            p.add_argument("--out", required=True, type=Path, help=tr("cli.arg.out"))
    return parser


# Frame sets that belong to the engine, not to a view: previewable, but kept out of the
# `agent_desk.views` entry points so the host never puts them in the knob navigation.
_ENGINE_PREVIEWS = {
    "system": ("agent_desk.views.system", "SystemFrames"),
    "virtual-display": ("agent_desk.displays.virtual.preview", "VirtualDisplayPreview"),
}


def _preview(view_name: str, out: Path, loc: str, eps: Iterable[EntryPoint] | None) -> int:
    import importlib

    from agent_desk.core.registry import load_group
    from agent_desk.core.views import FilePreviewable, View
    from agent_desk.i18n import t

    factory = load_group("agent_desk.views", eps).get(view_name)
    if not callable(factory) and view_name in _ENGINE_PREVIEWS:
        module, attribute = _ENGINE_PREVIEWS[view_name]
        factory = getattr(importlib.import_module(module), attribute)
    if not callable(factory):
        print(t("preview.unknown_view", loc, view=view_name), file=sys.stderr)
        return 1
    view: View = factory()
    frames = view.mock_frames()
    out.mkdir(parents=True, exist_ok=True)
    for name, image in frames.items():
        target = _inside(out, f"{name}.png")
        if target is not None:
            image.save(target)
    print(t("preview.written", loc, count=len(frames), out=out))
    if isinstance(view, FilePreviewable):
        files = view.mock_files()
        for name, content in files.items():
            target = _inside(out, name)
            if target is not None:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
        print(t("preview.writtenFiles", loc, count=len(files), out=out))
    return 0


def _inside(out: Path, name: str) -> Path | None:
    """`out/name`, or None when `name` would land outside `out` (a view can come from a plugin)."""
    root = out.resolve()
    target = (root / name).resolve()
    return target if root in target.parents else None


def _run(loc: str) -> int:
    import asyncio
    import signal

    from agent_desk import paths
    from agent_desk.daemon.server import Daemon
    from agent_desk.daemon.transport import AlreadyRunningError, RuntimeDirError
    from agent_desk.i18n import t
    from agent_desk.inputs.ch57x import create_driver

    async def serve() -> None:
        # The pad is wired here, not as the Daemon's default, so no test can reach real hardware.
        drivers = [d for d in (create_driver(),) if d is not None]
        daemon = Daemon(
            paths.runtime_dir(),
            data_dir=paths.data_dir(),
            drivers=drivers,
            config_path=paths.config_file(),
        )
        await daemon.start()
        print(t("run.listening", loc, path=daemon.socket_path), file=sys.stderr)
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, daemon.request_stop)
        await daemon.serve_forever()
        print(t("run.stopped", loc), file=sys.stderr)

    try:
        asyncio.run(serve())
    except AlreadyRunningError:
        print(t("run.already_running", loc), file=sys.stderr)
        return 1
    except RuntimeDirError:
        print(t("run.unsafe_runtime_dir", loc, path=paths.runtime_dir()), file=sys.stderr)
        return 1
    return 0


def _open(loc: str) -> int:
    """Open the virtual display in the browser, with the token of the running daemon.

    The token goes in the URL fragment: no server, log or Referer ever sees it, and the page
    removes it from the address bar. It is never printed.
    """
    import os
    import webbrowser

    from agent_desk import paths
    from agent_desk.displays.virtual.session import read_session
    from agent_desk.i18n import t

    session = read_session(paths.runtime_dir(), os.getuid())
    if session is None:
        print(t("open.not_running", loc), file=sys.stderr)
        return 1
    url = f"http://127.0.0.1:{session.port}/"
    if not webbrowser.open(f"{url}#token={session.token}"):
        print(t("open.failed", loc, url=url), file=sys.stderr)
        return 1
    print(t("open.opened", loc, url=url))
    return 0


_DEVICE_GROUPS: tuple[tuple[str, Role, str], ...] = (
    ("agent_desk.inputs", "pad", "devices.group.input"),
    ("agent_desk.displays", "display", "devices.group.display"),
)


def _devices(loc: str, eps: Iterable[EntryPoint] | None) -> int:
    """One block per driver group, one line per device a driver sees. Opens no device."""
    import os

    from agent_desk import config, paths
    from agent_desk.core.devices import Candidate, DeviceLister, Identity, needs_location
    from agent_desk.core.registry import load_group
    from agent_desk.i18n import t
    from agent_desk.safe_text import visible

    path = paths.config_file()
    try:
        selected = config.read(path, os.getuid()).devices
    except config.ConfigError as exc:
        print(exc.message(path, loc), file=sys.stderr)
        return 1

    def line(candidate: Candidate, present: list[Identity]) -> str:
        identity = candidate.identity
        parts = [identity.id_text(), visible(identity.serial, 64) if identity.serial else "-"]
        if identity.location is not None and needs_location(identity, present):
            parts.append(f"@{identity.location}")
        parts += [visible(candidate.name, 64), t(f"devices.status.{candidate.status}", loc)]
        text = "  ".join(parts)
        return f"{text} ({t(candidate.note, loc)})" if candidate.note else text

    listed = list(eps) if eps is not None else None
    for group, role, title in _DEVICE_GROUPS:
        print(t(title, loc))
        found = None if listed is None else [e for e in listed if e.group == group]
        listers: list[tuple[str, DeviceLister]] = []
        for name, factory in load_group(group, found).items():
            try:
                driver = factory() if callable(factory) else None
            except Exception:
                driver = None
            if isinstance(driver, DeviceLister):
                listers.append((name, driver))
        if not listers:
            print(f"  {t('devices.noDrivers', loc)}")
        for name, driver in listers:
            print(f"  {visible(name, 64)}")
            try:
                candidates = driver.candidates(selected.get(role))
            except Exception:
                print(f"    {t('devices.failed', loc)}")
                continue
            if not candidates:
                print(f"    {t('devices.empty', loc)}")
            present = [c.identity for c in candidates]
            for candidate in candidates:
                print(f"    {line(candidate, present)}")
    return 0


def _hooks_command(args: argparse.Namespace, loc: str, *, install: bool) -> int:
    import os
    import shutil
    from datetime import UTC, datetime

    from agent_desk import install_hooks as ih

    options = ih.Options(
        project=args.project,
        yes=args.yes,
        dry_run=args.dry_run,
        permission_hook=getattr(args, "permission_hook", None),
    )
    io = ih.Io(sys.stdout, sys.stderr, input, sys.stdin.isatty())
    ctx = ih.Env(
        os.environ,
        Path.cwd(),
        os.getuid(),
        sys.argv[0],
        shutil.which,
        lambda: datetime.now(UTC),
        loc,
    )
    return ih.run_install(options, io, ctx) if install else ih.run_uninstall(options, io, ctx)


def _remap(args: argparse.Namespace, loc: str) -> int:
    import os

    from agent_desk import remap
    from agent_desk.console import TerminalConsole
    from agent_desk.inputs.ch57x.maps import MapName

    console = TerminalConsole(sys.stdin, sys.stdout, loc)
    target: MapName = "factory" if args.factory else "agent-desk"
    deps = remap.default_deps(os.environ)
    try:
        outcome = remap.remap_pad(target, console, deps, loc, dry_run=args.dry_run)
    except KeyboardInterrupt:  # at a question; a write that happened was already reported
        print(file=sys.stdout)
        return EXIT_INTERRUPTED
    return remap.exit_code(outcome)


def _hook(event_name: str) -> int:
    import os
    from datetime import UTC, datetime

    from agent_desk.hook import run_hook

    return run_hook(
        event_name,
        stdin=sys.stdin.buffer,
        stdout=sys.stdout,
        env=os.environ,
        now=datetime.now(UTC),
    )


def main(argv: Sequence[str] | None = None, *, eps: Iterable[EntryPoint] | None = None) -> int:
    """Run the CLI. `eps` replaces the installed entry points of every group (used by tests)."""
    args_list = sys.argv[1:] if argv is None else list(argv)
    if len(args_list) == 2 and args_list[0] == "hook":
        return _hook(args_list[1])

    from agent_desk.i18n import resolve_locale, t

    loc = resolve_locale()
    args = build_parser(loc).parse_args(args_list)
    handlers: dict[str, Callable[[], int]] = {
        "preview": lambda: _preview(args.view, args.out, loc, eps),
        "run": lambda: _run(loc),
        "open": lambda: _open(loc),
        "devices": lambda: _devices(loc, eps),
        "install-hooks": lambda: _hooks_command(args, loc, install=True),
        "uninstall-hooks": lambda: _hooks_command(args, loc, install=False),
        "remap": lambda: _remap(args, loc),
    }
    handler = handlers.get(args.command)
    if handler is not None:
        return handler()
    print(t("cli.not_implemented", loc, command=args.command), file=sys.stderr)
    return EXIT_NOT_IMPLEMENTED
