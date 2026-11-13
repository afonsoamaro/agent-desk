"""Agent-neutral event and decision types.

These mirror `schema/v1/event.json` and `schema/v1/decision.json`, which are the contract
for other languages. A test keeps the two in agreement.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

EventKind = Literal[
    "permission_requested",
    "permission_resolved",
    "session_started",
    "session_ended",
    "session_idle",
    "needs_input",
    "stopped",
]
ResolvedBy = Literal["console", "terminal", "source"]
Behavior = Literal["allow", "deny", "pass"]
DecidedBy = Literal["console", "source"]


def canonical_json(value: object) -> str:
    """The one canonical JSON of the repo: sorted keys, no spaces, UTF-8 kept as is.

    Raises `TypeError` or `ValueError` for a value JSON cannot hold.
    """
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def input_digest(tool_input: Mapping[str, object]) -> str:
    """First 16 hex of the SHA-256 of the canonical JSON of a tool input (or of any JSON object,
    such as a suggested permission update).

    Request keys, the decision log and the always-allow action all use it. It is a correlation
    aid, not a secret: a short, guessable input can be recovered by brute force.
    """
    return hashlib.sha256(canonical_json(tool_input).encode("utf-8")).hexdigest()[:16]


DESTINATIONS = frozenset({"session", "localSettings", "projectSettings", "userSettings"})
_RULE_KEYS = frozenset({"toolName", "ruleContent"})
_ENTRY_KEYS = {
    "addRules": frozenset({"type", "rules", "behavior", "destination"}),
    "setMode": frozenset({"type", "mode", "destination"}),
    "addDirectories": frozenset({"type", "directories", "destination"}),
}


def _rule_offerable(rule: object) -> bool:
    if not isinstance(rule, dict) or not set(rule) <= _RULE_KEYS:
        return False
    content = rule.get("ruleContent")
    return isinstance(rule.get("toolName"), str) and (content is None or isinstance(content, str))


def offerable(suggestion: object) -> bool:
    """True when a permission update can be shown verbatim and grants only what its words say: an
    `allow` rule, the `acceptEdits` mode or added directories, to a known destination, with no
    field a frame would not show. A `deny` or `ask` rule is not an "always allow", a mode such as
    `bypassPermissions` must never be one confirmation away, and an entry that cannot be spelled
    out cannot be confirmed. Every layer checks it, not only the view that offers it."""
    if not isinstance(suggestion, dict):
        return False
    kind = suggestion.get("type")
    allowed = _ENTRY_KEYS.get(kind) if isinstance(kind, str) else None
    if allowed is None or not set(suggestion) <= allowed:
        return False
    if suggestion.get("destination") not in DESTINATIONS:
        return False
    if kind == "addRules":
        rules = suggestion.get("rules")
        return (
            suggestion.get("behavior") == "allow"
            and isinstance(rules, list)
            and bool(rules)
            and all(_rule_offerable(rule) for rule in rules)
        )
    if kind == "setMode":
        return suggestion.get("mode") == "acceptEdits"
    directories = suggestion.get("directories")
    return (
        isinstance(directories, list)
        and bool(directories)
        and all(isinstance(d, str) for d in directories)
    )


def is_acceptable(updated: object, suggestions: object) -> bool:
    """The rule for letting a permission update through: one suggested entry that is offerable."""
    return (
        is_suggested(updated, suggestions) and isinstance(updated, list) and offerable(updated[0])
    )


def is_suggested(updated: object, suggestions: object) -> bool:
    """True when `updated` is exactly one entry, equal as canonical JSON to one of `suggestions`.

    The rule for every layer that lets a permission update through (the queue and the hook): the
    console never composes a rule, it can only echo one the agent suggested for that request.
    Anything that is not a list of objects, or does not serialize, is not suggested.
    """
    if not isinstance(updated, list) or len(updated) != 1 or not isinstance(updated[0], dict):
        return False
    if not isinstance(suggestions, list):
        return False
    try:
        wanted = canonical_json(updated[0])
        return any(isinstance(s, dict) and canonical_json(s) == wanted for s in suggestions)
    except TypeError, ValueError:
        return False


@dataclass(frozen=True, slots=True)
class Event:
    kind: EventKind
    agent: str
    session_id: str
    cwd: str
    ts: str
    request_key: str | None = None
    tool_name: str | None = None
    tool_input: dict[str, object] | None = None
    suggestions: list[dict[str, object]] | None = None
    by: ResolvedBy | None = None
    source: str | None = None
    reason: str | None = None
    message: str | None = None

    def to_dict(self) -> dict[str, object]:
        """Schema-shaped dict: unset fields are dropped, except `suggestions`, which a
        `permission_requested` event always carries (null when the agent sent none)."""
        data: dict[str, object] = {
            "kind": self.kind,
            "agent": self.agent,
            "session_id": self.session_id,
            "cwd": self.cwd,
            "ts": self.ts,
        }
        optional: dict[str, object | None] = {
            "request_key": self.request_key,
            "tool_name": self.tool_name,
            "tool_input": self.tool_input,
            "by": self.by,
            "source": self.source,
            "reason": self.reason,
            "message": self.message,
        }
        data.update({k: v for k, v in optional.items() if v is not None})
        if self.kind == "permission_requested":
            data["suggestions"] = self.suggestions
        return data


@dataclass(frozen=True, slots=True)
class Ignored:
    """An input the adapter did not turn into an event. `reason` never holds payload content."""

    reason: str


@dataclass(frozen=True, slots=True)
class Decision:
    request_key: str
    behavior: Behavior
    by: DecidedBy
    message: str | None = None
    updated_permissions: list[dict[str, object]] | None = None

    def to_dict(self) -> dict[str, object]:
        data: dict[str, object] = {
            "request_key": self.request_key,
            "behavior": self.behavior,
            "by": self.by,
        }
        if self.message is not None:
            data["message"] = self.message
        if self.updated_permissions is not None:
            data["updated_permissions"] = self.updated_permissions
        return data
