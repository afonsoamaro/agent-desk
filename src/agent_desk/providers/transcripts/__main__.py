"""Measure the transcript provider: `python -m agent_desk.providers.transcripts`.

Two reads of the configured directory (`usage.transcripts_dir`, else Claude Code's own), then
counts and timings only: files, bytes, seconds, responses and skipped lines, and what the second
read had to read. It never prints a path, a project name, a model or an id.
"""

import datetime
import os
import sys
import time
from pathlib import Path

from agent_desk import config, paths
from agent_desk.providers.transcripts import TranscriptProvider


def main() -> int:
    try:
        usage = config.read(paths.config_file(), os.getuid()).usage
    except config.ConfigError:
        usage = config.UsageConfig()
    root = Path(usage.transcripts_dir) if usage.transcripts_dir else paths.claude_projects_dir()
    provider = TranscriptProvider(
        root, home=str(Path.home()), rates=lambda: usage.prices, start=usage.week_start
    )
    for label in ("first read", "second read"):
        began = time.monotonic()
        data = provider.read(datetime.datetime.now(datetime.UTC))
        seconds = time.monotonic() - began
        if data.status != "ready":
            print(f"{label}: transcripts directory unavailable")
            return 1
        stats = provider.last_stats
        assert stats is not None
        files, size, skipped = stats.files_opened, stats.bytes_read, stats.lines_skipped
        print(
            f"{label}: {seconds:.2f} s, {files} files opened, {size} bytes, "
            f"{skipped} lines skipped, today {data.today.totals.sessions} sessions, "
            f"week {data.week.totals.sessions} sessions, {len(data.week.projects)} projects"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
