"""What the approval view shows. FN-06 builds this from a queue item; PP-01 builds it from mocks."""

from dataclasses import dataclass
from typing import Literal

from agent_desk.views.orientation import SIZES, Orientation

__all__ = ["SIZES", "ApprovalModel", "BodyKind", "Orientation"]

BodyKind = Literal["shell", "diff", "text"]


@dataclass(frozen=True, slots=True)
class ApprovalModel:
    index: int
    count: int
    session_label: str
    age_seconds: int
    tool_name: str
    kind: BodyKind
    body: tuple[str, ...]
    description: str | None = None
    target: str | None = None
    extras: tuple[str, ...] = ()
    scroll: int = 0
    suggestion: tuple[str, ...] | None = None
    confirming: bool = False
    offer: bool = False  # the request has a rule that can be always allowed
