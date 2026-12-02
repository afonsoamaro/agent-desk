"""A fake `launchctl` for the `gui/<uid>` domain, and a temporary home with an installed tool.

The fake mirrors what was measured on macOS 27.2: `bootstrap` of a loaded label answers 5,
`bootout` of a missing one 3, `kickstart` of a missing one 113, a disabled label 119, and a plist
that is group or world writable 122. When a job starts it can write the daemon's status file,
the way the real daemon does, so the install flow sees the daemon report.
"""

import dataclasses
import io
import os
import stat
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from agent_desk.daemon.status import DaemonStatus, write_status
from agent_desk.service.launchd import Completed
from agent_desk.service.manager import Context, LaunchAgentManager
from agent_desk.service.spec import LABEL
from tests.daemon_helpers import short_dir

UID = os.getuid()


@dataclass
class FakeLaunchctl:
    uid: int = UID
    loaded: dict[str, int | None] = field(default_factory=dict)
    disabled: set[str] = field(default_factory=set)
    calls: list[tuple[str, ...]] = field(default_factory=list)
    bootstrap_busy: list[int] = field(default_factory=list)  # codes answered before success
    teardown_lag: int = 0  # `list` calls that still show a label after `bootout`
    list_garbage: bool = False
    fail: dict[str, Completed] = field(default_factory=dict)  # subcommand -> forced answer
    on_start: Callable[[int], None] | None = None
    next_pid: int = 4000
    _lagging: dict[str, int] = field(default_factory=dict)

    def __call__(self, argv: Sequence[str]) -> Completed:
        args = tuple(argv)
        self.calls.append(args)
        if args[0] in self.fail:
            return self.fail[args[0]]
        handler = getattr(self, "_" + args[0], None)
        return handler(args[1:]) if handler else Completed(64, "", "Unrecognized subcommand")

    def subcommands(self) -> list[str]:
        return [c[0] for c in self.calls]

    def _start(self, label: str) -> int:
        self.next_pid += 1
        self.loaded[label] = self.next_pid
        if self.on_start is not None:
            self.on_start(self.next_pid)
        return self.next_pid

    def _bootstrap(self, args: tuple[str, ...]) -> Completed:
        assert args[0] == f"gui/{self.uid}"
        if self.bootstrap_busy:
            return Completed(self.bootstrap_busy.pop(0), "", "Bootstrap failed: busy")
        path = Path(args[1])
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            return Completed(122, "", "Bootstrap failed: 122: Path had bad ownership/permissions")
        if LABEL in self.disabled:
            return Completed(119, "", "Bootstrap failed: 119: Service is disabled")
        if LABEL in self.loaded or LABEL in self._lagging:
            return Completed(5, "", "Bootstrap failed: 5: Input/output error")
        self._start(LABEL)
        return Completed(0, "", "")

    def _bootout(self, args: tuple[str, ...]) -> Completed:
        label = args[0].rsplit("/", 1)[-1]
        if label not in self.loaded:
            return Completed(3, "", "Boot-out failed: 3: No such process")
        del self.loaded[label]
        if self.teardown_lag:
            self._lagging[label] = self.teardown_lag
        return Completed(0, "", "")

    def _kickstart(self, args: tuple[str, ...]) -> Completed:
        label = args[-1].rsplit("/", 1)[-1]
        if label not in self.loaded:
            return Completed(113, "", "Could not find service")
        self._start(label)
        return Completed(0, "", "")

    def _enable(self, args: tuple[str, ...]) -> Completed:
        self.disabled.discard(args[0].rsplit("/", 1)[-1])
        return Completed(0, "", "")

    def _list(self, _args: tuple[str, ...]) -> Completed:
        if self.list_garbage:
            return Completed(0, "garbage without tabs\n", "")
        rows = ["PID\tStatus\tLabel", "1\t0\tcom.apple.example"]
        for label, pid in self.loaded.items():
            rows.append(f"{'-' if pid is None else pid}\t0\t{label}")
        for label in list(self._lagging):
            rows.append(f"-\t0\t{label}")
            self._lagging[label] -= 1
            if self._lagging[label] <= 0:
                del self._lagging[label]
        return Completed(0, "\n".join(rows) + "\n", "")


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


@dataclass
class Setup:
    home: Path
    runtime: Path
    exe: Path
    python: Path
    launchctl: FakeLaunchctl
    clock: FakeClock
    out: io.StringIO
    err: io.StringIO
    env: dict[str, str]

    @property
    def plist(self) -> Path:
        return self.home / "Library" / "LaunchAgents" / f"{LABEL}.plist"

    @property
    def logs(self) -> Path:
        return self.home / ".local" / "share" / "agent-desk" / "logs"

    def manager(self, **changes: object) -> LaunchAgentManager:
        ctx = Context(
            runner=self.launchctl,
            home=self.home,
            uid=UID,
            env=self.env,
            loc="en",
            out=self.out,
            err=self.err,
            monotonic=self.clock.monotonic,
            sleep=self.clock.sleep,
            argv0=str(self.exe),
            which=lambda _name: None,
        )
        return LaunchAgentManager(dataclasses.replace(ctx, **changes))  # type: ignore[arg-type]

    def report(self, pid: int, *, input_state: str = "granted", web: str = "on") -> None:
        status = DaemonStatus(pid, "service", input_state, web, str(self.python))  # type: ignore[arg-type]
        write_status(self.runtime / "agent-desk", status, UID)

    def output(self) -> str:
        text = self.out.getvalue() + self.err.getvalue()
        self.out.seek(0)
        self.out.truncate()
        self.err.seek(0)
        self.err.truncate()
        return text


def install_tool(folder: Path) -> tuple[Path, Path]:
    """A console script `agent-desk` whose `#!` names a `python3` next to it."""
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o755)
    python = folder / "python3"
    python.write_bytes(b"")
    python.chmod(0o755)
    exe = folder / "agent-desk"
    exe.write_bytes(b"#!" + os.fsencode(python) + b"\nimport sys\n")
    exe.chmod(0o755)
    return exe, python


@contextmanager
def temporary_setup(tmp_path: Path, *, reports: bool = True) -> Iterator[Setup]:
    """A home in `tmp_path`, a runtime dir short enough for a socket, and the fake."""
    tmp_path.chmod(0o755)
    home = tmp_path / "home"
    home.mkdir(mode=0o755)
    exe, python = install_tool(tmp_path / "tool" / "bin")
    with short_dir() as runtime:
        env = {"HOME": str(home), "XDG_RUNTIME_DIR": str(runtime)}
        setup = Setup(
            home,
            runtime,
            exe,
            python,
            FakeLaunchctl(),
            FakeClock(),
            io.StringIO(),
            io.StringIO(),
            env,
        )
        if reports:
            setup.launchctl.on_start = setup.report
        yield setup
