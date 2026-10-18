import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from agent_desk.agents.claude_code import MAX_RAW, parse_hook, render_decision, request_key
from agent_desk.core.events import Behavior, Decision, Event, Ignored

FIXTURES = Path(__file__).parent / "fixtures" / "claude"
SCHEMA = Path(__file__).parent.parent / "schema" / "v1" / "event.json"
EVENT_SCHEMA = Draft202012Validator(json.loads(SCHEMA.read_text()))
NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)

# fixture name -> hook event name passed on the command line
CASES = {
    "permission_request_bash": "PermissionRequest",
    "permission_request_null_suggestions": "PermissionRequest",
    "permission_request_no_suggestions_key": "PermissionRequest",
    "post_tool_use_bash": "PostToolUse",
    "permission_denied_bash": "PermissionDenied",
    "notification_permission_prompt": "Notification",
    "notification_idle_prompt": "Notification",
    "notification_agent_needs_input": "Notification",
    "stop": "Stop",
    "session_start": "SessionStart",
    "session_end": "SessionEnd",
}


def _payload(name: str) -> str:
    return (FIXTURES / f"{name}.payload.json").read_text()


def _event(name: str) -> Event:
    result = parse_hook(CASES[name], _payload(name), now=NOW)
    assert isinstance(result, Event)
    return result


def test_every_fixture_has_a_case() -> None:
    on_disk = {p.name.removesuffix(".payload.json") for p in FIXTURES.glob("*.payload.json")}
    assert on_disk == set(CASES)


@pytest.mark.parametrize("name", CASES)
def test_payload_maps_to_the_golden_event(name: str) -> None:
    golden = json.loads((FIXTURES / f"{name}.event.json").read_text())
    event = _event(name)
    assert event.to_dict() == golden
    EVENT_SCHEMA.validate(event.to_dict())


def test_timestamp_is_utc_whatever_the_clock_zone() -> None:
    local = datetime(2026, 1, 2, 4, 4, 5, tzinfo=timezone(timedelta(hours=1)))
    result = parse_hook("Stop", _payload("stop"), now=local)
    assert isinstance(result, Event)
    assert result.ts == "2026-01-02T03:04:05Z"


def test_bytes_input_works() -> None:
    assert isinstance(parse_hook("Stop", _payload("stop").encode(), now=NOW), Event)


def test_suggestions_null_and_missing_both_give_none() -> None:
    assert _event("permission_request_null_suggestions").suggestions is None
    assert _event("permission_request_no_suggestions_key").suggestions is None
    assert _event("permission_request_bash").suggestions is not None


def test_the_three_bash_events_share_one_request_key() -> None:
    keys = {
        _event(n).request_key
        for n in ("permission_request_bash", "post_tool_use_bash", "permission_denied_bash")
    }
    assert len(keys) == 1


def test_request_key_depends_on_the_input_but_not_on_key_order() -> None:
    a = request_key("s", "Bash", {"command": "ls", "description": "d"})
    assert a == request_key("s", "Bash", {"description": "d", "command": "ls"})
    assert a != request_key("s", "Bash", {"command": "pwd", "description": "d"})
    assert a != request_key("s", "Read", {"command": "ls", "description": "d"})
    assert a != request_key("other", "Bash", {"command": "ls", "description": "d"})


def test_unsupported_notification_type_is_ignored() -> None:
    payload = json.loads(_payload("notification_idle_prompt"))
    payload["notification_type"] = "auth_success"
    assert parse_hook("Notification", json.dumps(payload), now=NOW) == Ignored(
        "unsupported_notification"
    )


@pytest.mark.parametrize("behavior", ["allow", "deny", "pass"])
def test_round_trip(behavior: Behavior) -> None:
    event = _event("permission_request_bash")
    assert event.request_key is not None
    decision = Decision(event.request_key, behavior, "console")
    out = render_decision(decision)
    if behavior == "pass":
        assert out == ""
        return
    parsed = json.loads(out)
    hook = parsed["hookSpecificOutput"]
    assert hook["hookEventName"] == "PermissionRequest"
    assert hook["decision"]["behavior"] == behavior
    assert "updatedPermissions" not in hook["decision"]
    if behavior == "deny":
        assert hook["decision"]["message"] == "Denied from agent-desk."


def test_allow_echoes_a_confirmed_suggestion() -> None:
    event = _event("permission_request_bash")
    assert event.request_key is not None and event.suggestions is not None
    out = json.loads(
        render_decision(Decision(event.request_key, "allow", "console", None, event.suggestions))
    )
    assert out["hookSpecificOutput"]["decision"]["updatedPermissions"] == event.suggestions


def test_deny_keeps_its_message_and_drops_updated_permissions() -> None:
    d = Decision("k", "deny", "source", "too risky", [{"type": "addRules"}])
    decision = json.loads(render_decision(d))["hookSpecificOutput"]["decision"]
    assert decision == {"behavior": "deny", "message": "too risky"}


def test_pass_ignores_updated_permissions() -> None:
    assert render_decision(Decision("k", "pass", "console", None, [{"type": "x"}])) == ""


def test_output_is_compact_json_without_a_trailing_newline() -> None:
    out = render_decision(Decision("k", "allow", "console"))
    assert out == (
        '{"hookSpecificOutput":{"hookEventName":"PermissionRequest",'
        '"decision":{"behavior":"allow"}}}'
    )


MARKER = "sk-SECRET-MARKER-123"
VALID = json.loads(_payload("permission_request_bash"))

HOSTILE: list[tuple[str, str | bytes]] = [
    ("PermissionRequest", ""),
    ("PermissionRequest", "null"),
    ("PermissionRequest", "[]"),
    ("PermissionRequest", "{"),
    ("PermissionRequest", "42"),
    ("PermissionRequest", b"\xff\xfe\x00{"),
    ("PermissionRequest", "{}"),
    ("PermissionRequest", json.dumps({**VALID, "session_id": 7, "x": MARKER})),
    ("PermissionRequest", json.dumps({**VALID, "tool_input": MARKER})),
    ("PermissionRequest", json.dumps({**VALID, "tool_input": None, "x": MARKER})),
    ("PermissionRequest", json.dumps({**VALID, "permission_suggestions": MARKER})),
    ("PermissionRequest", json.dumps({**VALID, "permission_suggestions": [MARKER]})),
    ("PermissionRequest", json.dumps({**VALID, "tool_name": ""})),
    ("PermissionRequest", json.dumps({**VALID, "hook_event_name": "Stop", "x": MARKER})),
    ("PermissionRequest", "[" * 5000 + "]" * 5000),
    ("PermissionRequest", '{"tool_input":' + "[" * 5000 + "]" * 5000 + "}"),
    ("PermissionRequest", " " * (MAX_RAW + 1)),
    ("PostToolUse", json.dumps({**VALID, "hook_event_name": "PostToolUse", "tool_input": []})),
    ("Notification", json.dumps({**VALID, "notification_type": 5})),
    ("SessionStart", json.dumps({**VALID, "source": 3})),
    ("NoSuchEvent", json.dumps(VALID)),
    ("", "{}"),
    ("PermissionRequest", json.dumps(VALID).replace('"rm -rf node_modules"', "NaN")),
    ("PermissionRequest", json.dumps(VALID).replace('"rm -rf node_modules"', "Infinity")),
    ("PermissionRequest", json.dumps(VALID).replace('"rm -rf node_modules"', "-Infinity")),
    ("PermissionRequest", json.dumps(VALID).replace('"rm -rf node_modules"', "1e999")),
    ("PermissionRequest", json.dumps(VALID).replace('"abc123"', '"\\ud800"')),
    ("PermissionRequest", json.dumps(VALID).replace('"rm -rf node_modules"', '"\\udfff"')),
    ("PermissionRequest", json.dumps(VALID).replace('"rm -rf node_modules"', "9" * 5000)),
    ("PermissionRequest", "\ufeff" + json.dumps(VALID)),
    ("PermissionRequest", b"\xef\xbb\xbf" + json.dumps(VALID).encode()),
]

REASONS = {
    "unknown_event",
    "too_large",
    "not_json",
    "not_an_object",
    "event_mismatch",
    "unsupported_notification",
    "too_deep",
    "internal_error",
}
REASON_PREFIXES = ("missing_field:", "bad_type:")


@pytest.mark.parametrize(("event_name", "raw"), HOSTILE)
def test_malformed_input_never_raises_and_never_echoes_content(
    event_name: str, raw: str | bytes
) -> None:
    result = parse_hook(event_name, raw, now=NOW)
    assert isinstance(result, Ignored)
    assert result.reason in REASONS or result.reason.startswith(REASON_PREFIXES)
    assert MARKER not in result.reason
    assert "rm -rf" not in result.reason


@pytest.mark.parametrize("name", CASES)
def test_events_are_strict_json(name: str) -> None:
    json.dumps(_event(name).to_dict(), allow_nan=False).encode("utf-8")


def test_a_surrogate_in_a_deny_message_still_renders_writable_output() -> None:
    out = render_decision(Decision("k", "deny", "console", "bad \ud800 text"))
    out.encode("utf-8")
    assert json.loads(out)["hookSpecificOutput"]["decision"]["message"] == "bad \ud800 text"


def test_naive_clock_does_not_raise() -> None:
    assert isinstance(parse_hook("Stop", _payload("stop"), now=datetime(2026, 1, 1)), Event)
