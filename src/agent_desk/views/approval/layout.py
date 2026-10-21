"""Which rows of the card are visible, and how many are hidden. Pure, so it is testable.

Everything the card shows (tool name, target, options, the command itself) is one list of
logical lines, so nothing sits outside the layout: the rows of every line are counted and the
window plus the indicator always add up to the whole list. A wrapped line keeps the style of the
line it came from, and its continuation rows are flagged so they can carry a marker and never
pass for a new line.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from agent_desk.views.text import wrap_chars

Style = Literal["plain", "prompt", "add", "remove", "tool", "target", "option", "heading"]


@dataclass(frozen=True, slots=True)
class Line:
    text: str
    style: Style = "plain"


@dataclass(frozen=True, slots=True)
class Row:
    text: str
    style: Style
    continued: bool  # a wrapped continuation of the previous row, not a new line


@dataclass(frozen=True, slots=True)
class BodyLayout:
    visible: tuple[Row, ...]
    hidden_above: int
    hidden_below: int
    indicator: tuple[str, ...]  # wrapped overflow message, empty when everything fits


def layout_body(
    lines: Sequence[Line],
    columns: int,
    max_lines: int,
    scroll: int,
    overflow_text: Callable[[int], str],
) -> BodyLayout:
    """Wrap `lines`, then show a window of at most `max_lines` rows, indicator included."""
    rows = [
        Row(text, line.style, continued=index > 0)
        for line in lines
        for index, text in enumerate(wrap_chars(line.text, columns))
    ]
    max_lines = max(1, max_lines)
    if len(rows) <= max_lines and scroll <= 0:
        return BodyLayout(tuple(rows), 0, 0, ())
    # The indicator is as tall as its message wrapped to the width, sized for the biggest count.
    indicator_rows = len(wrap_chars(overflow_text(len(rows)), columns))
    window = max(1, max_lines - indicator_rows)
    start = min(max(0, scroll), max(0, len(rows) - window))
    shown = rows[start : start + window]
    hidden_below = len(rows) - start - len(shown)
    indicator = tuple(wrap_chars(overflow_text(hidden_below), columns)) if hidden_below else ()
    return BodyLayout(tuple(shown), start, hidden_below, indicator)
