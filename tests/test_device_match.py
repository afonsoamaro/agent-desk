import random

import pytest

from agent_desk.core.devices import (
    AMBIGUOUS,
    MISSING,
    Identity,
    Match,
    match,
    needs_location,
    stored_identity,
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


def test_one_pad_is_stored_without_its_location() -> None:
    assert stored_identity(pad(PORT_A), [pad(PORT_A)]) == pad()


def test_two_identical_pads_keep_the_location_of_the_chosen_one() -> None:
    present = [pad(PORT_A), pad(PORT_B)]
    assert stored_identity(pad(PORT_B), present) == pad(PORT_B)
    assert stored_identity(pad(PORT_A), present) == pad(PORT_A)


def test_a_foreign_device_does_not_make_the_location_needed() -> None:
    present = [pad(PORT_A), Identity(0x05AC, 0x1234, location=PORT_B)]
    assert stored_identity(pad(PORT_A), present) == pad()


def test_a_serial_that_tells_them_apart_replaces_the_location() -> None:
    present = [pad(PORT_A, "A"), pad(PORT_B, "B")]
    assert stored_identity(pad(PORT_B, "B"), present) == pad(serial="B")


def test_a_pad_without_serial_next_to_one_with_a_serial_keeps_its_location() -> None:
    # Without the location, `match` would see two pads and no serial to choose by.
    present = [pad(PORT_A), pad(PORT_B, "B")]
    assert stored_identity(pad(PORT_A), present) == pad(PORT_A)


def _generated(rng: random.Random) -> list[Identity]:
    """Up to five devices, each on its own port, mostly the same model, some with a serial."""
    ports = rng.sample(range(1, 9), rng.randint(1, 5))
    out: list[Identity] = []
    for port in ports:
        product = rng.choice([0x8890, 0x8890, 0x8890, 0x8891])
        serial = rng.choice([None, None, "A", "B"])
        out.append(Identity(0x1189, product, serial=serial, location=port << 20))
    return out


def test_what_is_stored_is_always_found_again_among_the_same_devices() -> None:
    rng = random.Random(10)
    checked = kept = 0
    for _ in range(2000):
        present = _generated(rng)
        rng.shuffle(present)
        for chosen in present:
            stored = stored_identity(chosen, present)
            assert match(stored, present) == Match("found", chosen), (chosen, present)
            assert stored.location in (None, chosen.location)
            checked += 1
            kept += stored.location is not None
    assert checked > 1000 and kept > 100  # both branches were exercised


def test_the_location_is_dropped_whenever_it_is_not_needed() -> None:
    rng = random.Random(11)
    for _ in range(2000):
        present = _generated(rng)
        for chosen in present:
            stored = stored_identity(chosen, present)
            if stored.location is not None:
                bare = Identity(chosen.vendor_id, chosen.product_id, chosen.serial)
                assert match(bare, present) != Match("found", chosen)
