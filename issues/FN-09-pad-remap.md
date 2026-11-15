# [FN-09] `agent-desk remap`: program the pad so keys never reach other apps

## Type
Functional · hardware

## Description
Out of the box the pad sends media keys (previous, play/pause, next, volume, mute), so every press also controls the Mac. Since macOS only lets root capture a keyboard exclusively, the fix is to program the pad once to keys no app uses, and read them in shared mode.

## Requirements
- Use the external `ch57x-keyboard-tool` (MIT, user-installed; detect it on `PATH`, print install instructions if missing). Spike: v1.7.0 uploads on macOS without sudo.
- Ship two maps in the package:
  - `agent-desk`: keys F13, F19, F20; knob ccw F16, cw F17, press F18. **F14 and F15 are excluded: macOS uses them for display brightness.**
  - `factory`: prev, play, next; knob volumedown, mute, volumeup.
- `agent-desk remap` validates the map with the tool, shows what will be written, asks for confirmation, uploads. `--factory` restores the factory map. `--dry-run` only validates.
- After upload, verify with the input driver: ask the user to press each control and confirm all six arrive.
- Note in the output that the knob press toggles the pad's LEDs in firmware, independent of the map.

## Acceptance Criteria
- [ ] Both maps validate with `ch57x-keyboard-tool validate` (test skipped when the tool is absent)
- [ ] Remap never runs without confirmation; `--dry-run` never writes (tests with a fake tool)
- [ ] Missing tool gives install instructions
- [ ] Manual check on real hardware: after `remap`, no control changes media, volume or brightness on the Mac, and all six inputs arrive (the F keys still reach the focused app as key events; blocking them is FN-20, see "Spike result")
- [ ] `make check` green

## Dependencies
- FN-02

---

# Implementation Plan

## Prerequisites
- FN-02 is `done` and **FN-08 is `done`**. This plan needs FN-08's device-aware `HidBackend` (`on_attach(DeviceInfo)`, `on_detach(device_id)`, `on_value(device_id, page, usage, value, ts)`), `HidBackend.enumerate()` and `Identity`/`DeviceInfo` in `core/devices.py`: the remap must count the pads before writing and the verification must know which device spoke. The issue lists only FN-02; the index should list FN-08 too (the planner reports it, this plan does not edit the index). Work on a new branch `feat/FN-09-pad-remap` from `main`.
- **The owner installs `ch57x-keyboard-tool`** before step 1. The executor never installs it. Facts checked while planning (read only, from the project's source at tag `v1.7.0` and its registry pages): the latest GitHub release with a universal macOS binary is `v1.7.0` (2026-01-06); the crate registry also has `1.8.0` (2026-08-03) with no GitHub release and no changelog entry. The install message recommends the `v1.7.0` binary, the version the spike validated.
- **The pad plugged in**, and Input Monitoring granted to the terminal that runs steps 1 and 9. The pad is currently remapped to the agent-desk map.
- This issue writes to hardware and changes what the pad types into every app, so it is **security-adjacent**: no test touches the real tool or the real pad, step 1 stops before each upload and asks the owner, and the plan has a checkpoint after the contract that FN-10 consumes.

## Reusable Code Found
- `src/agent_desk/inputs/ch57x/usages.py`: `KEYBOARD_PAGE`, `CONSUMER_PAGE`, `to_input(page, usage, value)` and `Debouncer`. The two maps here must agree with its `_USAGES` table; a test checks it.
- `src/agent_desk/inputs/ch57x/iokit.py`: `IOKitBackend` (after FN-08: device-aware callbacks and `enumerate()`), `check_listen_access()`, `VENDOR_ID`, `PRODUCT_ID`. The short-lived listener in this issue is a thin consumer of that backend, never a second IOKit path.
- `src/agent_desk/inputs/ch57x/driver.py`: `Access`, `InputPermissionError`, `permission_app(env)`; the access check and its message are reused as is.
- `src/agent_desk/inputs/ch57x/__main__.py`: `python -m agent_desk.inputs.ch57x --raw` prints every HID value; step 1 uses it to read what the pad sends after each upload.
- `src/agent_desk/daemon/transport.py::bind_unix_socket`: already probes whether a live daemon listens on the socket (connect succeeds, refused, missing). The same probe becomes a public `is_running(path)` here.
- `src/agent_desk/paths.py::socket_path(env)`: where the daemon listens.
- `src/agent_desk/views/text.py`: `_escape` and `_HIDDEN_CATEGORIES` decide what is invisible; a font-free variant for the terminal is added next to them.
- `src/agent_desk/cli.py`: `remap` already has `--factory`; the `handlers` table; `tests/test_cli.py` has `["remap", "--factory"]` in the stub parametrization, which must come out.
- `src/agent_desk/i18n.py`, the three catalogs and `tests/test_i18n.py` (identical keys and placeholders). `cli.cmd.remap.help` and `cli.arg.factory` exist.
- `tests/test_ch57x_driver.py::FakeBackend`: the fake IOKit; FN-08 adapts it to the new callbacks. This issue is its second user, so it moves to `tests/ch57x_helpers.py` (if FN-08 already moved it, import it from there).

## Knowledge Registry
- Registry (macOS notes), entry on HID keyboards: seize needs root, shared open plus a remap to F13 and F16 to F20 is the way, **F14 and F15 change the display brightness on macOS**, and `ch57x-keyboard-tool` v1.7.0 writes the map without sudo. Same file, entry on IOKit by ctypes: check `IOHIDCheckAccess` before opening, the firmware doubles a press about 16 ms apart (the 30 ms debounce), and a pad read from a sandboxed shell is invisible (run the hardware steps from a real terminal).
- Registry (verification notes): an absence test needs a pair (every "nothing uploaded" test has a twin where the same fake is uploaded to).
- Registry (Python runtime notes): `fullmatch` for every token validator (the YAML tokens, the version string), with a `"\n"` case; `sys.platform` changes what mypy checks, so no `type: ignore` in platform code and `mypy --platform linux` before delivery.
- Facts from the tool's source at `v1.7.0`, read while planning (not in the registry; a candidate entry once step 1 confirms them on the pad):
  - `validate [path]` and `upload [path]` read the YAML from the path or, without one, from stdin. `validate` never touches USB; on success it prints a line and exits 0. Errors go through `anyhow` and exit non-zero.
  - The device options are top-level, before the subcommand: `--vendor-id` (default `4489`, which is `0x1189`), `--product-id` (no default: **without it the tool accepts every product id it knows**, `0x8840`, `0x8842`, `0x8850`, `0x8890`), `--address bus:addr`. With several matching devices and no `--address` it refuses ("Several compatible devices are found").
  - The YAML has five required keys: `orientation` (`normal`, `upsidedown`, `clockwise`, `counterclockwise`), `rows`, `columns`, `knobs`, `layers`; each layer has `buttons` (a list of rows, each a list of key names) and `knobs` (a list of `{ccw, press, cw}`). Key names are case-insensitive, lowercase in the docs: `f13` to `f24`; media `prev` (or `previous`), `play`, `next`, `mute`, `volumeup`, `volumedown`. A 1-row board with 1 knob accepts modifiers on the first key of a sequence only (irrelevant here: no modifiers).
  - `upload` builds the whole payload in memory first (so a bad map sends nothing), then sends a 64-byte zero packet and the payload in 64-byte chunks with a 100 ms timeout each. For the `0x8890` each binding is its own start and finish message. **A failure in the middle leaves the first bindings new and the rest old**; nothing on the device can be read back.

## Architecture Decisions
- **The maps are code, the YAML is generated, and the YAML files are shipped too.** `inputs/ch57x/maps.py` defines `PadMap(name, keys: tuple[str, str, str], knob_ccw, knob_press, knob_cw, page)` for `AGENT_DESK` (`f13`, `f19`, `f20`, `f16`, `f18`, `f17`, keyboard page) and `FACTORY` (`prev`, `play`, `next`, `volumedown`, `mute`, `volumeup`, consumer page). `render_yaml(map) -> str` writes the tool's layout from a fixed template: `orientation: normal`, `rows: 1`, `columns: 3`, `knobs: 1`, one layer, buttons `[[k1, k2, k3]]` left to right, knob `{ccw, press, cw}`. Every token is checked with `fullmatch(r"[a-z0-9]{1,16}")` before it is written, so a map can never inject YAML. No YAML library: the output is a template and the tool is the parser. The two rendered files are shipped as package data in `inputs/ch57x/keymaps/agent-desk.yaml` and `keymaps/factory.yaml` (a user can feed them to the tool by hand), and a test asserts each file equals `render_yaml` byte for byte. The folder is `keymaps/`, not `maps/`, so it never shadows `maps.py`.
- **Only one layer is written** `[assumed]`: the spike wrote one layer and the pad behaved; other layers, if the firmware has them, are left as they are and are out of scope.
- **Each map knows what the driver should then hear.** `PadMap.expected() -> tuple[tuple[GenericInput, int, int], ...]` gives, in the order key1, key2, key3, knob_ccw, knob_cw, knob_press, the `(page, usage)` the pad sends with that map. A test asserts `to_input(page, usage, 1)` returns the same control for every row of both maps, so `maps.py` and `usages.py` cannot drift. `kind_of(page, usage) -> MapKind` (`"agent-desk"`, `"factory"`, `"unknown"`) classifies one press; FN-10 uses it to decide whether to offer the remap.
- **The tool wrapper is small and fixed.** `inputs/ch57x/tool.py`: `find_tool(env) -> Path | None` is `shutil.which("ch57x-keyboard-tool", path=env["PATH"])`; `Tool(path, run)` where `run` is an injected `Runner` (`subprocess.run` in production, a fake in tests) with `version()`, `validate(yaml)`, `upload(yaml)`, each returning `ToolResult(ok, timed_out, output)`. The argv is a constant list: validate is `[path, "validate"]`, upload is `[path, "--vendor-id", "4489", "--product-id", "34960", "upload"]`, decimal so no hex parsing is assumed, and the YAML goes on stdin, so no temporary file and no user text ever reaches the argv. **The product id is always pinned**: without it the tool would program any CH57x model it finds, including a different board plugged in next to the pad. Timeouts: 10 s for `version` and `validate`, 30 s for `upload` `[assumed]`, a measured upload in step 1 should be under a second. The tool runs with `start_new_session=True`, so a Ctrl+C in the terminal does not reach it mid-upload; the flow keeps waiting for it (printing "upload in progress, wait") and only then handles the interrupt.
- **The tool must be safe to run**: the resolved executable and its parent directory are owned by the user or root and not writable by group or others, else `remap` refuses with a message. A replaced binary could program the pad with macros that type commands into the focused terminal. the check is `check_not_replaceable(path, *, uid=None)` from the shared `src/agent_desk/executable.py` (create it here with FN-15's API if FN-11 and FN-15 have not yet; `uid` is optional so a test can pass another one); FN-11 plans the same check for its own executable, so if FN-11 has landed first with its own function, move that function into the shared `executable.py` in a separate refactor commit and import it from both.
- **The version is shown, not enforced** `[assumed]`: `version()` runs `[path, "--version"]`; when it exits 0 and prints a `1.7.x` version nothing is said, any other version prints a warning naming the tested one and the flow continues (validate still guards the map). Step 1 confirms whether `--version` exists at all (it comes from a flattened argument struct in the source, which does not settle it); if it does not, `version()` returns `None` and no warning is printed.
- **One contract for the CLI and for setup.** `src/agent_desk/remap.py` exposes:
  ```python
  def remap_pad(
      target: MapName,  # "agent-desk" or "factory"
      console: Console,
      deps: RemapDeps,
      loc: str,
      *,
      dry_run: bool = False,
  ) -> RemapOutcome: ...
  ```
  `RemapDeps` is a frozen dataclass of injectables: `tool: Tool | None` (`None` when not found), `tool_unsafe: bool`, `pads: Callable[[], list[DeviceInfo]]` (FN-08's `enumerate`), `listener: Callable[[], PadListener]`, `access: Callable[[], Access]`, `daemon_running: Callable[[], bool]`, `env`. `default_deps(env) -> RemapDeps` builds the real ones (IOKit on darwin; on another OS `pads` returns `[]`). `RemapOutcome` is a `StrEnum`: `verified`, `written_unverified`, `leaks`, `dry_run_ok`, `declined`, `tool_missing`, `tool_unsafe`, `invalid`, `upload_failed`, `no_pad`, `several_pads`, `daemon_running`, `no_permission`, `no_terminal`. `exit_code(outcome)` is 0 for `verified` and `dry_run_ok`, 1 for everything else (including `declined`, so a script can tell "nothing was written" `[assumed]`).
  **Setup (FN-10) calls `remap_pad("agent-desk", console, deps, loc)` after it has selected the pad and before the display steps, with its own listener stopped** (the caller holds no `PadListener` open during the call; `remap_pad` opens and closes its own). The function prints its own explanation and asks its own confirmation, so setup never double-asks; setup only prints why it is offering. It never raises for an expected failure: every one is an outcome with a message already printed.
- **The order inside `remap_pad`**, each refusal printing one localized message and returning before anything is written:
  1. `daemon_running()`: refuse. During verification the user presses every control, and a running daemon would read them too, so key 1 could allow a request that is on a display. The message says to stop `agent-desk run` (or the service, FN-15) and run again.
  2. Tool found, else the install instructions (`tool_missing`); safe, else `tool_unsafe`.
  3. `render_yaml(map)`, then `tool.validate(yaml)`: non-zero is `invalid`, with the tool's output shown escaped and capped. `--dry-run` stops here with `dry_run_ok` after printing what would be written; it needs no pad and no permission.
  4. `access()` is granted, else the existing `input.permissionMissing` message and `no_permission`: a write that cannot be verified is how a half-written pad goes unnoticed.
  5. `pads()`: none is `no_pad`, more than one `1189:8890` is `several_pads` ("unplug the others and run again"). The tool cannot be pointed at one of several pads by identity (its `--address` is a USB bus address, not FN-08's identity), and guessing would program the wrong one.
  6. Show the table of what will be written (control, key name, and for the factory map "media"), the note that the pad's current map cannot be read back so `--factory` restores the factory media map and not a custom one, and for `--factory` the warning that its keys control media on the Mac again. Then `console.confirm(...)`, default No. No terminal is `no_terminal` (there is no `--yes`: a hardware write always has a person in front of it, and the verification needs that person anyway). Anything but yes is `declined`.
  7. `tool.upload(yaml)`. A failure or timeout is `upload_failed`: the message says the pad may hold a mix of the old and new map, and offers one retry of the same upload (a full upload rewrites every binding, so a retry is the repair); a second failure prints the manual command with the shipped YAML file. Nothing else is tried automatically.
  8. Print the LED note (the knob press toggles the LEDs in firmware, whatever the map).
  9. Verify (below). All six match is `verified`; for the agent-desk map, then ask "did anything happen on the Mac (media, volume, brightness)?", default No, and a yes is `leaks` with a message pointing at the keys F14 and F15 and this issue's map. A timeout or Ctrl+C is `written_unverified`.
- **Verification is a pure sequence over a listener**: `verify_controls(listener, console, expected, loc, timeout=20.0) -> VerifyResult` `[assumed timeout]`. For each control in order it prints "press <control>" and waits for a press from the selected pad. A press whose `(page, usage)` matches is confirmed; a repeat of a control already confirmed is ignored (a held key repeats every 80 to 100 ms, FN-17); any other press ends the check with `mismatch(expected, got_control, got_kind)`. A press on the other page means the upload did not take or was partial, and the message says so and suggests running `remap` again. The listener is opened after the upload and waits up to 3 s for the pad to attach before the first prompt `[assumed]`, in case the pad re-enumerates after a write; step 1 measures whether it does. `verify_controls` is public because FN-10 reuses it for its bindings check.
- **The short-lived listener** `inputs/ch57x/listen.py`: `PadListener(backend)` is a context manager that starts the backend, keeps the attached `DeviceInfo`s by `device_id`, applies the same `Debouncer`, and puts `Press(device: DeviceInfo, page, usage, input: GenericInput | None, kind: MapKind, ts)` on a thread-safe `queue.Queue` for every value with `value == 1` (also for a usage `to_input` does not know, so a pad with a custom map is still detected). `next_press(timeout) -> Press | None`, `devices() -> list[DeviceInfo]`, `stop()` idempotent. It does not need an asyncio loop. FN-10 uses it for "press any key".
- **`Console`** in `src/agent_desk/console.py`: a Protocol with `say(text)` and `confirm(prompt, *, default: bool) -> bool`, plus `interactive: bool`. `TerminalConsole(stdin, stdout, loc)` reads a line; the accepted answers come from the catalog (`console.yes`: `y,yes` / `s,sim` / `s,sí,si`; `console.no` likewise), compared after `strip().casefold()`, and the English `y`/`n` are always accepted too. End of input is the default. **Before every prompt it discards pending input** (`termios.tcflush(fd, termios.TCIFLUSH)` when stdin is a tty) and it removes escape sequences and control characters from the answer: the pad is a keyboard, so while the user presses F13 to F20 during the verification the focused terminal may receive escape sequences, and a stale `^[[25~` must never become part of the answer to the leak question. Step 1 records what the terminal actually receives. FN-10 extends this Protocol; it does not define a second one.
- **Daemon probe**: `transport.is_running(path) -> bool` reuses the probe that `bind_unix_socket` already does (connect: live; refused or missing: not running; anything else counts as running, the safe answer). `bind_unix_socket` calls the shared probe, a refactor with no behavior change, covered by the existing transport tests.
- **Untrusted text**: the tool's stdout and stderr are shown to the user through the shared font-free `safe_text.visible(text, limit=2000)` (`src/agent_desk/safe_text.py`, created here if no other issue has yet; FN-11, FN-15 and FN-16 use the same helper) (control, invisible and bidi characters made visible, at most 20 lines), and never logged. Log lines are fixed texts only: `pad remap uploaded`, `pad remap upload failed`, `pad remap verified`, `pad remap not verified`.
- **No change to the driver or the daemon.** FN-02's driver already maps both pages; after a remap the daemon reads the new keys with no restart. FN-08's identity is unchanged by a remap (VID:PID and location stay the same), so a configured pad stays selected.

## Files to Create
| File | Purpose |
|------|---------|
| `src/agent_desk/inputs/ch57x/maps.py` | `PadMap`, `AGENT_DESK`, `FACTORY`, `MapName`, `MapKind`, `render_yaml`, `expected`, `kind_of`, `by_name` |
| `src/agent_desk/inputs/ch57x/keymaps/agent-desk.yaml` | The agent-desk map as the tool reads it (generated, committed, shipped) |
| `src/agent_desk/inputs/ch57x/keymaps/factory.yaml` | The factory media map (generated, committed, shipped) |
| `src/agent_desk/inputs/ch57x/tool.py` | `find_tool`, `Tool`, `ToolResult`, `Runner`, the fixed argv and timeouts |
| `src/agent_desk/inputs/ch57x/listen.py` | `PadListener`, `Press` |
| `src/agent_desk/executable.py` | `check_not_replaceable(path, *, uid=None)` raising `UnsafeExecutable(reason)` (shared with FN-11 and FN-15; create only if absent, with exactly this name and signature) |
| `src/agent_desk/console.py` | `Console` Protocol, `TerminalConsole`, the yes/no parsing |
| `src/agent_desk/remap.py` | `remap_pad`, `RemapDeps`, `default_deps`, `RemapOutcome`, `exit_code`, `verify_controls`, `VerifyResult` |
| `tests/ch57x_helpers.py` | `FakeHidBackend` with `attach(info)`, `detach(id)`, `press(device_id, page, usage)` from a thread (moved from `test_ch57x_driver.py` unless FN-08 already did) |
| `tests/console_helpers.py` | `ScriptedConsole(answers, backend=None)`: records every line said, answers prompts from a list; an item `PadPress(device_id, page, usage)` makes the fake backend emit before the next read |
| `tests/test_pad_maps.py` | Maps, YAML rendering, shipped files, consistency with `usages.py`, the real `validate` (skipped without the tool) |
| `tests/test_ch57x_tool.py` | The wrapper with a fake runner and with a fake executable script |
| `tests/test_pad_listener.py` | The listener over the fake backend |
| `tests/test_remap.py` | `remap_pad` and `verify_controls` outcomes, the CLI handler |
| `tests/test_console.py` | `TerminalConsole` over pipes, the yes/no words in three locales |

### inputs/ch57x/maps.py
- Pure, stdlib only. Pattern to copy: `src/agent_desk/inputs/ch57x/usages.py` (module docstring stating where the facts come from, constants, small functions). The YAML template is a module constant with `{}` fields filled after the token check; a comment says the layout comes from the tool's example mapping and was validated on the pad in step 1.

### keymaps/*.yaml
- Generated once by `render_yaml` and committed. Pattern: `src/agent_desk/messages/en.json` for package data that `uv build` ships; check in step 8 that both files are inside the wheel (`unzip -l dist/*.whl | grep keymaps`).

### inputs/ch57x/tool.py
- Pattern to copy: `src/agent_desk/inputs/ch57x/driver.py` for injecting the OS-facing part (`Runner` is to `subprocess.run` what `HidBackend` is to IOKit). `Runner = Callable[[Sequence[str], bytes, float], CompletedRun]`, where `CompletedRun(returncode, stdout, stderr, timed_out)`; the production runner wraps `subprocess.run(..., input=..., capture_output=True, timeout=..., check=False, start_new_session=True)` and turns `TimeoutExpired` into `timed_out=True` after killing the process.

### inputs/ch57x/listen.py
- Pattern to copy: `src/agent_desk/inputs/ch57x/driver.py` (backend thread to consumer hand-off), with a `queue.Queue` instead of the asyncio loop.

### executable.py
- Pattern to copy: `src/agent_desk/displays/virtual/session.py` (ownership and mode checks with `os.stat`). Takes `uid` so a test passes another one.

### console.py
- Pattern to copy: `src/agent_desk/hook.py::run_hook` (streams injected, nothing global). `TerminalConsole.interactive` is `stdin.isatty()`.

### remap.py
- Pattern to copy: `src/agent_desk/cli.py::_open` for printing localized messages and returning a code, and FN-11's planned `install_hooks.py` shape (a thin flow over pure parts). Keep it under about 200 lines by keeping the table formatting and the verification in their own functions.

### tests
- `tests/ch57x_helpers.py`: copy `FakeBackend` from `tests/test_ch57x_driver.py` (the thread-and-join `press`, errors re-raised). `tests/console_helpers.py`: new, small; copy the recording style of `Sink` in the same file.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/cli.py` | `remap` gets `--dry-run` (help `cli.arg.dryRun`); a `_remap(args, loc)` handler that builds `TerminalConsole` and `default_deps(os.environ)`, calls `remap_pad`, returns `exit_code` |
| `tests/test_cli.py` | Remove `["remap", "--factory"]` from the stub parametrization |
| `src/agent_desk/daemon/transport.py` | `is_running(path) -> bool`, sharing the probe with `bind_unix_socket` |
| `src/agent_desk/safe_text.py` | `visible(text, limit=None, *, keep_newlines=False)`: control, invisible and bidi characters made visible, no font; `views/text.py::sanitize` reuses it (create only if absent; if it exists, import it) |
| `src/agent_desk/messages/{en,pt-BR,es}.json` | The `remap.*`, `console.*` and `cli.arg.dryRun` keys (below) |
| `tests/test_ch57x_driver.py` | Import the fake backend from `tests/ch57x_helpers.py` |
| `README.md` | A "Remapping the pad" section: why, the tool and how to install it, `remap`, `--factory`, `--dry-run`, the LED note, the "stop the daemon first" rule, and that a custom map you wrote yourself cannot be read back |

Catalog keys, with the English text (pt-BR and es translated with correct accents; the leak and confirmation texts given in all three):
- `remap.toolMissing`: `ch57x-keyboard-tool was not found on your PATH. Install version 1.7.0 from the project's releases page (github.com/kriomant/ch57x-keyboard-tool/releases), put it on your PATH, and run this again.`
- `remap.toolUnsafe`: `{path} can be changed by other users, so it will not be run. Fix its permissions (and its folder's) and try again.`
- `remap.toolVersion`: `ch57x-keyboard-tool {version} has not been tested with agent-desk (tested: 1.7.0). Continuing.`
- `remap.invalid`: `The tool refused the map:` (followed by the escaped output)
- `remap.daemonRunning`: `agent-desk is running. Stop it (agent-desk run, or the service) before remapping: while you test the keys it would read them too.`
- `remap.noPad`: `No pad found. Plug it in and run this again.`; `remap.severalPads`: `{count} pads are connected. Unplug all but the one to remap and run this again.` (plural)
- `remap.table.header`, `remap.control.key1` to `remap.control.knobPress` (`key 1`, `key 2`, `key 3`, `knob left`, `knob right`, `knob press`), `remap.kind.media`
- `remap.cannotReadBack`: `The map currently on the pad cannot be read back. --factory restores the factory media keys, not a map you wrote yourself.`
- `remap.factoryWarning`: `With the factory map every key also controls media on this Mac.` / `Com o mapa de fábrica cada tecla também controla a mídia deste Mac.` / `Con el mapa de fábrica cada tecla también controla la multimedia de este Mac.`
- `remap.confirm`: `Write this map to the pad now?` / `Gravar este mapa no pad agora?` / `¿Grabar este mapa en el pad ahora?`
- `remap.declined`: `Nothing was written.`; `remap.noTerminal`: `remap needs a terminal: it asks before writing and then asks you to press each control.`
- `remap.uploading`: `Writing to the pad, do not unplug it...`; `remap.waitForUpload`: `The write is still running; wait for it to finish.`
- `remap.uploadFailed`: `The write failed. The pad may now hold part of the old map and part of the new one.`; `remap.retry`: `Try writing again?`; `remap.manual`: `Write it by hand with: ch57x-keyboard-tool --product-id 34960 upload {file}`
- `remap.ledNote`: `Note: pressing the knob also toggles the pad's lights. The firmware does that, whatever the map.`
- `remap.verify.intro`, `remap.verify.press`: `Press {control}...`, `remap.verify.ok`: `{control}: received`, `remap.verify.mismatch`: `Expected {expected}, received {got}.`, `remap.verify.otherMap`: `That control still sends the {kind} key: the write did not take. Run agent-desk remap again.`, `remap.verify.timeout`, `remap.verify.done`: `All six controls arrive.`
- `remap.leakQuestion`: `Did anything happen on the Mac while you pressed them (media, volume, brightness)?` / `Aconteceu algo no Mac enquanto você apertava (mídia, volume, brilho)?` / `¿Pasó algo en el Mac mientras los pulsabas (multimedia, volumen, brillo)?`; `remap.leaks`, `remap.unverified`, `remap.dryRunOk`: `The map is valid. Nothing was written (--dry-run).`
- `console.yes`, `console.no` (comma-separated words), `console.defaultYes`: `[Y/n]`, `console.defaultNo`: `[y/N]` (localized letters)
- `cli.arg.dryRun`: `only validate the map; never write to the pad`

Do not touch the driver, the IOKit backend (beyond what FN-08 did), the daemon, the views or `ViewState`.

## Data Requirements
- Two YAML files shipped in the package. Nothing written to disk at run time: the YAML goes to the tool on stdin, and the config is not touched (FN-10 writes it).

## Testing Strategy
- `tests/test_pad_maps.py`: both maps render to the YAML in the shipped files byte for byte; the agent-desk map never contains `f14` or `f15` (a test that names the reason); every token passes the `fullmatch` and a token with a newline, a colon, a space or 17 characters is refused; `expected()` agrees with `to_input` for all twelve rows; `kind_of` classifies every row of both maps and returns `unknown` for another usage; `by_name` refuses an unknown name. A class marked `skipif(shutil.which("ch57x-keyboard-tool") is None)` runs the real `validate` on both shipped files and expects exit 0 (the acceptance criterion); it never runs `upload`.
- `tests/test_ch57x_tool.py`: with a fake runner, the exact argv of validate and upload (the product id is always there, decimal), the YAML on stdin, the timeouts, a non-zero exit, a timeout; with a fake executable (a script with a `#!` line pointing at `sys.executable`, written to `tmp_path`, that records its argv and stdin to a file and exits with a configured code) the production runner end to end, and `start_new_session` (the script records `os.getsid(0)` and the test asserts it differs from the test process's own `os.getsid(0)`); `find_tool` honors the `PATH` given and returns `None` without one; `check_not_replaceable` refuses a group-writable file, an other-writable parent, and a file owned by another uid (by passing a different `uid`), and accepts a `0755` file in a `0755` folder.
- `tests/test_pad_listener.py`: presses arrive in order with their device; a release and a doubled report within 30 ms are dropped; an unknown usage still arrives with `input=None` and `kind="unknown"`; `next_press(0.01)` returns `None` when nothing came (paired with the test where something came); `stop()` twice is safe; nothing arrives after `stop()`.
- `tests/test_remap.py`, with `ScriptedConsole`, `FakeHidBackend` and a fake `Tool`:
  - Every refusal in its order, each paired with the same setup one condition away that does upload: daemon running, tool missing (the message contains the releases page), tool unsafe, invalid map (nothing uploaded), no permission, no pad, two pads.
  - **No write without confirmation**: `n`, empty input, end of input and a non-interactive console all leave `upload` uncalled; `y` calls it once with the YAML of the chosen map.
  - `--dry-run` calls `validate` and never `upload`, even with `y` scripted, and needs no pad or permission.
  - Upload fails once then succeeds on retry (two upload calls, `verified`); fails twice (`upload_failed`, the manual command printed with the shipped file name); times out.
  - Verification: six matching presses give `verified` and then the leak question (`n` keeps `verified`, `y` gives `leaks`); one control on the consumer page after an agent-desk upload gives the "did not take" message; a held key repeating while the next control is expected is ignored; a wrong control is a mismatch naming both; a timeout is `written_unverified`; for `--factory` the expected presses are the consumer ones and there is no leak question.
  - The LED note is printed after every successful upload.
  - `exit_code` for every outcome.
  - The tool's output with control, bidi and 10,000 characters is escaped and capped, and the log records only the fixed texts (caplog).
  - Pseudo-locale test: with the catalog lookup monkeypatched to return `«key»` for every key, every line the flow says is made of catalog markers (plus escaped tool output in the invalid case), so no prompt is a literal.
  - The CLI handler: `main(["remap", "--dry-run"])` with deps injected through a monkeypatched `default_deps` returns 0; `main(["remap"])` with a non-tty stdin returns 1 and writes nothing.
- `tests/test_console.py`: `TerminalConsole` over `io.StringIO` and over an `os.pipe()`; yes and no words for each locale, case and spaces; the English letters accepted in every locale; end of input returns the default; an answer with an escape sequence before it (`"\x1b[25~n"`) reads as `n`; on a pty (`os.openpty`, any POSIX OS) input written before the prompt is discarded and only the line written after it is read.
- Transport: `is_running` true with a listening socket in `tmp_path`, false with a stale socket file and with none; the existing `bind_unix_socket` tests unchanged and green.
- Mutation pass (a throwaway runner in the scratchpad, as in FN-02 and FN-07): remove the confirmation gate, the dry-run return, validate-before-upload, the `--product-id` in the argv, the one-pad check, the daemon refusal, the permission check, the safe-executable check, the token `fullmatch`, the page check in the verification, the repeat filter, the pending-input flush, and the wait-for-upload on interrupt; each must break a test.

## Implementation Order
1. **Hardware facts first, with a human gate before each write (riskiest step).** With the tool installed by the owner: record `ch57x-keyboard-tool --help`, `--version` (does it exist?), and `show-keys` (does `f13` to `f20` appear, which media names). Write `maps.py` and generate both YAML files into the scratchpad, run `validate` on each (no device needed). Then **stop and ask the owner** before writing to the pad: run `python -m agent_desk.inputs.ch57x --raw` in one terminal, upload `factory.yaml` by hand with `--product-id 34960`, watch whether the pad detaches and reattaches during the write, press the six controls and record the consumer usage of each (this is the FN-02 debt: the order of the factory table is unconfirmed). Ask again, upload `agent-desk.yaml`, press the six and confirm F13, F19, F20, F16, F17, F18 and that nothing reacts on the Mac. Time each upload. With the agent-desk map, also run `cat -v` in the focused terminal and press the six: record what bytes the terminal receives (this is what `TerminalConsole` must discard). Write the findings into this issue under "Spike result". **If the factory order differs from `usages.py`, fix that table and its test in this branch, in its own commit. If the YAML layout is refused, stop and report.**
2. `maps.py`, the two shipped YAML files and `tests/test_pad_maps.py`; commit.
3. `console.py`, `listen.py` (and the fake backend move), `executable.py` (if absent), `tool.py`, `transport.is_running`, `safe_text.visible`, with their tests; then the signatures of `remap_pad`, `RemapDeps`, `RemapOutcome` and `verify_controls` with docstrings. **Checkpoint (see below).**
4. The body of `remap_pad` and `verify_controls`, the catalog keys, `tests/test_remap.py`; commit.
5. The CLI handler, `--dry-run`, `tests/test_cli.py`; commit.
6. README section.
7. Mutation pass.
8. `make check` once, `uv run mypy --strict --platform linux src tests`, and the wheel check for `keymaps/`.
9. Manual check on the pad, from a real terminal (not a sandboxed shell): `agent-desk remap --dry-run` (valid, nothing written); `agent-desk remap --factory`, answer `y`, press the six (they control media: keep the volume low), `verified`; `agent-desk remap`, answer `n` (nothing written, keys still media), then `y`, press the six, answer the leak question truthfully; with `agent-desk run` up in another terminal, `agent-desk remap` refuses. Record the results in the delivery notes.

## Security Considerations
- The remap changes what the pad types into every app on the Mac, so the write is gated like an install: a visible table of what will be written, an explicit yes with No as the default, no `--yes`, no write without a terminal, and the daemon must be stopped so the verification presses cannot answer a request.
- The map content is only ever one of the two constants; nothing from the config, the environment or the user reaches the YAML, and every token is checked. A compromised map could bind macros that type commands, which is why the map is not configurable and the tool binary must not be replaceable by another user.
- The product id is always pinned in the argv, so the tool never programs another CH57x board; two pads refuse instead of guessing.
- A partial upload is detected by the verification (some controls on the other page), reported, and repaired by a retry, because every upload rewrites every binding. Ctrl+C never interrupts the tool mid-write.
- The tool's output is untrusted text: escaped and capped on screen, never logged. Logs carry fixed texts only, no device, path or key name.
- No network access and no secret.

## Pattern to Copy
- `src/agent_desk/inputs/ch57x/driver.py` (an OS-facing part behind an injected Protocol), `src/agent_desk/inputs/ch57x/usages.py` (pure tables), `src/agent_desk/displays/virtual/session.py` (file ownership and mode checks), `tests/test_ch57x_driver.py` (fake backend from a thread), and the mutation runners used in FN-02 and FN-07.

## Verification
- Command: `check` is green (lint, `mypy --strict src tests`, pytest, `uv build`), plus `uv run mypy --strict --platform linux src tests`; at least 60 new tests.
- Command: `uv run pytest tests/test_pad_maps.py tests/test_ch57x_tool.py tests/test_pad_listener.py tests/test_remap.py tests/test_console.py -q` passes; on a machine with the tool installed the real `validate` class runs instead of skipping (`-rs` shows no skip for it).
- Command: after `uv sync`, `env PATH=/usr/bin:/bin .venv/bin/agent-desk remap --dry-run` exits 1 and prints the install instructions with the releases page.
- Command: with the tool on `PATH`, `uv run agent-desk remap --dry-run` and `uv run agent-desk remap --factory --dry-run` exit 0, print the table and write nothing (the pad keeps its keys).
- Command: `uv run agent-desk remap < /dev/null` exits 1 with the "needs a terminal" message and writes nothing.
- Command: `unzip -l dist/agent_desk-*.whl | grep keymaps/` lists both YAML files.
- Manual check: step 9, on the real pad: after `remap`, nothing happens on the Mac for any control and all six arrive (`verified`); `--factory` verified with the consumer usages; refusal while the daemon runs.

## Out of Scope
- Setup (FN-10), the config file and device selection (FN-08), the service (FN-15), the held-key repeat after a decision (FN-17).
- Bundling or installing the tool, reading the pad's current map back, LED modes, layers beyond the first, other CH57x models or layouts, user-defined maps, macros, a `--yes` flag, and targeting one of several identical pads.
- Linux and Windows: `remap` there reports `no_pad` because no backend enumerates pads yet.

## Spike result
Step 1, run on the owner's pad (`1189:8890`) with `ch57x-keyboard-tool` 1.7.0 (universal macOS binary from the GitHub release, installed in a user-owned folder on `PATH`).

- `--version` exists and prints `ch57x-keyboard-tool 1.7.0`; `show-keys` lists `f13` to `f24`, `prev`/`previous`, `play`, `next`, `mute`, `volumeup`, `volumedown`.
- Both rendered maps pass `validate` (exit 0, `config is valid`). A map missing `columns` exits 1 with `missing field`.
- `upload` with `--vendor-id 4489 --product-id 34960` needs no sudo and exits 0 in 0.17 s (factory) and 0.27 s (agent-desk). With a listener open during the write the pad did **not** detach or reattach.
- A listener that was open before the upload saw only the first key afterwards, until the pad was replugged; a listener opened after the upload saw all six. The verification therefore opens its listener after the upload, as planned.
- Factory map, in order key 1, key 2, key 3, knob left, knob right, knob press: consumer `0xB6`, `0xCD`, `0xB5`, `0xEA`, `0xE9`, `0xE2`. This matches `usages.py`; no change.
- Agent-desk map, same order: keyboard `0x68` (F13), `0x6E` (F19), `0x6F` (F20), `0x6B` (F16), `0x6C` (F17), `0x6D` (F18). No media, volume or brightness change.
- Every press also delivers a value for usage `0x00` with value 1 and for usage `0xFFFFFFFF` (the report's array element, value equal to the usage). The listener ignores both; otherwise each press would be followed by a phantom unknown press and the verification would fail.
- **The F keys still reach the focused app.** Shared mode does not stop the key event: Notes marks the open note as edited on any pad press, and iTerm2 turns each key into terminal input. `cat -v` in iTerm2 showed F13 `^[[1;2P`, F19 `^[[18;2~`, F20 `^P`, F16 `^[[1;2S`, F17 `^[[15;2~`, F18 `^[[17;2~`. F20 arrives as Ctrl+P, which the shell and line editors read as "previous line" (the owner saw it as arrow up). `TerminalConsole` discards pending input and drops control characters from the answer for this reason.
- **A per-device `UserKeyMapping` blocks them without root.** `hidutil property --matching '{"VendorID":0x1189,"ProductID":0x8890}' --set` with the six F usages mapped to `0x700000000` exits 0 without sudo and applies to the pad's three event services. With it, `cat -v` shows nothing, Notes no longer marks the note, and the IOKit listener still receives all six presses. It does not survive a replug: the pad comes back with new registry ids and no mapping. Applying it on every attach belongs to the daemon and is FN-20; this issue keeps the firmware remap, which is what keeps media, volume and brightness out when the mapping is not applied.

## Execution notes
- **Deviations from the plan.**
  - `PadMap` has no `page` field: `expected()` carries the page of each control.
  - The `--dry-run` help is `cli.arg.remap_dry_run`, because `cli.arg.dry_run` already holds the install-hooks text.
  - `VENDOR_ID` and `PRODUCT_ID` moved to `usages.py`, because `tool.py` must import on any OS and `iokit.py` refuses to import off macOS. `iokit.py` re-exports them.
  - The production runner uses `Popen` instead of `subprocess.run`: `run` kills the child on a Ctrl+C, which is exactly the half-written pad the plan rules out. A Ctrl+C during the write now prints "wait", lets the tool finish and skips the check (`written_unverified`).
  - The listener drops the array bookkeeping found in the spike (usage 0, usages above 0xFFFF, keyboard codes 1 to 3).
  - `remap` exits 130 on a Ctrl+C at a question.
  - After a verified agent-desk map, a line says the keys still reach the focused app (`remap.keysStillReachApps`), and the acceptance criterion on leaks is narrowed to media, volume and brightness (owner's decision, FN-20 takes the rest).
  - `{key}` placeholders collided with `t(key, ...)` again, so a catalog test now forbids `{key}` and `{loc}`.
- **Added after the manual check (owner's decision).** iTerm2 echoed what the pad typed between the check's lines (`^[[1;2Ptecla 2: recebido`). `Console` gained `hide_typing()`, which turns the terminal echo off while `verify_controls` waits and always restores it, Ctrl+C included. The knob turns are asked with "Turn the knob left/right" (`remap.verify.turn`) instead of "Press".
- **Mutation pass:** 28 of 28 mutants killed, among them the confirmation gate, the dry-run return, validate before upload, the pinned product id, the one-pad, daemon, permission and safe-tool gates, the token `fullmatch`, the page check and the repeat filter in the verification, the pending-input flush, the answer cleaning, the wait for the write on Ctrl+C, the tool's own session, the listener's bookkeeping filter, the echo off and its restore.
- **Manual check on the pad** (iTerm2, pt-BR, daemon stopped):
  - `remap --factory`, answered `n`: "Nada foi gravado.", and the pad kept the agent-desk map (key 2 still sent F19, read with the raw listener).
  - `remap`, answered `n`: "Nada foi gravado."
  - `remap --factory`, answered `s`: written, the six controls arrived on the consumer page.
  - `remap`, answered `s`: written, the six controls arrived as F13, F19, F20, F16, F17, F18, the pad's keystrokes did not reach the answer, and the leak question was answered `n` (no media, volume or brightness change).
  - With `agent-desk run` up in another tab, `remap` refused with the daemon message and asked nothing.

## Checkpoint
- `Checkpoint: sim`, after step 3: `remap_pad`, `RemapDeps`, `RemapOutcome`, `Console`, `PadListener` and `verify_controls` are the contract FN-10 builds on, and the gate order is the security-relevant part. Stop, run `check`, and show the signatures and the refusal order before writing the body.
