"""What `agent-desk run --service` does differently: bounded logs and calm exits.

launchd never rotates `StandardErrorPath`, and a crash loop appends a traceback every 30 s, so the
error log is trimmed at every start and each run's log records are capped. A condition a restart
cannot fix (another daemon, an unsafe runtime directory) exits 0 so launchd does not respawn, but
only after the process has lived 10 s: Apple's guide warns that a job that exits sooner may be
taken for a crash.
"""

import logging
import os
import stat
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TextIO

LOG_LIMIT = 1024 * 1024
LOG_KEEP = 256 * 1024
MIN_UPTIME = 10.0
LIMIT_LINE = "log limit reached; dropping records until restart"
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def trim_log_fd(
    fd: int,
    path: Path,
    *,
    limit: int = LOG_LIMIT,
    keep: int = LOG_KEEP,
    uid: int | None = None,
) -> bool:
    """Cut the log behind `fd` to its last `keep` bytes, from a line start, once it is over
    `limit`.

    launchd opens the log write-only, so the tail is read through `path`, and only when `path`
    is that very file (same device and inode), a regular file owned by the user. A terminal, a
    pipe, `/dev/null` or any other file is left alone. True when the log was trimmed.
    """
    me = os.getuid() if uid is None else uid
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != me or info.st_size <= limit:
            return False
        reader = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            same = os.fstat(reader)
            if (same.st_dev, same.st_ino) != (info.st_dev, info.st_ino):
                return False
            tail = os.pread(reader, keep, info.st_size - keep)
        finally:
            os.close(reader)
        start = tail.find(b"\n")
        tail = tail[start + 1 :] if start >= 0 else b""
        os.ftruncate(fd, 0)
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, tail)
    except OSError:
        return False
    return True


class CappedHandler(logging.StreamHandler[TextIO]):
    """Writes records until `cap` bytes, then one fixed line, then nothing until restart."""

    def __init__(self, stream: TextIO, cap: int = LOG_LIMIT) -> None:
        super().__init__(stream)
        self.cap = cap
        self.written = 0
        self.capped = False

    def emit(self, record: logging.LogRecord) -> None:
        if self.capped:
            return
        try:
            line = self.format(record) + self.terminator
        except Exception:
            self.handleError(record)
            return
        size = len(line.encode("utf-8", "replace"))
        if self.written + size > self.cap:
            self.capped = True
            line = LIMIT_LINE + self.terminator
        else:
            self.written += size
        try:
            self.stream.write(line)
            self.flush()
        except Exception:
            self.handleError(record)


def configure_service_logging(stream: TextIO | None = None, cap: int = LOG_LIMIT) -> CappedHandler:
    """Send the `agent_desk` loggers to `stream` (stderr) through one capped handler."""
    handler = CappedHandler(sys.stderr if stream is None else stream, cap)
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    logger = logging.getLogger("agent_desk")
    for old in [h for h in logger.handlers if isinstance(h, CappedHandler)]:
        logger.removeHandler(old)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return handler


def hold_until(
    started: float,
    monotonic: Callable[[], float],
    sleep: Callable[[float], None],
    min_uptime: float = MIN_UPTIME,
) -> None:
    """Return once `min_uptime` seconds have passed since `started` (both on `monotonic`)."""
    while (left := started + min_uptime - monotonic()) > 0:
        sleep(left)
