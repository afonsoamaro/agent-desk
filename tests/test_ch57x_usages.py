import pytest

from agent_desk.core.inputs import GenericInput
from agent_desk.inputs.ch57x.usages import CONSUMER_PAGE, KEYBOARD_PAGE, Debouncer, to_input

REMAPPED = [
    (0x68, "key1"),
    (0x6E, "key2"),
    (0x6F, "key3"),
    (0x6B, "knob_ccw"),
    (0x6C, "knob_cw"),
    (0x6D, "knob_press"),
]
FACTORY = [
    (0xB6, "key1"),
    (0xCD, "key2"),
    (0xB5, "key3"),
    (0xEA, "knob_ccw"),
    (0xE9, "knob_cw"),
    (0xE2, "knob_press"),
]


@pytest.mark.parametrize(("usage", "expected"), REMAPPED)
def test_the_remapped_keyboard_usages_map_to_their_controls(usage: int, expected: str) -> None:
    assert to_input(KEYBOARD_PAGE, usage, 1) == expected


@pytest.mark.parametrize(("usage", "expected"), FACTORY)
def test_the_factory_consumer_usages_map_to_their_controls(usage: int, expected: str) -> None:
    assert to_input(CONSUMER_PAGE, usage, 1) == expected


def test_every_control_is_reachable_from_both_maps() -> None:
    assert {i for _, i in REMAPPED} == {i for _, i in FACTORY}
    assert len({i for _, i in REMAPPED}) == 6


@pytest.mark.parametrize("usage", [u for u, _ in REMAPPED])
def test_a_release_is_not_an_input(usage: int) -> None:
    assert to_input(KEYBOARD_PAGE, usage, 0) is None


@pytest.mark.parametrize(
    ("page", "usage"),
    [
        (KEYBOARD_PAGE, 0x00),  # the keyboard array's empty slot
        (KEYBOARD_PAGE, 0x01),  # rollover marker
        (KEYBOARD_PAGE, 0x69),  # F14: brightness on macOS, never ours
        (KEYBOARD_PAGE, 0x6A),  # F15
        (CONSUMER_PAGE, 0xB7),
        (0x01, 0x68),  # right usage, wrong page
        (0xFF00, 0xB6),
    ],
)
def test_a_usage_that_is_not_ours_is_ignored(page: int, usage: int) -> None:
    assert to_input(page, usage, 1) is None


def test_the_same_usage_on_the_wrong_page_does_not_cross_over() -> None:
    assert to_input(KEYBOARD_PAGE, 0xB6, 1) is None
    assert to_input(CONSUMER_PAGE, 0x68, 1) is None


@pytest.mark.parametrize("value", [2, 255, -1])
def test_only_a_press_counts(value: int) -> None:
    assert to_input(KEYBOARD_PAGE, 0x68, value) is None


def test_a_doubled_report_within_the_window_is_dropped() -> None:
    d = Debouncer()
    assert d.accept("key1", 10.000)
    assert not d.accept("key1", 10.029)


def test_a_repeat_after_the_window_is_kept() -> None:
    d = Debouncer()
    assert d.accept("key1", 10.000)
    assert d.accept("key1", 10.031)


def test_the_window_is_measured_from_the_last_accepted_input() -> None:
    d = Debouncer()
    assert d.accept("key1", 10.000)
    assert not d.accept("key1", 10.020)
    assert d.accept("key1", 10.031)  # 31 ms after the accepted one, not after the dropped one


def test_different_inputs_at_the_same_instant_are_all_kept() -> None:
    d = Debouncer()
    inputs: list[GenericInput] = ["key1", "key2", "key3", "knob_cw", "knob_ccw", "knob_press"]
    assert all(d.accept(i, 5.0) for i in inputs)


def test_a_fast_knob_is_not_swallowed_by_the_window_of_another_input() -> None:
    d = Debouncer()
    assert d.accept("knob_cw", 1.000)
    assert d.accept("knob_ccw", 1.005)
    assert not d.accept("knob_cw", 1.010)
