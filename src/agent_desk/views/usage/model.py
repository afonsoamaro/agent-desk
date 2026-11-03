"""What the usage view shows, as plain data. FN-13 fills it from transcripts; the mock fills it
for the preview. Per-project `tokens` is input plus output (cache reads only appear in the totals).
"""

import datetime
from dataclasses import dataclass
from typing import Literal

Period = Literal["today", "week"]


@dataclass(frozen=True, slots=True)
class ProjectUsage:
    name: str
    tokens: int
    sessions: int


@dataclass(frozen=True, slots=True)
class Totals:
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    sessions: int
    cost: float | None  # US dollars; None when no price is known: the cell is not drawn

    @property
    def tokens(self) -> int:
        """Input plus output: the same measure as the project rows, so the bars add up to it."""
        return self.input_tokens + self.output_tokens


@dataclass(frozen=True, slots=True)
class UsageModel:
    period: Period
    projects: tuple[ProjectUsage, ...]
    totals: Totals
    updated_at: datetime.time
