"""Mock data for the usage frames. Generic names only: no real project, host or person."""

import datetime

from agent_desk.views.usage.model import ProjectUsage, Totals, UsageModel

UPDATED = datetime.time(14, 32)

_WEEK = (
    ProjectUsage("billing-api", 4_200_000, 21),
    ProjectUsage("web-store", 2_100_000, 9),
    ProjectUsage("docs-site", 880_000, 6),
    ProjectUsage("data-pipeline", 410_000, 3),
    ProjectUsage("mobile-app", 96_000, 1),
    ProjectUsage("infra", 12_000, 1),
    ProjectUsage("scripts", 0, 0),  # no sessions this week
)
_TODAY = (
    ProjectUsage("billing-api", 1_300_000, 6),
    ProjectUsage("web-store", 640_000, 3),
    ProjectUsage("docs-site", 210_000, 2),
    ProjectUsage("infra", 12_000, 1),
)
_WEEK_TOTALS = (5_900_000, 1_800_000, 212_000_000, 41)
_TODAY_TOTALS = (1_700_000, 460_000, 61_000_000, 12)
_COST = 38.2


def _model(period: str, cost: bool) -> UsageModel:
    week = period == "week"
    inp, out, cache, sessions = _WEEK_TOTALS if week else _TODAY_TOTALS
    totals = Totals(inp, out, cache, sessions, _COST if cost and week else 9.4 if cost else None)
    return UsageModel("week" if week else "today", _WEEK if week else _TODAY, totals, UPDATED)


def mock_models() -> dict[str, UsageModel | None]:
    """Name to model; `None` is the empty state (nothing yet today)."""
    return {
        "today": _model("today", False),
        "today-cost": _model("today", True),
        "week": _model("week", False),
        "week-cost": _model("week", True),
        "empty": None,
    }
