"""Rotation in software: sizes, golden bytes of rotated frames, and the box mapping."""

import random

import pytest
from PIL import Image

from agent_desk.core.displays import Rotation
from agent_desk.displays.turing.geometry import frame_size, native_box, to_native, turn
from agent_desk.displays.turing.protocol import NATIVE_SIZE, rgb565
from agent_desk.setup.model import rotation_label

ROTATIONS: tuple[Rotation, ...] = (0, 90, 180, 270)


@pytest.mark.parametrize(
    ("rotation", "size", "label"),
    [
        (0, (480, 320), "landscape"),
        (90, (320, 480), "portrait"),
        (180, (480, 320), "landscapeFlipped"),
        (270, (320, 480), "portraitFlipped"),
    ],
)
def test_each_rotation_renders_at_its_size_and_label(
    rotation: Rotation, size: tuple[int, int], label: str
) -> None:
    assert frame_size(rotation) == size
    assert rotation_label(frame_size(rotation), rotation) == label


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_the_native_frame_is_always_the_panel(rotation: Rotation) -> None:
    assert to_native(Image.new("RGB", frame_size(rotation)), rotation).size == NATIVE_SIZE


def test_a_frame_of_the_wrong_size_is_refused() -> None:
    with pytest.raises(ValueError):
        to_native(Image.new("RGB", (320, 480)), 0)


def _two_pixels() -> Image.Image:
    image = Image.new("RGB", (2, 1))
    image.putpixel((0, 0), (255, 0, 0))
    image.putpixel((1, 0), (0, 0, 255))
    return image


@pytest.mark.parametrize(
    ("rotation", "size", "expected"),
    [
        (0, (1, 2), "00 f8 1f 00"),
        (90, (2, 1), "00 f8 1f 00"),
        (180, (1, 2), "1f 00 00 f8"),
        (270, (2, 1), "1f 00 00 f8"),
    ],
)
def test_a_two_pixel_frame_turns_to_the_golden_bytes(
    rotation: Rotation, size: tuple[int, int], expected: str
) -> None:
    transpose = {
        0: Image.Transpose.ROTATE_270,
        90: None,
        180: Image.Transpose.ROTATE_90,
        270: Image.Transpose.ROTATE_180,
    }[rotation]
    assert turn(rotation) == {0: 90, 90: 0, 180: 270, 270: 180}[rotation]
    # to_native insists on the panel size, so check the same turn on the tiny frame directly
    tiny = _two_pixels() if transpose is None else _two_pixels().transpose(transpose)
    assert tiny.size == size
    assert rgb565(tiny) == bytes.fromhex(expected)


@pytest.mark.parametrize(
    ("rotation", "where"),
    [(0, (319, 0)), (90, (0, 0)), (180, (0, 479)), (270, (319, 479))],
)
def test_the_frame_top_left_lands_on_the_right_native_pixel(
    rotation: Rotation, where: tuple[int, int]
) -> None:
    frame = Image.new("RGB", frame_size(rotation))
    frame.putpixel((0, 0), (255, 0, 0))
    native = to_native(frame, rotation)
    assert native.getpixel(where) == (255, 0, 0)
    assert native.getbbox() == (where[0], where[1], where[0] + 1, where[1] + 1)


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_cropping_the_native_frame_at_the_mapped_box_equals_turning_the_crop(
    rotation: Rotation,
) -> None:
    rng = random.Random(rotation)
    width, height = frame_size(rotation)
    frame = Image.frombytes("RGB", (width, height), rng.randbytes(width * height * 3))
    native = to_native(frame, rotation)
    for _ in range(200):
        left, right = sorted(rng.sample(range(width + 1), 2))
        top, bottom = sorted(rng.sample(range(height + 1), 2))
        box = (left, top, right, bottom)
        mapped = native_box(box, (width, height), rotation)
        expected = frame.crop(box)
        transpose = {
            90: Image.Transpose.ROTATE_270,
            180: Image.Transpose.ROTATE_180,
            270: Image.Transpose.ROTATE_90,
        }.get(turn(rotation))
        if transpose is not None:
            expected = expected.transpose(transpose)
        assert native.crop(mapped).tobytes() == expected.tobytes()


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_the_whole_frame_maps_to_the_whole_panel(rotation: Rotation) -> None:
    width, height = frame_size(rotation)
    assert native_box((0, 0, width, height), (width, height), rotation) == (0, 0, *NATIVE_SIZE)
