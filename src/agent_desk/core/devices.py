"""Device identity: how a selected device is found again wherever it is plugged in.

A device is known by what it says about itself (vendor id, product id, serial number when it has
one) and, only to tell two identical devices apart, by its physical location. Never by a port
path or a registry id: those change when a cable moves. The CH57x pad has no serial, so for one
pad the vendor and product ids are the whole identity, and the location (which follows the port)
is stored only when two identical pads were connected at selection time.

`match` is the rule. It never guesses: when two devices could be the selected one, it answers
`ambiguous` and the driver listens to neither.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Literal, Protocol, runtime_checkable

_ID = re.compile(r"[0-9a-f]{4}:[0-9a-f]{4}")

Role = Literal["pad", "display"]
Status = Literal["selected", "available", "unsupported"]
MatchKind = Literal["found", "missing", "ambiguous"]


@dataclass(frozen=True, slots=True)
class Identity:
    vendor_id: int
    product_id: int
    serial: str | None = None
    location: int | None = None

    @classmethod
    def parse_id(cls, text: str) -> tuple[int, int]:
        """`"1189:8890"` as `(0x1189, 0x8890)`. Lowercase hex only; ValueError otherwise."""
        if not _ID.fullmatch(text):
            raise ValueError(text)
        vendor, product = text.split(":")
        return int(vendor, 16), int(product, 16)

    def id_text(self) -> str:
        return f"{self.vendor_id:04x}:{self.product_id:04x}"

    def same_model(self, other: Identity) -> bool:
        """Same vendor, product and serial: the location is all that could tell them apart."""
        return (self.vendor_id, self.product_id, self.serial) == (
            other.vendor_id,
            other.product_id,
            other.serial,
        )


@dataclass(frozen=True, slots=True)
class DeviceInfo:
    """A device a backend sees now. `device_id` is opaque and valid only while it is attached."""

    device_id: int
    identity: Identity
    name: str | None = None


@dataclass(frozen=True, slots=True)
class Match:
    kind: MatchKind
    identity: Identity | None = None


MISSING = Match("missing")
AMBIGUOUS = Match("ambiguous")


def match(selected: Identity, present: Sequence[Identity]) -> Match:
    """Which present device is the selected one.

    Same vendor and product id first; then the serial when one was stored; one device left is
    the match, wherever it is plugged in. Several left are told apart by the stored location,
    and only one may sit there. Anything else is `ambiguous` (or `missing` when none is left).
    """
    left = [
        p
        for p in present
        if (p.vendor_id, p.product_id) == (selected.vendor_id, selected.product_id)
    ]
    if selected.serial is not None:
        left = [p for p in left if p.serial == selected.serial]
    if not left:
        return MISSING
    if len(left) == 1:
        return Match("found", left[0])
    if selected.location is not None:
        at = [p for p in left if p.location == selected.location]
        if len(at) == 1:
            return Match("found", at[0])
    return AMBIGUOUS


def needs_location(identity: Identity, present: Sequence[Identity]) -> bool:
    """True when another present device has the same model: only its location tells them apart."""
    return any(p != identity and p.same_model(identity) for p in present)


def stored_identity(chosen: Identity, present: Sequence[Identity]) -> Identity:
    """What to write for `chosen`, the write side of `match`.

    The location follows the port, so it is kept only when `match` could not find `chosen`
    among the present devices without it (another device of the same vendor and product that
    the serial does not tell apart). With one pad, the pad is found on any port.
    """
    bare = replace(chosen, location=None)
    if match(bare, present) == Match("found", chosen):
        return bare
    return chosen


@dataclass(frozen=True, slots=True)
class Candidate:
    """A device a driver could use. `note` is a catalog key or None."""

    identity: Identity
    name: str
    driver: str
    role: Role
    status: Status
    note: str | None = None


@runtime_checkable
class DeviceLister(Protocol):
    """A driver that can say which devices it sees, for `agent-desk devices` and setup."""

    name: str

    def candidates(self, selected: Identity | None) -> list[Candidate]: ...


@runtime_checkable
class DeviceSelector(Protocol):
    """A driver that listens to one selected device. None: the only one present, if just one."""

    def select(self, identity: Identity | None) -> None: ...
