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


class _FakeManager:
    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []

    def install(self, dry_run: bool = False) -> int:
        self.calls.append(("install", dry_run))
        return 0

    def uninstall(self) -> int:
        self.calls.append(("uninstall", None))
        return 0

    def status(self) -> int:
        self.calls.append(("status", None))
        return 1

    def restart(self) -> int:
        self.calls.append(("restart", None))
        return 0


@pytest.mark.parametrize(
    ("argv", "call", "code"),
    [
        (["service", "install"], ("install", False), 0),
        (["service", "install", "--dry-run"], ("install", True), 0),
        (["service", "uninstall"], ("uninstall", None), 0),
        (["service", "status"], ("status", None), 1),
        (["service", "restart"], ("restart", None), 0),
    ],
)
def test_service_actions_reach_the_platform_manager(
    monkeypatch: pytest.MonkeyPatch, argv: list[str], call: tuple[str, object], code: int
) -> None:
    fake = _FakeManager()
    monkeypatch.setattr("agent_desk.service.manager_for", lambda _platform, _ctx: fake)
    assert main(argv) == code
    assert fake.calls == [call]


def test_service_off_macos_exits_2_and_keeps_stdout_clean(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("agent_desk.service.manager_for", lambda _platform, _ctx: None)
    assert main(["service", "install"]) == EXIT_NOT_IMPLEMENTED
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "macOS" in captured.err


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


# --- decision sources from the config ------------------------------------------------------------


def test_run_loads_no_source_without_a_sources_table(tmp_path: Path) -> None:
    from agent_desk.cli import _source_specs

    assert _source_specs(tmp_path / "absent.toml", "en") == []


def test_run_names_a_source_that_is_not_installed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from agent_desk.cli import _source_specs
    from agent_desk.config import Config, SourcesConfig, write
    from agent_desk.i18n import t

    path = tmp_path / "config.toml"
    write(path, Config(sources=SourcesConfig(decide=("no-such-source",))))
    assert _source_specs(path, "en") == []
    assert t("sources.not_installed", "en", name="no-such-source") in capsys.readouterr().err


def test_run_enables_no_source_from_a_config_it_cannot_read(tmp_path: Path) -> None:
    from agent_desk.cli import _source_specs

    path = tmp_path / "config.toml"
    path.write_text('[sources]\ndecide = ["x"]\n')
    path.chmod(0o666)
    assert _source_specs(path, "en") == []
