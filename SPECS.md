# agent-desk — Specs

## Overview

agent-desk is an open-source (MIT) engine that turns a cheap USB macropad and a small display into a physical console for AI coding agents. Agent hooks feed a local daemon; the display shows the session waiting for input and its full command; the macropad answers it without switching windows. Displays, input devices, agents and on-screen views are all pluggable.

v1 ships for macOS with the owner's reference kit (a CH57x 3-key + knob macropad), a virtual display served as a local web page, the Claude Code adapter, an approval view and a usage view. The Turing 3.5" serial screen driver ships as experimental on macOS. Discovery, market and hardware spikes are in `DISCOVERY.md`.

## Problem Statement

A developer running many agent sessions in parallel loses minutes to sessions that stopped on a permission prompt in a terminal that is not in focus. The fix today is to cycle through terminals looking for the one waiting. Existing hardware answers to this need a Stream Deck or an ESP32 board; nothing open drives the cheap macropads and USB screens many developers already own.

## Goals

- In a normal week of parallel sessions, every pending approval reaches the console within about one second and is answered from the macropad without switching windows. No session is discovered stalled after the fact.
- The terminal prompt is never blocked: the console and the terminal race, and the first answer wins.
- Adding a device, an agent or a view is a new module behind an existing interface, never a change to the core.
- A stranger with the same kit can install it, run `agent-desk setup` and approve a prompt within 15 minutes, reading only the README.

## Scope

### In v1

- Engine core: event queue, view host, driver registry, config.
- Input driver: CH57x 3-key + knob macropad on macOS (shared-mode IOKit read of a remapped pad).
- Display drivers: virtual display (local web page, primary) and Turing 3.5" rev A (experimental on macOS).
- Agent adapter: Claude Code.
- Views: approval queue, usage (from local Claude Code transcripts).
- CLI: `run`, `hook`, `devices`, `setup`, `open`, `remap`.
- Decision log (JSONL) from day 1.
- Private plugins live outside this repository (for example, forwarding approvals to a chat-based approval hub, or reading usage from a self-hosted usage service); the core only provides the plugin API.

### Out of v1

Other macropads and screens; Codex and Gemini adapters; Windows and Linux builds; rule-suggestion view; question answering (`AskUserQuestion`); office-style session map view; CI/deploy/media views; multi-machine; jumping focus to a session's terminal; ESP32 or wireless hardware. Each is a later driver or view, and the core must not prevent any of them.

## User Stories

- As the owner, deep in one terminal, I see "1 of 3 · billing-api · Bash: pnpm prisma migrate dev" on the display, read the whole command, press key 1, and the session continues; the terminal prompt disappears by itself.
- As the owner, I press key 3 on a command I want to read carefully: the request leaves the display and stays open in its terminal.
- As the owner, I answer a prompt in the terminal first: the display drops that request within a second and shows the next one.
- As the owner, with nothing pending, I turn the knob to the usage view and see today's tokens and sessions per project.
- As a new user, I plug in my pad, run `agent-desk setup`, press a key when asked, confirm the test frame and the screen rotation, and the config is written without me knowing any USB id.
- As a new user without a screen, `agent-desk open` shows the console in my browser, and I can approve by clicking its buttons.
- As a contributor, I add a driver for my pad as a separate package that registers an entry point, without forking the core.

## Functional Requirements

### Agent adapter: Claude Code

- `agent-desk hook <event>` is the single command installed in Claude Code hooks; it reads the hook payload on stdin and talks to the daemon. It is a Python entry point, not a shell script.
- Events used: `PermissionRequest` (blocking), `PostToolUse`, `PermissionDenied`, `Notification` (`permission_prompt`, `idle_prompt`, `agent_needs_input`), `Stop`, `SessionStart`, `SessionEnd`.
- `PermissionRequest`: the hook sends the request to the daemon and waits for a decision. The daemon answers `allow`, `deny` or `pass`. On `allow` / `deny` the hook prints `{"hookSpecificOutput":{"hookEventName":"PermissionRequest","decision":{"behavior":"allow"|"deny", ...}}}`; on `pass`, daemon unreachable, or its own timeout, it exits with no output so the terminal prompt keeps working. The hook never decides without a key press or click.
- The hook timeout stays at Claude Code's default (600 s). Spike, 2026-10-14: the terminal prompt is shown while the hook blocks, and the first answer wins.
- When the terminal answers first, Claude Code does not cancel the hook. The daemon clears the request on the matching `PostToolUse`, `PermissionDenied` or `Stop` for that session, and a late hook answer is ignored.
- `agent-desk install-hooks` writes the hook entries into the user's Claude Code settings after showing the diff and asking for confirmation, and `uninstall-hooks` removes them.
- Every event is converted to the neutral event schema (JSON Schema, versioned) before it reaches the queue.

### Approval queue

- Requests are ordered oldest first. The view shows the oldest with an "N of M" counter, session label (project folder), tool name and the full tool input.
- Default bindings on this view: key 1 = allow, key 2 = deny, key 3 = leave to the terminal (removes it from the display, the hook returns `pass`), knob rotation = next / previous request, knob press = scroll a long command.
- "Always allow" (a permanent rule from `permission_suggestions`) is reachable only through a two-step confirmation on the display, never one press.
- A new request preempts whatever view is on screen; when the queue empties, the previous view returns.
- Every decision (who answered: pad, virtual display, terminal, hub; latency; tool; session) is appended to a JSONL decision log under the user data dir.

### Views

- A view renders a frame for a given display size and handles generic inputs: `key1`, `key2`, `key3`, `knob_press`, `knob_cw`, `knob_ccw`.
- Default bindings: key 1 = yes, key 2 = no, key 3 = cancel; each view may rebind. A fixed strip shows the current bindings above the keys.
- Knob rotation moves between views unless the active view captures it; knob press selects while navigating and acts as a fourth button when a view needs one.
- v1 views: approval (above) and usage. The usage view reads local Claude Code transcripts and shows today's and this week's tokens and sessions per project; cost is shown only when a price table is available.
- Views are discovered by entry points; a broken view is disabled with an error frame, never crashes the daemon.

### Display drivers

- Interface: device size, `push(image, region)`, optional brightness. The core renders with Pillow and sends changed regions only.
- Virtual display: the daemon serves a page on `127.0.0.1:4230` showing the current frame live, with clickable 1 / 2 / 3 / knob controls. It renders the same frames as any physical display.
- Turing 3.5" rev A: serial driver based on the MIT clone's protocol code (attributed), never on the GPL reference library. Marked experimental on macOS: on the owner's Mac every frame renders garbled (DISCOVERY, hardware spike). Rotation is configurable.

### Input drivers

- Interface: emits generic inputs with timestamps; reports connect / disconnect.
- CH57x macOS driver: opens the pad's HID interfaces in **shared** mode through IOKit (exclusive capture needs root and is not used) and reads keyboard usages. It requires the macOS Input Monitoring permission for the app running the daemon and must detect and explain its absence (the system only says "open failed").
- The pad must first be remapped to keys no app uses: keys F13, F19, F20; knob ccw F16, cw F17, press F18. F14 and F15 are excluded because macOS uses them for display brightness. `agent-desk remap` writes this map with `ch57x-keyboard-tool` (detected on PATH; not bundled) after confirmation, and `agent-desk remap --factory` restores the factory media map recorded in the spike.

### Device configuration

- Devices are matched by USB identity (VID:PID, serial when present, physical location only to tell identical devices apart), never by port path. The pad has no serial; the LCD reports `USB35INCHIPSV2`.
- `agent-desk devices` lists connected candidates per driver with their identity.
- `agent-desk setup` is interactive: pick the pad ("press any key on it"), offer the remap, pick the display (test frame, "is this the one?"), choose rotation, check bindings, choose views. It writes the config.
- Config: TOML at the user config dir (`~/.config/agent-desk/config.toml`), with device identities, rotation, bindings, enabled views and plugin settings. Environment variables override for tests and CI. The daemon reloads it on change.
- Hot-plug: a device that disappears or reappears on another port is re-matched without restarting the daemon; the virtual display keeps working while a physical device is missing.

### Decision sources and data providers (plugins)

- A decision source sees pending requests and may answer them (for example, a chat-based approval hub). agent-desk stays the only hook on the machine; the first answer among pad, virtual display, sources and terminal wins.
- A usage data provider can replace the transcript reader in the usage view (for example, a self-hosted usage service).

### CLI

`agent-desk run` (foreground), `agent-desk hook <event>`, `agent-desk devices`, `agent-desk setup`, `agent-desk open` (opens the virtual display with its token), `agent-desk remap [--factory]`, `agent-desk install-hooks` / `uninstall-hooks`, `agent-desk service install|uninstall` (LaunchAgent).

## Non-Functional Requirements

- **Latency**: a `PermissionRequest` appears on the virtual display within 1 s and on the Turing screen (when it works) within 1 s using partial updates (a full-width 40 px strip measured about 0.2 s; a full frame about 2 s, so full redraws happen only on view change).
- **Security**:
  - The daemon is an approver (a hook `allow` also passes Claude Code `ask` rules), so it is guarded as one.
  - Hook-to-daemon transport: a unix socket in a user-only directory with mode 0600 and a short path (macOS caps socket paths at 104 bytes).
  - Virtual display: binds `127.0.0.1` only; a random token per daemon run is required for any action; requests must carry `Host` and `Origin` of `127.0.0.1:4230`; without the token the page is read-only. This blocks other web pages from approving through localhost.
  - Hook payloads are validated against the schema; malformed input means `pass`.
  - No network listener other than the virtual display; no telemetry leaves the machine unless the owner configures an OTLP endpoint.
- **Reliability**: a crash or hang in the daemon never blocks a session (the hook falls through). A missing device never stops the daemon.
- **Accessibility and theme**: theme tokens (colors, font, spacing) in one module; no literal colors in views; the virtual display page follows `prefers-color-scheme` and `prefers-reduced-motion`.
- **i18n**: every on-screen and CLI string comes from message files in `en`, `pt-BR` and `es`. Logs, comments and README in English.
- **Observability**: OpenTelemetry with a console exporter by default and the exporter chosen by environment; spans for hook round trip and decision latency.
- **Portability**: the core uses no macOS-only API; macOS specifics live in drivers and in the service installer. The transport sits behind an interface so Windows can use a named pipe or localhost with a token later.

## Tech Stack

Versions checked on 2026-10-16.

| Piece | Choice | Version |
|---|---|---|
| Runtime | Python | 3.14.8 `[assumed]`: 3.15.0 is current, but `hidapi` 0.15.0 has no cp315 wheel yet; move to 3.15 when the remaining wheels land |
| Packaging and tasks | uv | 0.12.10; dev tools in `[dependency-groups]` |
| Rendering | Pillow | 12.3.0 |
| Pixel conversion | numpy | 2.5.4 |
| Serial | pyserial | 3.5 |
| HID on macOS | IOKit through ctypes or a small bundled Swift helper (decided by the first issue) | system |
| HID elsewhere (later drivers) | hidapi | 0.15.0 |
| Config | tomllib (stdlib) to read, tomli-w to write | tomli-w 1.2.0 |
| Telemetry | opentelemetry-sdk | 1.45.1 |
| Tests | pytest | 9.1.1 |
| Lint / format | ruff | 0.17.1 |
| Types | mypy (strict) | 2.4.0 |
| Pad remap | ch57x-keyboard-tool (external, user-installed) | v1.7.0 |

A Python web backend stack (FastAPI, SQLAlchemy, Celery) does not apply: there is no web backend, database or queue, only a local daemon. The virtual display uses the standard library HTTP server with server-sent events; a framework enters only if the page grows beyond one stream and one action endpoint.

## Architecture Overview

```
Claude Code ──hook (stdin JSON)──> agent-desk hook ──unix socket──> daemon
                                                                     │
                       ┌──────────── neutral events ─────────────────┤
                       ▼                                             │
                 approval queue ──> view host ──frames──> display drivers ──> virtual page / Turing LCD
                       ▲                ▲
                       │                └──generic inputs── input drivers <── CH57x pad (shared IOKit)
                       └──decisions── (pad, virtual page, hub plugin, terminal-cleared events)
                                      └──> decision log (JSONL)
```

- Agent adapters, input drivers, display drivers and views register through Python entry points (`agent_desk.agents`, `agent_desk.inputs`, `agent_desk.displays`, `agent_desk.views`).
- The neutral event schema is versioned JSON Schema in the repo, so tools in other languages can generate types from it.
- One daemon per user session, run by a LaunchAgent or in the foreground.

## Constraints

- macOS on Apple Silicon first; Windows and Linux are contracts, not deliverables.
- MIT license; no GPL code imported (the Turing reference library is GPL-3.0).
- Hardware already owned; no AI cost.
- Public-repo rules: license, cold-start README, `gitleaks` on history before going public, planning text written for a stranger (no private project names or paths; the private plugins live elsewhere).
- Setup order: FN-00 (check), FN-00b (git + GitHub + issues), then features; CI runs the same `make check` (lint, typecheck, test, build) on PR and push to main, with `dependabot.yml`.

## Open Questions

- macOS HID implementation: ctypes on IOKit inside the Python process, or a small Swift helper binary streaming events (what the spike used)? First issue decides; it also confirms the Input Monitoring detection message.
- Turing LCD on macOS: time-boxed raw-USB attempt (pyusb, detaching Apple's CDC driver) or a capture of the Windows vendor software? Meanwhile, test the driver on Linux.
- The pad's LEDs: the knob press toggles them in firmware. Can `ch57x-keyboard-tool led` modes be driven at runtime to light the pad when a request is waiting?
- Usage view cost: which price table, if any, the public version uses.
- ICU message syntax in Python: which library renders plurals for the three locales without a heavy dependency.
- Second physical display while the Turing driver is experimental: an old phone or tablet on the virtual page is the cheapest candidate, but needs the page reachable beyond `127.0.0.1` with the same token rules.
