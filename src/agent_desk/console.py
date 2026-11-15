"""The terminal for commands that talk to a person: say a line, ask yes or no.

The pad is a keyboard. While someone presses its keys during a check, the focused terminal may
receive what they type (iTerm2 turns F20 into Ctrl+P and the other F keys into escape
sequences). So before every question the pending input is thrown away, and escape sequences and
control characters are removed from the answer: a stray key never becomes a yes. While the
pad is being pressed on purpose, `hide_typing` turns the terminal's echo off, so those sequences
do not land on screen in the middle of the check's lines.
"""

import contextlib
import os
import re
import sys
from collections.abc import Iterator
from contextlib import AbstractContextManager
from typing import Protocol, TextIO

from agent_desk.i18n import t

# CSI and SS3 sequences (ESC [ ... final, ESC O x), then any other lone control character.
_ESCAPES = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1bO.|\x1b.?")
_CONTROLS = re.compile(r"[\x00-\x1f\x7f]")


class Console(Protocol):
    interactive: bool

    def say(self, text: str) -> None: ...

    def confirm(self, prompt: str, *, default: bool) -> bool: ...

    def hide_typing(self) -> AbstractContextManager[None]:
        """While open, what is typed into the terminal is not shown (the pad is being pressed)."""
        ...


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


def _tty_fd(stream: TextIO) -> int | None:
    if sys.platform == "win32":
        return None
    try:
        fd = stream.fileno()
    except OSError, ValueError:
        return None
    return fd if os.isatty(fd) else None


@contextlib.contextmanager
def _echo_off(stream: TextIO) -> Iterator[None]:
    """Turn the terminal's echo off, and always back on, even on Ctrl+C."""
    fd = _tty_fd(stream)
    if fd is None or sys.platform == "win32":
        yield
        return
    import termios

    try:
        saved = termios.tcgetattr(fd)
    except termios.error:
        yield
        return
    quiet = list(saved)
    quiet[3] &= ~termios.ECHO
    try:
        termios.tcsetattr(fd, termios.TCSANOW, quiet)
        yield
    finally:
        with contextlib.suppress(termios.error):
            termios.tcsetattr(fd, termios.TCSANOW, saved)


def _discard_pending(stream: TextIO) -> None:
    """Throw away what was typed before the question. Only a real terminal has such a buffer."""
    fd = _tty_fd(stream)
    if fd is None or sys.platform == "win32":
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

    def hide_typing(self) -> AbstractContextManager[None]:
        return _echo_off(self._in)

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
