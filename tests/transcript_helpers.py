"""Builds transcript lines shaped like Claude Code's, from compact specs. Generic values only:
no line comes from a real transcript."""

import json
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).parent / "fixtures" / "transcripts" / "projects"


def assistant(
    *,
    msg: str = "msg_0001",
    req: str | None = "req_0001",
    session: str = "session-a",
    cwd: str = "/work/billing-api",
    at: str = "2026-11-18T12:00:00.000Z",
    model: str = "claude-example-1",
    input_tokens: int = 10,
    output: int = 100,
    cache_read: int = 1000,
    cache_write: int = 50,
    sidechain: bool = False,
    **extra: Any,
) -> dict[str, Any]:
    line: dict[str, Any] = {
        "type": "assistant",
        "sessionId": session,
        "cwd": cwd,
        "timestamp": at,
        "isSidechain": sidechain,
        "uuid": f"uuid-{msg}",
        "message": {
            "id": msg,
            "model": model,
            "role": "assistant",
            "content": [{"type": "text", "text": "generic reply"}],
            "usage": {
                "input_tokens": input_tokens,
                "output_tokens": output,
                "cache_read_input_tokens": cache_read,
                "cache_creation_input_tokens": cache_write,
                "cache_creation": {
                    "ephemeral_5m_input_tokens": cache_write,
                    "ephemeral_1h_input_tokens": 0,
                },
            },
        },
    }
    if req is not None:
        line["requestId"] = req
    line.update(extra)
    return line


def encode(obj: object) -> bytes:
    return json.dumps(obj, separators=(",", ":")).encode()


def jsonl(*objs: object) -> bytes:
    return b"".join(encode(o) + b"\n" for o in objs)


def write(path: Path, *objs: object, newline_last: bool = True) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = jsonl(*objs)
    path.write_bytes(data if newline_last else data[:-1])
    return path


def append(path: Path, *objs: object) -> int:
    data = jsonl(*objs)
    with path.open("ab") as handle:
        handle.write(data)
    return len(data)
