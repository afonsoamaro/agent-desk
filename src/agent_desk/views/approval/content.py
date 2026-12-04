"""Turn a raw tool input into what the approval card shows. Pure; never raises."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from agent_desk.core.events import offerable
from agent_desk.i18n import t
from agent_desk.views.approval.model import ApprovalModel, BodyKind

__all__ = [
    "build_model",
    "describe_tool",
    "format_age",
    "format_suggestion",
    "offerable",
    "project_label",
]

_DESTINATIONS = {
    "session": "approval.dest.session",
    "localSettings": "approval.dest.localSettings",
    "projectSettings": "approval.dest.projectSettings",
    "userSettings": "approval.dest.userSettings",
}


@dataclass(frozen=True, slots=True)
class ToolContent:
    kind: BodyKind
    body: tuple[str, ...]
    description: str | None = None
    target: str | None = None
    extras: tuple[str, ...] = ()  # every input field the card does not already show


def _json_lines(tool_input: Mapping[str, object]) -> tuple[str, ...]:
    try:
        return tuple(json.dumps(tool_input, indent=2, ensure_ascii=False).split("\n"))
    except TypeError, ValueError:
        return (repr(tool_input),)


def _str(tool_input: Mapping[str, object], name: str) -> str | None:
    value = tool_input.get(name)
    # CRLF is one line break; a lone CR is left for the renderer to show as `^M`
    return value.replace("\r\n", "\n") if isinstance(value, str) else None


_KNOWN = {
    "Bash": frozenset({"command", "description"}),
    "Edit": frozenset({"file_path", "old_string", "new_string"}),
    "Write": frozenset({"file_path", "content"}),
}


def _extras(tool_name: str, tool_input: Mapping[str, object]) -> tuple[str, ...]:
    """`key: value` for every field outside the known set: options like `timeout`,
    `run_in_background`, `replace_all` or `dangerouslyDisableSandbox` change what an approval
    means, so they are shown, never dropped."""
    known = _KNOWN.get(tool_name, frozenset())
    lines: list[str] = []
    for key, value in tool_input.items():
        if key in known:
            continue
        try:
            shown = json.dumps(value, ensure_ascii=False)
        except TypeError, ValueError:
            shown = repr(value)
        lines.append(f"{key}: {shown}")
    return tuple(lines)


def describe_tool(tool_name: str, tool_input: Mapping[str, object]) -> ToolContent:
    """Shell commands as lines, edits as `-`/`+` lines, everything else as indented JSON."""
    if not isinstance(tool_input, Mapping):  # the contract says Mapping; never trust it
        return ToolContent("text", (repr(tool_input),))
    fallback = ToolContent("text", _json_lines(tool_input))
    if tool_name == "Bash":
        command = _str(tool_input, "command")
        if command is None:
            return fallback
        return ToolContent(
            "shell",
            tuple(command.split("\n")),
            description=_str(tool_input, "description"),
            extras=_extras(tool_name, tool_input),
        )
    if tool_name == "Edit":
        path = _str(tool_input, "file_path")
        old, new = _str(tool_input, "old_string"), _str(tool_input, "new_string")
        if path is None or old is None or new is None:
            return fallback
        body = tuple(f"- {line}" for line in old.split("\n")) + tuple(
            f"+ {line}" for line in new.split("\n")
        )
        return ToolContent("diff", body, target=path, extras=_extras(tool_name, tool_input))
    if tool_name == "Write":
        path, content = _str(tool_input, "file_path"), _str(tool_input, "content")
        if path is None or content is None:
            return fallback
        return ToolContent(
            "text",
            tuple(content.split("\n")),
            target=path,
            extras=_extras(tool_name, tool_input),
        )
    return fallback


def project_label(cwd: str) -> str:
    """The project folder name, which is how a person tells sessions apart."""
    return Path(cwd).name or cwd


def format_age(seconds: int) -> str:
    """`45s`, `2m`, `1h5m`: compact, and the units read the same in every supported locale."""
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    hours, minutes = divmod(seconds // 60, 60)
    return f"{hours}h{minutes}m" if minutes else f"{hours}h"


def build_model(
    index: int,
    count: int,
    session_label: str,
    age_seconds: int,
    tool_name: str,
    tool_input: Mapping[str, object],
    scroll: int = 0,
) -> ApprovalModel:
    """The model for one request: the raw tool input goes through the real formatter."""
    content = describe_tool(tool_name, tool_input)
    return ApprovalModel(
        index=index,
        count=count,
        session_label=session_label,
        age_seconds=age_seconds,
        tool_name=tool_name,
        kind=content.kind,
        body=content.body,
        description=content.description,
        target=content.target,
        extras=content.extras,
        scroll=scroll,
    )


def _destination(suggestion: Mapping[str, object], loc: str | None) -> str | None:
    destination = suggestion.get("destination")
    key = _DESTINATIONS.get(destination) if isinstance(destination, str) else None
    return f"→ {t(key, loc)}" if key else None


def _rule(rule: object, behavior: object) -> str:
    if not isinstance(rule, dict):
        return "?"
    tool = rule.get("toolName")
    content = rule.get("ruleContent")
    label = f"{tool}({content})" if isinstance(content, str) else str(tool)
    return f"{behavior}  {label}" if isinstance(behavior, str) else label


def format_suggestion(suggestion: Mapping[str, object], loc: str | None = None) -> tuple[str, ...]:
    """The suggested permission update, shown verbatim, plus where it would be written."""
    kind = suggestion.get("type")
    rules, directories = suggestion.get("rules"), suggestion.get("directories")
    if kind == "addRules" and isinstance(rules, list):
        lines = [_rule(rule, suggestion.get("behavior")) for rule in rules]
    elif kind == "setMode":
        lines = [f"mode  {suggestion.get('mode')}"]
    elif kind == "addDirectories" and isinstance(directories, list):
        lines = [f"+ {directory}" for directory in directories]
    else:
        lines = [str(kind)]
    destination = _destination(suggestion, loc)
    return (*lines, destination) if destination else tuple(lines)
