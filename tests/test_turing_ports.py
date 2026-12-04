"""Turing screen listing: candidates, statuses, notes, the location parser, hostile strings."""

import dataclasses
import logging
from dataclasses import dataclass

import pytest

from agent_desk.core.devices import Identity
from agent_desk.displays.turing.ports import (
    DEFAULT_NAME,
    PRODUCT_ID,
    SERIAL,
    VENDOR_ID,
    PortInfoLike,
    Present,
    candidates,
    list_present,
    location_from_pyserial,
)
from agent_desk.i18n import t


@dataclass(frozen=True)
class Port:
    device: str = "/dev/cu.usbmodemUSB35INCHIPSV21"
    vid: int | None = VENDOR_ID
    pid: int | None = PRODUCT_ID
    serial_number: str | None = SERIAL
    location: str | None = "20-2.1"
    product: str | None = "USB35INCHIPSV2"


def _present(*ports: Port) -> list[Present]:
    listing: list[PortInfoLike] = list(ports)
    return list_present(lambda: listing)


SCREEN = Identity(VENDOR_ID, PRODUCT_ID, SERIAL)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("20-2.1", 0x14210000),
        ("1-1.2:1.0", 0x01120000),
        ("1-1", 0x01100000),
        ("0-15", 0x00F00000),
        ("255-1.2.3.4.5", 0xFF123450),
    ],
)
def test_the_location_packs_like_location_id(text: str, expected: int) -> None:
    assert location_from_pyserial(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        None,
        "",
        "20-",
        "20-16",
        "20-0",
        "x-1",
        "256-1",
        "020-1",
        "20-1.2\n",
        "20-1.2.3.4.5.6",
        "Port_#0001.Hub_#0002",
        "20-1.2:1",
        "２０-1",
    ],
)
def test_anything_else_has_no_location(text: str | None) -> None:
    assert location_from_pyserial(text) is None


def test_only_the_chip_ids_are_listed() -> None:
    found = _present(
        Port(),
        Port(vid=None, pid=None, serial_number=None, location=None, product=None),
        Port(vid=0x1189, pid=0x8890),
    )
    assert [p.identity for p in found] == [Identity(VENDOR_ID, PRODUCT_ID, SERIAL, 0x14210000)]


def test_the_model_is_available_with_the_macos_note_only_on_macos() -> None:
    (mac,) = candidates(None, _present(Port()), "darwin")
    (linux,) = candidates(None, _present(Port()), "linux")
    assert (mac.status, mac.note, mac.role, mac.driver) == (
        "available",
        "devices.note.experimentalMac",
        "display",
        "turing",
    )
    assert (linux.status, linux.note) == ("available", None)


def test_the_selected_screen_is_marked_selected() -> None:
    (one,) = candidates(SCREEN, _present(Port()), "linux")
    (mac,) = candidates(SCREEN, _present(Port()), "darwin")
    assert one.status == "selected"
    assert (mac.status, mac.note) == ("selected", "devices.note.experimentalMac")


def test_another_serial_on_the_chip_is_another_model() -> None:
    (other,) = candidates(None, _present(Port(serial_number="USB5INCH")), "darwin")
    assert (other.status, other.note) == ("unsupported", "devices.note.otherModel")


def test_another_model_is_never_selected() -> None:
    other = Identity(VENDOR_ID, PRODUCT_ID, "USB5INCH")
    (shown,) = candidates(other, _present(Port(serial_number="USB5INCH")), "linux")
    assert shown.status == "unsupported"


def test_two_identical_screens_are_told_apart_by_location() -> None:
    present = _present(Port(location="20-1"), Port(location="20-2"))
    plain = candidates(SCREEN, present, "darwin")
    assert [c.status for c in plain] == ["available", "available"]
    assert {c.note for c in plain} == {"devices.note.ambiguous"}
    at_two = dataclasses.replace(SCREEN, location=0x14200000)
    chosen = candidates(at_two, present, "darwin")
    assert [c.status for c in chosen] == ["available", "selected"]
    assert chosen[0].note == "devices.note.ambiguous"


def test_no_candidate_field_holds_the_device_path() -> None:
    path = "/dev/cu.usbmodemSECRETPATH"
    for candidate in candidates(None, _present(Port(device=path)), "darwin"):
        assert "SECRETPATH" not in repr(candidate)
    assert _present(Port(device=path))[0].device == path  # kept only to open the link


def test_a_screen_without_a_product_gets_the_default_name() -> None:
    (one,) = candidates(None, _present(Port(product=None)), "linux")
    assert one.name == DEFAULT_NAME


@pytest.mark.parametrize(
    "hostile",
    ["\x1b[31mred\x07", "‮evil‬", "\x00nul", "A" * 10_000, "line\nbreak"],
)
def test_hostile_strings_never_break_the_listing_or_reach_a_log(
    hostile: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    present = _present(Port(serial_number=hostile, product=hostile, location=hostile))
    (shown,) = candidates(None, present, "darwin")
    assert (shown.status, shown.identity.location) == ("unsupported", None)
    assert caplog.text == ""


@pytest.mark.parametrize("loc", ["en", "pt-BR", "es"])
def test_the_new_notes_and_messages_exist_in_every_locale(loc: str) -> None:
    for key in (
        "devices.note.experimentalMac",
        "devices.note.otherModel",
        "turing.experimentalMac",
        "turing.libusbMissing",
    ):
        assert t(key, loc) != key
        if loc != "en":
            assert t(key, loc) != t(key, "en")  # its own text, not the English fallback
