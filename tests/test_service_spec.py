"""The service's environment: an allowlist with validated values, never a copy of the shell."""

from pathlib import Path

import pytest

from agent_desk.service.spec import (
    ALWAYS,
    ARGS,
    LABEL,
    OPTIONAL,
    SYSTEM_PATH,
    SpecError,
    build_spec,
    service_env,
)

HOME = "/Users/example"
FULL = {
    "HOME": HOME,
    "XDG_CONFIG_HOME": f"{HOME}/.config",
    "XDG_DATA_HOME": f"{HOME}/.data",
    "XDG_RUNTIME_DIR": f"{HOME}/.run",
    "AGENT_DESK_CONFIG": f"{HOME}/agent-desk.toml",
    "AGENT_DESK_WEB_PORT": "4230",
    "AGENT_DESK_PERMISSION_WAIT": "300",
}
SECRETS = {
    "OTEL_EXPORTER_OTLP_HEADERS": "authorization=Bearer secret",
    "OTEL_EXPORTER_OTLP_ENDPOINT": "https://collector.example",
    "ANTHROPIC_API_KEY": "sk-example",
    "AGENT_DESK_X": "1",
    "TERM_PROGRAM": "iTerm.app",
    "LANG": "pt_BR.UTF-8",
}


def test_an_empty_environment_carries_exactly_the_fixed_names() -> None:
    env = service_env({"HOME": HOME}, "en")
    assert set(env) == set(ALWAYS)
    assert env["HOME"] == HOME
    assert env["PATH"] == SYSTEM_PATH
    assert env["AGENT_DESK_LOCALE"] == "en"
    assert env["OTEL_TRACES_EXPORTER"] == "none"


def test_a_full_environment_carries_exactly_the_allowlist() -> None:
    env = service_env({**FULL, **SECRETS}, "pt-BR")
    assert set(env) == set(ALWAYS) | set(OPTIONAL)
    for name in OPTIONAL:
        assert env[name] == FULL[name]


def test_nothing_secret_or_unknown_reaches_the_service() -> None:
    env = service_env({**FULL, **SECRETS}, "en")
    for name in SECRETS:
        assert name not in env
    assert "secret" not in repr(env) and "sk-example" not in repr(env)


def test_the_shell_path_and_exporter_are_replaced_not_copied() -> None:
    env = service_env({"HOME": HOME, "PATH": "/evil:/usr/bin", "OTEL_TRACES_EXPORTER": "x"}, "en")
    assert env["PATH"] == SYSTEM_PATH
    assert env["OTEL_TRACES_EXPORTER"] == "none"


def test_an_empty_optional_value_is_left_out() -> None:
    assert "XDG_DATA_HOME" not in service_env({"HOME": HOME, "XDG_DATA_HOME": ""}, "en")


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("XDG_DATA_HOME", "relative/data"),
        ("XDG_DATA_HOME", f"{HOME}/a/../b"),
        ("XDG_CONFIG_HOME", f"{HOME}/.config/"),
        ("XDG_RUNTIME_DIR", f"{HOME}/run\nX"),
        ("XDG_RUNTIME_DIR", f"{HOME}/run\x00"),
        ("AGENT_DESK_CONFIG", "config.toml"),
        ("AGENT_DESK_WEB_PORT", "80"),
        ("AGENT_DESK_WEB_PORT", "70000"),
        ("AGENT_DESK_WEB_PORT", "４２３０"),
        ("AGENT_DESK_PERMISSION_WAIT", "0"),
        ("AGENT_DESK_PERMISSION_WAIT", "abc"),
        ("AGENT_DESK_PERMISSION_WAIT", "nan"),
        ("AGENT_DESK_PERMISSION_WAIT", "inf"),
        ("AGENT_DESK_PERMISSION_WAIT", "86400"),
    ],
)
def test_an_invalid_value_refuses_with_its_name(name: str, value: str) -> None:
    with pytest.raises(SpecError) as caught:
        service_env({"HOME": HOME, name: value}, "en")
    assert caught.value.name == name


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("AGENT_DESK_WEB_PORT", "1024"),
        ("AGENT_DESK_WEB_PORT", "65535"),
        ("AGENT_DESK_PERMISSION_WAIT", "0.5"),
        ("XDG_DATA_HOME", "/Volumes/Data Disk/xdg"),
    ],
)
def test_edge_values_that_are_valid_are_carried(name: str, value: str) -> None:
    assert service_env({"HOME": HOME, name: value}, "en")[name] == value


def test_a_relative_home_refuses() -> None:
    with pytest.raises(SpecError) as caught:
        service_env({"HOME": "home/example"}, "en")
    assert caught.value.name == "HOME"


def test_the_spec_runs_the_tool_with_the_service_flag_and_logs_in_the_data_dir() -> None:
    spec = build_spec(FULL, Path("/opt/example/bin/agent-desk"), "en")
    assert spec.label == LABEL
    assert spec.program == Path("/opt/example/bin/agent-desk")
    assert spec.args == ARGS == ("run", "--service")
    assert spec.stdout_path == Path(f"{HOME}/.data/agent-desk/logs/service.out.log")
    assert spec.stderr_path == Path(f"{HOME}/.data/agent-desk/logs/service.err.log")


def test_without_xdg_the_logs_follow_home() -> None:
    spec = build_spec({"HOME": HOME}, Path("/opt/example/bin/agent-desk"), "en")
    assert spec.stderr_path == Path(f"{HOME}/.local/share/agent-desk/logs/service.err.log")
