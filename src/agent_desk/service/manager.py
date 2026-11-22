"""`agent-desk service install | uninstall | status | restart` on macOS, through launchd.

Every effect comes in as an argument (the `launchctl` runner, the home, the uid, the clock, the
output streams), so the tests run the whole flow against a fake `launchctl` in a temporary home.
Install is idempotent and writes only what it owns: a plist that is a symlink, a hard link or
somebody else's is never written through or replaced, and uninstall removes only a plist that
passes `is_ours`, never the logs.
"""

import contextlib
import difflib
import os
import plistlib
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from agent_desk import paths
from agent_desk.daemon.status import DaemonStatus, read_status
from agent_desk.displays.virtual.session import read_session
from agent_desk.executable import (
    UnsafeExecutable,
    check_not_replaceable,
    installed_command,
    interpreter_of,
    privacy_folder,
)
from agent_desk.i18n import t
from agent_desk.safe_text import visible
from agent_desk.service.launchd import (
    DISABLED,
    IN_PROGRESS,
    IO_ERROR,
    MAX_PLIST,
    NO_SUCH_PROCESS,
    NOT_FOUND,
    ListRow,
    Runner,
    is_ours,
    parse_list,
    plist_path,
    render_plist,
)
from agent_desk.service.spec import LABEL, ServiceSpec, SpecError, build_spec

WAIT_SECONDS = 10.0
STEP_SECONDS = 0.1
TAIL_LINES = 10
TAIL_BYTES = 16 * 1024
TAIL_WIDTH = 300
_SHARED = stat.S_IWGRP | stat.S_IWOTH


class _Stop(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class Context:
    runner: Runner
    home: Path
    uid: int
    env: Mapping[str, str]
    loc: str
    out: TextIO
    err: TextIO
    monotonic: Callable[[], float]
    sleep: Callable[[float], None]
    argv0: str
    which: Callable[[str], str | None]


class LaunchAgentManager:
    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self.domain = f"gui/{ctx.uid}"
        self.target = f"{self.domain}/{LABEL}"
        self.plist = plist_path(ctx.home)

    # --- output ------------------------------------------------------------------------------

    def _say(self, key: str, **params: object) -> None:
        print(t(key, self.ctx.loc, **params), file=self.ctx.out)

    def _fail(self, key: str, **params: object) -> _Stop:
        print(t(key, self.ctx.loc, **params), file=self.ctx.err)
        return _Stop(1)

    def _unsafe(self, path: Path, reason: str) -> _Stop:
        why = t(f"service.reason.{reason}", self.ctx.loc)
        return self._fail("service.unsafePath", path=visible(str(path)), reason=why)

    def _run(self, fn: Callable[[], int]) -> int:
        try:
            return fn()
        except _Stop as stop:
            return stop.code

    # --- launchctl ---------------------------------------------------------------------------

    def _launchctl(self, *argv: str) -> int:
        return self.ctx.runner(argv).returncode

    def _checked(self, *argv: str, ok: tuple[int, ...] = (0,)) -> None:
        done = self.ctx.runner(argv)
        if done.returncode not in ok:
            detail = visible(done.stderr.strip(), TAIL_WIDTH)
            raise self._fail(
                "service.launchctlFailed", command=argv[0], code=done.returncode, detail=detail
            )

    def _row(self) -> ListRow | None:
        done = self.ctx.runner(("list",))
        return parse_list(done.stdout) if done.returncode == 0 else None

    def _wait(self, until: Callable[[], bool]) -> bool:
        deadline = self.ctx.monotonic() + WAIT_SECONDS
        while not until():
            if self.ctx.monotonic() >= deadline:
                return False
            self.ctx.sleep(STEP_SECONDS)
        return True

    def _bootstrap(self) -> None:
        code = self._launchctl("bootstrap", self.domain, str(self.plist))
        if code in (IO_ERROR, IN_PROGRESS):  # still tearing down: once more, a second later
            self.ctx.sleep(1.0)
            code = self._launchctl("bootstrap", self.domain, str(self.plist))
        elif code == DISABLED:  # switched off under Login Items; the user asked for it to run
            self._checked("enable", self.target)
            code = self._launchctl("bootstrap", self.domain, str(self.plist))
        if code != 0:
            self._checked("bootstrap", self.domain, str(self.plist))  # reports the failure

    # --- files -------------------------------------------------------------------------------

    def _private_dir(self, path: Path, mode: int) -> None:
        """Create `path` with `mode`, or accept it when it is a real directory of the user's."""
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            path.mkdir(mode=mode, parents=True)
            os.chmod(path, mode)
            return
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != self.ctx.uid:
            raise self._unsafe(path, "owner")
        if info.st_mode & ~mode & 0o777:
            os.chmod(path, mode)  # launchd itself creates a missing log folder 0744

    def _agents_dir(self) -> None:
        folder = self.plist.parent
        try:
            info = os.lstat(folder)
        except FileNotFoundError:
            folder.mkdir(mode=0o755, parents=True)
            return
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != self.ctx.uid:
            raise self._unsafe(folder, "owner")
        if info.st_mode & _SHARED:
            raise self._unsafe(folder, "shared")

    def _current(self) -> bytes | None:
        """The plist on disk, None when missing; refuses anything we must not write through."""
        try:
            info = os.lstat(self.plist)
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(info.st_mode):
            raise self._unsafe(self.plist, "not_a_file")
        if info.st_nlink > 1:
            raise self._unsafe(self.plist, "hard_link")
        raw = self._read(self.plist, MAX_PLIST + 1)
        if raw is None or not is_ours(raw):
            raise self._fail("service.notOurs", path=visible(str(self.plist)))
        return raw

    def _read(self, path: Path, limit: int) -> bytes | None:
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            return None
        try:
            return os.read(fd, limit)
        finally:
            os.close(fd)

    def _write_plist(self, raw: bytes) -> None:
        folder = self.plist.parent
        pending = folder / f".{self.plist.name}.{os.getpid()}.tmp"
        with contextlib.suppress(FileNotFoundError):
            os.unlink(pending)
        fd = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        try:
            try:
                os.fchmod(fd, 0o644)  # launchd refuses group or world writable plists (122)
                os.write(fd, raw)
                os.fsync(fd)
            finally:
                os.close(fd)
            self._current()  # still absent or ours right before it is replaced
            os.replace(pending, self.plist)
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(pending)
            raise
        dir_fd = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)

    def _logs(self, spec: ServiceSpec) -> None:
        """The data and log folders 0700 and both log files 0600, made before launchd opens
        them: launchd ignores the plist's Umask for these and would create them readable."""
        self._private_dir(paths.data_dir(spec.env), 0o700)
        self._private_dir(spec.stderr_path.parent, 0o700)
        for log in (spec.stdout_path, spec.stderr_path):
            try:
                fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_APPEND, 0o600)
            except OSError:
                raise self._unsafe(log, "not_a_file") from None
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_uid != self.ctx.uid:
                    raise self._unsafe(log, "owner")
                os.fchmod(fd, 0o600)
            finally:
                os.close(fd)

    # --- the executable ----------------------------------------------------------------------

    def _executable(self) -> Path:
        exe = installed_command(self.ctx.argv0, self.ctx.which)
        if exe is None:
            raise self._fail("service.executableNotFound")
        interpreter = interpreter_of(exe, self.ctx.argv0)
        if interpreter is None:
            raise self._fail("service.executableNotFound")
        for path in (exe, Path(os.path.realpath(interpreter))):
            try:
                check_not_replaceable(path, uid=self.ctx.uid)
            except UnsafeExecutable as exc:
                raise self._fail(
                    f"hooks.error.exe.{exc.reason}", path=visible(str(exc.path))
                ) from None
        folder = privacy_folder(exe, self.ctx.home)
        if folder is not None:
            print(
                t("service.privacyFolder", self.ctx.loc, path=visible(str(exe)), folder=folder),
                file=self.ctx.err,
            )
        return exe

    def _spec(self, exe: Path) -> ServiceSpec:
        try:
            return build_spec(self.ctx.env, exe, self.ctx.loc)
        except SpecError as exc:
            raise self._fail("service.badEnv", name=exc.name) from None

    # --- install -----------------------------------------------------------------------------

    def install(self, dry_run: bool = False) -> int:
        return self._run(lambda: self._install(dry_run))

    def _install(self, dry_run: bool) -> int:
        spec = self._spec(self._executable())
        raw = render_plist(spec)
        if dry_run:
            self._say("service.dryRun", path=visible(str(self.plist)))
            print(raw.decode("utf-8"), file=self.ctx.out)
            self._say("service.dryRunEnv", names=", ".join(sorted(spec.env)))
            commands = [
                f"launchctl bootstrap {self.domain} {self.plist}",
                f"launchctl kickstart {self.target}",
            ]
            self._say("service.dryRunCommands", commands="; ".join(commands))
            return 0
        self._agents_dir()
        current = self._current()
        self._logs(spec)
        row = self._row()
        if current == raw:
            if row is not None and row.pid is not None:
                self._say("service.alreadyRunning")
                return self._report(row, spec.env)
            if row is not None:
                self._checked("kickstart", self.target)
            else:
                self._bootstrap()
        else:
            if current is not None:
                self._say("service.updated")
                diff = difflib.unified_diff(
                    current.decode("utf-8", "replace").splitlines(),
                    raw.decode("utf-8").splitlines(),
                    lineterm="",
                )
                for line in diff:
                    print(visible(line.expandtabs(4), TAIL_WIDTH), file=self.ctx.out)
            self._write_plist(raw)
            if row is not None:
                self._checked("bootout", self.target, ok=(0, NO_SUCH_PROCESS, NOT_FOUND))
                self._wait(lambda: self._row() is None)
            self._bootstrap()
        self._say("service.installed", path=visible(str(self.plist)))
        found = self._wait_for_daemon(spec)
        return self._report(found, spec.env)

    def _wait_for_daemon(self, spec: ServiceSpec) -> ListRow | None:
        found: list[ListRow | None] = [None]

        def reported() -> bool:
            row = self._row()
            found[0] = row
            status = self._status(spec.env)
            return bool(row and row.pid and status and status.pid == row.pid)

        self._wait(reported)
        return found[0]

    def _status(self, env: Mapping[str, str]) -> DaemonStatus | None:
        return read_status(paths.runtime_dir(env, self.ctx.uid), self.ctx.uid)

    def _report(self, row: ListRow | None, env: Mapping[str, str]) -> int:
        """What the user needs from the running service. 0 when it runs and reported."""
        status = self._status(env)
        if row is None or row.pid is None:
            self._say("service.notRunning")
            if status is not None:
                self._say("service.otherDaemon", pid=status.pid)
            return 1
        if status is None or status.pid != row.pid:
            self._say("service.notReported", pid=row.pid)
            return 1
        self._say("service.daemonReport", pid=status.pid)
        runtime = paths.runtime_dir(env, self.ctx.uid)
        if status.web == "on":
            session = read_session(runtime, self.ctx.uid)
            url = f"http://127.0.0.1:{session.port}/" if session else "-"
            self._say("service.web.on", url=url)
        else:
            self._say(f"service.web.{status.web}")
        if status.input == "granted":
            self._say("service.input.granted")
        elif status.input in ("none", "failed"):
            self._say(f"service.input.{status.input}")
        else:
            self._say("service.input.needed", app=visible(status.app))
            self._say("service.input.upgradeNote")
        return 0

    # --- uninstall ---------------------------------------------------------------------------

    def uninstall(self) -> int:
        return self._run(self._uninstall)

    def _uninstall(self) -> int:
        current = self._current()
        row = self._row()
        if current is None and row is None:
            self._say("service.nothingToUninstall")
            return 0
        self._checked("bootout", self.target, ok=(0, NO_SUCH_PROCESS, NOT_FOUND))
        self._wait(lambda: self._row() is None)
        if current is not None:
            self._current()  # still ours
            self.plist.unlink()
        self._say("service.uninstalled")
        self._say("service.logsKept", path=visible(str(paths.log_dir(self.ctx.env))))
        return 0

    # --- restart -----------------------------------------------------------------------------

    def restart(self) -> int:
        return self._run(self._restart)

    def _restart(self) -> int:
        if self._current() is None or self._row() is None:
            raise self._fail("service.notInstalled")
        self._checked("kickstart", "-k", self.target)
        self._say("service.restarted")
        return 0

    # --- status ------------------------------------------------------------------------------

    def status(self) -> int:
        return self._run(self._show_status)

    def _show_status(self) -> int:
        current = self._current()
        if current is None:
            self._say("service.state.missing")
            return 1
        self._say("service.state.ours", path=visible(str(self.plist)))
        env = _plist_env(current)
        row = self._row()
        if row is None:
            self._say("service.notLoaded")
        else:
            pid = "-" if row.pid is None else row.pid
            last = "-" if row.status is None else row.status
            self._say("service.loaded", pid=pid, status=last)
        code = self._report(row, env)
        self._mismatch(env)
        self._tail(paths.log_dir(env) / "service.err.log")
        return code

    def _mismatch(self, service_env: Mapping[str, str]) -> None:
        pairs = (
            (
                paths.runtime_dir(self.ctx.env, self.ctx.uid),
                paths.runtime_dir(service_env, self.ctx.uid),
            ),
            (paths.data_dir(self.ctx.env), paths.data_dir(service_env)),
        )
        for here, there in pairs:
            if here != there:
                self._say("service.envMismatch", here=visible(str(here)), there=visible(str(there)))

    def _tail(self, log: Path) -> None:
        try:
            fd = os.open(log, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            return
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != self.ctx.uid:
                return
            start = max(0, info.st_size - TAIL_BYTES)
            data = os.pread(fd, TAIL_BYTES, start)
        finally:
            os.close(fd)
        text = data.decode("utf-8", "replace").splitlines()
        if start > 0:
            text = text[1:]  # the first line was cut
        last = [line for line in text if line.strip()][-TAIL_LINES:]
        if not last:
            return
        self._say("service.logTail", path=visible(str(log)))
        for line in last:
            print("  " + visible(line, TAIL_WIDTH), file=self.ctx.out)


def _plist_env(raw: bytes) -> Mapping[str, str]:
    """The environment of a plist that passed `is_ours`, string values only."""
    data = plistlib.loads(raw)
    env = data.get("EnvironmentVariables")
    if not isinstance(env, dict):
        return {}
    return {k: v for k, v in env.items() if isinstance(k, str) and isinstance(v, str)}
