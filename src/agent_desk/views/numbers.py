"""Number, money, percent and time text for the views, per locale.

The project has no formatting library at runtime, so this is a small table for the three
supported locales. Tests compare it with CLDR (through Babel, a dev-only dependency), except for
one deliberate difference: CLDR puts a narrow no-break space before AM/PM and the display font
has no glyph for it, so a plain space is drawn.
"""

import datetime
from decimal import ROUND_HALF_EVEN, Decimal
from typing import NamedTuple

from agent_desk.i18n import DEFAULT_LOCALE, LOCALES, resolve_locale

NBSP = " "
COMPACT_FROM = 1_000_000


class _Style(NamedTuple):
    group: str
    decimal: str
    units: tuple[tuple[int, str], ...]  # (threshold, suffix), largest first
    money: str  # `{}` is the amount
    time: str  # "12h" or "24h" or "24h-bare" (no leading zero on the hour)


_STYLES = {
    "en": _Style(",", ".", ((10**9, "B"), (10**6, "M")), "${}", "12h"),
    "pt-BR": _Style(
        ".", ",", ((10**9, f"{NBSP}bi"), (10**6, f"{NBSP}mi")), f"US${NBSP}{{}}", "24h"
    ),
    "es": _Style(".", ",", ((10**6, f"{NBSP}M"),), f"{{}}{NBSP}US$", "24h-bare"),
}
# CLDR's percent pattern: `25%` in en and pt-BR, `25` + no-break space + `%` in es.
_PERCENT = {"en": "{}%", "pt-BR": "{}%", "es": f"{{}}{NBSP}%"}


def _style(loc: str | None) -> _Style:
    use = loc or resolve_locale()
    return _STYLES[use if use in LOCALES else DEFAULT_LOCALE]


def _grouped(n: int, sep: str) -> str:
    return f"{n:,}".replace(",", sep)


def format_percent(n: int, loc: str | None = None) -> str:
    """A whole percentage, clamped to 0..100: `25%` (en, pt-BR) or `25 %` (es)."""
    use = loc or resolve_locale()
    pattern = _PERCENT[use if use in LOCALES else DEFAULT_LOCALE]
    return pattern.format(min(100, max(0, int(n))))


def format_count(n: int, loc: str | None = None) -> str:
    """`12345` as `12,345` (en) or `12.345` (pt-BR, es). Negative values read as zero."""
    return _grouped(max(0, int(n)), _style(loc).group)


def format_compact(n: int, loc: str | None = None) -> str:
    """The full number below a million, then one decimal and a unit: `4.2M`, `4,2 mi`, `4,2 M`."""
    n = max(0, int(n))
    style = _style(loc)
    if n < COMPACT_FROM:
        return _grouped(n, style.group)
    index = next(i for i, (threshold, _) in enumerate(style.units) if n >= threshold)
    while True:
        threshold, suffix = style.units[index]
        value = (Decimal(n) / threshold).quantize(Decimal("0.1"), ROUND_HALF_EVEN)
        if value >= 1000 and index > 0:  # 999.95 M rounds up to 1000 M: say 1B instead
            index -= 1
            continue
        break
    text = f"{value:f}".removesuffix(".0").replace(".", style.decimal)
    return text + suffix


def format_money(amount: float, loc: str | None = None) -> str:
    """US dollars with two decimals: `$12.34`, `US$ 12,34`, `12,34 US$`."""
    style = _style(loc)
    cents = Decimal(str(max(0.0, amount))).quantize(Decimal("0.01"), ROUND_HALF_EVEN)
    whole, _, fraction = f"{cents:f}".partition(".")
    return style.money.format(f"{_grouped(int(whole), style.group)}{style.decimal}{fraction}")


def format_time(moment: datetime.time, loc: str | None = None) -> str:
    """`2:32 PM` (en), `14:32` (pt-BR), `14:32` and `9:05` (es)."""
    kind = _style(loc).time
    if kind == "12h":
        suffix = "AM" if moment.hour < 12 else "PM"
        return f"{moment.hour % 12 or 12}:{moment.minute:02d} {suffix}"
    hour = f"{moment.hour}" if kind == "24h-bare" else f"{moment.hour:02d}"
    return f"{hour}:{moment.minute:02d}"
