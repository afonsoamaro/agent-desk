"""Append-only decision log: one JSON line per resolution, one file per month.

The log holds working directories and tool names, so it is private: the directory is 0700 and
the files are 0600. It is a dumb writer; the queue decides what a record contains (never the raw
tool input). A write failure never reaches the caller: decisions must not depend on the disk.
"""

import json
import logging
import os
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path

_log = logging.getLogger("agent_desk.decision_log")


def utc_now() -> datetime:
    return datetime.now(UTC)


class DecisionLog:
    def __init__(self, data_dir: Path, now: Callable[[], datetime] = utc_now) -> None:
        self._dir = data_dir
        self._now = now
        self._warned = False

    def path_for(self, moment: datetime) -> Path:
        moment = moment.astimezone(UTC)
        return self._dir / f"decisions-{moment:%Y-%m}.jsonl"

    def append(self, record: Mapping[str, object]) -> None:
        """Write one record. Never raises; logs one fixed warning per run on failure."""
        try:
            self._prepare_dir()
            line = json.dumps(record, ensure_ascii=True, separators=(",", ":")) + "\n"
            fd = os.open(self.path_for(self._now()), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                os.write(fd, line.encode("ascii"))
            finally:
                os.close(fd)
        except OSError, ValueError, TypeError:
            if not self._warned:
                self._warned = True
                _log.warning("decision log write failed")

    def _prepare_dir(self) -> None:
        os.makedirs(self._dir, mode=0o700, exist_ok=True)
        if os.stat(self._dir).st_uid == os.getuid():
            os.chmod(self._dir, 0o700)
