"""Claude Code adapter: hook payloads in, neutral events out, decisions back to hook output.

Pure functions, no I/O and no logging: payloads are untrusted and can carry secrets, so
nothing here ever echoes their content (`Ignored.reason` is always a fixed token): one of
`unknown_event`, `too_large`, `not_json`, `not_an_object`, `event_mismatch`,
`unsupported_notification`, `too_deep`, `internal_error`, `missing_field:<name>`,
`bad_type:<name>` or (status line) `no_rate_limits`.

A permission request has no `tool_use_id`, so requests are keyed by session, tool name and a
hash of the input. `PostToolUse` and `PermissionDenied` are keyed the same way. If a decision
rewrote the input (`updatedInput`, unused in v1) the keys would differ; the queue then clears
the request on `Stop` instead.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from agent_desk.core.events import Decision, Event, Ignored, input_digest
from agent_desk.core.quota import Window, reset_time, used_percent

AGENT = "claude-code"
MAX_RAW = 8 * 1024 * 1024
MAX_STATUSLINE = 1024 * 1024

DEFAULT_DENY_MESSAGE = "Denied from agent-desk."

_NOTIFICATION_KINDS = {
    "idle_prompt": "session_idle",
    # Sandboxed network requests skip PermissionRequest, so this notification (about six
    # seconds late) is then the only signal that the session waits for the user.
    "permission_prompt": "needs_input",
    "agent_needs_input": "needs_input",
}
_KNOWN_EVENTS = frozenset(
    {
        "PermissionRequest",
        "PostToolUse",
        "PermissionDenied",
        "Notification",
        "Stop",
        "SessionStart",
        "SessionEnd",
    }
)


def request_key(session_id: str, tool_name: str, tool_input: dict[str, object]) -> str:
    return f"{session_id}:{tool_name}:{input_digest(tool_input)}"


class _Bad(Exception):
    """Internal: carries the `Ignored` reason out of the field helpers."""


def _required_str(data: dict[str, object], name: str) -> str:
    value = data.get(name)
    if value is None or value == "":
        raise _Bad(f"missing_field:{name}")
    if not isinstance(value, str):
        raise _Bad(f"bad_type:{name}")
    return value


def _optional_str(data: dict[str, object], name: str) -> str | None:
    value = data.get(name)
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Bad(f"bad_type:{name}")
    return value


def _tool_input(data: dict[str, object]) -> dict[str, object]:
    value = data.get("tool_input")
    if value is None:
        raise _Bad("missing_field:tool_input")
    if not isinstance(value, dict):
        raise _Bad("bad_type:tool_input")
    return value


def _suggestions(data: dict[str, object]) -> list[dict[str, object]] | None:
    value = data.get("permission_suggestions")
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise _Bad("bad_type:permission_suggestions")
    return value


def _build(event_name: str, data: dict[str, object], ts: str) -> Event:
    session_id = _required_str(data, "session_id")
    cwd = _required_str(data, "cwd")
    head = (AGENT, session_id, cwd, ts)

    if event_name == "PermissionRequest":
        tool_name = _required_str(data, "tool_name")
        tool_input = _tool_input(data)
        return Event(
            "permission_requested",
            *head,
            request_key=request_key(session_id, tool_name, tool_input),
            tool_name=tool_name,
            tool_input=tool_input,
            suggestions=_suggestions(data),
        )
    if event_name in ("PostToolUse", "PermissionDenied"):
        tool_name = _required_str(data, "tool_name")
        return Event(
            "permission_resolved",
            *head,
            request_key=request_key(session_id, tool_name, _tool_input(data)),
            tool_name=tool_name,
            by="terminal",
        )
    if event_name == "Notification":
        kind = _NOTIFICATION_KINDS.get(_required_str(data, "notification_type"))
        if kind == "session_idle":
            return Event("session_idle", *head)
        if kind == "needs_input":
            return Event("needs_input", *head, message=_optional_str(data, "message"))
        raise _Bad("unsupported_notification")
    if event_name == "Stop":
        return Event("stopped", *head)
    if event_name == "SessionStart":
        return Event("session_started", *head, source=_optional_str(data, "source"))
    return Event("session_ended", *head, reason=_optional_str(data, "reason"))


def parse_hook(event_name: str, raw: str | bytes, *, now: datetime) -> Event | Ignored:
    """Turn one hook payload into a neutral event. Never raises.

    `event_name` is the CLI argument of `agent-desk hook <event>`; `now` is the receive
    time (timezone-aware), passed in so this stays pure.
    """
    try:
        if event_name not in _KNOWN_EVENTS:
            return Ignored("unknown_event")
        if len(raw) > MAX_RAW:
            return Ignored("too_large")
        try:
            text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
            data = json.loads(text)
        except ValueError:  # bad UTF-8, bad JSON, or an integer too long to convert
            return Ignored("not_json")
        if not isinstance(data, dict):
            return Ignored("not_an_object")
        try:
            # NaN, Infinity and lone surrogates parse fine but break strict-JSON consumers
            # and UTF-8 encoding further down; reject them at the door, once.
            json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except ValueError:
            return Ignored("not_json")
        declared = data.get("hook_event_name")
        if isinstance(declared, str) and declared != event_name:
            return Ignored("event_mismatch")
        ts = now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        return _build(event_name, data, ts)
    except _Bad as bad:
        return Ignored(str(bad))
    except RecursionError:
        return Ignored("too_deep")
    except Exception:
        return Ignored("internal_error")


def render_decision(decision: Decision) -> str:
    """Hook stdout for a decision. `pass` is the empty string: the terminal prompt carries on.

    This is the only place that builds an `allow`, because a hook `allow` is a real approval.
    `updated_permissions` is echoed as given; deciding which suggestions may be echoed (and
    the two-step confirmation) is the caller's job.
    """
    if decision.behavior == "pass":
        return ""
    body: dict[str, object] = {"behavior": decision.behavior}
    if decision.behavior == "allow":
        if decision.updated_permissions is not None:
            body["updatedPermissions"] = decision.updated_permissions
    else:
        body["message"] = decision.message or DEFAULT_DENY_MESSAGE
    output = {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": body}}
    # ASCII-only on purpose: a stray surrogate in `message` cannot break the stdout write.
    return json.dumps(output, separators=(",", ":"))


# --- status line ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StatusReport:
    """The usage limits one status line payload carries. A window is None when it is absent or
    malformed (no data). `marker` is a one-way digest of the session id and the API time so far:
    the same marker means no new response, so the daemon does not treat it as a new reading."""

    session: Window | None
    week: Window | None
    marker: str | None


def _window(limits: dict[str, object], name: str) -> Window | None:
    value = limits.get(name)
    if not isinstance(value, dict):
        return None
    used, resets = used_percent(value.get("used_percentage")), reset_time(value.get("resets_at"))
    if used is None or resets is None:
        return None
    return Window(used, float(resets))


def statusline_marker(data: Mapping[str, object]) -> str | None:
    session = data.get("session_id")
    cost = data.get("cost")
    duration = cost.get("total_api_duration_ms") if isinstance(cost, dict) else None
    if not isinstance(session, str) or not session:
        return None
    if isinstance(duration, bool) or not isinstance(duration, int | float):
        return None
    seed = f"{session}\0{duration}".encode("utf-8", "surrogatepass")
    return hashlib.blake2b(seed, digest_size=8).hexdigest()


def parse_statusline(raw: bytes) -> StatusReport | Ignored:
    """The usage limits in one status line payload. Never raises.

    `Ignored("no_rate_limits")` when the payload has none (no API response yet, or an account
    without them): nothing is sent then, so an absent field never erases a good reading. Each
    window is checked on its own: one malformed window is no data, the other is kept.
    """
    try:
        if len(raw) > MAX_STATUSLINE:
            return Ignored("too_large")
        try:
            data = json.loads(raw)
        except ValueError:
            return Ignored("not_json")
        if not isinstance(data, dict):
            return Ignored("not_an_object")
        limits = data.get("rate_limits")
        if not isinstance(limits, dict):
            return Ignored("no_rate_limits")
        return StatusReport(
            _window(limits, "five_hour"), _window(limits, "seven_day"), statusline_marker(data)
        )
    except RecursionError:
        return Ignored("too_deep")
    except Exception:
        return Ignored("internal_error")
