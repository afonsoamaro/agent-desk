"""The session file: how `agent-desk open` learns the port and the token of a running daemon.

The daemon writes `web.json` into the runtime directory (the user-only directory the hook socket
lives in) when the virtual display starts and removes it when it stops. The file is created 0600
and put in place atomically. A reader trusts it only if the directory is a real directory owned by
the user that nobody else can enter, and the file is a regular file (never a link) owned by the
user that nobody else can read, with exactly a port and a well-formed token in it.
"""

import contextlib
import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from agent_desk.daemon.transport import check_runtime_dir, prepare_runtime_dir

SESSION_NAME = "web.json"
MIN_TOKEN = 43
MAX_SIZE = 4096
_TOKEN = re.compile(r"[A-Za-z0-9_-]+")
_OTHERS = stat.S_IRWXG | stat.S_IRWXO


@dataclass(frozen=True, slots=True)
class Session:
    port: int
    token: str


def write_session(runtime_dir: Path, port: int, token: str, uid: int) -> None:
    prepare_runtime_dir(runtime_dir, uid)
    final = runtime_dir / SESSION_NAME
    pending = runtime_dir / f".{SESSION_NAME}.{os.getpid()}.tmp"
    with contextlib.suppress(FileNotFoundError):
        os.unlink(pending)  # a leftover of an earlier run of this very pid
    fd = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        try:
            os.write(fd, json.dumps({"port": port, "token": token}).encode("ascii"))
        finally:
            os.close(fd)
        os.replace(pending, final)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(pending)
        raise


def read_session(runtime_dir: Path, uid: int) -> Session | None:
    """The session of a running daemon, or None for anything that is missing or not trustworthy."""
    if not check_runtime_dir(runtime_dir, uid):
        return None
    try:
        fd = os.open(runtime_dir / SESSION_NAME, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != uid or info.st_mode & _OTHERS:
            return None
        if info.st_size > MAX_SIZE:
            return None
        raw = os.read(fd, MAX_SIZE + 1)
    finally:
        os.close(fd)
    return _parse(raw)


def _parse(raw: bytes) -> Session | None:
    try:
        data = json.loads(raw.decode("ascii"))
    except ValueError:
        return None
    if not isinstance(data, dict) or set(data) != {"port", "token"}:
        return None
    port, token = data["port"], data["token"]
    if not isinstance(port, int) or isinstance(port, bool) or not 1024 <= port <= 65535:
        return None
    if not isinstance(token, str) or len(token) < MIN_TOKEN or not _TOKEN.fullmatch(token):
        return None
    return Session(port, token)


def remove_session(runtime_dir: Path) -> None:
    with contextlib.suppress(FileNotFoundError):
        os.unlink(runtime_dir / SESSION_NAME)
