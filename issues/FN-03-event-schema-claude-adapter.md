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

---

# Implementation Plan

## Prerequisites
- FN-01 is `done` and merged: `core/registry.py`, `agents/__init__.py` and the test layout (`tests/__init__.py`, `tests/plugins/`) exist.
- Re-verify on PyPI before pinning: `jsonschema` (4.26.0 when planned) and `types-jsonschema` (stubs, needed by mypy strict). Both go in `[dependency-groups] dev`, not in runtime dependencies: the adapter validates by hand, only tests use a JSON Schema validator.
- Fetch the hook reference with `curl -sL https://code.claude.com/docs/en/hooks.md -o <scratchpad>/hooks.md`, never with WebFetch (the registry records that a summarizer got the hooks doc wrong). Sections to read: "Common input fields", `PermissionRequest input` and `decision control`, "Permission update entries", `PostToolUse input`, `PermissionDenied input`, `Notification input`, `Stop input`, `SessionStart input`, `SessionEnd input`. The fixtures are derived from the JSON examples in those sections (see Architecture Decisions).

## Reusable Code Found
- `src/agent_desk/agents/__init__.py`: the package where the adapter lives (entry-point group `agent_desk.agents`). The adapter is not registered as an entry point in this issue.
- `src/agent_desk/core/registry.py` and `core/views.py`: the style for small typed modules in `core/` (module docstring, `Protocol` or dataclass, no I/O).
- `tests/test_registry.py`, `tests/test_paths.py`: test style (typed functions, `pytest.mark.parametrize`, no classes).
- Nothing exists for events or hashing yet; no duplicate to avoid.

## Knowledge Registry
- registro: `~/.claude/knowledge/claude-code.md`, entries "Hook `PermissionRequest` que bloqueia não esconde o prompt do terminal, e a resposta no terminal não cancela o hook" (why `permission_resolved` comes from `PostToolUse`/`PermissionDenied`/`Stop`, not from the hook returning) and "O `allow` de um hook `PermissionRequest` passa por cima de regra `ask`" (why `allow` output is built in exactly one place).
- registro: same file, the WebFetch-summarizes-hooks-wrong entry: fetch the doc with `curl`.
- registro: `~/Code/afonsoamaro/.claude/knowledge/python-runtime.md` (regex and untrusted-text entries): payloads are untrusted input; no regex over `tool_input`.
- Implementers read `~/.claude/docs/git.md` (no commit without asking).

## Architecture Decisions
- **Layout.** Schema files at the repo root, `schema/v1/event.json` and `schema/v1/decision.json` (JSON Schema draft 2020-12, with `$schema` and `$id`). They are not packaged in the wheel: they are the language-neutral contract, read by tests from the repo root. Python mirrors them in `core/events.py`. The adapter is `agents/claude_code.py`.
- **Event schema shape: `oneOf` of seven objects, each with `"kind": {"const": "<kind>"}`**, all with `additionalProperties: false`. Reason: a const discriminator is what code generators in other languages turn into tagged unions; `if/then` blocks are not reliably supported by them. Common required fields on every kind: `kind`, `agent`, `session_id`, `cwd`, `ts`. `ts` is an RFC 3339 UTC string (`format: date-time`).
- **Kind-specific fields:**
  - `permission_requested`: required `request_key`, `tool_name`, `tool_input` (object); `suggestions` is an array of objects or `null` (Claude Code sends `null` or omits it; the adapter always emits the key, `null` when absent).
  - `permission_resolved`: required `request_key`, `by` (`console` | `terminal` | `source`). `tool_name` optional string.
  - `session_started`: optional `source` string. `session_ended`: optional `reason` string.
  - `session_idle`, `stopped`: no extra fields.
  - `needs_input`: optional `message` string.
- **Python mirror.** One frozen `slots` dataclass `Event` in `core/events.py` with `kind: EventKind` (a `Literal` of the seven names), the common fields, and the optional fields above defaulting to `None`. `Event.to_dict()` drops the `None` fields except `suggestions` on `permission_requested`, so the dict validates against the schema. `Ignored(reason: str)` is a second frozen dataclass. `Decision` is a frozen dataclass: `request_key: str`, `behavior: Literal["allow","deny","pass"]`, `by: Literal["console","source"]`, `message: str | None`, `updated_permissions: list[dict[str, object]] | None`. No `pydantic`, no codegen: the tests prove the mirror and the schema agree.
- **`ts` is passed in, not read.** The adapter is pure: `parse_hook(event_name, raw, *, now)` takes `now: datetime` (timezone-aware, UTC). The daemon (FN-04) supplies the clock. Claude Code payloads carry no timestamp.
- **Request key.** `f"{session_id}:{tool_name}:{digest}"` where `digest` is the first 16 hex characters of the SHA-256 of `json.dumps(tool_input, sort_keys=True, separators=(",", ":"), ensure_ascii=False)` encoded as UTF-8. `PostToolUse` and `PermissionDenied` are keyed the same way from their own `tool_input`, so an unmodified call yields the same key. A known limit, documented in the module docstring: if a decision rewrote the input (`updatedInput`, not used in v1), the key would differ, and the queue clears it on `Stop` instead (FN-05).
- **Mapping table (final).**

  | Claude Code event | Result |
  |---|---|
  | `PermissionRequest` | `permission_requested` |
  | `PostToolUse` | `permission_resolved`, `by="terminal"` |
  | `PermissionDenied` | `permission_resolved`, `by="terminal"` |
  | `Notification` / `idle_prompt` | `session_idle` |
  | `Notification` / `agent_needs_input` | `needs_input` (`message`) |
  | `Notification` / `permission_prompt` | `needs_input` (`message`) |
  | `Notification` / any other type | `Ignored("unsupported_notification")` |
  | `Stop` | `stopped` |
  | `SessionStart` | `session_started` (`source`) |
  | `SessionEnd` | `session_ended` (`reason`) |
  | anything else | `Ignored("unknown_event")` |

  Two choices beyond the issue text, called out here so they are reviewed at the checkpoint: (1) `permission_prompt` maps to `needs_input` rather than being dropped, because sandboxed network requests skip `PermissionRequest` and this notification (about six seconds late) is then the only signal; FN-05 must not show both for the same session (a pending `permission_requested` wins). (2) `PostToolUse` fires for every tool call, not only for ones that had a request; the adapter always emits `permission_resolved` and the queue ignores keys it does not hold. `by="terminal"` here means "not answered by agent-desk"; the queue knows better from its own state.
- **`event_name` argument vs payload.** `parse_hook(event_name, raw, ...)`: `event_name` is the CLI argument (`agent-desk hook <event>`). If the payload's `hook_event_name` is present and disagrees, return `Ignored("event_mismatch")`. If the payload lacks it, trust the argument.
- **Never raises.** The public functions wrap the body in one `try/except Exception` and return `Ignored("internal_error")` as a last resort; deliberate paths return specific reasons: `not_json`, `not_an_object`, `too_large` (raw longer than 8 MiB), `unknown_event`, `unsupported_notification`, `event_mismatch`, `missing_field:<name>`, `bad_type:<name>`. `RecursionError` from a deeply nested payload falls into the last resort. **`Ignored.reason` never contains payload content** (tool input can hold secrets, and the reason ends up in logs).
- **Decision output (`render_decision(decision) -> str`).** `allow` → `{"hookSpecificOutput":{"hookEventName":"PermissionRequest","decision":{"behavior":"allow"}}}`, plus `"updatedPermissions": [...]` inside `decision` only when `updated_permissions` is set. `deny` → `behavior: "deny"` and `message` (default `"Denied from agent-desk."` when `None`; a constant English string, it is addressed to the model, not the user). `pass` → `""` exactly (empty string, no newline). Built with `json.dumps(..., separators=(",", ":"))`, never string concatenation. `updated_permissions` is ignored for `deny` and `pass`.
- **`decision.json` schema** describes the `Decision` object the daemon hands around (fields above), with `if`-free structure: `behavior` enum, `by` enum, `message` and `updated_permissions` optional.
- **Fixtures are derived from the documentation, not captured.** The JSON examples in the hooks reference are the source; each fixture is adapted to a realistic scenario and keeps the documented field names. State this in `tests/fixtures/claude/README.md` (one paragraph) so a reader knows they are not recordings. When a real capture is available later, it replaces or joins them.

## Files to Create
| File | Purpose |
|------|---------|
| `schema/v1/event.json` | Neutral event contract |
| `schema/v1/decision.json` | Neutral decision contract |
| `src/agent_desk/core/events.py` | `EventKind`, `Event`, `Ignored`, `Decision`, `to_dict` |
| `src/agent_desk/agents/claude_code.py` | `parse_hook`, `render_decision`, `request_key` |
| `tests/fixtures/claude/README.md` | Where the fixtures come from |
| `tests/fixtures/claude/<name>.payload.json` and `<name>.event.json` | One pair per case (list below) |
| `tests/test_events.py` | Schema validity and schema ↔ dataclass agreement |
| `tests/test_claude_adapter.py` | Mapping, round trips, malformed input |

### Fixture cases (payload + golden event, `ts` fixed to `2026-01-02T03:04:05Z`)
- `permission_request_bash` (documented example, `rm -rf node_modules`, with one `addRules` suggestion)
- `permission_request_null_suggestions` (same call with `"permission_suggestions": null`)
- `permission_request_no_suggestions_key` (field absent)
- `post_tool_use_bash` (same `tool_input` as the first, so the key matches; includes `tool_use_id` and `tool_response`)
- `permission_denied_bash` (same `tool_input`; `reason` present)
- `notification_permission_prompt`, `notification_idle_prompt`, `notification_agent_needs_input`
- `stop` (with `stop_hook_active`, `last_assistant_message`, `background_tasks: []`, `session_crons: []`)
- `session_start` (`source: "startup"`), `session_end` (`reason: "other"`)

### src/agent_desk/agents/claude_code.py
- Constants: `AGENT = "claude-code"`, `MAX_RAW = 8 * 1024 * 1024`.
- `request_key(session_id, tool_name, tool_input) -> str` as decided, public so FN-05 and tests can use it.
- `parse_hook(event_name: str, raw: str | bytes, *, now: datetime) -> Event | Ignored`. Decode bytes as UTF-8 (a decode error → `Ignored("not_json")`), `json.loads`, require `dict`. Pull `session_id` and `cwd` as required strings (empty string is a valid `cwd`? No: both must be non-empty strings, else `missing_field:<name>`). `ts` = `now.astimezone(UTC)` formatted `%Y-%m-%dT%H:%M:%SZ`.
- `render_decision(decision: Decision) -> str`.
- Type narrowing by hand, no `Any` leaking out: use `isinstance` checks and small helpers (`_str`, `_obj`).

## Files to Modify
| File | Changes |
|------|---------|
| `pyproject.toml` | Add `jsonschema` and `types-jsonschema` to the `dev` dependency group, pinned with `==` |
| `uv.lock` | Regenerated |
| `README.md` | New "Event schema" section: where the schema lives, that it is versioned by path (`schema/v1/`), how another language generates types from it, and the mapping table |

## Data Requirements
None (JSON files only).

## Testing Strategy
- `test_events.py`: both schema files pass `Draft202012Validator.check_schema`; the set of `kind` consts in `event.json` equals the `EventKind` literal's arguments (`typing.get_args`); for one minimal `Event` per kind, `to_dict()` validates; an event with an unknown field or missing required field is rejected by the schema; `permission_requested` serializes `suggestions` as `null` when absent.
- `test_claude_adapter.py`, parametrized over the fixture pairs: parse → `to_dict()` equals the golden event, and the golden event validates against `event.json`.
  - Request keys: `permission_request_bash`, `post_tool_use_bash` and `permission_denied_bash` produce the same `request_key`; a different command produces a different key; key order inside `tool_input` does not change the key.
  - Round trips for `allow`, `deny`, `pass`: payload → event → `Decision` built from `event.request_key` → `render_decision` → parsed JSON equals the documented shape. `pass` → `render_decision(...) == ""`. `allow` with `updated_permissions` echoes the fixture's suggestion; `deny` without a message carries the default; `updated_permissions` on `deny` is dropped.
  - `permission_request_null_suggestions` and `_no_suggestions_key` both give `suggestions is None`.
  - Never raises: parametrized hostile inputs: empty string, `"null"`, `"[]"`, `"{"`, invalid UTF-8 bytes, a JSON number, `{}`, `session_id` of wrong type, `tool_input` as a string, a 9 MiB string, 5000-level nested JSON (recursion), an unknown event name, a `hook_event_name` that disagrees. Each returns `Ignored` with a reason from the documented list, and **no reason contains a marker string placed in the payload** (assert a secret-looking marker is absent from `Ignored.reason`).
  - Unsupported notification type returns `Ignored("unsupported_notification")`.
- `pass` produces empty stdout: also covered through the CLI later (FN-04); here the function-level assertion is the criterion.

## Implementation Order
Riskiest first: the contract and the real field names.
1. Fetch `hooks.md` with `curl`; write the fixture payloads from its JSON examples, then `schema/v1/event.json` and `decision.json`.
2. `core/events.py` (types, `to_dict`), the dev dependencies in `pyproject.toml`, `uv lock && uv sync --frozen`, golden `*.event.json` files, `tests/test_events.py`.
3. **Checkpoint:** run `check` once here (contract fixed). Stop and show the user the two schema files and the mapping table before continuing.
4. `agents/claude_code.py` (`request_key`, `parse_hook`, `render_decision`).
5. `tests/test_claude_adapter.py`.
6. README section; fixtures README.
7. `check` once more at delivery.

## Security Considerations
- Hook payloads are untrusted input: size cap, strict type checks, no `eval`, no regex over `tool_input`, no payload content in `Ignored.reason` or any log line. The adapter does not log at all.
- The adapter is the one place that builds the `allow` output; keep it that way (the daemon is a real approver, per the registry). `allow` is only ever produced from a `Decision` object, never from a payload.
- `updated_permissions` is passed through verbatim from the `Decision`; deciding which suggestions may be echoed (and the two-step confirmation) is FN-12, not here. Add a one-line comment in `render_decision` saying so.
- The schema files become public API when the repository opens: no private names, no local paths in `$id` or descriptions.

## Pattern to Copy
- `src/agent_desk/core/registry.py`: module docstring, typed pure functions, a module-level logger only where logging happens (not here). `tests/test_registry.py` for parametrized tests with typed arguments.

## Verification
- Command: `make check` (lint, `mypy --strict src tests`, pytest, `uv build` green; new tests number at least 40).
- Command: `uv run python -c "import json,pathlib; [json.loads(p.read_text()) for p in pathlib.Path('schema/v1').glob('*.json')]"` exits 0 (the files are plain JSON).
- Command: `uv run pytest tests/test_claude_adapter.py -q -k "never_raises or round_trip or request_key"` all pass.
- Command: `git ls-files schema tests/fixtures/claude | wc -l` is at least 25.

## Out of Scope
- No socket, daemon, `hook` subcommand behavior or stdin reading (FN-04). The CLI stub stays a stub.
- No queue, de-duplication or timeout logic (FN-05); no decision log.
- No `AskUserQuestion`, `PreToolUse`, subagent or any other Claude Code event.
- No `updatedInput`, `interrupt`, or `retry` in the output.
- No entry-point registration of the adapter in `pyproject.toml`.
- No code generation tooling or generated files for other languages.
- Do not change existing modules beyond the files listed.

## Checkpoint
- `Checkpoint: sim` after step 3 (schema files, event types and golden fixtures fixed). Run `check` once there, then pause for the user to review the schema and the mapping table.
