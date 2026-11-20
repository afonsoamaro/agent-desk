from pathlib import Path

from agent_desk import paths


def test_socket_path_stays_short_with_a_very_long_home() -> None:
    env = {"HOME": "/Users/" + "x" * 200}
    assert len(paths.socket_path(env, uid=501).as_posix().encode()) < 104


def test_long_xdg_runtime_dir_falls_back_to_tmp() -> None:
    env = {"XDG_RUNTIME_DIR": "/run/" + "y" * 200}
    assert paths.socket_path(env, uid=501) == Path("/tmp/agent-desk-501/d.sock")


def test_short_xdg_runtime_dir_is_used() -> None:
    env = {"XDG_RUNTIME_DIR": "/run/user/501"}
    assert paths.socket_path(env, uid=501) == Path("/run/user/501/agent-desk/d.sock")


def test_config_file_override_replaces_only_the_file() -> None:
    env = {"HOME": "/h", "AGENT_DESK_CONFIG": "/etc/ad.toml"}
    assert paths.config_file(env) == Path("/etc/ad.toml")
    assert paths.config_dir(env) == Path("/h/.config/agent-desk")


def test_xdg_dirs_win_over_home() -> None:
    env = {"HOME": "/h", "XDG_CONFIG_HOME": "/c", "XDG_DATA_HOME": "/d"}
    assert paths.config_file(env) == Path("/c/agent-desk/config.toml")
    assert paths.data_dir(env) == Path("/d/agent-desk")


def test_claude_projects_dir_follows_claude_config_dir_then_home() -> None:
    assert paths.claude_projects_dir({"HOME": "/home/dev"}) == Path("/home/dev/.claude/projects")
    custom = {"HOME": "/home/dev", "CLAUDE_CONFIG_DIR": "/opt/claude"}
    assert paths.claude_projects_dir(custom) == Path("/opt/claude/projects")
