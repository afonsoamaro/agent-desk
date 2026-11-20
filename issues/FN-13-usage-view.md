# [FN-13] Usage view from local transcripts

## Type
Functional

## Description
Fill the PP-02 frames with real data from the user's local Claude Code session transcripts, so the console is useful when nothing is pending.

## Requirements
- Reader for the JSONL transcripts under the Claude Code projects directory: per session, project (from `cwd`), timestamps and token usage fields.
- Incremental: remember file offsets; never re-read whole files every refresh.
- Today and this week, per project, top 5 + "+N more"; refresh at most once a minute.
- Cost only when a price table is configured; otherwise hidden (no guessed prices).
- Reads only; never writes to the transcripts directory. Lines it cannot parse are skipped and counted.
- Implemented as a `agent_desk.sources`-style data provider so another usage source can replace it by config.

## Acceptance Criteria
- [ ] Aggregation tested on fixture transcripts, including a malformed line and a session crossing midnight
- [ ] Incremental read tested (second refresh reads only appended bytes)
- [ ] Cost hidden without a price table
- [ ] Frames render with real fixture data (snapshot)
- [ ] `make check` green

## Dependencies
- FN-06
- PP-02

---

# Implementation Plan

## Prerequisites
- FN-06, PP-02 and FN-08 are `done`. FN-08 is an added dependency `[assumed]`: the price table, the provider choice and `views.enabled` live in its config file (`src/agent_desk/config.py`, `ConfigStore`), and its schema refuses unknown keys, so this issue extends that schema instead of inventing a second file. If FN-08 is not done, stop and say so.
- Work on a new branch `feat/FN-13-usage-view` from `main`.
- This issue has a **spike on the real transcripts** (step 1, riskiest first), a **human gate** (step 2) and a **checkpoint** (after step 4, the provider contract that FN-18 and plugins build on).
- The transcripts directory is read only and only by the spike script, the provider and the manual check. No test reads it: every test uses fixtures or a temporary directory. Nothing read from it (project names, paths, ids, text) goes into a commit, a fixture, a log line, a span or this issue.

## Reusable Code Found
- `src/agent_desk/views/usage/`: `model.py` (`ProjectUsage(name, tokens, sessions)`, `Totals(input_tokens, output_tokens, cache_read_tokens, sessions, cost)` with `tokens = input + output`, `UsageModel(period, projects, totals, updated_at: datetime.time)`, `Period = Literal["today", "week"]`), `render.py` (`render_usage(model, size, theme, loc)`, `usage_bindings(period, loc)`, top 5 by capacity with `+N more`, `None` draws the empty state), `numbers.py` (`format_count`, `format_compact`, `format_money`, `format_time`), `mock.py`, and `UsageView.mock_frames()` behind the `usage` entry point. This issue fills the same model; it does not redraw anything.
- `src/agent_desk/views/contract.py`: `LiveView`, `BaseLiveView`, `ViewState(queue, theme, loc)`, `Consumed`, `Bindings`. `src/agent_desk/views/approval/live.py::ApprovalLiveView` is the live-view sibling to copy (state held in the view, `state_key`, `bindings`, `on_input`).
- `src/agent_desk/daemon/host.py::ViewHost`: views come from an explicit mapping in order; `_switch` moves between them on `knob_cw`/`knob_ccw` when the active view returns `None`; `_state()` builds the `ViewState` every refresh; `run()` refreshes every second and draws only when `_frame_key` changes. The usage view joins this table and is reachable by the knob with no host change beyond the state.
- `src/agent_desk/daemon/server.py::Daemon`: builds the host with `{"approval": ApprovalLiveView()}`; the `drivers=()` seam keeps hardware out of tests and `cli.py::_run` wires the real pad. The usage provider follows the same rule: a `usage=` argument, wired with the real transcripts only in `_run`.
- `src/agent_desk/core/registry.py`: `load_group(group, eps)` and `GROUPS`. `src/agent_desk/paths.py`: the `env` mapping style for every path.
- `src/agent_desk/config.py` (FN-08): hand-written validation per key, `ConfigError` naming the key, `ConfigStore.current`, `[views] enabled`, `[plugins.<name>]` free tables.
- `src/agent_desk/telemetry.py` and the daemon's tracer: spans with numeric attributes only.
- `tests/host_helpers.py` (`FakeDisplay`, `FakeInput`), `tests/test_view_host.py::Rig`, `tests/daemon_helpers.py` (`short_dir`, daemon runners), `tests/test_usage_view.py` (pixel checks, hostile names) and `tests/test_approval_live.py` for live-view tests.

## Knowledge Registry
- Entries relied on: an ISO timestamp without a zone is naive in Python and local in JavaScript, so the reader accepts only timestamps with an explicit zone and tests pin the zone by injection, never by the machine's; `re.match` with `$` accepts a trailing newline, so the model-key validator uses `fullmatch`; neighbouring quantifiers can make `re.search` quadratic on third-party text, so the line filter is a plain substring test, not a regex; a race test of one round passes without exercising the race, so the append-while-reading test repeats with new data and is proven by mutation.
- No entry covers the transcript format. What follows was measured read-only while planning (shape only: names, types and counts, never a value) and is a candidate entry once the spike confirms it.

### Transcript shape (measured while planning, Claude Code 2.1.318)
- Layout: one directory per project under `projects/`, one `<session>.jsonl` per session, and subagent transcripts under `<session>/subagents/` (some one level deeper, under `subagents/workflows/<run>/`). About 1,750 files and 2.2 GB in all on the planning machine; 375 files and 0.4 GB modified in the last 7 days; the longest single line was about 1 MB.
- Every line was valid JSON (0 bad lines in 528k). Lines are objects with a string `type`; about 30 types exist. Only `type == "assistant"` carries usage.
- An assistant line has: `sessionId` (str), `cwd` (str, present on every assistant line), `timestamp` (str, ISO 8601 UTC with milliseconds and a `Z` suffix, 24 characters, never decreasing within a file), `isSidechain` (bool), `requestId` (str, missing only on synthetic lines), `uuid`, `parentUuid`, `version`, `gitBranch`, `agentId` (subagents), and `message` (object) with `id` (str), `model` (str), `usage` (object) and `content` (list, never read).
- `message.usage` always has `input_tokens`, `output_tokens`, `cache_read_input_tokens`, `cache_creation_input_tokens` (int) and `cache_creation` (object with `ephemeral_5m_input_tokens`, `ephemeral_1h_input_tokens`, int); often `service_tier`, `inference_geo`, `speed` (str or null), `server_tool_use` (object with `web_search_requests`, `web_fetch_requests`, int), `iterations` (list), `output_tokens_details` (object with `thinking_tokens`).
- Synthetic lines: `message.model` starts with `<` (`<synthetic>`), usage all zero, no `requestId` (API errors and local messages). They are skipped.
- **One API response is written as several assistant lines** (one per content block) that share `message.id` and `requestId`: 39k of 57k response keys repeat, 61k extra lines. The usage is identical across the repeats in 97% of cases; otherwise a later line has a higher `output_tokens` (streaming), never lower. Counting lines would roughly double the totals.
- **Resumed and forked sessions copy earlier lines into a new file**: 764 response keys appear in more than one file, with their original timestamps. Dedupe must be global across files, not per file.
- Subagent lines have `isSidechain: true` and carry the **parent's** `sessionId` (19,556 of 19,591), not their file name.
- `cwd` can change inside one session (184 files had two or more); about 4% of assistant lines have a `cwd` inside `<repo>/.claude/worktrees/<name>`, and a few have the home directory.
- Token mix on one machine over one week, after dedupe: cache reads were about 290 times input plus output, cache writes about 24 times, and `input_tokens` (uncached input) about 1/500 of `output_tokens`. A line filter that requires both `"assistant"` and `"usage"` as substrings caught every assistant line in a sample of 27k lines with no false positive; reading the week window took about 25 s at about 16 MB/s (cold cache) with that filter.
- `cost-state` lines exist with a per-model `costUSD` that Claude Code computes itself; they are undocumented and are not used (see Architecture Decisions).
- The transcript format is not documented by Claude Code as a public contract (no page under `code.claude.com` describes it; only third-party write-ups do). Everything above can change with an update, which is why the reader is defensive and the provider seam exists.

## Architecture Decisions
- **The data-provider seam, defined once here and shared with FN-18 and plugins.** `src/agent_desk/core/providers.py`:
  ```python
  ProviderKind = Literal["usage", "quota"]
  PROVIDER_GROUP = "agent_desk.providers"


  class DataProvider[T](Protocol):
      """Supplies one kind of data to the views. `read` runs on a worker thread, never on the
      event loop, never twice at once, at most once per the poller's interval. It returns the whole
      current value (not a delta), or None when it has nothing yet. Raising is allowed: the poller
      logs a fixed line and keeps the last value. It must not log content, paths or names."""

      def read(self, now: datetime.datetime) -> T | None: ...
      def close(self) -> None: ...


  type ProviderFactory = Callable[[ProviderKind, Mapping[str, object]], DataProvider[object] | None]
  ```
  An entry point in `agent_desk.providers` is a factory: given the kind the daemon needs and the plugin's own `[plugins.<name>]` table, it returns a provider or `None` when it does not supply that kind. The daemon never trusts the value: every read passes a validator of the expected kind (`check_usage` here, `check_quota` in FN-18) and anything that fails it is dropped as if the read returned `None`. PEP 695 type parameters (`class DataProvider[T](Protocol)`), since ruff's `UP` rules flag `TypeVar`/`Generic` on py314.
- **A separate entry-point group, `agent_desk.providers`, not `agent_desk.sources`** `[assumed]`. The issue says "`agent_desk.sources`-style"; sources (FN-16) can approve commands and carry that security contract, providers only supply numbers to draw. Keeping them apart keeps the approval surface small and lets the provider contract stay simple. Added to `core/registry.py::GROUPS`.
- **The poller is daemon code**: `src/agent_desk/daemon/providers.py::ProviderPoller[T]` runs `provider.read` through `asyncio.to_thread` every `interval` seconds, with `asyncio.wait_for(..., timeout)`; while a read is still running (a timed-out thread cannot be cancelled) the next tick is skipped, so a slow provider never piles up threads. `latest: Reading[T] | None` (`Reading(value, at_ns)`, frozen) is what the host reads; it only changes when a read returns a value that passes the validator. A raise or a timeout logs one fixed line per distinct failure class (`"%s provider failed: %s"` with the kind and the exception class name, both fixed tokens) and keeps the last value. `stop()` cancels the task and calls `close()` once.
- **Data types in core, shared by provider and view.** `ProjectUsage` and `Totals` move from `views/usage/model.py` to `src/agent_desk/core/usage.py` (the model module re-exports them; a refactor with no behavior change, checked by the PP-02 tests passing unchanged). New there: `PeriodUsage(projects, totals)`, `UsageData(status: Literal["ready", "unavailable"], today: PeriodUsage, week: PeriodUsage, read_at: datetime.datetime)` (aware datetime), `Rates(input, output, cache_read, cache_write)` (USD per million tokens), and `check_usage(value: object) -> UsageData | None`: the right types, ints from 0 to 10**15, sessions to 10**9, at most 1,000 projects per period, names at most 256 characters, cost `None` or finite from 0 to 10**9, `read_at` aware. A plugin that returns anything else is ignored.
- **Per-project tokens: input plus output, where input includes cache writes** (confirms the PP-02 `[assumed]` with one correction, `[assumed]` until the gate). Measured: cache reads are about 290 times input plus output, so leaving them in the bars would flatten every bar (PP-02 was right); but uncached `input_tokens` alone is almost nil, so an "input" cell without cache writes would read as zero. `Totals.input_tokens = input_tokens + cache_creation_input_tokens`; `output_tokens`; `cache_read_tokens = cache_read_input_tokens`; per-project `tokens = input + output` as today. The model docstring states this.
- **Currency: US dollars, confirmed.** Claude Code's own price override (`modelPricing` in the settings reference) is "USD-per-million-token rates", with four rates per model: `input`, `output`, `cacheRead`, `cacheWrite` (one rate for both cache-write durations).
- **The price table is the user's, never bundled** `[assumed]` (SPECS leaves it open). A bundled table goes stale with the next price change and is a guessed price; the issue forbids that. In the config, mirroring Claude Code's own shape so users can copy it:
  ```toml
  [usage.prices."claude-example-1"]
  input = 3.0
  output = 15.0
  cache_read = 0.3
  cache_write = 3.75
  ```
  Each rate is a number from 0 to 10000 (the same bounds as Claude Code's), all four required. The key matches a transcript's `message.model` exactly, or as a prefix followed by `-` (so a dated snapshot id matches its model's row); the longest matching key wins; keys `fullmatch` `[a-z0-9][a-z0-9.\-]{0,127}`. **Cost is shown only when every counted message of the period has a row**; one model without a price hides the cell for that period (a partial sum would understate the cost silently), and a fixed line is logged once per run. The README says the figure is an estimate from the user's own rates, not a bill. Price changes in the config apply at the next read (the provider reads the rates through a callable over `ConfigStore.current`); every other `[usage]` key applies at startup.
  - Not used: the `cost-state` lines in the transcripts (undocumented, per session, only when Claude Code itself knows a price) and any price list fetched from the network.
- **Incremental reader: offsets by file identity.** `providers/transcripts/reader.py` keeps, per file path, a `FileCursor(dev, ino, offset, mtime_ns, size)`. A scan lists `*.jsonl` under the root with `os.scandir` (depth at most 5, never following a symlink to a file or a directory; the root itself may be a symlink, resolved once), then per file: same `(dev, ino)` and `size >= offset` reads only `[offset, size)`; a new inode or a smaller size (rotated, truncated, replaced) drops that file's contributions and reads it from 0; an unchanged `(size, mtime_ns)` is not opened at all. The offset only advances past the last `\n`, so a half-written final line is read again, whole, next time. Reads are 1 MiB chunks; a line longer than 16 MiB is skipped and counted, without buffering it. Files are opened with `os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)`: a symlink planted at a leaf is refused. A file whose `mtime` is older than the start of this week (minus one day of margin for time zones) is never opened, so a daemon starting on a large directory reads only what can count; files that age out of the window are dropped from the state.
- **Line parsing is pure.** `providers/transcripts/records.py::parse_line(raw: bytes) -> UsageRecord | Skip`: first the substring filter (`b'"assistant"' in raw and b'"usage"' in raw`, else `Skip("other")` without parsing), then `json.loads`, then field by field: `type == "assistant"`, `timestamp` parsed by `datetime.fromisoformat` and **refused if naive**, `sessionId` and `cwd` non-empty strings, `message.id` and `requestId` strings, `message.model` a string not starting with `<`, the four usage counts ints (not bools) from 0 to 10**12. `UsageRecord(key: bytes, at: float, session: str, cwd: str, model: str, input: int, output: int, cache_read: int, cache_write: int)` where `key` is a 16-byte BLAKE2b of `message.id`, a NUL and `requestId`: the raw ids are not kept. Any failure is a `Skip` with a fixed reason (`not_json`, `not_object`, `missing_field`, `bad_type`, `naive_time`, `too_long`); only `other` (a non-assistant line) is not counted as skipped.
- **Dedupe and aggregation.** `providers/transcripts/aggregate.py::Ledger` holds `seen: dict[bytes, Seen]` (the bucket and the counts already added for a response key) and `buckets: dict[BucketKey, Counts]` with `BucketKey(slot, project_key, session, model)` and `slot = int(at) // 900` (15-minute slots of UTC). A new key adds its counts; a repeated key adds only the positive difference of each field against what was added (the per-field maximum, which handles the streaming case) and never subtracts; a key already seen from another file is a repeat like any other. Per file the ledger remembers which keys that file contributed first, so dropping a file (truncated or aged out) removes exactly those contributions. Slots and keys older than the week start are pruned at every read. Memory stays bounded by the week window (about 10k response keys measured), not by the directory.
- **Today and this week in the local time zone, decided at read time.** Slots are UTC, and each slot's local date is computed when the periods are summed, with `datetime.fromtimestamp(slot * 900).date()` (the C library's local rules for that instant, so a DST change inside the week is handled). Not `datetime.now().astimezone()`, which is a fixed offset and would put the hour around a DST change on the wrong day. Every UTC offset in use is a multiple of 15 minutes, so a slot never straddles a local midnight. A time-zone change while the daemon runs is picked up at the next read, because nothing local is stored. The local-date function is injected (`local_date: Callable[[float], datetime.date]`) so tests use `ZoneInfo` zones and never the machine's.
  - Today: slots whose local date is today's. This week: from the local date of the week start up to today; **the week starts on Monday** `[assumed]` (ISO 8601, and the default in the three locales' main regions), configurable as `usage.week_start = "monday" | "sunday"`.
  - A session counts in a period when it has at least one counted response there, so a session crossing midnight counts in yesterday and today, and its tokens split at the response timestamps.
- **Sessions are distinct `sessionId` values; subagent tokens count.** Subagents carry their parent's session id, so they never inflate the session count, and their tokens are real consumption of that project, so they count `[assumed]`.
- **Project naming from `cwd`, per response.** `providers/transcripts/naming.py::project_of(cwd, home) -> tuple[str, str]` (a grouping key and a display name), pure, on `PurePosixPath`: a `cwd` inside `<root>/.claude/worktrees/<name>` belongs to `<root>` (the documented location of Claude Code's own worktrees); `cwd == home` is named `~`; `/` is `/`; otherwise the last component. Rows group by the key (the resolved root path, kept in memory only), so two different directories named `api` stay two rows, and when two rows share a display name both are shown as `parent/name`. Names are capped at 256 characters; the renderer already runs them through `sanitize` and `fit_text`.
- **`UsageLiveView`** (`src/agent_desk/views/usage/live.py`), a `BaseLiveView` holding `_period: Period = "today"`:
  - `on_input`: `key1` selects today and `key2` selects the week (both return `Consumed()`); `key3`, `knob_press` and the knob return `None`, so the host's default applies and the knob moves to the next view. It never returns `Decide` or `Defer`.
  - `bindings`: `usage_bindings(self._period, state.loc)`. `wants_focus`: always `False` (a request still preempts it).
  - `render`: builds the `UsageModel` for the period from `state.usage` with `updated_at` = the local time of `read_at`; `state.usage is None` draws the notice `usage.loading`; `status == "unavailable"` draws `usage.unavailable`; a period with no session draws `usage.empty.today` or `usage.empty.week`.
  - `state_key`: `(self._period, state.usage)` (the frozen data is hashable and small) plus the formatted update time.
- **The host passes the data; the view never reads it.** `ViewState` gains `usage: UsageData | None = None` (a keyword field with a default, so every existing construction keeps working). `ViewHost(..., usage: Callable[[], UsageData | None] | None = None)` calls it in `_state()`; the daemon passes `lambda: poller.latest.value if poller.latest else None`. A change reaches the screen at the host's next one-second tick through `state_key`.
- **Registered for the knob**: the daemon's view table becomes `{"approval": ApprovalLiveView(), "usage": UsageLiveView()}`, in that order, filtered by `config.views.enabled` when the config sets it (the approval view is always kept `[assumed]`: it is the safety core, and a config that dropped it would leave pending requests invisible). Applied at startup; a change of `views.enabled` needs a restart, as the README says.
- **Render notices.** `render_usage(model, size, theme, loc, notice: Notice = "empty.today")` where `Notice = Literal["empty.today", "empty.week", "loading", "unavailable"]` picks the catalog key of the centred message drawn when `model is None`, the same layout as today's empty frame. No new layout, so no gate for it.
- **Configuration** (`[usage]` in FN-08's schema, every key validated and an unknown one an error): `provider = "transcripts"` (or an entry-point name in `agent_desk.providers`, or `"none"` to switch the view's data off), `refresh_seconds = 60` (60 to 3600; the issue's "at most once a minute"), `week_start = "monday"`, `transcripts_dir` (optional absolute path; else `$CLAUDE_CONFIG_DIR/projects`, else `~/.claude/projects`, through a new `paths.claude_projects_dir(env)`, because a LaunchAgent does not inherit a shell's `CLAUDE_CONFIG_DIR`), and `[usage.prices.<model>]`.
- **Missing, unreadable and huge.** A missing or unreadable root returns `UsageData(status="unavailable", ...)` with empty periods and logs one fixed line on the transition (`"usage: transcripts directory unavailable"`), then checks again at each read; it becomes `ready` when the directory appears. An unreadable file is skipped and logged once (`"usage: a transcript file could not be read"`). Skipped lines are counted and reported as a span attribute, never their content. Bounds: the first read covers only files modified this week; after that a read with nothing new opens no file; memory is bounded by the week's responses; lines over 16 MiB are skipped. **Catch-up throttle**: the reader yields (`time.sleep(0.005)`) after every 8 MiB it reads, so the worker thread cannot hold the GIL long enough to delay a hook round trip; the spike measures whether this is needed and the plan keeps it either way (it costs about 0.3 s on a 0.4 GB catch-up).
- **Telemetry**: one span per read, `usage.read`, with numeric attributes only (`agent_desk.usage.files_opened`, `bytes_read`, `lines_skipped`, `responses`, `duration_ms`). No path, name, model or id.
- **A debug tool**, `python -m agent_desk.providers.transcripts`, like `inputs/ch57x/__main__.py`: it runs two reads on the configured directory and prints counts and timings only (files, bytes, seconds, responses, skipped lines, second-read bytes). It never prints a name, path, model or id. The spike and the manual check use it.

## Files to Create
| File | Purpose |
|------|---------|
| `src/agent_desk/core/providers.py` | `ProviderKind`, `PROVIDER_GROUP`, `DataProvider[T]`, `ProviderFactory` |
| `src/agent_desk/core/usage.py` | `ProjectUsage`, `Totals` (moved), `PeriodUsage`, `UsageData`, `Rates`, `check_usage` |
| `src/agent_desk/daemon/providers.py` | `Reading[T]`, `ProviderPoller[T]`, `resolve_provider(name, kind, plugins, eps)` |
| `src/agent_desk/providers/__init__.py` | Package docstring: built-in data providers |
| `src/agent_desk/providers/transcripts/__init__.py` | `TranscriptProvider` (reader + ledger + summary) and `create_provider` |
| `src/agent_desk/providers/transcripts/records.py` | `UsageRecord`, `Skip`, `parse_line` |
| `src/agent_desk/providers/transcripts/reader.py` | `FileCursor`, `TranscriptReader.scan(root, window_start, on_record)` |
| `src/agent_desk/providers/transcripts/aggregate.py` | `Ledger`, `summarize(ledger, now, local_date, week_start, rates) -> UsageData`, `price_for` |
| `src/agent_desk/providers/transcripts/naming.py` | `project_of`, `display_names` |
| `src/agent_desk/providers/transcripts/__main__.py` | The counts-only debug tool |
| `src/agent_desk/views/usage/live.py` | `UsageLiveView` |
| `docs/providers.md` | The provider contract for plugin authors (FN-18 adds the quota part) |
| `tests/transcript_helpers.py` | Builds fixture lines from compact specs (generic ids, cwds, models) |
| `tests/fixtures/transcripts/` | Hand-written fixture tree (below) |
| `tests/test_transcript_records.py` | `parse_line` over good, hostile and malformed lines |
| `tests/test_transcript_reader.py` | Incremental reads, truncation, replacement, partial lines, symlinks, bounds |
| `tests/test_usage_aggregate.py` | Dedupe, periods, time zones, sessions, cost, pruning |
| `tests/test_project_naming.py` | `project_of` and display-name collisions |
| `tests/test_providers.py` | The poller (interval, timeout, raise, validator, no overlap), `resolve_provider`, `check_usage` |
| `tests/test_usage_live.py` | The live view, the host wiring, the daemon table, the snapshot from fixtures |

Fixture tree (`tests/fixtures/transcripts/projects/`), generic names only (`/work/billing-api`, `/work/web-store`, `/work/a/api`, `/work/b/api`, `/home/dev`), fixed dates, ids like `msg_0001` and `req_0001`, models `claude-example-1` and `claude-example-2`: a main session file with streamed repeats (same key, growing output); a resumed session file that copies three earlier lines; a `<session>/subagents/` file with `isSidechain: true` and the parent's session id; a session whose responses cross local midnight; a file with one malformed line, one non-object line, one naive timestamp, a `<synthetic>` zero line and a final line without a newline; a `.claude/worktrees/feature-x` cwd; the home cwd; two `api` directories; a line of another `type` whose text contains `"assistant"` and `"usage"`. The fixture README says the shape mirrors measured transcripts and no line comes from a real one.

### core/providers.py and core/usage.py
- Pattern to copy: `src/agent_desk/core/inputs.py` (frozen slotted dataclasses and Protocols with a docstring that states the contract). Stdlib only.

### daemon/providers.py
- Pattern to copy: `src/agent_desk/daemon/host.py::run` (an asyncio loop that never dies on an exception and logs the class name only). `resolve_provider` returns the built-in for its name without touching entry points; otherwise it imports **only the entry point the config names** (never the whole group: an installed plugin the user did not enable must not run), calls the factory with the kind and `config.plugins.get(name, {})`, and returns `None` (logged once, fixed text) for an unknown name, a factory that raises or one that returns `None`. FN-16's plan adds `registry.load_enabled(group, names, eps)` with exactly this rule and the same `agent_desk.providers` group: use it if FN-16 is merged; if not, add `load_enabled` here with that signature and semantics (load by name only, warn on a missing name, first of a duplicate wins) so FN-16 finds it, and add the group to `GROUPS` only if it is not there yet.
- `ProviderPoller` takes the call strategy as an argument (`call: Callable[[Callable[[], T | None]], Awaitable[T | None]]`, default `asyncio.to_thread`), so FN-16's per-plugin runner can be passed in for third-party providers without changing the poller; the built-in transcript reader keeps the default.

### providers/transcripts/*
- Pattern to copy: `src/agent_desk/agents/claude_code.py` for pure parsing of untrusted JSON with fixed-token reasons and no logging, and `src/agent_desk/displays/virtual/session.py` for the careful file opening. `TranscriptProvider.read(now)` = scan, prune, summarize; `close()` drops the state.

### views/usage/live.py
- Pattern to copy: `src/agent_desk/views/approval/live.py`. It must not import `os`, `pathlib` or `open` (the PP-02 test that greps `views/usage/` stays green).

### docs/providers.md, the fixtures and the tests
- `docs/providers.md` follows the README's tone and sections for a contract: what a provider is, the factory signature, the kinds, what the daemon validates, threading and timeouts, config (`usage.provider`, `[plugins.<name>]`), a minimal example provider in a code block, and "never log content". The fixture tree copies the convention of `tests/fixtures/claude/` (a README saying the data is synthetic). `tests/transcript_helpers.py` copies the shape of `tests/web_helpers.py`. Each test file copies its nearest sibling: records from `tests/test_claude_adapter.py`, the reader and aggregate from `tests/test_decision_log.py` (files in `tmp_path`), the poller from `tests/test_daemon_host.py`, the live view from `tests/test_approval_live.py`.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/views/usage/model.py` | Import `ProjectUsage`, `Totals` from `core/usage.py`; docstring: input includes cache writes |
| `src/agent_desk/views/usage/render.py` | `notice` argument for the centred message when `model is None` |
| `src/agent_desk/views/contract.py` | `ViewState.usage: UsageData | None = None` |
| `src/agent_desk/daemon/host.py` | `usage=` callable, used in `_state()` |
| `src/agent_desk/daemon/server.py` | `usage: DataProvider[UsageData] | None = None` argument; the poller task started in `start()` and stopped right after the drivers in `stop()`; the view table with `usage` and `views.enabled` |
| `src/agent_desk/cli.py` | `_run` builds the configured usage provider (the transcripts by default) and passes it; tests never reach it |
| `src/agent_desk/config.py` | The `[usage]` section and its validation; `usage.prices` table with the key rule and the rate bounds |
| `src/agent_desk/paths.py` | `claude_projects_dir(env)` |
| `src/agent_desk/core/registry.py` | `agent_desk.providers` in `GROUPS` and `load_enabled`, unless FN-16 already added them |
| `src/agent_desk/messages/{en,pt-BR,es}.json` | `usage.loading`: `Reading sessions…` / `Lendo sessões…` / `Leyendo sesiones…`; `usage.unavailable`: `No session transcripts found` / `Nenhuma transcrição de sessão encontrada` / `No se encontraron transcripciones de sesiones`; `usage.empty.week`: `No sessions this week` / `Nenhuma sessão nesta semana` / `No hay sesiones esta semana`; config error texts for the new keys |
| `tests/test_view_host.py`, `tests/test_input_daemon.py`, `tests/test_registry.py`, `tests/test_config.py`, `tests/test_paths.py` | The new group, keys and path; daemon tests that turn the knob with an empty queue now reach the usage view, changed deliberately with the reason in the commit |
| `README.md` | "Usage view": what it reads (read only), today and week, the week start, the token measure, the price table (copy of the shape above, estimate not bill), the provider setting, the debug tool, and that `views.enabled` applies at restart |
| `issues/_index.md` | FN-13 to `done` after delivery |

Do not touch the PP-02 layout, the theme, the strip, the approval view, the queue or the transport.

## Data Requirements
- Read only: the Claude Code projects directory. Nothing is written anywhere by the provider; no cache file, no state on disk (a restart re-reads the week window, about 25 s measured).
- The config file gains the `[usage]` section (FN-08's file, no migration: every key is optional).

## Testing Strategy
- `tests/test_transcript_records.py`: a good line gives the record (key is 16 bytes, ids not kept); every skip reason; a bool where an int belongs, a negative count, a count over 10**12, a naive timestamp, a `<synthetic>` model, missing `requestId`, a non-assistant line containing both filter words (parsed and returned as `other`), a line of 10,000 nested lists (no crash), and the hostile strings from the PP-01 list as `cwd` (kept as data, never raise).
- `tests/test_transcript_reader.py`, on a copy of the fixtures in `tmp_path`:
  - **Incremental**: a second scan with nothing changed opens no file (an injected opener counts opens) and reads 0 bytes; after appending N bytes of complete lines the second scan reads exactly N bytes; a final line without `\n` is not counted until its newline arrives and is then counted once; repeated three times with new data each time.
  - Truncation, replacement by `os.replace` (new inode, same size) and deletion drop that file's contributions and re-read; a file older than the window is never opened; a line over the cap is skipped and counted and the next line is read.
  - A symlinked file and a symlinked subdirectory inside the root are not read; the root may be a symlink; depth beyond 5 is not walked.
  - **Read only**: after a scan every fixture file has the same bytes, size and mtime, and no file was created in the tree (a snapshot of `os.stat` and contents before and after); the module opens files only through `os.O_RDONLY` (a grep test finds no other open mode in `providers/transcripts/`).
  - A missing root and an unreadable root (mode 000, skipped when running as root) give `unavailable`; the root appearing later gives `ready`.
- `tests/test_usage_aggregate.py`:
  - Streamed repeats count once with the final output; a key repeated in another file counts once; a later repeat with a lower value never subtracts.
  - Periods in `ZoneInfo("America/Sao_Paulo")` (no DST today), `Europe/Berlin` across the last-Sunday-of-March and last-Sunday-of-October changes, `Asia/Kolkata` (+05:30) and `Pacific/Kiritimati` (+14): a session crossing local midnight splits its tokens and counts in both days; the week starts on Monday (and on Sunday with the setting); a response one second before the week start is out.
  - Sessions: subagent responses do not add a session; one session in two projects counts in both; a project's sessions are distinct ids.
  - Projects: rows sorted by tokens; two `api` directories stay two rows named `a/api` and `b/api`; a worktree cwd joins its repository's row.
  - Cost: no price table gives `None`; every model priced gives the exact sum (rates times tokens over a million, cache writes at `cache_write`); one unpriced model hides the period's cost and only that period's; a dated model id uses its prefix row and an exact key beats a prefix; a price change applies at the next read.
  - Pruning: after the clock passes the week start, older buckets and keys are gone and the memory count drops.
- `tests/test_project_naming.py`: the table of cwds above, plus a trailing slash, `..` components (taken literally, no filesystem access), and names of 10,000 characters (capped).
- `tests/test_providers.py`: the poller calls `read` at most once per interval, skips a tick while a read is running, keeps the last value on a raise and on a timeout and logs one fixed line per failure class (caplog has no message text from the exception), drops a value that `check_usage` refuses, and `stop` calls `close` once; `resolve_provider` with the built-in name, an unknown name, a factory that raises, a factory that returns `None` for this kind (entry points injected); `check_usage` refuses each bound.
- `tests/test_usage_live.py`:
  - **Snapshot from fixtures**: the provider over the fixture tree with a fixed `now` and zone gives a `UsageData` equal to a hand-written expected value (the golden model, in the test file), and the frames rendered from it are pixel-identical to frames rendered from that expected model, in both orientations, today and week. (Golden models, not golden PNGs: glyph advances differ with libraqm.)
  - Keys: `key1` and `key2` switch the period and change the strip's active key; `key3` and `knob_press` do nothing; the knob moves to the next view through the host; no input ever produces `Decide` or `Defer`.
  - The notices: `None` data draws the loading text, `unavailable` its text, an empty week its text.
  - Host and daemon: a `Rig` with both views shows usage after `knob_cw` on an empty queue; a request preempts it and the usage view returns after the decision; a data change redraws at the next tick and an unchanged one does not; a daemon with a fake provider (`usage=` seam, `web_port=0`, `drivers=()`) shows the fake data; `views.enabled = ["approval"]` leaves usage out and an empty list still keeps approval.
  - Privacy: with fixture names that look like secrets (`/work/SECRET-PROJECT-123`) and every failure path exercised, no log record and no span attribute contains the name, the path, a model, an id or a token count's text.
- Mutation pass (throwaway runner, as in FN-07 and FN-02): remove the dedupe, the per-field maximum, the cross-file dedupe, the naive-time refusal, the synthetic skip, the offset-after-last-newline rule, the inode check, the size-shrink check, the `O_NOFOLLOW`, the symlink skip in the walk, the window cut on mtime, the local-date injection (use a fixed offset), the week-start rule, the unpriced-model rule, the validator in the poller and the no-overlap rule; each must break a test.

## Implementation Order
1. **Spike on the real transcripts (riskiest first), read only.** A throwaway script in the scratchpad (never committed) that implements the line filter, the parse and the dedupe as specified and, on the real directory: confirms every field above is still there with the same types (names and types only); counts lines the filter misses on a sample of 50 recent files by also parsing every line; measures the first read of the week window (seconds, bytes, peak memory with `resource.getrusage`), a second read with nothing new (must open no file), and the event-loop lag while the first read runs in a thread (an asyncio task sleeping 10 ms in a loop records its overshoot; report p50, p99 and max, with and without the 8 MiB yield). The script prints counts and timings only. Write the numbers into this issue under "Spike result". **Stop and report if** a field is gone or renamed, the filter misses a line, the first read exceeds 60 s, or the p99 lag with the yield exceeds 100 ms.
2. **Human gate: the token measure and the week start, on the owner's real numbers.** With the spike script, render the usage frames for today and the week from the real directory with the decided measure (input including cache writes, plus output) and, for comparison, with output only; save the PNGs in the scratchpad (they hold real project names: never committed, never pasted into the issue), **stop, show the file paths, and ask with `AskUserQuestion`**: (a) is input-with-cache-writes plus output the right per-project measure (recommended) or output only; (b) does the week start on Monday (recommended) or Sunday by default. Append the answers to this issue as a "Measure decision" section.
3. `core/usage.py` (move `ProjectUsage` and `Totals`, run the PP-02 tests unchanged), `records.py`, `naming.py` and their tests; commit.
4. `core/providers.py`, `daemon/providers.py` and `tests/test_providers.py`; `agent_desk.providers` in `GROUPS`. **Checkpoint (see below)**: stop, run `check`, show the Protocol and the poller to the owner and ask before building on them.
5. `reader.py`, `aggregate.py`, the fixtures and their tests, riskiest cases first (incremental offsets, cross-file dedupe, DST); commit.
6. The `[usage]` config keys, `paths.claude_projects_dir`, the catalogs, `TranscriptProvider` and `create_provider`, the debug tool; commit.
7. `render.py` notice, `ViewState.usage`, the host's `usage=`, `UsageLiveView`, the daemon table and poller, `_run` wiring; `tests/test_usage_live.py` and the adapted daemon and host tests; commit.
8. Run `uv run agent-desk preview usage --out /tmp/fn13` and **look at the 10 PNGs**: they must be unchanged from PP-02 (the mock still renders them). Render the three notices once in both orientations from a scratch script and look at them.
9. `docs/providers.md`, README, the mutation pass, `make check` once at delivery, `uv run mypy --strict --platform linux src tests`.
10. Manual check (below).

## Security Considerations
- The transcripts hold everything the user typed and every tool output. The reader parses only assistant lines and keeps only counts, a model id, a session id, the `cwd` and a hash of the response key; message content is never read into a structure, and nothing is ever written back. Opens are read-only with `O_NOFOLLOW`, the walk never follows a symlink, so a link planted in the tree cannot make the daemon read another file.
- Project names and paths are personal data: they reach only the frame (sanitized, already tested in PP-02) and never a log line, a span or the decision log. Log lines are fixed texts.
- A plugin provider is code the user installed, but its values are still untrusted: `check_usage` bounds every field, and the strings go through the same `sanitize` as the built-in's. A plugin that hangs costs one worker thread, never the loop, and never a second thread.
- The price table is plain numbers validated with bounds; a malformed one is a config error naming the key, and the last valid config stays in force (FN-08's rule).
- Nothing here can produce a decision: the view returns only `Consumed` or `None`, and the host's rule is unchanged.

## Pattern to Copy
- `src/agent_desk/views/approval/live.py` (live view), `src/agent_desk/agents/claude_code.py` (pure parsing of untrusted JSON), `src/agent_desk/displays/virtual/session.py` (careful file access), `src/agent_desk/daemon/host.py::run` (a loop that survives), `tests/test_view_host.py::Rig` and `tests/test_input_daemon.py` (host and daemon tests with fakes), the mutation runners of FN-07 and FN-02.

## Verification
- Command: `check` is green (lint, `mypy --strict src tests`, pytest, `uv build`), plus `uv run mypy --strict --platform linux src tests`; at least 80 new tests.
- Command: `uv run pytest tests/test_transcript_records.py tests/test_transcript_reader.py tests/test_usage_aggregate.py tests/test_project_naming.py tests/test_providers.py tests/test_usage_live.py -q` passes.
- Command: `uv run agent-desk preview usage --out /tmp/fn13 && ls /tmp/fn13 | wc -l` prints `10` (the PP-02 frames are untouched).
- Command: `uv run python -c "from importlib.metadata import entry_points; from agent_desk.core.registry import GROUPS; print('agent_desk.providers' in GROUPS)"` prints `True`.
- Command: `uv run python -m agent_desk.providers.transcripts` on the real directory prints only counts and timings, and its second read reports `0` bytes; piping it to `grep -c "$HOME"` prints `0` (no path leaks).
- Manual check: `uv run agent-desk run`, then `uv run agent-desk open`; with nothing pending press the right arrow on the page (the knob): the usage view shows `Reading sessions…` and then today's numbers; `2` shows the week and `1` returns to today; run one short Claude Code session and within about a minute its tokens appear and the update time moves; start a permission request: the approval view preempts usage and usage returns after the answer. Then point `usage.transcripts_dir` at an empty directory: `No session transcripts found`.

## Out of Scope
- The quota indicator and its numbers (FN-18, which consumes the provider seam defined here), decision sources (FN-16), and any provider other than the transcript reader.
- A bundled price list, prices fetched from the network, fast-mode or long-context surcharges, and per-session or per-model rows on screen.
- Live reload of anything in `[usage]` except the prices, live reload of `views.enabled`, and plugin live views from entry points.
- Writing anything to the transcripts directory or caching the ledger on disk; other agents' transcripts; Windows paths.

## Checkpoint
- `Checkpoint: sim`, after step 4: `core/providers.py` and the poller are a shared contract (FN-18 builds on them and plugins will implement them). Stop, run `check`, show the Protocol, the factory signature, the validator rule and the poller's guarantees to the owner, and ask before building the transcript provider on top.

## Spike result
Run read only on the owner's transcripts (Claude Code 2.1.328), counts and timings only. The machine was under load from other sessions.
- Fields unchanged from the planning measurement: on 19,021 assistant lines with usage from 50 random files of this week, `sessionId`, `cwd`, `timestamp` (all ending in `Z`), `message.id`, `message.model` are strings, `isSidechain` a bool, the four usage counts ints. `requestId` is missing on 29 lines, all synthetic (`<synthetic>` model), which are skipped anyway.
- The substring filter missed 0 of those 19,021 lines.
- Week window: 109 of 1,925 files, 508 MB. First read 46.2 s with a cold cache and no yield; 12.5 s with the 8 MiB yield and a warm cache. 13.5k responses and 14.9k repeated lines (the streamed duplicates), 52 synthetic lines. Peak RSS 57 MB.
- Event-loop lag while the first read runs on a worker thread (a 10 ms sleeper): without the yield p50 20 ms, p99 133 ms, max 945 ms; with the yield p50 13 ms, p99 66 ms, max 136 ms. The yield stays.
- A second read 0.2 s later opened 2 to 3 files (30 to 60 KB): the sessions being written at that moment, this one included. With nothing written it opens none (the reader tests pin that).

## Measure decision
Gate held on 2026-11-19 with the usage frames rendered from the owner's real transcripts (today and week, both orientations, pt-BR; the PNGs stayed in the scratchpad), once per measure.
- **Per-project tokens: input including cache writes, plus output** (owner's choice, the recommended one). Cache reads stay in the `cache` cell only.
- **The week starts on Monday** by default (owner's choice), configurable with `usage.week_start`.

## Execution notes
- **Deviations from the plan.**
  - The number formatters are in `views/numbers.py` (PP-05 moved them), and `render_usage` already took a `quota` argument (PP-05); `notice` and `period` are keyword-only after it. `period` is new: with no model the strip still has to mark the period the user picked, so an empty week shows "2 WEEK" active.
  - `Daemon(usage=...)` takes a factory, `UsageFactory = Callable[[UsageSettings], DataProvider | None]`, instead of a ready provider. The daemon calls it in `start()`, after the config is read, with the config, a live price-table callable and its own tracer, so the `usage.read` span goes through the daemon's exporter and prices apply at the next read. `usage_interval` overrides the refresh for tests. The read timeout is 300 s (the spike's cold first read took 46 s).
  - A `<synthetic>` line is `other` (not a counted skip): it is an expected kind of line, not a malformed one.
  - The debug tool reads `TranscriptProvider.last_stats` for its counts.
  - No daemon or host test had to change: none turned the knob on an empty queue expecting to stay on approval.
  - `views.enabled` is read once at startup through a separate read of the config file (the host's view table is built in `__init__`); a broken file gives the defaults there, and the store reports the error at start as before.
- **Found while testing:** a line over the cap that fits inside one 1 MiB chunk was not caught (the cap was only checked on what carried over to the next chunk). Every complete line is now checked too.
- **Mutation pass:** 19 of 19 killed. The plan's 16 (dedupe, per-field maximum, cross-file dedupe, naive-time refusal, synthetic skip, offset after the last newline, inode check, size-shrink check, `O_NOFOLLOW`, window cut on mtime, local date per slot, week-start rule, unpriced-model rule, the poller's validator and its no-overlap rule), plus the line cap and "approval is always kept". The planned "symlink skip in the walk" mutant was equivalent: `is_dir(follow_symlinks=False)` and `is_file(follow_symlinks=False)` already refuse links, so the separate `is_symlink()` check was removed, and following links in each of those two calls became the mutants instead. The linked-file one survived at first because `O_NOFOLLOW` still refused the open; the test now also requires that a link is never opened, so each layer is proven on its own.
- **Debug tool on the owner's folder:** first read 34 to 43 s (123 files, 533 MB, I/O bound at 15% CPU under load from other sessions), second read 0.2 to 0.3 s opening only the 1 to 3 files being written; `grep -c "$HOME"` on its output printed 0.

## Manual check
Done on 2026-11-20 with the owner, in iTerm2, through the page. All four parts passed:
- With nothing pending, the right arrow opened the usage view: `Reading sessions…` (pt-BR), then today's numbers from the real transcripts; `2` showed the week and `1` returned to today.
- After one short Claude Code session, the update time moved and today's tokens rose within about a minute.
- A permission request (`echo hello from FN-10` through the hook) preempted the usage view; `1` answered `allow` with exit 0 and the page went back to the usage view.
- With `usage.transcripts_dir` pointing at a directory that does not exist, the view showed `No session transcripts found` (pt-BR).

Every log call on the usage path was reviewed: each is a fixed text or carries only the provider kind and an exception class name, never a path, project, model or id. The screenshots hold real project names and stayed out of the repo.
