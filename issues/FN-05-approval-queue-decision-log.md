# [FN-05] Approval queue and decision log

## Type
Functional

## Description
The queue holds pending permission requests across sessions, oldest first, and records every resolution to a decision log. This is the logic behind the approval view; pure and fully testable.

## Requirements
- Ordered oldest first; operations: `add`, `resolve(key, decision, by)`, `head`, `next`, `previous`, `count`.
- Resolution sources: `console` (pad or virtual display), `source` (a decision-source plugin), `terminal` (inferred from `PostToolUse` / `PermissionDenied` / `Stop`).
- First resolution wins; any later one for the same key is ignored and logged as `late`.
- Ending a session (`SessionEnd`) drops its pending requests as `abandoned`.
- Leave to terminal (`cancel`) removes the request from the queue and answers the hook with `pass`; it is logged as `deferred`.
- Decision log: JSONL in the data dir, one line per resolution: `ts`, `agent`, `session_id`, `cwd`, `tool_name`, a hash of the input (never the raw command), `decision`, `by`, `latency_ms`. Rotated by month.

## Acceptance Criteria
- [ ] Ordering, navigation and first-wins covered by unit tests, including a late console answer after a terminal answer
- [ ] `SessionEnd` and `cancel` behave as described
- [ ] The log never contains the raw tool input (test)
- [ ] Log rotation by month tested with a frozen clock
- [ ] `make check` green

## Dependencies
- FN-04

---

# Implementation Plan

## Prerequisites
- FN-04 is `done` and merged. Work on a new branch `feat/FN-05-approval-queue` from `main`.
- This issue builds on `daemon/broker.py` (pending requests, the single `decide` door) and `daemon/server.py` (routing). It does not touch the wire protocol, the transport or the hook.
- Tests must never write to the real data directory: every test passes an explicit temporary `data_dir` (the helper in `tests/daemon_helpers.py` does it by default after this issue).

## Reusable Code Found
- `daemon/broker.py`: `Broker` already keeps pending requests in arrival order (oldest first), enforces first-resolution-wins (`decide` returns `False` once completed), tells apart console/source decisions from system releases, and reports every completion through a callback `(pending, outcome, released_by)`. The queue is a thin layer on top, not a second implementation of that logic.
- `core/events.py` and `agents/claude_code.py`: the canonical JSON + SHA-256 digest of a tool input lives inline in `request_key`. The log needs the same digest, so it moves to one shared function (see Architecture Decisions) instead of being copied.
- `paths.py`: `data_dir()` is where the log goes.
- `daemon/server.py`: `Daemon._route` and `_permission` already call the broker for every case the issue lists (terminal event, `Stop`, `SessionEnd`, timeout, hook gone). Those calls move to queue methods.
- `tests/daemon_helpers.py`: `RunningDaemon`, `short_dir`. `tests/test_broker.py`: style of async broker tests (`asyncio.run(body())`).

## Knowledge Registry
- registro: `~/.claude/knowledge/claude-code.md`, "Hook `PermissionRequest` que bloqueia não esconde o prompt do terminal, e a resposta no terminal não cancela o hook": a resolution coming from the terminal is inferred from `PostToolUse` / `PermissionDenied` / `Stop`, never from the hook returning.
- registro: portfolio `CLAUDE.md`, "Segurança": no secret or raw command in logs; `tool_input` is user content.
- Implementers read `~/.claude/docs/git.md` (commits happen after verification, with the user's standing OK for local commit and merge; never push).

## Architecture Decisions
- **`ApprovalQueue` (`daemon/queue.py`) is a facade over `Broker`, plus a cursor and the log hook-up.** It does not keep its own list: `Broker.pending()` is the ordered list. Operations: `add(event) -> Pending`, `resolve(pending_id, decision) -> Resolution`, `defer(pending_id) -> bool`, `on_terminal_event(request_key)`, `on_stop(session_id)`, `on_session_end(session_id)`, `shutdown()`, and for navigation `count`, `head()` (oldest), `current()`, `index()` (1-based position of `current`), `next()`, `previous()`.
- **Divergences from the issue text, deliberate:**
  1. Requests are identified by `pending_id`, not by `request_key`, because two identical simultaneous calls share a key (FN-04). `request_key` stays available on each item.
  2. `resolve(pending_id, decision)` takes the `Decision` alone; `Decision.by` already carries `console` or `source`, so a separate `by` argument would be redundant and could disagree.
  3. `cancel` is called `defer` in code, matching the log reason `deferred`.
- **Navigation.** A cursor holds the `pending_id` being shown. `current()` returns the cursor's item, falling back to `head()` when the cursor is empty or its item is gone. `next()` and `previous()` move one step and **wrap around** (a knob has no end stops); with zero or one items they do nothing. A new request does not move the cursor. `count()` is the number of open requests.
- **First resolution wins and late attempts are logged.** `resolve` returns one of `"decided"`, `"late"` (the item was already resolved: remembered in a bounded tombstone map), `"unknown"` (no such item, ever, or evicted) or `"mismatch"` (the decision's `request_key` is not the item's). Only `"decided"` completes the request. The other three each append one log line and change nothing else. The tombstone map holds the last 1024 resolved items (`OrderedDict`, oldest evicted).
- **Every resolution is logged by observing the broker**, so no path can finish a request without a log line. `Broker` gets a list of observers (`subscribe(callback)`), keeping the existing `on_complete` constructor argument working; the daemon subscribes its span recorder and the queue subscribes its log writer.
- **`released_by` vocabulary** (broker callback, spans, log mapping). Existing: `console`, `source` (a decision), `terminal`, `stop`, `timeout`, `shutdown`, `capacity`. New: `deferred` (key 3 / `defer`) and `abandoned` (`SessionEnd`). The daemon now passes `abandoned` for `session_ended` and `stop` for `stopped`.
- **Log record** (one JSON object per line, keys in this order): `ts` (RFC 3339 UTC, millisecond precision, `Z`), `agent`, `session_id`, `cwd`, `tool_name`, `input_hash` (16 hex), `decision` (`allow` | `deny` | `pass` | `null`), `by` (`console` | `source` | `terminal` | `system`), `reason`, `latency_ms` (integer, or `null` for `late`/`unknown`/`mismatch` lines of items whose submit time is unknown).

  | Completion | `decision` | `by` | `reason` |
  |---|---|---|---|
  | allow/deny by console or source | `allow`/`deny` | `console`/`source` | `decided` |
  | explicit `pass` or `defer` by console/source | `pass` | `console`/`source` | `deferred` |
  | `released_by=terminal` | `null` (the log cannot tell allow from deny) | `terminal` | `terminal` |
  | `abandoned` | `pass` | `system` | `abandoned` |
  | `stop`, `timeout`, `shutdown`, `capacity` | `pass` | `system` | `stopped`, `timeout`, `shutdown`, `capacity` |
  | late attempt (known item already resolved) | the attempted behavior | the attempted `by` | `late` |
  | attempt on an unknown id | the attempted behavior | the attempted `by` | `unknown_key` |
  | attempt with the wrong request key | the attempted behavior | the attempted `by` | `key_mismatch` |

  Late, unknown and mismatch lines take `agent`, `session_id`, `cwd`, `tool_name`, `input_hash` from the tombstone when there is one, else `null`.
- **Never the raw input.** Records are built from an explicit whitelist of fields; `tool_input`, `suggestions`, `message` and the request key are never copied. `input_hash` is the first 16 hex of the SHA-256 of the canonical JSON of the input. Say in the module docstring that this hash is a correlation aid, not a secret: a short, guessable command can be recovered from it by brute force, so the log file is private (mode 0600 in a 0700 directory) as well.
- **One digest function.** Add `input_digest(tool_input) -> str` to `core/events.py` (canonical JSON with sorted keys and compact separators, SHA-256, first 16 hex). `claude_code.request_key` calls it; the queue's log calls it. A test proves `request_key` output is unchanged for every FN-03 fixture.
- **Decision log (`daemon/decision_log.py`).** `DecisionLog(data_dir, now=...)` with `append(record)`. File name `decisions-YYYY-MM.jsonl` chosen from `now()` at each append, so month rotation is automatic and nothing is deleted. The directory is created with `os.makedirs(..., mode=0o700, exist_ok=True)` and chmodded to 0700 when we own it; files are opened with `os.open(path, O_WRONLY | O_APPEND | O_CREAT, 0o600)` and each record is written with a single `os.write` of `json.dumps(record, ensure_ascii=True, separators=(",", ":")) + "\n"`. A write error never reaches the queue: it is caught, one fixed-text warning is logged per run (`_log.warning("decision log write failed")`), and decisions go on.
- **Clocks are injected**: `ApprovalQueue(broker, log, *, mono=time.monotonic)` for latency and `DecisionLog(now=...)` for timestamps, so tests freeze both. Latency is measured by the queue from `add` to completion, not read from `Pending.submitted_ns`.
- **Daemon wiring.** `Daemon(..., data_dir=None)`; when `None` it uses `paths.data_dir(env)`. `Daemon.queue` is the `ApprovalQueue`; `Daemon.broker` stays as an attribute (`queue.broker`) because existing tests and later input drivers decide through it. `server.py` calls only queue methods for the five cases (add, terminal event, stop, session end, timeout/EOF release through `queue.release_timeout(pending_id)` / `release_gone(pending_id)` which wrap `broker.release` with `timeout` and `terminal`).
- **No change notifications yet.** FN-06 (view host) needs to know when the queue changes; it adds the callback there. Not built here.

## Files to Create
| File | Purpose |
|------|---------|
| `src/agent_desk/daemon/decision_log.py` | `DecisionLog` (monthly JSONL, 0600/0700) |
| `src/agent_desk/daemon/queue.py` | `ApprovalQueue`, `Resolution`, log-record mapping |
| `tests/test_decision_log.py` | Format, privacy, rotation |
| `tests/test_queue.py` | Ordering, navigation, first-wins, late, mapping to log lines |

### daemon/queue.py
- Pattern to copy: `daemon/broker.py` (module docstring that states the rule, small typed class). Keep the file under ~200 lines: put the mapping table in one function `_record(pending_info, outcome, released_by, latency)` and the tombstone type in a small dataclass `_Seen(event_summary...)` holding only the whitelisted fields (agent, session_id, cwd, tool_name, input_hash), **not** the event, so the tool input is not retained after completion.
- Per open item the queue keeps `added_at` (monotonic) in a dict keyed by `pending_id`, dropped on completion.
- The queue must not contain `Decision(` calls with `allow`/`deny` (the structural test from FN-04 scans the whole `daemon/` folder and must keep passing).

### daemon/decision_log.py
- `append(record: Mapping[str, object])` only; building records is the queue's job so the log stays a dumb writer. `path_for(moment)` public for tests.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/core/events.py` | Add `input_digest(tool_input)` (the only canonical JSON + SHA-256 implementation) |
| `src/agent_desk/agents/claude_code.py` | `request_key` uses `input_digest`; drop the now-unused `hashlib` import if nothing else needs it. Behavior unchanged |
| `src/agent_desk/daemon/broker.py` | `subscribe(callback)`; callbacks invoked in subscription order; an exception in one observer is caught and logged with fixed text so it cannot skip the others or the future's completion; docstring lists the `released_by` vocabulary |
| `src/agent_desk/daemon/server.py` | Build `ApprovalQueue`/`DecisionLog`; `data_dir` parameter; route through queue methods; `session_ended` → `abandoned`; subscribe the span recorder instead of passing `on_complete`; add the two new attribute values to the module docstring |
| `src/agent_desk/cli.py` | `_run` passes `data_dir=paths.data_dir()`; nothing else |
| `tests/daemon_helpers.py` | `RunningDaemon` gets a `data_dir` argument defaulting to a sibling `data` folder of the runtime dir, and exposes `queue` helpers (`call_in_loop`) used by the new tests |
| `tests/test_broker.py` | One test for `subscribe`: two observers both run, and a raising observer does not stop the other nor the completion |
| `tests/test_hook.py` | One end-to-end test (see Testing Strategy) |
| `README.md` | "Decision log" section: location, monthly files, fields, what is never written, permissions |

## Data Requirements
The decision log, `<data dir>/decisions-YYYY-MM.jsonl`, record shape above. `<data dir>` is `$XDG_DATA_HOME/agent-desk` or `~/.local/share/agent-desk`. No migration; files only grow within a month. `.gitignore` already excludes `decisions*.jsonl`.

## Testing Strategy
All with injected clocks and a temporary data dir.
- `test_decision_log.py`: a record round-trips as one JSON line with the keys in order; directory is `0o700` and file `0o600` (checked with `os.stat`); two appends on 2026-01-31 23:59:59 UTC and 2026-02-01 00:00:00 UTC land in `decisions-2026-01.jsonl` and `decisions-2026-02.jsonl` (frozen clock); a write failure (read-only directory made by `chmod 0o500`) does not raise and logs one warning; a non-ASCII `cwd` is written as valid JSON; a looser pre-existing data dir we own is repaired to 0700.
- `test_queue.py` (async, same style as `test_broker.py`):
  - Ordering: three requests added in order are `head()` oldest and listed oldest first; `count()` is 3; `index()` is 1.
  - Navigation: `next()` ×3 wraps to the first; `previous()` from the first goes to the last; with one item both stay; with zero items `current()` is `None`; after the cursor's item completes, `current()` falls back to `head()`; a new request does not move the cursor.
  - First wins: console `resolve` allow → `"decided"`; then a second console `resolve` → `"late"`; then a terminal event for the key → no change; exactly one `decided` line and one `late` line in the log.
  - **Late console answer after a terminal answer** (acceptance criterion): `on_terminal_event(key)` first (line `terminal`), then `resolve(id, allow)` → `"late"`, request never allowed, log has `terminal` then `late`.
  - `SessionEnd`: `on_session_end("s1")` completes only that session's items with `abandoned`; `Stop`: `stopped`.
  - `defer`: the item leaves the queue, the hook-side future is `None` (pass), the line is `pass`/`console`/`deferred`; deferring twice returns `False`.
  - `unknown` and `mismatch` results append the right lines and leave open items untouched.
  - Capacity overflow and shutdown produce `capacity` and `shutdown` lines.
  - Latency: with a fake `mono`, a request open for 2.5 s logs `latency_ms: 2500`.
  - Tombstone cap: after 1100 resolved items, the oldest id answers `"unknown"` and the newest answers `"late"`.
  - **The log never contains the raw tool input** (acceptance criterion): items whose `tool_input` and `suggestions` hold the marker `SECRET-CMD-123`; after resolving them every way (decided, terminal, deferred, abandoned, late), no log file contains the marker, and `input_hash` equals `input_digest(tool_input)`.
- `test_events.py` (existing file) gets one test: `request_key` equals the pre-refactor value for every payload fixture (compare with the golden `*.event.json`; they already hold the keys, so the existing adapter tests prove it; just re-run).
- `test_hook.py`: one end-to-end test: run a `PermissionRequest` hook through a `RunningDaemon` with a temp data dir, decide `allow` from the test, then assert the monthly file has one line with `decision: "allow"`, `by: "console"`, `reason: "decided"`, `tool_name: "Bash"`, and that the file text does not contain `rm -rf` or `node_modules`.

## Implementation Order
Riskiest first: what touches the filesystem and privacy.
1. `core/events.py: input_digest`, `claude_code.request_key` switched to it; run `tests/test_claude_adapter.py` only (behavior unchanged).
2. `daemon/decision_log.py` and `tests/test_decision_log.py`; run that file only.
3. `daemon/broker.py: subscribe` and its test.
4. `daemon/queue.py` and `tests/test_queue.py`; run that file only.
5. `daemon/server.py` wiring, `cli.py`, `tests/daemon_helpers.py`, the end-to-end test in `tests/test_hook.py`.
6. README. Then `check` once at delivery.

## Security Considerations
- The decision log holds working directories and tool names, so it is private: directory 0700, files 0600, created that way, tested.
- No raw tool input, suggestions, messages or request keys in the log, the tombstones or any span. Retained state after completion is the whitelisted summary only.
- A failing log must not turn into a denial of service or a silent approval: writes are best effort and never change a decision; the one warning is fixed text.
- Late, unknown and mismatched attempts are logged with the attempted `by`, so a misbehaving source is visible later (FN-16 relies on this).
- `defer`/`abandoned`/`stopped` all resolve to `pass`: the queue still never produces `allow` or `deny` by itself; `resolve` is the only function that forwards a caller's decision, and it forwards it to `Broker.decide` unchanged.

## Pattern to Copy
- `daemon/broker.py` for the queue (docstring that states the invariant, small typed methods) and `tests/test_broker.py` for async test style; `tests/test_transport.py` for the file-permission assertions in `test_decision_log.py`.

## Verification
- Command: `make check` (lint, `mypy --strict src tests`, pytest, `uv build` green; at least 30 new tests).
- Command: `uv run pytest tests/test_queue.py -q -k "late or terminal or raw or session_end or defer"` passes (the acceptance cases by name).
- Command: `uv run pytest tests/test_decision_log.py -q -k "rotat or private or mode"` passes.
- Command: `uv run pytest tests/test_broker.py -q -k never_decides` still passes (the daemon folder gained files).
- Manual check: `XDG_RUNTIME_DIR=/tmp/ad-m XDG_DATA_HOME=/tmp/ad-m-data .venv/bin/agent-desk run &` after `mkdir /tmp/ad-m`, send one request with `.venv/bin/python -m agent_desk hook PermissionRequest < tests/fixtures/claude/permission_request_bash.payload.json &`, then stop the daemon with SIGTERM: `/tmp/ad-m-data/agent-desk/decisions-*.jsonl` has one `shutdown` line, mode `-rw-------`, and `grep -c "rm -rf"` on it prints `0`. Clean up both folders.

## Out of Scope
- No views, no view host, no change notifications, no bindings (FN-06). No input drivers.
- No decision-source plugin API or `source:<name>` attribution (FN-16); `by` stays `console` or `source`.
- No log retention, compression, size limits or deletion; no log reader or CLI to query it; no rule-suggestion logic.
- No change to the wire protocol, the transport, the hook, or the FN-03 schemas. The only edit to the adapter is `request_key` calling `input_digest`.
- Do not store or log `suggestions`, `message`, or any part of `tool_input`.

## Checkpoint
- `Checkpoint: nao`
