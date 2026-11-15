"""The two maps agent-desk writes to the pad, and what the pad then sends.

Pure: no tool, no USB. The YAML layout comes from the example mapping that ships with
`ch57x-keyboard-tool` 1.7.0 (one layer, a 1x3 board with one knob) and was validated and uploaded
on the pad. F14 and F15 are never used: macOS turns them into display brightness.
"""

import re
from dataclasses import dataclass
from typing import Literal

from agent_desk.core.inputs import GenericInput
from agent_desk.inputs.ch57x.usages import CONSUMER_PAGE, KEYBOARD_PAGE

type MapName = Literal["agent-desk", "factory"]
type MapKind = Literal["agent-desk", "factory", "unknown"]

_TOKEN = re.compile(r"[a-z0-9]{1,16}")

# Filled only after every token passed _TOKEN, so nothing can add a key or a line.
_TEMPLATE = """\
orientation: normal
rows: 1
columns: 3
knobs: 1
layers:
  - buttons:
      - ["{key1}", "{key2}", "{key3}"]
    knobs:
      - ccw: "{ccw}"
        press: "{press}"
        cw: "{cw}"
"""

# The HID usage the pad sends for each key name these maps use.
_USAGE_OF: dict[str, tuple[int, int]] = {
    "f13": (KEYBOARD_PAGE, 0x68),
    "f16": (KEYBOARD_PAGE, 0x6B),
    "f17": (KEYBOARD_PAGE, 0x6C),
    "f18": (KEYBOARD_PAGE, 0x6D),
    "f19": (KEYBOARD_PAGE, 0x6E),
    "f20": (KEYBOARD_PAGE, 0x6F),
    "prev": (CONSUMER_PAGE, 0xB6),
    "play": (CONSUMER_PAGE, 0xCD),
    "next": (CONSUMER_PAGE, 0xB5),
    "volumedown": (CONSUMER_PAGE, 0xEA),
    "volumeup": (CONSUMER_PAGE, 0xE9),
    "mute": (CONSUMER_PAGE, 0xE2),
}


@dataclass(frozen=True, slots=True)
class PadMap:
    name: MapName
    keys: tuple[str, str, str]
    knob_ccw: str
    knob_press: str
    knob_cw: str

    def tokens(self) -> tuple[str, ...]:
        return (*self.keys, self.knob_ccw, self.knob_press, self.knob_cw)

    def controls(self) -> tuple[tuple[GenericInput, str], ...]:
        """Each control with the key name it gets, in the order the verification asks for them."""
        k1, k2, k3 = self.keys
        return (
            ("key1", k1),
            ("key2", k2),
            ("key3", k3),
            ("knob_ccw", self.knob_ccw),
            ("knob_cw", self.knob_cw),
            ("knob_press", self.knob_press),
        )

    def expected(self) -> tuple[tuple[GenericInput, int, int], ...]:
        """What the pad sends with this map: (control, page, usage), key1 to knob_press."""
        return tuple((control, *_USAGE_OF[token]) for control, token in self.controls())


AGENT_DESK = PadMap("agent-desk", ("f13", "f19", "f20"), "f16", "f18", "f17")
FACTORY = PadMap("factory", ("prev", "play", "next"), "volumedown", "mute", "volumeup")

_MAPS: dict[str, PadMap] = {AGENT_DESK.name: AGENT_DESK, FACTORY.name: FACTORY}


def by_name(name: str) -> PadMap:
    try:
        return _MAPS[name]
    except KeyError:
        raise ValueError(f"unknown pad map: {name!r}") from None


def render_yaml(pad_map: PadMap) -> str:
    """The map as `ch57x-keyboard-tool` reads it. Refuses any token that is not a plain key name."""
    for token in pad_map.tokens():
        if not _TOKEN.fullmatch(token):
            raise ValueError(f"not a plain key name: {token!r}")
    k1, k2, k3 = pad_map.keys
    return _TEMPLATE.format(
        key1=k1,
        key2=k2,
        key3=k3,
        ccw=pad_map.knob_ccw,
        press=pad_map.knob_press,
        cw=pad_map.knob_cw,
    )


def kind_of(page: int, usage: int) -> MapKind:
    """Which of the two maps one press comes from, or "unknown" for any other key."""
    for pad_map in (AGENT_DESK, FACTORY):
        if any((p, u) == (page, usage) for _, p, u in pad_map.expected()):
            return pad_map.name
    return "unknown"
