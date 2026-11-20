"""What the usage view shows, as plain data. FN-13 fills it from transcripts; the mock fills it
for the preview. `ProjectUsage` and `Totals` live in `core/usage.py`, shared with the providers:
per-project `tokens` is input (with cache writes) plus output; cache reads only appear in the
totals.
"""

import datetime
from dataclasses import dataclass
from typing import Literal

from agent_desk.core.usage import ProjectUsage, Totals

__all__ = ["Period", "ProjectUsage", "Totals", "UsageModel"]

Period = Literal["today", "week"]


@dataclass(frozen=True, slots=True)
class UsageModel:
    period: Period
    projects: tuple[ProjectUsage, ...]
    totals: Totals
    updated_at: datetime.time
