import pytest
from PIL import ImageFont

from agent_desk.theme import font_path
from agent_desk.views.text import columns_for, fit_text, has_glyph, sanitize, wrap_chars

FONT = ImageFont.truetype(font_path("regular"), 14)
WIDTHS = [448, 288]  # inner width of the card in landscape and in portrait

SAMPLES = [
    "set -euo pipefail",
    "  docker build -t registry.example.invalid/billing-api:$TAG .",
    "curl -fsS -X POST https://deploy.example.invalid/api/v2/environments/staging/releases?ref=1234567890abcdef&notify=true",
    "a" * 200,
    "word " * 60,
    "    indented\n        more\n\ttabbed",
    "naïve café — ação 日本語 ✓",
    "",
    "\n\n",
]


def _non_space(text: str) -> str:
    return "".join(text.split())


@pytest.mark.parametrize("width", WIDTHS)
@pytest.mark.parametrize("text", SAMPLES)
def test_no_line_is_wider_than_the_frame_and_no_visible_character_is_lost(
    text: str, width: int
) -> None:
    columns = columns_for(FONT, width)
    lines = wrap_chars(text, columns)
    assert all(len(line) <= columns for line in lines)
    assert all(FONT.getlength(line) <= width for line in lines)
    assert _non_space("".join(lines)) == _non_space(text)


@pytest.mark.parametrize("width", WIDTHS)
def test_columns_follow_the_font_advance(width: int) -> None:
    # The advance is 8.4 px with raqm and 8.0 px without it, so compare against the measured
    # advance instead of a fixed column count.
    advance = FONT.getlength("M")
    columns = columns_for(FONT, width)
    assert columns * advance <= width < (columns + 1) * advance


def test_columns_are_never_zero() -> None:
    assert columns_for(FONT, 1) == 1


def test_a_word_that_fits_moves_whole_to_the_next_line() -> None:
    assert wrap_chars("aaaa bbbb cccc", 9) == ["aaaa bbbb", "cccc"]


def test_a_word_wider_than_a_line_breaks_by_character() -> None:
    lines = wrap_chars("x " + "p" * 25, 10)
    assert lines == ["x pppppppp", "pppppppppp", "ppppppp"]


def test_a_long_word_fills_the_rest_of_the_current_line_first() -> None:
    assert wrap_chars("ab " + "c" * 10, 8) == ["ab ccccc", "ccccc"]


def test_indentation_of_a_lines_first_row_is_kept() -> None:
    assert wrap_chars("    indented text", 40) == ["    indented text"]


def test_newlines_are_preserved_as_separate_lines() -> None:
    assert wrap_chars("a\n\nb", 10) == ["a", "", "b"]


def test_empty_text_is_one_empty_line() -> None:
    assert wrap_chars("", 10) == [""]


def test_fit_text_leaves_short_text_alone_and_shortens_long_text_with_an_ellipsis() -> None:
    assert fit_text("short", FONT, 448) == "short"
    shortened = fit_text("a" * 100, FONT, 100)
    assert shortened.endswith("…") and FONT.getlength(shortened) <= 100
    assert fit_text("anything", FONT, 1) == "…"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("echo hello", "echo hello"),
        ("a\rb", "a^Mb"),
        ("\x1b[31m", "^[[31m"),
        ("nul\x00", "nul^@"),
        ("del\x7f", "del^?"),
        ("a\tb", "a    b"),
        ("c1\x85", "c1<U+0085>"),
        ("rm\u202e -rf", "rm<U+202E> -rf"),
        ("zero\u200bwidth", "zero<U+200B>width"),
        ("nbsp\u00a0x", "nbsp<U+00A0>x"),
        ("日本", "<U+65E5><U+672C>"),
        ("😀", "<U+1F600>"),
        ("a\ud800b", "a<U+D800>b"),
        ("line\nbreak", "line^Jbreak"),
    ],
)
def test_sanitize_makes_every_hidden_or_unrenderable_character_visible(
    text: str, expected: str
) -> None:
    assert sanitize(text, FONT) == expected


def test_sanitize_keeps_newlines_when_asked() -> None:
    assert sanitize("a\nb\r\nc", FONT, keep_newlines=True) == "a\nb^M\nc"


@pytest.mark.parametrize("text", ["café ação ñ ü", "→ ◀▶ ▼ ✓ ✗ · │ ─", "$ set -euo pipefail"])
def test_sanitize_leaves_text_the_font_can_draw_untouched(text: str) -> None:
    assert sanitize(text, FONT) == text
    assert all(has_glyph(FONT, c) for c in text)


def test_the_font_does_not_have_cjk_or_emoji() -> None:
    assert not has_glyph(FONT, "日") and not has_glyph(FONT, "😀")
