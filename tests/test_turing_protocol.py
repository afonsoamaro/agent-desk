"""The Turing wire format against golden bytes computed from the MIT source's encoding."""

import random

import pytest
from PIL import Image

from agent_desk.displays.turing.protocol import (
    DISPLAY_BITMAP,
    HELLO,
    OPCODES,
    SET_BRIGHTNESS,
    bitmap_header,
    brightness,
    command,
    hello,
    packet_chunks,
    rgb565,
    row_chunks,
)
from tests.turing_helpers import decode_stream


def test_hello_is_six_0x45() -> None:
    assert hello() == bytes.fromhex("45 45 45 45 45 45")


@pytest.mark.parametrize(
    ("box", "expected"),
    [
        ((0, 0, 320, 480), "00 00 04 fd df c5"),
        ((0, 200, 320, 240), "00 0c 84 fc ef c5"),
        ((7, 9, 40, 26), "01 c0 90 9c 19 c5"),
    ],
)
def test_bitmap_headers_match_the_golden_bytes(
    box: tuple[int, int, int, int], expected: str
) -> None:
    assert bitmap_header(box) == bytes.fromhex(expected)


@pytest.mark.parametrize(
    ("level", "expected"),
    [(1.0, "00 00 00 00 00 6e"), (0.88, "07 c0 00 00 00 6e"), (0.0, "3f c0 00 00 00 6e")],
)
def test_brightness_matches_the_golden_bytes(level: float, expected: str) -> None:
    assert brightness(level) == bytes.fromhex(expected)


def test_every_field_uses_all_ten_bits() -> None:
    assert command(1023, 0, 0, 0, HELLO) == bytes.fromhex("ff c0 00 00 00 45")
    assert command(0, 1023, 0, 0, HELLO) == bytes.fromhex("00 3f f0 00 00 45")
    assert command(0, 0, 1023, 0, HELLO) == bytes.fromhex("00 00 0f fc 00 45")
    assert command(0, 0, 0, 1023, HELLO) == bytes.fromhex("00 00 00 03 ff 45")


def test_only_three_opcodes_exist() -> None:
    assert frozenset({0x45, 0x6E, 0xC5}) == OPCODES
    assert (HELLO, SET_BRIGHTNESS, DISPLAY_BITMAP) == (0x45, 0x6E, 0xC5)


@pytest.mark.parametrize("opcode", sorted(OPCODES))
def test_the_allowed_opcodes_build(opcode: int) -> None:
    assert command(0, 0, 0, 0, opcode)[-1] == opcode


@pytest.mark.parametrize("opcode", [0x00, 0x11, 0x79, 0xC6, 0xFF])
def test_any_other_opcode_is_refused(opcode: int) -> None:
    with pytest.raises(ValueError):
        command(0, 0, 0, 0, opcode)


@pytest.mark.parametrize("fields", [(-1, 0, 0, 0), (0, 1024, 0, 0), (0, 0, 2000, 0), (0, 0, 0, -5)])
def test_a_field_out_of_range_is_refused(fields: tuple[int, int, int, int]) -> None:
    with pytest.raises(ValueError):
        command(*fields, DISPLAY_BITMAP)


def test_fields_at_the_edges_pass() -> None:
    assert len(command(0, 0, 1023, 1023, DISPLAY_BITMAP)) == 6


@pytest.mark.parametrize(
    "box",
    [(0, 0, 0, 10), (5, 5, 5, 6), (10, 0, 9, 1), (0, 0, 321, 480), (0, 0, 320, 481), (-1, 0, 1, 1)],
)
def test_an_empty_or_outside_window_is_refused(box: tuple[int, int, int, int]) -> None:
    with pytest.raises(ValueError):
        bitmap_header(box)


@pytest.mark.parametrize("level", [-0.01, 1.01])
def test_brightness_out_of_range_is_refused(level: float) -> None:
    with pytest.raises(ValueError):
        brightness(level)


@pytest.mark.parametrize(
    ("color", "expected"),
    [
        ((255, 0, 0), "00 f8"),
        ((0, 255, 0), "e0 07"),
        ((0, 0, 255), "1f 00"),
        ((255, 255, 255), "ff ff"),
        ((8, 4, 8), "21 08"),
        ((7, 3, 7), "00 00"),
    ],
)
def test_pixels_are_rgb565_little_endian_by_truncation(
    color: tuple[int, int, int], expected: str
) -> None:
    assert rgb565(Image.new("RGB", (1, 1), color)) == bytes.fromhex(expected)


def test_pixels_come_out_row_major() -> None:
    image = Image.new("RGB", (2, 2))
    image.putpixel((0, 0), (255, 0, 0))
    image.putpixel((1, 0), (0, 255, 0))
    image.putpixel((0, 1), (0, 0, 255))
    image.putpixel((1, 1), (255, 255, 255))
    assert rgb565(image) == bytes.fromhex("00 f8 e0 07 1f 00 ff ff")


@pytest.mark.parametrize("chunk", [2560, 16384])
@pytest.mark.parametrize("width", [1, 33, 320, 480])
def test_chunks_are_whole_rows_and_join_back(chunk: int, width: int) -> None:
    row = width * 2
    payload = bytes(range(256)) * (row * 40 // 256 + 1)
    payload = payload[: row * 40]
    chunks = row_chunks(payload, row, chunk)
    assert b"".join(chunks) == payload
    for piece in chunks:
        assert len(piece) % row == 0
        assert len(piece) <= max(chunk, row)


def test_a_row_larger_than_the_chunk_goes_alone() -> None:
    payload = bytes(3000 * 3)
    assert [len(c) for c in row_chunks(payload, 3000, 2560)] == [3000, 3000, 3000]


def test_a_payload_that_is_not_whole_rows_is_refused() -> None:
    with pytest.raises(ValueError):
        row_chunks(bytes(641), 640, 2560)


def test_headers_round_trip_through_the_decoder() -> None:
    rng = random.Random(14)
    for _ in range(200):
        left, right = sorted(rng.sample(range(321), 2))
        top, bottom = sorted(rng.sample(range(481), 2))
        box = (left, top, right, bottom)
        pixels = bytes((right - left) * (bottom - top) * 2)
        ((opcode, decoded, payload),) = decode_stream(bitmap_header(box) + pixels)
        assert (opcode, decoded, len(payload)) == (DISPLAY_BITMAP, box, len(pixels))


def test_usb_chunks_are_whole_packets_and_only_the_last_is_short() -> None:
    payload = bytes(range(256)) * 80
    chunks = packet_chunks(payload[:19800], 16384, 64)
    assert [len(c) for c in chunks] == [16384, 3416]
    assert b"".join(chunks) == payload[:19800]


@pytest.mark.parametrize("chunk", [0, 63, 100, 16383])
def test_a_usb_chunk_that_is_not_whole_packets_is_refused(chunk: int) -> None:
    with pytest.raises(ValueError):
        packet_chunks(bytes(1000), chunk, 64)
