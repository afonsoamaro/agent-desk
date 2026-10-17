# [FN-03] Neutral event schema and the Claude Code adapter

## Type
Functional · contract

## Description
Define the agent-neutral event and decision schema that everything downstream consumes, and the adapter that converts Claude Code hook payloads into it and decisions back into hook output. Pure functions, no I/O.

## Requirements
- JSON Schema files, versioned (`schema/v1/event.json`, `schema/v1/decision.json`), with Python types generated or mirrored and validated in tests. Other languages must be able to generate types from these files.
- Event kinds: `permission_requested`, `permission_resolved` (with `by`: `console` | `terminal` | `source`), `session_started`, `session_ended`, `session_idle`, `needs_input`, `stopped`. Each carries `agent`, `session_id`, `cwd`, `ts`, and kind-specific fields (`tool_name`, `tool_input`, `suggestions`).
- Claude Code mapping:
  - `PermissionRequest` → `permission_requested` (`tool_name`, `tool_input`, `permission_suggestions` → `suggestions`). It has no `tool_use_id`, so the adapter derives a request key from session, tool name and a hash of the input.
  - `PostToolUse` and `PermissionDenied` with the same key → `permission_resolved` by `terminal` (or whoever answered first).
  - `Notification` (`permission_prompt`, `idle_prompt`, `agent_needs_input`), `Stop`, `SessionStart`, `SessionEnd` → their kinds.
- Decision → hook output: `allow` → `{"hookSpecificOutput":{"hookEventName":"PermissionRequest","decision":{"behavior":"allow"}}}` (with `updatedPermissions` only for a confirmed "always allow"); `deny` → `behavior: "deny"` with a `message`; `pass` → no output at all.
- Unknown events and malformed payloads map to an `ignored` result with a reason, never an exception.

## Acceptance Criteria
- [ ] Schema files exist and every example payload in `tests/fixtures/claude/` validates
- [ ] Fixtures cover each mapped event, including a `PermissionRequest` with `permission_suggestions: null`
- [ ] Round trip tests: payload → event → decision → hook output for allow, deny and pass
- [ ] `pass` produces empty stdout
- [ ] Malformed input never raises
- [ ] `make check` green

## Dependencies
- FN-01

## Checkpoint
sim: this is the shared contract every adapter, view and plugin reads.
