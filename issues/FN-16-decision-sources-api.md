# [FN-16] Decision sources plugin API

## Type
Functional · **security** · contract

## Description
Let external integrations (a chat bot, a phone app, another machine) see pending requests and answer them, as plugins, without changing the core. The core stays the only hook; sources are additional ways to answer, and the first answer wins.

## Requirements
- Entry-point group `agent_desk.sources`. A source receives `permission_requested` / `permission_resolved` events and may submit a decision for a pending key.
- Decisions from a source are attributed (`by: source:<name>`) and logged.
- A source can never decide a request that is already resolved, and never one it was not shown.
- Sources run isolated from the host loop: a slow or failing source cannot delay the pad or the virtual display.
- Disabled by default; enabled per source in the config.
- A reference example source in `examples/` (for instance, a file-drop source used in tests), documented in `docs/plugins.md`.

## Acceptance Criteria
- [ ] Example source answers a request end to end in an integration test
- [ ] Late or unknown-key decisions from a source are rejected and logged
- [ ] A source that blocks for 10 s does not delay a console answer (test)
- [ ] Docs explain the contract with the schema from FN-03
- [ ] `make check` green

## Dependencies
- FN-05

## Checkpoint
sim: this is a public contract for third-party code that can approve commands.

---

# Implementation Plan

## Prerequisites
- FN-05 is `done` (queue, decision log, first answer wins). **FN-08 must be `done` too**: the enabling rule lives in its config file (`src/agent_desk/config.py`, `ConfigStore`, `[plugins.<name>]`), and its "unknown key is an error" rule means this issue extends that schema. The index lists FN-05 only; if `src/agent_desk/config.py` does not exist, stop and say so. Work on a new branch `feat/FN-16-decision-sources-api` from `main`.
- No hardware. No new dependency: threads, `asyncio`, `hmac`, `secrets` and `importlib.metadata` are the standard library.
- This issue has a **checkpoint** after step 2 (the contract and the trust model). Stop there, run `check` once, and show the owner `core/sources.py`, `docs/plugins.md` and the decision record before any runtime code is written.

## Reusable Code Found
- `src/agent_desk/daemon/broker.py`: `Broker.decide` is already the single door to `allow`/`deny`, returns `False` for a gone or mismatched request, and tells every observer how a request ended (`released_by`: `console`, `source`, `deferred`, `terminal`, `stop`, `abandoned`, `timeout`, `shutdown`, `capacity`). First answer wins is already enforced there; this issue adds no second implementation of it.
- `src/agent_desk/daemon/queue.py`: `ApprovalQueue.resolve` tells `decided`, `late`, `unknown` and `mismatch` apart and logs every refused attempt with the attempted `by` (FN-05 left this for FN-16). `_classify` already maps `source` to `decided`/`deferred`. `subscribe_changes` is the no-argument change signal; `TOMBSTONES` bounds the memory of resolved requests.
- `src/agent_desk/daemon/decision_log.py`: dumb, never raises, private files. Only the record shape changes (in the queue).
- `src/agent_desk/core/events.py`: `Decision(request_key, behavior, by="source", message, updated_permissions)` and `DecidedBy`; `schema/v1/decision.json` already allows `by: "source"`. No schema change is needed.
- `src/agent_desk/core/registry.py`: `GROUPS` already holds `agent_desk.sources`; `load_group` skips and logs a broken plugin and keeps the first of two duplicates. `load_all` is unused today and would import every installed source: this issue narrows it.
- `src/agent_desk/views/approval/content.py::describe_tool`: the one formatter that turns a raw tool input into what the card shows (shell lines, `-`/`+` diff, text, `extras` for every unknown field). A source sees exactly this, so the pad and a remote approver cannot disagree about what is being approved.
- `src/agent_desk/views/text.py::sanitize`: the rule that makes control, format, bidi and invisible characters visible. It needs a font; the font-free half is the shared `safe_text.visible` (`src/agent_desk/safe_text.py`, created by whichever of FN-09, FN-11, FN-15 or this issue lands first; the others import it).
- `src/agent_desk/views/approval/live.py::_session_label`: the project label (`Path(cwd).name or cwd`). Second user here, so it moves to `content.py` as `project_label` (extraction rule).
- `src/agent_desk/inputs/ch57x/driver.py::_to_loop`: the pattern for handing work from another thread to the daemon loop (`call_soon_threadsafe`, `RuntimeError` suppressed when the loop is closing).
- `src/agent_desk/daemon/host.py::_disable`: the pattern for "a plugin that fails is out for the rest of the run, with a fixed log line and an id, never an exception message".
- `src/agent_desk/displays/virtual/session.py`: atomic `0600` write and ownership checks; the example source copies the pattern (it must not import daemon internals).
- `tests/daemon_helpers.py` (`short_dir`, `RunningDaemon`), `tests/test_daemon_host.py::test_a_hook_round_trip_is_answered_from_the_desk` (a real socket round trip answered by `host.input` with a `FakeDisplay` from `tests/host_helpers.py`), `tests/plugins/` (`broken.py` raises on import, `dummy.py`).
- `src/agent_desk/i18n.py` and the three catalogs; `tests/test_i18n.py` enforces identical keys and placeholders.

## Knowledge Registry
- Registry entry on Claude Code permission hooks: a `PermissionRequest` hook `allow` passes over `ask` rules (only `deny` rules stop it), and a blocking hook races the terminal prompt (first answer wins, the terminal answering does not cancel the hook). The first fact is the core of the threat model: an enabled source that can answer is a full approver. The second is why sources need no timeout of their own on the request: the terminal is always live.
- Registry entry on tests that assert absence: a test that asserts absence needs a pair that asserts presence. Every "the source never sees X" test is paired with "the source does see the command".
- Registry entry on race tests: a race test of one round can pass without exercising the race. The console-versus-source test runs in a loop with a fresh request per round and is proved by mutation.
- Registry entries on Python validation and exceptions: `fullmatch`, never `match` with `$`, for the ticket and name validators; exceptions with keyword-only constructors break `pickle` (relevant only if the subprocess fallback is ever taken: in-process needs no pickling).
- Nothing in the registry covers plugin isolation in an asyncio daemon; the spike in step 1 measures it and its result is a candidate entry.

## Architecture Decisions

### Threat model
- **What is protected**: (1) the user's machine, because an `allow` from a source runs a command and passes `ask` rules; (2) the content of requests (commands, file contents, edits, paths), because a source usually forwards it to a remote service; (3) the pad and the virtual display staying responsive; (4) the decision log as a faithful record of who answered.
- **Who can go wrong, and what the core does about each**:
  - *An installed package the user never meant to give approval rights.* Installation alone grants nothing: a source's entry point is not even imported unless the config names it (below).
  - *A buggy source* (hangs, raises, blocks its thread, answers the wrong ticket, answers twice, floods). Each call is time limited from the daemon side, runs on the source's own thread, can never answer by raising, and repeated failure disables the source for the run. Every answer is validated against a per-source ticket table.
  - *An honest source whose remote side is wrong or compromised* (a spoofed chat reply, a confused human, a replayed message). The source sees only what the card shows, can answer only a request it was shown and only once, can send only `allow` or `deny`, can never write a permanent rule, cannot `allow` a request whose detail it received cut short, and its deny message is capped and checked before it reaches the agent.
  - *Another local user* editing the config to enable a source: FN-08 already refuses a config file that is not the user's own or is group/other writable.
- **What it does not protect against, said plainly in the docs**: a malicious enabled source. It runs as the user, in the daemon's process: it can read the daemon's memory (raw tool inputs, the virtual display token), call internals directly, read the same files the user can (including the session file with the web token, which is why a subprocess would not change this), or crash the interpreter. A crash fails safe (the hook falls through to the terminal). Enabling a source means trusting its code like any other program the user runs.

### What a source sees, field by field
A source never receives an `Event`, a `Pending` or a `RequestInfo`. It receives a frozen `SourceRequest` built in `daemon/source_request.py`:

| Event field (`schema/v1/event.json`) | Given to a source | Why |
|---|---|---|
| `kind` | implicit (only `permission_requested` is delivered) | |
| `agent` | `agent` | the approver needs to know which agent asks |
| `session_id` | withheld; `session_tag` instead | 8 hex of an HMAC of the session id with a random per-run key: groups requests of one session, cannot be linked to transcripts or across runs |
| `cwd` | withheld; `project` instead | the last path component, exactly what the card shows; the full path holds the user name and layout |
| `ts` | `requested_at` | |
| `request_key` | withheld; `ticket` instead | the key holds the session id and an input digest that is brute-forceable for short inputs |
| `tool_name` | `tool_name` (revealed) | |
| `tool_input` | withheld as data; its card rendering instead: `body_kind`, `body`, `description`, `target`, `extras`, plus `complete` | the approver must see what it approves, and no more than the pad shows; every string goes through `reveal`, and the whole is capped (below) |
| `suggestions` | withheld | a source can never accept a permanent rule |
| `Pending.id`, `submitted_ns`, `input_hash` | withheld | |

- **`ticket`** is `secrets.token_hex(16)`, issued per source and per request. A ticket of source A means nothing to source B, a guessed ticket matches nothing, and "never decide one it was not shown" is a table lookup rather than a rule to remember.
- **Cap**: the rendered detail (body lines, extras, description, target) is limited to `detail_chars = 16384` characters and `detail_lines = 500` lines `[assumed]` (a long command fits; a large file write does not). When anything is cut, `complete` is `False` and **the core refuses `allow` for that ticket** (`deny` is still accepted). Nothing is approved that could not be shown in full: the same principle as the card, which scrolls instead of truncating.
- `SourceResolved(ticket, outcome, by, mine)` tells a source how a request it was shown ended: `outcome` `allow`/`deny`/`pass`, `by` `console`/`terminal`/`source`/`system` (the broker's `released_by` folded: `deferred` is `console`, everything else non-decision is `system`), `mine` true when this source's answer won. Another source's name is never revealed.

### The contract (`core/sources.py`, the checkpoint)
- `DecisionSource` Protocol: four coroutine methods. `async start(ctx: SourceContext)`, `async on_request(request: SourceRequest)`, `async on_resolved(resolved: SourceResolved)`, `async stop()`. A source that needs a long-running job (a chat connection, a poll loop) creates its own task in `start`; the time limit covers `start` returning, not that task.
- The entry point names a factory: `create_source(settings: Mapping[str, object]) -> DecisionSource`, called on the source's own thread with a read-only deep copy of its `[plugins.<name>]` table. An object whose four methods are not coroutine functions is refused at load (`contract`).
- `SourceContext` Protocol: `name: str` and `async answer(ticket: str, behavior: Literal["allow", "deny"], message: str | None = None) -> AnswerResult`. It must be awaited on the source's own loop (any other loop raises `RuntimeError` in the caller and nothing is decided). It waits for the daemon's verdict at most `call_timeout` and returns `disabled` when none comes (the daemon is stopping or the source was disabled meanwhile).
- `AnswerResult = Literal["accepted", "late", "unknown", "not_ready", "invalid", "incomplete", "read_only", "rate_limited", "disabled"]`.
- `SourceLimits`, a frozen dataclass with the defaults below, documented in `docs/plugins.md` (a test keeps the two equal): `call_timeout 2.0 s`, `start_timeout 10.0 s`, `stop_timeout 2.0 s`, `hung_after 30.0 s`, `max_failures 3` (consecutive), `answer_rate 5/s` with `answer_burst 20`, `answers_in_flight 8`, `refusal_limit 50` per `refusal_window 60 s`, `detail_chars 16384`, `detail_lines 500`, `message_chars 280`, `max_sources 8`, `tombstones 1024`. All `[assumed]`: chosen so a human-paced chat source never meets them and a broken one meets them in seconds.
- No `updated_permissions` anywhere in the source API: the hub always builds `Decision(pending.request_key, behavior, "source", message)` with `updated_permissions=None`. Always-allow is a two-step confirmation on the console (FN-12 `[assumed]`: its plan is being written in parallel; nothing here gives a source that path, and adding one later is its own issue).

### When a source is called
- `start` once, in the background after the daemon is listening (the pad and the page never wait for a source). A start that raises or overruns `start_timeout` disables the source for the run.
- `on_request` once per request, oldest first, **level-triggered**: on every queue change the hub compares `broker.pending()` with the source's ticket table and delivers what is missing. There is no event queue to overflow; a source that was slow simply receives the requests still open when it is ready, and a request that ended before delivery is never shown to it.
- `on_resolved` once per ticket the source was shown, when the request completes by any path. Resolutions are delivered before new requests.
- One call at a time per source. `stop` on daemon shutdown, on disable, or when the config stops naming it.
- **A ticket becomes answerable only after `on_request` returned cleanly within the limit.** If it raised or overran, the ticket is revoked: a source exception never answers a request, and an answer sent before delivery finished is `not_ready`. The docs say to answer from a task, not from inside `on_request`.

### Isolation: in-process, one thread and one event loop per source
- **Decision**: each enabled source runs on its own daemon thread with its own `asyncio` loop (`daemon/plugin_runner.py`). The daemon loop submits a call with `asyncio.run_coroutine_threadsafe` and measures the time limit on **its own** loop; the wrapper on the source loop signals completion back with `call_soon_threadsafe` in a `finally`. A source that blocks (`time.sleep`, a blocking socket, a busy loop) blocks its own thread only; the time limit fires on the daemon side, the call is cancelled (effective when the source loop wakes), the runner stays `busy` until the completion signal arrives, and no new call is sent meanwhile. `busy` longer than `hung_after` disables the source; the thread is abandoned (daemon thread, dies with the process).
- **Why not a subprocess**: it adds a wire protocol, a second schema, a process lifecycle and serialization, and it still does not stop a malicious source (same user: it can read the web token file and approve through the page, or read every transcript). What it would add is protection against a segfault, memory exhaustion and C code holding the GIL. For v1 those fail safe (the hook falls through to the terminal) or are the same "trust the code you enable" problem. Recorded in `docs/decisions/0003-decision-sources-in-process.md`, with the spike numbers.
- **Why not async on the daemon loop with `wait_for`**: a source that blocks synchronously would freeze the loop and `wait_for` could not fire, which fails the 10 s acceptance criterion by construction.
- **Not protected, stated in the record and the docs**: a C extension that holds the GIL (the spike measures how long the daemon loop stalls), interpreter crashes, memory, and anything a malicious source does on purpose.

### Validating an answer
In order, each refusal with its own result, so a mutation that removes one check is caught by its own test:
1. On the source thread, before crossing threads: the source is not disabled (`disabled`), the token bucket has a token and fewer than `answers_in_flight` answers are waiting (`rate_limited`). A flood never reaches the daemon loop faster than the bucket allows. Neither result is written to the decision log per attempt (that would let a source flood the log); one fixed log line per source per run says it was rate limited.
2. On the daemon loop, shape (`source_answer.check_answer`, pure): `ticket` is a `str` that `fullmatch`es `[0-9a-f]{32}`; `behavior` is exactly `"allow"` or `"deny"` (no `pass`: a source must not remove a request from the pad; no case folding); `message` is `None`, or, only with `deny`, a non-empty `str` of at most `message_chars` for which `reveal(message) == message` (no control, newline, bidi or invisible characters). Otherwise `invalid`. The message reaches the agent as the deny reason, so it is a prompt-injection path from whoever talks to the source: the cap and the character check limit it, the docs say so.
3. The source is listed under `decide`, not `observe` (`read_only`).
4. Ticket lookup in **this source's** table: active, answerable ticket; a ticket still being delivered is `not_ready`; a tombstoned ticket goes to `queue.resolve`, which answers `late`; anything else is `unknown`.
5. `allow` on a ticket whose detail was not `complete` is `incomplete`.
6. `queue.resolve(pending.id, Decision(...), source=name)`: `decided` becomes `accepted`, `late` stays `late`. First answer wins is the broker's, unchanged; a second answer to the same ticket is `late`.
- `invalid`, `unknown`, `not_ready`, `read_only`, `incomplete` and `late` are written to the decision log (reasons `invalid_answer`, `unknown_key`, `not_ready`, `read_only`, `incomplete_detail`, `late`) with `by: "source"` and the source's name, through a new `ApprovalQueue.record_refused`. The message text is never logged.
- Every refusal counts toward the source's refusal window: more than `refusal_limit` in `refusal_window` disables it (`flood`).

### Attribution and the log
- The issue writes `by: source:<name>`. **`by` stays the closed enum `source`** (schema, FN-05 log column, spans) and a new log column `source` carries the name, `null` on every other line `[assumed]`: a stable enum is what a reader filters on, and the name is config text that does not belong in a column of fixed values. The record keys become `ts, agent, session_id, cwd, tool_name, input_hash, decision, by, source, reason, latency_ms`.
- `ApprovalQueue.resolve(pending_id, decision, *, source: str | None = None)` raises `ValueError` unless `source` is given exactly when `decision.by == "source"`. The queue remembers the name for that pending id just before `broker.decide`, and `_on_complete` pops it into the record. Spans keep `released_by = "source"` and carry no name.

### Enabling, loading and lifecycle
- **Config** (extends FN-08's schema): `[sources]` with `decide = ["name", ...]` (may see requests and answer) and `observe = ["name", ...]` (may see requests, every answer is `read_only`) `[assumed]`: a phone notifier needs no approval rights, so least privilege costs one check. Names `fullmatch` `[a-z0-9][a-z0-9_-]{0,31}`, at most `max_sources` in all, a name in both lists or twice is an error naming the key. Settings stay in `[plugins.<name>]`. Absent `[sources]` means no source.
- **A source not named in the config is never imported.** `registry.load_enabled(group, names, eps=None)` calls `EntryPoint.load()` only for the named ones; a named source that is not installed is a warning; **a name provided by two installed distributions loads neither** (refused and logged), because first-wins would let any later package shadow a trusted source. `load_all()` skips the consent groups (`agent_desk.sources`, `agent_desk.providers`). `load_group` is unchanged for the other groups.
- **Start-up is visible**: `agent-desk run` prints, through the catalogs, one line per enabled source (`decide`: "can see every request and approve it"; `observe`: "can see every request"), and one per problem (not installed, ambiguous, refused contract, disabled with its reason). Logs keep fixed texts plus the validated name.
- **Reload** (FN-08's `ConfigStore` poll): a source removed from `[sources]` or moved from `decide` to `observe` loses its rights at once (tickets revoked, `stop` called, `removed`). A source added by a reload is **not** started: the user restarts the daemon, and a fixed line says so `[assumed]`. Revoking is immediate, granting is deliberate, and no file change can make the daemon import new code.
- **Disable is for the rest of the run**, like a failing view: reasons `start_failed`, `start_timeout`, `contract`, `failures` (`max_failures` consecutive raises or timeouts), `hung`, `flood`, `removed`. On disable all tickets are revoked first, so no answer can land afterwards, then `stop` is attempted within `stop_timeout`.
- **Shutdown order** in `Daemon.stop`: input drivers, then `await hub.stop()` (revoke every ticket, then all `stop` calls in parallel within `stop_timeout`), then the web server, the host and `queue.shutdown()`. An answer can never arrive during shutdown, and sources get no `on_resolved` storm for the shutdown releases.
- **Daemon seam**: `Daemon(..., sources: Sequence[SourceSpec] = ())`, mirroring `drivers=()`: no test can load a real installed plugin. `cli._run` builds the specs from the config and the registry.

### The data provider seam (FN-13, FN-18)
- This issue fixes only the rules a usage data provider shares with sources; the data Protocol itself belongs to FN-13 `[assumed]` (its plan is being written in parallel). Rules: providers use their own entry-point group `agent_desk.providers` (added to `GROUPS` here), never `agent_desk.sources`, so a read-only plugin can never be handed a `SourceContext`; a third-party provider is imported only when the config names it, through the same `load_enabled`; it runs on a `PluginRunner` with the same per-call limit and disable rule; its data is untrusted input that the consumer validates. FN-13 chooses the config key and wires its built-in transcript reader directly, not through an entry point.

## Files to Create
| File | Purpose |
|------|---------|
| `src/agent_desk/core/sources.py` | The public contract: `DecisionSource`, `SourceContext`, `SourceFactory`, `SourceRequest`, `SourceResolved`, `AnswerResult`, `SourceLimits`, `NAME_PATTERN` |
| `src/agent_desk/daemon/source_request.py` | Pure: `build_request(pending, ticket, tag_key, limits) -> SourceRequest`, `session_tag(key, session_id)`, the cap and `complete` |
| `src/agent_desk/daemon/source_answer.py` | Pure: `check_answer(ticket, behavior, message, limits) -> Problem | None`, `TokenBucket` (lock-protected, injected clock), `RefusalWindow` |
| `src/agent_desk/daemon/plugin_runner.py` | One thread and loop per plugin; `start_thread()`, `async call(fn, timeout) -> Ok | Raised | TimedOut`, `busy`, `busy_for()`, `shutdown()`; generic, reused by FN-13 |
| `src/agent_desk/daemon/source_hub.py` | `SourceSpec`, `load_source_specs(decide, observe, settings, eps)`, `SourceHub` (tickets, dispatch, validation order, breaker, revoke, status callback), the `SourceContext` implementation |
| `examples/file-drop-source/pyproject.toml` | A stranger's template for packaging a source: name `agent-desk-file-drop`, no runtime dependency, entry point `file-drop = "agent_desk_file_drop:create_source"` in `agent_desk.sources` |
| `examples/file-drop-source/src/agent_desk_file_drop/__init__.py` | The reference source (below) |
| `docs/plugins.md` | The contract for plugin authors: the field table against `schema/v1/event.json` and `decision.json`, lifecycle, limits, results, enabling, the threat model, what is not protected, secrets, the example |
| `docs/decisions/0003-decision-sources-in-process.md` | The isolation decision with the spike numbers and the alternatives that lost |
| `tests/plugins/sources.py` | The well-behaved source and the hostile ones (below) |
| `tests/test_source_request.py` | Field mapping, reveal, cap and `complete`, absence and presence pairs, session tag |
| `tests/test_source_answer.py` | The shape table, the token bucket and the refusal window with a fake clock |
| `tests/test_plugin_runner.py` | Calls that return, raise, overrun, block the thread, hang; the closed-loop case |
| `tests/test_source_hub.py` | The hub against the test sources on a real loop with an in-memory broker, queue and a temporary log; spec loading |
| `tests/test_sources_daemon.py` | Real daemon and socket: the example end to end, the 10 s blocking source, late and unknown answers in the log |
| `tests/test_plugins_doc.py` | Keeps `docs/plugins.md` honest: every `permission_requested` property of `event.json`, every `SourceRequest` field and every `SourceLimits` default appears in its table with the same value |

### core/sources.py
- Pattern to copy: `src/agent_desk/core/inputs.py` (stdlib only, frozen slotted dataclasses, Protocols whose docstrings state the contract). The module docstring states the four rules a source author must know: answer from a task, only `allow`/`deny`, a ticket is answerable after `on_request` returns, a raise never answers.

### daemon/source_request.py and daemon/source_answer.py
- Pattern to copy: `src/agent_desk/views/approval/content.py` (pure, never raises, small named functions) and `src/agent_desk/displays/virtual/security.py` (one check per function, each refusal a distinct value). `build_request` calls `describe_tool` and `project_label`, applies `reveal` to every string, and spends the character and line budget in display order (description, target, body, extras), setting `complete=False` at the first cut.

### daemon/plugin_runner.py
- Pattern to copy: `src/agent_desk/inputs/ch57x/driver.py::_to_loop` for the thread hand-off and the suppressed `RuntimeError`, and `src/agent_desk/inputs/ch57x/iokit.py` for a named daemon thread started and stopped by its owner. The runner never joins a thread for longer than 0.5 s and never raises into the daemon loop.

### daemon/source_hub.py
- Pattern to copy: `src/agent_desk/daemon/host.py` (subscribes to the queue, disables a failing plugin with a fixed log line and an id built from name, method and exception class, never the message). All hub state lives on the daemon loop; only `TokenBucket` is touched from source threads. One dispatcher task per source, woken by an `asyncio.Event` set from `subscribe_changes` and from a broker observer (`broker.subscribe`) that records `SourceResolved` for the tickets it knows.

### examples/file-drop-source
- Imports `agent_desk.core.sources` only under `TYPE_CHECKING`, so it has no runtime dependency and installs next to an unpublished agent-desk. Settings: `dir` (required, absolute). `start` creates the directory `0700` and refuses one owned by someone else or writable by group or others; `on_request` writes `<ticket>.request.json` (atomic, `0600`) with the `SourceRequest` fields; `on_resolved` removes it; a task polls every 0.25 s for `<ticket>.answer.json` (at most 4 KiB, `{"behavior": "allow" | "deny", "message"?: str}`, ticket names `fullmatch`ed), calls `ctx.answer` and deletes the file. Copies, does not import, the private-write pattern of `src/agent_desk/displays/virtual/session.py`.

### tests/plugins/sources.py
- `GoodSource` records every call and exposes a thread-safe `answer_later(ticket, behavior)` for tests. Hostile ones, each one behavior: `BlockingSource` (blocks its thread in `on_request` on a `threading.Event` with a 10 s timeout, released by the test at teardown), `SlowAsyncSource` (awaits 60 s), `RaisingSource` (raises in `on_request`), `RaisingStartSource`, `HungStopSource`, `WrongTicketSource` (random tickets, malformed tickets, another source's ticket), `TwiceSource` (allow then deny on one ticket), `FloodSource` (10,000 answers in a loop), `EagerSource` (answers inside `on_request`), `BadShapeSource` (`pass`, `"ALLOW"`, a 281-character message, a message with a bidi override or a newline, a message on `allow`, non-string ticket), `WrongLoopSource` (calls `answer` from another thread), `SyncMethodsSource` (plain methods, refused as `contract`), and `broken_factory` (raises when called). Names are generic.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/core/registry.py` | `agent_desk.providers` in `GROUPS`; `CONSENT_GROUPS`; `load_enabled(group, names, eps)`; `load_all` skips consent groups |
| `src/agent_desk/daemon/queue.py` | `resolve(..., source=None)` with the `by`/`source` consistency check; `record_refused(pending_id, behavior, reason, *, source)`; the `source` column; the new reasons |
| `src/agent_desk/daemon/server.py` | `sources: Sequence[SourceSpec] = ()`; build the hub after the queue; start it in the background at the end of `start`; `await hub.stop()` right after the drivers in `stop`; apply FN-08 reloads to the hub; print status lines through the catalogs (the `_start_inputs` pattern) |
| `src/agent_desk/config.py` (FN-08) | `[sources]` with `decide` and `observe`, validated as above; error messages through the catalogs |
| `src/agent_desk/cli.py` | `_run`: read the config, `load_source_specs`, pass `sources=` to `Daemon` |
| `src/agent_desk/views/text.py` | `sanitize` reuses `safe_text.visible` (the font-free half: control to caret, hidden categories to `<U+XXXX>`, tab to `TAB`), behavior unchanged; if `safe_text.py` does not exist yet, create it with `visible(text, limit=None, *, keep_newlines=False)` |
| `src/agent_desk/views/approval/content.py`, `live.py` | `project_label(cwd)` moves to `content.py`; `live.py` imports it |
| `src/agent_desk/messages/{en,pt-BR,es}.json` | `sources.enabled_decide`, `sources.enabled_observe`, `sources.not_installed`, `sources.ambiguous`, `sources.disabled`, `sources.restart_to_enable`, `sources.reason.<code>` for the seven reasons, and the `config.*` keys for `[sources]` |
| `tests/daemon_helpers.py` | `RunningDaemon(..., sources=())` passed through |
| `tests/test_queue.py`, `tests/test_registry.py`, `tests/test_view_text.py` | The new key order and column; `load_enabled` and `load_all` cases; `safe_text.visible` cases |
| `Makefile` | `typecheck` also checks `examples/file-drop-source/src` (CI runs `make check`, so it follows) |
| `README.md` | "Decision sources" section (what one is, how to enable, the warning, a link to `docs/plugins.md`); the decision log paragraph gains the `source` column and the new reasons |
| `issues/_index.md` | FN-16 to `done` at the end (the `planned` status is set outside this plan) |

Do not touch the broker, the hook, the adapter, `schema/v1/*.json`, the views' rendering, the virtual display or the input drivers.

## Data Requirements
- One new column (`source`) in new decision log lines; old lines stay valid (they lack it). No migration.
- The config gains `[sources]`. Nothing else is stored. The example writes only inside the directory its settings name.

## Testing Strategy
- `tests/test_source_request.py`: each row of the field table; a Bash request shows the command, a description and extras such as `run_in_background`; an Edit shows the target and `-`/`+` lines; an unknown tool shows JSON lines. **Absence with its pair**: the `repr` of every built request never contains the session id, the request key, the parent directories of `cwd`, the pending id or any suggestion text, and in the same test does contain the command and the project label. Bidi, zero-width, escape and NUL characters arrive revealed. A body exactly at the budget is `complete`; one character or one line over is not. `session_tag` is stable for one key and differs with another key.
- `tests/test_source_answer.py`: a parametrized table for `check_answer` (good allow, good deny with message, `pass`, `"ALLOW"`, non-string behavior, tickets of 31, 32 and 33 hex, uppercase hex, a trailing `"\n"`, non-string ticket, message on allow, empty message, 280 and 281 characters, newline, bidi override, zero-width space, NUL); `TokenBucket` burst then rate with a fake clock; `RefusalWindow` trips at `limit + 1` inside the window and not when spread over two windows.
- `tests/test_plugin_runner.py`: a call returns its value; a raise becomes `Raised` with the class name only; an `await asyncio.sleep(60)` becomes `TimedOut` and the coroutine sees `CancelledError`; a `threading.Event().wait(1)` inside the call becomes `TimedOut` at the limit while a daemon-loop heartbeat keeps ticking (lag asserted under 100 ms), and `busy` clears when it unblocks; a completion after the daemon loop closed does not raise; `shutdown` returns within 0.5 s with a blocked thread.
- `tests/test_source_hub.py`, with small limits through `SourceLimits` and an injected monotonic clock where time matters:
  - The good source gets `on_request` for each open request oldest first, including the ones open before it started; `on_resolved` for each with the right `outcome`, `by` and `mine`; nothing for a request that ended before delivery.
  - An accepted `allow` resolves the request with `by="source"`, `updated_permissions` is `None`, and the log line has `source` set to the name; `deny` carries the message to the decision.
  - Tickets are per source: source B using A's ticket is `unknown` and logged.
  - **Race, in a loop of 20 rounds, each with a fresh request**, alternating which side goes first within the same loop iteration: the console and a source answer; exactly one `decided` line and one `late` line per round, with the round number in the assertion message.
  - Twice: the second answer is `late`. Eager: `not_ready`. Incomplete detail: `allow` is `incomplete`, `deny` is `accepted`. Observe list: `read_only`. Every bad shape is `invalid` and logged without the message text.
  - Flood: the decision log receives at most the bucket's worth of lines, the source is disabled as `flood`, the others keep running.
  - Raising `on_request` three times disables it as `failures`; a success in between resets the count; a raising call revokes that ticket (an answer to it afterwards is `unknown`).
  - Slow async source: timeout, then `failures` after three; blocking source: `busy` then `hung` after `hung_after`; in both cases the good source keeps receiving and answering.
  - Start raising, start overrunning and a broken factory each disable at once with their reason; `SyncMethodsSource` is `contract`.
  - Disable revokes before `stop`: an answer racing the disable is `disabled`, never `accepted`.
  - `apply` with a config that drops a source revokes and stops it (`removed`); moving it to `observe` makes its next answer `read_only`; adding one changes nothing and reports `restart_to_enable`.
  - `stop` returns within `stop_timeout` plus margin with a `HungStopSource`.
  - `WrongLoopSource` gets a `RuntimeError` in its own thread and nothing is decided.
  - `load_source_specs`: only named entry points are loaded (an enabled-but-absent name and a `tests.plugins.broken` entry point that is not named produce no import and no error log; the same entry point once named is logged and skipped); a name from two entry points loads neither; settings arrive as a read-only copy that the source cannot use to change the config.
- `tests/test_registry.py`: `load_enabled` imports nothing that is not named (proved with the broken module), refuses duplicates, warns on a missing name; `load_all` never loads a `agent_desk.sources` or `agent_desk.providers` entry point; the existing parametrization over `GROUPS` still passes.
- `tests/test_sources_daemon.py`, through a real daemon (the `test_daemon_host.py` round-trip pattern, `web_port=0`, `short_dir`):
  - **Acceptance: the example answers end to end.** The example's entry point (built as an `EntryPoint` with `monkeypatch.syspath_prepend` on `examples/file-drop-source/src`) goes through `load_source_specs`; a hook request over the socket makes `<ticket>.request.json` appear; the test writes `<ticket>.answer.json` with `allow`; the hook reply is `allow` with `by: "source"`, and the log line has `source: "file-drop"`, `reason: "decided"`.
  - **Acceptance: a source that blocks for 10 s does not delay a console answer.** `BlockingSource` enabled; a request arrives; a `FakeDisplay` is attached; `host.input(key1)` answers; the hook reply arrives in under 1 s while the source is still blocked; `daemon.stop()` returns within `stop_timeout` plus 1 s.
  - **Acceptance: late and unknown decisions are rejected and logged**: after the console answers, the good source's answer is `late`; a made-up ticket is `unknown`; both lines are in the log with `by: "source"` and the name.
- `tests/test_plugins_doc.py`: parses the two tables in `docs/plugins.md` and compares them with `schema/v1/event.json`, `dataclasses.fields(SourceRequest)` and `SourceLimits()`.
- i18n: the new keys exist in the three catalogs with the same placeholders (`tests/test_i18n.py` already enforces it) and `pt-BR`/`es` carry correct accents.
- Mutation pass (a throwaway runner as in FN-07 and FN-11, not committed): remove, one at a time, the consent gate in `load_enabled`, the duplicate refusal, the `load_all` skip, the coroutine check, per-source tickets (use the pending id), the clean-return rule, the revoke on raise, the `allow`/`deny` check, the message length cap, the message `reveal` check, the message-only-on-deny rule, the `incomplete` refusal, the cap setting `complete`, `reveal` in the builder, the token bucket, the in-flight cap, the refusal window, the consecutive-failure breaker, the reset on success, the hung detection, the daemon-side time limit, the start time limit, the revoke-before-stop order, `hub.stop` before `queue.shutdown`, the removal on reload, the `observe` check, the `source` column, the `by`/`source` consistency check, the wrong-loop check, and the tombstone lookup. Each must break at least one test that asserts the specific result or reason, not only a count. Record the tally in this issue.

## Implementation Order
1. **Spike (riskiest first): does a thread per source keep the daemon loop responsive?** A throwaway script, not committed: a daemon loop with a 10 ms heartbeat and a source loop on a second thread. Measure the worst heartbeat lag while the source (a) sleeps 10 s, (b) runs a pure-Python busy loop for 3 s, (c) runs one C call that holds the GIL for about 2 s (`sum(range(...))` sized on the machine), (d) has a call cancelled while its loop is blocked (confirm the coroutine sees `CancelledError` when the loop wakes and the completion signal reaches the daemon loop), and (e) signals completion after the daemon loop closed (confirm `RuntimeError` is the only exception). Expected: (a) under 15 ms, (b) a few switch intervals, (c) the whole C call. Write the numbers into this issue under "Spike result". **If (b) exceeds 100 ms, stop and report**: the subprocess model then needs an owner decision.
2. **The contract and the trust model (checkpoint).** `core/sources.py`; `docs/plugins.md` with both tables, the lifecycle, the limits, the results, the enabling rule and the threat model; `docs/decisions/0003-decision-sources-in-process.md` with the spike numbers; the queue's `source` column, `resolve(source=)` and `record_refused` with their `tests/test_queue.py` changes; `tests/test_plugins_doc.py`. Commit. **Stop here** (see Checkpoint).
3. `safe_text.visible` and `project_label` (refactor, existing tests unchanged and green), `daemon/source_request.py`, `daemon/source_answer.py`, their tests. Commit.
4. `daemon/plugin_runner.py` and `tests/test_plugin_runner.py`. Commit.
5. `tests/plugins/sources.py`, `daemon/source_hub.py`, `tests/test_source_hub.py` until green, race loop included. Commit.
6. `registry.load_enabled`, the `load_all` skip and the providers group; `load_source_specs`; the `[sources]` config table; the catalog keys; tests. Commit.
7. Daemon wiring (`sources=`, start in the background, stop order, reload), `cli._run`, `tests/daemon_helpers.py`, `tests/test_sources_daemon.py`. Commit.
8. The example, its end-to-end test, the `Makefile` typecheck path, README. Commit.
9. Mutation pass, then `check` once at delivery and `uv run mypy --strict --platform linux src tests examples/file-drop-source/src`, then the manual check.

## Spike result
Measured 2026-12-03 (Python 3.14.7, switch interval 5 ms, load about 12), a 10 ms heartbeat on the daemon loop and a 2 s daemon-side limit: (a) `time.sleep(10)` on the source thread, worst lag 11 ms, limit at 2.00 s, completion at 10.00 s; (b) pure-Python busy loop for 3 s, worst lag 20 ms (under the 100 ms threshold, so in-process stands); (c) one C call holding the GIL for about 1 s, the loop stalls about 1 s, as expected; (d) a call cancelled while its loop was blocked for 1.5 s saw `CancelledError` when the loop woke and the completion arrived at 1.51 s, lag 2 ms; (e) completion after the daemon loop closed raises only `RuntimeError`. The record is `docs/decisions/0004-decision-sources-in-process.md` (0003 was taken by FN-18).

## Security Considerations
- An enabled source in `decide` is a full approver: its `allow` passes `ask` rules. The design keeps that power behind an explicit config entry in a file only the user can write, makes it visible at every start, and lets a notifier run as `observe` with no answering rights.
- Installation grants nothing and imports nothing. A source name provided twice loads neither.
- Minimum exposure: the card rendering, revealed and capped; never the session id, the full `cwd`, the request key, the suggestions or the raw input structure. The docs state that enabling a source sends every request's commands and file contents to it, and probably to whatever service it talks to.
- A source can answer only a ticket it was issued, after a clean delivery, once, with `allow` or `deny`, never with a permanent rule, and never `allow` what it could not be shown in full. Its deny message is capped and checked for hidden characters; the docs name it as an injection path to the agent.
- A source cannot stall a request (the terminal and the console race it, and nothing waits on it), the daemon loop (own thread, daemon-side limits) or the log (rate limit before the thread hop, one fixed line for floods). Failures disable it for the run and revoke its tickets first.
- Every attempt that reaches validation is logged with `by: "source"` and the name, so a misbehaving source is visible afterwards. Logs carry fixed texts and the validated name only: no ticket, request key, message, tool input or exception message.
- Secrets: a source reads its own environment variable or the OS keychain itself; agent-desk stores none and the docs say not to put tokens in `config.toml`.
- Not protected (in the docs and the decision record): malicious enabled code, C code holding the GIL, interpreter crashes, memory.

## Pattern to Copy
- `src/agent_desk/core/inputs.py` (contract module), `src/agent_desk/views/approval/content.py` (pure formatter), `src/agent_desk/displays/virtual/security.py` (one refusal per check), `src/agent_desk/daemon/host.py::_disable` (disable for the run with a fixed log), `src/agent_desk/inputs/ch57x/driver.py::_to_loop` (thread hand-off), `tests/test_daemon_host.py` (real socket round trip with `FakeDisplay`), `docs/decisions/0001-macos-hid-via-ctypes.md` (decision record shape), and the FN-07 mutation runner.

## Verification
- Command: `check` is green (lint, `mypy --strict src tests examples/file-drop-source/src`, pytest, `uv build`), plus `uv run mypy --strict --platform linux src tests examples/file-drop-source/src`; at least 90 new tests.
- Command: `uv run pytest tests/test_source_request.py tests/test_source_answer.py tests/test_plugin_runner.py tests/test_source_hub.py tests/test_sources_daemon.py tests/test_plugins_doc.py tests/test_registry.py tests/test_queue.py -q` passes.
- Command: `uv run pytest tests/test_sources_daemon.py -q --durations=0` shows the blocking-source test well under 10 s (it must not wait for the source).
- Command: `uv run python -c "import dataclasses as d, agent_desk.core.sources as s; print([f.name for f in d.fields(s.SourceRequest)])"` prints exactly `['ticket', 'agent', 'project', 'session_tag', 'tool_name', 'body_kind', 'body', 'description', 'target', 'extras', 'complete', 'requested_at']`.
- Command: `uv build` then `unzip -l dist/*.whl | grep -c examples` prints `0` (the example is not shipped in the wheel).
- Manual check, in a temporary directory, never the real config or data directories: write a config with `[sources] decide = ["file-drop"]` and `[plugins.file-drop] dir = "<tmp>/drop"`; run `AGENT_DESK_CONFIG=<tmp>/config.toml XDG_DATA_HOME=<tmp>/data XDG_RUNTIME_DIR=<tmp>/run uv run --with ./examples/file-drop-source agent-desk run` and see the "can see every request and approve it" line; feed `tests/fixtures/claude/permission_request_bash.payload.json` to `agent-desk hook PermissionRequest` with the same environment; a `*.request.json` appears; write the matching `*.answer.json` with `allow`; the hook prints an allow; the log line in `<tmp>/data` has `"source":"file-drop"`. Then change the config to `observe`, answer a second request from the file and see `read_only` in the log; remove the source from the config and see it stop.

## Out of Scope
- Process isolation or sandboxing of sources, and any defence against a malicious enabled source.
- Remote transports, authentication or encryption between a source and its service (the source's own job).
- Always-allow or any `updated_permissions` from a source (FN-12 owns always-allow on the console), `pass`/defer from a source, and composing rules.
- Showing sources or their status on the LCD or the virtual page; a CLI to list or toggle sources; hot enabling without a restart.
- The usage data provider Protocol and its config key (FN-13), the quota source (FN-18).
- Per-tool or per-project scoping of a source, distribution signing or pinning, OpenTelemetry spans per source call, and Windows or Linux specifics.

## Checkpoint
- `Checkpoint: sim`, after step 2. The Protocols, the field-by-field table, the answer results, the limits, the `decide`/`observe` split, the `source` log column and the threat model are a public contract for third-party code that can approve commands, and changing them after plugins exist is a breaking change. Stop, run `check` once, and show the owner `core/sources.py`, `docs/plugins.md` and `docs/decisions/0003-decision-sources-in-process.md` (with the spike numbers) before writing the runner and the hub.

## Execution notes
- **Deviations from the plan.**
  - The decision record is `docs/decisions/0004-decision-sources-in-process.md`: `0003` was already taken. The Checkpoint section above keeps the plan's old number.
  - `BodyKind` moved to `core/sources.py`, and the approval model imports it from there, so the public contract doesn't import a view.
  - `project_label` moved from `views/approval/live.py` to `views/approval/content.py` so the request builder and the page share one implementation. `sanitize` was not refactored: `reveal()` is `visible(text, sys.maxsize)`.
  - `load_enabled` refuses a name that two distributions provide, and loads neither. That rule now applies to providers too, so the provider duplicate test changed from "the first one wins" to "neither".
  - `PluginRunner` has `call` (coroutine functions) and `call_sync` (the factory): mypy rejects `Awaitable[T] | T`.
  - `SourceHub` is always built, so `server.py` has no branch for "no sources". `load_source_specs` returns `LoadedSources(specs, problems)`, and a factory that raises during import reports `failed`, a third code next to `not_installed` and `ambiguous`.
  - Rate-limited answers count toward the refusal window, so a source that keeps hammering past the bucket is disabled as `flood` and doesn't just get `rate_limited` forever.
  - The CLI reads `[sources]` in `cli._source_specs`, which prints load problems through the catalog. A broken config gives no sources: the store reports the config error at start as before.
  - Hostile test sources answer through `answer_later`, which schedules the answer on the source's own loop, the way a real plugin would.
- **Found while testing:**
  - A runner freed the thread only when the completion signal from the plugin's thread reached the daemon loop, and that signal can arrive after the result does. Under load the next call (usually `start` right after the factory) found the runner busy, and a good source was disabled as `start_failed`. The runner now frees itself when the result arrives, and each call is numbered so a late signal from an old call frees nothing. Both orders have a test.
  - The hub tests used limits of a few hundred milliseconds for every call, and at load 300 to 360 a normal call overran them. The default test limits are now 5 s, with the tight ones only in the tests that measure an overrun.
  - Literal U+202E and U+200B characters ended up in two test files and in `docs/plugins.md` when writing them. They were replaced with escapes, and source files must not contain literal invisible characters.
- **Mutation pass:** 34 of 34 killed, after two rounds. The plan's list: consent gate, duplicate refusal, `load_all` skip, coroutine check, per-source tickets, the clean-return rule, revoke on raise, the allow/deny check, message cap, message reveal, message only on deny, the incomplete refusal, the cap setting `complete`, `reveal` in the builder, token bucket, in-flight cap, refusal window, failure breaker, reset on success, hung detection, the daemon-side limit, start limit, revoke before stop, `hub.stop` before `queue.shutdown`, removal on reload, the observe check, the `source` column, the by/source check, the wrong-loop check, the tombstone lookup, ticket `fullmatch`, the session id withheld and the project label. The runner fix added one, "free on result". In the first round, the in-flight cap and the refusal window survived, so each got its own test. In the second, `hub.stop` before `queue.shutdown` and "free on result" survived because they were only killed by other tests failing under load. Each now has a direct test, and the re-run of those mutants killed each one with the test meant for it.

## Manual check
Done on 2026-12-03 against a throwaway daemon. It used temp config, data and runtime dirs and web port 4238, with `uv run --with ./examples/file-drop-source agent-desk run`. The installed service kept running untouched (pid unchanged).
- Start printed the pt-BR line saying `file-drop` can see and approve every request, and the drop folder was created `0700`.
- A `PermissionRequest` sent through `agent-desk hook` wrote `<ticket>.request.json` (`0600`), with the project label, the command, the description and an 8-hex session tag. The session id and the path were absent. An `{"behavior": "allow"}` file returned `allow` to the hook. The drop folder emptied, and the log line had `by: source`, `source: file-drop`, `reason: decided`.
- An `allow` with a message was refused and logged as `invalid_answer`, and the request stayed open. A `deny` with a message then reached the hook with that message. Neither message text appears in the log or the daemon output.
