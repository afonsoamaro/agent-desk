import itertools
from dataclasses import replace

import pytest

from agent_desk.config import Config, dump, parse
from agent_desk.core.devices import Identity
from agent_desk.core.displays import Rotation
from agent_desk.core.inputs import GenericInput
from agent_desk.setup.model import (
    BUTTONS,
    as_rotation,
    bindings_from_choices,
    changes,
    next_rotation,
    rotation_label,
    views_after,
    views_shown,
    with_bindings,
    with_device,
    with_rotation,
    with_views,
)

PAD = Identity(0x1189, 0x8890)
SCREEN = Identity(0x1D6B, 0x0121, serial="USB35INCHIPSV2")
FULL = Config(
    locale="pt-BR",
    devices={"pad": PAD, "display": SCREEN},
    rotation=90,
    bindings={"key1": "key2", "key2": "key1"},
    views_enabled=("approval", "gone"),
    plugins={"usage": {"refresh": 30}},
)


# --- changes ------------------------------------------------------------------------------


def test_the_same_config_has_no_change() -> None:
    assert changes(FULL, FULL) == []
    assert changes(Config(), Config()) == []


@pytest.mark.parametrize(
    ("edit", "expected"),
    [
        ({"devices": {"display": SCREEN}}, ["pad"]),
        ({"devices": {"pad": PAD}}, ["display"]),
        ({"devices": {"pad": replace(PAD, location=1), "display": SCREEN}}, ["pad"]),
        ({"rotation": 0}, ["rotation"]),
        ({"bindings": {}}, ["bindings"]),
        ({"views_enabled": None}, ["views"]),
        ({"devices": {}, "rotation": 180}, ["pad", "display", "rotation"]),
    ],
)
def test_each_field_setup_owns_is_reported(edit: dict[str, object], expected: list[str]) -> None:
    assert changes(FULL, replace(FULL, **edit)) == expected  # type: ignore[arg-type]


def test_fields_setup_does_not_own_are_not_reported() -> None:
    assert changes(FULL, replace(FULL, locale="es", plugins={})) == []


def test_bindings_compare_by_content_not_by_mapping_type() -> None:
    from types import MappingProxyType

    assert changes(FULL, replace(FULL, bindings=MappingProxyType(dict(FULL.bindings)))) == []


# --- devices and rotation -----------------------------------------------------------------


def test_setting_a_device_keeps_the_other_role_and_every_other_field() -> None:
    other = Identity(0x1189, 0x8890, location=0x1100000)
    new = with_device(FULL, "pad", other)
    assert new.devices == {"pad": other, "display": SCREEN}
    assert replace(new, devices=FULL.devices) == FULL


def test_none_removes_the_device() -> None:
    assert with_device(FULL, "display", None).devices == {"pad": PAD}
    assert with_device(Config(), "pad", None) == Config()


def test_an_unchanged_device_returns_the_same_config() -> None:
    assert with_device(FULL, "pad", PAD) is FULL


def test_rotation_is_set_and_an_unchanged_one_returns_the_same_config() -> None:
    assert with_rotation(FULL, 270).rotation == 270
    assert with_rotation(FULL, 90) is FULL


@pytest.mark.parametrize(("value", "expected"), [(0, 0), (90, 90), (180, 180), (270, 270), (45, 0)])
def test_as_rotation(value: int, expected: Rotation) -> None:
    assert as_rotation(value) == expected


def test_next_rotation_wraps_after_270() -> None:
    assert [next_rotation(r) for r in (0, 90, 180, 270)] == [90, 180, 270, 0]


# The size an opened display reports is already turned: a (480, 320) panel at 90 is (320, 480).
@pytest.mark.parametrize(
    ("native", "expected"),
    [
        ((480, 320), ["landscape", "portrait", "landscapeFlipped", "portraitFlipped"]),
        ((320, 480), ["portrait", "landscape", "portraitFlipped", "landscapeFlipped"]),
    ],
)
def test_the_label_follows_what_the_display_reports(
    native: tuple[int, int], expected: list[str]
) -> None:
    def turned(rotation: Rotation) -> tuple[int, int]:
        w, h = native
        return (h, w) if rotation in (90, 270) else (w, h)

    assert [rotation_label(turned(r), r) for r in (0, 90, 180, 270)] == expected


def test_a_square_panel_is_landscape() -> None:
    assert rotation_label((320, 320), 0) == "landscape"
    assert rotation_label((320, 320), 270) == "landscapeFlipped"


# --- bindings -----------------------------------------------------------------------------


def test_the_identity_choice_writes_no_binding() -> None:
    assert bindings_from_choices({b: b for b in BUTTONS}) == {}


def test_swapping_yes_and_no_writes_both_physical_controls() -> None:
    choices: dict[GenericInput, GenericInput] = {
        "key1": "key2",
        "key2": "key1",
        "key3": "key3",
        "knob_press": "knob_press",
    }
    assert bindings_from_choices(choices) == {"key2": "key1", "key1": "key2"}


def test_every_permutation_of_the_buttons_is_accepted_and_valid_for_the_config() -> None:
    for perm in itertools.permutations(BUTTONS):
        choices = dict(zip(BUTTONS, perm, strict=True))
        bindings = bindings_from_choices(choices)
        assert all(physical != role for physical, role in bindings.items())
        config = Config(bindings=bindings)
        acting = config.binding_map()
        for role, physical in choices.items():
            assert acting[physical] == role
        assert parse(dump(config).decode()) == config  # FN-08's own checks accept it


@pytest.mark.parametrize(
    "choices",
    [
        {"key1": "key1", "key2": "key1", "key3": "key3", "knob_press": "knob_press"},
        {"key1": "knob_cw", "key2": "key2", "key3": "key3", "knob_press": "knob_press"},
        {"key1": "key1", "key2": "key2", "key3": "key3"},
        {"key1": "key1", "key2": "key2", "key3": "key3", "knob_cw": "knob_press"},
        {
            "key1": "key1",
            "key2": "key2",
            "key3": "key3",
            "knob_press": "knob_press",
            "knob_cw": "knob_cw",
        },
    ],
)
def test_anything_but_a_permutation_of_the_buttons_is_refused(
    choices: dict[GenericInput, GenericInput],
) -> None:
    with pytest.raises(ValueError):
        bindings_from_choices(choices)


def test_with_bindings_returns_the_same_config_when_nothing_changes() -> None:
    assert with_bindings(FULL, {"key2": "key1", "key1": "key2"}) is FULL
    assert with_bindings(FULL, {}).bindings == {}


# --- views --------------------------------------------------------------------------------

INSTALLED = ["approval", "usage"]


def test_no_list_means_every_view_is_shown() -> None:
    assert views_shown(None, INSTALLED) == {"approval": True, "usage": True}
    assert views_shown(("approval",), INSTALLED) == {"approval": True, "usage": False}


def test_keeping_everything_on_a_first_run_writes_no_list() -> None:
    assert views_after(None, INSTALLED, {}) is None
    assert views_after(None, INSTALLED, {"usage": True}) is None


def test_turning_a_view_off_writes_the_list_without_it() -> None:
    assert views_after(None, INSTALLED, {"usage": False}) == ("approval",)
    assert views_after(("approval", "usage"), INSTALLED, {"usage": False}) == ("approval",)


def test_turning_a_view_on_appends_it() -> None:
    assert views_after(("approval",), INSTALLED, {"usage": True}) == ("approval", "usage")


def test_approval_is_forced_on() -> None:
    assert views_after(None, INSTALLED, {"approval": False, "usage": False}) == ("approval",)
    assert views_after(("usage",), INSTALLED, {}) == ("approval", "usage")
    # Forced on before deciding whether a list is needed at all: still every view, so no list.
    assert views_after(None, INSTALLED, {"approval": False}) is None


def test_a_name_that_is_not_installed_is_kept_where_it_was() -> None:
    current = ("gone", "approval", "usage")
    assert views_after(current, INSTALLED, {}) == current
    assert views_after(current, INSTALLED, {"usage": False}) == ("gone", "approval")
    assert views_after(current, INSTALLED, {"gone": False}) == current  # never asked about it


def test_keeping_every_answer_leaves_the_list_as_it_was() -> None:
    current = ("usage", "approval")
    answers = views_shown(current, INSTALLED)
    assert views_after(current, INSTALLED, answers) == current


def test_with_views_returns_the_same_config_when_nothing_changes() -> None:
    assert with_views(FULL, ("approval", "gone")) is FULL
    assert with_views(FULL, None).views_enabled is None
