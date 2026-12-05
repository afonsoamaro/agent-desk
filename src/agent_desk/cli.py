"""The `agent-desk` command line. Every string comes from the message catalogs.

Imports are lazy on purpose: `agent-desk hook` runs on every Claude Code hook and
`agent-desk statusline` after every assistant message, and both must start fast, so they are
dispatched before the parser, the registry or the catalogs are loaded.
"""

import os
import sys
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import argparse
    from importlib.metadata import EntryPoint

    from agent_desk.core.providers import DataProvider
    from agent_desk.daemon.server import UsageSettings
    from agent_desk.daemon.source_hub import SourceSpec


COMMANDS = (
    "run",
    "hook",
    "statusline",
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
        elif name == "run":
            # what the run-at-login service runs; not something to type
            p.add_argument("--service", action="store_true", help=argparse.SUPPRESS)
        elif name == "statusline":
            p.add_argument("--pass", action="store_true", dest="pass_", help=tr("cli.arg.pass"))
        elif name == "remap":
            p.add_argument("--factory", action="store_true", help=tr("cli.arg.factory"))
            p.add_argument("--dry-run", action="store_true", help=tr("cli.arg.remap_dry_run"))
        elif name == "service":
            p.add_argument(
                "action",
                choices=["install", "uninstall", "status", "restart"],
                help=tr("cli.arg.action"),
            )
            p.add_argument("--dry-run", action="store_true", help=tr("cli.arg.dryRun"))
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


def _usage_provider(settings: UsageSettings) -> DataProvider[object] | None:
    """The configured usage provider: the transcripts by default, `none` for no data, or the
    one entry point of that name in `agent_desk.providers`."""
    from functools import partial

    from agent_desk import paths
    from agent_desk.daemon.providers import resolve_provider
    from agent_desk.providers.transcripts import NAME, create_provider

    usage = settings.config.usage
    root = Path(usage.transcripts_dir) if usage.transcripts_dir else paths.claude_projects_dir()
    transcripts = partial(
        create_provider,
        root=root,
        home=str(Path.home()),
        rates=settings.rates,
        start=usage.week_start,
        tracer=settings.tracer,
    )
    return resolve_provider(usage.provider, "usage", settings.config.plugins, {NAME: transcripts})


def _source_specs(config_path: Path, loc: str) -> list[SourceSpec]:
    """The decision sources the config names, loaded; the others are never imported.

    A config that cannot be read enables none: the daemon says why when it reads it.
    """
    from agent_desk.config import ConfigError
    from agent_desk.config import read as read_config
    from agent_desk.daemon.source_hub import load_source_specs
    from agent_desk.i18n import t

    try:
        config = read_config(config_path, os.getuid())
    except ConfigError:
        return []
    sources = config.sources
    if not sources.decide and not sources.observe:
        return []
    loaded = load_source_specs(sources.decide, sources.observe, config.plugins)
    for name, code in loaded.problems:
        print(t(f"sources.{code}", loc, name=name), file=sys.stderr)
    return list(loaded.specs)


def _run(
    loc: str,
    *,
    service: bool = False,
    monotonic: Callable[[], float] | None = None,
    sleep: Callable[[float], None] | None = None,
) -> int:
    """The daemon. With `service` (what the LaunchAgent runs): trimmed and capped logs with no
    path in them, the permission asked for once, and exit 0 after 10 s for what a restart
    cannot fix, so launchd does not respawn."""
    import asyncio
    import signal
    import time

    from agent_desk import paths
    from agent_desk.daemon.server import Daemon
    from agent_desk.daemon.transport import AlreadyRunningError, RuntimeDirError
    from agent_desk.displays.turing import create_driver as create_display_driver
    from agent_desk.i18n import t
    from agent_desk.inputs.ch57x import create_driver
    from agent_desk.service.daemon_mode import configure_service_logging, hold_until, trim_log_fd

    clock = monotonic or time.monotonic
    started = clock()
    if service:
        from agent_desk.service.spec import ERR_LOG, OUT_LOG

        for fd, name in ((1, OUT_LOG), (2, ERR_LOG)):
            trim_log_fd(fd, paths.log_dir() / name)
        configure_service_logging()

    async def serve() -> None:
        # The pad, the screen and the transcripts are wired here, not as the Daemon's defaults,
        # so no test can reach real hardware or the user's sessions.
        drivers = [d for d in (create_driver(request_access=service),) if d is not None]
        daemon = Daemon(
            paths.runtime_dir(),
            data_dir=paths.data_dir(),
            drivers=drivers,
            displays=[create_display_driver(loc=loc)],
            config_path=paths.config_file(),
            usage=_usage_provider,
            mode="service" if service else "foreground",
            sources=_source_specs(paths.config_file(), loc),
        )
        await daemon.start()
        if not service:  # the service's log carries no path
            print(t("run.listening", loc, path=daemon.socket_path), file=sys.stderr)
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, daemon.request_stop)
        await daemon.serve_forever()
        print(t("run.stopped", loc), file=sys.stderr)

    try:
        asyncio.run(serve())
    except AlreadyRunningError:
        if service:
            print(t("service.log.otherDaemon", loc), file=sys.stderr)
            hold_until(started, clock, sleep or time.sleep)
            return 0
        print(t("run.already_running", loc), file=sys.stderr)
        return 1
    except RuntimeDirError:
        if service:
            print(t("service.log.unsafeRuntimeDir", loc), file=sys.stderr)
            hold_until(started, clock, sleep or time.sleep)
            return 0
        print(t("run.unsafe_runtime_dir", loc, path=paths.runtime_dir()), file=sys.stderr)
        return 1
    return 0


def _service(action: str, dry_run: bool, loc: str) -> int:
    import os
    import shutil
    import time

    from agent_desk import paths
    from agent_desk.i18n import t
    from agent_desk.service import Context, manager_for
    from agent_desk.service.launchd import run_launchctl

    ctx = Context(
        runner=run_launchctl,
        home=paths.home_dir(),
        uid=os.getuid(),
        env=os.environ,
        loc=loc,
        out=sys.stdout,
        err=sys.stderr,
        monotonic=time.monotonic,
        sleep=time.sleep,
        argv0=sys.argv[0],
        which=shutil.which,
    )
    manager = manager_for(sys.platform, ctx)
    if manager is None:
        print(t("service.unsupported", loc), file=sys.stderr)
        return EXIT_NOT_IMPLEMENTED
    if action == "install":
        return manager.install(dry_run)
    actions = {"uninstall": manager.uninstall, "status": manager.status, "restart": manager.restart}
    return actions[action]()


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


def _devices(loc: str, eps: Iterable[EntryPoint] | None) -> int:
    """One block per driver group, one line per device a driver sees. Opens no device."""
    import os

    from agent_desk import config, paths
    from agent_desk.devices_report import DEVICE_GROUPS, group_lines, listers

    path = paths.config_file()
    try:
        selected = config.read(path, os.getuid()).devices
    except config.ConfigError as exc:
        print(exc.message(path, loc), file=sys.stderr)
        return 1

    listed = list(eps) if eps is not None else None
    for group, role, title in DEVICE_GROUPS:
        found = None if listed is None else [e for e in listed if e.group == group]
        for text in group_lines(title, listers(group, found), selected.get(role), loc):
            print(text)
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


def _setup(loc: str) -> int:
    import os

    from agent_desk.setup import default_setup_deps, run_setup

    return run_setup(default_setup_deps(os.environ, loc))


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


def _statusline(args: Sequence[str]) -> int:
    import os

    from agent_desk.i18n import resolve_locale
    from agent_desk.statusline import run_statusline

    return run_statusline(
        args,
        stdin=sys.stdin.buffer,
        stdout=sys.stdout.buffer,
        env=os.environ,
        loc=resolve_locale(),
    )


def main(argv: Sequence[str] | None = None, *, eps: Iterable[EntryPoint] | None = None) -> int:
    """Run the CLI. `eps` replaces the installed entry points of every group (used by tests)."""
    args_list = sys.argv[1:] if argv is None else list(argv)
    if len(args_list) == 2 and args_list[0] == "hook":
        return _hook(args_list[1])
    if args_list[:1] == ["statusline"] and args_list[1:] in ([], ["--pass"]):
        return _statusline(args_list[1:])

    from agent_desk.i18n import resolve_locale, t

    loc = resolve_locale()
    args = build_parser(loc).parse_args(args_list)
    handlers: dict[str, Callable[[], int]] = {
        "preview": lambda: _preview(args.view, args.out, loc, eps),
        "run": lambda: _run(loc, service=args.service),
        "open": lambda: _open(loc),
        "devices": lambda: _devices(loc, eps),
        "install-hooks": lambda: _hooks_command(args, loc, install=True),
        "uninstall-hooks": lambda: _hooks_command(args, loc, install=False),
        "remap": lambda: _remap(args, loc),
        "setup": lambda: _setup(loc),
        "service": lambda: _service(args.action, args.dry_run, loc),
    }
    handler = handlers.get(args.command)
    if handler is not None:
        return handler()
    print(t("cli.not_implemented", loc, command=args.command), file=sys.stderr)
    return EXIT_NOT_IMPLEMENTED
