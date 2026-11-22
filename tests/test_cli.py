import subprocess
import sys
from pathlib import Path

import pytest

from agent_desk import __version__
from agent_desk.cli import COMMANDS, EXIT_NOT_IMPLEMENTED, main


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"agent-desk {__version__}"


def test_help_lists_all_eleven_subcommands(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--help"])
    out = capsys.readouterr().out
    assert len(COMMANDS) == 11
    for name in COMMANDS:
        assert name in out


@pytest.mark.parametrize(
    "argv",
    [
        ["service", "install"],
    ],
)
def test_stubs_exit_2_and_keep_stdout_clean(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(argv) == EXIT_NOT_IMPLEMENTED
    captured = capsys.readouterr()
    assert captured.out == ""
    assert argv[0] in captured.err


def test_help_follows_the_locale(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_DESK_LOCALE", "pt-BR")
    result = subprocess.run(
        [sys.executable, "-m", "agent_desk", "--help"], capture_output=True, text=True, check=True
    )
    assert "dispositivos de entrada" in result.stdout


def test_hook_with_garbage_stdin_exits_0_and_prints_nothing() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "agent_desk", "hook", "PermissionRequest"],
        input=b"{ not json",
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout == b""


def test_setup_without_a_terminal_exits_1_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import io

    config_file = tmp_path / "config.toml"
    monkeypatch.setenv("AGENT_DESK_CONFIG", str(config_file))
    monkeypatch.setenv("AGENT_DESK_LOCALE", "en")
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert main(["setup"]) == 1
    assert "needs a terminal" in capsys.readouterr().out
    assert not config_file.exists()
