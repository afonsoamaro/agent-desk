"""Reads the transcripts directory incrementally: each scan reads only what was appended.

Per file the reader keeps a cursor: the file's identity (device and inode), how far it was read,
and its size and mtime when last seen. A file whose size and mtime did not change is not opened
at all. A file that grew is read from its offset; a new inode or a smaller size (replaced,
truncated) drops what that file contributed and reads it again from 0, and so does a file that
disappeared. The offset only advances past the last newline, so a half-written last line is read
again, whole, next time.

Read only, and defensive about the tree: files are opened `O_RDONLY | O_NOFOLLOW`, the walk never
follows a symlink (to a file or a directory) and stops five levels down, a file older than the
window is never opened, and a line over 16 MiB is skipped without being buffered. Every 8 MiB the
reader sleeps 5 ms, so a long catch-up on a worker thread never starves the event loop (FN-13's
spike: p99 loop lag 133 ms without it, 66 ms with it).
"""

import os
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from agent_desk.providers.transcripts.records import Skip, UsageRecord, parse_line

MAX_DEPTH = 5
CHUNK = 1 << 20
MAX_LINE = 16 << 20
YIELD_EVERY = 8 << 20
YIELD_SECONDS = 0.005
_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC

Opener = Callable[[str, int], int]


@dataclass(slots=True)
class FileCursor:
    dev: int
    ino: int
    offset: int
    mtime_ns: int
    size: int


@dataclass(slots=True)
class ScanStats:
    available: bool = True
    files_opened: int = 0
    bytes_read: int = 0
    lines_skipped: int = 0
    unreadable: int = 0
    skipped: dict[str, int] = field(default_factory=dict)


def _walk(directory: str, depth: int) -> Iterator[os.DirEntry[str]]:
    try:
        entries = list(os.scandir(directory))
    except OSError:
        return
    for entry in entries:
        try:
            # `follow_symlinks=False`: a link is neither a directory to walk nor a file to read.
            if entry.is_dir(follow_symlinks=False):
                if depth < MAX_DEPTH:
                    yield from _walk(entry.path, depth + 1)
            elif entry.name.endswith(".jsonl") and entry.is_file(follow_symlinks=False):
                yield entry
        except OSError:
            continue


class TranscriptReader:
    def __init__(
        self,
        *,
        opener: Opener = os.open,
        sleep: Callable[[float], None] = time.sleep,
        max_line: int = MAX_LINE,
    ) -> None:
        self.cursors: dict[str, FileCursor] = {}
        self._open = opener
        self._sleep = sleep
        self._max_line = max_line
        self._since_yield = 0

    def scan(
        self,
        root: Path,
        window_start: float,
        on_record: Callable[[str, UsageRecord], None],
        on_drop: Callable[[str], None],
    ) -> ScanStats:
        """Read what is new under `root`. `on_drop(path)` comes before a file is read again from
        the start, and for a file that is gone or aged out of the window."""
        stats = ScanStats()
        try:
            base = os.path.realpath(root)  # the root itself may be a link, resolved once
            if not os.path.isdir(base) or not os.access(base, os.R_OK | os.X_OK):
                raise OSError
            os.scandir(base).close()
        except OSError:
            stats.available = False
            for path in list(self.cursors):
                on_drop(path)
            self.cursors.clear()
            return stats
        seen: set[str] = set()
        for entry in _walk(base, 0):
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            path = entry.path
            if info.st_mtime < window_start:
                continue  # never opened; dropped below if it was read before
            seen.add(path)
            cursor = self.cursors.get(path)
            offset = 0
            if cursor is not None:
                same = (cursor.dev, cursor.ino) == (info.st_dev, info.st_ino)
                if same and info.st_size >= cursor.offset:
                    if (info.st_size, info.st_mtime_ns) == (cursor.size, cursor.mtime_ns):
                        continue
                    offset = cursor.offset
                else:
                    on_drop(path)
            new_offset = self._read(path, offset, on_record, stats)
            if new_offset is None:
                stats.unreadable += 1
                if cursor is not None and offset == 0:
                    del self.cursors[path]
                continue
            self.cursors[path] = FileCursor(
                info.st_dev, info.st_ino, new_offset, info.st_mtime_ns, info.st_size
            )
        for path in [p for p in self.cursors if p not in seen]:
            on_drop(path)
            del self.cursors[path]
        return stats

    def _read(
        self,
        path: str,
        offset: int,
        on_record: Callable[[str, UsageRecord], None],
        stats: ScanStats,
    ) -> int | None:
        """Read from `offset` to the end; return the offset just past the last newline."""
        try:
            fd = self._open(path, _FLAGS)
        except OSError:
            return None
        stats.files_opened += 1
        done = offset  # just past the last newline seen
        base = offset  # file offset of the current chunk's first byte
        try:
            os.lseek(fd, offset, os.SEEK_SET)
            pending = bytearray()
            dropping = False  # inside a line over the cap: discard up to its newline
            while True:
                try:
                    chunk = os.read(fd, CHUNK)
                except OSError:
                    break
                if not chunk:
                    break
                stats.bytes_read += len(chunk)
                self._pace(len(chunk))
                start = 0
                while (end := chunk.find(b"\n", start)) >= 0:
                    if dropping or len(pending) + end - start > self._max_line:
                        dropping = False
                        self._skip(stats, "too_long")
                    else:
                        pending += chunk[start:end]
                        self._line(path, bytes(pending), on_record, stats)
                    pending.clear()
                    start = end + 1
                    done = base + start
                if not dropping:
                    pending += chunk[start:]
                    if len(pending) > self._max_line:
                        pending.clear()
                        dropping = True
                base += len(chunk)
        finally:
            os.close(fd)
        return done

    def _line(
        self,
        path: str,
        raw: bytes,
        on_record: Callable[[str, UsageRecord], None],
        stats: ScanStats,
    ) -> None:
        result = parse_line(raw)
        if isinstance(result, Skip):
            if result.reason != "other":
                self._skip(stats, result.reason)
            return
        on_record(path, result)

    @staticmethod
    def _skip(stats: ScanStats, reason: str) -> None:
        stats.lines_skipped += 1
        stats.skipped[reason] = stats.skipped.get(reason, 0) + 1

    def _pace(self, n: int) -> None:
        self._since_yield += n
        if self._since_yield >= YIELD_EVERY:
            self._since_yield = 0
            self._sleep(YIELD_SECONDS)
