"""The terminal for commands that talk to a person: say a line, ask yes or no.

The pad is a keyboard. While someone presses its keys during a check, the focused terminal may
receive what they type (iTerm2 turns F20 into Ctrl+P and the other F keys into escape
sequences). So before every question the pending input is thrown away, and escape sequences and
control characters are removed from the answer: a stray key never becomes a yes.
"""

import os
import re
import sys
from typing import Protocol, TextIO

from agent_desk.i18n import t

# CSI and SS3 sequences (ESC [ ... final, ESC O x), then any other lone control character.
_ESCAPES = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1bO.|\x1b.?")
_CONTROLS = re.compile(r"[\x00-\x1f\x7f]")


class Console(Protocol):
    interactive: bool

    def say(self, text: str) -> None: ...

    def confirm(self, prompt: str, *, default: bool) -> bool: ...


def clean_answer(raw: str) -> str:
    """What the person typed, without escape sequences or control characters, folded."""
    return _CONTROLS.sub("", _ESCAPES.sub("", raw)).strip().casefold()


def _words(key: str, loc: str) -> set[str]:
    return {w.strip().casefold() for w in t(key, loc).split(",") if w.strip()}


def parse_answer(raw: str, loc: str, *, default: bool) -> bool | None:
    """True for yes, False for no, the default for an empty answer, None for anything else.

    The English `y` and `n` are always understood, in every language.
    """
    answer = clean_answer(raw)
    if not answer:
        return default
    if answer in _words("console.yes", loc) | {"y", "yes"}:
        return True
    if answer in _words("console.no", loc) | {"n", "no"}:
        return False
    return None


def _discard_pending(stream: TextIO) -> None:
    """Throw away what was typed before the question. Only a real terminal has such a buffer."""
    if sys.platform == "win32":
        return
    try:
        fd = stream.fileno()
    except OSError, ValueError:
        return
    if not os.isatty(fd):
        return
    import termios

    try:
        termios.tcflush(fd, termios.TCIFLUSH)
    except termios.error:
        return


class TerminalConsole:
    """A Console over text streams. `interactive` is whether stdin is a terminal."""

    ATTEMPTS = 3

    def __init__(self, stdin: TextIO, stdout: TextIO, loc: str) -> None:
        self._in = stdin
        self._out = stdout
        self._loc = loc
        try:
            self.interactive = stdin.isatty()
        except OSError, ValueError:
            self.interactive = False

    def say(self, text: str) -> None:
        print(text, file=self._out, flush=True)

    def confirm(self, prompt: str, *, default: bool) -> bool:
        hint = t("console.defaultYes" if default else "console.defaultNo", self._loc)
        for _ in range(self.ATTEMPTS):
            _discard_pending(self._in)
            print(f"{prompt} {hint} ", end="", file=self._out, flush=True)
            line = self._in.readline()
            if not line:  # end of input
                print(file=self._out, flush=True)
                return default
            answer = parse_answer(line, self._loc, default=default)
            if answer is not None:
                return answer
        return default
