"""The LaunchAgent plist and the `launchctl` calls, as pure functions plus one injected runner.

The plist decides what runs at every login, so it is rendered byte for byte from a spec
(`plistlib`, XML, sorted keys: a snapshot test holds it), and a file is treated as ours only when
it parses and runs exactly our label, an absolute `agent-desk` and `run --service`. Only the
modern subcommands are used (`bootstrap`, `bootout`, `kickstart`, `enable`), always by absolute
path; `list` with no argument is read by its three documented columns, and `print` never is
(its output "is NOT API").
"""

import plistlib
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from agent_desk.service.spec import ARGS, LABEL, ServiceSpec

LAUNCHCTL = "/bin/launchctl"
PLIST_NAME = f"{LABEL}.plist"
MAX_PLIST = 64 * 1024
THROTTLE_SECONDS = 30  # a broken install costs one start every 30 s, not every 10
UMASK = 0o077
TIMEOUT = 15.0

# launchctl exit codes (`launchctl error <n>`), measured on macOS 27.2
NO_SUCH_PROCESS = 3
IO_ERROR = 5  # bootstrap of a label that is loaded or still tearing down
IN_PROGRESS = 37
NOT_FOUND = 113
DISABLED = 119
BAD_PERMISSIONS = 122


def render_plist(spec: ServiceSpec) -> bytes:
    """The plist for `spec`. Restarted after a non-zero exit or a crash, never after exit 0."""
    data = {
        "Label": spec.label,
        "ProgramArguments": [str(spec.program), *spec.args],
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False, "Crashed": True},
        "ThrottleInterval": THROTTLE_SECONDS,
        "LimitLoadToSessionType": "Aqua",
        "StandardOutPath": str(spec.stdout_path),
        "StandardErrorPath": str(spec.stderr_path),
        "Umask": UMASK,  # plistlib writes the decimal 63 the man page asks for
        "EnvironmentVariables": dict(spec.env),
    }
    return plistlib.dumps(data, fmt=plistlib.FMT_XML, sort_keys=True)


def is_ours(raw: bytes) -> bool:
    """True when `raw` is a plist agent-desk wrote: our label running `<abs>/agent-desk run
    --service`. Anything else with our file name is somebody else's and is left alone."""
    if len(raw) > MAX_PLIST:
        return False
    try:
        data = plistlib.loads(raw)
    except Exception:
        return False
    if not isinstance(data, dict) or data.get("Label") != LABEL:
        return False
    argv = data.get("ProgramArguments")
    if not isinstance(argv, list) or not all(isinstance(a, str) for a in argv) or not argv:
        return False
    program = PurePosixPath(argv[0])
    return program.is_absolute() and program.name == "agent-desk" and tuple(argv[1:]) == ARGS


@dataclass(frozen=True, slots=True)
class ListRow:
    pid: int | None  # None: loaded, not running
    status: int | None  # the last exit status, None when launchctl shows none


def _number(field: str) -> int | None:
    if field == "-":
        return None
    sign = -1 if field.startswith("-") else 1
    digits = field[1:] if sign < 0 else field
    if not (digits.isascii() and digits.isdigit()):
        raise ValueError(field)
    return sign * int(digits)


def parse_list(text: str, label: str = LABEL) -> ListRow | None:
    """The row of `label` in `launchctl list` (`PID\\tStatus\\tLabel`), or None when it is not
    there or the row cannot be read."""
    for line in text.splitlines():
        fields = line.split("\t")
        if len(fields) != 3 or fields[2] != label:
            continue
        try:
            return ListRow(_number(fields[0]), _number(fields[1]))
        except ValueError:
            return None
    return None


@dataclass(frozen=True, slots=True)
class Completed:
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[Sequence[str]], Completed]


def run_launchctl(argv: Sequence[str]) -> Completed:
    """The real runner: `/bin/launchctl` with no shell and a minimal environment."""
    try:
        done = subprocess.run(
            [LAUNCHCTL, *argv],
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
            check=False,
            env={"PATH": "/usr/bin:/bin", "HOME": str(Path.home())},
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return Completed(-1, "", type(exc).__name__)
    return Completed(done.returncode, done.stdout, done.stderr)


def plist_path(home: Path) -> Path:
    return home / "Library" / "LaunchAgents" / PLIST_NAME
