# [FN-07] Virtual display server

## Type
Functional · **security**

## Description
Serve the PP-04 page from the daemon so the console works in a browser, with live frames and clickable controls. This page can approve commands, so it is protected like the pad.

## Requirements
- Bind to `127.0.0.1:4230` only (configurable port, never `0.0.0.0` in v1).
- Live frames via server-sent events (PNG frames or changed regions); standard library HTTP server unless that proves insufficient.
- Action endpoint for the four controls and keyboard shortcuts.
- **Action token**: a random 256-bit token generated per daemon run; `agent-desk open` opens the page with it. Every action request must carry the token (header, not query string, after the first load) and `Host` / `Origin` equal to `127.0.0.1:<port>`. Anything else gets 403 and is logged. Without the token the page is read-only and says so.
- No CORS headers. No cookies.
- The page reconnects on its own after a daemon restart and shows the disconnected state meanwhile.

## Scenarios
- Happy path: `agent-desk open`, a request arrives, click `1`, the tool runs.
- Security: a page on another origin posts to `127.0.0.1:4230/action`; rejected with 403.
- Edge: two browser tabs open; both show frames, both can act, first answer wins.

## Acceptance Criteria
- [ ] Frames update within 1 s of a queue change (integration test)
- [ ] Action without token, with a wrong token, or with a foreign `Origin` / `Host` is rejected with 403 (tests for each)
- [ ] Server refuses to bind to anything but loopback (test)
- [ ] Read-only mode disables the controls
- [ ] `make check` green

## Dependencies
- FN-06
- PP-04

## Checkpoint
sim, after the token and origin checks.
