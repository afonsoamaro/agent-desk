# [FN-04] Daemon, local socket and the `agent-desk hook` round trip

## Type
Functional · **security**

## Description
`agent-desk hook <event>` is the command Claude Code runs on every hook. It forwards the payload to the running daemon over a local socket and, for permission requests, waits for a decision. The terminal prompt stays live meanwhile: Claude Code shows it as soon as the hook starts, and whichever answers first wins (spike-verified).

## Requirements
- Daemon (`agent-desk run`) listens on a unix socket inside a directory created with mode 0700, socket mode 0600, owned by the user. Path short enough for macOS's 104-byte limit.
- Transport behind an interface (`Transport`), so a named pipe or token-protected localhost can be added for Windows later.
- Hook behavior:
  - Non-blocking events: send and exit 0 immediately, even if the daemon is down.
  - `PermissionRequest`: send, wait for `allow` / `deny` / `pass`; on `pass`, daemon unreachable, connection error or its own wait limit (default 590 s, under Claude Code's 600 s hook timeout), exit 0 with **no output** so the normal prompt flow continues.
  - Validate the payload against the schema (FN-03) before sending; invalid → `pass`.
- The daemon never answers a request on its own: only an input (pad, virtual display) or a decision source may resolve it.
- When the terminal answers first, Claude Code does not cancel the waiting hook. The daemon resolves the request on the matching `PostToolUse` / `PermissionDenied` / `Stop` and tells the waiting hook to `pass`.
- Spans: hook round trip and time-to-decision.

## Scenarios
- Happy path: request arrives, user presses allow, hook prints the allow JSON, the tool runs.
- Edge: two hooks for the same session at once; each gets its own decision.
- Error: daemon killed while a hook waits; the hook exits with no output and the terminal prompt still works.

## Acceptance Criteria
- [ ] Integration test with a fake decision: allow, deny and pass each produce the right stdout
- [ ] Daemon down → hook exits 0 with empty stdout in under 200 ms
- [ ] Socket directory 0700 and socket 0600, checked by test
- [ ] A request resolved by `PostToolUse` releases the waiting hook with `pass`
- [ ] No code path resolves a request without an explicit decision
- [ ] `make check` green

## Dependencies
- FN-03

## Checkpoint
sim, after the socket permissions and the never-decide-alone rule are in place.

---

# Implementation Plan

## Prerequisites
- FN-03 is `done` and merged: `parse_hook`, `render_decision`, `Event`, `Decision`, `Ignored` exist in `agents/claude_code.py` and `core/events.py`. FN-01's `paths.py`, `telemetry.py` and the CLI stubs for `run` and `hook` exist.
- Work on a new branch `feat/FN-04-daemon-hook` from `main`.
- Do **not** install this hook into any real Claude Code settings while testing. Until FN-05 and FN-06 add a way to answer, a real `PermissionRequest` would wait for its limit (590 s). `install-hooks` is FN-11 and happens after the approval view exists.
- Read the 104-byte note in `~/.claude/knowledge/macos.md` before touching socket paths in tests: pytest's `tmp_path` is far too long for a socket; use `tempfile.mkdtemp(dir="/tmp", prefix="ad-")`.

## Reusable Code Found
- `agents/claude_code.py`: `parse_hook` is the payload validator the hook uses (it already rejects malformed input, NaN, surrogates, oversized input) and `render_decision` is the only builder of hook stdout. The hook calls both; it never builds `allow` JSON itself. `MAX_RAW` bounds stdin reads.
- `core/events.py`: `Event.to_dict()` is the wire form of an event; `Decision.to_dict()` the wire form of a decision.
- `paths.py`: `runtime_dir()`, `socket_path()` (already short and independent of `$HOME`; the `/tmp` fallback is where this issue must add the creation and ownership checks its docstring defers to the daemon).
- `telemetry.py`: `setup_telemetry()` returns the tracer provider; the daemon gets its tracer from it.
- `i18n.py`: all user-facing CLI strings come from the catalogs (`run` and `hook` messages added here).
- `tests/test_cli.py` `test_stubs_exit_2_and_keep_stdout_clean`: its parametrization lists `run` and `hook`; both stop being stubs, so remove them from that list.
- Style reference: `core/registry.py` and `telemetry.py` (typed, small, module docstring, `_log = logging.getLogger("agent_desk.<name>")`).

## Knowledge Registry
- registro: `~/.claude/knowledge/claude-code.md`, "Hook `PermissionRequest` que bloqueia não esconde o prompt do terminal, e a resposta no terminal não cancela o hook": the waiting hook is not cancelled when the terminal answers, so the daemon must release it on `PostToolUse`/`PermissionDenied`/`Stop` and the 600 s default timeout can stay.
- registro: same file, "O `allow` de um hook `PermissionRequest` passa por cima de regra `ask`": the daemon is a real approver, hence the ownership checks on both ends of the socket.
- registro: `~/.claude/knowledge/macos.md`, "Socket Unix em caminho longo dá `ENAMETOOLONG`".
- registro: portfolio `CLAUDE.md`, "Segurança" and its pre-deploy checklist (input validated server-side, no secrets in logs).
- Implementers read, before starting: the three entries above and `~/.claude/docs/git.md`.

## Architecture Decisions
- **asyncio for the daemon, plain blocking sockets for the hook.** The daemon holds many idle connections (one per waiting hook); `asyncio.start_unix_server` is the stdlib fit. The hook is a short-lived process that must start in well under 200 ms, so it uses `socket` and imports no `asyncio`, no `argparse` parser build, no PIL, no OpenTelemetry.
- **Hook fast path.** `cli.main` checks `argv[0] == "hook"` first and calls `agent_desk.hook.run_hook(...)` before building the parser or importing the registry. `core/views.py` imports `PIL.Image` only under `TYPE_CHECKING` (it costs about 14 ms at startup and nothing else in the hook needs it). Measured before this issue: `python -m agent_desk` starts in about 80 ms with the CLI imports; the budget for "daemon down" is 200 ms with the project's interpreter (not `uv run`, which adds its own overhead; FN-11 will write the interpreter path into the hook command).
- **Wire protocol: newline-delimited JSON, one request line, at most one reply line.**
  - Hook → daemon: `{"v":1,"event":{<Event.to_dict()>}}\n`. The daemon only ever sees events the adapter already validated, never raw hook payloads.
  - Daemon → hook, for `permission_requested` only: `{"v":1,"decision":{<Decision.to_dict()>}}\n` or `{"v":1,"decision":null}\n` (pass). Non-blocking events get no reply: the hook sends, closes and exits.
  - The hook checks that a received decision has `request_key` equal to the key it sent, `behavior` in `allow|deny`, and ignores anything else as `pass`.
  - Line limit 9 MiB on the daemon side (`StreamReader` limit), 10 s to receive the request line, then the connection closes. Unknown `v` → close without reply.
- **`Transport` interface** (`daemon/transport.py`): a `Protocol` with the two client operations the hook needs, `send(message) -> None` (fire and forget) and `ask(message, timeout) -> dict | None` (one reply, `None` on EOF/timeout/error), plus `UnixTransport(path)` implementing them. The server side is `UnixServer`. Reason: a named pipe or token-protected localhost transport for Windows implements the same two methods later without touching `hook.py`.
- **The daemon never decides.** `daemon/broker.py` holds pending requests and offers exactly one way to complete one with `allow` or `deny`: `Broker.decide(pending_id, decision) -> bool`, called by inputs and decision sources (FN-05/06/16). Every other completion path produces `pass`: terminal-resolved (`PostToolUse`, `PermissionDenied`), `Stop`/`SessionEnd` of the session, the wait limit, daemon shutdown, or a full broker. Nothing in `daemon/` constructs an `allow` or `deny` `Decision`. Two tests enforce it (below).
- **Pending identity.** Each request gets a daemon-side `pending_id` (`uuid4().hex`). Two simultaneous identical calls share a `request_key` (same session, tool and input) but have different `pending_id`s, so each gets its own decision. A `PostToolUse`/`PermissionDenied` with that key releases the **oldest** pending request with the key (FIFO); `Stop`/`SessionEnd` release all pending requests of that session. `decide()` returns `False` and does nothing if the request is already completed (late answer ignored). `decide()` also returns `False` if `decision.request_key` differs from the pending request's key.
- **Broker scope.** This is the minimum the round trip needs: an ordered dict of pending requests, `submit(event) -> Pending` (an object with an `asyncio.Future[Decision | None]`), `decide`, `release_key`, `release_session`, `release_all`, `pending()` snapshot. Ordering across sessions, "N of M", the decision log and view notification are FN-05; it will build on `Broker` (extend or wrap), not replace the semantics above.
- **Wait limit.** Daemon-side limit default 590 s, overridable by `AGENT_DESK_PERMISSION_WAIT` (seconds, float; tests use 1 or 2). The hook's socket timeout is that value plus 5 s, so the daemon's `pass` normally arrives first; if both expire the hook exits with no output.
- **Runtime directory and socket (security core).**
  - `prepare_runtime_dir(path, uid)` in `daemon/transport.py`: `os.mkdir(path, 0o700)` if missing (parent must exist; no `makedirs`); then `os.lstat`: must be a real directory (not a symlink), `st_uid == uid`; if group/other bits are set, `chmod 0o700` (we own it) and re-check; otherwise raise `RuntimeDirError`.
  - Bind under `os.umask(0o177)` (restored in `finally`) so the socket file is born 0600, then `os.chmod(path, 0o600)` as a belt and braces. Bind with a plain `socket.socket(AF_UNIX)` and hand it to `asyncio.start_unix_server(sock=...)`.
  - Stale socket: if the path exists, `lstat` must say socket (else refuse, never delete a regular file). Try `connect`: success → another daemon owns it → `AlreadyRunningError`; `ConnectionRefusedError` → stale, `unlink` and bind. At shutdown unlink the socket only if it still is ours (same inode).
  - **Peer check on every accepted connection:** `peer_uid(sock)` compares the peer's uid with the daemon's; mismatch → close immediately, log a fixed-text warning. Implementation by platform: Linux `SO_PEERCRED` (`struct ucred`: pid, uid, gid as three ints); macOS `getsockopt(0, LOCAL_PEERCRED=1, 76)` returning a `struct xucred` whose `cr_uid` is the second unsigned 32-bit field (`struct.unpack_from("=II", buf)[1]`). Verify the macOS layout by the test below, which runs on this machine.
  - **Client-side checks before connecting (the rogue-daemon defense):** the hook refuses to connect (→ `pass`) unless the runtime directory is a real directory owned by the current user with no group/other bits, and the socket file is a socket owned by the current user; after connecting it checks `peer_uid` equals its own uid. A planted socket from another user can never be answered as an approver.
- **Telemetry.** The daemon creates spans from `setup_telemetry()`'s tracer: `daemon.hook_round_trip` (from line received to reply sent or connection closed, attribute `agent_desk.event_kind`) and `daemon.time_to_decision` (from `submit` to completion, attributes `agent_desk.outcome` = `allow|deny|pass` and `agent_desk.released_by` = `decision|terminal|stop|timeout|shutdown|capacity`). **Never attach `tool_input`, `request_key` or `cwd` to a span.** The hook process itself emits no spans: importing the OpenTelemetry SDK costs more than the whole startup budget, and the daemon measures the same round trip. State this in the module docstring of `hook.py`.
- **Capacity.** At most 256 pending requests; the 257th gets `pass` immediately (`released_by=capacity`). Connections that never send a line are dropped after 10 s.
- **Logging.** The daemon logs fixed-text lines only (peer rejected, line too long, capacity, shutdown); no payload, tool input, key or path of the project. The hook never logs.
- **`agent-desk run`**: foreground, creates the runtime dir, binds, prints one localized line to stderr (`run.listening` with the socket path), serves until SIGINT/SIGTERM (graceful: releases every pending request with `pass`, closes, unlinks the socket), exit 0. Errors (`AlreadyRunningError`, `RuntimeDirError`) print a localized message to stderr and exit 1.
- **Exit codes of `hook`**: always 0, whatever happens (daemon down, bad input, internal error). stdout is empty except for an `allow`/`deny` decision. Any exception inside `run_hook` is caught at the top and becomes exit 0 with no output.

## Files to Create
| File | Purpose |
|------|---------|
| `src/agent_desk/daemon/__init__.py` | Package marker with a docstring |
| `src/agent_desk/daemon/transport.py` | `Transport` protocol, `UnixTransport`, `UnixServer`, `prepare_runtime_dir`, `peer_uid`, errors |
| `src/agent_desk/daemon/broker.py` | `Broker`, `Pending` |
| `src/agent_desk/daemon/server.py` | `Daemon`: wiring of server, broker, spans, shutdown |
| `src/agent_desk/hook.py` | `run_hook`: stdin → `parse_hook` → transport → stdout |
| `tests/daemon_helpers.py` | `short_dir()`, `RunningDaemon` (daemon on a background thread with its own event loop), `decide_when_pending(...)` helper |
| `tests/test_broker.py` | Broker semantics, never-decide-alone |
| `tests/test_transport.py` | Permissions, stale socket, peer uid, rogue socket |
| `tests/test_hook.py` | End-to-end through `run_hook` and through a subprocess |

### daemon/broker.py
- Pattern to copy: `core/registry.py` (small typed module). `Pending` is a frozen-less class with `id: str`, `event: Event`, `submitted_at: float` (monotonic), `future: asyncio.Future[Decision | None]`. Completion goes through one private method `_complete(pending, result, released_by)` which sets the future once and records the outcome for the span callback. `submit` raises nothing; when full it returns an already-completed `Pending` (`None`, `capacity`).
- A `Broker(on_complete: Callable[[Pending, str, str], None] | None)` callback lets `server.py` close the `time_to_decision` span; FN-05 will add its own observer.

### daemon/transport.py
- `Protocol` classes first, then Unix implementations. Blocking client (`UnixTransport.send/ask`) uses `socket` with `settimeout`; server side `UnixServer.start(handler)` uses the pre-bound socket described above. All filesystem checks live in two small functions so tests call them directly.

### daemon/server.py
- `Daemon(runtime_dir: Path, *, uid: int | None = None, wait_limit: float | None = None, broker: Broker | None = None)`; methods `async start()`, `async stop()`, `async serve_forever()`, property `socket_path`. Per-connection handler: peer check → read one line with 10 s timeout → decode → `v == 1` → rebuild an `Event`-shaped dict, validated by running its fields through a small `_event_from_wire` that requires the same required fields as the schema and raises on anything else (reply nothing, close) → route by `kind`:
  - `permission_requested` → `broker.submit`, then `await asyncio.wait_for(pending.future, wait_limit)`; timeout → `release(timeout)`; write the reply line; close.
  - `permission_resolved` → `broker.release_key(request_key, "terminal")`.
  - `stopped`, `session_ended` → `broker.release_session(session_id, "stop")`.
  - any other kind → ignored (FN-05 will route them).
- If the client disconnects while waiting (EOF), cancel the wait and complete the pending as `pass` (`released_by=terminal`).
- `_event_from_wire` lives in `server.py` and is the **only** reader of wire events; do not trust the hook (a local user with the same uid can also write to the socket, so this is correctness, not a security boundary).

### hook.py
- `run_hook(event_name, *, stdin, stdout, env, now, transport=None) -> int`. Reads at most `MAX_RAW + 1` bytes from `stdin.buffer`, calls `parse_hook`; `Ignored` → return 0 silently. Non-permission events → `transport.send({"v":1,"event":event.to_dict()})`. `permission_requested` → `transport.ask(...)`, validate the reply, `render_decision`, write to stdout, flush. Default transport: `UnixTransport(socket_path(env))` after the client-side ownership checks. Entire body in `try/except Exception: return 0`.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/cli.py` | Fast path for `hook` before the parser; `run` handler (`asyncio.run(Daemon(...).serve_forever())` with localized errors). Remove both from the stub path. Imports of `asyncio`, `daemon` and `hook` stay inside the handlers (lazy). |
| `src/agent_desk/core/views.py` | Import `PIL.Image.Image` only under `TYPE_CHECKING`; annotate with a string |
| `src/agent_desk/messages/en.json`, `pt-BR.json`, `es.json` | Keys `run.listening` (`{path}`), `run.already_running`, `run.unsafe_runtime_dir` (`{path}`), `run.stopped`; identical keys and placeholders in all three |
| `.env.example` | `AGENT_DESK_PERMISSION_WAIT=` with a one-line comment (seconds, default 590) |
| `tests/test_cli.py` | Drop `["run"]` and `["hook", "PermissionRequest"]` from the stub list; add the stdout-clean check for `hook` (see tests) |
| `README.md` | "Daemon and hook" section: what each side does, the socket location and permissions, the pass-through rule, and the warning not to install the hook before the approval view exists |

## Data Requirements
None.

## Testing Strategy
All tests use a short `/tmp/ad-*` runtime dir and clean it up.
- `test_transport.py`:
  - Socket directory mode is exactly `0o700`, socket mode `0o600`, both owned by `os.getuid()` (acceptance criterion).
  - `prepare_runtime_dir` repairs a `0o755` directory we own; refuses a symlink, a regular file, and a directory owned by another uid (monkeypatch `os.lstat`'s `st_uid`).
  - Stale socket (bound, closed, left behind) is replaced; a live daemon makes a second start raise `AlreadyRunningError`; a regular file at the socket path is never deleted.
  - Socket path for a 200-character `$HOME` stays under 104 bytes (reuse `paths.socket_path`).
  - `peer_uid` on a connected socketpair/real unix connection equals `os.getuid()` on this platform (this proves the macOS `xucred` offset); the daemon closes a connection whose `peer_uid` (monkeypatched) differs and never calls the broker.
  - The client refuses to connect when the socket is owned by another uid or the directory is group-writable (monkeypatched stat), returning `None` (→ pass).
- `test_broker.py`:
  - `decide` allow/deny/pass complete the right future; second `decide` returns `False`; `decide` with a mismatching `request_key` returns `False`.
  - Two identical requests (same key) get two `pending_id`s and are decided independently; `release_key` frees the oldest first.
  - `release_session` frees every pending request of that session and only that session.
  - Wait limit expiry yields `pass`; full broker (257th) yields `pass` immediately.
  - **Never decides alone, behavior:** with no `decide` call, every possible exit path (timeout, `release_*`, shutdown) yields `None`/pass, never allow/deny.
  - **Never decides alone, structure:** a test reads every `.py` under `src/agent_desk/daemon/` and asserts no match of `Decision\([^)]*["'](allow|deny)["']` and no `"behavior": "allow"` literal; `decide` is the only function whose body assigns a non-`None` result.
- `test_hook.py` (in-process daemon thread plus a fake decision from the test):
  - allow, deny, pass each produce the exact stdout of `render_decision` (empty for pass), exit code 0.
  - Daemon down (no socket): exit 0, empty stdout, through a subprocess `[sys.executable, "-m", "agent_desk", "hook", "PermissionRequest"]` with stdin payload from `tests/fixtures/claude/permission_request_bash.payload.json`; **the best of five runs is under 0.2 s** (acceptance criterion).
  - A request released by a `PostToolUse` hook run (same key) makes the waiting hook exit 0 with empty stdout (acceptance criterion); a `Stop` does the same.
  - Two simultaneous `PermissionRequest` hooks for the same session each get their own decision (allow for one, deny for the other).
  - Daemon stopped while a hook waits: the hook exits 0, empty stdout, and does so promptly (under 2 s).
  - Daemon answers after the hook already left (late decision): `decide` returns `False`, nothing breaks.
  - Malformed stdin (empty, `{`, 9 MiB) → exit 0, empty stdout, nothing sent (the daemon fixture records zero connections).
  - A rogue server (a bare thread replying `allow` with a different `request_key`) is ignored: empty stdout.
  - Non-blocking event (`SessionStart` payload) with the daemon up: exits immediately, no wait, and the daemon saw the event.
- `test_cli.py`: `agent-desk hook x` with garbage stdin → exit 0, empty stdout (subprocess). `agent-desk run` start/stop smoke is covered through `Daemon` in `test_transport.py`; no test spawns `run` as a subprocess.
- Spans: with an in-memory exporter (`InMemorySpanExporter` from the SDK), a request that is allowed produces `daemon.hook_round_trip` and `daemon.time_to_decision` with the documented attributes, and no span attribute value contains the tool command or the cwd.

## Implementation Order
Riskiest first: the permission surface.
1. `daemon/transport.py`: `prepare_runtime_dir`, bind with umask, stale socket handling, `peer_uid`, client-side checks, and `tests/test_transport.py`. Run only that file.
2. `daemon/broker.py` and `tests/test_broker.py`. Run only that file.
3. **Checkpoint:** run `check` once (socket permissions and never-decide-alone rule are in place). Stop and show the user: the permission test results, the two "never decides alone" tests, and the exact wire protocol. Wait for a go.
4. `daemon/server.py` (routing, spans, shutdown), `tests/daemon_helpers.py`.
5. `hook.py`, the `cli.py` fast path and `run` handler, `core/views.py` lazy import, i18n keys, `.env.example`.
6. `tests/test_hook.py`, the `test_cli.py` edits, the span test.
7. README section. Then `check` once at delivery.

## Security Considerations
- The socket decides who may approve tool calls. Defense in depth, all tested: directory 0700 owned by the user and verified (not trusted) on both ends, socket 0600, peer uid checked by the server on each connection and by the client after connecting, client refuses foreign-owned paths.
- The daemon cannot approve by itself: structural and behavioral tests. Timeouts, shutdown, capacity and terminal-resolution all produce `pass` (terminal prompt keeps working).
- Fail-open to the terminal is the safe direction: an error never grants permission, it hands the decision back to Claude Code's own prompt.
- Untrusted input: the hook validates through `parse_hook` (size cap, strict JSON); the daemon bounds line length, read time and pending count; wire events are rebuilt field by field.
- No tool input, key, cwd or payload in logs or spans.
- Residual risk, to note in the README: any process running as the same user can connect and submit events or, once FN-05 exists, could call into the daemon the same way the user's own tools do. The socket protects against other users, not against the user's own malware.

## Pattern to Copy
- `src/agent_desk/core/registry.py` and `telemetry.py` for module shape and logging; `tests/test_telemetry.py` for the in-memory-span style; `tests/test_cli.py` for subprocess invocations with `sys.executable -m agent_desk`.

## Verification
- Command: `make check` (lint, `mypy --strict src tests`, pytest, `uv build` green; at least 40 new tests).
- Command: `uv run pytest tests/test_transport.py -q` shows the 0700/0600 test passing.
- Command: `uv run pytest tests/test_hook.py -q -k "down or released or allow or deny or pass"` passes.
- Command: `uv run pytest tests/test_broker.py -q -k "never_decides"` passes (both tests).
- Command: `.venv/bin/python -m agent_desk hook PermissionRequest < tests/fixtures/claude/permission_request_bash.payload.json; echo "exit=$? "` with no daemon prints only `exit=0 ` (stdout empty).
- Command: `for i in 1 2 3 4 5; do /usr/bin/time -p .venv/bin/python -m agent_desk hook PermissionRequest < tests/fixtures/claude/permission_request_bash.payload.json 2>&1 | grep real; done` shows `real` under 0.20 on every line.
- Manual check: in one terminal `XDG_RUNTIME_DIR=/tmp/ad-manual .venv/bin/agent-desk run` (create `/tmp/ad-manual` first), in another `ls -ld /tmp/ad-manual/agent-desk; ls -l /tmp/ad-manual/agent-desk/d.sock` shows `drwx------` and `srw-------` owned by you; Ctrl-C stops the daemon and removes the socket.

## Out of Scope
- No approval queue, ordering, "N of M", view host, inputs, virtual display or decision log (FN-05, FN-06, FN-07). No decision sources or plugin API (FN-16).
- No `install-hooks`/`uninstall-hooks` (FN-11), no LaunchAgent (FN-15), no auto-start of the daemon from the hook.
- No Windows transport; only the `Transport` protocol and the Unix implementation.
- No config file reading (FN-08), no TCP listener of any kind.
- No spans in the hook process; no new runtime dependency.
- Do not edit the schema files or the Claude Code adapter; if the adapter needs a change, stop and tell the user.

## Checkpoint
- `Checkpoint: sim` after step 2 of the order above (socket permissions and the never-decide-alone rule are in place). Run `check` once there, then pause for the user's review before continuing.
