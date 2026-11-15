from agent_desk.safe_text import visible


def test_a_newline_is_escaped_unless_kept() -> None:
    assert visible("a\nb") == "a\\x0ab"
    assert visible("a\nb", keep_newlines=True) == "a\nb"


def test_keeping_newlines_still_escapes_every_other_control() -> None:
    text = "ok\r\n\x1b[31mred‮evil\x00"
    assert visible(text, keep_newlines=True) == "ok\\x0d\n\\x1b[31mred\\u202eevil\\x00"


def test_the_limit_still_applies_with_newlines() -> None:
    assert visible("ab\ncd", 3, keep_newlines=True) == "ab\n... (+2 more)"
