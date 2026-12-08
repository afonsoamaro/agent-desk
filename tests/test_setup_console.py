"""`await_answer` and `choose` over real pipes and a pty, with a fake listener."""

import io
import os
import queue
import sys
import threading
import time
from collections.abc import Iterator
from typing import TextIO

import pytest

from agent_desk import console as console_module
from agent_desk.console import (
    Pressed,
    SetupConsole,
    TerminalConsole,
    TimedOut,
    Typed,
    word_for,
)
from agent_desk.core.inputs import GenericInput
from agent_desk.inputs.ch57x.listen import Press
from tests.ch57x_helpers import PAD

YES_NO: dict[GenericInput, str] = {"key1": "yes", "key2": "no"}
SKIP_NONE = {"skip": "setup.word.skip", "none": "setup.word.none", "retry": "setup.word.retry"}


def press(generic: GenericInput | None, usage: int = 0x68) -> Press:
    return Press(PAD, 0x07, usage, generic, "agent-desk", time.monotonic())


class FakeListener:
    """Presses a test queues, optionally after a delay, from another thread."""

    def __init__(self) -> None:
        self._q: queue.Queue[Press] = queue.Queue()
        self.polls = 0
        self.taken = threading.Event()  # set once a press has been handed out

    def later(self, item: Press, delay: float = 0.0) -> None:
        timer = threading.Timer(delay, self._q.put, (item,))
        _timers.append(timer)
        timer.start()

    def next_press(self, timeout: float) -> Press | None:
        self.polls += 1
        try:
            item = self._q.get(timeout=timeout)
        except queue.Empty:
            return None
        self.taken.set()
        return item


@pytest.fixture(autouse=True)
def _fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(TerminalConsole, "SETTLE", 0.02)
    monkeypatch.setattr(TerminalConsole, "POLL", 0.01)


@pytest.fixture
def pipe() -> Iterator[tuple[TextIO, int]]:
    r, w = os.pipe()
    reader = os.fdopen(r, "r", encoding="utf-8")
    try:
        yield reader, w
    finally:
        reader.close()
        os.close(w)


@pytest.fixture
def terminal() -> Iterator[tuple[TextIO, int]]:
    """A pty, as setup runs on: canonical mode hands over one line per read, like a terminal."""
    if sys.platform == "win32":
        pytest.skip("needs a POSIX pty")
    controller, term = os.openpty()
    reader = os.fdopen(term, "r", encoding="utf-8", closefd=False)
    try:
        yield reader, controller
    finally:
        reader.close()
        os.close(controller)
        os.close(term)


_timers: list[threading.Timer] = []


@pytest.fixture(autouse=True)
def _no_late_writes() -> Iterator[None]:
    """A write still pending when a test ends would land in the next test's pipe (same fd)."""
    yield
    while _timers:
        timer = _timers.pop()
        timer.cancel()
        timer.join()


def write_later(fd: int, text: str, delay: float) -> None:
    timer = threading.Timer(delay, os.write, (fd, text.encode()))
    _timers.append(timer)
    timer.start()


def test_terminal_console_is_a_setup_console() -> None:
    console: SetupConsole = TerminalConsole(io.StringIO(), io.StringIO(), "en")
    assert console.interactive is False


def test_a_press_that_comes_first_is_the_answer(pipe: tuple[TextIO, int]) -> None:
    reader, w = pipe
    listener = FakeListener()
    listener.later(press("key1"), 0.02)
    write_later(w, "no\n", 0.5)
    out = io.StringIO()
    answer = TerminalConsole(reader, out, "en").await_answer("Screen?", listener, YES_NO, 2.0)
    assert isinstance(answer, Pressed) and answer.answer == "yes"
    assert answer.press.input == "key1"
    assert out.getvalue() == "Screen? \n"


def test_a_typed_line_that_comes_first_is_the_answer(pipe: tuple[TextIO, int]) -> None:
    reader, w = pipe
    listener = FakeListener()
    write_later(w, " No \n", 0.02)
    listener.later(press("key1"), 0.5)
    answer = TerminalConsole(reader, io.StringIO(), "en").await_answer(
        "Screen?", listener, YES_NO, 2.0
    )
    assert answer == Typed("no")


def test_nothing_before_the_timeout_is_timed_out(pipe: tuple[TextIO, int]) -> None:
    reader, _ = pipe
    started = time.monotonic()
    answer = TerminalConsole(reader, io.StringIO(), "en").await_answer(
        "Press", FakeListener(), {}, 0.15
    )
    assert answer == TimedOut()
    assert 0.15 <= time.monotonic() - started < 1.0


def test_with_an_empty_map_any_press_of_any_control_is_the_answer(
    pipe: tuple[TextIO, int],
) -> None:
    reader, _ = pipe
    listener = FakeListener()
    unknown = press(None, usage=0xB5)  # a factory media key: no generic input
    listener.later(unknown)
    answer = TerminalConsole(reader, io.StringIO(), "en").await_answer("Press", listener, {}, 2.0)
    assert answer == Pressed(unknown, None)


def test_a_press_not_in_the_map_is_ignored(pipe: tuple[TextIO, int]) -> None:
    reader, _ = pipe
    listener = FakeListener()
    listener.later(press("key3"))
    listener.later(press("knob_cw"), 0.05)
    listener.later(press("key2"), 0.1)
    answer = TerminalConsole(reader, io.StringIO(), "en").await_answer(
        "Screen?", listener, YES_NO, 2.0
    )
    assert isinstance(answer, Pressed) and answer.answer == "no"


def test_without_a_press_in_the_map_the_ignored_ones_end_in_a_timeout(
    pipe: tuple[TextIO, int],
) -> None:
    reader, _ = pipe
    listener = FakeListener()
    listener.later(press("key3"))
    answer = TerminalConsole(reader, io.StringIO(), "en").await_answer(
        "Screen?", listener, YES_NO, 0.2
    )
    assert answer == TimedOut()


def test_end_of_input_raises() -> None:
    r, w = os.pipe()
    os.close(w)
    with os.fdopen(r, "r", encoding="utf-8") as reader, pytest.raises(EOFError):
        TerminalConsole(reader, io.StringIO(), "en").await_answer("?", FakeListener(), {}, 2.0)


def test_a_line_of_only_pad_bytes_right_after_an_ignored_press_is_not_an_answer(
    terminal: tuple[TextIO, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Ordered by events, not by time: the pad's line lands after the discard that follows the
    # press, and "right after" is wide enough that a slow machine still counts as right after.
    reader, controller = terminal
    monkeypatch.setattr(TerminalConsole, "STRAY", 30.0)
    listener = FakeListener()
    flushed = threading.Event()
    discard = console_module._discard_pending

    def spy(stream: TextIO) -> None:
        discard(stream)
        if listener.taken.is_set():
            flushed.set()

    monkeypatch.setattr(console_module, "_discard_pending", spy)

    def pad_then_person() -> None:
        if flushed.wait(10):
            os.write(controller, b"\x1b[1;2P\nyes\n")

    writer = threading.Thread(target=pad_then_person)
    writer.start()
    listener.later(press("key3"))  # not an answer here, and it typed ESC [1;2P
    try:
        answer = TerminalConsole(reader, io.StringIO(), "en").await_answer(
            "Screen?", listener, YES_NO, 20.0
        )
    finally:
        writer.join(15)
    assert flushed.is_set(), "the console never discarded after the press"
    assert answer == Typed("yes")


def test_a_line_of_only_pad_bytes_with_no_press_nearby_is_an_enter(
    pipe: tuple[TextIO, int],
) -> None:
    reader, w = pipe
    write_later(w, "\x1b[1;2P\n", 0.02)
    answer = TerminalConsole(reader, io.StringIO(), "en").await_answer(
        "Screen?", FakeListener(), YES_NO, 2.0
    )
    assert answer == Typed("")


# --- choose -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("loc", "typed", "expected"),
    [
        ("en", "skip", "skip"),
        ("en", " SKIP ", "skip"),
        ("en", "none", "none"),
        ("en", "r", "retry"),
        ("pt-BR", "pular", "skip"),
        ("pt-BR", "nenhum", "none"),
        ("pt-BR", "Nenhuma", "none"),
        ("es", "omitir", "skip"),
        ("es", "ninguno", "none"),
        ("es", "r", "retry"),
    ],
)
def test_the_typed_words_in_each_language(loc: str, typed: str, expected: str) -> None:
    console = TerminalConsole(io.StringIO(typed + "\n"), io.StringIO(), loc)
    assert console.choose("?", SKIP_NONE, "keep") == expected


@pytest.mark.parametrize("typed", ["skipx", "xskip", "sk", "skip it", "pular"])
def test_a_word_must_match_whole_and_in_the_language(typed: str) -> None:
    assert word_for(typed, SKIP_NONE, "en") is None


def test_choose_gives_the_default_for_an_empty_line_and_after_three_unknown_answers() -> None:
    console = TerminalConsole(io.StringIO("\n"), io.StringIO(), "en")
    assert console.choose("?", SKIP_NONE, "keep") == "keep"
    out = io.StringIO()
    console = TerminalConsole(io.StringIO("a\nb\nc\nskip\n"), out, "en")
    assert console.choose("Pad?", SKIP_NONE, "keep") == "keep"
    assert out.getvalue().count("Pad?") == 3


def test_choose_raises_at_the_end_of_input() -> None:
    with pytest.raises(EOFError):
        TerminalConsole(io.StringIO(""), io.StringIO(), "en").choose("?", SKIP_NONE, "keep")


def test_confirm_raises_at_the_end_of_input_only_when_asked_to() -> None:
    assert TerminalConsole(io.StringIO(""), io.StringIO(), "en").confirm("?", default=True)
    console = TerminalConsole(io.StringIO(""), io.StringIO(), "en", eof_cancels=True)
    with pytest.raises(EOFError):
        console.confirm("?", default=True)


# --- a real terminal ----------------------------------------------------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX terminal")
def test_input_typed_before_the_question_is_discarded_on_a_terminal() -> None:
    import pty

    leader, follower = pty.openpty()
    stdin = os.fdopen(follower, "r", encoding="utf-8")
    try:
        os.write(leader, b"\x1b[1;2Pold\n")  # typed before the question
        time.sleep(0.05)
        write_later(leader, "skip\n", 0.1)
        console = TerminalConsole(stdin, io.StringIO(), "en")
        assert console.interactive
        assert console.await_answer("?", FakeListener(), YES_NO, 2.0) == Typed("skip")
    finally:
        stdin.close()
        os.close(leader)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX terminal")
def test_what_the_pad_types_after_the_press_is_discarded_before_the_next_question() -> None:
    import pty

    leader, follower = pty.openpty()
    stdin = os.fdopen(follower, "r", encoding="utf-8")
    try:
        console = TerminalConsole(stdin, io.StringIO(), "en")
        listener = FakeListener()
        listener.later(press("key1"))
        # The terminal receives the pad's bytes after the HID press, within the settle time.
        write_later(leader, "\x1b[1;2P\x1b[1;2P", 0.005)
        assert isinstance(console.await_answer("?", listener, YES_NO, 2.0), Pressed)
        os.write(leader, b"next\n")
        assert stdin.readline() == "next\n"  # not "\x1b[1;2P\x1b[1;2Pnext\n"
    finally:
        stdin.close()
        os.close(leader)
