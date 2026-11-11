"""The flow behind `install-hooks` and `uninstall-hooks`: find the files, show, ask, back up, write.

Every rule about the settings text lives in `agent_desk.claude_settings`. This module only moves
bytes, and it is careful about the file that decides what runs before every tool call: nothing is
written without a visible diff and an explicit yes, the original is copied first, the write is
atomic, and anything it cannot trust (a link to somewhere else, a file of another user, a hard
link, a change made while it ran) stops it. Messages come from the catalogs; a hook command read
from a file is untrusted text and is always passed through `visible` before it is shown, and it
is never logged.
"""

import contextlib
import os
import shlex
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TextIO

from agent_desk import claude_settings as cs
from agent_desk.executable import UnsafeExecutable, check_not_replaceable, installed_command
from agent_desk.i18n import t
from agent_desk.safe_text import visible

MAX_SIZE = 1_048_576
_LINE = 2000  # a diff line is shown whole up to here


@dataclass(frozen=True, slots=True)
class Options:
    project: bool = False
    yes: bool = False
    dry_run: bool = False
    permission_hook: cs.PermissionChoice | None = None


@dataclass(frozen=True, slots=True)
class Io:
    """The terminal, so a test can drive the prompts. `ask` is only used when `interactive`."""

    out: TextIO
    err: TextIO
    ask: Callable[[str], str]
    interactive: bool


@dataclass(frozen=True, slots=True)
class Env:
    """Everything the flow reads from outside, so no test touches the real one."""

    env: Mapping[str, str]
    cwd: Path
    uid: int
    argv0: str
    which: Callable[[str], str | None]
    now: Callable[[], datetime]
    loc: str


class _Stop(Exception):
    """End the command with an exit code after a message was printed."""

    def __init__(self, code: int = 1) -> None:
        super().__init__(code)
        self.code = code


# --- where the files are -----------------------------------------------------------------


def user_settings(env: Mapping[str, str]) -> Path:
    config = env.get("CLAUDE_CONFIG_DIR")
    if config:
        return Path(config) / "settings.json"
    home = Path(env["HOME"]) if env.get("HOME") else Path.home()
    return home / ".claude" / "settings.json"


def project_root(cwd: Path, env: Mapping[str, str]) -> Path | None:
    """The nearest parent with `.claude` or `.git`; the home directory is never a project."""
    home = Path(env["HOME"]) if env.get("HOME") else Path.home()
    for directory in (cwd, *cwd.parents):
        if directory == home:
            return None
        if (directory / ".claude").exists() or (directory / ".git").exists():
            return directory
    return None


# --- reading and writing -----------------------------------------------------------------


def _read(path: Path, uid: int) -> tuple[bytes | None, Path, str | None]:
    """(bytes or None when missing, the real file behind a link, a problem code or None)."""
    try:
        path.lstat()
    except FileNotFoundError:
        return None, path, None
    except OSError:
        return None, path, "unreadable"
    real = Path(os.path.realpath(path))
    try:
        info = real.stat()
    except OSError:
        return None, real, "not_regular"
    if not stat.S_ISREG(info.st_mode):
        return None, real, "not_regular"
    if info.st_uid != uid:
        return None, real, "owner"
    if info.st_nlink > 1:
        return None, real, "links"
    if info.st_size > MAX_SIZE:
        return None, real, "too_big"
    try:
        fd = os.open(real, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None, real, "unreadable"
    try:
        return os.read(fd, MAX_SIZE + 1), real, None
    except OSError:
        return None, real, "unreadable"
    finally:
        os.close(fd)


def _write_new(directory: Path, name: str, data: bytes, mode: int) -> Path:
    """Create `name` in `directory` exclusively, flushed to disk. Returns its path."""
    path = directory / name
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view) :]
            os.fchmod(fd, mode)
            os.fsync(fd)
        finally:
            os.close(fd)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(path)
        raise
    return path


def _backup(path: Path, data: bytes, now: datetime) -> Path:
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    for n in range(100):
        suffix = "" if n == 0 else f"-{n}"
        try:
            return _write_new(
                path.parent, f"{path.name}.agent-desk-{stamp}{suffix}.bak", data, 0o600
            )
        except FileExistsError:
            continue
    raise FileExistsError(path)


def _replace(real: Path, data: bytes, mode: int) -> None:
    """Atomic: a temporary file next to the target, then `os.replace` over it."""
    os.makedirs(real.parent, mode=0o700, exist_ok=True)
    name = f".{real.name}.agent-desk-{os.getpid()}.tmp"
    with contextlib.suppress(FileNotFoundError):
        os.unlink(real.parent / name)
    pending = _write_new(real.parent, name, data, mode)
    try:
        os.replace(pending, real)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(pending)
        raise


# --- the commands ------------------------------------------------------------------------


def run_install(opts: Options, io: Io, ctx: Env) -> int:
    try:
        return _install(opts, io, ctx)
    except _Stop as stop:
        return stop.code


def run_uninstall(opts: Options, io: Io, ctx: Env) -> int:
    try:
        return _uninstall(opts, io, ctx)
    except _Stop as stop:
        return stop.code


def _say(io: Io, ctx: Env, key: str, **params: object) -> None:
    print(t(key, ctx.loc, **params), file=io.out)


def _fail(io: Io, ctx: Env, key: str, **params: object) -> _Stop:
    print(t(key, ctx.loc, **params), file=io.err)
    return _Stop(1)


def _target(opts: Options, io: Io, ctx: Env) -> Path:
    if not opts.project:
        return user_settings(ctx.env)
    root = project_root(ctx.cwd, ctx.env)
    if root is None:
        raise _fail(io, ctx, "hooks.error.project_not_found")
    return root / ".claude" / "settings.local.json"


def _load_target(path: Path, io: Io, ctx: Env) -> tuple[str, bytes | None, Path]:
    raw, real, problem = _read(path, ctx.uid)
    if problem is not None:
        raise _fail(io, ctx, f"hooks.error.file.{problem}", path=visible(str(path)))
    if raw is None:
        return "", None, real
    try:
        return raw.decode("utf-8"), raw, real
    except UnicodeDecodeError:
        raise _fail(io, ctx, "hooks.error.file.not_utf8", path=visible(str(path))) from None


def _settings_error(exc: cs.SettingsError, path: Path, io: Io, ctx: Env) -> _Stop:
    shown = visible(str(path))
    if exc.code == "malformed" and exc.line is not None:
        return _fail(io, ctx, "hooks.error.malformed", path=shown, line=exc.line)
    if exc.code == "malformed":
        return _fail(io, ctx, "hooks.error.malformed_unknown", path=shown)
    return _fail(io, ctx, f"hooks.error.{exc.code}", path=shown)


def _gate(opts: Options, io: Io, ctx: Env) -> None:
    """No terminal and no `--yes`: refuse before looking at anything."""
    if not opts.dry_run and not opts.yes and not io.interactive:
        raise _fail(io, ctx, "hooks.no_terminal")


def _show(plan: cs.Plan, old: str, path: Path, io: Io, ctx: Env) -> None:
    print(t("hooks.target", ctx.loc, path=visible(str(path))), file=io.out)
    for note in plan.notes:
        _say(io, ctx, f"hooks.notes.{note.code}")
    diff = cs.unified_diff(old, plan.new_text, visible(path.name))
    for line in diff.splitlines():
        print(visible(line, _LINE), file=io.out)


def _confirm(opts: Options, path: Path, io: Io, ctx: Env) -> None:
    if opts.yes:
        return
    try:
        answer = io.ask(t("hooks.confirm", ctx.loc, path=visible(str(path))))
    except EOFError:
        answer = ""
    if answer.strip().lower() != "y":
        _say(io, ctx, "hooks.aborted")
        raise _Stop(1)


def _commit(path: Path, real: Path, raw: bytes | None, text: str, io: Io, ctx: Env) -> int:
    """Back up, check nothing moved underneath us, then replace atomically."""
    backup: Path | None = None
    mode = 0o600
    if raw is not None:
        mode = real.stat().st_mode & 0o777
        try:
            backup = _backup(path, raw, ctx.now())
        except OSError:
            raise _fail(io, ctx, "hooks.error.backup_failed") from None
        again, _, problem = _read(path, ctx.uid)
        if problem is not None or again != raw:
            raise _fail(io, ctx, "hooks.error.changed", path=visible(str(path)))
    try:
        _replace(real, text.encode("utf-8"), mode)
    except OSError:
        raise _fail(
            io, ctx, "hooks.error.write_failed", path=visible(str(path)), backup=str(backup)
        ) from None
    _say(io, ctx, "hooks.wrote", path=visible(str(path)))
    if backup is not None:
        _say(io, ctx, "hooks.backup", path=visible(str(backup)))
    return 0


def _others(target: Path, ctx: Env) -> list[Path]:
    """The other files whose hooks merge with the target's: the user file and the project's."""
    files = [user_settings(ctx.env)]
    root = project_root(ctx.cwd, ctx.env)
    if root is not None:
        files += [root / ".claude" / "settings.json", root / ".claude" / "settings.local.json"]
    seen = {Path(os.path.realpath(target))}
    result: list[Path] = []
    for file in files:
        real = Path(os.path.realpath(file))
        if real not in seen:
            seen.add(real)
            result.append(file)
    return result


def _foreign_elsewhere(target: Path, io: Io, ctx: Env) -> list[tuple[Path, str]]:
    found: list[tuple[Path, str]] = []
    for file in _others(target, ctx):
        raw, _, problem = _read(file, ctx.uid)
        if raw is None and problem is None:
            continue  # not there
        try:
            if problem is not None:
                raise cs.SettingsError("unreadable")
            data, _ = cs.parse((raw or b"").decode("utf-8"))
        except cs.SettingsError, UnicodeDecodeError:
            _say(io, ctx, "hooks.scan_unreadable", path=visible(str(file)))
            continue
        found += [(file, command) for command in cs.foreign_permission_hooks(data)]
    return found


def _resolve_choice(
    opts: Options, foreign: list[tuple[Path, str]], io: Io, ctx: Env
) -> cs.PermissionChoice | None:
    """What to do about another `PermissionRequest` hook. Nothing is decided for the user."""
    if not foreign:
        return None
    _say(io, ctx, "hooks.foreign.header")
    for where, command in foreign:
        _say(io, ctx, "hooks.foreign.item", where=visible(where.name), command=visible(command))
    if opts.permission_hook is not None:
        return opts.permission_hook
    if opts.dry_run:
        _say(io, ctx, "hooks.foreign.dry_run")
        return "keep"
    if opts.yes or not io.interactive:
        raise _fail(io, ctx, "hooks.foreign.refused")
    try:
        answer = io.ask(t("hooks.foreign.question", ctx.loc)).strip().lower()
    except EOFError:
        answer = ""
    if answer == "keep":
        return "keep"
    if answer == "skip":
        return "skip"
    _say(io, ctx, "hooks.aborted")
    raise _Stop(1)


def _install(opts: Options, io: Io, ctx: Env) -> int:
    _gate(opts, io, ctx)
    exe = installed_command(ctx.argv0, ctx.which)
    if exe is None:
        raise _fail(io, ctx, "hooks.error.no_executable")
    try:
        check_not_replaceable(exe, uid=ctx.uid)
    except UnsafeExecutable as exc:
        raise _fail(io, ctx, f"hooks.error.exe.{exc.reason}", path=visible(str(exc.path))) from None

    def command_for(event: str) -> str:
        return f"{shlex.quote(str(exe))} hook {event}"

    path = _target(opts, io, ctx)
    text, raw, real = _load_target(path, io, ctx)
    try:
        probe = cs.plan_install(text, command_for, permission_hook="keep")
    except cs.SettingsError as exc:
        raise _settings_error(exc, path, io, ctx) from None
    foreign = [(path, c) for c in probe.foreign_permission_hooks]
    foreign += _foreign_elsewhere(path, io, ctx)
    choice = _resolve_choice(opts, foreign, io, ctx)
    try:
        plan = cs.plan_install(text, command_for, permission_hook=choice)
    except cs.SettingsError as exc:
        raise _settings_error(exc, path, io, ctx) from None
    return _finish(opts, plan, text, raw, path, real, io, ctx)


def _uninstall(opts: Options, io: Io, ctx: Env) -> int:
    _gate(opts, io, ctx)
    path = _target(opts, io, ctx)
    text, raw, real = _load_target(path, io, ctx)
    try:
        plan = cs.plan_uninstall(text)
    except cs.SettingsError as exc:
        raise _settings_error(exc, path, io, ctx) from None
    return _finish(opts, plan, text, raw, path, real, io, ctx)


def _finish(
    opts: Options,
    plan: cs.Plan,
    text: str,
    raw: bytes | None,
    path: Path,
    real: Path,
    io: Io,
    ctx: Env,
) -> int:
    if not plan.changed:
        _say(io, ctx, "hooks.nothing", path=visible(str(path)))
        return 0
    _show(plan, text, path, io, ctx)
    if opts.dry_run:
        return 0
    _confirm(opts, path, io, ctx)
    return _commit(path, real, raw, plan.new_text, io, ctx)
