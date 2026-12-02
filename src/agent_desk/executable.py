"""Find the installed `agent-desk` and refuse one that somebody else could replace.

A hook that points at the tool decides what runs before every tool call, and a `PermissionRequest`
hook can approve commands. So the path written into another program's configuration is the
absolute path of a real file, and neither that file nor any directory above it may be writable
by group or others, or owned by anybody but the user (or root): a replaced binary there, or a
renamed folder on the way to it, would approve everything. A sticky directory owned by root
(`/tmp`) is the one exception, because others cannot rename or remove what is not theirs in it.
"""

import os
import stat
import sys
from collections.abc import Callable
from pathlib import Path

NAME = "agent-desk"
_OTHERS = stat.S_IWGRP | stat.S_IWOTH
_SHEBANG_LIMIT = 4096
PATH_MAX = 4096  # PROC_PIDPATHINFO_MAXSIZE
# Folders macOS guards with a privacy prompt: a launchd job run from one of them may not start.
PRIVACY_FOLDERS = ("Desktop", "Documents", "Downloads")
ICLOUD_DRIVE = ("Library", "Mobile Documents")


class UnsafeExecutable(Exception):
    """`reason` is a catalog key suffix: `missing`, `writable`, `owner`, `parent_writable`
    or `parent_owner`."""

    def __init__(self, path: Path, reason: str) -> None:
        super().__init__(reason)
        self.path = path
        self.reason = reason


def installed_command(argv0: str, which: Callable[[str], str | None]) -> Path | None:
    """The absolute path of the console script that launched this process, else the one on PATH.

    `python -m agent_desk` from a checkout has neither, and a hook pointing into a build
    directory breaks silently, so the answer is None and the caller refuses.
    """
    candidate = Path(argv0)
    if candidate.name == NAME and candidate.is_file():
        return Path(os.path.abspath(candidate))
    found = which(NAME)
    return Path(os.path.abspath(found)) if found else None


def check_not_replaceable(path: Path, *, uid: int | None = None) -> None:
    """Raise `UnsafeExecutable` unless the file and every directory above it are the user's (or
    root's) and closed to group and others. A link is followed: the real file's chain is checked
    too."""
    me = os.getuid() if uid is None else uid
    seen: set[Path] = set()
    for candidate in (path, Path(os.path.realpath(path))):
        if candidate in seen:
            continue
        seen.add(candidate)
        try:
            info = candidate.stat()
        except OSError:
            raise UnsafeExecutable(candidate, "missing") from None
        if not stat.S_ISREG(info.st_mode):
            raise UnsafeExecutable(candidate, "missing")
        if info.st_mode & _OTHERS:
            raise UnsafeExecutable(candidate, "writable")
        if info.st_uid not in (me, 0):
            raise UnsafeExecutable(candidate, "owner")
        for directory in candidate.parents:
            try:
                above = directory.stat()
            except OSError:
                raise UnsafeExecutable(directory, "missing") from None
            if above.st_uid not in (me, 0):
                raise UnsafeExecutable(directory, "parent_owner")
            sticky_root = above.st_mode & stat.S_ISVTX and above.st_uid == 0
            if above.st_mode & _OTHERS and not sticky_root:
                raise UnsafeExecutable(directory, "parent_writable")


def interpreter_of(script: Path, argv0: str) -> Path | None:
    """The interpreter that runs `script`: the absolute path on its `#!` line when that line is a
    plain path to an existing Python, else this process's interpreter when `script` is what
    launched it (a `/bin/sh` launcher), else None.

    Under launchd the process image is the interpreter, so the Input Monitoring grant and the
    "not replaceable" check belong to it, not to the script.
    """
    try:
        with open(script, "rb") as f:
            first = f.readline(_SHEBANG_LIMIT)
    except OSError:
        first = b""
    if first.startswith(b"#!"):
        try:
            line = first[2:].decode("utf-8").strip()
        except UnicodeDecodeError:
            line = ""
        if line and " " not in line and "\t" not in line and os.path.isabs(line):
            candidate = Path(line)
            if candidate.name.startswith("python") and candidate.is_file():
                return candidate
    try:
        same = Path(argv0).is_file() and os.path.samefile(argv0, script)
    except OSError:
        same = False
    return Path(sys.executable) if same and sys.executable else None


def process_image() -> Path:
    """The binary this process runs as: what the system shows in its privacy lists.

    On macOS that is `proc_pidpath` (the real Mach-O file, whatever symlink started it);
    elsewhere the real path of the interpreter.
    """
    if sys.platform == "darwin":
        import ctypes

        libproc = ctypes.CDLL("/usr/lib/libproc.dylib")
        pidpath = libproc.proc_pidpath
        pidpath.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
        pidpath.restype = ctypes.c_int
        buf = ctypes.create_string_buffer(PATH_MAX)
        if pidpath(os.getpid(), buf, PATH_MAX) > 0:
            return Path(os.fsdecode(buf.value))
    return Path(os.path.realpath(sys.executable))


def privacy_folder(path: Path, home: Path) -> str | None:
    """The protected folder `path` lives in (`Documents`, `iCloud Drive`, ...), or None."""
    try:
        parts = Path(os.path.abspath(path)).relative_to(Path(os.path.abspath(home))).parts
    except ValueError:
        return None
    if len(parts) > 1 and parts[0] in PRIVACY_FOLDERS:
        return parts[0]
    if len(parts) > 2 and parts[:2] == ICLOUD_DRIVE:
        return "iCloud Drive"
    return None
