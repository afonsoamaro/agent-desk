"""One transcript line in, one usage record or a skip reason out. Pure: no I/O, no logging.

A Claude Code transcript is JSON lines, one object per line, about thirty `type`s; only
`assistant` lines carry `message.usage`. The format is not a documented contract, so every field
is checked and anything unexpected is a `Skip` with a fixed reason, never an exception. Message
content is never looked at, and the response ids are kept only as a hash (`key`).

A `<synthetic>` model (an API error or a local message, all zeros) is a line of another kind,
not a malformed one, so it is `other` too.

A cheap substring filter runs first: a line without both `"assistant"` and `"usage"` cannot be
a usage line and is not parsed at all (a plain `in`, never a regex: lines reach a megabyte).
"""

import datetime
import hashlib
import json
from dataclasses import dataclass
from typing import Literal

MAX_COUNT = 10**12
SkipReason = Literal[
    "other", "not_json", "not_object", "missing_field", "bad_type", "naive_time", "too_long"
]
_USAGE_FIELDS = (
    "input_tokens",
    "output_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
)


@dataclass(frozen=True, slots=True)
class UsageRecord:
    """One API response as one line reports it. `key` is a 16-byte BLAKE2b of the message id
    and the request id: the same response on several lines (streaming) or in several files (a
    resumed session) has the same key."""

    key: bytes
    at: float  # seconds since the epoch, from the line's timestamp
    session: str
    cwd: str
    model: str
    input: int
    output: int
    cache_read: int
    cache_write: int


@dataclass(frozen=True, slots=True)
class Skip:
    """A line that gives no record. `other` is a line of another type and is not counted as
    skipped; every other reason is."""

    reason: SkipReason


OTHER = Skip("other")


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _count(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_COUNT:
        return None
    return value


def parse_line(raw: bytes) -> UsageRecord | Skip:
    if b'"assistant"' not in raw or b'"usage"' not in raw:
        return OTHER
    try:
        obj = json.loads(raw)
    except ValueError, RecursionError:
        return Skip("not_json")
    if not isinstance(obj, dict):
        return Skip("not_object")
    if obj.get("type") != "assistant":
        return OTHER
    message = obj.get("message")
    if not isinstance(message, dict):
        return Skip("missing_field")
    model = _text(message.get("model"))
    if model is not None and model.startswith("<"):
        return OTHER  # synthetic (`<synthetic>`): an API error or a local message, no usage
    usage = message.get("usage")
    stamp = obj.get("timestamp")
    session, cwd = _text(obj.get("sessionId")), _text(obj.get("cwd"))
    message_id, request_id = _text(message.get("id")), _text(obj.get("requestId"))
    if not isinstance(usage, dict) or not isinstance(stamp, str):
        return Skip("missing_field")
    if model is None or session is None or cwd is None:
        return Skip("missing_field")
    if message_id is None or request_id is None:
        return Skip("missing_field")
    try:
        at = datetime.datetime.fromisoformat(stamp)
    except ValueError:
        return Skip("bad_type")
    if at.tzinfo is None:
        return Skip("naive_time")  # local or UTC? Unknowable, so it is not guessed.
    counts: list[int] = []
    for name in _USAGE_FIELDS:
        count = _count(usage.get(name))
        if count is None:
            return Skip("bad_type")
        counts.append(count)
    input_tokens, output, cache_read, cache_write = counts
    ids = message_id.encode() + b"\0" + request_id.encode()
    key = hashlib.blake2b(ids, digest_size=16).digest()
    return UsageRecord(
        key, at.timestamp(), session, cwd, model, input_tokens, output, cache_read, cache_write
    )
