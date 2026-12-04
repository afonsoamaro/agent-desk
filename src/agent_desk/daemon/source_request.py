"""What a decision source is shown of a waiting request. Pure; never raises.

A source never gets the event: it gets the card's rendering of it (`describe_tool`), every string
with its hidden characters made visible, capped, and with the fields that identify the user or the
session replaced (`docs/plugins.md`, "What a source sees"). When anything is cut to fit the cap,
`complete` is false and the hub refuses `allow` for that ticket.
"""

import hashlib
import hmac
import sys
from dataclasses import dataclass

from agent_desk.core.sources import SourceLimits, SourceRequest
from agent_desk.daemon.broker import Pending
from agent_desk.safe_text import visible
from agent_desk.views.approval.content import describe_tool, project_label

TAG_HEX = 8


def reveal(text: str) -> str:
    """`text` with control, bidi and invisible characters escaped, never cut."""
    return visible(text, sys.maxsize)


def session_tag(key: bytes, session_id: str) -> str:
    """8 hex that group one session's requests; without `key` they cannot be linked back."""
    digest = hmac.new(key, session_id.encode("utf-8", "surrogatepass"), hashlib.sha256)
    return digest.hexdigest()[:TAG_HEX]


@dataclass(slots=True)
class _Budget:
    chars: int
    lines: int
    complete: bool = True

    def take(self, text: str) -> str | None:
        """`text`, cut to what is left, or None once the budget is spent."""
        if not self.complete:
            return None
        if self.lines <= 0:
            self.complete = False
            return None
        self.lines -= 1
        if len(text) > self.chars:
            self.complete = False
            shown, self.chars = text[: self.chars], 0
            return shown
        self.chars -= len(text)
        return text


def _lines(budget: _Budget, texts: tuple[str, ...]) -> tuple[str, ...]:
    kept: list[str] = []
    for text in texts:
        shown = budget.take(reveal(text))
        if shown is None:
            break
        kept.append(shown)
    return tuple(kept)


def _one(budget: _Budget, text: str | None) -> str | None:
    return None if text is None else budget.take(reveal(text))


def build_request(
    pending: Pending, ticket: str, tag_key: bytes, limits: SourceLimits
) -> SourceRequest:
    """The `SourceRequest` for `pending` under `ticket`, within `limits`."""
    event = pending.event
    content = describe_tool(event.tool_name or "", event.tool_input or {})
    budget = _Budget(limits.detail_chars, limits.detail_lines)
    description = _one(budget, content.description)
    target = _one(budget, content.target)
    body = _lines(budget, content.body)
    extras = _lines(budget, content.extras)
    return SourceRequest(
        ticket=ticket,
        agent=reveal(event.agent),
        project=reveal(project_label(event.cwd)),
        session_tag=session_tag(tag_key, event.session_id),
        tool_name=reveal(event.tool_name or ""),
        body_kind=content.kind,
        body=body,
        description=description,
        target=target,
        extras=extras,
        complete=budget.complete,
        requested_at=reveal(event.ts),
    )
