from importlib.metadata import EntryPoint
from pathlib import Path

import pytest

from agent_desk.cli import main

INPUTS = "agent_desk.inputs"
DISPLAYS = "agent_desk.displays"


def _ep(name: str, target: str, group: str = INPUTS) -> EntryPoint:
    return EntryPoint(name=name, value=f"tests.plugins.devices:{target}", group=group)


@pytest.fixture(autouse=True)
def _english_and_no_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "config.toml"
    monkeypatch.setenv("AGENT_DESK_CONFIG", str(path))
    monkeypatch.setenv("AGENT_DESK_LOCALE", "en")
    return path


def _config(tmp_path: Path, text: str) -> None:
    path = tmp_path / "config.toml"
    path.write_text(text)
    path.chmod(0o600)


def test_a_selected_pad_and_an_unsupported_display(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _config(tmp_path, '[devices.pad]\nid = "1189:8890"\nlocation = 1048576\n')
    eps = [_ep("ch57x", "two_pads"), _ep("turing", "unsupported_display", DISPLAYS)]
    assert main(["devices"], eps=eps) == 0
    assert capsys.readouterr().out == (
        "Input devices\n"
        "  ch57x\n"
        "    1189:8890  -  @17825792  CH57x  available"
        " (another identical device is connected: select one by its location)\n"
        "    1189:8890  -  @1048576  CH57x  selected\n"
        "Displays\n"
        "  turing\n"
        "    1a86:5722  USB35INCHIPSV2  Turing 3.5  unsupported"
        " (no Input Monitoring permission)\n"
    )


def test_one_pad_without_a_config_is_available_and_shows_no_location(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["devices"], eps=[_ep("ch57x", "one_pad")]) == 0
    assert capsys.readouterr().out == (
        "Input devices\n  ch57x\n    1189:8890  -  CH57x  available\n"
        "Displays\n  no driver installed\n"
    )


def test_a_driver_with_no_device_says_so(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["devices"], eps=[_ep("ch57x", "empty")]) == 0
    assert "  ch57x\n    no device found\n" in capsys.readouterr().out


def test_a_driver_that_fails_to_list_prints_one_line_and_the_others_still_list(
    capsys: pytest.CaptureFixture[str],
) -> None:
    eps = [_ep("bad", "raising"), _ep("ch57x", "one_pad")]
    assert main(["devices"], eps=eps) == 0
    out = capsys.readouterr().out
    assert "  bad\n    could not list the devices of this driver\n" in out
    assert "  ch57x\n    1189:8890  -  CH57x  available\n" in out
    assert "secret" not in out


def test_a_factory_that_breaks_or_has_nothing_for_this_machine_is_skipped(
    capsys: pytest.CaptureFixture[str],
) -> None:
    eps = [_ep("broken", "crashing_factory"), _ep("none", "none"), _ep("ch57x", "one_pad")]
    assert main(["devices"], eps=eps) == 0
    out = capsys.readouterr().out
    assert "broken" not in out and "  none" not in out and "  ch57x\n" in out


def test_device_text_is_shown_escaped_and_capped(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["devices"], eps=[_ep("lcd", "hostile_display", DISPLAYS)]) == 0
    out = capsys.readouterr().out
    assert "‮" not in out and "\x07" not in out and "\x1b" not in out
    assert "\\u202eevil\\x07" in out and "more)" in out
    assert len(out) < 1000


def test_a_config_error_exits_1_and_names_the_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _config(tmp_path, '[devices.pad]\nid = "1189:8890"\nport = "usb-1"\n')
    assert main(["devices"], eps=[_ep("ch57x", "one_pad")]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "'devices.pad.port'" in captured.err


def test_a_config_others_can_write_exits_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _config(tmp_path, "")
    (tmp_path / "config.toml").chmod(0o666)
    assert main(["devices"], eps=[_ep("ch57x", "one_pad")]) == 1
    assert "chmod 600" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("loc", "expected"),
    [
        ("en", "Input devices\n  ch57x\n    1189:8890  -  CH57x  available\n"),
        ("pt-BR", "Dispositivos de entrada\n  ch57x\n    1189:8890  -  CH57x  disponível\n"),
        ("es", "Dispositivos de entrada\n  ch57x\n    1189:8890  -  CH57x  disponible\n"),
    ],
)
def test_the_output_follows_the_locale(
    loc: str, expected: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("AGENT_DESK_LOCALE", loc)
    assert main(["devices"], eps=[_ep("ch57x", "one_pad")]) == 0
    assert capsys.readouterr().out.startswith(expected)
