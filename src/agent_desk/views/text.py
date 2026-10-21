"""Text wrapping and fitting for the bundled monospace font.

Wrapping never drops a visible character: a word that fits a line moves to the next line whole,
a word wider than a line is broken by character (paths, URLs, long flags). Only whitespace at a
wrap point may be dropped. A command that is cut off is an approval risk, so nothing is
shortened here; only `fit_text` (for metadata like a session label) adds an ellipsis.
"""

import re
import unicodedata
from functools import cache

from PIL import Image, ImageDraw, ImageFont

ELLIPSIS = "…"
_TOKENS = re.compile(r"\s+|\S+")


def columns_for(font: ImageFont.FreeTypeFont, max_width: float) -> int:
    """How many characters of this monospace font fit in `max_width` pixels (at least 1)."""
    return max(1, int(max_width // font.getlength("M")))


def wrap_chars(text: str, columns: int) -> list[str]:
    """Wrap `text` to at most `columns` characters per line, keeping every visible character."""
    columns = max(1, columns)
    lines: list[str] = []
    for paragraph in text.split("\n"):
        current = ""
        for token in _TOKENS.findall(paragraph):
            if len(current) + len(token) <= columns:
                current += token
            elif token.isspace():
                lines.append(current)  # the whitespace at the wrap point is dropped
                current = ""
            elif len(token) <= columns:
                lines.append(current)
                current = token
            else:  # a word wider than a line: break it by character
                for char in token:
                    if len(current) >= columns:
                        lines.append(current)
                        current = ""
                    current += char
        lines.append(current)
    return lines


def fit_text(text: str, font: ImageFont.FreeTypeFont, max_width: float) -> str:
    """`text` if it fits `max_width`, else shortened with an ellipsis. For metadata only."""
    if font.getlength(text) <= max_width:
        return text
    columns = columns_for(font, max_width)
    return text[: max(0, columns - 1)] + ELLIPSIS if columns > 1 else ELLIPSIS[:columns]


# Tab width when a command is shown (a tab in a shell script is just indentation).
TAB = "    "
_HIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp", "Zs"})


@cache
def _glyph_signature(font: ImageFont.FreeTypeFont, char: str) -> bytes:
    size = int(font.size) * 2
    image = Image.new("L", (size, size), 0)
    ImageDraw.Draw(image).text((2, 2), char, font=font, fill=255)
    return image.tobytes()


@cache
def has_glyph(font: ImageFont.FreeTypeFont, char: str) -> bool:
    """False when the font would draw its "missing glyph" box instead of `char`."""
    if char.isascii():
        return True
    return _glyph_signature(font, char) != _glyph_signature(font, "\uffff")


def _escape(char: str) -> str:
    code = ord(char)
    if code < 0x20:
        return "^" + chr(code + 0x40)
    if code == 0x7F:
        return "^?"
    return f"<U+{code:04X}>"


def sanitize(text: str, font: ImageFont.FreeTypeFont, *, keep_newlines: bool = False) -> str:
    """Make every character of `text` visible, so nothing in a command can hide.

    Control characters become caret notation (`^M`, `^[` for escape sequences), invisible and
    format characters (zero-width, bidi overrides, non-ASCII spaces) and anything the font has no
    glyph for (CJK, emoji) become `<U+XXXX>`. Tabs become four spaces. Plain printable text, accents
    and the glyphs of the bundled font are untouched. With `keep_newlines`, `\n` is kept as a
    line break; otherwise it is shown as `^J`.
    """
    out: list[str] = []
    for char in text:
        if char == "\n" and keep_newlines:
            out.append(char)
        elif char == "\t":
            out.append(TAB)
        elif char == " " or (
            unicodedata.category(char) not in _HIDDEN_CATEGORIES and has_glyph(font, char)
        ):
            out.append(char)
        else:
            out.append(_escape(char))
    return "".join(out)
