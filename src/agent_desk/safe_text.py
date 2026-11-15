"""Make untrusted text safe to print.

A hook command read from somebody's settings file can carry control characters, bidi overrides
or zero-width characters that make a line on the terminal say something other than what it is.
`visible` shows every such character as an escape and caps the length, so what the owner reads
in a diff or a prompt is what is in the file.
"""

import unicodedata

_HIDDEN = {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}


def visible(text: str, limit: int = 200, *, keep_newlines: bool = False) -> str:
    """`text` with control, invisible and bidi characters made visible, at most `limit` long.

    With `keep_newlines`, a plain `\\n` stays a line break (another program's multi-line output);
    every other control character, `\\r` included, is still escaped.
    """
    shown: list[str] = []
    for index, ch in enumerate(text):
        if index >= limit:
            shown.append(f"... (+{len(text) - limit} more)")
            break
        kept = keep_newlines and ch == "\n"
        if kept or ch == " " or (ch.isprintable() and unicodedata.category(ch) not in _HIDDEN):
            shown.append(ch)
        elif ord(ch) < 0x100:
            shown.append(f"\\x{ord(ch):02x}")
        elif ord(ch) < 0x10000:
            shown.append(f"\\u{ord(ch):04x}")
        else:
            shown.append(f"\\U{ord(ch):08x}")
    return "".join(shown)
