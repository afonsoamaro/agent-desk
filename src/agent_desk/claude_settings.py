"""The editing rules for the Claude Code settings file: text in, text out, nothing else.

No file, terminal or environment is touched here, so every rule that can go wrong in an install
is tested against plain strings. The flow that reads files, asks and writes is
`agent_desk.install_hooks`.

A settings file decides what runs before every tool call, so this layer refuses what it cannot
parse exactly (invalid JSON, duplicate keys, an unexpected shape) and never carries a guess
into the file. Claude Code reads strict JSON: a comment or a trailing comma is a syntax error
for it too, and is refused here for the same reason.

An entry is ours when its command splits into an executable named `agent-desk` and the
arguments `hook <Event>`, with a known event. Nothing else is added to the entry as a marker:
the documentation does not say whether an unknown field in a handler is accepted.
"""

import copy
import difflib
import json
import os
import shlex
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, Literal

type Json = Any

# The events the tool registers, in the order they are added.
EVENTS = (
    "PermissionRequest",
    "PostToolUse",
    "PermissionDenied",
    "Notification",
    "Stop",
    "SessionStart",
    "SessionEnd",
)
# A pending approval can wait for the owner, so the entry says so instead of relying on a default.
PERMISSION_TIMEOUT = 600
_PERMISSION = "PermissionRequest"
_INDENTS = ("  ", "    ", "\t")

PermissionChoice = Literal["keep", "skip"]


class SettingsError(ValueError):
    """The text cannot be edited safely. `code` is a catalog key suffix, `line` is 1-based."""

    def __init__(self, code: str, line: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.line = line


class _DuplicateKey(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Format:
    """How the file was written. `canonical` is True when dumping the parsed data with these
    settings reproduces the text byte for byte, so an edit changes only what was edited."""

    indent: str
    ensure_ascii: bool
    trailing_newline: bool
    canonical: bool


@dataclass(frozen=True, slots=True)
class Note:
    """Something to tell the owner before they confirm. `code` is a catalog key suffix."""

    code: str


@dataclass(frozen=True, slots=True)
class Plan:
    new_text: str
    changed: bool
    notes: tuple[Note, ...]
    foreign_permission_hooks: tuple[str, ...]


def _no_duplicates(pairs: list[tuple[str, Json]]) -> dict[str, Json]:
    seen: dict[str, Json] = {}
    for key, value in pairs:
        if key in seen:
            raise _DuplicateKey(key)
        seen[key] = value
    return seen


def _reject_constant(name: str) -> Json:
    raise SettingsError("malformed")  # NaN and Infinity are not JSON


def _load(text: str) -> dict[str, Json]:
    try:
        data = json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_reject_constant)
    except json.JSONDecodeError as exc:
        raise SettingsError("malformed", exc.lineno) from None
    except _DuplicateKey:
        raise SettingsError("duplicate_key") from None
    except RecursionError:
        raise SettingsError("malformed") from None
    if not isinstance(data, dict):
        raise SettingsError("not_object")
    return data


def dump(data: dict[str, Json], fmt: Format) -> str:
    text = json.dumps(data, indent=fmt.indent, ensure_ascii=fmt.ensure_ascii)
    return text + "\n" if fmt.trailing_newline else text


def _guess_indent(text: str) -> str:
    for line in text.splitlines()[1:]:
        if line.startswith("\t"):
            return "\t"
        spaces = len(line) - len(line.lstrip(" "))
        if spaces:
            return "    " if spaces == 4 else "  "
    return "  "


def parse(text: str) -> tuple[dict[str, Json], Format]:
    """Parse a settings file and detect how it was written. A blank text is an empty object."""
    trailing = text.endswith("\n")
    if not text.strip():
        return {}, Format("  ", False, True, True)
    data = _load(text)
    for ensure_ascii in (False, True):
        for indent in _INDENTS:
            fmt = Format(indent, ensure_ascii, trailing, True)
            if dump(data, fmt) == text:
                return data, fmt
    escaped = text.isascii() and "\\u" in text
    return data, Format(_guess_indent(text), escaped, trailing, False)


def is_ours(command: str) -> str | None:
    """The event a command is registered for when it is ours, else None.

    Exactly `<path>/agent-desk hook <Event>`: an extra argument, a chained command or an
    executable that only ends in the name (`agent-desk-old`) is somebody else's.
    """
    try:
        parts = shlex.split(command)
    except ValueError:
        return None
    if len(parts) != 3 or parts[1] != "hook" or parts[2] not in EVENTS:
        return None
    return parts[2] if os.path.basename(parts[0]) == "agent-desk" else None


def _hooks_of(data: dict[str, Json], *, strict: bool) -> dict[str, Json] | None:
    hooks = data.get("hooks")
    if hooks is None:
        return None
    if not isinstance(hooks, dict):
        if strict:
            raise SettingsError("hooks_shape")
        return None
    return hooks


def _handlers(groups: Json) -> Iterable[tuple[dict[str, Json], dict[str, Json]]]:
    """(group, handler) pairs of one event; anything that is not a dict is skipped."""
    if not isinstance(groups, list):
        return
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
            continue
        for handler in group["hooks"]:
            if isinstance(handler, dict):
                yield group, handler


def _label(handler: dict[str, Json]) -> str:
    command = handler.get("command")
    if isinstance(command, str):
        return command
    return f"({handler.get('type', 'unknown')} handler)"


def foreign_permission_hooks(data: dict[str, Json]) -> list[str]:
    """Every `PermissionRequest` handler that is not ours, as its command (or a type label).

    The tool cannot tell a status notifier from an approver, so any of them counts: two
    approvers waiting on the same prompt is the situation to avoid.
    """
    hooks = _hooks_of(data, strict=False)
    if hooks is None:
        return []
    return [
        _label(handler)
        for _, handler in _handlers(hooks.get(_PERMISSION))
        if is_ours(_label(handler)) != _PERMISSION
    ]


def _notes(data: dict[str, Json], fmt: Format, rewritten: bool) -> tuple[Note, ...]:
    notes: list[Note] = []
    if data.get("disableAllHooks") is True:
        notes.append(Note("hooks_disabled"))
    if rewritten and not fmt.canonical:
        notes.append(Note("formatting_changed"))
    return tuple(notes)


def plan_install(
    text: str,
    command_for: Callable[[str], str],
    events: Iterable[str] = EVENTS,
    permission_hook: PermissionChoice | None = None,
) -> Plan:
    """The file as it would be after installing our entries.

    `command_for(event)` gives the command to register, so this layer never looks at the disk.
    When a foreign `PermissionRequest` hook exists in this text, `permission_hook` must say
    what to do: `keep` installs ours next to it, `skip` leaves `PermissionRequest` alone.
    """
    data, fmt = parse(text)
    foreign = tuple(foreign_permission_hooks(data))
    wanted = [e for e in events if e in EVENTS]
    if _PERMISSION in wanted:
        if foreign and permission_hook is None:
            raise SettingsError("permission_choice")
        if permission_hook == "skip":
            wanted.remove(_PERMISSION)
    edited = copy.deepcopy(data)
    hooks = _hooks_of(edited, strict=True)
    if hooks is None:
        hooks = {}
    for event in wanted:
        _install_event(hooks, event, command_for(event))
    if hooks and "hooks" not in edited:
        edited["hooks"] = hooks
    changed = edited != data
    new_text = dump(edited, fmt) if changed else text
    return Plan(new_text, changed, _notes(data, fmt, changed), foreign)


def _install_event(hooks: dict[str, Json], event: str, command: str) -> None:
    groups = hooks.get(event)
    if groups is None:
        groups = hooks[event] = []
    if not isinstance(groups, list):
        raise SettingsError("hooks_shape")
    found = False
    for _, existing in _handlers(groups):
        if is_ours(_label(existing)) == event:
            found = True
            if existing.get("command") != command:
                existing["command"] = command  # the tool moved: update in place
    if found:
        return
    entry: dict[str, Json] = {"type": "command", "command": command}
    if event == _PERMISSION:
        entry["timeout"] = PERMISSION_TIMEOUT
    groups.append({"hooks": [entry]})


def plan_uninstall(text: str) -> Plan:
    """The file without our entries; groups, events and `hooks` that this emptied go with them."""
    data, fmt = parse(text)
    edited = copy.deepcopy(data)
    hooks = _hooks_of(edited, strict=True)
    if hooks is not None:
        for event in [e for e in hooks if e in EVENTS]:
            groups = hooks[event]
            if not isinstance(groups, list):
                continue
            kept: list[Json] = []
            for group in groups:
                if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                    kept.append(group)
                    continue
                handlers = [
                    h
                    for h in group["hooks"]
                    if not (isinstance(h, dict) and is_ours(_label(h)) == event)
                ]
                if len(handlers) == len(group["hooks"]):
                    kept.append(group)
                elif handlers:
                    group["hooks"] = handlers
                    kept.append(group)
            if len(kept) == len(groups):
                continue
            if kept:
                hooks[event] = kept
            else:
                del hooks[event]
        if not hooks and data.get("hooks"):
            del edited["hooks"]
    changed = edited != data
    new_text = dump(edited, fmt) if changed else text
    return Plan(new_text, changed, _notes(data, fmt, changed), ())


def unified_diff(old: str, new: str, name: str) -> str:
    """A unified diff of the exact bytes to be written (empty when nothing changes)."""
    return "".join(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=f"a/{name}",
            tofile=f"b/{name}",
        )
    )
