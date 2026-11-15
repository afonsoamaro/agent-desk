import io
import os
import sys
import threading

import pytest

from agent_desk.console import TerminalConsole, clean_answer, parse_answer


def _console(text: str, loc: str = "en") -> tuple[TerminalConsole, io.StringIO]:
    out = io.StringIO()
    return TerminalConsole(io.StringIO(text), out, loc), out


@pytest.mark.parametrize(
    ("loc", "yes", "no"),
    [
        ("en", ["y", "yes", " YES ", "Y"], ["n", "no", "No "]),
        ("pt-BR", ["s", "sim", "SIM", "y", "yes"], ["n", "não", "NÃO", "nao", "no"]),
        ("es", ["s", "sí", "si", "Sí", "y"], ["n", "no", "NO"]),
    ],
)
def test_the_words_for_yes_and_no_in_each_language(loc: str, yes: list[str], no: list[str]) -> None:
    for word in yes:
        assert parse_answer(word + "\n", loc, default=False) is True, word
    for word in no:
        assert parse_answer(word + "\n", loc, default=True) is False, word


def test_an_empty_answer_is_the_default() -> None:
    assert parse_answer("\n", "en", default=True) is True
    assert parse_answer("  \n", "en", default=False) is False


def test_anything_else_is_not_an_answer() -> None:
    assert parse_answer("maybe\n", "en", default=False) is None
    assert parse_answer("sim\n", "en", default=False) is None  # Portuguese yes is not English


@pytest.mark.parametrize(
    "raw",
    ["\x1b[25~n", "\x1b[1;2Pn", "\x10n", "n\x1b[18;2~", "\x1b[15;2~\x1b[17;2~n", "\x1bOPn"],
)
def test_what_the_pad_types_into_the_terminal_is_removed_from_the_answer(raw: str) -> None:
    # iTerm2 turns F13 into ESC [1;2P, F20 into Ctrl+P, F17 and F18 into ESC [15;2~ / [17;2~.
    assert clean_answer(raw) == "n"
    assert parse_answer(raw, "en", default=True) is False


def test_a_stray_key_alone_is_an_empty_answer_and_gives_the_default() -> None:
    assert parse_answer("\x1b[1;2P\n", "en", default=True) is True


def test_confirm_shows_the_hint_for_the_default() -> None:
    console, out = _console("y\n")
    assert console.confirm("Write?", default=False) is True
    assert out.getvalue() == "Write? [y/N] "
    console, out = _console("\n", "pt-BR")
    assert console.confirm("Gravar?", default=True) is True
    assert out.getvalue() == "Gravar? [S/n] "


def test_end_of_input_is_the_default() -> None:
    console, _ = _console("")
    assert console.confirm("Write?", default=False) is False
    console, _ = _console("")
    assert console.confirm("Write?", default=True) is True


def test_a_wrong_answer_asks_again_then_gives_up_on_the_default() -> None:
    console, out = _console("maybe\nyes\n")
    assert console.confirm("Write?", default=False) is True
    assert out.getvalue().count("Write?") == 2
    console, out = _console("a\nb\nc\ny\n")
    assert console.confirm("Write?", default=False) is False
    assert out.getvalue().count("Write?") == TerminalConsole.ATTEMPTS


def test_say_prints_a_line() -> None:
    console, out = _console("")
    console.say("hello")
    assert out.getvalue() == "hello\n"


def test_a_stream_is_not_interactive_and_a_pipe_reads_like_a_file() -> None:
    read_fd, write_fd = os.pipe()
    os.write(write_fd, b"n\n")
    os.close(write_fd)
    with os.fdopen(read_fd, "r") as stdin:
        console = TerminalConsole(stdin, io.StringIO(), "en")
        assert console.interactive is False
        assert console.confirm("Write?", default=True) is False
    assert TerminalConsole(io.StringIO(), io.StringIO(), "en").interactive is False


@pytest.mark.skipif(sys.platform == "win32", reason="needs a POSIX pty")
def test_on_a_terminal_what_was_typed_before_the_question_is_discarded() -> None:
    prompted = threading.Event()

    class _Out(io.StringIO):
        def write(self, s: str) -> int:
            if "Write?" in s:
                prompted.set()
            return super().write(s)

    controller, terminal = os.openpty()
    try:
        stdin = os.fdopen(terminal, "r", closefd=False)
        console = TerminalConsole(stdin, _Out(), "en")
        assert console.interactive is True
        os.write(controller, b"y\n")  # typed (or sent by the pad) before the prompt
        answers: list[bool] = []

        def ask() -> None:
            answers.append(console.confirm("Write?", default=False))

        thread = threading.Thread(target=ask)
        thread.start()
        assert prompted.wait(5)
        os.write(controller, b"n\n")  # the answer to the question
        thread.join(5)
        assert answers == [False]
    finally:
        os.close(controller)
        os.close(terminal)


def test_hiding_typing_on_a_stream_is_harmless() -> None:
    console, out = _console("y\n")
    with console.hide_typing():
        console.say("press")
    assert out.getvalue() == "press\n"


@pytest.mark.skipif(sys.platform == "win32", reason="needs a POSIX pty")
def test_hiding_typing_turns_the_echo_off_and_always_back_on() -> None:
    import termios

    controller, terminal = os.openpty()
    try:
        stdin = os.fdopen(terminal, "r", closefd=False)
        console = TerminalConsole(stdin, io.StringIO(), "en")

        def echo() -> bool:
            return bool(termios.tcgetattr(terminal)[3] & termios.ECHO)

        assert echo()
        with console.hide_typing():
            assert not echo()
        assert echo()
        with pytest.raises(KeyboardInterrupt), console.hide_typing():
            assert not echo()
            raise KeyboardInterrupt
        assert echo()
    finally:
        os.close(controller)
        os.close(terminal)
