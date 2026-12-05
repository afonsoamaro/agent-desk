"""Which Turing screens are plugged in, read-only: listing never opens a port.

A port is ours when its USB ids are the screen's chip (WCH CH552T, 1a86:5722). The 3.5" model
reports the serial `USB35INCHIPSV2`; another serial on the same chip is another screen model this
driver does not speak to. Every unit reports the same serial, so two screens are told apart only
by their location, packed from pyserial's location string into FN-08's integer the way macOS
builds its `LocationID`.

The device path (`/dev/cu...`) is kept only to open the link and never leaves this package: it is
not a field of `Identity` or `Candidate`, and nothing logs it.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from serial.tools import list_ports

from agent_desk.core.devices import Candidate, Identity, Status, match, needs_location

VENDOR_ID = 0x1A86
PRODUCT_ID = 0x5722
SERIAL = "USB35INCHIPSV2"
DRIVER_NAME = "turing"
DEFAULT_NAME = 'Turing 3.5" screen'
EXPERIMENTAL_ON = frozenset({"darwin"})

MAX_LEVELS = 5
_LOCATION = re.compile(
    r"(?P<bus>0|[1-9][0-9]{0,2})-(?P<ports>(?:[1-9]|1[0-5])(?:\.(?:[1-9]|1[0-5]))*)"
    r"(?::[0-9]+\.[0-9]+)?"
)


class PortInfoLike(Protocol):
    """The fields of pyserial's `ListPortInfo` this module reads."""

    @property
    def device(self) -> str: ...
    @property
    def vid(self) -> int | None: ...
    @property
    def pid(self) -> int | None: ...
    @property
    def serial_number(self) -> str | None: ...
    @property
    def location(self) -> str | None: ...
    @property
    def product(self) -> str | None: ...


@dataclass(frozen=True, slots=True)
class Present:
    """A screen on the chip's ids, seen now. `device` is for opening the link only."""

    identity: Identity
    name: str
    device: str = ""


def location_from_pyserial(text: str | None) -> int | None:
    """pyserial's `<bus>-<port>(.<port>)*[:<config>.<interface>]` packed like `LocationID`.

    The bus goes in the top byte and each port level in one nibble from bit 20 down, so `20-2.1`
    is `0x14210000`. Anything else (the Windows form, a port over 15, more than five levels) is
    None: the screen is then told apart by its serial only.
    """
    if text is None:
        return None
    found = _LOCATION.fullmatch(text)
    if found is None:
        return None
    return pack_location(int(found["bus"]), [int(p) for p in found["ports"].split(".")])


def pack_location(bus: int, ports: Sequence[int]) -> int | None:
    """A bus and its port path packed like `LocationID`; None when it does not fit."""
    if not 0 <= bus <= 255 or not 1 <= len(ports) <= MAX_LEVELS:
        return None
    if any(not 1 <= port <= 15 for port in ports):
        return None
    packed = bus << 24
    for level, port in enumerate(ports):
        packed |= port << (20 - 4 * level)
    return packed


def list_present(
    comports: Callable[[], Sequence[PortInfoLike]] = list_ports.comports,
) -> list[Present]:
    """The ports on the screen chip's ids. Ports without ids (Bluetooth, consoles) are skipped."""
    out: list[Present] = []
    for port in comports():
        if (port.vid, port.pid) != (VENDOR_ID, PRODUCT_ID):
            continue
        identity = Identity(
            VENDOR_ID, PRODUCT_ID, port.serial_number, location_from_pyserial(port.location)
        )
        out.append(Present(identity, port.product or DEFAULT_NAME, port.device))
    return out


def supported(present: Present) -> bool:
    return present.identity.serial == SERIAL


def candidates(
    selected: Identity | None, present: Sequence[Present], platform: str
) -> list[Candidate]:
    """What `agent-desk devices` and setup show. Opens nothing.

    Only the 3.5" model can be `available` or `selected`; on a platform where the driver is
    experimental it carries that note, unless another identical screen makes the location the
    more useful thing to say.
    """
    ours = [p.identity for p in present if supported(p)]
    chosen = match(selected, ours).identity if selected is not None else None
    out: list[Candidate] = []
    for screen in present:
        note: str | None = None
        if not supported(screen):
            status: Status = "unsupported"
            note = "devices.note.otherModel"
        else:
            status = "selected" if screen.identity == chosen else "available"
            if status == "available" and needs_location(screen.identity, ours):
                note = "devices.note.ambiguous"
            elif platform in EXPERIMENTAL_ON:
                note = "devices.note.experimentalMac"
        out.append(Candidate(screen.identity, screen.name, DRIVER_NAME, "display", status, note))
    return out
