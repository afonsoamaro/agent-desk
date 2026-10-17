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
