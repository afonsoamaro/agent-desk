"""What the run-at-login service runs, and with which environment.

The environment is an allowlist built at install time, never a copy of the installing shell: the
plist is world-readable, so a token or an exporter header in the shell must never reach it. Each
value kept is validated, and an invalid one refuses the install with the variable's name. The XDG
directories are carried when set because without them the service would compute another data
directory and another socket path, and the hooks would never reach it.
"""

import math
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from agent_desk import paths

LABEL = "local.agent-desk.daemon"
ARGS = ("run", "--service")
SYSTEM_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
OUT_LOG = "service.out.log"
ERR_LOG = "service.err.log"
MIN_PORT, MAX_PORT = 1024, 65535  # the range `web_port_from` accepts
MAX_WAIT = 86400.0  # `permission_wait` accepts 0 < seconds < this


class SpecError(Exception):
    """`name` is the environment variable whose value cannot be carried."""

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


@dataclass(frozen=True, slots=True)
class ServiceSpec:
    label: str
    program: Path
    args: tuple[str, ...]
    env: Mapping[str, str]
    stdout_path: Path
    stderr_path: Path


def _printable(value: str) -> bool:
    return bool(value) and all(ch.isprintable() for ch in value)


def _directory(value: str) -> bool:
    """Absolute, already normalized and printable: what a launchd plist can carry safely."""
    return _printable(value) and os.path.isabs(value) and os.path.normpath(value) == value


def _port(value: str) -> bool:
    return value.isascii() and value.isdigit() and MIN_PORT <= int(value) <= MAX_PORT


def _wait(value: str) -> bool:
    try:
        seconds = float(value)
    except ValueError:
        return False
    return _printable(value) and math.isfinite(seconds) and 0 < seconds < MAX_WAIT


OPTIONAL: Mapping[str, Callable[[str], bool]] = {
    "XDG_CONFIG_HOME": _directory,
    "XDG_DATA_HOME": _directory,
    "XDG_RUNTIME_DIR": _directory,
    "AGENT_DESK_CONFIG": _directory,
    "AGENT_DESK_WEB_PORT": _port,
    "AGENT_DESK_PERMISSION_WAIT": _wait,
}
ALWAYS = ("HOME", "PATH", "AGENT_DESK_LOCALE", "OTEL_TRACES_EXPORTER")


def service_env(env: Mapping[str, str], locale: str) -> dict[str, str]:
    """The service's environment: the fixed names, plus each optional one set in `env`."""
    home = str(paths.home_dir(env))
    if not _directory(home):
        raise SpecError("HOME")
    out = {
        "HOME": home,
        "PATH": SYSTEM_PATH,  # the daemon runs no command; plugins get the system tools only
        "AGENT_DESK_LOCALE": locale,
        "OTEL_TRACES_EXPORTER": "none",  # the console exporter would log a span per hook
    }
    for name, valid in OPTIONAL.items():
        value = env.get(name)
        if value is None or value == "":
            continue
        if not valid(value):
            raise SpecError(name)
        out[name] = value
    return out


def build_spec(env: Mapping[str, str], executable: Path, locale: str) -> ServiceSpec:
    """The service for `executable` (absolute), with the allowlisted part of `env`."""
    carried = service_env(env, locale)
    logs = paths.log_dir(carried)  # the directory the service itself will compute
    return ServiceSpec(
        label=LABEL,
        program=executable,
        args=ARGS,
        env=carried,
        stdout_path=logs / OUT_LOG,
        stderr_path=logs / ERR_LOG,
    )
