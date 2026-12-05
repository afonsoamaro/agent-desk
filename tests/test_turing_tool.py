"""The diagnostic patterns and the debug tool, with fakes: nothing real is opened."""

import pytest

from agent_desk.core.displays import Rotation
from agent_desk.displays.turing.__main__ import main
from agent_desk.displays.turing.link import LinkError
from agent_desk.displays.turing.patterns import NAMES, pattern
from agent_desk.displays.turing.protocol import DISPLAY_BITMAP, HELLO, NATIVE_SIZE
from agent_desk.setup.model import ROTATIONS
from tests.turing_helpers import FakePort, Opener, decode_stream


@pytest.mark.parametrize("name", NAMES)
def test_every_pattern_is_a_native_frame_with_windows_inside_it(name: str) -> None:
    shown = pattern(name)
    assert shown.name == name
    assert shown.frame.size == NATIVE_SIZE
    assert shown.expected
    for box in shown.windows:
        if box is not None:
            left, top, right, bottom = box
            assert 0 <= left < right <= 320 and 0 <= top < bottom <= 480


def test_the_corner_squares_have_their_colors() -> None:
    frame = pattern("corners").frame
    assert frame.getpixel((0, 0)) == (255, 0, 0)
    assert frame.getpixel((319, 0)) == (0, 255, 0)
    assert frame.getpixel((0, 479)) == (0, 0, 255)
    assert frame.getpixel((319, 479)) == (255, 255, 255)
    assert frame.getpixel((16, 16)) == (0, 0, 0)  # 16 px, not 17 (Pillow's x1 is inclusive)


def test_the_odd_region_is_exactly_its_window() -> None:
    shown = pattern("odd-region")
    assert shown.frame.getbbox() == (7, 9, 40, 26)


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_the_setup_test_follows_the_rotation(rotation: Rotation) -> None:
    shown = pattern("setup-test", rotation)
    assert shown.frame.size == NATIVE_SIZE
    assert f"rotation {rotation}" in shown.expected


def test_list_mode_prints_the_screens_and_opens_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    opener = Opener()
    ports = [FakePort(), FakePort(serial_number="USB5INCH", location="20-3")]
    assert main([], comports=lambda: ports, open_port=opener, platform="darwin") == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("1a86:5722 serial USB35INCHIPSV2 location 0x14210000")
    assert "status available (devices.note.experimentalMac)" in out[0]
    assert "status unsupported (devices.note.otherModel)" in out[1]
    assert "/dev/" not in "\n".join(out)
    assert opener.opened == []


def test_list_mode_with_nothing_plugged_in_prints_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main([], comports=list, open_port=Opener()) == 0
    assert capsys.readouterr().out == ""


def test_a_pattern_needs_exactly_one_screen(capsys: pytest.CaptureFixture[str]) -> None:
    opener = Opener()
    assert main(["--pattern", "tiny"], comports=list, open_port=opener) == 1
    two = [FakePort(), FakePort(location="20-3")]
    assert main(["--pattern", "tiny"], comports=lambda: two, open_port=opener) == 1
    assert opener.opened == []
    assert "found 0" in capsys.readouterr().out


def test_a_pattern_is_written_and_described(capsys: pytest.CaptureFixture[str]) -> None:
    opener = Opener()
    code = main(
        ["--pattern", "corners"], comports=lambda: [FakePort()], open_port=opener, platform="linux"
    )
    assert code == 0
    stream = decode_stream(opener.last.data)
    assert stream[0][0] == HELLO
    assert [s[1] for s in stream if s[0] == DISPLAY_BITMAP] == [
        (0, 0, 16, 16),
        (304, 0, 320, 16),
        (0, 464, 16, 480),
        (304, 464, 320, 480),
    ]
    assert opener.last.closed == 1
    out = capsys.readouterr().out
    assert "hello not answered" in out and "corners: four 16x16 squares" in out


def test_the_series_waits_between_patterns() -> None:
    opener = Opener()
    waits: list[str] = []

    def wait(prompt: str) -> str:
        waits.append(prompt)
        return ""

    code = main(
        ["--series"],
        comports=lambda: [FakePort()],
        open_port=opener,
        platform="linux",
        wait=wait,
    )
    assert code == 0
    assert len(waits) == len(NAMES) - 1


def test_macos_without_libusb_writes_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    opener = Opener()
    code = main(
        ["--pattern", "tiny"],
        comports=lambda: [FakePort()],
        open_port=opener,
        platform="darwin",
        libusb=lambda: False,
    )
    assert code == 1
    assert opener.opened == []
    assert "brew install libusb" in capsys.readouterr().out


def test_an_open_failure_exits_1(capsys: pytest.CaptureFixture[str]) -> None:
    opener = Opener(fail=LinkError("turing display busy"))
    code = main(["--pattern", "tiny"], comports=lambda: [FakePort()], open_port=opener)
    assert code == 1
    assert "turing display busy" in capsys.readouterr().out
