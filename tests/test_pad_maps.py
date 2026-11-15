import shutil
import subprocess
from importlib.resources import files

import pytest

from agent_desk.inputs.ch57x.maps import (
    AGENT_DESK,
    FACTORY,
    PadMap,
    by_name,
    kind_of,
    render_yaml,
)
from agent_desk.inputs.ch57x.usages import CONSUMER_PAGE, KEYBOARD_PAGE, to_input

MAPS = [AGENT_DESK, FACTORY]


def _shipped(name: str) -> str:
    return (
        files("agent_desk.inputs.ch57x")
        .joinpath("keymaps", f"{name}.yaml")
        .read_text(encoding="utf-8")
    )


@pytest.mark.parametrize("pad_map", MAPS, ids=lambda m: m.name)
def test_the_shipped_file_is_exactly_the_rendered_map(pad_map: PadMap) -> None:
    assert _shipped(pad_map.name) == render_yaml(pad_map)


def test_the_agent_desk_map_is_the_keys_the_driver_reads() -> None:
    assert render_yaml(AGENT_DESK) == (
        "orientation: normal\n"
        "rows: 1\n"
        "columns: 3\n"
        "knobs: 1\n"
        "layers:\n"
        "  - buttons:\n"
        '      - ["f13", "f19", "f20"]\n'
        "    knobs:\n"
        '      - ccw: "f16"\n'
        '        press: "f18"\n'
        '        cw: "f17"\n'
    )


def test_the_factory_map_is_the_media_keys() -> None:
    text = render_yaml(FACTORY)
    assert '["prev", "play", "next"]' in text
    assert 'ccw: "volumedown"' in text and 'press: "mute"' in text and 'cw: "volumeup"' in text


def test_the_agent_desk_map_never_uses_f14_or_f15() -> None:
    # macOS turns F14 and F15 into display brightness, so a press would dim the screen.
    assert not {"f14", "f15"} & set(AGENT_DESK.tokens())
    assert "f14" not in render_yaml(AGENT_DESK) and "f15" not in render_yaml(AGENT_DESK)


@pytest.mark.parametrize(
    "token",
    ["f13\n", "f13\nlayers: []", "f1:3", "f 13", "a" * 17, "", "F13", 'f13"', "f13,f14"],
)
def test_a_token_that_is_not_a_plain_key_name_is_refused(token: str) -> None:
    bad = PadMap("agent-desk", (token, "f19", "f20"), "f16", "f18", "f17")
    with pytest.raises(ValueError, match="not a plain key name"):
        render_yaml(bad)


@pytest.mark.parametrize("field", ["knob_ccw", "knob_press", "knob_cw"])
def test_a_bad_knob_token_is_refused_too(field: str) -> None:
    values = {"knob_ccw": "f16", "knob_press": "f18", "knob_cw": "f17", field: "f16\n"}
    bad = PadMap("agent-desk", ("f13", "f19", "f20"), **values)
    with pytest.raises(ValueError):
        render_yaml(bad)


def test_a_sixteen_character_token_is_still_a_key_name() -> None:
    ok = PadMap("agent-desk", ("a" * 16, "f19", "f20"), "f16", "f18", "f17")
    assert "a" * 16 in render_yaml(ok)


@pytest.mark.parametrize("pad_map", MAPS, ids=lambda m: m.name)
def test_what_each_map_sends_is_what_the_driver_maps_to_the_same_control(pad_map: PadMap) -> None:
    rows = pad_map.expected()
    assert [control for control, _, _ in rows] == [
        "key1",
        "key2",
        "key3",
        "knob_ccw",
        "knob_cw",
        "knob_press",
    ]
    for control, page, usage in rows:
        assert to_input(page, usage, 1) == control


def test_each_map_sends_on_its_own_page() -> None:
    assert {page for _, page, _ in AGENT_DESK.expected()} == {KEYBOARD_PAGE}
    assert {page for _, page, _ in FACTORY.expected()} == {CONSUMER_PAGE}


@pytest.mark.parametrize("pad_map", MAPS, ids=lambda m: m.name)
def test_every_press_of_a_map_is_classified_as_that_map(pad_map: PadMap) -> None:
    for _, page, usage in pad_map.expected():
        assert kind_of(page, usage) == pad_map.name


@pytest.mark.parametrize(
    ("page", "usage"),
    [(KEYBOARD_PAGE, 0x69), (KEYBOARD_PAGE, 0x04), (CONSUMER_PAGE, 0xB7), (0x01, 0x68)],
)
def test_any_other_press_is_unknown(page: int, usage: int) -> None:
    assert kind_of(page, usage) == "unknown"


def test_by_name_finds_both_maps_and_refuses_another() -> None:
    assert by_name("agent-desk") is AGENT_DESK
    assert by_name("factory") is FACTORY
    with pytest.raises(ValueError, match="unknown pad map"):
        by_name("custom")


_TOOL = shutil.which("ch57x-keyboard-tool")


@pytest.mark.skipif(_TOOL is None, reason="ch57x-keyboard-tool is not installed")
class TestTheRealToolAcceptsTheShippedMaps:
    # Only `validate`, which never opens the USB device. `upload` is never run by a test.
    @pytest.mark.parametrize("pad_map", MAPS, ids=lambda m: m.name)
    def test_validate_accepts_it(self, pad_map: PadMap) -> None:
        assert _TOOL is not None
        result = subprocess.run(
            [_TOOL, "validate"],
            input=_shipped(pad_map.name).encode(),
            capture_output=True,
            timeout=10,
            check=False,
        )
        assert result.returncode == 0, result.stderr.decode(errors="replace")
