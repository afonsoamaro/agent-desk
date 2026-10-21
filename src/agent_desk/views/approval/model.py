"""What the approval view shows. FN-06 builds this from a queue item; PP-01 builds it from mocks."""

from dataclasses import dataclass
from typing import Literal

Orientation = Literal["landscape", "portrait"]
BodyKind = Literal["shell", "diff", "text"]

SIZES: dict[Orientation, tuple[int, int]] = {
    "landscape": (480, 320),
    "portrait": (320, 480),
}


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
