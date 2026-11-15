"""A console that answers from a script, for flows that talk to a person (remap, setup)."""

import contextlib
from collections.abc import Callable, Iterator


class ScriptedConsole:
    """Records every line said and every question asked; answers questions from `answers`.

    An answer of None, or running out of answers, gives the question's default (like an empty
    line or the end of input). `on_say` sees each line as it is said, so a test can press a pad
    key exactly when the flow asks for it.
    """

    def __init__(
        self,
        answers: list[bool | None] | None = None,
        *,
        interactive: bool = True,
        on_say: Callable[[str], None] | None = None,
    ) -> None:
        self.interactive = interactive
        self.answers = list(answers or [])
        self.lines: list[str] = []
        self.questions: list[str] = []
        self.hidden = False  # inside hide_typing now
        self.hid_typing = 0  # how many times hide_typing was entered
        self._on_say = on_say

    def say(self, text: str) -> None:
        self.lines.append(text)
        if self._on_say is not None:
            self._on_say(text)

    def confirm(self, prompt: str, *, default: bool) -> bool:
        self.questions.append(prompt)
        self.lines.append(prompt)
        answer = self.answers.pop(0) if self.answers else None
        return default if answer is None else answer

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
