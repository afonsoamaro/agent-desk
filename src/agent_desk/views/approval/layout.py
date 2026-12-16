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
    # With slots: the slot of each visible row, and the first slot of the indicator.
    positions: tuple[int, ...] = ()
    indicator_at: int | None = None


def layout_body(
    lines: Sequence[Line],
    columns: int,
    max_lines: int,
    scroll: int,
    overflow_text: Callable[[int], str],
    slots: Sequence[int] | None = None,
) -> BodyLayout:
    """Wrap `lines`, then show a window of at most `max_lines` rows, indicator included.

    `slots` are the columns each text row of the card holds, top to bottom (a notch narrows some
    of them; 0 is a row that holds nothing). Rows are still wrapped at `columns`; each goes into
    the next slot that holds it and a slot that cannot is left empty. `max_lines` is then the
    number of slots. The indicator takes the last slots, wrapped to the narrowest of them."""
    rows = [
        Row(text, line.style, continued=index > 0)
        for line in lines
        for index, text in enumerate(wrap_chars(line.text, columns))
    ]
    if slots is not None:
        return _layout_slots(rows, list(slots), scroll, overflow_text)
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


def _place(rows: Sequence[Row], start: int, slots: Sequence[int]) -> list[int]:
    """The slot of each row from `start` on, in order, until a row fits no later slot."""
    positions: list[int] = []
    index = 0
    for row in rows[start:]:
        found = next((j for j in range(index, len(slots)) if slots[j] >= len(row.text)), None)
        if found is None:
            break
        positions.append(found)
        index = found + 1
    return positions


def _layout_slots(
    rows: list[Row], slots: list[int], scroll: int, overflow_text: Callable[[int], str]
) -> BodyLayout:
    total = len(slots)
    positions = _place(rows, 0, slots)
    if len(positions) == len(rows) and scroll <= 0:
        return BodyLayout(tuple(rows), 0, 0, (), tuple(positions))
    # The indicator goes on one line in the first slot after the rows shown that holds it (the
    # message sized for the biggest count); the body gives up rows only when no later slot does.
    message = overflow_text(len(rows))
    for cut in range(total - 1, -1, -1):
        start, positions = _window(rows, slots[:cut], scroll)
        after = positions[-1] + 1 if positions else 0
        at = next(
            (j for j in range(after, total) if len(wrap_chars(message, max(1, slots[j]))) == 1),
            None,
        )
        if at is not None and slots[at] >= 1:
            return _with_indicator(rows, start, positions, overflow_text, at, 1, slots[at])
    # No slot holds it on one line: the last slots, as many as it needs at their narrowest.
    taken, indicator_width = total, 1
    for count in range(1, total + 1):
        width = min(slots[total - count :])
        if width >= 1 and len(wrap_chars(message, width)) <= count:
            taken, indicator_width = count, width
            break
    start, positions = _window(rows, slots[: total - taken], scroll)
    return _with_indicator(
        rows, start, positions, overflow_text, total - taken, taken, indicator_width
    )


def _window(rows: list[Row], body: list[int], scroll: int) -> tuple[int, list[int]]:
    """The first row shown and the slot of each row shown, for the `body` slots."""
    window = len(_place(rows, 0, body))
    start = min(max(0, scroll), max(0, len(rows) - max(1, window)))
    return start, _place(rows, start, body)


def _with_indicator(
    rows: list[Row],
    start: int,
    positions: list[int],
    overflow_text: Callable[[int], str],
    at: int,
    taken: int,
    width: int,
) -> BodyLayout:
    shown = rows[start : start + len(positions)]
    hidden_below = len(rows) - start - len(shown)
    indicator: tuple[str, ...] = ()
    if hidden_below:
        indicator = tuple(wrap_chars(overflow_text(hidden_below), width)[:taken])
    return BodyLayout(tuple(shown), start, hidden_below, indicator, tuple(positions), at)
