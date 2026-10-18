import json
from pathlib import Path
from typing import Any, get_args

import pytest
from jsonschema import Draft202012Validator, ValidationError

from agent_desk.core.events import Decision, Event, EventKind

SCHEMA_DIR = Path(__file__).parent.parent / "schema" / "v1"
FIXTURES = Path(__file__).parent / "fixtures" / "claude"


def _validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(json.loads((SCHEMA_DIR / f"{name}.json").read_text()))


EVENT = _validator("event")
DECISION = _validator("decision")
BASE: dict[str, object] = {
    "agent": "claude-code",
    "session_id": "s1",
    "cwd": "/w",
    "ts": "2026-01-02T03:04:05Z",
}
TS = "2026-01-02T03:04:05Z"


def _minimal(kind: EventKind) -> Event:
    head = (kind, "claude-code", "s1", "/w", TS)
    if kind == "permission_requested":
        return Event(*head, request_key="k", tool_name="Bash", tool_input={"command": "ls"})
    if kind == "permission_resolved":
        return Event(*head, request_key="k", by="terminal")
    return Event(*head)


def test_schema_files_are_valid_json_schema() -> None:
    for name in ("event", "decision"):
        Draft202012Validator.check_schema(json.loads((SCHEMA_DIR / f"{name}.json").read_text()))


def test_schema_kinds_match_the_python_literal() -> None:
    schema: dict[str, Any] = json.loads((SCHEMA_DIR / "event.json").read_text())
    consts = {b["properties"]["kind"]["const"] for b in schema["oneOf"]}
    assert consts == set(get_args(EventKind))


@pytest.mark.parametrize("kind", get_args(EventKind))
def test_a_minimal_event_of_each_kind_validates(kind: EventKind) -> None:
    EVENT.validate(_minimal(kind).to_dict())


def test_permission_requested_serializes_null_suggestions() -> None:
    data = _minimal("permission_requested").to_dict()
    assert data["suggestions"] is None


def test_unknown_field_is_rejected() -> None:
    with pytest.raises(ValidationError):
        EVENT.validate({**_minimal("stopped").to_dict(), "extra": 1})


def test_missing_required_field_is_rejected() -> None:
    data = _minimal("permission_requested").to_dict()
    del data["tool_name"]
    with pytest.raises(ValidationError):
        EVENT.validate(data)


def test_unknown_kind_and_bad_by_are_rejected() -> None:
    with pytest.raises(ValidationError):
        EVENT.validate({**BASE, "kind": "exploded"})
    with pytest.raises(ValidationError):
        EVENT.validate({**_minimal("permission_resolved").to_dict(), "by": "pad"})


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*.event.json")), ids=lambda p: p.name)
def test_golden_events_validate(path: Path) -> None:
    EVENT.validate(json.loads(path.read_text()))


def test_decision_validates_and_rejects_bad_behavior() -> None:
    DECISION.validate(Decision("k", "allow", "console").to_dict())
    DECISION.validate(Decision("k", "deny", "source", message="no").to_dict())
    with pytest.raises(ValidationError):
        DECISION.validate({"request_key": "k", "behavior": "maybe", "by": "console"})
