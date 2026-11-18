"""What an answer means to a step: yes, no, keep, skip, none or retry, from the pad or a word."""

from collections.abc import Mapping
from typing import TYPE_CHECKING, Literal

from agent_desk.console import Answer, Pressed, PressSource, TimedOut, parse_answer, word_for
from agent_desk.core.inputs import GenericInput

if TYPE_CHECKING:
    from agent_desk.inputs.ch57x.listen import Press

Meaning = Literal["yes", "no", "keep", "skip", "none", "retry", "other"]

YES_NO: Mapping[GenericInput, str] = {"key1": "yes", "key2": "no"}
WORDS: Mapping[str, str] = {
    "skip": "setup.word.skip",
    "none": "setup.word.none",
    "retry": "setup.word.retry",
}


def meaning(answer: Answer, loc: str) -> Meaning:
    """An empty line keeps the current value; `skip` is the same as Enter for a step."""
    if isinstance(answer, TimedOut):
        return "keep"
    if isinstance(answer, Pressed):
        return "yes" if answer.answer == "yes" else "no" if answer.answer == "no" else "other"
    if not answer.text:
        return "keep"
    word = word_for(answer.text, WORDS, loc)
    if word == "skip":
        return "skip"
    if word == "none":
        return "none"
    if word == "retry":
        return "retry"
    parsed = parse_answer(answer.text, loc, default=False)
    if parsed is None:
        return "other"
    return "yes" if parsed else "no"


class NoPresses:
    """The pad's place when there is no pad: answers come from the keyboard only."""

    def next_press(self, timeout: float) -> Press | None:
        return None


class FromDevice:
    """Only the presses of one device. A second pad on the desk never answers for the first."""

    def __init__(self, source: PressSource, device_id: int) -> None:
        self._source = source
        self._device_id = device_id

    def next_press(self, timeout: float) -> Press | None:
        press = self._source.next_press(timeout)
        if press is None or press.device is None or press.device.device_id != self._device_id:
            return None
        return press
