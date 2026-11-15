"""What the CH57x pad says, as generic inputs: the usage tables and the debounce.

Pure: no IOKit, no clock. The pad sends keyboard usages after the remap and consumer usages with
the factory map. Both are mapped, so an un-remapped pad still works (its keys also reach other
apps, which is why the setup flow explains the remap).
"""

from agent_desk.core.inputs import GenericInput

VENDOR_ID = 0x1189
PRODUCT_ID = 0x8890

KEYBOARD_PAGE = 0x07
CONSUMER_PAGE = 0x0C

_USAGES: dict[tuple[int, int], GenericInput] = {
    # Remapped: F13, F19, F20 for the keys, F16 / F17 / F18 for the knob.
    (KEYBOARD_PAGE, 0x68): "key1",
    (KEYBOARD_PAGE, 0x6E): "key2",
    (KEYBOARD_PAGE, 0x6F): "key3",
    (KEYBOARD_PAGE, 0x6B): "knob_ccw",
    (KEYBOARD_PAGE, 0x6C): "knob_cw",
    (KEYBOARD_PAGE, 0x6D): "knob_press",
    # Factory map: consumer usages, in the same control order. Confirmed on the hardware.
    (CONSUMER_PAGE, 0xB6): "key1",
    (CONSUMER_PAGE, 0xCD): "key2",
    (CONSUMER_PAGE, 0xB5): "key3",
    (CONSUMER_PAGE, 0xEA): "knob_ccw",
    (CONSUMER_PAGE, 0xE9): "knob_cw",
    (CONSUMER_PAGE, 0xE2): "knob_press",
}

DEBOUNCE_WINDOW = 0.030


def to_input(page: int, usage: int, value: int) -> GenericInput | None:
    """The generic input for one HID value, or None for a release or a usage that is not ours.

    The keyboard array also reports zeros and rollover markers; only a press (value 1) counts.
    """
    if value != 1:
        return None
    return _USAGES.get((page, usage))


class Debouncer:
    """Drops an input repeated within the window: the pad sometimes doubles a report."""

    def __init__(self, window: float = DEBOUNCE_WINDOW) -> None:
        self._window = window
        self._last: dict[GenericInput, float] = {}

    def accept(self, input: GenericInput, ts: float) -> bool:
        last = self._last.get(input)
        if last is not None and ts - last < self._window:
            return False
        self._last[input] = ts
        return True
