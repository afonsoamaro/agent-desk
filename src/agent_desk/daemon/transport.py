"""Local transport between `agent-desk hook` and the daemon, and its security checks.

The socket decides who may approve tool calls, so both ends verify instead of trusting:
the runtime directory must be a real directory owned by the user with no group or other
access, the socket file must be a socket owned by the user, and the peer's uid must be the
user's. A client that fails any check behaves as if the daemon were down (the terminal
prompt carries on); a server that fails the peer check drops the connection.

Wire format: one JSON object per line, one request line and at most one reply line.
This module has no asyncio import on purpose: the hook process imports it and must start fast.
"""

import json
import os
import socket
import stat
import struct
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Literal, Protocol

WIRE_VERSION = 1
DEFAULT_PERMISSION_WAIT = 590.0
# macOS caps unix socket paths at 104 bytes (Linux at 108).
SOCKET_PATH_MAX = 104
MAX_REPLY_BYTES = 1024 * 1024
CONNECT_TIMEOUT = 1.0

_GROUP_OTHER = stat.S_IRWXG | stat.S_IRWXO


class RuntimeDirError(Exception):
    """The runtime directory or the socket path cannot be used safely."""


class AlreadyRunningError(Exception):
    """Another daemon is listening on the socket."""


def permission_wait(env: Mapping[str, str]) -> float:
    """Seconds the daemon waits for a decision (`AGENT_DESK_PERMISSION_WAIT`, default 590)."""
    raw = env.get("AGENT_DESK_PERMISSION_WAIT")
    if not raw:
        return DEFAULT_PERMISSION_WAIT
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_PERMISSION_WAIT
    return value if 0 < value < 86400 else DEFAULT_PERMISSION_WAIT


def encode_line(message: Mapping[str, object]) -> bytes:
    return json.dumps(message, separators=(",", ":")).encode("ascii") + b"\n"


def peer_uid(sock: socket.socket) -> int | None:
    """Uid of the process on the other end of a connected unix socket, or None if unknown."""
    try:
        if sys.platform == "darwin":
            # LOCAL_PEERCRED (level SOL_LOCAL=0, option 1) returns a struct xucred:
            # cr_version (u32), cr_uid (u32), cr_ngroups (i16), cr_groups[16] (u32) = 76 bytes.
            buf = sock.getsockopt(0, 1, 76)
            return int(struct.unpack_from("=II", buf)[1])
        if sys.platform.startswith("linux"):
            buf = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
            return int(struct.unpack("3i", buf)[1])
    except OSError:
        return None
    return None


def check_runtime_dir(path: Path, uid: int) -> bool:
    """True if `path` is a real directory owned by `uid` with no group/other access."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode) and st.st_uid == uid and not st.st_mode & _GROUP_OTHER


def check_socket_file(path: Path, uid: int) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISSOCK(st.st_mode) and st.st_uid == uid


def prepare_runtime_dir(path: Path, uid: int) -> None:
    """Create `path` (0700) if missing and make sure it is private and ours, or raise."""
    try:
        os.mkdir(path, 0o700)
    except FileExistsError:
        pass
    except OSError as err:
        raise RuntimeDirError(f"cannot create {path}") from err
    try:
        st = os.lstat(path)
    except OSError as err:
        raise RuntimeDirError(f"cannot inspect {path}") from err
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != uid:
        raise RuntimeDirError(f"{path} is not a directory owned by the current user")
    if st.st_mode & _GROUP_OTHER:
        os.chmod(path, 0o700)
    if not check_runtime_dir(path, uid):
        raise RuntimeDirError(f"{path} is not private")


def _probe(path: Path) -> Literal["live", "dead", "unknown"]:
    """Whether a daemon answers on `path`: refused or missing is dead, a connect is live."""
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    probe.settimeout(CONNECT_TIMEOUT)
    try:
        probe.connect(str(path))
    except ConnectionRefusedError, FileNotFoundError:
        return "dead"
    except OSError:
        return "unknown"
    finally:
        probe.close()
    return "live"


def is_running(path: Path) -> bool:
    """True when a daemon listens on `path`. A probe that cannot tell counts as running: the
    callers use this to refuse, and refusing is the safe answer."""
    return _probe(path) != "dead"


def bind_unix_socket(path: Path, uid: int) -> socket.socket:
    """Bind a listening, non-blocking unix socket at `path` with mode 0600.

    A stale socket (nothing listening) is replaced; a live one raises AlreadyRunningError;
    anything that is not a socket is never touched.
    """
    if len(os.fsencode(path)) >= SOCKET_PATH_MAX:
        raise RuntimeDirError(f"socket path is too long for this platform: {path}")
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        st = None
    if st is not None:
        if not stat.S_ISSOCK(st.st_mode):
            raise RuntimeDirError(f"{path} exists and is not a socket")
        probe = _probe(path)
        if probe == "live":
            raise AlreadyRunningError(str(path))
        if probe == "unknown":
            raise RuntimeDirError(f"cannot probe {path}")
        os.unlink(path)
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    # umask so the socket file is born 0600; the chmod below is belt and braces.
    old_umask = os.umask(0o177)
    try:
        sock.bind(str(path))
    except OSError:
        sock.close()
        raise
    finally:
        os.umask(old_umask)
    os.chmod(path, 0o600)
    sock.listen(socket.SOMAXCONN)
    sock.setblocking(False)
    return sock


class Transport(Protocol):
    """What the hook needs from a transport. Other platforms implement the same two methods."""

    def send(self, message: Mapping[str, object]) -> None:
        """Deliver `message`; no reply expected. Never raises."""
        ...

    def ask(self, message: Mapping[str, object], timeout: float) -> dict[str, object] | None:
        """Deliver `message` and wait for one reply; None on any failure. Never raises."""
        ...


class UnixTransport:
    def __init__(
        self, path: Path, uid: int | None = None, *, connect_timeout: float = CONNECT_TIMEOUT
    ) -> None:
        self._path = path
        self._uid = os.getuid() if uid is None else uid
        self._connect_timeout = connect_timeout

    def _connect(self) -> socket.socket | None:
        if not check_runtime_dir(self._path.parent, self._uid):
            return None
        if not check_socket_file(self._path, self._uid):
            return None
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(self._connect_timeout)
            sock.connect(str(self._path))
            if peer_uid(sock) != self._uid:
                sock.close()
                return None
        except OSError:
            sock.close()
            return None
        return sock

    def send(self, message: Mapping[str, object]) -> None:
        sock = self._connect()
        if sock is None:
            return
        try:
            sock.sendall(encode_line(message))
        except OSError:
            pass
        finally:
            sock.close()

    def ask(self, message: Mapping[str, object], timeout: float) -> dict[str, object] | None:
        sock = self._connect()
        if sock is None:
            return None
        try:
            sock.sendall(encode_line(message))
            sock.settimeout(timeout)
            buf = b""
            while b"\n" not in buf and len(buf) <= MAX_REPLY_BYTES:
                chunk = sock.recv(65536)
                if not chunk:
                    return None
                buf += chunk
            reply = json.loads(buf.split(b"\n", 1)[0])
        except OSError, ValueError:
            return None
        finally:
            sock.close()
        return reply if isinstance(reply, dict) else None
