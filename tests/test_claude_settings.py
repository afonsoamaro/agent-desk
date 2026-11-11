import json
import shlex
from pathlib import Path

import pytest

from agent_desk.claude_settings import (
    EVENTS,
    PERMISSION_TIMEOUT,
    Format,
    SettingsError,
    foreign_permission_hooks,
    is_ours,
    parse,
    plan_install,
    plan_uninstall,
    unified_diff,
)

FIXTURES = Path(__file__).parent / "fixtures" / "claude_settings"
EXE = "/opt/tools/bin/agent-desk"


def command_for(event: str, path: str = EXE) -> str:
    return f"{shlex.quote(path)} hook {event}"


def read(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


CANONICAL = [
    "empty.json",
    "no_hooks.json",
    "other_hooks.json",
    "foreign_permission_request.json",
    "already_installed.json",
    "moved.json",
    "four_space.json",
    "unicode.json",
    "escaped_unicode.json",
    "no_trailing_newline.json",
    "disable_all_hooks.json",
    "tabs.json",
]
STARTS_CLEAN = [
    "empty.json",
    "no_hooks.json",
    "other_hooks.json",
    "four_space.json",
    "unicode.json",
    "escaped_unicode.json",
    "no_trailing_newline.json",
    "disable_all_hooks.json",
    "tabs.json",
]


def outside_hooks(data: dict[str, object]) -> dict[str, object]:
    return {k: v for k, v in data.items() if k != "hooks"}


# --- install ------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["empty.json", "no_hooks.json", "other_hooks.json"])
def test_install_adds_the_seven_entries_and_leaves_the_rest_alone(name: str) -> None:
    old = read(name)
    plan = plan_install(old, command_for)
    assert plan.changed and plan.notes == ()
    data = json.loads(plan.new_text)
    for event in EVENTS:
        ours = [
            h for g in data["hooks"][event] for h in g["hooks"] if is_ours(h["command"]) == event
        ]
        assert [h["command"] for h in ours] == [command_for(event)]
    assert outside_hooks(data) == outside_hooks(json.loads(old))
    for event, groups in json.loads(old).get("hooks", {}).items():
        assert data["hooks"][event][: len(groups)] == groups  # foreign groups untouched, in place


@pytest.mark.parametrize("name", ["no_hooks.json", "other_hooks.json"])
def test_install_on_a_canonical_file_only_adds_lines(name: str) -> None:
    old = read(name)
    diff = unified_diff(old, plan_install(old, command_for).new_text, "settings.json")
    lines = diff.splitlines()
    removed = [x[1:] for x in lines if x.startswith("-") and not x.startswith("---")]
    added = [x[1:] for x in lines if x.startswith("+") and not x.startswith("+++")]
    # at most the line before a new key gains a comma
    assert len(removed) <= 1
    for line in removed:
        assert line.rstrip() + "," in added


def test_the_permission_request_entry_states_its_timeout() -> None:
    data = json.loads(plan_install("{}\n", command_for).new_text)
    handler = data["hooks"]["PermissionRequest"][0]["hooks"][0]
    assert handler == {
        "type": "command",
        "command": command_for("PermissionRequest"),
        "timeout": PERMISSION_TIMEOUT,
    }
    assert data["hooks"]["Stop"][0]["hooks"][0] == {
        "type": "command",
        "command": command_for("Stop"),
    }


def test_our_entries_are_a_group_of_their_own_with_no_matcher() -> None:
    data = json.loads(plan_install(read("other_hooks.json"), command_for).new_text)
    group = data["hooks"]["Stop"][-1]
    assert list(group) == ["hooks"] and len(group["hooks"]) == 1
    assert len(data["hooks"]["Stop"]) == 2


@pytest.mark.parametrize("name", STARTS_CLEAN)
def test_installing_twice_changes_nothing_the_second_time(name: str) -> None:
    once = plan_install(read(name), command_for)
    twice = plan_install(once.new_text, command_for)
    assert not twice.changed and twice.new_text == once.new_text


def test_installing_over_an_installed_file_is_a_no_op() -> None:
    old = read("already_installed.json")
    plan = plan_install(old, command_for)
    assert not plan.changed and plan.new_text == old


def test_installing_over_a_moved_tool_updates_only_the_paths() -> None:
    plan = plan_install(read("moved.json"), command_for)
    assert plan.changed
    assert plan.new_text == read("already_installed.json")


def test_a_subset_of_events_installs_only_those() -> None:
    data = json.loads(plan_install("{}\n", command_for, events=["Stop", "SessionEnd"]).new_text)
    assert list(data["hooks"]) == ["Stop", "SessionEnd"]


def test_an_unknown_event_is_never_installed() -> None:
    plan = plan_install("{}\n", command_for, events=["Nope"])
    assert not plan.changed and plan.new_text == "{}\n"


# --- the foreign PermissionRequest hook ---------------------------------------------------


def test_a_foreign_permission_request_hook_is_reported_with_its_command() -> None:
    data, _ = parse(read("foreign_permission_request.json"))
    assert foreign_permission_hooks(data) == ["/usr/local/bin/status-notifier ask"]


def test_installing_next_to_a_foreign_hook_requires_a_choice() -> None:
    with pytest.raises(SettingsError) as exc:
        plan_install(read("foreign_permission_request.json"), command_for)
    assert exc.value.code == "permission_choice"


def test_keep_installs_all_seven_next_to_the_foreign_hook() -> None:
    old = read("foreign_permission_request.json")
    plan = plan_install(old, command_for, permission_hook="keep")
    assert plan.foreign_permission_hooks == ("/usr/local/bin/status-notifier ask",)
    data = json.loads(plan.new_text)
    assert len(data["hooks"]["PermissionRequest"]) == 2
    assert data["hooks"]["PermissionRequest"][0] == json.loads(old)["hooks"]["PermissionRequest"][0]
    assert all(e in data["hooks"] for e in EVENTS)


def test_skip_installs_the_other_six_and_leaves_permission_request_alone() -> None:
    old = read("foreign_permission_request.json")
    data = json.loads(plan_install(old, command_for, permission_hook="skip").new_text)
    assert data["hooks"]["PermissionRequest"] == json.loads(old)["hooks"]["PermissionRequest"]
    assert set(data["hooks"]) == set(EVENTS)
    assert is_ours(data["hooks"]["Stop"][0]["hooks"][0]["command"]) == "Stop"
    assert sum(len(g["hooks"]) for g in data["hooks"]["Notification"]) == 2  # foreign + ours


def test_a_choice_is_not_needed_when_permission_request_is_not_installed() -> None:
    plan = plan_install(read("foreign_permission_request.json"), command_for, events=["Stop"])
    assert plan.changed


def test_our_own_permission_request_entry_is_not_foreign() -> None:
    data, _ = parse(read("already_installed.json"))
    assert foreign_permission_hooks(data) == []


def test_a_non_command_permission_hook_counts_as_foreign() -> None:
    text = json.dumps({"hooks": {"PermissionRequest": [{"hooks": [{"type": "http", "url": "x"}]}]}})
    data, _ = parse(text)
    assert foreign_permission_hooks(data) == ["(http handler)"]


def test_a_foreign_hook_for_another_event_is_never_touched() -> None:
    text = json.dumps(
        {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "tool --agent-desk x"}]}]}},
        indent=2,
    )
    data = json.loads(plan_install(text + "\n", command_for).new_text)
    assert data["hooks"]["Stop"][0]["hooks"][0]["command"] == "tool --agent-desk x"
    assert len(data["hooks"]["Stop"]) == 2


# --- is_ours --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("command", "event"),
    [
        ("/opt/tools/bin/agent-desk hook Stop", "Stop"),
        ("'/opt/tools/bin/agent-desk' hook PermissionRequest", "PermissionRequest"),
        ("agent-desk hook SessionEnd", "SessionEnd"),
        ("'/with space/bin/agent-desk' hook Notification", "Notification"),
    ],
)
def test_is_ours_recognizes_what_the_tool_writes(command: str, event: str) -> None:
    assert is_ours(command) == event


@pytest.mark.parametrize(
    "command",
    [
        "agent-desk hook Stop --extra",
        "agent-desk-old hook Stop",
        "/x/not-agent-desk hook Stop",
        "agent-desk hook stop",
        "agent-desk hook Nope",
        "agent-desk hook Stop; rm -rf x",
        "agent-desk run",
        "agent-desk hook",
        "echo agent-desk hook Stop",
        "'unterminated hook Stop",
        "",
    ],
)
def test_is_ours_refuses_everything_else(command: str) -> None:
    assert is_ours(command) is None


@pytest.mark.parametrize(
    "path",
    [
        "/plain/agent-desk",
        "/with space/agent-desk",
        "/it's/agent-desk",
        '/say "hi"/agent-desk',
        "/dollar$HOME/agent-desk",
        "/back`tick`/agent-desk",
        "/new\nline/agent-desk",
    ],
)
def test_a_quoted_path_round_trips_to_the_same_path(path: str) -> None:
    command = command_for("Stop", path)
    assert shlex.split(command) == [path, "hook", "Stop"]
    assert is_ours(command) == "Stop"
    data = json.loads(plan_install("{}\n", lambda e: command_for(e, path)).new_text)
    assert is_ours(data["hooks"]["Stop"][0]["hooks"][0]["command"]) == "Stop"


# --- uninstall ------------------------------------------------------------------------------


@pytest.mark.parametrize("name", STARTS_CLEAN)
def test_install_then_uninstall_returns_the_original_bytes(name: str) -> None:
    old = read(name)
    installed = plan_install(old, command_for).new_text
    assert plan_uninstall(installed).new_text == old


@pytest.mark.parametrize("choice", ["keep", "skip"])
def test_install_then_uninstall_is_exact_next_to_a_foreign_hook(choice: str) -> None:
    old = read("foreign_permission_request.json")
    installed = plan_install(old, command_for, permission_hook=choice).new_text  # type: ignore[arg-type]
    assert plan_uninstall(installed).new_text == old


def test_uninstall_removes_only_our_entries_and_prunes_what_it_emptied() -> None:
    plan = plan_uninstall(read("already_installed.json"))
    assert json.loads(plan.new_text) == {"model": "example-model"}


def test_uninstall_keeps_a_group_that_still_has_a_foreign_handler() -> None:
    text = json.dumps(
        {
            "hooks": {
                "Stop": [
                    {
                        "hooks": [
                            {"type": "command", "command": "tool one"},
                            {"type": "command", "command": command_for("Stop")},
                        ]
                    }
                ]
            }
        },
        indent=2,
    )
    data = json.loads(plan_uninstall(text + "\n").new_text)
    assert data == {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "tool one"}]}]}}


@pytest.mark.parametrize(
    "name", ["other_hooks.json", "no_hooks.json", "foreign_permission_request.json"]
)
def test_uninstall_of_a_file_without_our_entries_changes_nothing(name: str) -> None:
    old = read(name)
    plan = plan_uninstall(old)
    assert not plan.changed and plan.new_text == old


def test_uninstall_leaves_an_already_empty_foreign_structure_alone() -> None:
    old = json.dumps({"hooks": {"Stop": []}}, indent=2) + "\n"
    assert plan_uninstall(old).new_text == old


GENERATED = [
    {},
    {"a": 1},
    {"a": 1, "b": {"c": [1, 2, 3]}},
    {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "x"}]}]}},
    {"hooks": {"Custom": [{"matcher": "m", "hooks": [{"type": "command", "command": "y"}]}]}},
    {"z": None, "hooks": {"PermissionDenied": [{"hooks": [{"type": "command", "command": "q"}]}]}},
    {"note": "café ☕", "list": [], "obj": {}},
]


@pytest.mark.parametrize("data", GENERATED)
@pytest.mark.parametrize("indent", [2, 4, "\t"])
@pytest.mark.parametrize("ascii_only", [False, True])
@pytest.mark.parametrize("newline", [False, True])
def test_install_then_uninstall_is_exact_on_generated_settings(
    data: dict[str, object], indent: int | str, ascii_only: bool, newline: bool
) -> None:
    old = json.dumps(data, indent=indent, ensure_ascii=ascii_only) + ("\n" if newline else "")
    installed = plan_install(old, command_for).new_text
    assert plan_uninstall(installed).new_text == old


# --- format ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "indent", "ensure_ascii", "trailing"),
    [
        ("no_hooks.json", "  ", False, True),
        ("four_space.json", "    ", False, True),
        ("tabs.json", "\t", False, True),
        ("unicode.json", "  ", False, True),
        ("escaped_unicode.json", "  ", True, True),
        ("no_trailing_newline.json", "  ", False, False),
    ],
)
def test_the_format_is_detected_and_canonical(
    name: str, indent: str, ensure_ascii: bool, trailing: bool
) -> None:
    _, fmt = parse(read(name))
    assert fmt == Format(indent, ensure_ascii, trailing, True)


@pytest.mark.parametrize(
    "name",
    [
        "four_space.json",
        "tabs.json",
        "unicode.json",
        "escaped_unicode.json",
        "no_trailing_newline.json",
    ],
)
def test_install_keeps_the_format_of_the_file(name: str) -> None:
    old = read(name)
    new = plan_install(old, command_for).new_text
    assert new.endswith("\n") is old.endswith("\n")
    assert parse(new)[1] == parse(old)[1]


def test_unicode_survives_an_install_with_or_without_escapes() -> None:
    assert "café ☕" in plan_install(read("unicode.json"), command_for).new_text
    assert "\\u00e9" in plan_install(read("escaped_unicode.json"), command_for).new_text


def test_a_file_that_does_not_round_trip_is_rewritten_with_a_note() -> None:
    old = '{"model":"example-model","env":{"A":1}}\n'
    _, fmt = parse(old)
    assert not fmt.canonical
    plan = plan_install(old, command_for)
    assert [n.code for n in plan.notes] == ["formatting_changed"]
    assert json.loads(plan.new_text)["env"] == {"A": 1}


def test_a_non_canonical_file_is_left_alone_when_nothing_changes() -> None:
    old = '{"model":"example-model"}\n'
    plan = plan_uninstall(old)
    assert not plan.changed and plan.new_text == old and plan.notes == ()


def test_a_blank_file_is_an_empty_settings_object() -> None:
    plan = plan_install("", command_for)
    assert plan.changed and set(json.loads(plan.new_text)["hooks"]) == set(EVENTS)
    assert plan.new_text.endswith("\n") and not plan.notes


@pytest.mark.parametrize(
    ("name", "code", "line"),
    [
        ("malformed.json", "malformed", 2),
        ("with_comments.jsonc", "malformed", 2),
        ("duplicate_keys.json", "duplicate_key", None),
    ],
)
def test_invalid_input_is_refused_with_its_line_by_install_and_uninstall(
    name: str, code: str, line: int | None
) -> None:
    with pytest.raises(SettingsError) as install:
        plan_install(read(name), command_for)
    with pytest.raises(SettingsError) as uninstall:
        plan_uninstall(read(name))
    for exc in (install, uninstall):
        assert exc.value.code == code and exc.value.line == line


@pytest.mark.parametrize("text", ["[]", "3", '"x"', "null", "NaN", '{"a": NaN}', '{"a": Infinity}'])
def test_input_that_is_not_a_settings_object_is_refused(text: str) -> None:
    with pytest.raises(SettingsError):
        parse(text)


def test_a_deeply_nested_file_is_refused_not_crashed() -> None:
    with pytest.raises(SettingsError):
        parse("[" * 100_000)


@pytest.mark.parametrize("hooks", ['"x"', "[]", "3"])
def test_a_hooks_value_of_the_wrong_shape_is_refused_and_not_written(hooks: str) -> None:
    text = '{\n  "hooks": ' + hooks + "\n}\n"
    with pytest.raises(SettingsError) as exc:
        plan_install(text, command_for)
    assert exc.value.code == "hooks_shape"
    with pytest.raises(SettingsError):
        plan_uninstall(text)


def test_an_event_value_of_the_wrong_shape_is_refused() -> None:
    with pytest.raises(SettingsError) as exc:
        plan_install('{"hooks": {"Stop": {}}}\n', command_for)
    assert exc.value.code == "hooks_shape"


# --- the rest of the file -------------------------------------------------------------------


@pytest.mark.parametrize("name", CANONICAL)
def test_everything_outside_hooks_is_equal_after_install_and_uninstall(name: str) -> None:
    old = read(name)
    foreign = name == "foreign_permission_request.json"
    installed = plan_install(old, command_for, permission_hook="keep" if foreign else None).new_text
    assert outside_hooks(json.loads(installed)) == outside_hooks(json.loads(old))
    assert outside_hooks(json.loads(plan_uninstall(installed).new_text)) == outside_hooks(
        json.loads(old)
    )


def test_disable_all_hooks_produces_the_note_and_does_not_block() -> None:
    plan = plan_install(read("disable_all_hooks.json"), command_for)
    assert plan.changed and [n.code for n in plan.notes] == ["hooks_disabled"]
    assert json.loads(plan.new_text)["disableAllHooks"] is True


def test_a_diff_names_the_file_and_is_empty_without_a_change() -> None:
    old = read("no_hooks.json")
    diff = unified_diff(old, plan_install(old, command_for).new_text, "settings.json")
    assert diff.startswith("--- a/settings.json\n+++ b/settings.json\n")
    assert unified_diff(old, old, "settings.json") == ""
