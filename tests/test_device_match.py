import pytest

from agent_desk.core.devices import (
    AMBIGUOUS,
    MISSING,
    Identity,
    Match,
    match,
    needs_location,
)

PAD = 0x1189, 0x8890
# The location IOKit reported for the real pad on two ports of the same Mac (FN-08 spike).
PORT_A = 0x01100000
PORT_B = 0x00100000
PORT_C = 0x00200000


def pad(location: int | None = None, serial: str | None = None) -> Identity:
    return Identity(*PAD, serial=serial, location=location)


CASES: list[tuple[str, Identity, list[Identity], Match]] = [
    (
        "the same pad on another port still matches",
        pad(),
        [pad(PORT_B)],
        Match("found", pad(PORT_B)),
    ),
    (
        "a stored location does not stop the only pad from matching after the cable moved",
        pad(PORT_A),
        [pad(PORT_B)],
        Match("found", pad(PORT_B)),
    ),
    (
        "two identical pads are told apart by the stored location",
        pad(PORT_A),
        [pad(PORT_B), pad(PORT_A)],
        Match("found", pad(PORT_A)),
    ),
    (
        "two identical pads and a location that moved match nothing",
        pad(PORT_A),
        [pad(PORT_B), pad(PORT_C)],
        AMBIGUOUS,
    ),
    (
        "two identical pads and no stored location match nothing",
        pad(),
        [pad(PORT_A), pad(PORT_B)],
        AMBIGUOUS,
    ),
    (
        "a serial tells two identical models apart without a location",
        pad(serial="B"),
        [pad(PORT_A, "A"), pad(PORT_B, "B")],
        Match("found", pad(PORT_B, "B")),
    ),
    (
        "a stored serial that no device has is missing, not the other device",
        pad(serial="B"),
        [pad(PORT_A, "A")],
        MISSING,
    ),
    (
        "a different product is never a match",
        pad(),
        [Identity(0x1189, 0x8891, location=PORT_A)],
        MISSING,
    ),
    (
        "a different vendor is never a match",
        pad(),
        [Identity(0x1188, 0x8890, location=PORT_A)],
        MISSING,
    ),
    ("no present device is missing", pad(), [], MISSING),
    (
        "a foreign device next to the pad does not make it ambiguous",
        pad(),
        [Identity(0x05AC, 0x1234, location=PORT_A), pad(PORT_B)],
        Match("found", pad(PORT_B)),
    ),
    (
        "two pads at the same stored location are still ambiguous",
        pad(PORT_A),
        [pad(PORT_A), pad(PORT_A)],
        AMBIGUOUS,
    ),
]


@pytest.mark.parametrize(
    ("selected", "present", "expected"),
    [c[1:] for c in CASES],
    ids=[c[0] for c in CASES],
)
def test_matching(selected: Identity, present: list[Identity], expected: Match) -> None:
    assert match(selected, present) == expected


@pytest.mark.parametrize(
    ("text", "parsed"),
    [("1189:8890", (0x1189, 0x8890)), ("0000:ffff", (0, 0xFFFF))],
)
def test_an_id_is_parsed_from_lowercase_hex(text: str, parsed: tuple[int, int]) -> None:
    assert Identity.parse_id(text) == parsed


@pytest.mark.parametrize(
    "text",
    [
        "1189:889",
        "1189:8890\n",
        "1189:889A",
        "1189-8890",
        "",
        "11898890",
        " 1189:8890",
        "0x11:8890",
    ],
)
def test_a_malformed_id_is_refused(text: str) -> None:
    with pytest.raises(ValueError):
        Identity.parse_id(text)


def test_the_id_is_printed_as_it_is_parsed() -> None:
    assert pad(PORT_A, "x").id_text() == "1189:8890"
    assert Identity(0x1, 0xAB).id_text() == "0001:00ab"
    assert Identity.parse_id(Identity(0x1, 0xAB).id_text()) == (0x1, 0xAB)


def test_the_location_is_needed_only_when_an_identical_model_is_present() -> None:
    a, b = pad(PORT_A), pad(PORT_B)
    assert needs_location(a, [a, b])
    assert not needs_location(a, [a])
    assert not needs_location(a, [a, Identity(0x1189, 0x8891, location=PORT_B)])
    assert not needs_location(pad(PORT_A, "A"), [pad(PORT_A, "A"), pad(PORT_B, "B")])
