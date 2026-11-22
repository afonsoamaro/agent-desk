"""The status file: how `agent-desk service status` learns what the running daemon knows.

Only the daemon can tell whether it holds the Input Monitoring permission (`IOHIDCheckAccess`
answers for the calling process), so it writes `status.json` into the runtime directory when it
starts and removes it when it stops. Same rules as the session file: created 0600 and put in
place atomically; trusted only in a private runtime directory, as a regular file (never a link)
owned by the user, small, with exactly the expected keys and values. `app` is the binary the
permission belongs to; it goes into this file and never into a log.
"""

import contextlib
import json
import os
import stat
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal, get_args

from agent_desk.daemon.transport import check_runtime_dir, prepare_runtime_dir

STATUS_NAME = "status.json"
MAX_SIZE = 4096
VERSION = 1
_OTHERS = stat.S_IRWXG | stat.S_IRWXO

Mode = Literal["service", "foreground"]
InputState = Literal["granted", "denied", "unknown", "failed", "none"]
WebState = Literal["on", "port_unavailable", "session_failed"]
_KEYS = {"v", "pid", "mode", "input", "web", "app"}


@dataclass(frozen=True, slots=True)
class DaemonStatus:
    pid: int
    mode: Mode
    input: InputState
    web: WebState
    app: str


def write_status(runtime_dir: Path, status: DaemonStatus, uid: int) -> None:
    prepare_runtime_dir(runtime_dir, uid)
    final = runtime_dir / STATUS_NAME
    pending = runtime_dir / f".{STATUS_NAME}.{os.getpid()}.tmp"
    with contextlib.suppress(FileNotFoundError):
        os.unlink(pending)
    fd = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        try:
            body = json.dumps({"v": VERSION, **asdict(status)}, ensure_ascii=True)
            os.write(fd, body.encode("ascii"))
        finally:
            os.close(fd)
        os.replace(pending, final)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(pending)
        raise


def read_status(runtime_dir: Path, uid: int) -> DaemonStatus | None:
    """The running daemon's status, or None for anything missing or not trustworthy."""
    if not check_runtime_dir(runtime_dir, uid):
        return None
    try:
        fd = os.open(runtime_dir / STATUS_NAME, os.O_RDONLY | os.O_NOFOLLOW)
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


def _parse(raw: bytes) -> DaemonStatus | None:
    try:
        data = json.loads(raw.decode("ascii"))
    except ValueError:
        return None
    if not isinstance(data, dict) or set(data) != _KEYS or data["v"] != VERSION:
        return None
    pid, mode, state, web, app = (data[k] for k in ("pid", "mode", "input", "web", "app"))
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return None
    if mode not in get_args(Mode) or state not in get_args(InputState):
        return None
    if web not in get_args(WebState):
        return None
    if not isinstance(app, str) or not os.path.isabs(app) or not app.isprintable():
        return None
    return DaemonStatus(pid, mode, state, web, app)


def remove_status(runtime_dir: Path, pid: int | None = None) -> None:
    """Remove the file, but only when it is this daemon's (a newer one may have replaced it)."""
    me = os.getpid() if pid is None else pid
    try:
        fd = os.open(runtime_dir / STATUS_NAME, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return
    try:
        raw = os.read(fd, MAX_SIZE + 1)
    finally:
        os.close(fd)
    current = _parse(raw)
    if current is not None and current.pid != me:
        return
    with contextlib.suppress(FileNotFoundError):
        os.unlink(runtime_dir / STATUS_NAME)
