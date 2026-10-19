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


def input_digest(tool_input: Mapping[str, object]) -> str:
    """First 16 hex of the SHA-256 of the canonical JSON of a tool input.

    The one canonical implementation: request keys and the decision log both use it. It is a
    correlation aid, not a secret: a short, guessable input can be recovered by brute force.
    """
    canonical = json.dumps(tool_input, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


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
