"""A console that answers from a script, for flows that talk to a person (remap, setup)."""

import contextlib
import itertools
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass

from agent_desk.console import (
    Answer,
    Pressed,
    PressSource,
    TimedOut,
    Typed,
    clean_answer,
    parse_answer,
    word_for,
)
from agent_desk.core.devices import DeviceInfo
from agent_desk.core.inputs import GenericInput
from tests.ch57x_helpers import PAD, FakeBackend


@dataclass(frozen=True, slots=True)
class PadPress:
    """The fake backend emits this press from `device`; the console then waits for it.

    With `ignored`, the listener is expected to drop it (another device): the next item answers.
    """

    page: int
    usage: int
    device: DeviceInfo = PAD
    ignored: bool = False


@dataclass(frozen=True, slots=True)
class Timeout:
    """`await_answer` returns `TimedOut`."""


@dataclass(frozen=True, slots=True)
class Interrupt:
    """The person pressed Ctrl+C at this question."""


@dataclass(frozen=True, slots=True)
class EndOfInput:
    """Standard input ended at this question."""


Item = bool | str | PadPress | Timeout | Interrupt | EndOfInput | None

_ts = itertools.count(1000)


def next_ts() -> float:
    """A fresh timestamp, a second after the last: the listener's debouncer never drops it."""
    return float(next(_ts))


class ScriptedConsole:
    """Records every line said and every question asked; answers questions from `answers`.

    An answer of None, or running out of answers, gives the question's default (like an empty
    line); for `await_answer` that is an empty `Typed`. A string is a typed line. `PadPress`
    makes `pad` emit the press and returns what the listener delivers; a press `pad_answers`
    does not take is ignored and the next item answers. `on_say` sees each line as it is said,
    so a test can press a pad key exactly when the flow asks for it.
    """

    def __init__(
        self,
        answers: list[Item] | None = None,
        *,
        interactive: bool = True,
        on_say: Callable[[str], None] | None = None,
        pad: FakeBackend | None = None,
        loc: str = "en",
    ) -> None:
        self.interactive = interactive
        self.answers = list(answers or [])
        self.lines: list[str] = []
        self.questions: list[str] = []
        self.hidden = False  # inside hide_typing now
        self.hid_typing = 0  # how many times hide_typing was entered
        self.pad = pad
        self.loc = loc
        self._on_say = on_say

    def say(self, text: str) -> None:
        self.lines.append(text)
        if self._on_say is not None:
            self._on_say(text)

    def _ask(self, prompt: str) -> Item:
        self.questions.append(prompt)
        self.lines.append(prompt)
        item = self.answers.pop(0) if self.answers else None
        return self._raise_for(item)

    @staticmethod
    def _raise_for(item: Item) -> Item:
        if isinstance(item, Interrupt):
            raise KeyboardInterrupt
        if isinstance(item, EndOfInput):
            raise EOFError
        return item

    def confirm(self, prompt: str, *, default: bool) -> bool:
        answer = self._ask(prompt)
        if isinstance(answer, str):
            parsed = parse_answer(answer, self.loc, default=default)
            return default if parsed is None else parsed
        if isinstance(answer, bool):
            return answer
        assert answer is None, f"{answer!r} cannot answer a yes/no question: {prompt}"
        return default

    def choose(self, prompt: str, words: Mapping[str, str], default: str) -> str:
        answer = self._ask(prompt)
        if answer is None:
            return default
        assert isinstance(answer, str), f"{answer!r} cannot answer {prompt}"
        text = clean_answer(answer)
        return (word_for(text, words, self.loc) or default) if text else default

    def await_answer(
        self,
        prompt: str,
        listener: PressSource,
        pad_answers: Mapping[GenericInput, str],
        timeout: float | None,
    ) -> Answer:
        item = self._ask(prompt)
        while True:
            if item is None:
                return Typed("")
            if isinstance(item, str):
                return Typed(clean_answer(item))
            if isinstance(item, Timeout):
                return TimedOut()
            assert isinstance(item, PadPress), f"{item!r} cannot answer {prompt}"
            assert self.pad is not None, "a PadPress needs the console's fake backend"
            self.pad.press(item.page, item.usage, next_ts(), device=item.device)
            press = listener.next_press(0.2 if item.ignored else 1.0)
            if item.ignored:
                assert press is None, f"the listener delivered {item!r}"
            else:
                assert press is not None, f"the listener did not deliver {item!r}"
            if press is not None and (not pad_answers or press.input in pad_answers):
                mapped = pad_answers.get(press.input) if press.input is not None else None
                return Pressed(press, mapped)
            item = self._raise_for(self.answers.pop(0) if self.answers else None)

    @contextlib.contextmanager
    def hide_typing(self) -> Iterator[None]:
        self.hid_typing += 1
        self.hidden = True
        try:
            yield
        finally:
            self.hidden = False

    @property
    def text(self) -> str:
        return "\n".join(self.lines)
