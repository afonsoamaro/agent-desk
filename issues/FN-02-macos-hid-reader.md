# [FN-02] macOS input driver: read the CH57x pad in shared mode

## Type
Functional · hardware · **riskiest remaining piece, done early**

## Description
Turn key presses and knob turns on a CH57x macropad (VID `0x1189`, PID `0x8890`, 3 keys + 1 knob) into the engine's generic inputs: `key1`, `key2`, `key3`, `knob_ccw`, `knob_cw`, `knob_press`, each with a timestamp.

Facts established by a hardware spike on macOS (Apple Silicon):
- The pad exposes three HID interfaces: keyboard (0), keyboard + consumer/media (2), mouse (3). It has **no USB serial number**.
- Opening the keyboard interfaces **exclusively** (`kIOHIDOptionsTypeSeizeDevice`) returns `kIOReturnNotPrivileged`: only root may seize a keyboard. **Shared** open (`kIOHIDOptionsTypeNone`) works and delivers every event.
- Shared open requires the **Input Monitoring** permission for the app running the process. Without it, opening fails with no explanation.
- The Python `hidapi` binding opens exclusively on macOS and does not expose the option, so it cannot read the keyboard interfaces. Do not use it here.
- After the remap (FN-09) the pad sends keyboard usages: key1 F13 (`0x68`), key2 F19 (`0x6E`), key3 F20 (`0x6F`), knob ccw F16 (`0x6B`), cw F17 (`0x6C`), press F18 (`0x6D`). With the factory map it sends consumer usages: `0xB6`, `0xCD`, `0xB5`, `0xEA`, `0xE9`, `0xE2`.

## Requirements
- **Decide first, in this issue**: ctypes on IOKit/CoreFoundation inside the Python process, or a small Swift helper binary that streams events as JSON lines to the daemon. Build the smallest version of the chosen one, measure, and record the decision and its reason in `docs/decisions/`. Criteria: no root, works from a LaunchAgent, packaging for users (a Swift helper needs a build step or a shipped binary), testability.
- Shared open only. The driver never tries to seize.
- Detect missing Input Monitoring (`IOHIDCheckAccess(kIOHIDRequestTypeListenEvent)`) and raise a clear error naming the app that needs the permission and where to grant it.
- Map both the remapped keyboard usages and the factory consumer usages to generic inputs, so an un-remapped pad still works (its keys will also reach other apps; the setup flow explains why to remap).
- Report connect / disconnect events, matching the device by VID:PID (+ location when two identical pads exist).
- Debounce duplicates within 30 ms (the spike saw doubled reports).

## Scenarios
- Happy path: the user presses key 2; within 50 ms the engine receives `key2`.
- Edge: pad unplugged mid-session; the driver reports disconnect and resumes on reconnect without restarting.
- Error: no Input Monitoring; `agent-desk run` prints the actionable message and keeps running with the virtual display.

## Acceptance Criteria
- [x] Decision record written, with the alternative and why it lost
- [x] Manual check on real hardware: all six controls arrive as generic inputs with the remapped map (the factory map is covered by unit tests and gets its hardware check in FN-09, accepted by the owner)
- [x] No root, no seize, no `hidapi` on macOS
- [x] Missing permission produces the actionable error (unit-tested by injecting the access check)
- [x] Usage-to-input mapping and debounce covered by unit tests that run on any OS
- [x] macOS-only code is skipped cleanly on non-macOS CI
- [x] `make check` green

## Dependencies
- FN-01

## Checkpoint
sim, after the decision record: the choice shapes packaging and the service installer.

---

# Implementation Plan

## Prerequisites
- FN-01, FN-06 and FN-07 are done: `ViewHost.input(InputEvent)` is the `InputSink`, and the daemon already starts and stops its parts in `Daemon.start`/`stop`.
- The owner's pad plugged in, and Input Monitoring granted to the terminal that runs the manual check (the access check on this machine already reports "granted"). `ch57x-keyboard-tool` is not installed here: the remapped-map check needs it (FN-09 owns the remap), so the factory-map check is the one that gates this issue and the remapped map is covered by unit tests plus a check at FN-09.

## Reusable Code Found
- `src/agent_desk/core/inputs.py`: `GenericInput`, `InputEvent(input, ts)`, `InputSink`, `InputDriver(name, start(sink), stop())`. The driver implements this contract unchanged.
- `src/agent_desk/core/registry.py` and the empty `src/agent_desk/inputs/__init__.py` (entry-point group `agent_desk.inputs`): where the driver registers.
- `src/agent_desk/daemon/server.py` (`Daemon.start`/`stop`, `_start_web`): the pattern for starting an optional part that must never stop the daemon (log a fixed text once, keep running), and the `web_port=0` test seam to copy for a `drivers` seam.
- `src/agent_desk/messages/{en,pt-BR,es}.json`: catalogs for the permission message (keys are dotted, e.g. `open.not_running`).
- `src/agent_desk/displays/virtual/display.py`: the closest existing driver to copy the shape from (small class, thread-safe hand-off into asyncio).
- `tests/web_helpers.py` and `tests/daemon_helpers.py`: fakes and the `RunningDaemon` helper.
- `tests/test_web_page_behavior.py` (`pytestmark = skipif(...)`): the pattern for tests that skip cleanly when a tool is missing.

## Knowledge Registry
- Registry (macOS and verification notes): Acesso Total ao Disco / Input Monitoring only valid after quitting the terminal (Cmd+Q) before testing; teste de ausência sem par (every "no event arrives" test needs a paired "event arrives" test).
- Registry (Python runtime notes): `re.match` with `$` (not used here), and `getlength` is unrelated; nothing else matches. The IOKit-by-ctypes approach is not in the registry, so what the spike validates becomes an entry (see Out of Scope).
- Files to touch and their reading: `inputs/ch57x/iokit.py` reads the registry's macOS notes; `daemon/server.py` reads nothing new.

## Architecture Decisions
- **ctypes on IOKit, in process, wins the decision unless the spike (step 1) disproves it.** A probe on this machine already ran: `IOHIDCheckAccess` and `IOHIDManagerCreate` answer through ctypes from the project's Python 3.14. Reasons: no build step or shipped binary for a stranger who clones the repo, works unchanged from a LaunchAgent (FN-15) because it is the daemon itself that holds the permission, testable through an injected backend. The Swift helper loses on packaging (a toolchain or a signed binary per architecture) and on the permission: the helper, not the daemon, would need Input Monitoring, and a LaunchAgent would have to launch it. The decision record states both and the measured numbers.
- **One module per concern, only one imports IOKit.** `usages.py` (pure: usage table and debounce), `iokit.py` (ctypes bindings, imported only on darwin), `driver.py` (the `InputDriver`, takes a `HidBackend` Protocol so tests inject a fake). Everything except `iokit.py` runs on any OS, which is what the "runs on any OS" and "skipped cleanly on non-macOS" criteria ask for.
- **Threading**: IOKit callbacks need a CFRunLoop. The driver runs one daemon thread with its own run loop, schedules the HID manager on it, and hands each event to the asyncio loop with `loop.call_soon_threadsafe(sink.input, event)`. `stop()` calls `CFRunLoopStop` and joins the thread; calling it twice is safe.
- **Matching** by VID `0x1189` and PID `0x8890` through `IOHIDManagerSetDeviceMatching`; the three interfaces of the pad all deliver, so the driver registers every matched device. A second identical pad is distinguished by the location id, stored with each device, never used to match (FN-08 owns identity in config).
- **Usage mapping** (page, usage): keyboard page `0x07` keys `0x68` F13 key1, `0x6E` F19 key2, `0x6F` F20 key3, `0x6B` F16 knob_ccw, `0x6C` F17 knob_cw, `0x6D` F18 knob_press; consumer page `0x0C` factory usages `0xB6`, `0xCD`, `0xB5`, `0xEA`, `0xE9`, `0xE2`. **Which consumer usage is which control is read from the issue's order (key1, key2, key3, ccw, cw, press) and must be confirmed on the hardware in step 3; if the order differs, the table is fixed there and the test is updated.** Only the value 1 (press) of a key counts; releases and the keyboard array's zero entries are ignored.
- **Debounce**: an identical input repeated within 30 ms is dropped, using the report's own timestamp converted to seconds on a monotonic clock, not wall time.
- **Missing permission**: `IOHIDCheckAccess(kIOHIDRequestTypeListenEvent)` runs before opening; denied or unknown raises `InputPermissionError` whose message names the app to authorize (the process's parent terminal or the python binary, from `sys.executable`) and the path System Settings > Privacy & Security > Input Monitoring. The text lives in the three catalogs. The check is a callable argument so a test injects "denied".
- **Daemon**: `Daemon(..., drivers=None)`: `None` means "the default set for this OS" (the CH57x driver on darwin, nothing elsewhere), a tuple means exactly that (tests pass `()`). A driver that raises on `start` is logged once with fixed text and skipped; the daemon, the hook socket and the virtual display keep running. Connect and disconnect are logged as fixed text ("input device connected"/"input device disconnected", no ids).

## Files to Create
| File | Purpose |
|------|---------|
| `docs/decisions/0001-macos-hid-via-ctypes.md` | The decision record: options, measurements, why ctypes won. |
| `src/agent_desk/inputs/ch57x/__init__.py` | Exports `Ch57xDriver`, `InputPermissionError`. |
| `src/agent_desk/inputs/ch57x/usages.py` | Pure usage table, `to_input(page, usage, value)`, `Debouncer`. |
| `src/agent_desk/inputs/ch57x/iokit.py` | ctypes bindings: manager, matching, input-value callback, run loop, access check, device removal/arrival callbacks. darwin only. |
| `src/agent_desk/inputs/ch57x/driver.py` | `Ch57xDriver`, `HidBackend` Protocol, `InputPermissionError`. |
| `src/agent_desk/inputs/ch57x/__main__.py` | `python -m agent_desk.inputs.ch57x`: prints each generic input with its timestamp until Ctrl+C. The tool for the manual hardware check and for the latency measure. |
| `tests/test_ch57x_usages.py` | Mapping and debounce, any OS. |
| `tests/test_ch57x_driver.py` | Driver with a fake backend, any OS. |
| `tests/test_ch57x_iokit.py` | macOS-only smoke test (skipped elsewhere). |

### usages.py
- Copy the style of `core/inputs.py` (frozen dataclasses, `Literal`). `to_input(page: int, usage: int, value: int) -> GenericInput | None`: `None` for a release (`value == 0`), an unknown page or usage.
- `Debouncer(window: float = 0.030)` with `accept(input: GenericInput, ts: float) -> bool`, remembering the last accepted timestamp per input. Pure and clock-free (the caller passes `ts`).

### iokit.py
- Load `IOKit` and `CoreFoundation` with `ctypes.util.find_library`, declare `argtypes`/`restype` for every call used (a missing one truncates pointers on arm64), keep every `CFUNCTYPE` callback referenced for the life of the manager.
- Functions: `check_listen_access() -> Access` (enum granted/denied/unknown), `HidManager` with `start(on_value, on_attach, on_detach)`, `stop()`. Open with `kIOHIDOptionsTypeNone` (0) only: the constant for seize must not appear in the file, and a test greps for it.
- The value callback extracts `IOHIDValueGetIntegerValue`, `IOHIDElementGetUsagePage`/`GetUsage`, `IOHIDValueGetTimeStamp` (mach time, converted with `mach_timebase_info` to seconds).

### driver.py
- `Ch57xDriver(*, backend: HidBackend | None = None, check_access: Callable[[], Access] | None = None, clock: ...)`; `name = "ch57x"`. `start(sink)` checks access, starts the backend, wires value events through `to_input` and the debouncer into `sink.input` on the asyncio loop captured at `start`. `stop()` idempotent.
- Pattern to copy: `src/agent_desk/displays/virtual/display.py` for the class shape and the thread-safe hand-off.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/daemon/server.py` | `drivers` argument, start each driver after `_start_web`, stop them first in `stop()`, fixed-text logs. |
| `src/agent_desk/messages/{en,pt-BR,es}.json` | `input.permissionMissing` (with `{app}`), `input.connected`, `input.disconnected`. |
| `pyproject.toml` | Entry point `ch57x = "agent_desk.inputs.ch57x:Ch57xDriver"` under `[project.entry-points."agent_desk.inputs"]`. |
| `tests/daemon_helpers.py`, `tests/test_daemon_host.py` | Pass `drivers=()` so no test touches real hardware. |
| `README.md` | A short "Input: the CH57x pad" section: Input Monitoring, what happens without it, the debug command. |
| `issues/_index.md`, this file | `planned`, then `done` and delivery notes at the end. |

### server.py
- Mirror `_start_web`: `async def _start_inputs(self)` that loops the drivers; `except InputPermissionError` logs `input driver unavailable: permission` once and prints the localized actionable message to stderr (the user is at a terminal running `agent-desk run`); `except Exception` logs `input driver failed to start`. Never raises. No device id, usage or key name in a log line (the existing rule: fixed text only).

## Data Requirements
- None. No config yet (FN-08), no new files on disk.

## Testing Strategy
- `test_ch57x_usages.py`: every row of both tables maps to the expected input; releases, unknown usages, wrong pages return `None`; debounce drops a repeat at 29 ms, keeps one at 31 ms, and keeps two different inputs at the same instant; the doubled-report case from the spike.
- `test_ch57x_driver.py` with a fake backend: key event reaches the sink within the same loop iteration; start with access denied raises `InputPermissionError` and the message names the app and the Settings path (checked in all three locales); unplug then replug keeps delivering without restart; `stop()` twice is safe; nothing arrives after `stop()` (paired with a test that it arrived before); events from a non-asyncio thread are delivered on the loop thread.
- `test_ch57x_iokit.py` (`skipif(sys.platform != "darwin")`): the module loads, `check_listen_access()` returns an `Access`, a manager starts and stops with no device present, the source file contains no seize option. No assertion depends on the pad being plugged in.
- Daemon test: a driver whose `start` raises `InputPermissionError` leaves `Daemon.start()` successful, the hook round trip working and the log text fixed; a fake driver's inputs reach the host (key1 decides an allow, the same door as the page).
- Mutation pass (throwaway runner in the scratchpad, as in FN-07): remove the debounce, the release filter, the access check, the idempotent stop, the loop hand-off; each must break a test.

## Implementation Order
1. **Spike, riskiest first**: `iokit.py` plus `__main__.py` only, on the real pad with the factory map. Confirm all six controls arrive, which consumer usage is which control, the latency from press to print, and that nothing needs root. Stop here if the pad does not deliver and report.
2. Write `docs/decisions/0001-macos-hid-via-ctypes.md` with the numbers and the Swift alternative. **Checkpoint (see below).**
3. `usages.py` and its tests (fix the consumer table from step 1).
4. `driver.py` with the `HidBackend` Protocol, the fake backend and the driver tests.
5. Messages, `Daemon` wiring, entry point, daemon tests.
6. Manual check on the pad: factory map (gates the issue) and, if `ch57x-keyboard-tool` is installed, the remapped map; a denied permission (revoke for the terminal or run from an app without it) shows the actionable message and the daemon keeps serving the page.
7. Mutation pass, README, `make check` once, delivery notes.

## Security Considerations
- The driver only reads and only through a shared open; it never seizes and never sends a report to the device. A test greps the source for the seize constant.
- Every `GenericInput` it emits reaches `ViewHost.input`, which already acts only on a request a display accepted a frame for (FN-06). A pad key therefore cannot decide a request nobody has seen, and a pad that is unplugged decides nothing.
- Logs and the error message never include the device serial, location id or a key name. The permission message names the app, not the user or a path under the home directory.
- An un-remapped pad types into the focused app as well; the driver cannot prevent it. The README says so and points at `agent-desk remap` (FN-09).

## Pattern to Copy
- `src/agent_desk/displays/virtual/display.py`: class shape, thread-safe hand-off, `start`/`stop` lifecycle.
- `tests/test_web_integration.py`: how a test drives a real `Daemon` with `web_port=0`; copy it for the daemon test with `drivers=(fake,)`.

## Verification
- Command: `check` (lint, `mypy --strict`, pytest, `uv build`): green, and the new tests listed above included; on this macOS machine `uv run pytest tests/test_ch57x_iokit.py -q` runs rather than skips.
- Manual check: with the pad plugged in, `uv run python -m agent_desk.inputs.ch57x`, press the three keys, turn the knob both ways and press it: six lines `key1 key2 key3 knob_ccw knob_cw knob_press` with timestamps, press-to-line under 50 ms, no `sudo`. Then `agent-desk run` + `agent-desk open`, a hook request, and key 1 on the pad answers it.

## Out of Scope
- Device identity, the config file, `devices` and `setup` (FN-08, FN-10); `remap` and `ch57x-keyboard-tool` (FN-09); the service installer (FN-15); LED control; any other pad; Linux or Windows drivers.
- Do not use `hidapi`, do not seize, do not add a Swift target.
- Do not register registry entries by hand: the finding that ctypes on IOKit works from the daemon, with the measured numbers, becomes a registry entry for macOS at delivery (it asks the owner first).

## Checkpoint
- `Checkpoint: sim` after step 2: the decision record shapes packaging and the service installer. Stop, run `check`, and ask the owner before step 3.


---

# Delivery notes

- **Decision: ctypes on IOKit inside the daemon**, recorded with the numbers and the Swift alternative in `docs/decisions/0001-macos-hid-via-ctypes.md`. The owner approved it at the checkpoint.
- **Order changed from the plan.** The pad was not visible to the Mac for a while (cable), so the parts that need no hardware were built first and the spike and the decision followed. The checkpoint still came before anything depended on the decision (the README, the service installer).
- **Measured on the real pad:** all six controls arrive in a shared open without root, 0.2 to 2.2 ms from the device timestamp to delivery, and each key press is doubled about 16 ms apart, which the 30 ms debounce collapses without touching knob ticks (at least 55 ms apart). An end-to-end run with a real daemon, a real `agent-desk hook` process and an attached page tab answered a request with key 1 as `allow` and another with key 2 as `deny`.
- **The factory map was not checked on the hardware.** The pad was already remapped and the remap tool is not installed, so the order of the six consumer usages is the one in this issue and unconfirmed. The owner accepted covering it by unit tests now and confirming it in FN-09.
- **The driver is wired in the CLI, not as the Daemon's default**, so no test can reach real hardware by building a `Daemon`. Every test passes `drivers=()` or a fake. The plan said `None` means the default set; the CLI does that instead.
- **A driver that cannot start never stops the daemon**: a missing permission logs a fixed text and prints the localized message naming the app to stderr; any other failure logs a fixed text and the next driver still starts.
- **Mutation pass**: 22 of 22 mutants in the usages, the driver and the daemon wiring are caught (two survived at first, a test that let a thread swallow its exception and a restart that kept the old debounce; both fixed). `iokit.py` is covered by a macOS-only smoke test and a source check that the seize option never appears.
- **`create_driver` is the entry point** under `agent_desk.inputs`, not the class: building the driver needs the backend and the access check, so a factory is what a plugin loader can call.
- **Found, not fixed here:** a held key repeats every 80 to 100 ms and the driver passes the repeats on. Whether a repeat right after a decision can answer the next queued request is tracked in FN-17.
