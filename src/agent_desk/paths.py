"""Where agent-desk keeps its config, data and runtime socket.

This module only computes paths. Creating the runtime directory (mode 0700) and checking
that the current user owns it belongs to the daemon: the fallback lives under /tmp, which
any local user can write to.
"""

import os
from collections.abc import Mapping
from pathlib import Path

APP_NAME = "agent-desk"
SOCKET_NAME = "d.sock"

# macOS caps unix socket paths at 104 bytes (Linux at 108). The 4-byte margin keeps a
# trailing NUL and any platform difference out of the picture.
SOCKET_PATH_LIMIT = 100


def _environ(env: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if env is None else env


def _home(env: Mapping[str, str]) -> Path:
    return Path(env["HOME"]) if env.get("HOME") else Path.home()


def home_dir(env: Mapping[str, str] | None = None) -> Path:
    """`HOME`, else the account's home directory."""
    return _home(_environ(env))


def config_dir(env: Mapping[str, str] | None = None) -> Path:
    e = _environ(env)
    base = Path(e["XDG_CONFIG_HOME"]) if e.get("XDG_CONFIG_HOME") else _home(e) / ".config"
    return base / APP_NAME


def claude_projects_dir(env: Mapping[str, str] | None = None) -> Path:
    """Where Claude Code keeps its session transcripts: `$CLAUDE_CONFIG_DIR/projects`, else
    `~/.claude/projects`. A LaunchAgent does not inherit a shell's `CLAUDE_CONFIG_DIR`, so the
    config can name the directory too (`usage.transcripts_dir`)."""
    e = _environ(env)
    base = Path(e["CLAUDE_CONFIG_DIR"]) if e.get("CLAUDE_CONFIG_DIR") else _home(e) / ".claude"
    return base / "projects"


def config_file(env: Mapping[str, str] | None = None) -> Path:
    """`AGENT_DESK_CONFIG` overrides the file, not the directory."""
    e = _environ(env)
    override = e.get("AGENT_DESK_CONFIG")
    return Path(override) if override else config_dir(e) / "config.toml"


def data_dir(env: Mapping[str, str] | None = None) -> Path:
    e = _environ(env)
    base = Path(e["XDG_DATA_HOME"]) if e.get("XDG_DATA_HOME") else _home(e) / ".local" / "share"
    return base / APP_NAME


def log_dir(env: Mapping[str, str] | None = None) -> Path:
    """Where the run-at-login service writes its two log files."""
    return data_dir(env) / "logs"


def runtime_dir(env: Mapping[str, str] | None = None, uid: int | None = None) -> Path:
    """`$XDG_RUNTIME_DIR/agent-desk` when the socket path fits, else `/tmp/agent-desk-<uid>`.

    The result never depends on $HOME, so a long home directory cannot break the socket.
    """
    e = _environ(env)
    xdg = e.get("XDG_RUNTIME_DIR")
    if xdg:
        candidate = Path(xdg) / APP_NAME
        if len(os.fsencode(candidate / SOCKET_NAME)) < SOCKET_PATH_LIMIT:
            return candidate
    return Path("/tmp") / f"{APP_NAME}-{os.getuid() if uid is None else uid}"


def socket_path(env: Mapping[str, str] | None = None, uid: int | None = None) -> Path:
    return runtime_dir(env, uid) / SOCKET_NAME
