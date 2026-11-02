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
- [x] Frames update within 1 s of a queue change (integration test)
- [x] Action without token, with a wrong token, or with a foreign `Origin` / `Host` is rejected with 403 (tests for each)
- [x] Server refuses to bind to anything but loopback (test)
- [x] Read-only mode disables the controls
- [x] `make check` green

## Dependencies
- FN-06
- PP-04

## Checkpoint
sim, after the token and origin checks.

---

# Implementation Plan

## Prerequisites
- FN-06 (view host) and PP-04 (the static page) are `done`. Work on a new branch `feat/FN-07-virtual-display-server` from `main` and open a pull request against `main` when done (the `main` branch only receives code through pull requests).
- No new dependency: everything is the Python standard library. The port is the one reserved for this app (4230).
- This issue has a **checkpoint** after step 2 (the token, Host and Origin checks on a running server). Stop there, run `check` once, and show the owner the security layer and its hostile tests before building the rest.

## Reusable Code Found
- `src/agent_desk/daemon/host.py::ViewHost`: `attach_display(display)` draws one whole frame at once, `detach_display(display)`, `input(event)` (the single door from an input to a decision), `bindings() -> Bindings | None` (what the keys do now, safe to call outside a refresh). A display that raises in `push` is skipped and the frame is retried. A key only acts on a request a display has accepted a frame for. The web page is one more display plus one more input source; nothing in the host changes.
- `src/agent_desk/core/displays.py::Display` (protocol: `name`, `size`, `supports_partial`, `push(image, region)`) and `src/agent_desk/core/inputs.py::InputEvent` and `GenericInput` (the six inputs). The web page speaks exactly this vocabulary.
- `src/agent_desk/displays/virtual/page.py`: `render_page(bindings, state, frame=..., loc=...)`, `render_css()`, `PageState`, `FrameRef`, `FONT_FILES`, the escaping, the key slots and the unused-key rule. The live page is this same output with a script added, so nothing is written twice. `preview.py` shows how the four mock states are built.
- `src/agent_desk/daemon/transport.py`: `prepare_runtime_dir(path, uid)`, `check_runtime_dir(path, uid)` (a real directory owned by the user with no group or other access), the umask-then-chmod pattern for a 0600 file, `peer_uid`. The session file reuses all of it.
- `src/agent_desk/paths.py::runtime_dir(env)` (the 0700 directory the hook socket lives in) and `src/agent_desk/daemon/server.py::Daemon` (`__init__` takes `env`, `start`, `stop`, `host`, `queue`, owns the event loop tasks).
- `src/agent_desk/cli.py`: `open` is already a command name that prints "not implemented"; `COMMANDS`, `_preview` and `_run` show how a command is dispatched with lazy imports and catalog messages.
- `tests/test_view_host.py` and `tests/test_daemon_host.py` show the test style (a real queue and host with fakes; a real `Daemon` with `asyncio.run`, `short_dir()` for socket paths, `TracerProvider()` as the quiet tracer).
- Measured while planning, on the project's Python 3.14: `http.client.parse_headers` **accepts** a duplicated `Host`, a bare `\n` line ending, a NUL inside a value and a folded line with an embedded CRLF, so a Host or Origin check done on top of it can be bypassed. And on macOS `webbrowser.open` hands the URL to `osascript` on its **standard input**, not in the command line, so a URL given to it is not visible in a process listing.

## Knowledge Registry
- No registry entry covers a local web server or its threat model, so the design below was reasoned from the issue, the SPECS security section and the measurements above. Candidates for entries once validated: the standard library header parser accepts duplicated, folded and NUL-bearing headers; a token in the URL fragment never reaches the server or a Referer; `EventSource` cannot send a custom header.
- Entry relied on (global registry, Claude Code topic): a browser check of a local page uses the Chrome DevTools MCP when it starts, and otherwise the Playwright Python library on the system Chrome with an emulated viewport (never a plain headless `--window-size`). The manual check below follows that.

## Owner decisions (answered before this plan was written)
- **The token reaches the page in the URL fragment**: `agent-desk open` opens `http://127.0.0.1:<port>/#token=<token>`. The page reads it, removes it from the address bar with `history.replaceState` and keeps it only in memory. Not a single-use code exchange.
- **Frames are visible without the token** (the page is read-only without it, as the issue says). Any local process that reaches the loopback can read the pending commands; this is an accepted and documented risk (see Security Considerations).
- **The HTTP server is `asyncio` with a strict parser of our own** (standard library only), not `http.server` in a thread.

## Architecture Decisions
- **Same event loop as the host, no threads.** The server is `asyncio.start_server` on the daemon's loop, so a click calls `host.input(...)` directly and a frame reaches the browsers from `push` without a bridge. The host is synchronous and not thread-safe, which is why `http.server` in a thread was not used.
- **A strict HTTP/1.1 subset, written for this and nothing else.** Methods `GET` and `POST` only. Every response is `Connection: close` except the event stream. No keep-alive, no chunked bodies, no `Expect`, no upgrade. The request is read in two bounded steps (the head, then a body of a declared length) with timeouts. The parser rejects with 400 anything the standard library would tolerate: a bare `\n` or `\r`, any control byte (NUL included) in the head, a folded header line, a header name that is not a token, a non-ASCII byte, a duplicated `Host`, `Origin`, `Content-Length`, `Content-Type` or token header, a `Transfer-Encoding` header, a request target that is not an origin-form path (no absolute form, no `//`, no `..`, no `%` escapes, no `?` on routes that take none). It answers 414 for a request line over 1,024 bytes, 431 for a head over 8 KiB or more than 32 headers, 413 for a body over 256 bytes, 405 for another method (with `Allow`), and closes a slow reader after 5 seconds.
- **The checks run in a fixed order, and every failure is a 403 with a fixed reason.** For every request, before routing: (1) `Host` must be exactly `127.0.0.1:<port>`; (2) if `Origin` is present it must be exactly `http://127.0.0.1:<port>`; (3) if `Sec-Fetch-Site` is present it must be `same-origin` or `none`. A request that fails any of these gets 403 even for a path that does not exist (so a DNS-rebinding page learns nothing). For `POST /action` there is more: `Origin` is **required** (a browser always sends it on a POST), the `Content-Type` must be `application/json` (415 otherwise), and the token header `X-Agent-Desk-Token` must be present and equal to the token, compared with `hmac.compare_digest`. A missing token is a 403 as well. The reasons are `bad_host`, `bad_origin`, `cross_site`, `no_origin`, `no_token` and `bad_token`.
- **Why a cross-origin page cannot approve**: a browser blocks it three ways at once. The custom token header forces a CORS preflight, an `OPTIONS` is answered 405 and no CORS header is ever sent, so the preflight fails; a form post cannot set the header; and the `Origin` and `Host` do not match.
- **Nothing the client sends reaches a log.** A rejection logs `rejected request: <reason>` and nothing else (no header value, no path, no token): those are attacker-controlled. No `Set-Cookie`, no `Access-Control-*` header exists anywhere in the module (a test greps for both).
- **Response headers on everything:** `Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cross-Origin-Resource-Policy: same-origin`, `Cross-Origin-Opener-Policy: same-origin`, and `Cache-Control: no-store` on everything that is not a font. The page has no inline script, no inline style and no inline handler, so no `unsafe-inline` is needed anywhere.
- **Loopback only, enforced in code.** `VirtualDisplayServer` takes a host that defaults to `127.0.0.1` and raises `ValueError` unless `ipaddress.ip_address(host)` is an IPv4 loopback address. IPv6 and `localhost` are not served. A port that is busy never stops the daemon: it logs `virtual display disabled: port unavailable` once and goes on without it.
- **The token and how `agent-desk open` gets it.** The daemon makes `secrets.token_urlsafe(32)` (256 bits) at start and writes `{"port": N, "token": "..."}` to `web.json` in the runtime directory (the 0700 directory the hook socket is in), created 0600 and atomically, removed on stop. `agent-desk open` reads it, refuses a directory or a file that is not owned by the user or is readable by others, and opens the URL with `webbrowser.open`. It prints the address **without** the token.
- **The virtual display is a `Display`, attached while someone watches.** `VirtualDisplay` has the size of the landscape frame (480 by 320), `supports_partial = False`, encodes each pushed frame to PNG and keeps the latest. The server attaches it to the host when the first event-stream client connects and detaches it when the last one leaves. With no browser watching no display accepts a frame, so no key (the pad's included) decides a request nobody can see; this is the host's existing rule applied to this display.
- **Event stream, not websockets.** `GET /events` is `text/event-stream`: a `retry: 1000` line, then an event `state` with JSON `{"seq", "width", "height", "keys": [{"key", "label", "tone", "aria"}] (always three slots), "knob"}` on connect and after every pushed frame, and a `: ping` comment every 15 seconds. The frame itself is `GET /frame.png` (the latest PNG, or a blank frame before the first push), which the page reloads as `/frame.png?seq=<n>` on every event; that keeps `img-src 'self'` enough (no `data:` image) and the events small. The key labels are computed on the server by the same function that builds the page's HTML, from `host.bindings()` called **after** the push (scheduled with `loop.call_soon`, never inside the host's refresh), so a view that fails in `bindings` cannot re-enter the host.
- **The live page is the PP-04 output plus a script.** `render_page` gets an optional `live` argument: when given it adds `<script src="page.js" defer></script>`, `data-input` on the six buttons, the three status strings as `data-` attributes (so the script holds no string of its own) and starts in the safe state: connected, read-only, every button `disabled`. The script enables the buttons only if it found a token. The static preview from PP-04 is unchanged apart from the `data-input` attributes.
- **`page.js` is a static file** (`src/agent_desk/displays/virtual/page.js`, shipped in the package), about 100 lines, with no framework: it takes the token from `location.hash` and removes it from the URL, opens the event stream, updates the image and the three key labels with `textContent` and `setAttribute` only (never `innerHTML`, `eval` or `document.write`), posts `{"input": ...}` to `/action` with the header, maps the keys `1`, `2`, `3`, `ArrowLeft`, `Enter`, `ArrowRight` (ignoring key repeat and any modifier key) to the six inputs, shows the disconnected state when the stream errors (the browser reconnects by itself), and turns the page read-only again if an action comes back 403 (the token is from a previous daemon run).
- **Routes, exactly these:** `GET /` (the page), `GET /page.css`, `GET /page.js`, `GET /fonts/<file>` (only the two names in `FONT_FILES`, by dictionary lookup, never by joining a path), `GET /frame.png`, `GET /events`, `POST /action`. Anything else is 404 (after the three checks).
- **Limits:** at most 32 open connections and 8 event-stream clients (a ninth gets 503), a 5 second head timeout and a 5 second body timeout. A closed or erroring client is dropped quietly.
- **Two tabs:** both are event-stream clients of the one `VirtualDisplay` and both can act with the token; the queue's first-answer-wins rule decides, and the server answers 204 to both without saying who won.
- **The action reaches the host through one function**: `POST /action` with a known `input` calls `host.input(InputEvent(input, time.monotonic()))`, the same door the pad uses. The server never builds a decision and never touches the queue.

## Files to Create
| File | Purpose |
|------|---------|
| `src/agent_desk/displays/virtual/http.py` | The strict request reader, the response and SSE writers and every limit |
| `src/agent_desk/displays/virtual/security.py` | `new_token`, the Host, Origin, Fetch-Site and token checks and their reasons |
| `src/agent_desk/displays/virtual/display.py` | `VirtualDisplay`: PNG encoding, the latest frame, the client hub, attach and detach |
| `src/agent_desk/displays/virtual/server.py` | `VirtualDisplayServer`: loopback-only bind, routing, the event stream, `/action` |
| `src/agent_desk/displays/virtual/session.py` | Write, read and remove `web.json` safely |
| `src/agent_desk/displays/virtual/page.js` | The page's script |
| `tests/test_web_http.py` | The parser, the limits and the hostile corpus |
| `tests/test_web_security.py` | The checks, the 403 matrix over a real socket, the loopback refusal |
| `tests/test_web_server.py` | Routes, headers, the event stream, `/frame.png`, caps, two tabs |
| `tests/test_web_open.py` | The session file, `agent-desk open`, the script's static rules |
| `tests/test_web_integration.py` | A real `Daemon`: hook, event stream, click, decision |

### displays/virtual/http.py
- Pattern to copy: `daemon/transport.py` (module docstring that states the rules, small typed functions, limits as named constants at the top).
- `Request(method, path, headers: dict[str, str], body: bytes)` with lower-cased header names. `async read_request(reader) -> Request` raises `HttpError(status, reason)` for every rejection above. Read the head with `reader.readuntil(b"\r\n\r\n")` under `asyncio.wait_for(..., HEAD_TIMEOUT)` and the stream limit set to the head limit, then validate the bytes **before** splitting: no `\r` or `\n` except as the `\r\n` pairs, no byte below 0x20 or 0x7f or above 0x7e (a header value may hold `\t`), then split on `\r\n`, parse the request line with a strict regular expression (`^(GET|POST) (/[A-Za-z0-9._~/-]*) HTTP/1\.1$` plus the allowed query for none of the routes), and each header with `^([!#$%&'*+.^_`|~0-9A-Za-z-]+):[ \t]*(.*?)[ \t]*$`; a line starting with a space or tab is a fold and is refused.
- Response helpers: `response(status, headers, body)` that adds the common security headers, and the SSE helpers (`sse_head`, `sse_event`, `sse_ping`). All text is ASCII; the reason phrase comes from a fixed table.

### displays/virtual/security.py
- `new_token() -> str`; `Rejection` (a `StrEnum` of the six reasons); `check_common(request, port) -> Rejection | None` (Host, Origin if present, Sec-Fetch-Site if present); `check_action(request, port, token) -> Rejection | None` (the common checks, then `Origin` required, then the token with `hmac.compare_digest` on the bytes of both, and a token header that is missing or empty is `no_token`).

### displays/virtual/display.py
- `VirtualDisplay` with `name = "virtual"`, `size = (480, 320)`, `supports_partial = False`, `push` (encode with `image.save(buffer, "PNG", compress_level=1)`, bump `seq`, keep the bytes, then schedule one notification on the loop), `frame_png() -> bytes` (the latest, or a blank PNG before the first push), `subscribe() -> asyncio.Queue[int]` and `unsubscribe(queue)` where the first subscribe calls `host.attach_display(self)` and the last unsubscribe calls `host.detach_display(self)`. A subscriber queue holds at most one pending item (a slow client sees only the newest `seq`).

### displays/virtual/server.py
- `VirtualDisplayServer(host, display, token, *, port, bind="127.0.0.1", loc=None)`; `async start()` (validates the bind, starts `asyncio.start_server`, records the real port when `port=0` for tests), `async stop()` (closes the listeners, cancels the handlers), `port` property. The connection handler is: read the request, run `check_common`, route, and for `POST /action` run `check_action` first. Every error path answers with a fixed body and closes.
- The page for `GET /` is `render_page(host.bindings() or default, PageState("connected", True), frame=FrameRef("frame.png?seq=0", 480, 320), loc=loc, live=...)` so the server never trusts a client for what it shows.

### displays/virtual/session.py
- `write_session(runtime_dir, port, token, uid)` (`prepare_runtime_dir`, write a sibling temp file created with `os.open(..., O_WRONLY | O_CREAT | O_EXCL, 0o600)`, `os.replace` onto `web.json`), `read_session(runtime_dir, uid) -> Session | None` (returns `None` unless the directory passes `check_runtime_dir`, the file is a regular file owned by `uid` with mode 0600, and the JSON has an integer port in 1024..65535 and a token of at least 43 characters), `remove_session(runtime_dir)`.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/displays/virtual/page.py` | `render_page(..., live: LiveConfig \| None = None)`; `data-input` on the six buttons; a function `controls_state(bindings, loc)` that returns the three key slots and the knob label, used by the HTML and by the event JSON so they cannot differ |
| `src/agent_desk/daemon/server.py` | `Daemon(..., web_port: int \| None = None)`; the port comes from the argument, then `AGENT_DESK_WEB_PORT` (an integer from 1024 to 65535, else the default 4230 with a logged warning), then 4230; `start()` makes the token, starts `VirtualDisplayServer` after the hook socket and writes the session file; a port that is unavailable is logged and skipped; `stop()` stops the server and removes the file |
| `src/agent_desk/cli.py` | Implement `open`: read the session, `webbrowser.open(f"http://127.0.0.1:{port}/#token={token}")`, print the address without the token; a clear message and exit code 1 when the daemon is not running, the session is unsafe or the browser could not be started |
| `src/agent_desk/messages/en.json`, `pt-BR.json`, `es.json` | `open.opened`, `open.not_running`, `open.failed`, in the three languages |
| `README.md` | A "Virtual display" section: `agent-desk open`, what is served and where, the token, the read-only mode, and the security model in a short list |
| `issues/_index.md` | FN-07 `todo` to `planned` (done by the planner), then `done` after the merge |

Do not touch `broker.py`, `queue.py`, `host.py`, the contracts in `core/`, the decision log, the hook, the wire format, `theme.py` or any frame. The PP-04 preview must keep producing a page with no script.

## Data Requirements
The session file `web.json` (runtime directory, 0600, removed on stop): `{"port": <int>, "token": "<43+ char urlsafe string>"}`. Nothing else is stored.

## Testing Strategy
- `tests/test_web_http.py` (no server, a stream fed with bytes): a valid `GET /` and a valid `POST /action` parse; then each of these is refused with the status in brackets: request line over 1,024 bytes (414), head over 8 KiB (431), 33 headers (431), a body over 256 bytes (413), a bare `\n` as a line ending (400), a bare `\r` (400), a NUL byte in a value (400), a control byte in a name (400), a folded header line (400), a non-ASCII byte in a header (400), a header name with a space or a colon-less line (400), a duplicated `Host` (400), a duplicated `Origin` (400), two `Content-Length` (400), a non-numeric or negative `Content-Length` (400), `Transfer-Encoding: chunked` (400), `Expect` (400), an absolute-form target `GET http://evil.example/ HTTP/1.1` (400), targets `//x`, `/../x`, `/%2e%2e/x`, `/a\x00b`, `/a b` (400), HTTP/1.0 and HTTP/2 request lines (400), `PUT`, `DELETE`, `OPTIONS`, `HEAD`, `CONNECT` (405), an empty stream and a half head followed by EOF (closed without a reply), and a slow reader (head timeout, with a patched short timeout). A deterministic fuzz (a seeded random generator, 2,000 mutated inputs built from a valid request) must always end in a parsed request or an `HttpError`, never another exception and never a hang.
- `tests/test_web_security.py` (a real `VirtualDisplayServer` on port 0 and a raw `asyncio.open_connection` client, so the bytes are exactly what the test wrote): `POST /action` answers 403 for each of: no token, an empty token, a wrong token, a token with a trailing space, a token of 10,000 characters, a valid token with `Host` of `localhost:<port>`, `127.0.0.1` (no port), `127.0.0.1:<port+1>`, `[::1]:<port>`, `evil.example`, a missing `Host`; a valid token with `Origin` of `http://evil.example`, `null`, `http://localhost:<port>`, `http://127.0.0.1:<port>.evil.example`, `https://127.0.0.1:<port>`, `http://127.0.0.1` and a missing `Origin`; a valid token with `Sec-Fetch-Site: cross-site` and `same-site`; and it answers 204 for the one valid request. A foreign `Host` gets 403 on `GET /`, `GET /events`, `GET /frame.png` and on a path that does not exist (404 never leaks past the check). `OPTIONS /action` with a cross-origin preflight is 405 and the response has no `Access-Control-*` header. A wrong content type is 415. A 403 never reaches the host: a counting fake host records zero `input` calls across the whole matrix. A logged rejection holds only the reason (capture the log and assert none of the attacker-chosen strings is in it).
- The loopback refusal: constructing the server with `0.0.0.0`, `::`, `::1`, `192.168.1.10`, `10.0.0.1`, `localhost` and an empty string raises `ValueError`; `127.0.0.1` and `127.0.0.2` are accepted. A busy port makes `start()` raise `OSError`, and the daemon test below shows it is survived.
- `tests/test_web_server.py`: each route returns the right status, `Content-Type` and the security headers; `Cache-Control: no-store` on all but the fonts; no response ever has `Set-Cookie` or `Access-Control-*`; `/fonts/` serves only the two bundled names and answers 404 for `/fonts/../page.css`-style attempts; `/frame.png` is a blank PNG of the display's size before any frame and the latest frame after a push; the event stream sends `retry: 1000`, a first `state` event on connect and a new one per frame, with the key slots and aria text equal to what `render_page` puts in the HTML for the same bindings; a ninth stream client gets 503; a client that disconnects is dropped and the last one leaving detaches the display (the fake host records `detach_display`); two clients both receive each frame; 33 simultaneous connections: the extra ones are refused; `stop()` closes the streams.
- `tests/test_web_open.py`: `write_session` creates the file 0600 inside a 0700 directory and `read_session` returns it; it returns `None` for a wrong owner, a mode of 0644, a symlink, a directory that is group or world accessible, a malformed JSON, a port out of range and a short token; `remove_session` is idempotent. `agent-desk open` with a fake `webbrowser.open` opens exactly `http://127.0.0.1:<port>/#token=<token>`, prints an address with no token in it, and exits 1 with a message when there is no session or it is unsafe. The script's static rules: `page.js` contains none of `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `eval(`, `new Function`, `document.write`, `localStorage`, `sessionStorage`, `document.cookie`, `XMLHttpRequest` and no `http://` or `https://`, uses `history.replaceState`, and the live page has exactly one `<script>` whose `src` is `page.js` and no inline script.
- `tests/test_web_integration.py` (a real `Daemon`, port 0): a hook client sends a `permission_requested` over the unix socket; within 1 second the event stream delivers a `state` and `/frame.png` is the request's frame (acceptance 1); `POST /action` with `key1` and the token makes the hook receive `allow` with `by` `console`; the same with no token answers 403 and the request stays pending and unanswered; two event-stream clients both see the frame and two posts race with the first answer winning; a daemon whose port is taken starts, logs once and the hook round trip still works; `stop()` removes `web.json`; with no client connected a `POST /action` for `key1` decides nothing (nothing was shown).
- The PP-04 and FN-06 tests and `tests/test_theme.py` pass unchanged; the PP-04 static preview still has no script.

## Implementation Order
1. **The parser first (riskiest: it is the input of everything).** `displays/virtual/http.py` and `tests/test_web_http.py`, with the hostile corpus and the fuzz written before the code that makes them pass. Run `uv run pytest tests/test_web_http.py -q`.
2. **The security layer on a running server.** `security.py`, the `VirtualDisplayServer` skeleton (bind check, the three checks, limits, `POST /action` into a callback, a fixed 404) and `tests/test_web_security.py`. **Checkpoint: run `check` once, then stop and show the owner the security layer, the 403 matrix and the loopback refusal before continuing.**
3. `display.py`, the event stream, `/frame.png`, the static assets and `tests/test_web_server.py`.
4. The live page: `render_page(live=...)`, `controls_state`, `page.js` and the static-rule tests.
5. `session.py`, `agent-desk open`, the catalog keys and `tests/test_web_open.py`.
6. The `Daemon` wiring and `tests/test_web_integration.py`.
7. The browser check (see Verification): run a real daemon, open the page in a real browser, send a request, click, and look at the screenshots.
8. README, then `make check` once at delivery. Open the pull request and merge it after the CI is green (the issue is not closed until it is on `main`).

## Security Considerations
- This server can approve a command that runs on the machine, so it is the surface that most needs to be right. The rules: loopback only, enforced in code; every request checked for `Host` and `Origin` before anything else; every action carries a 256-bit per-run token compared in constant time; no CORS and no cookies anywhere; a strict parser that refuses what the standard library tolerates; a strict Content-Security-Policy with no `unsafe-inline`; every string a page shows is HTML-escaped on the server and set with `textContent` in the script; a client-supplied string never reaches a log.
- **A decision still goes through the host's rule**: a key acts only on a request a display has accepted a frame for. With no browser watching, the virtual display is not attached, so a stray `POST /action` decides nothing. The server never builds a `Decision` and never touches the queue.
- **Accepted risks, for the owner to know** (the first two are the owner's decisions above): (1) without the token the page shows the frames, so any local process that reaches the loopback (another user of the same Mac, or a process of yours) can read the commands that are waiting; (2) the token travels in a URL fragment, which the browser may keep in its history until the daemon restarts (a new token then makes the old one useless); (3) there is no TLS (loopback only); (4) another local process can fill the connection caps and make the page unavailable, which never blocks a session because the hook falls through to the terminal.
- The session file is created 0600 in the 0700 runtime directory and `agent-desk open` refuses anything that is not owned by the user or that others can read.
- A busy port or a failing page never stops the daemon or a hook round trip.

## Pattern to Copy
- `src/agent_desk/daemon/transport.py` for the style of a security-sensitive module (docstring that states the rules, named limits, small functions, the directory and file checks), `src/agent_desk/daemon/host.py` for how a component is kept from deciding anything by itself, and `tests/test_daemon_host.py` for a test with a real `Daemon` and a hook client.

## Verification
- Command: `make check` is green (lint, `mypy --strict src tests`, pytest, `uv build`); at least 80 new tests.
- Command: `uv run pytest tests/test_web_http.py tests/test_web_security.py tests/test_web_server.py tests/test_web_open.py tests/test_web_integration.py -q` passes.
- Command: `grep -rniE "access-control|set-cookie" src/agent_desk/displays/virtual | wc -l` prints `0`.
- Command: `grep -cE "innerHTML|eval\(|document\.write|localStorage|sessionStorage" src/agent_desk/displays/virtual/page.js` prints `0`.
- Command: `uv build -q && unzip -l dist/*.whl | grep -c "displays/virtual/page.js"` prints `1` (the script ships in the package).
- Command: `uv run pytest tests/test_virtual_page.py tests/test_view_host.py tests/test_theme.py -q` passes unchanged.
- Manual check (the verifier does this too), with a real daemon and a real browser: start `AGENT_DESK_WEB_PORT=<free port> uv run agent-desk run` with a throwaway `XDG_RUNTIME_DIR`; run `uv run agent-desk open` (the browser opens; the address bar shows no token after the page loads); send a permission request with `uv run agent-desk hook PermissionRequest` fed a sample payload on standard input; see the frame appear in the page within a second; click `ALLOW` (and press `1` on another request) and see the hook print an allow; open the same address in a second tab and see both update; open `http://127.0.0.1:<port>/` with no token and see the page say it is read-only with every button disabled; stop the daemon and see the page show the disconnected state, then start it again and see it reconnect (read-only, because the token changed); and from a page on another origin (a local file or a second port that runs a one-line `fetch` to `/action`) see the request fail. Check it in a real browser with an emulated viewport, look at the screenshots, and read the browser console for errors.

## Out of Scope
- No TLS, no IPv6, no `localhost` host name, no listening beyond `127.0.0.1` (a second device on the network is a later, separate decision), no WebSocket, no HTTP keep-alive or HTTP/2, no cookies, no login, no per-tab tokens, no token rotation while the daemon runs.
- No config file and no setting for the port beyond the argument and `AGENT_DESK_WEB_PORT` (FN-08); no rotation or orientation setting for the virtual display (it is landscape, 480 by 320); no "who answered" distinction in the decision log between the pad and the page.
- No always-allow flow (FN-12), no usage view (FN-13), no service or login item (FN-15), no decision sources (FN-16).
- No change to the broker, the queue, the host, the contracts in `core/`, the decision log, the hook or the wire format, and no new dependency. Do not commit the browser-check script or its screenshots.

## Checkpoint
- `Checkpoint: sim` after step 2 (the strict parser, the token, Host and Origin checks, the 403 matrix and the loopback refusal, on a running server). Run `check` once there, then pause for the owner to review the security layer.


---

# Delivery notes

What changed against the plan while building it, and why:

- **The three checks and the loopback refusal were reviewed at the checkpoint** (after step 2) before the rest was built; the owner approved the security layer as it stood.
- **Every defence was proved by mutation, not only by a passing test.** A throwaway runner broke one defence at a time and the tests had to notice: 12 of 12 in the parser, 29 of 29 in the security layer, the server and the display (the three checks, the token comparison, the content type, the loopback address, the connection and stream caps, the font list, the frame query, the detach), 24 of 24 in the page script and 11 of 11 in the daemon wiring. The runner found four weak spots, all fixed: two tests that only compared a status code while two layers overlapped (so each refusal now asserts its reason code too), a missing test for the parser's own head limit, a script test written with a regular expression that could never match, and a default port that no test pinned (it is now asserted to be 4230).
- **A real bug was found by a test: Python's `$` matches before a final newline.** The session reader validated the token with `^[A-Za-z0-9_-]+$` and `.match`, which accepted a token ending in `\n`. Every anchored pattern in the module now uses `fullmatch` with no anchors. The parser's patterns were not exploitable (a bare newline is refused earlier) but were changed too.
- **The script's token regular expression had no anchor at its end**, so `#token=abc;def` became the token `abc`. It now needs the value to end at `&` or the end of the fragment. A fragment that is not a clean token leaves the page read-only.
- **Read-only has one source of truth in the script**: no token means read-only. A second flag was removed because it always moved together with the token and so could not be told apart by any test.
- **A fresh connection no longer gets the same state twice**: the first tab to watch attaches the display, which pushes a frame, and the stream used to send the connect-time state and then the same sequence number again. It now skips what it already sent.
- **A "server full" 503 is only sent after the request has been read.** Closing with unread data resets the connection and the client never saw the reply.
- **A `/favicon.ico` route answers 204** (after the same Host checks), so the browser console shows no error. This route was not in the plan.
- **The page script is tested for behavior with Node and a small fake DOM** (`tests/js/page_harness.cjs`): the token read and removed from the address bar, the 403 turning the tab read-only, the disconnected state, the shortcuts (no repeat, no modifier, no double send on a focused button) and the state event. The tests skip when Node is not installed. The fake DOM does not dispatch a click on a disabled button, as a browser does not.
- **`agent-desk open` was checked end to end without opening a real browser**, through the `BROWSER` environment variable that Python's `webbrowser` honors.
- **A real browser check of the whole flow** (a real daemon, real `agent-desk hook` processes, a real Chrome driven by Playwright, 42 checks): open, connect, the token leaving the address bar, a request shown within seconds, a click and a shortcut answering real hooks, two tabs, TERMINAL leaving a request to the terminal, a tab with no token unable to decide, a page on another origin blocked by the browser, a forged Host and a forged Origin refused with the request still pending afterwards, the daemon stopping and the page showing disconnected, a new token on restart, the page reconnecting by itself and turning read-only when its old token is refused, and no horizontal scroll at 320 and 1440 px in both schemes. The only console error is the expected 403 of that last refusal.
- **Tests split differently from the plan**: the page and script tests are in `tests/test_web_page.py` and `tests/test_web_page_behavior.py`, and `tests/test_web_open.py` covers the session file and `agent-desk open`.
- **The daemon takes `web_port`** (0 picks a free port) and every test uses it, so no test ever binds the real port.
