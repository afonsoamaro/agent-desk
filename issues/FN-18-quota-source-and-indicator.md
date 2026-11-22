# [FN-18] Quota percentages: source and live indicator

## Type
Functional · discovery first

## Description
Show the session-window and weekly-quota percentages (PP-05) with real numbers on the LCD and on the virtual display page.

The open question is where the numbers come from. Do not assume: the first step is to find out, from primary documentation and from what Claude Code itself exposes locally, whether a public, supported source exists (a field the agent hands to its status line or hooks, a local file, an API), whether it needs the user's credentials, and what it reports exactly (the product shows percent already used, so a source that reports remaining is converted; which windows, how often it changes). The answer decides the design.

## Requirements
- **Discovery, recorded in `docs/decisions/`**: the source chosen, the alternatives that lost and why, what the numbers mean, the refresh rate, and what is needed from the user. A source that needs a credential the engine would have to store is rejected unless the owner decides otherwise.
- If no public source exists, the engine ships the indicator behind a **data provider** plugin (the same seam the usage view uses), shows "no data" by default and documents how a private plugin supplies the numbers.
- The view host passes the numbers to every view's frame the same way for the LCD and the page; a view never reads them itself.
- A stale reading is shown as "no data" after a timeout; the indicator never shows an old number as current.
- No percentage, token or account detail is written to logs or spans.

## Scenarios
- Happy path: with the source available, the corner shows `25% / 87%` on every frame within the refresh period.
- Edge: the source disappears mid-session; after the timeout the corner shows `- / -` and nothing else changes.
- Error: a malformed or out-of-range value (negative, above 100, not a number) is treated as no data.

## Acceptance Criteria
- [ ] Decision record written with the source, the alternatives and the meaning of the numbers
- [ ] The indicator shows real numbers on the LCD frames and on the page from the same state
- [ ] Stale, missing and malformed values render as no data (tests)
- [ ] No credential is stored by the engine, and nothing sensitive is logged
- [ ] `make check` green

## Dependencies
- PP-05
- FN-06
- FN-16 (the data provider seam, if the source is a plugin)

## Checkpoint
sim, after the decision record: the source shapes privacy and the plugin API.

---

# Implementation Plan

## Prerequisites
- PP-05, FN-06, FN-08 and FN-13 are `done`. Work on a new branch `feat/FN-18-quota-indicator` from `main`.
- **FN-16 is no longer a dependency**: a public, credential-free source exists (below), so the engine ships it built in. The seam a private plugin uses to replace it is FN-13's data-provider Protocol (`core/providers.py`), not FN-16's decision sources. FN-08 and FN-13 are added dependencies `[assumed]`: the `[quota]` settings live in FN-08's config, and the provider seam and the `agent_desk.providers` group come from FN-13.
- Step 1 needs the owner at a terminal for a few minutes (a spike inside a real Claude Code session, with a Pro, Max or Ultra subscription). The spike never edits `~/.claude/settings.json`: it loads a temporary status line through `claude --settings <file>`. No step reads credentials, the keychain, OAuth tokens or `~/.claude.json`, and no step calls an endpoint other than what Claude Code itself does.
- This issue has a **checkpoint** after step 1 (the decision record) and a **human gate** in step 6 (whether the usage view's complete block shows the reset times).

## Reusable Code Found
- PP-05 (`src/agent_desk/views/quota.py`): `Quota(session: int | None, week: int | None)` with `Quota.of(session, week)` (anything outside 0..100, not an int, or a bool becomes `None`), the state colors and thresholds, `slot`, `draw_compact`, `draw_block`; `render_frame(..., quota=None)`, `render_usage(..., quota=None)`, `render_error(..., quota=None)`; `format_percent` in `views/usage/numbers.py`; catalog keys `quota.session`, `quota.week`, `quota.none`, `quota.usage.title`.
- FN-13: `core/providers.py` (`DataProvider[T]`, `ProviderKind` already includes `"quota"`, `PROVIDER_GROUP`), `daemon/providers.py` (`ProviderPoller`, `Reading`, `resolve_provider`), `ViewState.usage` and the host's `usage=` callable (the same pattern for the quota), `docs/providers.md`.
- `src/agent_desk/hook.py` and `cli.py::main`: a command that Claude Code runs often, dispatched before the parser, importing nothing heavy, always exiting 0. `src/agent_desk/daemon/transport.py::UnixTransport.send` (fire and forget, never raises, checks the runtime dir, the socket owner and the peer uid).
- `src/agent_desk/agents/claude_code.py`: pure parsing of Claude Code's untrusted JSON with fixed-token `Ignored` reasons and no logging. `src/agent_desk/daemon/server.py::event_from_wire` and `_handle` (peer uid check, one line per connection).
- `src/agent_desk/daemon/host.py`: `_state()`, `_frame_key()` and `_compose()` are the three places the quota enters. `src/agent_desk/displays/virtual/server.py` (`Console` Protocol, `_state()` JSON, `_page()`), `page.py` (`render_page`, the generated CSS) and `page.js` (`apply(state)`); `tests/js/page_harness.cjs` and `tests/test_web_page_behavior.py` drive the script under node.
- `schema/v1/event.json` and the schema agreement tests in `tests/test_events.py`: the pattern for a versioned wire contract other languages can read.

## Knowledge Registry
- Entries relied on: a status line command that starts a heavy runtime on every update saturated a machine, so `agent-desk statusline` imports nothing heavy and a test enforces it; a hook that blocks runs in parallel with the terminal prompt (the reason the engine never stalls Claude Code here either: the status line client sends and exits); a documentation assistant once denied a feature that the documentation describes, so every fact below was checked against the documentation pages themselves; `re.match` with `$` accepts a trailing newline, so the marker validator uses `fullmatch`; `sys.platform` branches are typed differently on Linux, hence the Linux mypy run.
- New facts from this research are candidate entries once the spike confirms them (see "Registry candidates" in the delivery notes).

### Research done while planning (primary sources, read on 2026-11-05)
Verified, with the source:
- **Status line input carries the two numbers.** `code.claude.com/docs/en/statusline`, section "Available data": "`rate_limits.five_hour.used_percentage`, `rate_limits.seven_day.used_percentage` | Percentage of the 5-hour or 7-day rate limit consumed, from 0 to 100" and "`rate_limits.five_hour.resets_at`, `rate_limits.seven_day.resets_at` | Unix epoch seconds when the 5-hour or 7-day rate limit window resets". The example JSON shows floats (`23.5`, `41.2`).
- **When they are present.** Same page, "Fields that may be absent": "`rate_limits`: appears only for claude.ai Pro, Max, and Ultra subscribers, or behind a Claude apps gateway that sets a spend limit for you. Even then, it appears only after the first API response in the session. Each window (`five_hour`, `seven_day`, `spend_limit`) may be independently absent, and Claude Code drops a window once its `resets_at` time passes."
- **When the status line runs.** Same page, "When the status line updates": "Your script runs once when a session starts, including when you resume one. After that, it runs again when: A new assistant message arrives", `/compact` finishes, the permission mode or vim mode changes, the command changes, "A `refreshInterval` timer elapses, if you set one", and "A rate-limit window in the data your script last received reaches its `resets_at` time". "Claude Code debounces updates at 300ms" and "If a new update triggers while your script is still running, Claude Code cancels the in-flight script."
- **A progress marker exists.** Same page, "Available data": "`cost.total_api_duration_ms` | Total time spent waiting for API responses in milliseconds", and `session_id` "Unique session identifier".
- **Configuration.** Same page, "Manually configure a status line": a `statusLine` object with `type: "command"`, `command` (run in a shell, so a pipe works), optional `padding` and `refreshInterval`. `code.claude.com/docs/en/settings-reference`: `statusLine` has scope "Any file" (so a project's own `statusLine` replaces the user's there) and `disableAllHooks` turns off "hooks, a custom status line, and a custom `@` file suggestion command at once". `claude --help` (2.1.318, installed): "`--settings <file-or-json>` Path to a settings JSON file or a JSON string to load additional settings from".
- **Hooks carry no percentages.** `code.claude.com/docs/en/hooks`, "Common input fields" (`session_id`, `prompt_id`, `transcript_path`, `cwd`, `scratchpad_dir`, `permission_mode`, `effort`, `hook_event_name`, plus `agent_id`/`agent_type`) and every event's input section: no rate-limit field. The only related items are the `StopFailure` error type `rate_limit` and the `Notification` matcher values `quota_auto_resume_fired`, `quota_auto_resume_stale`, `quota_auto_resume_disabled`: events, not numbers.
- **OpenTelemetry carries no percentages.** `code.claude.com/docs/en/monitoring-usage`, the metrics table: token, cost (`claude_code.cost.usage`, "Cost of the Claude Code session", USD), lines, sessions and similar; no rate-limit or quota metric or event.
- **The CLI exposes none.** `claude --help` (2.1.318) has no flag or subcommand that prints usage or limits.
- Measured on the local transcripts (shape only): 46 of 118k assistant lines carry an undocumented `quotaLimits` object (`status`, `rateLimitType`, `resetsAt`, overage fields), present only when a limit is hit, with no percentage.

Not verified (the spike in step 1 checks the first three):
- That `rate_limits` actually reaches a status line command for the owner's account on the installed version.
- That a `statusLine` loaded with `--settings` replaces the one in the user's settings for that session.
- That `cost.total_api_duration_ms` stays the same when the status line re-runs without a new API response (a permission-mode change, a `refreshInterval` tick) and grows with each response.
- Whether the percentages include usage from other clients of the same account (the web app, another machine): the documentation does not say. The README says "as reported by Claude Code".
- The precision of `used_percentage` and whether subagent responses update it.

## Architecture Decisions
- **Source: Claude Code's documented status line input**, written up in `docs/decisions/NNNN-quota-from-the-status-line.md` (NNNN is the next free number in `docs/decisions/`; `0002` unless another record landed first). Alternatives that lost: hooks and OpenTelemetry (they do not carry the numbers); the transcripts' `quotaLimits` (undocumented, no percentage, only when limited); an HTTP endpoint called with the user's OAuth token (undocumented, needs a credential the engine would have to read or store, which the issue rejects); the gateway's `spend_limit` (only behind a Claude apps gateway, and it measures spend, not the session and weekly windows; ignored `[assumed]`).
- **Meaning**: "session" is Claude Code's rolling `five_hour` window and "week" is its `seven_day` window, both **percent already used** as Claude Code reports it, so no conversion from "remaining" is needed. Shown as an integer, **rounded down** (`math.floor`) `[assumed]`: the screen never claims more than is used and shows `100%` only when the window is full, which matches PP-05's critical state.
- **What the user provides**: a claude.ai Pro, Max or Ultra login in Claude Code (an API-key user never gets `rate_limits`; the indicator then shows `- / -`, and the README says why), and a `statusLine` entry that runs `agent-desk statusline` (the README shows the two forms below). Nothing else: no credential, token or account id. The engine stores none and reads none.
- **A new command, `agent-desk statusline`**, that Claude Code runs as its status line. It reads the JSON on stdin (at most 1 MiB is parsed), extracts the two windows and a marker, sends one line to the daemon over the existing unix socket and exits 0, always, within a short budget. Two forms:
  - `agent-desk statusline` prints a one-line status of its own, the PP-05 labeled compact text (`session 25% · week 87%`, `-` per missing window) from the numbers in that very payload, for a user who has no status line.
  - `agent-desk statusline --pass | <their own command>` copies stdin to stdout **byte for byte**, closes stdout, and only then talks to the daemon, so a user who already has a status line keeps it: theirs reads exactly what Claude Code sent. agent-desk never runs anybody's command.
  - It is dispatched in `cli.py::main` before the parser (like `hook`), imports no Pillow, asyncio or OpenTelemetry (a subprocess test checks `sys.modules`), connects with a 0.25 s timeout (`UnixTransport(path, connect_timeout=0.25)`, a new keyword with the current 1.0 s as default), and never prints an error: a daemon that is down simply gets nothing.
- **Parsing is pure, in the Claude Code adapter.** `agents/claude_code.py::parse_statusline(raw: bytes) -> StatusReport | Ignored`: a JSON object; no `rate_limits` key or a non-object means `Ignored("no_rate_limits")` and nothing is sent (the session has had no API response yet, so there is no information, and "absent" must not erase a good reading). Per window, `used_percentage` must be an int or float (not a bool), finite and from 0 to 100, and `resets_at` an int (not a bool) from 0 to 2**40; anything else makes **that window** `None`, which is "no data" (the issue's malformed and out-of-range rule). `StatusReport(session: Window | None, week: Window | None, marker: str | None)`.
- **The marker keeps an old number from looking new.** The client computes `marker = blake2b(f"{session_id}\0{total_api_duration_ms}", digest_size=8).hexdigest()` when both fields are present (else `None`). The session id never leaves the client process; only the 16-hex digest does. The daemon ignores a report whose marker it saw among the last 256: a re-run without a new API response (a mode change, a `refreshInterval` tick, an idle session's resume) carries the same marker and so cannot refresh the reading's age or overwrite a newer reading from another, active session. A report with no marker is accepted with the time of receipt `[assumed]` (best effort if Claude Code drops the field).
- **Freshness and expiry**, in one pure function, `core/quota.py::percents(reading, now, stale_after) -> tuple[int | None, int | None]`: no reading, a reading older than `stale_after` seconds (`now - as_of`), or one dated more than 60 s in the future is `(None, None)`; a window whose `resets_at` has passed is `None` (Claude Code drops it too; the numbers after a reset are unknown until the next response). `quota.stale_seconds` defaults to **900** (15 minutes) `[assumed]`: long enough to survive a pause in an active session, short enough that an idle afternoon does not show a morning's number as current; 60 to 86400 in the config. The issue's edge case (the source disappears mid-session) is exactly this timeout.
- **Several sessions, one account**: the newest fresh report wins, whatever session sent it, since the limits are per account `[assumed]`. Two accounts on one machine would alternate; the README says the indicator assumes one.
- **Refresh rate**: event-driven. A report reaches the daemon within the status line's 300 ms debounce plus the client's run time, and the host's one-second tick draws it; so the corner changes within about 1.5 s of an assistant message. The README recommends not setting `refreshInterval` for this command: a tick carries no new number.
- **Types**: `core/quota.py` holds `Window(used: float, resets_at: float | None)`, `QuotaReading(session: Window | None, week: Window | None, as_of: float)`, `check_quota(value: object) -> QuotaReading | None` (the validator for plugin output, same bounds as the parser) and `percents`. Stdlib only.
- **Built-in provider: a push inbox, behind the same seam.** `daemon/quota.py::QuotaInbox` with `offer(report, now)` (marker check, then `latest = QuotaReading(report.session, report.week, as_of=now)`) and `latest`. `daemon/quota.py::quota_from_wire(message) -> StatusReport | None` re-validates every field of the wire object (the socket is the trust boundary, not the client). `quota.provider = "statusline"` (the default) uses the inbox; any other name is resolved through FN-13's `resolve_provider(name, "quota", ...)` and polled by `ProviderPoller` every 15 s with a 10 s timeout `[assumed]`, its values checked by `check_quota`, and status line reports are then ignored (one fixed log line); `"none"` turns the indicator's data off (always `- / -`). This is how a private plugin supplies the numbers from somewhere else, and `docs/providers.md` documents it with a minimal example.
- **The wire message**: `{"v": 1, "quota": {"session": {"used": 23.5, "resets_at": 1738425600} | null, "week": {...} | null, "marker": "<16 hex>" | null}}`, described by a new `schema/v1/quota.json` that a test keeps in agreement with the parser, like `event.json`. Same `v` (the envelope is unchanged; the daemon dispatches on the key). `server.py::_handle` parses the line once: `"quota"` goes to `quota_from_wire` and the inbox, anything else to the existing event path (`event_from_wire` keeps its signature for its tests and wraps a new `event_from_message`). No reply is sent for a quota line. The peer-uid check already runs first, so only the user's own processes can report; a same-user process could feed false numbers, which is the same trust the hook already has and can only change what the corner says, never a decision.
- **The host passes the numbers to every view, the same way for the LCD and the page.** `ViewState.quota: Quota = Quota(None, None)` (PP-05's type). `ViewHost(..., quota: Callable[[], Quota] | None = None)`; `_state()` sets it each refresh; **`_frame_key` adds `state.quota` itself**, so a change redraws every view without each `state_key` having to remember it; `_compose` passes it to `render_error`; a public `ViewHost.quota()` returns the current value for the page. The daemon's callable is `lambda: Quota.of(*percents(source(), now(), stale))`. Views pass `quota=state.quota` to their renderers and never read a source: `ApprovalLiveView.render` and `UsageLiveView.render` change by one argument each. Live views always pass a `Quota`, never `None`, so the indicator is drawn on every live frame (PP-05's `None` stays the preview-only default).
- **The usage view's complete block may show when each window resets** (the "extra detail the data source provides" PP-05 left to this issue): `resets 14:32` under the session bar and `resets Fri 09:00` under the week bar, the time from `format_time` and the day from new catalog keys `quota.day.mon` to `quota.day.sun`. This is a visual change, so step 6 is a gate: the owner sees the block with and without the line. With the line, `ViewState` also gains `quota_resets: tuple[datetime.datetime | None, datetime.datetime | None] = (None, None)` (local times, `None` when the window has no data); without it, that field and the day keys are not added.
- **The page's text for screen readers.** The frame image already carries the indicator for sighted users. `render_page` gains `quota_text: str = ""`, written into `<p class="quota-text" aria-live="polite">`, visually hidden by a rule in the generated stylesheet (position, size, `clip-path`, `overflow`, `white-space`; no color). The sentence is built by one function, `quota_sentence(quota, loc)`, next to PP-05's text builders: `Session window: 25% used. Weekly quota: 87% used.`, or `no data` per window. `server.py::_state()` adds `"quota": quota_sentence(console.quota(), loc)` to the event JSON, `_page()` passes it for the first paint, and `page.js::apply` sets `textContent` only when it differs, so a screen reader hears a change once (the integer changes a few times an hour, not per message) `[assumed]`. `Console` gains `quota() -> Quota`. The read-only page could already see the numbers in the frame image, so the JSON adds no exposure.
- **No Pillow in the client means a small move.** The labeled compact text, the screen-reader sentence and `Quota` itself go to a Pillow-free module, `src/agent_desk/views/quota_text.py`, which `views/quota.py` re-exports (refactor, no behavior change: PP-05's tests pass unchanged). `views/usage/__init__.py` imports `render_usage` and `mock_models` inside `UsageView.mock_frames` instead of at module level, so importing `views/usage/numbers.py` (for `format_percent`) no longer loads Pillow.
- **Nothing sensitive is logged or traced.** No log line or span attribute carries a percentage, a reset time, a marker, a session id, a path or anything from the status line JSON. Fixed texts only: `"quota report ignored: malformed"` and `"quota report ignored: another provider is configured"`, each logged once per run; the plugin poller's failures use FN-13's fixed lines. The client logs nothing at all.

## Files to Create
| File | Purpose |
|------|---------|
| `docs/decisions/NNNN-quota-from-the-status-line.md` | The decision record (step 1) |
| `src/agent_desk/core/quota.py` | `Window`, `QuotaReading`, `check_quota`, `percents` |
| `src/agent_desk/statusline.py` | `run_statusline(args, stdin, stdout, env, transport, loc)`: the client |
| `src/agent_desk/daemon/quota.py` | `QuotaInbox`, `quota_from_wire` |
| `src/agent_desk/views/quota_text.py` | `Quota` (moved), the compact and labeled texts, `quota_sentence` |
| `schema/v1/quota.json` | The wire object's JSON Schema |
| `tests/fixtures/claude/statusline_*.json` | Status line payloads: full, no `rate_limits`, one window only, out of range (negative, 100.5, `NaN` as a string, `true`, `"25"`), spend limit only, a large unrelated payload; generic values only |
| `tests/test_quota_core.py` | `percents`, `check_quota` |
| `tests/test_statusline.py` | `parse_statusline`, the client in both forms, the marker, the import test, the timeout |
| `tests/test_quota_daemon.py` | The wire, the inbox, provider selection, the host, the views, the page state, the logs |

### The decision record
- Pattern to copy: `docs/decisions/0001-macos-hid-via-ctypes.md` (Status, Context, Decision, Measured, Alternatives that lost, Consequences). Sections: Status (`accepted (checkpoint of FN-18)`); Context; Decision (the source and the two command forms); **Verified against the source** (the quotes above with page and section names, plus the spike's results); **Not verified** (what is left of that list); Alternatives that lost (each with why); Meaning of the numbers (windows, percent used, rounding, no conversion); Refresh rate and staleness (event-driven, marker, 900 s, reset expiry); What the user provides; Consequences (a project with its own `statusLine` or `disableAllHooks` gets no numbers; API-key users never do; one account assumed; the plugin route). No owner data in it: only shapes, booleans and the version.

### statusline.py, core/quota.py, daemon/quota.py
- Pattern to copy: `src/agent_desk/hook.py` (fast start, always 0, injected stdin/stdout/env/transport), `src/agent_desk/core/events.py` (frozen dataclasses with a docstring that states the rule), `src/agent_desk/daemon/server.py::event_from_wire` (field-by-field rebuild of untrusted wire data).

### views/quota_text.py
- Pattern to copy: `src/agent_desk/views/usage/numbers.py` (pure text, per locale, no drawing).

### schema, fixtures and tests
- `schema/v1/quota.json` copies the style of `schema/v1/event.json` (draft, `$id`, `additionalProperties: false`). The status line fixtures go next to the hook fixtures in `tests/fixtures/claude/` and its README gains a line for them. `tests/test_statusline.py` copies `tests/test_hook.py`, `tests/test_quota_daemon.py` copies `tests/test_input_daemon.py` and `tests/test_web_server.py`, and `tests/test_quota_core.py` copies `tests/test_events.py`.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/agents/claude_code.py` | `parse_statusline`, `StatusReport` |
| `src/agent_desk/cli.py` | `statusline` in `COMMANDS` (help text) and dispatched before the parser like `hook`, with `--pass` |
| `src/agent_desk/daemon/transport.py` | `UnixTransport(..., connect_timeout=CONNECT_TIMEOUT)` |
| `src/agent_desk/daemon/server.py` | Parse once, dispatch quota lines to the inbox; `event_from_message`; the quota source from `config.quota` (inbox, plugin poller or none); `quota=` to the host; `now` seam for tests |
| `src/agent_desk/daemon/host.py` | `quota=` callable, `ViewState.quota`, `_frame_key` includes it, `_compose` passes it to `render_error`, public `quota()` |
| `src/agent_desk/views/contract.py` | `ViewState.quota: Quota = Quota(None, None)` (and `quota_resets` if the gate keeps the line) |
| `src/agent_desk/views/approval/live.py`, `src/agent_desk/views/usage/live.py` | Pass `quota=state.quota` (and the resets to the block) |
| `src/agent_desk/views/quota.py` | Re-export `Quota` and the texts from `quota_text.py`; the reset line in `draw_block` if the gate keeps it |
| `src/agent_desk/views/usage/__init__.py` | Lazy imports inside `mock_frames` |
| `src/agent_desk/displays/virtual/server.py` | `Console.quota()`, `"quota"` in `_state()`, `quota_text` in `_page()` |
| `src/agent_desk/displays/virtual/page.py` | `quota_text` argument, the `<p class="quota-text" aria-live="polite">`, the visually-hidden rule |
| `src/agent_desk/displays/virtual/page.js` | Update the quota text in `apply` when it differs |
| `tests/js/page_harness.cjs`, `tests/test_web_page_behavior.py` | A scenario: two state events with different quota text, then a repeat; the element changes twice |
| `src/agent_desk/config.py` | `[quota]`: `provider` (default `"statusline"`), `stale_seconds` (default 900, 60 to 86400) |
| `src/agent_desk/messages/{en,pt-BR,es}.json` | Below |
| `docs/providers.md` | The quota kind: `QuotaReading`, `as_of`, the validator, the config, a minimal plugin example, secrets from the plugin's own environment variable |
| `README.md` | "Quota indicator": what the numbers are, who gets them, the two `statusLine` forms (a JSON snippet for each), no `refreshInterval`, the project-scope and `disableAllHooks` caveats, the 15-minute staleness, `quota.provider` |
| `tests/test_cli.py`, `tests/test_view_host.py`, `tests/test_web_server.py`, `tests/test_web_page.py`, `tests/test_config.py` | The new command, state, key and page parts |
| `issues/_index.md` | FN-18 dependencies (FN-16 out, FN-08 and FN-13 in), then `done` after delivery |

Catalog keys (en / pt-BR / es): `cli.cmd.statusline.help`: `Status line for Claude Code: reports the usage limits to the daemon` / `Linha de status do Claude Code: informa os limites de uso ao daemon` / `Línea de estado de Claude Code: informa los límites de uso al daemon`; `cli.arg.pass`: `Copy the input to the output for another status line command` / `Copia a entrada para a saída, para outro comando de linha de status` / `Copia la entrada a la salida, para otro comando de línea de estado`; `quota.sr.session`: `Session window: {percent} used.` / `Janela da sessão: {percent} usada.` / `Ventana de la sesión: {percent} usada.`; `quota.sr.session.none`: `Session window: no data.` / `Janela da sessão: sem dados.` / `Ventana de la sesión: sin datos.`; `quota.sr.week`: `Weekly quota: {percent} used.` / `Cota semanal: {percent} usada.` / `Cuota semanal: {percent} usada.`; `quota.sr.week.none`: `Weekly quota: no data.` / `Cota semanal: sem dados.` / `Cuota semanal: sin datos.`; if the gate keeps the reset line, `quota.resets`: `resets {when}` / `renova {when}` / `se renueva {when}` and `quota.day.mon` to `quota.day.sun`: `Mon`..`Sun` / `seg`, `ter`, `qua`, `qui`, `sex`, `sáb`, `dom` / `lun`, `mar`, `mié`, `jue`, `vie`, `sáb`, `dom`; the config error texts for the new keys.

Do not touch the approval queue, the decision log, the hook command, the theme, PP-05's layout and thresholds, or the user's Claude Code settings.

## Data Requirements
- No file of its own. The latest reading lives in memory only and is lost on restart (the next assistant message brings it back). The config gains `[quota]` (optional keys, no migration).

## Testing Strategy
- `tests/test_quota_core.py`: `percents` for no reading, fresh, exactly at and just past `stale_after`, dated in the future, one window past `resets_at` and the other fine, 0, 100, 99.99 (floors to 99), 100.0 (100); `check_quota` refuses a bool, `NaN`, `inf`, negative, above 100, a string, a non-`QuotaReading`, an `as_of` in the future beyond 60 s, and keeps a valid one.
- `tests/test_statusline.py`:
  - `parse_statusline` over every fixture: the full one gives both windows; no `rate_limits` is `Ignored` (nothing sent); one window only gives the other `None`; each out-of-range or wrongly typed value makes only its window `None`; `spend_limit` alone gives two `None` windows; a payload over 1 MiB is not parsed; invalid JSON, a list, a deeply nested value never raise.
  - The client with a fake transport: the default form prints the labeled text from the payload (`-` for a missing window) in the three locales; `--pass` writes stdin back byte for byte (including invalid UTF-8 and a payload over 1 MiB) and nothing else, closes stdout before sending, and still sends; the daemon down (a transport that fails) changes neither output nor the exit code (always 0); the sent message has exactly the schema's fields and never the session id, `cwd`, transcript path, model or cost (asserted on the fixture's known strings).
  - The marker is the same for the same session and duration, differs when the duration grows, and is `None` when either field is missing; it is 16 lowercase hex characters (`fullmatch`).
  - Startup: a subprocess `python -c "import agent_desk.statusline, sys; print(sorted(m for m in ('PIL', 'asyncio', 'opentelemetry') if m in sys.modules))"` prints `[]`; the connect timeout is 0.25 s (a fake listening socket that never accepts makes the client return within 1 s).
  - The wire object validates against `schema/v1/quota.json` (jsonschema, as in `tests/test_events.py`), and the schema rejects an extra field.
- `tests/test_quota_daemon.py`, with a real daemon on `short_dir()`, `web_port=0`, `drivers=()`, an injected clock:
  - **Happy path**: a quota line over the socket makes the host's `quota()` `Quota(25, 87)` and the next frame of the approval view, the usage view and the error frame differ from the same frame with `Quota(None, None)` only inside PP-05's slot (and the usage block); the virtual display's state JSON carries the sentence.
  - **Same state for the LCD and the page**: two fake displays of different sizes and the page get the same `Quota` in the same refresh.
  - **Edge**: no report for `stale_seconds` makes the corner `- / -` at the next tick and nothing else in the frame changes (diff outside the slot is empty); a window past `resets_at` goes to `-` while the other stays.
  - **Error**: malformed wire values (each bad type and range, an extra field, a marker of 15 or 17 characters or with a trailing newline) are ignored and logged once; a repeated marker does not refresh `as_of` and does not overwrite a newer reading from another marker; a report without a marker is accepted.
  - Provider selection: `"none"` is always `- / -`; a plugin name with an injected entry point is polled and its invalid values dropped; with a plugin configured, status line reports are ignored with one fixed log line; an unknown name falls back to `- / -` with one log line.
  - **Nothing sensitive is logged**: with distinctive numbers (`23.456`, `resets_at` `1234567890`) and a known marker, no log record, span attribute or exception text in caplog or the in-memory span exporter contains them, in every path above.
  - A key press during all this still decides only through the approval view (the existing safety tests pass unchanged; one new test sends quota reports between a frame and a key press and the decision is the one shown).
- `tests/test_web_page_behavior.py` (node): the quota text element exists, starts with the server's sentence, changes on a state event with a new sentence and is not rewritten when the sentence repeats.
- Mutation pass (throwaway runner, as in FN-07 and FN-02): remove the range check, the bool check, the finite check, the per-window `None`, the "no `rate_limits` sends nothing" rule, the marker LRU, the stale check, the future check, the reset expiry, the floor (use `round`), the wire re-validation, the frame-key inclusion, the pass-through order, the plugin validator; each must break a test.

## Implementation Order
1. **Spike, then the decision record (riskiest first).** Write a throwaway probe in the scratchpad (never committed) that reads the status line JSON on stdin and appends one line per run to a scratch file with **only**: the run's time, whether `rate_limits`, `five_hour` and `seven_day` are present, whether each `used_percentage` is a number in 0..100, whether each `resets_at` is an integer in the future, whether `cost.total_api_duration_ms` is present and whether it changed since the previous run (a boolean, comparing a hash kept in memory of the probe's last line), and the Claude Code version; it prints a fixed word as its status line. Write a scratch settings file `{"statusLine": {"type": "command", "command": "<absolute path of the probe>"}}`. **Stop and ask the owner** (with `AskUserQuestion`) to run `claude --settings <that file>` in any project, send two short prompts, toggle the permission mode once (shift+tab), wait 10 s and quit, then tell you. Read the scratch file. Expected: the fixed word shows instead of the owner's usual status line (`--settings` wins), `rate_limits` with both windows appears from the first response on, the duration changes with each response and not on the mode toggle. **If `rate_limits` never appears, stop**: the source does not work for this account and the plan falls back to shipping the indicator with `quota.provider = "none"` by default and the plugin route documented, which the owner decides at the checkpoint. If `--settings` does not replace the user's status line, record it (the spike can still run through a temporary `CLAUDE_CONFIG_DIR` only if the owner chooses to log in there; do not do it without asking). Then write the decision record with the research above, the spike's results and the remaining "not verified" items.
2. **Checkpoint (see below).** Stop, run `check`, show the decision record to the owner and ask before building.
3. `core/quota.py` and `tests/test_quota_core.py`; `views/quota_text.py` (the move, PP-05's tests unchanged), the lazy imports in `views/usage/__init__.py`; commit.
4. `parse_statusline`, the fixtures, `statusline.py`, the CLI dispatch and option, `connect_timeout`, `schema/v1/quota.json`, the catalog keys for the command, `tests/test_statusline.py`; commit.
5. `daemon/quota.py`, the server's dispatch and source selection, `[quota]` in the config, the host's `quota=` and frame key, `ViewState.quota`, the views passing it, the error frame; `tests/test_quota_daemon.py` except the page parts; commit.
6. **Human gate: the reset line in the complete block.** Render the usage `week-cost` frame in both orientations with `Quota(25, 87)` from a scratch script, once with the block as PP-05 left it and once with `resets 14:32` and `resets Fri 09:00` under the bars; save the PNGs, **stop, show the paths and ask with `AskUserQuestion`** whether to add the reset line (recommended: yes, it answers "when does this go back to zero" without leaving the desk) or keep the block as it is. Append the answer as "Block decision". Then build the chosen branch (the keys, `quota_resets` and the `draw_block` line only if yes).
7. The page: `quota_text`, the stylesheet rule, `page.js`, the harness scenario, `Console.quota()`; the page tests; commit.
8. Run `uv run agent-desk preview approval --out /tmp/fn18-a`, `preview usage` and `preview system`, and look at the changed PNGs; then a scratch script that renders the live approval and usage frames through a host with `Quota(25, 87)`, `Quota(None, None)` and `Quota(100, 100)` in both orientations: **look at them** (the slot is the same as PP-05's previews, nothing shifted).
9. `docs/providers.md`, README, the mutation pass, `make check` once at delivery, `uv run mypy --strict --platform linux src tests`.
10. Manual check (below).

## Security Considerations
- The status line JSON contains the session id, the working directory, the transcript path, the model, the repository and the cost. The client reads it, keeps four numbers and a one-way digest, and sends only those; nothing else leaves the client process, and the client writes no file and no log.
- No credential is read, stored or sent: the numbers come from what Claude Code already hands its own status line. No network access is added.
- The socket is the trust boundary: the daemon re-validates every wire field and accepts only the user's own uid (existing check). A false report can only change what the corner says. It cannot reach the queue, the decision path or the bindings, and the host's rule that a key acts only on a request a display accepted a frame for is untouched.
- `--pass` copies bytes and never executes anything; the user's own status line command is run by Claude Code, not by agent-desk.
- The page shows the numbers to whoever can read the loopback page, exactly as the frame image already does; actions still need the token.
- Logs and spans carry fixed texts only (tested with distinctive values in every path).

## Pattern to Copy
- `src/agent_desk/hook.py` (a fast client that never fails Claude Code), `src/agent_desk/agents/claude_code.py` (pure parsing of Claude Code JSON), `src/agent_desk/daemon/server.py::event_from_wire` (wire validation), `docs/decisions/0001-macos-hid-via-ctypes.md` (the record), `tests/test_hook.py` and `tests/test_input_daemon.py` (client and daemon tests with fakes), `tests/test_web_page_behavior.py` (the page script under node), the mutation runners of FN-07 and FN-02.

## Verification
- Command: `check` is green (lint, `mypy --strict src tests`, pytest, `uv build`), plus `uv run mypy --strict --platform linux src tests`; at least 60 new tests.
- Command: `uv run pytest tests/test_quota_core.py tests/test_statusline.py tests/test_quota_daemon.py tests/test_web_page_behavior.py -q` passes.
- Command: `uv run agent-desk statusline < tests/fixtures/claude/statusline_full.json` prints the labeled text with the fixture's floored percentages and exits 0 with no daemon running; `uv run agent-desk statusline --pass < tests/fixtures/claude/statusline_full.json | cmp - tests/fixtures/claude/statusline_full.json` exits 0.
- Command: `for i in $(seq 20); do uv run --offline agent-desk statusline < tests/fixtures/claude/statusline_full.json > /dev/null; done` under `time` takes under 6 s in all (under 0.3 s a run, uv included) on the owner's Mac; record the figure in the delivery notes.
- Command: `ls docs/decisions/` lists the new record, and it has the sections "Verified against the source" and "Not verified".
- Manual check: `uv run agent-desk run` and `uv run agent-desk open`; in another terminal `claude --settings <scratch file>` where the scratch file's `statusLine.command` is `'<absolute path of the venv's agent-desk>' statusline`; send one prompt. Within about 2 s the page's frame shows the two percentages in PP-05's corner on the approval and usage views, the status line shows the same numbers, and VoiceOver on the page reads the sentence. Quit Claude Code, set `quota.stale_seconds = 60` in a scratch config (`AGENT_DESK_CONFIG`), restart the daemon, send one prompt, quit, and after a minute the corner shows `- / -` while nothing else on the screen moves. Repeat with `--pass | <a scratch command that prints a fixed word>`: the fixed word shows and the corner still updates.

## Out of Scope
- An installer for the `statusLine` entry (FN-11 writes hooks only; editing the user's status line is a later issue with the same diff-and-confirm rules), and any edit of the user's Claude Code settings by this issue.
- The gateway's `spend_limit`, other agents' limits, several accounts, and any undocumented field or endpoint (`quotaLimits`, OAuth calls).
- A history or chart of the percentages, notifications on thresholds, and the pad's LEDs.
- Changing PP-05's layout, positions or thresholds (only the optional reset line, behind the gate).

## Checkpoint
- `Checkpoint: sim`, after step 1 (the decision record): the source decides what crosses the socket, what the engine must never log, and the shape of the plugin route. Stop, run `check`, show the record to the owner and ask before building anything on it.

## Block decision
Gate held on 2026-11-20 with the usage `week-cost` frame in both orientations, pt-BR, `Quota(25, 87)`, mock data only. **The owner chose to show the reset line** (the recommended option): `resets 14:32` under the session bar and `resets Fri 09:00` under the week bar. In landscape the project list gives up one row for it; portrait loses nothing. The line's room is kept even when a reset time is unknown, so nothing moves when it appears.

## Execution notes
- **Spike (step 1):** done with the owner on 2026-11-20, Claude Code 2.1.329, Max. `rate_limits` absent at session start and present with both windows from the first response on; `used_percentage` arrived as integers (the parser takes ints and floats); `--settings` replaced the user's status line for that session. A first attempt left no record and its cause was not found; the probe then also showed on the status line whether its write worked. Results and what is left unverified are in `docs/decisions/0003-quota-from-the-status-line.md`.
- **Deviations from the plan.**
  - The decision record is `0003`: `0002` was taken by FN-17.
  - `format_percent` already lived in `views/numbers.py` (PP-05 moved it), which loads no Pillow, so the lazy imports in `views/usage/__init__.py` were not needed and that file is unchanged.
  - The status line text follows `AGENT_DESK_LOCALE` or the system locale, not the config's `locale` key: reading the config would cost the command its startup budget.
  - `check_quota` takes the clock as an argument; the daemon validates a plugin's reading against its own clock (the same one the freshness rule uses).
  - The live usage view passes `resets` and the host has a second callable, `quota_resets`, next to `quota` (the owner kept the reset line at the gate). The reset times are part of the usage view's state key only, since no other view draws them.
  - `tests/web_helpers.py` (the fake console) gained `quota()`, and the expected live frames in `tests/test_approval_live.py`, `tests/test_usage_live.py` and `tests/test_view_host.py` now carry the no-data quota: every live frame reserves the indicator's row.
- **Mutation pass:** 15 of 15 killed (range, bool, the finite check on `as_of`, per-window `None`, no `rate_limits` sends nothing, the marker memory, stale, future, reset expiry, the floor, the wire re-validation, the frame key, the pass-through order, the plugin validator, the page's "only when it differs"). A first "finite" mutant on `used_percentage` survived because it was equivalent: NaN and the infinities already fail `0 <= x <= 100`. The redundant check was removed there and on `resets_at`, and kept on `as_of`, where NaN would pass both comparisons.
- **Timing:** 20 runs of `uv run --offline agent-desk statusline` on the full fixture took 1.28 s in all (64 ms a run, uv included), load about 5.
- **Visual check:** previews unchanged (22, 14 and 12 frames); live approval and usage frames through a real host with `Quota(25, 87)`, `Quota(None, None)` and `Quota(100, 100)` in both orientations: the indicator sits in PP-05's row and nothing shifts.
- **Manual check:** done with the owner on 2026-11-21 and 2026-11-22, Claude Code 2.1.330, on the virtual display.
  - Plain form: after one prompt the status line showed `sessão N% · semana M%` and the page's frame showed the same numbers; the usage view drew both bars with their reset times.
  - Staleness: with `quota.stale_seconds = 60` the corner went from the numbers to `- / -` a little over a minute after the last response, and nothing else on the screen moved. The page's sentence read "sem dados" for both windows at the same time. A first attempt did not count: the old daemon, started without the scratch config, was still running, so a small launcher that stops it and starts the new one was used.
  - Pass-through: with `statusline --pass | <a command that prints a fixed word>` the status line showed the fixed word, and the page's sentence held the same two percentages that session reported.
  - VoiceOver was not run. The sentence in the live region was read straight from the page in each state.
