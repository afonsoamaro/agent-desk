"""The plist as bytes, what counts as ours, and reading `launchctl list`."""

import plistlib
from pathlib import Path

import pytest

from agent_desk.service.launchd import (
    MAX_PLIST,
    ListRow,
    is_ours,
    parse_list,
    render_plist,
)
from agent_desk.service.spec import LABEL, build_spec

FIXTURES = Path(__file__).parent / "fixtures" / "service"
HOME = "/Users/example"
SNAPSHOT_ENV = {
    "HOME": HOME,
    "XDG_CONFIG_HOME": f"{HOME}/.config",
    "XDG_DATA_HOME": f"{HOME}/.data",
    "XDG_RUNTIME_DIR": f"{HOME}/.run",
    "AGENT_DESK_CONFIG": f"{HOME}/agent-desk.toml",
    "AGENT_DESK_WEB_PORT": "4230",
    "AGENT_DESK_PERMISSION_WAIT": "300",
    "ANTHROPIC_API_KEY": "sk-example",
}


def snapshot_plist() -> bytes:
    return render_plist(build_spec(SNAPSHOT_ENV, Path("/opt/example/bin/agent-desk"), "pt-BR"))


def test_the_plist_matches_the_snapshot_byte_for_byte() -> None:
    assert snapshot_plist() == (FIXTURES / "launch_agent.plist").read_bytes()


def test_the_plist_says_what_the_plan_says() -> None:
    data = plistlib.loads(snapshot_plist())
    assert data["Label"] == LABEL
    assert data["KeepAlive"] == {"SuccessfulExit": False, "Crashed": True}
    assert data["RunAtLoad"] is True
    assert data["ThrottleInterval"] == 30
    assert data["Umask"] == 63
    assert data["LimitLoadToSessionType"] == "Aqua"
    assert "Program" not in data
    assert data["ProgramArguments"] == ["/opt/example/bin/agent-desk", "run", "--service"]
    assert "ANTHROPIC_API_KEY" not in data["EnvironmentVariables"]


def test_awkward_paths_round_trip_without_a_shell() -> None:
    program = Path(f"{HOME}/my tools/a'b&c<d>ção/agent-desk")
    raw = render_plist(build_spec({"HOME": HOME}, program, "en"))
    assert plistlib.loads(raw)["ProgramArguments"][0] == str(program)
    assert is_ours(raw)


def test_the_snapshot_is_ours() -> None:
    assert is_ours((FIXTURES / "launch_agent.plist").read_bytes())


@pytest.mark.parametrize(
    "name",
    [
        "foreign.plist",
        "not_ours_program.plist",
        "not_ours_args.plist",
        "binary.plist",
        "malformed.plist",
    ],
)
def test_other_plists_are_not_ours(name: str) -> None:
    assert not is_ours((FIXTURES / name).read_bytes())


def test_a_binary_plist_of_ours_is_still_ours() -> None:
    data = plistlib.loads(snapshot_plist())
    assert is_ours(plistlib.dumps(data, fmt=plistlib.FMT_BINARY))


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["agent-desk", "run", "--service"],
        ["/opt/x/agent-desk", "run", "--service", "--extra"],
        ["/opt/x/agent-desk", 1, "--service"],
        "/opt/x/agent-desk run --service",
    ],
)
def test_odd_program_arguments_are_not_ours(argv: object) -> None:
    data = {**plistlib.loads(snapshot_plist()), "ProgramArguments": argv}
    assert not is_ours(plistlib.dumps(data))


def test_a_plist_over_the_size_cap_is_not_ours() -> None:
    data = plistlib.loads(snapshot_plist())
    data["Padding"] = "x" * MAX_PLIST
    raw = plistlib.dumps(data)
    assert len(raw) > MAX_PLIST and not is_ours(raw)


def test_a_plist_that_is_not_a_dict_is_not_ours() -> None:
    assert not is_ours(plistlib.dumps(["local.agent-desk.daemon"]))
    assert not is_ours(b"")


# --- launchctl list --------------------------------------------------------------------------

HEADER = "PID\tStatus\tLabel\n"


def test_a_running_row() -> None:
    text = HEADER + f"123\t0\tcom.apple.x\n4567\t0\t{LABEL}\n"
    assert parse_list(text) == ListRow(4567, 0)


def test_a_stopped_row_with_a_negative_status() -> None:
    assert parse_list(HEADER + f"-\t-9\t{LABEL}\n") == ListRow(None, -9)


def test_a_row_without_a_status() -> None:
    assert parse_list(HEADER + f"-\t-\t{LABEL}\n") == ListRow(None, None)


def test_a_missing_label_and_a_prefix_label_are_not_ours() -> None:
    assert parse_list(HEADER + f"1\t0\t{LABEL}.extra\n2\t0\tx.{LABEL}\n") is None
    assert parse_list(HEADER) is None
    assert parse_list("") is None


@pytest.mark.parametrize(
    "row", [f"abc\t0\t{LABEL}", f"1\tx\t{LABEL}", f"1 0 {LABEL}", f"1\t٣\t{LABEL}"]
)
def test_garbage_is_unknown(row: str) -> None:
    assert parse_list(HEADER + row + "\n") is None
