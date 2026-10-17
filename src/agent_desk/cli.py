"""The `agent-desk` command line. Every string comes from the message catalogs."""

import argparse
import sys
from collections.abc import Callable, Iterable, Sequence
from importlib.metadata import EntryPoint
from pathlib import Path

from agent_desk import __version__
from agent_desk.core.registry import load_group
from agent_desk.core.views import View
from agent_desk.i18n import resolve_locale, t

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


def build_parser(loc: str | None = None) -> argparse.ArgumentParser:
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
        elif name == "service":
            p.add_argument("action", choices=["install", "uninstall"], help=tr("cli.arg.action"))
        elif name == "preview":
            p.add_argument("view", help=tr("cli.arg.view"))
            p.add_argument("--out", required=True, type=Path, help=tr("cli.arg.out"))
    return parser


def _preview(view_name: str, out: Path, loc: str, eps: Iterable[EntryPoint] | None) -> int:
    factory = load_group("agent_desk.views", eps).get(view_name)
    if not callable(factory):
        print(t("preview.unknown_view", loc, view=view_name), file=sys.stderr)
        return 1
    view: View = factory()
    frames = view.mock_frames()
    out.mkdir(parents=True, exist_ok=True)
    for name, image in frames.items():
        image.save(out / f"{name}.png")
    print(t("preview.written", loc, count=len(frames), out=out))
    return 0


def main(argv: Sequence[str] | None = None, *, eps: Iterable[EntryPoint] | None = None) -> int:
    """Run the CLI. `eps` replaces the installed view entry points (used by tests)."""
    loc = resolve_locale()
    args = build_parser(loc).parse_args(argv)
    handlers: dict[str, Callable[[], int]] = {
        "preview": lambda: _preview(args.view, args.out, loc, eps),
    }
    handler = handlers.get(args.command)
    if handler is not None:
        return handler()
    print(t("cli.not_implemented", loc, command=args.command), file=sys.stderr)
    return EXIT_NOT_IMPLEMENTED
