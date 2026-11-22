"""The quota reading: freshness, reset expiry, rounding, and the validator for providers."""

import math

import pytest

from agent_desk.core.quota import (
    FUTURE_SLACK,
    MAX_RESETS_AT,
    QuotaReading,
    Window,
    check_quota,
    percents,
)

NOW = 1_800_000_000.0
STALE = 900.0
LATER = NOW + 3600


def reading(session: float | None = 25.0, week: float | None = 87.0, **kw: float) -> QuotaReading:
    as_of = kw.get("as_of", NOW)
    return QuotaReading(
        None if session is None else Window(session, LATER),
        None if week is None else Window(week, LATER),
        as_of,
    )


# --- percents --------------------------------------------------------------------------------


def test_no_reading_is_no_data() -> None:
    assert percents(None, NOW, STALE) == (None, None)


def test_a_fresh_reading_shows_both_windows() -> None:
    assert percents(reading(), NOW + 10, STALE) == (25, 87)


def test_a_reading_exactly_at_the_limit_is_still_current() -> None:
    assert percents(reading(), NOW + STALE, STALE) == (25, 87)


def test_a_reading_just_past_the_limit_is_no_data() -> None:
    assert percents(reading(), NOW + STALE + 0.001, STALE) == (None, None)


def test_a_reading_dated_in_the_future_is_no_data() -> None:
    assert percents(reading(as_of=NOW + FUTURE_SLACK + 1), NOW, STALE) == (None, None)
    assert percents(reading(as_of=NOW + FUTURE_SLACK), NOW, STALE) == (25, 87)


def test_a_window_past_its_reset_is_no_data_and_the_other_stays() -> None:
    value = QuotaReading(Window(40.0, NOW + 5), Window(70.0, LATER), NOW)
    assert percents(value, NOW + 4, STALE) == (40, 70)
    assert percents(value, NOW + 5, STALE) == (None, 70)
    assert percents(value, NOW + 6, STALE) == (None, 70)


def test_a_window_without_a_reset_time_never_expires_by_itself() -> None:
    value = QuotaReading(Window(40.0, None), None, NOW)
    assert percents(value, NOW + 100, STALE) == (40, None)


@pytest.mark.parametrize(
    ("used", "shown"), [(0.0, 0), (100.0, 100), (99.99, 99), (0.5, 0), (59.9, 59), (75.0, 75)]
)
def test_percentages_are_rounded_down(used: float, shown: int) -> None:
    assert percents(reading(used, used), NOW, STALE) == (shown, shown)


# --- check_quota -----------------------------------------------------------------------------


def test_a_valid_reading_is_kept() -> None:
    value = reading()
    assert check_quota(value, NOW) == value


def test_windows_may_be_missing() -> None:
    value = reading(None, None)
    assert check_quota(value, NOW) == value


def test_integers_are_accepted_and_made_floats() -> None:
    checked = check_quota(QuotaReading(Window(25, 1_900_000_000), None, 1_800_000_000), NOW)
    assert checked == QuotaReading(Window(25.0, 1_900_000_000.0), None, 1_800_000_000.0)
    assert checked is not None and isinstance(checked.as_of, float)


@pytest.mark.parametrize(
    "used", [True, False, math.nan, math.inf, -math.inf, -0.1, 100.01, "25", None, [25]]
)
def test_a_bad_used_value_refuses_the_reading(used: object) -> None:
    value = QuotaReading(Window(used, LATER), Window(10.0, LATER), NOW)  # type: ignore[arg-type]
    assert check_quota(value, NOW) is None


@pytest.mark.parametrize("resets", [True, math.nan, math.inf, -1, MAX_RESETS_AT + 1, "1"])
def test_a_bad_reset_time_refuses_the_reading(resets: object) -> None:
    value = QuotaReading(Window(10.0, resets), None, NOW)  # type: ignore[arg-type]
    assert check_quota(value, NOW) is None


@pytest.mark.parametrize("as_of", [True, math.nan, math.inf, -1.0, "now", None])
def test_a_bad_time_refuses_the_reading(as_of: object) -> None:
    value = QuotaReading(Window(10.0, LATER), None, as_of)  # type: ignore[arg-type]
    assert check_quota(value, NOW) is None


def test_a_reading_dated_beyond_the_slack_is_refused() -> None:
    assert check_quota(reading(as_of=NOW + FUTURE_SLACK + 1), NOW) is None
    assert check_quota(reading(as_of=NOW + FUTURE_SLACK), NOW) is not None


@pytest.mark.parametrize("value", [None, 25, (25, 87), {"session": 25}, Window(25.0, LATER)])
def test_anything_but_a_reading_is_refused(value: object) -> None:
    assert check_quota(value, NOW) is None


def test_a_window_of_the_wrong_type_is_refused() -> None:
    value = QuotaReading({"used": 25.0}, None, NOW)  # type: ignore[arg-type]
    assert check_quota(value, NOW) is None


def test_the_validator_uses_the_wall_clock_by_default() -> None:
    import time

    assert check_quota(reading(as_of=time.time())) is not None
    assert check_quota(reading(as_of=time.time() + 3600)) is None
