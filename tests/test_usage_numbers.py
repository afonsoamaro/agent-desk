import datetime

import pytest
from babel.dates import format_time as babel_time
from babel.numbers import format_compact_decimal, format_currency, format_decimal
from babel.numbers import format_percent as babel_percent

from agent_desk.i18n import LOCALES
from agent_desk.views.usage.numbers import (
    NBSP,
    format_compact,
    format_count,
    format_money,
    format_percent,
    format_time,
)

BABEL = {"en": "en", "pt-BR": "pt_BR", "es": "es"}
COUNTS = [0, 1, 999, 1_000, 1_234, 12_000, 12_345, 99_999, 999_999, 1_000_000, 4_200_000]
COMPACT = [1_000_000, 1_049_999, 1_050_000, 4_200_000, 12_345_678, 999_949_999, 1_234_567_890]
MONEY = [0.0, 0.5, 12.34, 38.2, 999.99, 1234.5, 1_000_000.0]
TIMES = [datetime.time(0, 5), datetime.time(9, 5), datetime.time(12, 0), datetime.time(14, 32)]


def test_the_fixed_examples_of_the_plan() -> None:
    assert format_count(12_345, "en") == "12,345"
    assert format_count(12_345, "pt-BR") == "12.345"
    assert format_count(12_345, "es") == "12.345"
    assert format_compact(4_200_000, "en") == "4.2M"
    assert format_compact(4_200_000, "pt-BR") == f"4,2{NBSP}mi"
    assert format_compact(4_200_000, "es") == f"4,2{NBSP}M"
    assert format_compact(1_234_567_890, "en") == "1.2B"
    assert format_compact(1_234_567_890, "pt-BR") == f"1,2{NBSP}bi"
    assert format_compact(1_234_567_890, "es") == f"1234,6{NBSP}M"
    assert format_money(12.34, "en") == "$12.34"
    assert format_money(12.34, "pt-BR") == f"US${NBSP}12,34"
    assert format_money(12.34, "es") == f"12,34{NBSP}US$"
    assert format_time(datetime.time(14, 32), "en") == "2:32 PM"
    assert format_time(datetime.time(14, 32), "pt-BR") == "14:32"
    assert format_time(datetime.time(9, 5), "pt-BR") == "09:05"
    assert format_time(datetime.time(9, 5), "es") == "9:05"


@pytest.mark.parametrize("loc", LOCALES)
@pytest.mark.parametrize("n", COUNTS)
def test_count_matches_cldr(loc: str, n: int) -> None:
    assert format_count(n, loc) == format_decimal(n, locale=BABEL[loc])


@pytest.mark.parametrize("loc", LOCALES)
@pytest.mark.parametrize("n", COMPACT)
def test_compact_from_a_million_matches_cldr(loc: str, n: int) -> None:
    expected = format_compact_decimal(n, format_type="short", fraction_digits=1, locale=BABEL[loc])
    assert format_compact(n, loc) == expected


@pytest.mark.parametrize("loc", LOCALES)
@pytest.mark.parametrize("n", [0, 999, 12_000, 999_999])
def test_below_a_million_the_number_is_written_in_full(loc: str, n: int) -> None:
    assert format_compact(n, loc) == format_count(n, loc)


def test_a_value_that_rounds_up_to_the_next_unit_carries_over() -> None:
    assert format_compact(999_950_000, "en") == "1B"
    assert format_compact(999_949_999, "en") == "999.9M"
    assert format_compact(999_950_000, "pt-BR") == f"1{NBSP}bi"


@pytest.mark.parametrize("loc", LOCALES)
@pytest.mark.parametrize("amount", MONEY)
def test_money_matches_cldr(loc: str, amount: float) -> None:
    assert format_money(amount, loc) == format_currency(amount, "USD", locale=BABEL[loc])


@pytest.mark.parametrize("loc", LOCALES)
@pytest.mark.parametrize("moment", TIMES)
def test_time_matches_cldr_except_the_narrow_space(loc: str, moment: datetime.time) -> None:
    expected = babel_time(moment, format="short", locale=BABEL[loc]).replace(" ", " ")
    assert format_time(moment, loc) == expected


def test_the_only_deviation_from_cldr_is_a_plain_space_before_am_pm() -> None:
    cldr = babel_time(datetime.time(14, 32), format="short", locale="en")
    assert " " in cldr and " " not in format_time(datetime.time(14, 32), "en")


@pytest.mark.parametrize("loc", LOCALES)
def test_negative_and_zero_never_raise_and_read_as_zero(loc: str) -> None:
    assert format_count(-5, loc) == "0" and format_compact(-5, loc) == "0"
    assert format_money(-1.0, loc) == format_money(0.0, loc)


def test_an_unknown_locale_falls_back_to_english() -> None:
    assert format_count(12_345, "fr") == "12,345"


def test_every_character_has_a_glyph_in_the_display_font() -> None:
    from agent_desk.views.fonts import font
    from agent_desk.views.text import has_glyph

    face = font("regular", 14)
    samples = [format_compact(4_200_000, loc) for loc in LOCALES]
    samples += [format_money(1234.5, loc) for loc in LOCALES]
    samples += [format_time(datetime.time(14, 32), loc) for loc in LOCALES]
    assert all(has_glyph(face, ch) for text in samples for ch in text)


@pytest.mark.parametrize(
    ("loc", "ours"), [("en", "1B"), ("pt-BR", f"1{NBSP}bi"), ("es", f"1000{NBSP}M")]
)
def test_a_value_that_rounds_up_a_unit_differs_from_cldr_on_purpose(loc: str, ours: str) -> None:
    """CLDR prints `1000M` for 999.95 M; here it carries to `1B`. Spanish has no billion unit."""
    cldr = format_compact_decimal(
        999_950_000, format_type="short", fraction_digits=1, locale=BABEL[loc]
    )
    assert cldr.replace(NBSP, "") == "1000" + ("M" if loc != "pt-BR" else "mi")
    assert format_compact(999_950_000, loc) == ours


@pytest.mark.parametrize("loc", LOCALES)
@pytest.mark.parametrize("n", [0, 1, 25, 87, 100])
def test_percent_matches_cldr(loc: str, n: int) -> None:
    assert format_percent(n, loc) == babel_percent(n / 100, locale=BABEL[loc])


@pytest.mark.parametrize(("n", "shown"), [(-5, 0), (101, 100), (250, 100)])
def test_percent_is_clamped_to_0_and_100(n: int, shown: int) -> None:
    assert format_percent(n, "en") == f"{shown}%"


def test_spanish_percent_uses_a_no_break_space() -> None:
    assert format_percent(25, "es") == f"25{NBSP}%"
