# Decision sources

A decision source is a plugin that is shown the permission requests waiting on agent-desk and may answer them with `allow` or `deny`: a chat bot, a phone app, another machine. The pad, the virtual display and the agent's own terminal prompt keep working as before. Whoever answers first wins; every later answer is refused as `late`.

**An enabled source that can decide is a full approver.** Its `allow` runs the command, and in Claude Code a hook's `allow` passes over `ask` rules (only `deny` rules stop it). Enable one only if you trust its code like any other program you run, and the service it talks to with every command and file content your agent asks about.

## Enabling a source

Installing a source grants nothing: agent-desk does not even import a source the config does not name. To enable one, name it in `config.toml` and give its settings their own table:

```toml
[sources]
decide = ["file-drop"]   # may see every request and answer it
observe = ["notifier"]   # may see every request; every answer is refused as read_only

[plugins.file-drop]
dir = "/Users/you/.local/share/agent-desk-drop"
```

- Names match `[a-z0-9][a-z0-9_-]{0,31}`. At most 8 sources in all; a name in both lists, or twice, is a config error.
- A name that no installed package provides is skipped with a warning. A name that two installed packages provide loads neither: a later package must never be able to shadow a source you trust.
- `agent-desk run` prints one line per enabled source saying what it can do, and one per problem.
- Removing a source from `[sources]`, or moving it from `decide` to `observe`, takes effect at the next config reload: its tickets are revoked and it is stopped (or loses its answering rights) at once. A source added while the daemon runs is not started; restart the daemon. Taking rights away is immediate; granting them is deliberate.
- Do not put tokens in `config.toml`. A source reads its secret from its own environment variable or from the OS keychain.

## Packaging

A source is an entry point in the `agent_desk.sources` group that names a factory:

```toml
[project.entry-points."agent_desk.sources"]
file-drop = "agent_desk_file_drop:create_source"
```

`create_source(settings)` receives a read-only copy of the source's `[plugins.<name>]` table and returns the source. It runs on the source's own thread. A complete example lives in `examples/file-drop-source/`: it writes each request to a file and answers from a file dropped next to it. It is what the end-to-end test uses.

## The contract

From `agent_desk.core.sources`:

```python
class DecisionSource(Protocol):
    async def start(self, ctx: SourceContext) -> None: ...
    async def on_request(self, request: SourceRequest) -> None: ...
    async def on_resolved(self, resolved: SourceResolved) -> None: ...
    async def stop(self) -> None: ...


class SourceContext(Protocol):
    @property
    def name(self) -> str: ...

    async def answer(
        self, ticket: str, behavior: Literal["allow", "deny"], message: str | None = None
    ) -> AnswerResult: ...


SourceFactory = Callable[[Mapping[str, object]], DecisionSource]
```

All four methods must be coroutine functions; a source whose methods are plain functions is refused when it loads.

### Lifecycle

- `start(ctx)` is called once, in the background after the daemon is listening: the pad and the page never wait for a source. A source that needs a long-running job (a connection, a poll loop) creates its own task here; the time limit covers `start` returning, not that task. A `start` that raises or overruns disables the source.
- `on_request(request)` is called once per request, oldest first, for every request still waiting when the source is ready. A source that was slow simply receives the requests still open; a request that ended before it was delivered is never shown.
- `on_resolved(resolved)` is called once per ticket the source was shown, when the request ends by any path. Endings are delivered before new requests.
- `stop()` is called on daemon shutdown, when the source is disabled, or when the config stops naming it.
- Calls are one at a time, each on the source's own thread and event loop, each with a time limit.

### Four rules

1. **Answer from a task of your own, never from inside `on_request`.** A ticket becomes answerable only after `on_request` returned cleanly within its limit. An answer sent earlier is `not_ready`.
2. **Only `allow` or `deny`.** A source can never leave a request to the terminal (`pass`) and never accept a permanent rule ("always allow" exists only on the pad, with its two-step confirmation). A message is allowed only with `deny`.
3. **You see the card, not the raw request.** `allow` is refused (`incomplete`) for a request whose detail was cut to fit the limits; `deny` is still accepted.
4. **Raising never answers.** A call that raises or overruns its limit revokes that ticket. Three consecutive failures disable the source until the daemon restarts.

`ctx.answer` must be awaited on the source's own loop: from any other loop or thread it raises `RuntimeError` and nothing is decided. It never raises for a bad answer; the result says what happened. It waits for the daemon's verdict at most `call_timeout` and returns `disabled` when none comes.

## What a source sees

A source never receives the event itself. Each field of a `permission_requested` event (`schema/v1/event.json`) maps to a `SourceRequest` field like this:

| Event field | Given to a source as | Why |
|---|---|---|
| `kind` | (implicit) | only `permission_requested` is delivered |
| `agent` | `agent` | which agent asks |
| `session_id` | `session_tag` | 8 hex of an HMAC of the session id with a key made fresh at each daemon start: it groups the requests of one session and cannot be linked to transcripts or across runs |
| `cwd` | `project` | the last path component, as the card shows it; the full path holds your user name and folder layout |
| `ts` | `requested_at` | RFC 3339 UTC |
| `request_key` | `ticket` | 32 hex, made per source and per request; the key holds the session id and a digest of the input |
| `tool_name` | `tool_name` | |
| `tool_input` | `body_kind`, `body`, `description`, `target`, `extras`, `complete` | the card's rendering of it, never the raw structure |
| `suggestions` | (withheld) | a source can never accept a permanent rule |

The `SourceRequest` fields:

- `ticket`: this source's handle for the request. A ticket of another source, or a guessed one, matches nothing.
- `body_kind`: `shell` (command lines), `diff` (`-` and `+` lines of an edit) or `text` (anything else, often indented JSON).
- `body`: the lines.
- `description`: the agent's own description of a shell command, or null.
- `target`: the file an edit or a write touches, or null.
- `extras`: `key: value` lines for every input field the card does not show otherwise (`timeout`, `run_in_background`, `replace_all`, `dangerouslyDisableSandbox`, any field of an unknown tool). They change what an approval means, so they are never dropped.
- `complete`: false when any of the detail was cut to fit `detail_chars` or `detail_lines`.

Every string has its control, bidi-override and invisible characters escaped (`\x1b`, `\u202e`, `\u200b`), so what a remote approver reads is what the agent will run.

`SourceResolved(ticket, outcome, by, mine)` tells a source how a request it was shown ended. `outcome` is `allow`, `deny` or `pass`. `by` is `console` (the pad or the virtual display, including leaving it to the terminal), `terminal` (answered in the agent's own prompt), `source` (a decision source) or `system` (the session ended, the daemon stopped, the request timed out). `mine` is true when this source's answer decided it. Another source's name is never given.

What a source answers becomes a decision in the shape of `schema/v1/decision.json`, built by the daemon: `request_key` of the ticket's request, the `behavior`, `by: "source"`, the `message` on deny, and never `updated_permissions`.

## Answer results

| Result | Meaning |
|---|---|
| `accepted` | this answer decided the request |
| `late` | the request was already decided or ended (a second answer to one ticket is `late` too) |
| `unknown` | no such ticket for this source |
| `not_ready` | `on_request` for this ticket has not returned yet |
| `invalid` | the ticket is not 32 lowercase hex, the behavior is not exactly `allow` or `deny`, or the message is not allowed (see below) |
| `incomplete` | `allow` on a request whose detail was cut |
| `read_only` | the source is enabled under `observe` |
| `rate_limited` | more answers than the rate allows, or too many waiting for a verdict |
| `disabled` | the source is disabled or stopping, or no verdict came in time |

A deny `message` reaches the agent as the reason it was denied, which makes it a path for whoever talks to the source to put words in front of the agent. It must be non-empty, at most `message_chars` long, and contain no control, newline, bidi or invisible character.

Every refused answer except `rate_limited` and `disabled` is written to the decision log with `by: "source"`, the source's name in the `source` column, and a reason (`invalid_answer`, `unknown_key`, `not_ready`, `read_only`, `incomplete_detail`, `late`). The message text is never logged. A source that floods is not logged per attempt: it is rate limited before its answers reach the daemon, and one line says so.

## Limits

| Limit | Default | Meaning |
|---|---|---|
| `call_timeout` | 2.0 | seconds for `on_request`, `on_resolved`, and an answer's verdict |
| `start_timeout` | 10.0 | seconds for the factory and `start` to return |
| `stop_timeout` | 2.0 | seconds for `stop` to return |
| `hung_after` | 30.0 | seconds a call may keep the source's thread busy past its limit before the source is disabled |
| `max_failures` | 3 | consecutive raises or timeouts before the source is disabled |
| `answer_rate` | 5.0 | answers per second, sustained |
| `answer_burst` | 20 | answers at once |
| `answers_in_flight` | 8 | answers waiting for a verdict at once |
| `refusal_limit` | 50 | refused answers per window before the source is disabled |
| `refusal_window` | 60.0 | seconds |
| `detail_chars` | 16384 | characters of detail shown per request |
| `detail_lines` | 500 | lines of detail shown per request |
| `message_chars` | 280 | characters of a deny message |
| `max_sources` | 8 | sources enabled at once |
| `tombstones` | 1024 | ended tickets remembered per source, to answer `late` |

A human-paced source never meets them; a broken one meets them in seconds. A disabled source stays disabled until the daemon restarts, for one of these reasons: `start_failed`, `start_timeout`, `contract`, `failures`, `hung`, `flood`, `removed`. Its tickets are revoked before `stop` is called, so no answer lands afterwards.

## Isolation and the threat model

Each enabled source runs in the daemon's process, on its own thread with its own event loop. The daemon measures every time limit on its own loop, so a source that blocks (a `time.sleep`, a blocking socket, a busy loop) holds only its own thread: the pad, the page and the console answer as usual. Why not a separate process is recorded in `docs/decisions/0004-decision-sources-in-process.md`.

What agent-desk protects:

- **Your machine.** A source answers only a ticket it was issued, after a clean delivery, once, with `allow` or `deny`, never with a permanent rule, and never `allow` for a request it could not be shown in full.
- **The content of your requests.** A source sees the card, not the session id, the full working directory, the request key, the suggestions or the raw input. It does see every command and every file content your agent asks about, and probably sends them to its service: that is what enabling it means.
- **Responsiveness.** A slow, hanging or failing source cannot delay the pad, the page or the terminal; repeated failure disables it.
- **The decision log.** Every answer that reaches the daemon is logged with the source's name, so a misbehaving source is visible afterwards.

What it does not protect against, plainly:

- **A malicious enabled source.** It runs as you, in the daemon's process: it can read the daemon's memory (raw tool inputs, the virtual display's token), call internals directly, read every file you can, or crash the interpreter. A crash fails safe: the hook falls through to the terminal prompt.
- **C code that holds the GIL.** A source that calls into C for a long time stalls the daemon for that time.
- **Memory exhaustion and interpreter crashes.**

Another local user cannot enable a source: agent-desk refuses a config file that is not yours or that others can write.
