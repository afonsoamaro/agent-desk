"""install, uninstall, status and restart against a fake `launchctl` in a temporary home."""

import os
import plistlib
import re
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from agent_desk import cli
from agent_desk.service.launchd import Completed
from agent_desk.service.spec import LABEL
from tests.service_helpers import UID, Setup, install_tool, temporary_setup

TARGET = f"gui/{UID}/{LABEL}"


@pytest.fixture
def s(tmp_path: Path) -> Iterator[Setup]:
    with temporary_setup(tmp_path) as setup:
        yield setup


def mode(path: Path) -> int:
    return path.stat().st_mode & 0o777


# --- install ---------------------------------------------------------------------------------


def test_a_fresh_install_writes_loads_and_reports(s: Setup) -> None:
    assert s.manager().install() == 0
    assert mode(s.plist) == 0o644
    assert mode(s.logs) == 0o700
    assert mode(s.logs / "service.err.log") == 0o600
    assert mode(s.logs / "service.out.log") == 0o600
    assert ("bootstrap", f"gui/{UID}", str(s.plist)) in s.launchctl.calls
    assert s.launchctl.subcommands().count("bootstrap") == 1
    data = plistlib.loads(s.plist.read_bytes())
    assert data["ProgramArguments"] == [str(s.exe), "run", "--service"]
    out = s.output()
    assert "Installed" in out and "running as the service (pid 4001)" in out
    assert "Input Monitoring is granted" in out


def test_installing_twice_changes_nothing_the_second_time(s: Setup) -> None:
    s.manager().install()
    before = s.plist.stat().st_mtime_ns
    s.launchctl.calls.clear()
    assert s.manager().install() == 0
    assert s.launchctl.subcommands() == ["list"]
    assert s.plist.stat().st_mtime_ns == before
    assert "already installed and running" in s.output()


def test_same_file_loaded_but_stopped_is_kickstarted(s: Setup) -> None:
    s.manager().install()
    s.launchctl.loaded[LABEL] = None
    s.launchctl.calls.clear()
    assert s.manager().install() == 0
    assert ("kickstart", TARGET) in s.launchctl.calls
    assert "bootstrap" not in s.launchctl.subcommands()


def test_same_file_not_loaded_is_bootstrapped(s: Setup) -> None:
    s.manager().install()
    s.launchctl.loaded.clear()
    s.launchctl.calls.clear()
    assert s.manager().install() == 0
    assert s.launchctl.subcommands().count("bootstrap") == 1


def test_a_moved_tool_shows_the_diff_and_reloads_after_the_teardown(
    s: Setup, tmp_path: Path
) -> None:
    s.manager().install()
    s.output()
    moved, _ = install_tool(tmp_path / "moved" / "bin")
    s.launchctl.teardown_lag = 3
    s.launchctl.calls.clear()
    assert s.manager(argv0=str(moved)).install() == 0
    out = s.output()
    assert "changes" in out
    assert any(line.startswith("+") and str(moved) in line for line in out.splitlines())
    subs = s.launchctl.subcommands()
    assert subs.index("bootout") < subs.index("bootstrap")
    assert subs[subs.index("bootout") : subs.index("bootstrap")].count("list") >= 3
    assert plistlib.loads(s.plist.read_bytes())["ProgramArguments"][0] == str(moved)


@pytest.mark.parametrize("busy", [5, 37])
def test_a_busy_bootstrap_is_tried_once_more(s: Setup, busy: int) -> None:
    s.launchctl.bootstrap_busy = [busy]
    assert s.manager().install() == 0
    assert s.launchctl.subcommands().count("bootstrap") == 2


def test_busy_twice_stops_with_the_code(s: Setup) -> None:
    s.launchctl.bootstrap_busy = [5, 5, 5]
    assert s.manager().install() == 1
    assert "launchctl bootstrap failed with 5" in s.output()


def test_a_disabled_service_is_enabled_then_loaded(s: Setup) -> None:
    s.launchctl.disabled.add(LABEL)
    assert s.manager().install() == 0
    subs = s.launchctl.subcommands()
    assert subs.index("enable") < len(subs) - 1 - subs[::-1].index("bootstrap")


def test_an_unknown_failure_stops_with_an_escaped_message(s: Setup) -> None:
    s.launchctl.fail["bootstrap"] = Completed(122, "", "bad \x1b[31mperm‮")
    assert s.manager().install() == 1
    out = s.output()
    assert "launchctl bootstrap failed with 122" in out
    assert "\x1b" not in out and "‮" not in out and "\\x1b" in out


def test_a_service_that_never_reports_says_so(tmp_path: Path) -> None:
    with temporary_setup(tmp_path, reports=False) as s:
        assert s.manager().install() == 1
        assert "has not reported yet" in s.output()


def test_a_missing_permission_names_the_binary_and_the_steps(s: Setup) -> None:
    s.launchctl.on_start = lambda pid: s.report(pid, input_state="unknown")
    assert s.manager().install() == 0
    out = s.output()
    assert str(s.python) in out and "Input Monitoring" in out and "service restart" in out
    assert "Python upgrade" in out


def test_a_taken_port_is_explained(s: Setup) -> None:
    s.launchctl.on_start = lambda pid: s.report(pid, web="port_unavailable")
    s.manager().install()
    assert "port is taken" in s.output()


# --- install refusals: nothing written, nothing loaded ---------------------------------------


def _refused(s: Setup, text: str) -> None:
    calls = [c for c in s.launchctl.calls if c[0] != "list"]
    assert s.manager().install() == 1
    assert [c for c in s.launchctl.calls if c[0] != "list"] == calls
    assert text in s.output()


def test_a_symlinked_plist_is_refused(s: Setup, tmp_path: Path) -> None:
    s.plist.parent.mkdir(parents=True)
    target = tmp_path / "elsewhere.plist"
    target.write_bytes(b"x")
    s.plist.symlink_to(target)
    _refused(s, "not a regular file")
    assert target.read_bytes() == b"x"


def test_a_hard_linked_plist_is_refused(s: Setup, tmp_path: Path) -> None:
    s.manager().install()
    s.launchctl.calls.clear()
    os.link(s.plist, tmp_path / "other-name.plist")
    _refused(s, "hard link")


def test_a_foreign_plist_is_refused_and_kept(s: Setup) -> None:
    s.plist.parent.mkdir(parents=True)
    foreign = plistlib.dumps({"Label": LABEL, "ProgramArguments": ["/usr/bin/true"]})
    s.plist.write_bytes(foreign)
    _refused(s, "was not created by agent-desk")
    assert s.plist.read_bytes() == foreign


def test_a_group_writable_launch_agents_folder_is_refused(s: Setup) -> None:
    s.plist.parent.mkdir(parents=True)
    s.plist.parent.chmod(0o775)
    _refused(s, "group or others can change it")
    assert not s.plist.exists()


def test_a_symlinked_logs_folder_is_refused(s: Setup, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    s.logs.parent.mkdir(parents=True)
    s.logs.symlink_to(elsewhere)
    _refused(s, "not a folder or file of yours")
    assert list(elsewhere.iterdir()) == []


def test_a_log_path_that_is_a_folder_is_refused(s: Setup) -> None:
    (s.logs / "service.err.log").mkdir(parents=True)
    _refused(s, "not a regular file")


def test_an_existing_shared_logs_folder_is_closed(s: Setup) -> None:
    s.logs.mkdir(parents=True, mode=0o755)
    s.logs.chmod(0o744)  # what launchd creates
    assert s.manager().install() == 0
    assert mode(s.logs) == 0o700


def test_a_replaceable_interpreter_is_refused(s: Setup) -> None:
    s.python.chmod(0o777)
    _refused(s, "can be changed by group or others")
    assert not s.plist.exists()


def test_a_tool_that_cannot_be_found_is_refused(s: Setup, tmp_path: Path) -> None:
    assert s.manager(argv0=str(tmp_path / "python"), which=lambda _n: None).install() == 1
    assert "Install agent-desk first" in s.output()


def test_an_invalid_variable_is_refused_by_name(s: Setup) -> None:
    env = {**s.env, "AGENT_DESK_WEB_PORT": "80"}
    assert s.manager(env=env).install() == 1
    assert "AGENT_DESK_WEB_PORT" in s.output()
    assert not s.plist.exists()


def test_a_tool_in_documents_installs_with_a_warning(s: Setup) -> None:
    exe, _ = install_tool(s.home / "Documents" / "bin")
    assert s.manager(argv0=str(exe)).install() == 0
    assert "inside Documents" in s.output()


def test_a_dry_run_writes_nothing_and_calls_nothing(s: Setup) -> None:
    assert s.manager().install(dry_run=True) == 0
    assert s.launchctl.calls == []
    assert not (s.home / "Library").exists() and not (s.home / ".local").exists()
    out = s.output()
    assert LABEL in out and "<string>--service</string>" in out
    assert re.search(r"<key>SuccessfulExit</key>\s*<false/>", out)
    assert "HOME, OTEL_TRACES_EXPORTER, PATH" in out


# --- uninstall -------------------------------------------------------------------------------


def test_uninstall_boots_out_waits_and_removes_only_the_plist(s: Setup) -> None:
    s.manager().install()
    s.launchctl.teardown_lag = 2
    s.output()
    assert s.manager().uninstall() == 0
    assert not s.plist.exists()
    assert (s.logs / "service.err.log").exists()
    assert ("bootout", TARGET) in s.launchctl.calls
    out = s.output()
    assert "stopped and removed" in out and "Logs were kept" in out


def test_uninstall_of_a_foreign_plist_refuses_and_keeps_it(s: Setup) -> None:
    s.plist.parent.mkdir(parents=True)
    foreign = plistlib.dumps({"Label": LABEL, "ProgramArguments": ["/usr/bin/true"]})
    s.plist.write_bytes(foreign)
    assert s.manager().uninstall() == 1
    assert s.plist.read_bytes() == foreign
    assert "bootout" not in s.launchctl.subcommands()


def test_uninstall_twice_says_nothing_to_uninstall(s: Setup) -> None:
    s.manager().install()
    s.manager().uninstall()
    s.output()
    assert s.manager().uninstall() == 0
    assert "nothing to uninstall" in s.output()


def test_uninstall_when_loaded_but_the_file_is_gone(s: Setup) -> None:
    s.manager().install()
    s.plist.unlink()
    assert s.manager().uninstall() == 0
    assert LABEL not in s.launchctl.loaded


def test_uninstall_when_the_file_is_there_but_not_loaded(s: Setup) -> None:
    s.manager().install()
    s.launchctl.loaded.clear()
    assert s.manager().uninstall() == 0
    assert not s.plist.exists()


# --- restart ---------------------------------------------------------------------------------


def test_restart_kickstarts_with_kill(s: Setup) -> None:
    s.manager().install()
    assert s.manager().restart() == 0
    assert ("kickstart", "-k", TARGET) in s.launchctl.calls


def test_restart_without_an_install_fails(s: Setup) -> None:
    assert s.manager().restart() == 1
    assert "kickstart" not in s.launchctl.subcommands()


# --- status ----------------------------------------------------------------------------------


def test_status_of_a_running_service(s: Setup) -> None:
    s.manager().install()
    s.output()
    assert s.manager().status() == 0
    out = s.output()
    assert f"Service file: {s.plist}" in out and "loaded, pid 4001" in out
    assert "Input Monitoring is granted" in out


def test_status_when_not_installed(s: Setup) -> None:
    assert s.manager().status() == 1
    assert "not installed" in s.output()


def test_status_names_the_binary_when_the_permission_is_denied(s: Setup) -> None:
    s.launchctl.on_start = lambda pid: s.report(pid, input_state="denied")
    s.manager().install()
    s.output()
    s.manager().status()
    assert str(s.python) in s.output()


def test_status_spots_a_daemon_started_in_a_terminal(s: Setup) -> None:
    s.manager().install()
    s.launchctl.loaded[LABEL] = None  # the service exited 0: another daemon holds the socket
    s.report(777)
    s.output()
    assert s.manager().status() == 1
    assert "started in a terminal is running (pid 777)" in s.output()


def test_status_warns_when_this_terminal_and_the_service_disagree(s: Setup) -> None:
    s.manager().install()
    s.output()
    elsewhere = {**s.env, "XDG_RUNTIME_DIR": "/tmp/other", "XDG_DATA_HOME": "/tmp/data"}
    s.manager(env=elsewhere).status()
    out = s.output()
    assert out.count("so they would not see each other") == 2


def test_status_shows_the_log_tail_escaped_and_cut(s: Setup) -> None:
    s.manager().install()
    log = s.logs / "service.err.log"
    lines = [f"line {i}" for i in range(20)]
    lines += ["evil \x1b[2J‮hidden", "x" * 10_000]
    log.write_text("\n".join(lines) + "\n")
    s.output()
    s.manager().status()
    out = s.output()
    shown = out.splitlines()
    assert "  line 11" not in shown and "  line 12" in shown  # the last 10 lines
    assert "\x1b" not in out and "‮" not in out and "\\x1b[2J\\u202e" in out
    assert "x" * 300 in out and "x" * 301 not in out


def test_status_with_unreadable_list_output_reports_not_loaded(s: Setup) -> None:
    s.manager().install()
    s.launchctl.list_garbage = True
    s.output()
    assert s.manager().status() == 1
    assert "not loaded" in s.output()


# --- the source and the CLI ------------------------------------------------------------------

SERVICE_SRC = Path(cli.__file__).parent / "service"


def test_only_the_modern_subcommands_appear_in_the_source() -> None:
    text = "\n".join(p.read_text() for p in SERVICE_SRC.glob("*.py"))
    for legacy in ("load", "unload", "submit", "remove", "start", "stop"):
        assert f'"{legacy}"' not in text
    assert '"/bin/launchctl"' in text
    assert text.count("subprocess.run(") == 1


def test_the_cli_is_unsupported_off_macos(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("AGENT_DESK_LOCALE", "en")
    assert cli.main(["service", "status"]) == 2
    assert "only available on macOS" in capsys.readouterr().err


def test_the_cli_parses_every_action() -> None:
    parser = cli.build_parser("en")
    for action in ("install", "uninstall", "status", "restart"):
        assert parser.parse_args(["service", action]).action == action
    assert parser.parse_args(["service", "install", "--dry-run"]).dry_run is True
