"""Which lines of the card are visible, and how many are hidden. Pure, so it is testable.

The rule that matters: nothing is dropped silently. When the body does not fit, the visible
window plus an indicator saying exactly how many lines are hidden below (and the scroll offset
says how many are above) always add up to the whole body.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from agent_desk.views.text import wrap_chars


@dataclass(frozen=True, slots=True)
class BodyLayout:
    visible: tuple[str, ...]
    hidden_above: int
    hidden_below: int
    indicator: tuple[str, ...]  # wrapped overflow message, empty when everything fits


def layout_body(
    lines: Sequence[str],
    columns: int,
    max_lines: int,
    scroll: int,
    overflow_text: Callable[[int], str],
) -> BodyLayout:
    """Wrap `lines`, then show a window of at most `max_lines` rows, indicator included."""
    wrapped = [row for line in lines for row in wrap_chars(line, columns)]
    max_lines = max(1, max_lines)
    if len(wrapped) <= max_lines and scroll <= 0:
        return BodyLayout(tuple(wrapped), 0, 0, ())
    # The indicator is as tall as its message wrapped to the width, sized for the biggest count.
    indicator_rows = len(wrap_chars(overflow_text(len(wrapped)), columns))
    window = max(1, max_lines - indicator_rows)
    start = min(max(0, scroll), max(0, len(wrapped) - window))
    shown = wrapped[start : start + window]
    hidden_below = len(wrapped) - start - len(shown)
    indicator = tuple(wrap_chars(overflow_text(hidden_below), columns)) if hidden_below else ()
    return BodyLayout(tuple(shown), start, hidden_below, indicator)
