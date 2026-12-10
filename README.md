# agent-desk

A physical desk companion for coding agents: approve prompts and watch usage from a macro pad and a small display.

Status: early scaffold. Only the quality baseline exists so far.

## Requirements

- [uv](https://docs.astral.sh/uv/) 0.12.10 (enforced by `required-version` in `pyproject.toml`)
- Python 3.14 (uv installs it from `.python-version`)
- For the Turing screen on macOS: libusb (`brew install libusb`)

## Checks

```
make install   # uv sync --frozen
make check     # lint, typecheck, test, build; stops at the first failure
```

| Target | Command |
|---|---|
| `lint` | `ruff check .` and `ruff format --check .` |
| `typecheck` | `mypy --strict src tests` |
| `test` | `pytest` |
| `build` | `uv build` (wheel and sdist) |

## Version decisions

- **Python stays on 3.14.** 3.15.0 is out, but `hidapi`, needed by later non-macOS input drivers, has no cp315 wheel yet. Re-check before moving.
- **`.python-version` is 3.14.7, not 3.14.8.** 3.14.8 is released upstream, but uv 0.12.10 has no build for it yet, so it cannot resolve the pin. Bump when uv ships it.
- **Pillow is 13.0.0, not 12.3.0.** 13.0.0 is the current release on PyPI.
- All other pins match the versions verified on PyPI: ruff 0.17.1, mypy 2.4.0, pytest 9.1.1, numpy 2.5.4, pyserial 3.5, tomli-w 1.2.0, opentelemetry-sdk 1.45.1.
- **`uv_build` is pinned to `>=0.12.10,<0.13`**, matching the required uv, although 0.13.x exists on PyPI. Bump it together with `required-version`.

## Internationalization

Every on-screen and CLI string comes from `src/agent_desk/messages/{en,pt-BR,es}.json`. There is no i18n dependency: the loader in `i18n.py` reads flat JSON, interpolates `{name}` fields, and picks plural forms from an object keyed by `one` and `other`. `en` and `es` use `one` for exactly 1; `pt-BR` uses `one` for 0 and 1 (CLDR). A missing key falls back to `en`.

To add a string, add the key to all three files (a test fails if the key sets or placeholders differ) and call `t("your.key", name=...)`. The locale comes from `AGENT_DESK_LOCALE`, then the system locale.

## Plugins

Agent adapters, input drivers, displays, views, decision sources and data providers are Python entry points in the groups `agent_desk.agents`, `agent_desk.inputs`, `agent_desk.displays`, `agent_desk.views`, `agent_desk.sources` and `agent_desk.providers` (the provider contract is in `docs/providers.md`). A plugin that fails to import is logged and skipped; it never stops the process.

## Telemetry

OpenTelemetry spans go to stderr by default (never stdout, which the hook command uses to answer the agent). Setting `OTEL_EXPORTER_OTLP_ENDPOINT` switches to OTLP over HTTP; `OTEL_TRACES_EXPORTER=none` turns export off. Nothing leaves the machine unless an endpoint is configured.

## Font

Rendering uses JetBrains Mono, bundled under the SIL Open Font License (`src/agent_desk/assets/fonts/OFL.txt`), so output does not depend on system fonts.

## Event schema

Agents talk to agent-desk through a neutral contract: `schema/v1/event.json` (seven event kinds, discriminated by `kind`), `schema/v1/decision.json` and `schema/v1/quota.json` (a status line report: two windows and a marker). The version is the directory, so a breaking change becomes `schema/v2/` and `v1` keeps working. The files are plain JSON Schema (draft 2020-12), so tools in other languages can generate types from them; `core/events.py` is the Python mirror and a test keeps the two in agreement.

The Claude Code adapter (`agents/claude_code.py`) maps hook payloads like this:

| Claude Code | Neutral event |
|---|---|
| `PermissionRequest` | `permission_requested` |
| `PostToolUse`, `PermissionDenied` | `permission_resolved` (`by: terminal`, meaning "not answered by agent-desk") |
| `Notification` `idle_prompt` | `session_idle` |
| `Notification` `agent_needs_input`, `permission_prompt` | `needs_input` |
| `Stop`, `SessionStart`, `SessionEnd` | `stopped`, `session_started`, `session_ended` |

Anything else, and any malformed payload, becomes an `Ignored` result with a fixed reason; the adapter never raises and never echoes payload content. A permission request has no `tool_use_id`, so requests are keyed by session, tool name and a hash of the tool input.

## Daemon and hook

`agent-desk run` starts the daemon in the foreground. `agent-desk hook <event>` is the command Claude Code runs for each hook: it reads the payload from stdin, validates it, and forwards it to the daemon over a unix socket. For a permission request it then waits for a decision.

- **The terminal always works.** The hook exits 0 and prints nothing unless a decision is `allow` or `deny`. If the daemon is down, unreachable, slow (the wait limit is 590 s, `AGENT_DESK_PERMISSION_WAIT` overrides it), or the answer does not match the request, Claude Code's own prompt carries on.
- **The daemon never decides on its own.** A request completes with `allow` or `deny` only through an explicit decision from an input or a decision source. Timeouts, shutdown, a session ending, or the terminal answering first all release the waiting hook with no output.
- **Who can talk to it.** The socket lives in a directory created with mode 0700 (`$XDG_RUNTIME_DIR/agent-desk`, or `/tmp/agent-desk-<uid>` when that path would be too long for the platform) and is created with mode 0600. Both sides check instead of trusting: the directory must be a real directory owned by you with no group or other access, the socket must be owned by you, and the peer's uid must be yours. A socket planted by another user is ignored by the hook.
- **Residual risk.** Any process running as your user can still connect. The socket protects against other users, not against your own malware.
- **Install it with `agent-desk install-hooks`** (next section), and only when the daemon runs: with nobody to answer, a real permission request waits for the full limit before falling back to the terminal.

Spans (`daemon.hook_round_trip`, `daemon.time_to_decision`) are emitted by the daemon, never by the hook process, and carry no tool input, request key or project path.

## Installing the hooks

`agent-desk install-hooks` registers `agent-desk hook <event>` for `PermissionRequest`, `PostToolUse`, `PermissionDenied`, `Notification`, `Stop`, `SessionStart` and `SessionEnd` in your Claude Code user settings (`~/.claude/settings.json`, or `$CLAUDE_CONFIG_DIR/settings.json`). With `--project` it writes the project's `.claude/settings.local.json` instead. `agent-desk uninstall-hooks` removes exactly the entries it added.

```
agent-desk install-hooks --dry-run     # show the diff, write nothing
agent-desk install-hooks               # show the diff, ask, back up, write
agent-desk install-hooks --yes         # same without the question (needed without a terminal)
agent-desk uninstall-hooks
```

- **Nothing is written without a diff and a yes.** The diff is the exact bytes that will be written. Without a terminal the command refuses unless you pass `--yes`. `--dry-run` always writes nothing.
- **A backup comes first.** The original is copied to `settings.json.agent-desk-<UTC time>.bak` (mode 0600) in the same folder before the file is touched, and old backups are never deleted. The write is atomic. A settings file that is a symlink keeps being one and its target is edited; a file with several hard links is refused.
- **Only the hooks change.** Permission rules and every other key are carried through untouched, and the file keeps its indentation and spelling when it is in the usual format. Claude Code reads strict JSON, so a file with a comment, a trailing comma or a duplicate key is refused instead of rewritten.
- **Another `PermissionRequest` hook is your call.** Two approvers waiting on the same prompt is what to avoid, and the tool cannot tell a status notifier from an approver. If one exists in your user or project settings, the command lists it and asks to `keep` both, `skip` our `PermissionRequest` entry (the other six are still installed) or `abort`. `--permission-hook keep|skip` answers for scripts; `--yes` alone refuses. Hooks that come from plugins or managed settings are not read.
- **The command is an absolute path.** The entry points at the `agent-desk` that runs the command, never at a name looked up through `PATH`. It refuses when that file, or the folder it sits in, can be changed by group or others or belongs to another user, because a replaced binary under a `PermissionRequest` hook could approve everything. Run it from an installed `agent-desk` (for example `uv tool install`), not from `python -m`.
- **Install is idempotent.** Running it again adds nothing; if the tool moved, the paths are updated in place. The `PermissionRequest` entry states `timeout: 600` so a later change of the default cannot cut a pending approval short.

## Decision log

Every way a permission request can end appends one line to `decisions-YYYY-MM.jsonl` in the data directory (`$XDG_DATA_HOME/agent-desk`, or `~/.local/share/agent-desk`). A new file starts each month (UTC); nothing is deleted. The directory is created with mode 0700 and the files with 0600.

Each line has `ts`, `agent`, `session_id`, `cwd`, `tool_name`, `input_hash`, `decision` (`allow`, `always_allow`, `deny`, `pass`, or `null` when the terminal answered and the log cannot tell which), `by` (`console`, `source`, `terminal`, `system`), `source` (the decision source's name on a `by: "source"` line, `null` otherwise), `reason`, `latency_ms` and `rule`. The `reason` is one of `decided`, `deferred`, `terminal`, `abandoned`, `stopped`, `timeout`, `shutdown`, `capacity`, and, for answers that arrived too late, for the wrong request or with a rule that was not suggested, `late`, `unknown_key`, `key_mismatch` and `rule_mismatch`. A decision source's refused answers add `invalid_answer`, `not_ready`, `read_only` and `incomplete_detail`; the text of a deny message is never logged.

`rule` is `null` except on an `always_allow` line, where it summarises the accepted rule: `type`, `behavior`, `destination`, `mode`, `tools` (the tool names), `directories` (a count) and `digest` (the same kind of hash as `input_hash`, of the whole rule, to find it in the settings file Claude Code wrote). It never holds the rule's content or a directory path: for a shell command, the rule Claude Code suggests can be the whole command.

The raw tool input is never written: `input_hash` is the first 16 hex characters of the SHA-256 of the canonical input, useful to correlate repeated requests. It is not a secret (a short command can be recovered from it by brute force), which is why the file is private. A write failure is logged once and never changes a decision.

## Decision sources

A decision source is a plugin that is shown the requests waiting on the pad and may answer them: a chat bot, a phone app, another machine. The pad, the virtual display and the terminal prompt keep working; the first answer wins.

A source runs only when `config.toml` names it. An installed source that is not named is never imported:

```toml
[sources]
decide = ["file-drop"]   # sees every request and may approve or deny it
observe = ["notifier"]   # sees every request, never answers

[plugins.file-drop]
dir = "/Users/you/.local/share/agent-desk-drop"
```

**A source under `decide` is a full approver**: its `allow` runs the command, and in Claude Code a hook's `allow` passes over `ask` rules. It sees every command and file content your agent asks about, and probably sends them to its own service. Enable one only if you trust its code and that service. `agent-desk run` prints one line per enabled source saying what it can do.

A source sees what the approval card shows, never the session id, the full working directory or the suggested rules. It can answer only `allow` or `deny`, never "always allow", and never `allow` a request it could not be shown in full. A source that hangs, fails or floods is turned off until the daemon restarts, and it cannot delay the pad. Taking a source out of `[sources]` takes effect at once; adding one needs a restart. The contract, the limits and what is not protected are in [`docs/plugins.md`](docs/plugins.md), and `examples/file-drop-source/` is a complete source that answers from files.

## Virtual display

The daemon serves the console as a web page, so you can approve from a browser while there is no pad or screen. Start the daemon (`agent-desk run`) and open the page:

```
agent-desk open
```

The page shows the frame a physical screen would show, three key buttons labelled from the binding strip, a knob control, and the keyboard shortcuts (`1`, `2`, `3`, `←`, `Enter`, `→`). It follows the system color scheme, works from 320 px wide, and reconnects by itself if the daemon restarts, showing "disconnected" meanwhile. A held shortcut, or a held `Enter` on a focused button, sends one input. The port is 4230, or `AGENT_DESK_WEB_PORT` (1024 to 65535); if it is taken the daemon logs it and runs without the page.

Because this page can approve a command, it is guarded like the pad:

- It listens on `127.0.0.1` only, and the code refuses any other address.
- Every request must carry `Host: 127.0.0.1:<port>`, so a web page on another name that resolves to your machine gets nothing, not even a 404. A present `Origin` and `Sec-Fetch-Site` must match too.
- An action also needs the token of this run of the daemon (256 bits, new at every start) in an `X-Agent-Desk-Token` header, and an `Origin`. Anything else is a 403 and is logged by reason only. There are no cookies and no CORS headers, so another origin's page cannot send the token header at all.
- `agent-desk open` puts the token in the URL fragment, which no server sees. The page keeps it in memory and removes it from the address bar. A tab opened without it is read-only and says so: every button is disabled.
- A key acts only on a request that some display has accepted a frame for, and the virtual display counts as a display only while a tab is watching. With no tab open, nothing is decided by a stray request.
- The HTTP reader is strict: it refuses duplicated or folded headers, bare newlines, NUL bytes, absolute-form and dotted paths, and anything over small size limits.

Accepted risks: without the token the page shows the frames, so another process on the machine (or another user of it) that reaches the loopback can read the commands that are waiting; the token lives in the browser's history entry until the daemon restarts, when a new token makes it useless; there is no TLS on the loopback.

## The pad (CH57x on macOS)

The daemon reads the pad's three keys and knob (VID `1189`, PID `8890`) through IOKit with a shared open: no root, and no capture of the device. The reasoning and the measurements are in `docs/decisions/0001-macos-hid-via-ctypes.md`.

- **Permission.** macOS lets a process read input devices only with Input Monitoring. Grant it to the app that runs `agent-desk run` (your terminal) in System Settings > Privacy & Security > Input Monitoring, then quit and reopen that app. The run-at-login service needs it for its Python instead (see Running at login). Without it, `agent-desk run` says which app needs it and keeps serving the virtual display.
- **Remap.** After `agent-desk remap` (below) the pad sends F13, F19, F20 (keys) and F16, F17, F18 (knob), which macOS does not bind to media, volume or brightness. The factory media usages are understood too, so the pad works before you remap it.
- **Check it.** `python -m agent_desk.inputs.ch57x` prints each pad that connects with its identity, then each input with its delay from the device; `--raw` also prints every HID value before the mapping.
- A press that arrives twice within 30 ms (the firmware does this) counts once. A held key repeats, and each repeat is an input. The host drops the repeats that follow a change on screen (see the view host section).
- **Which pad.** The pad has no serial number, so it is known by its vendor and product id wherever it is plugged in. With no pad selected in the config, the daemon reads the one pad that is connected. With two identical pads connected, it reads neither until the config selects one by `location`, and a pad plugged in later never takes over the selected one. Unplugging and replugging is picked up without a restart. On a Mac with Apple silicon, macOS asks whether to allow the accessory each time the pad is plugged in; until you allow it, the pad does not exist for any program, so the daemon only sees it after that.

### Remapping the pad

Out of the box the pad sends media keys, so every press also plays, pauses or changes the volume on the Mac. `agent-desk remap` writes a map of keys macOS leaves alone into the pad's firmware, once; the pad keeps it when unplugged.

- **The tool.** The write is done by [`ch57x-keyboard-tool`](https://github.com/kriomant/ch57x-keyboard-tool) (MIT), which you install yourself: download version 1.7.0 for macOS from its releases page and put `ch57x-keyboard-tool` on your `PATH`. agent-desk refuses to run it if the file or a folder above it can be changed by another user, and it always passes the pad's product id, so it never programs a different CH57x board. Writing needs no sudo.
- **Stop the daemon first.** `remap` refuses while `agent-desk run` (or the service) is running: you press every key to check the result, and a running daemon would read those presses as answers.
- **`agent-desk remap`** validates the map with the tool, shows what will be written, asks (the default is No), writes, then asks you to press each control and checks that all six arrive. It also asks whether anything happened on the Mac while you pressed them. There is no `--yes`: a write to the pad always has someone in front of it.
- **`--factory`** writes the factory media map back. The pad's current map cannot be read, so this restores the factory keys, not a map you wrote yourself.
- **`--dry-run`** only validates the map and shows it; it needs no pad and never writes.
- If a write fails halfway, the pad may hold part of each map; `remap` offers to write again (every write replaces every binding) and otherwise prints the command to write the shipped map by hand. A Ctrl+C during the write does not stop it.
- Pressing the knob also toggles the pad's lights. The firmware does that, whatever the map.
- **The keys stay out of the focused app while the daemon runs.** A shared read cannot stop a key event, so the daemon asks macOS (`/usr/bin/hidutil`, no root) to turn the remapped keys of the pad it listens to, and of no other keyboard, into no key at all. It does so again after every replug and undoes it when it stops. With the daemon stopped, as during `setup` and `remap`, the keys reach the focused app: an editor may mark a document as edited and a terminal receives an escape sequence (iTerm2 sends Ctrl+P for F20). A daemon that is killed leaves the keys blocked until the pad is replugged. A pad on the factory map is not blocked.

The maps are in `src/agent_desk/inputs/ch57x/keymaps/` in the tool's own format, so you can also feed one to the tool by hand: `ch57x-keyboard-tool --product-id 34960 upload keymaps/agent-desk.yaml`.

## Display: the Turing 3.5" screen

A small USB screen sold as the Turing Smart Screen 3.5" (USB ids `1a86:5722`, serial `USB35INCHIPSV2`). The driver is `agent_desk.displays.turing`.

- **Plug it into a USB-A port** (directly, through a hub or through a C-to-A adapter) with an A-to-C cable. Over USB-C to USB-C it does not even power up.
- **macOS needs libusb:** `brew install libusb`. On macOS the screen's serial port garbles frames (shifted and repeated lines) whatever the pacing, so the driver talks to the screen over raw USB instead: it claims the screen's data interface through libusb, with no root and without detaching Apple's driver. While the daemon holds the screen, macOS refuses its serial port to every other program, so nothing can interleave bytes with a frame. Without libusb the daemon says so once and keeps serving the virtual display; install it and replug the screen. It never falls back to the serial port on macOS. On Linux and Windows the driver uses the serial port (115200 baud, RTS/CTS, opened exclusively).
- **It joins only by selection.** A screen that is merely plugged in is listed by `agent-desk devices` as `available` and never drawn on. Select it with `agent-desk setup` (which shows a test frame on it first) or with `[devices.display]` in the config. A display decides which requests a key can answer, so it has to be a deliberate choice. Every unit of this model reports the same serial: two of them are told apart only by `location`.
- **Rotation.** `[display] rotation` is `0` for landscape (480x320, the default), `90` for portrait, and `180` and `270` for the same two upside down. The panel is portrait and frames are turned in software. A reload applies it at once. Pick it by the side the USB plug comes out of:

  | `rotation` | Orientation | USB plug |
  |---|---|---|
  | 0 | landscape | top |
  | 180 | landscape, flipped | bottom |
  | 90 | portrait | right |
  | 270 | portrait, flipped | left |

- **Reserved area.** A cheap panel can have a dead or stained spot. `[display.reserved]` names a corner of the glass to keep empty: `corner` (`top-left`, `top-right`, `bottom-left` or `bottom-right`) and its `width` and `height` in pixels, all three as the screen looks at `rotation = 0` (plug on top). They stay the same whatever the rotation, because the spot belongs to the glass: a blemish at the bottom-right with the plug on top is at the top-left at `180`, the bottom-left at `90` and the top-right at `270`, and every frame follows it. Each frame gives up the rows or the columns that hold the spot (whichever costs fewer pixels) and lays itself out in the rest, so nothing is painted over. The rest must stay at least 288x240 at every rotation, the room a request needs for its three key labels; a larger area is refused with a message naming `display.reserved`. A reload applies it at once with a whole frame, and `agent-desk setup` paints it in the warning color on the test frame of the configured screen, so you can see where it falls before saving. The virtual display never has one.
- **What "shown" means here.** A key answers a request only once a display accepted a frame showing it. For this screen, accepted means the frame is queued on a live link: it reaches the glass within one transfer, about 0.2 s for a strip and up to about 2.4 s for a whole frame. When a write fails or the screen is unplugged, the display is dropped at once and keys stop answering what it showed. Unplugging and replugging is picked up within 2 s, without a restart.
- **Stopping dims it.** When the daemon stops it sets the brightness to 0, so an approval frame never looks live afterwards.
- **Experimental on macOS.** The daemon says so once per run, and the virtual display is the supported screen meanwhile. The label comes off when, on an Apple silicon Mac with the shipped driver, (1) the debug tool's `--series` matches every pattern's description after a power cycle, directly and through a hub; (2) a live `agent-desk run` of at least 30 minutes with requests arriving, strip updates, a view switch and one unplug and replug shows no garbled frame; and (3) both are recorded with the macOS version and the Mac model.
- **Debug tool.** `python -m agent_desk.displays.turing` lists the screens it sees and opens nothing. `--pattern NAME` writes one diagnostic pattern and prints what it should look like, and `--series` walks through all of them, waiting for Enter between them. `--rotation` applies to the `setup-test` pattern.
- Only three commands are ever sent to the screen (hello, brightness and draw a bitmap): cheap firmware does unknown things with unknown commands.

| Platform | Transport | Status |
|---|---|---|
| macOS (Apple silicon) | raw USB through libusb | experimental: whole frames and partial windows rendered right in a hardware test |
| Linux | serial port | not yet verified on hardware by this project |
| Windows | serial port | not yet verified on hardware by this project; two identical screens cannot be told apart (no location) |

## Running at login (macOS)

`agent-desk service install` keeps the daemon running without a terminal window: it starts at login and again after a crash.

- **What it writes.** One LaunchAgent, `~/Library/LaunchAgents/local.agent-desk.daemon.plist` (mode `0644`), that runs `<absolute path of agent-desk> run --service`. The path is the installed command you ran, never looked up on `PATH`, and install refuses it when the script, its Python or a folder above them can be changed by another user. Run it from where the tool is installed (`uv tool install`, or the project's virtual environment); a tool under Desktop, Documents, Downloads or iCloud Drive gets a warning, because macOS may not start a job from there.
- **What it carries.** Only `HOME`, a system `PATH`, your current language, `OTEL_TRACES_EXPORTER=none`, and, when set, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_RUNTIME_DIR`, `AGENT_DESK_CONFIG`, `AGENT_DESK_WEB_PORT` and `AGENT_DESK_PERMISSION_WAIT`. Nothing else from your shell reaches the plist (it is world-readable), so tokens and exporter headers stay out. `--dry-run` prints the plist, those names and the `launchctl` commands, and changes nothing.
- **When it restarts.** After a crash or a non-zero exit, at most every 30 s. Never after a clean stop: logging out, `uninstall`, or a condition a restart cannot fix (another daemon already running, an unsafe runtime folder), where the service stops after 10 s and stays stopped. A taken web port does not stop it: the hooks and the pad keep working without the virtual display. It runs only in a graphical login, so an SSH session never starts a second one.
- **Input Monitoring.** Under launchd there is no terminal to hold the permission, so it belongs to the Python binary that runs the daemon. On the first start the service asks once, which puts that binary in System Settings > Privacy & Security > Input Monitoring; switch it on (or add it with "+", Cmd+Shift+G and the path), then run `agent-desk service restart`. `agent-desk service status` prints the exact path. A Python upgrade changes that path, and the permission has to be granted again.
- **Logs.** `~/.local/share/agent-desk/logs/service.out.log` and `service.err.log` (under `XDG_DATA_HOME` when set), created `0600` in a `0700` folder. They hold fixed messages, never a path or a command; the error log is cut to its last 256 KiB at each start once it passes 1 MiB, and each run stops writing after 1 MiB.
- **`agent-desk service status`** shows whether the service is installed and loaded, its pid and last exit status, the virtual display address, the pad permission, a daemon started in a terminal that holds the socket instead, a warning when this terminal and the service would use different folders (and so would not see each other), and the last lines of the error log. **`restart`** restarts it, for instance after granting the permission.
- **macOS notices.** The first install shows a Background Items notification. The switch under System Settings > General > Login Items turns the service off; `service install` turns it back on.
- **`agent-desk service uninstall`** stops the service and removes the plist, only if agent-desk wrote it. The logs and the decision log stay.

## Setup

`agent-desk setup` takes you from "plugged in" to a config file without knowing any USB id. It asks one question at a time in the terminal and writes the file once, at the end.

1. It lists the devices every driver sees, in the same format as `agent-desk devices`.
2. **Pad.** "Press any key on the pad you want to use": the first device that sends a key is the pad, whatever its map. With two identical pads, the one you pressed is stored with its location. If the pad has never been remapped, that press also plays or pauses music; setup says so before waiting.
3. **Remap.** If the press was a media key (or any key agent-desk does not know), setup explains why and offers `agent-desk remap`, with the remap's own table and confirmation. Setup goes on whatever you answer: a pad that was not remapped still works, it only leaks into the Mac.
4. **Display.** The virtual display (`agent-desk open`) is always on and needs nothing. Each physical display shows a test frame and setup asks "is this the screen?", then cycles the rotations until the arrow points up. No physical display driver ships yet, so today this step only says the virtual display is on.
5. **Bindings.** With a pad, it shows the default controls and asks you to press each one once (the same check `remap` runs). If you do not keep them, you press the control that should act as key 1, key 2, key 3 and the knob press, in turn. Only those four can be rearranged, and each control is used once.
6. **Views.** Whether to show each installed view. `approval` is always on.
7. A summary, "Write the config?" (default yes), and a note about the Input Monitoring permission when a pad is configured.

- **Answer with the pad or the keyboard.** On a display question, key 1 is yes and key 2 is no, as the test frame shows; `y` and `n` work too. A press from a second pad never answers.
- **Enter keeps the current value** in every step, so running setup again edits the config instead of starting over, and Enter at every question leaves the file untouched (not even its modification time changes). `skip` is the same as Enter; `none` removes the pad or the display. Everything setup does not ask about (`locale`, `[plugins]`, view names that are not installed) is kept as it was.
- **Every step can be skipped.** Skipping the pad leaves a virtual-display-only config, which works.
- **It refuses while agent-desk runs**, because the daemon would read every key you press here. It also refuses without a terminal, and with a config it cannot read (it never overwrites a file it could not parse).
- Ctrl+C, or the end of input, before the write leaves the file as it was. A remap that already happened stays.

## Devices and configuration

`agent-desk devices` lists, per driver, the devices it sees now: the id, the serial (`-` when the device has none), the location when two identical devices are connected, the name and the status (`selected`, `available` or `unsupported`, with the reason). It opens no device. It exits 1 when the config file is invalid.

The config lives in `~/.config/agent-desk/config.toml` (or `$XDG_CONFIG_HOME/agent-desk/config.toml`); `AGENT_DESK_CONFIG` points to another file. No file means the defaults. Every key:

```toml
locale = "pt-BR"            # en, pt-BR or es

[devices.pad]
id = "1189:8890"            # vendor:product, lowercase hex
location = 17825792         # only to tell two identical pads apart; it changes with the port
# serial = "..."            # for a device that has one

[devices.display]
id = "1a86:5722"
serial = "USB35INCHIPSV2"

[display]
rotation = 0                # 0, 90, 180 or 270

[display.reserved]          # optional: a corner of the screen to keep empty, as seen at rotation 0
corner = "bottom-right"     # top-left, top-right, bottom-left or bottom-right
width = 60                  # pixels
height = 40

[bindings]                  # what a control acts as; a control left out acts as itself
knob_press = "key3"
key3 = "knob_press"

[views]
enabled = ["approval", "usage"]

[plugins.some-plugin]       # free settings for a plugin: text, numbers, booleans and lists of them, 64 KiB in all
option = "value"
```

- **Strict.** An unknown key anywhere is an error that names the key, and so is a wrong type or value. `[bindings]` must keep every control distinct: two controls that would act as the same input are refused, since both would then mean "allow". An unknown name in `views.enabled` is only a warning (a plugin may have been removed).
- **Trusted file.** The config decides which device is read and what each control means, so it must be a regular file (not a symbolic link), owned by you and not writable by group or others. Anything else is refused with a message. When the tool writes it, it writes atomically with mode `0600`.
- **Reload.** `agent-desk run` checks the file once a second. A valid edit applies at once; an invalid one is reported on stderr and the running settings stay as they were. If the file is invalid when the daemon starts, it runs with the defaults until the file is fixed.
- **What a reload applies today.** The selected pad, the selected screen, `display.rotation`, `[display.reserved]` and `[bindings]`. `locale`, `views.enabled` and `[plugins]` are read and checked but not used yet: the parts that use them come later. `AGENT_DESK_LOCALE` and `AGENT_DESK_WEB_PORT` stay environment-only for now.

## Usage view

With nothing pending, turn the knob (or press the right arrow on the virtual display) to reach the usage view: what your Claude Code sessions consumed today and this week, per project. Key 1 shows today, key 2 the week.

- **What it reads.** Claude Code's local session transcripts (`~/.claude/projects`, or `$CLAUDE_CONFIG_DIR/projects`), read only: nothing is written there and nothing is cached on disk. Only the usage counts, the model, the session id and the working directory of each response are kept; message content is never read into memory. A file or a link planted in that folder cannot make agent-desk read another file: links are never followed.
- **Incremental.** After the first read (the week's files, which can take a while on a large folder), each refresh reads only what was appended. It refreshes once a minute (`usage.refresh_seconds`, 60 to 3600). A restart reads the week again.
- **The measure.** A project's tokens are input plus output, where input counts cache writes (uncached input alone is almost nil). Cache reads are shown apart, in their own cell: they are hundreds of times the rest and would flatten every bar. Streamed lines of one response and the lines a resumed session copies are counted once. Subagents count toward their session.
- **Today and this week** follow your local calendar, daylight saving changes included. The week starts on Monday (`usage.week_start = "sunday"` to change it).
- **Projects** are named after the working directory; a Claude Code worktree (`<repo>/.claude/worktrees/<name>`) counts as its repository, your home folder shows as `~`, and two folders with the same name show as `parent/name`.
- **Cost** is shown only when you give agent-desk your own price table, in US dollars per million tokens, with the same four rates Claude Code's own price override uses. It is an estimate from your rates, not a bill. A model with no row hides the cost of that period instead of showing a partial sum. Prices apply at the next read without a restart:

```toml
[usage.prices."claude-example-1"]   # matches this model id, or a dated id that starts with it and a dash
input = 3.0
output = 15.0
cache_read = 0.3
cache_write = 3.75
```

- **Another source.** `usage.provider` names where the numbers come from: `transcripts` (the default), `none`, or a plugin (`docs/providers.md`). `usage.transcripts_dir` points at another folder, for instance when agent-desk runs as a service that does not inherit `CLAUDE_CONFIG_DIR`.
- **Which views.** `views.enabled` lists the views the knob reaches, in the `[views]` table; `approval` is always kept. It applies when `agent-desk run` starts.
- **Check it.** `python -m agent_desk.providers.transcripts` reads your folder twice and prints counts and timings only (files, bytes, sessions, projects), never a name or a path.

## Quota indicator

Every frame shows how much of your Claude Code allowance is already used: the session window (Claude Code's rolling five hours) and the week (its seven days), as percent used, rounded down. The usage view also says when each window resets. The numbers are the ones Claude Code itself reports; whether they include your use from other clients of the same account (the web app, another machine) is not documented.

- **Who gets them.** A claude.ai Pro, Max or Ultra login in Claude Code. With an API key Claude Code never reports them, and the indicator shows `- / -`.
- **Where they come from.** Claude Code hands its status line command a JSON payload that carries the two windows. `agent-desk statusline` is such a command: it keeps the two numbers and a one-way marker, sends them to the daemon and exits at once. The rest of the payload (session id, folder, model, cost) never leaves it, and it writes no file and no log. No credential, token or account id is read or stored. Why this source and not another: `docs/decisions/0003-quota-from-the-status-line.md`.
- **Set it up** in `~/.claude/settings.json`. If you have no status line, let agent-desk print one (`session 25% · week 87%`):

```json
{
  "statusLine": { "type": "command", "command": "agent-desk statusline" }
}
```

If you already have one, keep it: `--pass` copies the payload through unchanged to your command, and only then reports to the daemon.

```json
{
  "statusLine": { "type": "command", "command": "agent-desk statusline --pass | ~/.claude/my-statusline.sh" }
}
```

- **When it updates.** After each assistant message: the corner changes within about a second and a half. Do not set a `refreshInterval` for this command; a timer tick carries no new number. A re-run without a new response does not make an old number look new.
- **When it goes blank.** A reading older than 15 minutes shows `-` (`quota.stale_seconds`, 60 to 86400), and so does a window once its reset time passes, until the next response. Nothing is kept across a daemon restart: the next message brings the numbers back.
- **Caveats.** A project whose own settings set a `statusLine`, or `disableAllHooks`, reports nothing from its sessions. One account per machine is assumed; two would alternate.
- **Another source.** `quota.provider` is `statusline` (the default), `none`, or a plugin (`docs/providers.md`).

## Views, displays and inputs

The engine talks to three kinds of plugin through small contracts, so a new screen or a new pad never touches the queue.

- **A view** (`agent_desk.views.contract.LiveView`) draws a frame for a given size from a read-only snapshot of the queue (`render`), says what each key does (`bindings`), turns an input into an action (`on_input`), says when it must take the screen (`wants_focus`) and summarises what its frame depends on (`state_key`, so the host draws again only when it changes). A view draws its own binding strip from `bindings`, so the strip and the keys cannot disagree. It never touches the queue: it returns an action (`Decide`, `AlwaysAllow`, `Defer`, `Step` or `Consumed`) and the view host is the only code that turns one into a decision. `AlwaysAllow` names one of the request's suggested rules by position and digest; the host sends its own copy of that suggestion, never anything the view built.
- **A display** (`agent_desk.core.displays.Display`) has a size (already rotated), says whether it takes partial updates, names its reserved box (`reserved`, already rotated, or `None`), and receives `push(image, region)`: the whole frame and the box that changed. The host draws every view beside the reserved box and leaves it as background.
- **An input driver** (`agent_desk.core.inputs.InputDriver`) turns a device into the six generic inputs (`key1`, `key2`, `key3`, `knob_press`, `knob_cw`, `knob_ccw`) and hands them to a sink.

The host draws one frame per display at that display's own size, only when something changed, and sends only the changed box to a display that takes parts. A request that arrives takes the screen and the previous view returns when the queue empties. A view that raises is disabled and replaced by the error frame, and a display that raises is skipped: neither stops the host, and neither answers a request.

A key acts on the request that was **drawn**, not on the one that is current when the key arrives. If the terminal answers that request first, the key is refused as late instead of landing on whatever replaced it. A key only acts on a request a display has actually accepted a frame for: with no display attached, or when every push fails, no key decides anything, and a frame nobody accepted is tried again at the next refresh. After the screen changes (a new request, or new keys on the strip), the keys and the knob press are dropped until the user has been quiet for 0.3 s, and a dropped input restarts that time, so a held key counts once and never answers the request that follows. Knob rotation is never dropped. The reasoning is in `docs/decisions/0002-quiet-after-screen-change.md`. The keys a decision acts on count too: a key decides only when a display accepted a frame of that request with the same keys on its strip, so a key 1 that means CONFIRM never acts while the screen still shows ALLOW.

### Always allow

Claude Code sends suggested permission updates with some requests (for example, an allow rule for `pnpm test:*`). Accepting one writes a permanent rule, so it never takes a single press:

- The knob press pages down through the card. Once the whole card is on screen and the request has a rule that can be offered, the knob hint reads `◀▶ next · ● always`, and the next press opens the confirmation: the rule exactly as Claude Code suggested it, where it would be written, `1 CONFIRM` and `2 BACK`.
- Key 1 then allows the request with that one rule. Key 2 goes back without deciding; key 3, the knob press and turning the knob cancel without deciding. Either way the card starts again from the top. The confirmation closes by itself after 15 s.
- Opening it changes the screen, so the quiet window applies: the confirming key 1 must come at least 0.3 s after the confirmation was on a screen, with nothing in between. A held key or a repeat cannot accept a rule.
- Only a rule Claude Code suggested for that very request can be accepted, and only one that grants what its words say: an `allow` rule, the `acceptEdits` mode, or added working directories, to one of the four known destinations. `deny` and `ask` rules, other modes and unknown types are never offered, and a rule too long for the screen cannot be confirmed. The view, the host, the queue and the hook each check this on their own; the hook compares against the suggestions Claude Code gave that very hook call.
- The page works the same way (Enter is the knob press) and needs the same token.

## Previewing views

`agent-desk preview <view> --out <dir>` renders a view's mock frames to PNG files without any device, daemon or agent. The approval view writes twenty-two frames, eleven situations in both orientations (480×320 landscape and 320×480 portrait):

```
agent-desk preview approval --out frames
```

| Frame | Shows |
|---|---|
| `short` | A one-line shell command with its task description |
| `long` | A 25-line pipeline: wrapping, character breaks for long paths, the "more lines" indicator |
| `edit` | An `Edit` of a file: path pinned on top, removed and added lines |
| `mcp` | An MCP tool call with a 15-key JSON input |
| `offer` | The short command with a suggested rule: the knob hint says the next press offers "always allow" |
| `always-allow` | The two-step confirmation for a suggested permission rule |
| `empty` | No pending requests |
| `quota-none`, `quota-low`, `quota-full` | The short command with the quota indicator showing no data, 0% and 100% |
| `quota-header` | A long session name and task next to the indicator |

The usage view (what the agent sessions consumed) writes fourteen frames, seven situations in both orientations. They are drawn from mock data only: the real view reads your local transcripts in a later issue.

```
agent-desk preview usage --out frames
```

| Frame | Shows |
|---|---|
| `today` | Today's totals (tokens, input, output, cache, sessions) and the projects, no cost because no price is known |
| `today-cost` | The same with a cost cell |
| `week` | This week, seven projects: the top five with a bar relative to the largest, then "+2 more" |
| `week-cost` | The week with a cost cell |
| `empty` | "No sessions yet today" |
| `quota-none`, `quota-full` | The week with no quota data and at the limit |

Numbers, money and times follow the active locale (`AGENT_DESK_LOCALE`, or the system's): `12,345` and `$12.34` in English, `12.345` and `US$ 12,34` in Portuguese, `12.345` and `12,34 US$` in Spanish; from a million up they are compact (`4.2M`, `4,2 mi`, `4,2 M`).

### Quota indicator

Every frame of the approval and usage views, the view-error frame and the banner's frame show how much of the agent's allowance is already used: the session window and the week, as two percentages on a row right above the strip. Where the row has room it reads `session 25% · week 68%`, else `25% / 68%`. The usage view also shows them as two labeled bars under its summary, and its update time moves to the left of that row. The boot and setup frames do not show it, since no data exists yet.

- Each number takes a theme color by how much is used: normal below 60%, warning from 60%, critical from 75%. The number is always printed, so the color is never the only signal.
- No data (the source is unavailable, or it sent anything but a whole number from 0 to 100) shows `-`, muted. A stale or invented number is never shown as current.
- The row is reserved whenever a frame has a quota, data or not, so nothing moves when the numbers come and go. The card above gives up one row for it.
- The previews use mock numbers; the live views get the real ones (see [Quota indicator](#quota-indicator)).

The frames the engine shows outside any view (boot, setup, a view that failed, the missing-pad banner) have their own preview, `system`. It writes twelve frames: boot, setup key prompt, view error and banner in both orientations, and the setup test frame in four (landscape, portrait, and both turned half a revolution, which is how a display mounted upside down shows it):

```
agent-desk preview system --out frames
```

| Frame | Shows |
|---|---|
| `boot` | The product name and version, shown for under a second at start |
| `setup-key` | "Press any key on the pad you want to use", above a drawing of the pad |
| `setup-test-*` | "Is this the screen you want?" in large type, an arrow to the top edge and the orientation name |
| `banner` | The "pad disconnected" bar composed over an approval frame: it covers only the first header row, so the command stays fully visible |
| `view-error` | A view that failed and was disabled: its name, a short error id and the knob hint |

`system` is not a view and is not an entry point, so the host never offers it in the knob navigation.

The page that stands in for the pad, the virtual display, has its own preview, `virtual-display`. It writes a small static site you can open straight from the folder: four pages (connected, the same with the portrait frame, read-only, disconnected), one stylesheet, the two frames and the bundled font:

```
agent-desk preview virtual-display --out page
open page/index.html
```

The page is generated from the theme and the message catalogs, so there is no second copy of a color or a string to keep in sync. It has no script yet (the keyboard shortcuts are shown as hints, and the server issue wires them), the stylesheet is a separate file so the server can send a strict Content-Security-Policy, and everything shown on it is HTML-escaped. It follows `prefers-color-scheme` and `prefers-reduced-motion`, scales the frame without smoothing, and works from 320 px wide. In the read-only page and when the daemon is gone every button is really `disabled`.

After pulling, run `uv sync --reinstall-package agent-desk` if `preview` does not find a view: an editable install records entry points when it is installed.

The frames use mock data. Colors, fonts and spacing come from the theme module, strings from the message catalogs (`AGENT_DESK_LOCALE=pt-BR` or `es` renders the other languages). A command is never shortened: long lines wrap by character and the card says exactly how many lines are hidden. Nothing in a command can hide either: control characters show as `^M`, `^[`, and zero-width, bidi, non-ASCII-space and non-Latin characters (the bundled font has no CJK or emoji glyphs) show as `<U+XXXX>`.

## Credits

- The Turing screen's wire protocol is adapted from [usb-lcd-dashboard](https://github.com/viktorkav/usb-lcd-dashboard) (MIT License, Copyright (c) 2026 ViktorKav). The attribution, the upstream commit and the license notice are in `src/agent_desk/displays/turing/protocol.py`. The GPL-3.0 `turing-smart-screen-python` library was not used: no code, import or bytes from it.
- Rendering uses JetBrains Mono (SIL Open Font License).
