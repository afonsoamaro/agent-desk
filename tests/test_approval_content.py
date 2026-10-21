import json

import pytest

from agent_desk.views.approval.content import describe_tool, format_age, format_suggestion


def test_bash_gives_the_command_lines_and_the_description() -> None:
    content = describe_tool("Bash", {"command": "ls -la\npwd", "description": "List files"})
    assert (content.kind, content.body, content.description) == (
        "shell",
        ("ls -la", "pwd"),
        "List files",
    )
    assert content.target is None


def test_bash_without_a_description() -> None:
    assert describe_tool("Bash", {"command": "ls"}).description is None


def test_edit_shows_the_old_lines_then_the_new_lines_and_the_target() -> None:
    content = describe_tool(
        "Edit", {"file_path": "src/a.py", "old_string": "x = 1\ny = 2", "new_string": "x = 3"}
    )
    assert content.kind == "diff" and content.target == "src/a.py"
    assert content.body == ("- x = 1", "- y = 2", "+ x = 3")


def test_write_keeps_every_line_of_the_content() -> None:
    text = "\n".join(f"line {i}" for i in range(40))
    content = describe_tool("Write", {"file_path": "notes.md", "content": text})
    assert content.target == "notes.md"
    assert len(content.body) == 40  # nothing is dropped here: the card scrolls and counts


@pytest.mark.parametrize("tool", ["mcp__tracker__create_issue", "SomethingNew"])
def test_mcp_and_unknown_tools_show_indented_json_that_parses_back(tool: str) -> None:
    tool_input = {"title": "é", "labels": ["a", "b"], "nested": {"k": 1}}
    content = describe_tool(tool, tool_input)
    assert content.kind == "text"
    assert json.loads("\n".join(content.body)) == tool_input
    assert list(json.loads("\n".join(content.body))) == list(tool_input)  # key order kept


@pytest.mark.parametrize(
    ("tool", "tool_input"),
    [
        ("Bash", {}),
        ("Bash", {"command": 5}),
        ("Edit", {"file_path": 3, "old_string": "a", "new_string": "b"}),
        ("Edit", {"file_path": "f"}),
        ("Write", {"file_path": "f"}),
        ("Write", {"content": "c"}),
    ],
)
def test_a_missing_or_wrong_typed_field_falls_back_to_json_without_raising(
    tool: str, tool_input: dict[str, object]
) -> None:
    content = describe_tool(tool, tool_input)
    assert content.kind == "text"
    assert json.loads("\n".join(content.body)) == tool_input


def test_an_input_json_cannot_serialize_does_not_raise() -> None:
    content = describe_tool("Weird", {"x": object()})
    assert content.kind == "text" and content.body


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0, "0s"),
        (59, "59s"),
        (60, "1m"),
        (125, "2m"),
        (3599, "59m"),
        (3600, "1h"),
        (3900, "1h5m"),
        (-5, "0s"),
    ],
)
def test_format_age(seconds: int, expected: str) -> None:
    assert format_age(seconds) == expected


def test_an_add_rules_suggestion_is_shown_verbatim_with_its_destination() -> None:
    lines = format_suggestion(
        {
            "type": "addRules",
            "rules": [{"toolName": "Bash", "ruleContent": "pnpm test:*"}],
            "behavior": "allow",
            "destination": "localSettings",
        },
        "en",
    )
    assert lines == ("allow  Bash(pnpm test:*)", "→ local settings")


def test_a_rule_without_content_names_the_whole_tool_and_destination_is_localized() -> None:
    suggestion = {
        "type": "addRules",
        "rules": [{"toolName": "Read"}],
        "behavior": "allow",
        "destination": "userSettings",
    }
    assert format_suggestion(suggestion, "pt-BR") == (
        "allow  Read",
        "→ configurações do usuário",
    )


def test_other_suggestion_types_get_a_safe_generic_line() -> None:
    assert format_suggestion({"type": "setMode", "mode": "acceptEdits"}, "en") == (
        "mode  acceptEdits",
    )
    assert format_suggestion({"type": "addDirectories", "directories": ["/a", "/b"]}, "en") == (
        "+ /a",
        "+ /b",
    )
    assert format_suggestion({"type": "somethingNew"}, "en") == ("somethingNew",)
    assert format_suggestion({}, "en") == ("None",)
    assert format_suggestion({"type": "addRules", "rules": "oops"}, "en") == ("addRules",)


def test_crlf_in_a_command_is_one_line_break() -> None:
    assert describe_tool("Bash", {"command": "a\r\nb"}).body == ("a", "b")


def test_a_lone_cr_is_kept_for_the_renderer_to_make_visible() -> None:
    assert describe_tool("Bash", {"command": "a\rb"}).body == ("a\rb",)


@pytest.mark.parametrize("bad", [None, 5, "x", ["a"]])
def test_a_tool_input_that_is_not_a_mapping_does_not_raise(bad: object) -> None:
    content = describe_tool("Bash", bad)  # type: ignore[arg-type]
    assert content.kind == "text" and content.body == (repr(bad),)
