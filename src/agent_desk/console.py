"""The terminal for commands that talk to a person: say a line, ask yes or no.

The pad is a keyboard. While someone presses its keys during a check, the focused terminal may
receive what they type (iTerm2 turns F20 into Ctrl+P and the other F keys into escape
sequences). So before every question the pending input is thrown away, and escape sequences and
control characters are removed from the answer: a stray key never becomes a yes. While the
pad is being pressed on purpose, `hide_typing` turns the terminal's echo off, so those sequences
do not land on screen in the middle of the check's lines.

Setup also takes answers from the pad itself (`await_answer`): it polls the terminal and the
pad's listener in turns, and the first of a typed line or a press is the answer. The HID press
reaches the process before the terminal receives what the pad typed, so the pending input is
thrown away only `SETTLE` seconds after a press (measured in FN-10's spike: 0 ms missed the
bytes, 200 ms never did).
"""

import contextlib
import os
import re
import select
import sys
import time
from collections.abc import Iterator, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, TextIO

from agent_desk.core.inputs import GenericInput
from agent_desk.i18n import t

if TYPE_CHECKING:
    from agent_desk.inputs.ch57x.listen import Press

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


class PressSource(Protocol):
    """Where pad presses come from (FN-09's `PadListener`)."""

    def next_press(self, timeout: float) -> Press | None: ...


@dataclass(frozen=True, slots=True)
class Typed:
    """A line typed in the terminal, already cleaned by `clean_answer`."""

    text: str


@dataclass(frozen=True, slots=True)
class Pressed:
    """A pad press. `answer` is what `pad_answers` maps its input to, None when any press was
    the answer."""

    press: Press
    answer: str | None


@dataclass(frozen=True, slots=True)
class TimedOut:
    pass


Answer = Typed | Pressed | TimedOut


class SetupConsole(Console, Protocol):
    """A Console that also takes an answer from the pad, and typed words other than yes or no.

    Both raise `EOFError` at the end of input: setup cancels instead of taking a default.
    """

    def choose(self, prompt: str, words: Mapping[str, str], default: str) -> str:
        """The value whose catalog word list (`words` maps value to catalog key) holds the
        typed word; `default` for an empty line."""
        ...

    def await_answer(
        self,
        prompt: str,
        listener: PressSource,
        pad_answers: Mapping[GenericInput, str],
        timeout: float | None,
    ) -> Answer:
        """The first of a typed line and a pad press. With `pad_answers` empty any press is the
        answer; otherwise a press of an input not in it is ignored."""
        ...


def clean_answer(raw: str) -> str:
    """What the person typed, without escape sequences or control characters, folded."""
    return _CONTROLS.sub("", _ESCAPES.sub("", raw)).strip().casefold()


def words(key: str, loc: str) -> set[str]:
    return {w.strip().casefold() for w in t(key, loc).split(",") if w.strip()}


def word_for(answer: str, choices: Mapping[str, str], loc: str) -> str | None:
    """The value of `choices` (value to catalog key) whose words hold `answer` exactly."""
    for value, key in choices.items():
        if answer in words(key, loc):
            return value
    return None


def parse_answer(raw: str, loc: str, *, default: bool) -> bool | None:
    """True for yes, False for no, the default for an empty answer, None for anything else.

    The English `y` and `n` are always understood, in every language.
    """
    answer = clean_answer(raw)
    if not answer:
        return default
    if answer in words("console.yes", loc) | {"y", "yes"}:
        return True
    if answer in words("console.no", loc) | {"n", "no"}:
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


def _fileno(stream: TextIO) -> int | None:
    try:
        return stream.fileno()
    except OSError, ValueError:
        return None


def _readable(fd: int, wait: float) -> bool:
    ready, _, _ = select.select([fd], [], [], wait)
    return bool(ready)


class TerminalConsole:
    """A SetupConsole over text streams. `interactive` is whether stdin is a terminal.

    `eof_cancels` makes `confirm` raise `EOFError` at the end of input instead of returning the
    default, as `choose` and `await_answer` always do (setup); remap keeps the default.
    """

    ATTEMPTS = 3
    POLL = 0.05
    SETTLE = 0.2
    STRAY = 1.0  # a line with only escape sequences this soon after a press came from the pad

    def __init__(
        self, stdin: TextIO, stdout: TextIO, loc: str, *, eof_cancels: bool = False
    ) -> None:
        self._in = stdin
        self._out = stdout
        self._loc = loc
        self._eof_cancels = eof_cancels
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
                if self._eof_cancels:
                    raise EOFError
                return default
            answer = parse_answer(line, self._loc, default=default)
            if answer is not None:
                return answer
        return default

    def choose(self, prompt: str, words: Mapping[str, str], default: str) -> str:
        for _ in range(self.ATTEMPTS):
            _discard_pending(self._in)
            print(f"{prompt} ", end="", file=self._out, flush=True)
            line = self._in.readline()
            if not line:
                print(file=self._out, flush=True)
                raise EOFError
            answer = clean_answer(line)
            if not answer:
                return default
            value = word_for(answer, words, self._loc)
            if value is not None:
                return value
        return default

    def await_answer(
        self,
        prompt: str,
        listener: PressSource,
        pad_answers: Mapping[GenericInput, str],
        timeout: float | None,
    ) -> Answer:
        _discard_pending(self._in)
        print(f"{prompt} ", end="", file=self._out, flush=True)
        answer = self._poll(listener, pad_answers, timeout)
        print(file=self._out, flush=True)
        return answer

    def _poll(
        self,
        listener: PressSource,
        pad_answers: Mapping[GenericInput, str],
        timeout: float | None,
    ) -> Answer:
        fd = _fileno(self._in)
        deadline = None if timeout is None else time.monotonic() + timeout
        last_press: float | None = None
        flush_at: float | None = None
        while True:
            now = time.monotonic()
            if flush_at is not None and now >= flush_at:
                _discard_pending(self._in)
                flush_at = None
            press = listener.next_press(0)
            if press is not None:
                last_press = now
                flush_at = now + self.SETTLE  # an ignored press typed into the terminal too
                if not pad_answers or press.input in pad_answers:
                    time.sleep(self.SETTLE)
                    _discard_pending(self._in)
                    mapped = pad_answers.get(press.input) if press.input is not None else None
                    return Pressed(press, mapped)
            if deadline is not None and now >= deadline:
                return TimedOut()
            if fd is not None and not _readable(fd, self.POLL):
                continue
            line = self._in.readline()
            if not line:
                raise EOFError
            text = clean_answer(line)
            stray = last_press is not None and time.monotonic() - last_press < self.STRAY
            if not text and line.strip() and stray:
                continue  # only what an ignored press typed, then Enter: not a deliberate answer
            return Typed(text)
