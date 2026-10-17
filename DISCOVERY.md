# agent-desk — Discovery

2026-10-14 · quick mode · **verdict: go-with-conditions, as an open-source (MIT) engine that turns cheap USB macropads and small USB LCDs into a console for AI coding agents; open in architecture, lean in support**

Revised the same day: the first pass recorded "showcase of the owner's setup, no generality". After the open-source occupancy check the owner pivoted to an open, generic engine, shipping only the owner's own devices in v1.

## Idea

An open-source, cross-platform-ready Python engine that turns a generic USB macropad and a generic USB LCD into the physical console for coding-agent sessions, Claude Code first. Agent hooks (a `PermissionRequest` that waits for a key, plus `Notification`, `Stop`, `SessionStart`, `SessionEnd`, `PostToolUse`) feed a local queue. The LCD shows the waiting session and its full command, and the keys answer remotely, without switching windows; the terminal prompt stays live in parallel and whichever answers first wins. Everything on the LCD is a pluggable view, and devices and agents are pluggable drivers. The reference kit is the owner's: a SONiX/CH57x macropad (3 keys plus a knob with a center click) and a 3.5" Turing Smart Screen (320×480, USB serial).

The pain behind it, in the owner's words: being in another terminal and not finding which session is waiting for an approval.

The name keeps "agent" neutral on purpose: Claude Code is the first adapter, not the only one.

## Directions

| # | Direction | Anchor it breaks | Call |
|---|---|---|---|
| D1 | Approval console: queue on the LCD, keys approve | none, it is the base | **keep, backed by the verdict (MVP)** |
| D2 | Knob as a trust dial: rotating changes the selected session's permission mode | "approval is per request" | kill |
| D3 | Pad that learns rules: every decision is logged, the LCD suggests promoting repeated approvals to allow rules | "the product is answering prompts" | keep; decision log in MVP, suggestion view as first post-MVP plugin |
| D4 | Cost beside the approval, budget ceiling on the knob | "usage and approval are separate screens" | kill |
| D5 | Answer questions, not just permissions (`AskUserQuestion`) via knob plus keys | "pending input = permission" | keep, post-MVP plugin; officially supported (see Viability) |
| D6 | Focus guard: hold non-urgent approvals during focus, batch at break | "a waiting agent is always urgent" | kill |
| D7 | Office-style session map: a miniature pixel office of the running agents on the LCD | "the screen is a dashboard" | keep, post-MVP plugin (plugin) |
| D8 | Desk console beyond agents: CI/deploy status, rate-limit reset, media on the knob when the queue is empty | "it is only for agents" | keep; a usage view is in the MVP, the rest are plugins |
| D9 | Open, generic engine: any macropad, any small LCD, any agent, via drivers | "it is a gadget for one desk" | **keep, adopted as the project's shape (pivot)** |

Owner addition during divergence: features of the owner's other tools land on the LCD as views, so the view mechanism is modular from the MVP.

## Scope

- **Problem**: many parallel agent sessions; one stops on a permission prompt in a terminal that is not in focus, and nobody notices for minutes.
- **Target user**: the owner first; developers with a cheap macropad and/or a Turing-type screen in the drawer second. No support promise beyond the drivers that ship.
- **Success**: in a normal week of parallel sessions, every pending approval appears on the LCD within about a second and is answered from the pad without switching windows. No session is discovered stalled after the fact.
- **Minimal cut (v1)**: engine core with the three driver axes and the view host; the CH57x 3-key+knob input driver; the **virtual display as the primary display** (browser/PNG preview; also what tests and people without a screen use); the Turing 3.5" rev A driver shipped as **experimental on macOS** (it renders garbled on the owner's Mac, see the hardware spike); Claude Code agent adapter; approval view (D1); a usage view that reads data every Claude Code user has (local transcripts), not a private service; decision log as JSONL from day 1.
- **Out of scope (v1)**: other macropads, other screens, Codex/Gemini adapters, Windows/Linux builds, rule suggestion view, question answering, office twin, CI/media views, ESP32 or wireless hardware, multi-machine, jumping focus to the session's terminal. Each one is a driver or a view the core must not prevent.
- **Ambition**: public open-source repo (MIT) and showcase; personal daily tool; hardware learning. Not a product.
- **Constraints**: macOS on Apple Silicon first; Windows and Linux are a contract the core keeps, ported when asked; runs locally; hardware already owned; no AI cost.
- **Motivation**: give a function to hardware already on the desk, content for the owner's showcase, read the owner's own data through private plugins, learn HID/serial.
- **Unfair advantage**: daily use with many parallel sessions and the reference hardware in hand. The open, generic cut is vacant (see Market).

### Architecture shape

Three driver axes plus views, all behind small interfaces:

- **Agent adapters** turn an agent's hooks into neutral events and neutral decisions back. Claude Code in v1. Codex CLI has an equivalent `PermissionRequest` with allow/deny; Gemini CLI only has `BeforeTool`, which intercepts every call, so its adapter will have different semantics.
- **Input drivers** turn a device into generic inputs: `key1`, `key2`, `key3`, `knob_press` (`k`), `knob_cw`, `knob_ccw`.
- **Display drivers** take a rendered 320×480 (or device-sized) image and push it, ideally by changed region. Turing rev A and virtual in v1.
- **Views** render a frame and react to generic inputs. Default bindings are `key1 = yes`, `key2 = no`, `key3 = cancel`; each view may rebind. Knob rotation moves between views (or items inside a view that captures it); the knob click selects while navigating and acts as a fourth button when a view needs one. The approval view can preempt any other view.
- **Hook entry point** is a Python command (`agent-desk hook <event>`), not a shell script, so it ports. The transport between hook and daemon is an interface: a 0600 unix socket on macOS/Linux (short path: macOS caps socket paths at 104 bytes), a named pipe or localhost-with-token on Windows.
- **Event schema** is neutral JSON Schema, so tools in other languages can speak it.

### Device configuration

Owner requirement from the spike: devices must be found wherever they are plugged (hub, direct port, adapter), and the selection must be mapped once, not rediscovered by hand.

- **Identity, never path.** Each device is matched by USB identity: VID:PID, plus serial number when the device has one, plus the physical USB location only to tell identical devices apart. The LCD reports serial `USB35INCHIPSV2` (its macOS port name already embeds it); the macropad reports **no serial number**, so two identical pads can only be told apart by location.
- **`agent-desk devices`** lists what is plugged in, grouped by driver, with the identity of each candidate.
- **`agent-desk setup`** walks through selection interactively: "press any key on the pad you want to use", "this test frame is on the screen you want, yes/no", rotation of the screen (it depends on how the screen is mounted), key-binding check. It writes a config file.
- **Config file** in TOML under the user config dir (e.g. `~/.config/agent-desk/config.toml`), holding device identities, rotation, bindings and enabled views; environment variables override for CI and tests. The daemon reads it at start and re-reads it on change.
- **Hot-plug**: a device that disappears or reappears (cable moved to another port) is re-matched by identity without restarting the daemon; while it is missing, the virtual display keeps working.

Private integrations (a self-hosted usage service, an office-style session map, a chat-based approval hub) are plugins outside the core; the public repo never depends on the owner's infrastructure.

## Market

Two occupancy checks on 2026-10-14 (18 + 11 searches). The concept "approve coding-agent prompts from hardware" is occupied on Stream Deck and ESP32; the **open-source, generic macropad + serial LCD engine is vacant**.

| Occupant | What it does | Open? | Generic pad | Serial LCD | Health |
|---|---|---|---|---|---|
| Agent Vitals | Stream Deck plugin: Allow / Always / Deny keys, per-session state keys, usage meters | MIT, but needs a ~US$150 Stream Deck | no | no | alive, v1.8.1 (2026-10-13) |
| claude-macropad (pickypg) | Daemon showing per-session state on QMK RGB keys; Claude Code, Codex, Cursor CLI, Grok; key focuses the session | MIT | QMK only | no (OLED removed) | embryonic, 6 stars |
| Claudeq | ESP32-S3 touch: approve, answer questions, one chip per session, multi-machine | unknown | no | no | recent, no traction |
| claude-desktop-buddy (Anthropic) | ESP32 BLE pet, A approves, B denies | yes | no | no | 2.6k stars, desktop app only |
| m5-paper-buddy, M5Stack Core2 console, LilyGO T-Keyboard firmware | E-ink / ESP32 approval cards | mixed | no | no | hobby |
| Clawdmeter, ClaudeGauge, Claude Usage Stick, claude-usage-streamdeck-plugin | Usage/limits on small screens or Stream Deck | mixed (Clawdmeter has no license) | no | no | Clawdmeter alive (2.3k stars) |
| OpenDeck (nekename) | Stream Deck-style engine, mac/Win/Linux, OpenAction plugins | GPL-3.0 | via plugins only | no | alive, ~2k stars |
| StreamController | Linux deck app with plugin store | GPL-3.0 | no | no | Linux only |
| turing-smart-screen-python | System monitor and library for Turing-type screens | GPL-3.0 | no | yes | alive, ~2.1k stars; no agent use |
| Semaphore, Work Louder controller, kbd-signal | Status lights / vendor-specific pads | mixed | no | no | small |

Being a plugin of an existing engine was considered: OpenDeck is the only candidate, it is GPL, Stream Deck-centric and has no serial-LCD support, so the LCD (half of the product) would still be new code. A thin own engine is the better path.

### SWOT

- **Strengths**: vacant open cut; reference hardware in hand; official hook mechanism verified in a real session; an MIT clone already speaks the display protocol.
- **Weaknesses**: two unverified macOS hardware paths; small screen limits how much of a long command is readable before approving; generic drivers invite support requests.
- **Opportunities**: the US$25 kit many developers already own; multi-agent from the adapter axis; a virtual display lowers the bar for contributors.
- **Threats**: hook semantics changing across agent versions; Anthropic shipping official remote approval for the CLI (channels permission relay is already a research preview).

### Risks

1. Pad keys leaking into the focused app (a "yes" typed into the editor) if the pad stays a plain keyboard. Raw HID needs the macOS Input Monitoring permission (see the hardware spike); still unproven.
2. `ch57x-keyboard-tool` uses libusb, and macOS IOHIDFamily may refuse to release the interface; untested on this model.
3. **Materialized**: the Turing 3.5" renders garbled on the owner's Mac with every code path tried, including the reference library; it worked on Windows with the vendor's software. Full-frame redraws are also slow (about 2 s).
4. **License contamination**: `turing-smart-screen-python` is GPL-3.0; importing it makes agent-desk GPL. The owner's clone (MIT) talks the protocol directly over pyserial, which keeps MIT.
5. Two approvers on the owner's machine (agent-desk and a separate chat-based approval hub) racing on the same prompt.
6. Stale queue: when the prompt is answered in the terminal, the waiting hook is not cancelled (see spike), so the LCD would keep showing a resolved request unless other events clear it.

## Viability

**Technical.** Python, because the domain's libraries are Python; a FastAPI/SQLAlchemy/Celery backend does not fit because there is no web backend, only a local daemon. Versions checked 2026-10-14: Python 3.15.0, Pillow 12.3.0, hidapi 0.15.0, pyserial 3.5, ch57x-keyboard-tool v1.7.0 (2026-01-06; supports VID:PID 1189:8890, layout 3×1 + 1 knob). Tooling: uv, pytest, ruff, `make check`, CI on push and PR. turing-smart-screen-python 3.10.0 is reference reading only (GPL).

**Hook spike, run 2026-10-14 on Claude Code 2.1.299, interactive session driven through a pty, `PermissionRequest` command hook on `Bash`:**

| Case | Result |
|---|---|
| Hook blocks 20 s, no decision | The terminal prompt appears the same second the hook starts; the hook does not hide it. After the hook exits with no output, the prompt stays. |
| Hook blocks 15 s, returns `allow` | The command runs and the terminal prompt resolves itself. |
| Owner answers "1" in the terminal while the hook blocks | The terminal wins immediately. The hook is **not cancelled**: it ran to its end and its late `deny` was ignored. |

**Hardware spike, run 2026-10-15 on a MacBook Air M1 (T8103):**

| Device | Finding |
|---|---|
| LCD identity | `1a86:5722`, vendor "Turing", product "UsbMonitor", serial `USB35INCHIPSV2`, Apple CDC ACM driver, `/dev/cu.usbmodemUSB35INCHIPSV21`. No answer to HELLO, so the reference library classifies it as sub-revision `TURING_3_5`. |
| LCD over USB-C to USB-C | Not even powered: the device's USB-C port lacks what a USB-C host needs to supply power. It only works from a USB-A port (hub or C-to-A adapter) with an A-to-C cable. |
| LCD rendering | Garbled in every attempt: the MIT clone's code, five write strategies (with and without `rtscts`, chunks from 5 KB down to 64 B with pauses), explicit `SET_ORIENTATION` in landscape and portrait, and the reference library's own `simple-program.py` unchanged. Same result through the hub and direct on the Mac, and with no other process holding the device (Chrome, Arc and Spotify had USB user clients open; closing them changed nothing). The video drivers installed (DisplayLink, MCT USB Display) do not bind to it. The owner used the same screen on Windows with the vendor's software. Matches the reference library's open macOS rendering issue. |
| LCD timing (bytes sent, not verified on screen) | Full frame about 1.9 to 2.4 s; a full-width 40 px strip about 155 to 235 ms; the reference library's partial refresh about 0.27 s. |
| Macropad identity | `1189:8890`, **no serial number**, three HID interfaces: keyboard (0), keyboard plus consumer/media (2, likely the knob), mouse (3). |
| Macropad factory map | Media keys on the consumer page: key1 `0xB6` previous track, key2 `0xCD` play/pause (opened Music), key3 `0xB5` next track, knob ccw `0xEA` volume down, cw `0xE9` volume up, press `0xE2` mute. Kept in `factory.yaml` to restore. |
| Macropad raw read | Input Monitoring is required (Python hidapi failed with a bare "open failed" without it; Warp already had it). With IOKit directly: **seize (exclusive) returns `kIOReturnNotPrivileged`**, so blocking keys from other apps needs root, as Karabiner's root daemon does; **shared open works** and delivers every control with timestamps. |
| Macropad remap | `ch57x-keyboard-tool` v1.7.0 (universal macOS binary) validated and uploaded a `rows: 1, columns: 3, knobs: 1` map **without sudo**; the libusb risk did not materialize. First map F13/F14/F15 leaked: **macOS uses F14/F15 for display brightness**. Final map: keys F13, F19, F20; knob ccw F16, cw F17, press F18. Shared read gets all six and nothing reacts on the Mac. |
| Macropad LEDs | The knob press toggles the pad's LEDs in firmware, independent of the map. The tool has an `led` command whose modes are undocumented in `--help`. |

Consequences: the terminal is never blocked, so the hook can use the default 600 s timeout; pad and terminal race and the first answer wins; the daemon must clear queue items from `PostToolUse` / `PermissionDenied` / `Stop` rather than from the hook returning. Registry (`claude-code.md`, 2026-10-09): a hook `allow` also passes an `ask` rule, so the daemon is a real approver and must be guarded as one.

**Docs facts (hooks reference):** `PermissionRequest` returns `hookSpecificOutput.decision` with `behavior: "allow" | "deny"`, optional `updatedPermissions`, `message`, `interrupt`; the `permission_prompt` notification only fires after about six seconds, so `PermissionRequest` is the immediate signal; sandboxed network requests skip `PermissionRequest`. D5 is supported: a `PreToolUse` hook on `AskUserQuestion` returns `allow` with `updatedInput` echoing `questions` plus an `answers` map.

Reusable: `github.com/viktorkav/usb-lcd-dashboard` (MIT): raw Turing protocol over pyserial, Pillow rendering, transitions, retro aesthetic. Keep attribution when code is lifted.

**Personal.** Roughly 5 to 7 sessions to v1 after the hardware spike: driver interfaces and virtual display, Turing driver, CH57x driver, hook bridge and queue, approval view, usage view, public-repo hygiene. Maintenance is low (local, no deploy), exposed to hook changes in each agent.

## Verdict

**go-with-conditions.** Backs D1 inside the D9 shape: an open engine whose first view is the approval console, with D3's data collection from day 1 and D3/D5/D7/D8 as views afterwards. It beats the alternatives because the open generic cut is vacant, the success criterion is delivered by D1 alone, and the driver/view seams turn every other live direction into an addition rather than a rewrite.

Conditions:

1. **Hardware spike before `/specs`**: the LCD part ran on 2026-10-15 and failed on macOS (see Viability), so the virtual display becomes the primary v1 display and the Turing driver ships as experimental on macOS. The pad part ran on 2026-10-16 and passed: remapped once to F13/F19/F20/F16/F17/F18 and read in shared mode, nothing leaks; exclusive capture needs root and is not required.
2. **MIT stays MIT**: no import of GPL display code; the Turing driver builds on the MIT clone's protocol code with attribution.
3. **Security**: daemon reachable only through a user-owned 0600 unix socket in a short path; no network listener in v1; the pad never decides without a key press; "always allow" (writing a permanent rule) needs a two-step confirmation on the LCD; the hook entry point validates its payload.
4. **One approver policy on the owner's machine** with the separate approval hub: decide in `/specs` whether agent-desk forwards to the hub, the hub is a plugin of agent-desk, or each owns different sessions. Two hooks waiting on the same prompt is not allowed to happen by accident.
5. **Core free of private dependencies**: the owner's other tools only through plugins; the public usage view reads local transcripts.
6. **Public-repo rules**: license file, cold-start README, `gitleaks` on history before going public, planning text written for a stranger.

Differentiators to protect: open and MIT; driver seams for cheap hardware; the virtual display; multi-agent adapter axis.

MVP→next triggers: approval view used daily for two weeks → D3 suggestion view; a request or contribution for another device → that driver; Codex in daily use → Codex adapter; an office-style session service exposes its events → office map plugin.

## Visual direction

- **Posture**: retro terminal, inherited from the clone: monospace, dark background, boot-style transitions. Suits a console and keeps shell commands legible.
- **Platform character**: device-sized images rendered with Pillow, pushed by display drivers; the virtual display renders the same frames. Layout priority on the approval view is the full command, readable before approving; long commands scroll with the knob.
- **Non-negotiables**: theme tokens in one module (colors, font, spacing) with no literal color in views; a fixed strip showing the current key bindings above the keys; every on-screen string through message files in `en`, `pt-BR` and `es`; the approval view preempts any other view.
- **Skills**: `prototype` for the approval view layout (variants rendered to PNG through the virtual display before committing); `emil-design-eng` for transitions and detail.

## Open Questions

- Approver policy with the separate approval hub (condition 4); resolved in SPECS: agent-desk is the only hook, the hub is a decision source.
- The Turing LCD on macOS: worth a time-boxed attempt with raw USB through pyusb, bypassing Apple's CDC driver (needs the driver detached), or a USB capture of the Windows vendor software to compare? Until then, test the driver on Linux, where the MIT clone was built.
- Second physical display while the Turing driver is experimental: an old phone or tablet showing the virtual display in a browser is the cheapest candidate.
- Several pending prompts at once: oldest first, or per-session cards the knob moves through?
- `cancel` on the approval view: leave the prompt to the terminal, or deny with `interrupt: true`?
- Public usage view source: parse transcripts directly, or optional integration with existing usage tools?
- OpenTelemetry for a local daemon (console exporter only?) and whether it needs a port block (e.g. a browser-based virtual display).
- Daemon lifecycle: LaunchAgent, or started on demand by the first hook.
- Driver discovery: entry points (`importlib.metadata`) so third-party drivers install as separate packages?

## Handoff

`/specs` can skip problem, target user, success, ambition, stack, architecture shape, input model, hook behavior and visual posture: they are settled above. It should start from the hardware spike result, conditions 2 to 5 and the open questions. Design skills for later phases: `prototype` (approval view variants via the virtual display), `emil-design-eng` (polish).
