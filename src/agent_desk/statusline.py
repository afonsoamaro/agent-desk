"""`agent-desk statusline`: Claude Code's status line command, reporting the usage limits.

Claude Code runs it after each assistant message with a JSON payload on stdin. It keeps the two
windows (`five_hour`, `seven_day`) and a one-way marker, sends them to the daemon in one line and
exits 0, always. The payload also holds the session id, the working directory, the transcript
path, the model and the cost: none of it leaves this process, and nothing is logged or written.

Two forms:

- `agent-desk statusline` prints the labeled compact text (`session 25% · week 87%`) as its own
  status line, from the numbers in this very payload;
- `agent-desk statusline --pass` copies stdin to stdout byte for byte and closes stdout before
  talking to the daemon, so `agent-desk statusline --pass | <your command>` keeps the user's own
  status line. agent-desk never runs that command; Claude Code does.

It starts fast and never stalls Claude Code: no Pillow, asyncio or OpenTelemetry is imported,
the connect gives up after 0.25 s, and a daemon that is down simply gets nothing.
"""

import math
from collections.abc import Mapping, Sequence
from typing import BinaryIO

from agent_desk import paths
from agent_desk.agents.claude_code import MAX_STATUSLINE, StatusReport, parse_statusline
from agent_desk.core.events import Ignored
from agent_desk.core.quota import Window
from agent_desk.daemon.transport import WIRE_VERSION, Transport, UnixTransport
from agent_desk.views.quota_text import Quota, compact_text

PASS = "--pass"
CONNECT_TIMEOUT = 0.25


def _window_wire(window: Window | None) -> dict[str, object] | None:
    if window is None:
        return None
    resets = None if window.resets_at is None else int(window.resets_at)
    return {"used": window.used, "resets_at": resets}


def report_message(report: StatusReport) -> dict[str, object]:
    """The wire line for one report: the two windows and the marker, nothing else."""
    return {
        "v": WIRE_VERSION,
        "quota": {
            "session": _window_wire(report.session),
            "week": _window_wire(report.week),
            "marker": report.marker,
        },
    }


def _shown(window: Window | None) -> int | None:
    return None if window is None else math.floor(window.used)


def run_statusline(
    args: Sequence[str],
    *,
    stdin: BinaryIO,
    stdout: BinaryIO,
    env: Mapping[str, str],
    loc: str | None = None,
    transport: Transport | None = None,
) -> int:
    passing = PASS in args
    try:
        raw = stdin.read() if passing else stdin.read(MAX_STATUSLINE + 1)
    except Exception:
        raw = b""
    report = parse_statusline(raw)
    try:
        if passing:
            stdout.write(raw)
        else:
            if isinstance(report, Ignored):
                quota = Quota(None, None)
            else:
                quota = Quota(_shown(report.session), _shown(report.week))
            stdout.write(compact_text(quota, loc).encode("utf-8") + b"\n")
        stdout.flush()
        if passing:
            stdout.close()  # the next command reads to the end before the daemon is contacted
    except Exception:
        pass
    if isinstance(report, Ignored):
        return 0
    try:
        link = transport or UnixTransport(
            paths.socket_path(env), connect_timeout=CONNECT_TIMEOUT
        )
        link.send(report_message(report))
    except Exception:
        pass
    return 0
