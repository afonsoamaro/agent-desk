# [FN-10] `agent-desk setup`: interactive device selection

## Type
Functional

## Description
A new user should go from "plugged in" to "configured" without knowing any USB id. Setup asks them to act on the devices and writes the config.

## User Flow
1. Lists detected candidates (FN-08).
2. "Press any key on the pad you want to use": the first device that sends input is selected.
3. If the pad sends media keys (factory map), explains the leak and offers `remap` (FN-09).
4. Displays: the virtual display is always available. For each physical candidate, shows the PP-03 test frame and asks "is this the screen?" (answer with the pad or the keyboard).
5. Rotation: cycles the four orientations on the test frame until the user confirms.
6. Shows the default bindings and enabled views; offers to change them.
7. Writes the config and prints a summary, including the Input Monitoring note when relevant.

## Requirements
- Every step can be skipped; skipping the pad leaves a virtual-display-only setup that still works.
- Re-running setup edits the existing config instead of starting over.
- No step writes to hardware without explicit confirmation.

## Acceptance Criteria
- [ ] Flow tested end to end with fake input and display drivers and scripted answers
- [ ] Pad selected by the first device that sends input (test with two fake pads)
- [ ] Skipping every hardware step yields a valid virtual-only config
- [ ] Re-run preserves untouched settings
- [ ] All prompts come from the message files
- [ ] `make check` green

## Dependencies
- FN-08
- FN-09
- PP-03

---

# Implementation Plan

## Prerequisites
- FN-08, FN-09 and PP-03 are `done`. Work on a new branch `feat/FN-10-setup-flow` from `main`.
- From FN-08: `Identity`, `DeviceInfo`, `Candidate`, `match()`, `DeviceLister` in `core/devices.py`; `Config`, `load`, `dump`, `ConfigError` and the atomic `0600` write in `config.py`; `HidBackend.enumerate()`; the `devices` output. From FN-09: `remap_pad`, `RemapDeps`, `default_deps`, `RemapOutcome`, `Console`, `TerminalConsole`, `PadListener`, `Press`, `verify_controls`, `maps.AGENT_DESK`/`FACTORY`/`kind_of`, `transport.is_running`, `safe_text.visible`. **Read both plans and the code they produced before step 1**; where a name below differs from what was built, use the built name and say so in the delivery notes.
- FN-14 (the Turing driver) is not done and not planned. This issue defines the small display contract setup needs (`DisplayProbe`, below) `[assumed]`; until FN-14 implements it, no physical display is offered and setup shows only the virtual one. Tests cover physical displays with fakes.
- The pad plugged in and Input Monitoring granted to the terminal for step 1 and the manual check.

## Reusable Code Found
- `src/agent_desk/views/system/frames.py`: `render_setup_key(size, theme, loc)` (the "press any key" frame) and `render_setup_test(size, theme, loc, orientation_key)` (the test frame with the arrow and `1 YES / 2 NO`). `OrientationKey` is `landscape`, `portrait`, `landscapeFlipped`, `portraitFlipped`. PP-03 decided the caller never rotates a frame for a real display: the driver rotates what it is pushed, and the label only names the orientation.
- `src/agent_desk/views/orientation.py::orientation_of(size)`: landscape when `width >= height`.
- `src/agent_desk/theme.py::get_theme("dark")`: the mode the daemon and the virtual display use.
- `src/agent_desk/core/displays.py::Display` (`name`, `size` already rotated, `supports_partial`, `push(image, region)`).
- `src/agent_desk/core/registry.py::load_group`: `agent_desk.inputs`, `agent_desk.displays` and `agent_desk.views` give the drivers and the installed view names.
- `src/agent_desk/inputs/ch57x/__init__.py::create_driver` (None off macOS), `iokit.IOKitBackend`, `iokit.check_listen_access`, `driver.permission_app(env)`, and the `input.permissionMissing` message.
- FN-08's `devices` command: the per-candidate line format. Setup prints the same lines; if the formatter is private to the CLI handler, move it to `src/agent_desk/devices_report.py` in a refactor commit and import it from both.
- FN-09's `tests/ch57x_helpers.py` (`FakeHidBackend`) and `tests/console_helpers.py` (`ScriptedConsole`).
- `src/agent_desk/cli.py`: `setup` is a stub; `tests/test_cli.py` has `["setup"]` in the stub parametrization, which must come out.
- Catalog keys that exist: `system.setup.key.prompt`, `system.setup.test.question`, `system.key.yes`, `system.key.no`, `system.key.cancel`, `system.orientation.*`, `approval.knob.next`, `cli.cmd.setup.help`.

## Knowledge Registry
- Registry (macOS notes): Input Monitoring only takes effect after quitting and reopening the terminal app; the pad is invisible from a sandboxed shell (run the manual check from a real terminal); seize needs root, so the pad keeps typing into the focused app while setup listens to it.
- Registry (verification notes): an absence test needs a pair ("nothing written" next to "written", "not selected" next to "selected").
- Registry (Python runtime notes): `fullmatch` for every typed answer that is parsed; `sys.platform` and `mypy --platform linux` (the `termios`/`select` code is POSIX, the IOKit wiring darwin only).
- Nothing in the registry covers reading a terminal and a HID device at once; step 1 measures it and the result is a candidate entry.

## Architecture Decisions
- **Three layers.** `src/agent_desk/setup/model.py` is pure (no terminal, no device, no file): it turns the loaded `Config` and the answers into a new `Config` and a list of changes. `src/agent_desk/setup/steps.py` holds one function per step, each talking only to a `Console`, a `PadListener` and the fakeable probes. `src/agent_desk/setup/flow.py` runs the steps in order with a `SetupDeps` of injectables and writes the file. The CLI handler only builds the real deps.
- **`SetupDeps`** (frozen dataclass): `console: SetupConsole`, `env`, `loc`, `config_path`, `daemon_running: Callable[[], bool]`, `pad_backend: Callable[[], HidBackend] | None` (None off macOS), `access: Callable[[], Access]`, `input_listers: Mapping[str, DeviceLister]`, `display_probes: Mapping[str, DisplayProbe]`, `view_names: Sequence[str]`, `remap: Callable[[Console], RemapOutcome]`, `theme`, `timeouts: Timeouts(press=60.0, answer=None)` `[assumed]`. `default_setup_deps(env, loc)` builds the real ones: `remap` is `lambda c: remap_pad("agent-desk", c, default_deps(env), loc)`.
- **The order of the steps**, and the contract with FN-09:
  0. Preflight: a terminal (`console.interactive`), else refuse; `is_running(socket_path(env))`, else refuse ("stop agent-desk first": every press during setup would also reach the daemon, and key 1 could allow a request on a display); `load(config_path)`, where a missing file means the defaults and a `ConfigError` is printed and setup exits 1 without writing (overwriting a file it cannot read would lose the user's content).
  1. List the candidates of every input and display driver, with the `devices` line format.
  2. Pad (below).
  3. **Remap, only here**: after the pad is chosen and before any step that reads an answer from the pad, so with the factory map the remaining pad answers (yes/no on the test frame, the bindings check) do not also play music. Setup prints why (`setup.remap.whyFactory` or `setup.remap.whyUnknown`), **stops its listener**, calls `deps.remap(console)` (that is `remap_pad("agent-desk", ...)`, which shows the table and asks the only confirmation), then reopens a listener and re-finds the pad with `match(stored, [d.identity for d in listener.devices()])`. `verified` sets the map kind to `agent-desk`; `leaks`, `written_unverified` and `upload_failed` print one line and keep the kind as `unknown`; `declined` and every refusal keep the kind the press showed. Setup continues in every case: an un-remapped pad still works (FN-02 maps the factory keys), it only leaks.
  4. Display (below). 5. Rotation, only with a physical display. 6. Bindings, only with a pad. 7. Views. 8. Summary, confirmation, write, notes.
- **Answers come from the keyboard or the pad, whichever is first.** `SetupConsole` extends FN-09's `Console` with `choose(prompt, choices, default) -> str` and `await_answer(prompt, listener, pad_answers, timeout) -> Answer`, where `Answer` is `Typed(text)`, `Pressed(press)` or `TimedOut()`. `pad_answers` maps a `GenericInput` to an answer (`key1` to yes, `key2` to no, as the test frame's strip says); an empty map means "any press of any device is the answer" (the pad step). `TerminalConsole` implements it with `select.select([stdin], [], [], 0.05)` alternating with `listener.next_press(0)`, flushes pending input before each prompt and after each pad press (FN-09's rule: the pad also types into the terminal), and ignores a line that is empty after removing escape sequences when a pad press arrived within the same poll. No TUI library, no raw mode, no colors: line-based prompts that work in any terminal.
- **Typed words** come from the catalogs and are compared after `strip().casefold()` with `fullmatch`: yes and no (FN-09's `console.yes` and `console.no`), `setup.word.skip` (`skip` / `pular` / `omitir`), `setup.word.none` (`none` / `nenhum` / `ninguno`), `setup.word.retry` (`r`). **Enter keeps the current value** in every step (on a first run the current value is the default: no pad, no physical display, rotation 0, default bindings, all views); `skip` is the same as Enter; `none` clears a device. This is what makes a re-run an edit and makes every step skippable `[assumed]`.
- **Pad step.** No backend (not macOS): one line, skipped. Access not granted: the `input.permissionMissing` message, skipped (a pad already in the config is kept). `enumerate()` empty: "no pad found: plug it in and press `r`, or Enter to skip". Otherwise the `render_setup_key` frame is pushed to every present physical display candidate (opened at its configured rotation, else 0, closed after the step) and the terminal prints `system.setup.key.prompt` and the typed options. The listener's **first press from any device** selects that device, whatever usage it sent (a pad with a custom map is still found). With a factory map the press also controls media; the prompt says so in one line before waiting. A timeout prints a line and offers `r` or Enter. The selection is stored with `stored_identity(chosen, present)`: the location is kept only when another present device has the same vendor, product and serial, which is FN-08's rule; a property test checks `match(stored_identity(c, p), p)` finds `c` for generated sets.
- **`stored_identity` goes in `core/devices.py`**, next to `match`, because it is the write side of the same rule.
- **Display step.** The virtual display is always on and needs nothing in the config; the step says so first. Physical candidates come from `display_probes` (status `available` or `selected`; `unsupported` ones are listed with their note and skipped). For each one in order: open at the configured rotation (else 0), push `render_setup_test(display.size, theme, loc, label)`, ask `system.setup.test.question` with `pad_answers={key1: yes, key2: no}`. Yes selects it and goes to rotation on the same open display; no closes it and tries the next. Nobody chosen leaves `devices.display` empty (virtual only). A configured display that is not connected is kept unless the user types `none`. A probe that raises on `open` or `push` prints one line and is skipped; the flow never stops on a display error.
- **The display contract `[assumed]`, for FN-14 to implement**, added to `core/displays.py`:
  ```python
  Rotation = Literal[0, 90, 180, 270]


  class OpenedDisplay(Display, Protocol):
      def close(self) -> None: ...


  class DisplayProbe(DeviceLister, Protocol):
      def open(self, identity: Identity, rotation: Rotation) -> OpenedDisplay: ...
  ```
  If FN-08 already defines a rotation type, reuse it instead of `Rotation`. FN-14 builds `DisplayDriver(DisplayProbe)` on these three names and lands after this issue; if it landed first, it created them exactly as written here and this issue imports them. A display entry point that does not satisfy `DisplayProbe` (checked with `isinstance` on a `runtime_checkable` Protocol) is ignored by setup.
- **Rotation step.** Starting at the configured rotation, reopen the display at each rotation in the cycle `0, 90, 180, 270`, push the test frame and ask "is the arrow pointing up?" (pad key 1 yes, key 2 no; typed yes, no, Enter keeps the current). No moves to the next rotation and wraps after 270. **The label is computed from what the display reports, not from the degrees**: `orientation_of(display.size)`, plus `Flipped` for 180 and 270, so setup makes no assumption about the panel's native orientation (that belongs to FN-14). The frame is never rotated by setup.
- **Bindings step.** Only with a pad and a known map kind. It prints the default bindings (key 1 yes, key 2 no, key 3 cancel, knob turn next/previous, knob press select) and the current overrides if any, then asks the user to press each control once, which is FN-09's `verify_controls(listener, console, map.expected(), loc)` reused as the "key-binding check". Then "keep these bindings?" (default yes). No starts a short re-learn **for the four buttons only** (key 1, key 2, key 3, knob press): "press the control that should act as key 1 (yes)", and so on; a control already used or a knob turn is refused with a line and asked again. The result is always a permutation of the four, and only the entries that differ from the identity are written (FN-08's `[bindings]` shape, physical to acts-as). Knob turns are not remappable here `[assumed]`: swapping next and previous is not a binding a user asks for, and a permutation of buttons is all that is needed to fix a pad mounted the other way round.
- **Views step.** The installed view names from `agent_desk.views`, sorted, shown escaped (a plugin chose the name). `approval` is always enabled and is not offered `[assumed]`: without it the device cannot answer anything. For every other view, "show <name>?" with the current state as the default (no `enabled` list in the config means all). A name in the config that is not installed is kept untouched (FN-08 treats it as a warning; an uninstalled plugin may come back).
- **Summary and write.** `changes(old, new) -> list[Change]` (pure) lists what differs: pad, display, rotation, bindings, views. On a re-run with no change setup prints "nothing changed" and does not touch the file (its bytes and mtime stay the same, so a running daemon does not reload). On a first run (no file) the file is written even when everything is the default, so the user ends with a valid virtual-only config they can read. Before writing: the summary, the file path, and "write the config?" with **default yes** `[assumed]` (it is the user's own file, nothing was written so far, and every value was just chosen and shown). The write uses FN-08's atomic `0600` writer. Everything not touched by a step (locale, plugin tables, unknown view names, any key FN-08 adds later) is carried over from the loaded `Config` through `dataclasses.replace`, never rebuilt.
- **Notes after the write.** With a pad in the config: the Input Monitoring note naming `permission_app(env)` and saying that `agent-desk run` from another terminal or the service (FN-15) needs it too. Without a pad: "virtual display only; run agent-desk run, then agent-desk open". If the remap was declined or failed: one line pointing at `agent-desk remap`.
- **Ctrl+C or end of input** at any point before the write prints "setup cancelled, the config was not changed" (and, if a remap already ran, that the pad was remapped) and exits 1. The listener and every opened display are closed in a `finally`.
- **Logs**: fixed texts only (`setup started`, `setup wrote config`, `setup cancelled`). No identity, path, view name or answer.

## Files to Create
| File | Purpose |
|------|---------|
| `src/agent_desk/setup/__init__.py` | Exports `run_setup`, `SetupDeps`, `default_setup_deps` |
| `src/agent_desk/setup/model.py` | Pure: `Change`, `changes()`, `rotation_label()`, `next_rotation()`, `bindings_from_choices()`, `views_after()`, applying each step's answer to a `Config` |
| `src/agent_desk/setup/steps.py` | One function per step: `pick_pad`, `offer_remap`, `pick_display`, `pick_rotation`, `check_bindings`, `pick_views`, `confirm_and_write` |
| `src/agent_desk/setup/flow.py` | `SetupDeps`, `Timeouts`, `default_setup_deps`, `run_setup(deps) -> int` |
| `tests/setup_helpers.py` | `FakeDisplayProbe` and `FakeOpenedDisplay` (record opens, rotations, pushed sizes and labels), a `deps()` builder over `tmp_path` |
| `tests/test_setup_model.py` | The pure layer |
| `tests/test_setup_flow.py` | End to end with fakes and scripted answers |
| `tests/test_setup_console.py` | `await_answer` and `choose` over pipes and a pty with a fake listener |

### setup/model.py
- Pattern to copy: `src/agent_desk/core/events.py` (frozen dataclasses and small pure functions with a docstring stating the rule). `bindings_from_choices(choices: Mapping[GenericInput, GenericInput]) -> dict[GenericInput, GenericInput]` raises `ValueError` unless it is a permutation of the four buttons and drops identity pairs.

### setup/steps.py
- Pattern to copy: FN-09's `src/agent_desk/remap.py` (one function per stage, each printing its own localized lines and returning a value, never raising for an expected case). Each step receives only what it needs (the console, the listener or the probe, the current value) and returns the new value.

### setup/flow.py
- Pattern to copy: FN-09's `remap_pad` and `default_deps` (injectables in a frozen dataclass, the real ones built in one function). Keep under about 200 lines; the steps live in `steps.py`.

### tests/setup_helpers.py
- Pattern to copy: `tests/daemon_helpers.py` (fakes plus a builder). `FakeOpenedDisplay.size` swaps width and height for 90 and 270 from a native `(480, 320)`, so the label rule is exercised; a second fake uses a native `(320, 480)`.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/core/displays.py` | `Rotation`, `OpenedDisplay`, `DisplayProbe` (runtime-checkable) |
| `src/agent_desk/core/devices.py` | `stored_identity(chosen, present)` |
| `src/agent_desk/console.py` | `SetupConsole` Protocol, `Answer` (`Typed`, `Pressed`, `TimedOut`), `choose` and `await_answer` on `TerminalConsole` |
| `tests/console_helpers.py` | `ScriptedConsole` implements `choose` and `await_answer`; a script item `PadPress(device_id, page, usage)` makes the fake backend emit, `Timeout()` returns `TimedOut` |
| `src/agent_desk/cli.py` | The `setup` handler: build `default_setup_deps(os.environ, loc)` and `return run_setup(deps)`; `tests/test_cli.py`: remove `["setup"]` from the stub parametrization |
| `src/agent_desk/messages/{en,pt-BR,es}.json` | The `setup.*` keys (below) |
| `tests/test_device_match.py` | `stored_identity` cases and the property test |
| `README.md` | A "Setup" section: what it asks, Enter keeps, `skip` and `none`, answering with the pad, the remap offer, rotation, the virtual display, and that it refuses while agent-desk runs |

Catalog keys, English text given; pt-BR and es with correct accents (the first five in all three here):
- `setup.intro`: `agent-desk setup. Press Enter at any question to keep the current value.` / `Configuração do agent-desk. Aperte Enter em qualquer pergunta para manter o valor atual.` / `Configuración de agent-desk. Pulsa Enter en cualquier pregunta para mantener el valor actual.`
- `setup.daemonRunning`: `agent-desk is running. Stop it (agent-desk run, or the service) and run setup again: it would read every key you press here.` / `O agent-desk está rodando. Pare-o (agent-desk run, ou o serviço) e rode o setup de novo: ele leria cada tecla que você apertar aqui.` / `agent-desk se está ejecutando. Detenlo (agent-desk run, o el servicio) y vuelve a ejecutar setup: leería cada tecla que pulses aquí.`
- `setup.remap.whyFactory`: `This pad sends media keys, so every press also controls this Mac (music, volume). agent-desk can reprogram it to keys no app uses.` / `Este pad envia teclas de mídia, então cada toque também controla este Mac (música, volume). O agent-desk pode reprogramá-lo para teclas que nenhum app usa.` / `Este pad envía teclas multimedia, así que cada pulsación también controla este Mac (música, volumen). agent-desk puede reprogramarlo con teclas que ninguna app usa.`
- `setup.write.confirm`: `Write the config to {path}?` / `Gravar a configuração em {path}?` / `¿Guardar la configuración en {path}?`
- `setup.cancelled`: `Setup cancelled. The config was not changed.` / `Configuração cancelada. O arquivo não foi alterado.` / `Configuración cancelada. El archivo no se modificó.`
- `setup.noTerminal`, `setup.configError` (`{detail}`), `setup.candidates.header`, `setup.pad.none`, `setup.pad.notSupported`, `setup.pad.prompt.options`, `setup.pad.mediaWarning`, `setup.pad.timeout`, `setup.pad.selected` (`{name}`), `setup.pad.alreadyRemapped`, `setup.remap.whyUnknown`, `setup.remap.notFoundAfter`, `setup.remap.result.*`, `setup.display.virtualAlways`, `setup.display.noneFound`, `setup.display.unsupported` (`{name}`, `{note}`), `setup.display.failed`, `setup.display.notConnected`, `setup.display.answerHint`, `setup.rotation.question`, `setup.rotation.chosen` (`{orientation}`), `setup.bindings.defaults`, `setup.bindings.current`, `setup.bindings.keep`, `setup.bindings.learn` (`{role}`), `setup.bindings.usedAlready`, `setup.bindings.buttonsOnly`, `setup.views.header`, `setup.views.question` (`{name}`), `setup.views.approvalAlways`, `setup.summary.header`, `setup.summary.pad`, `setup.summary.display`, `setup.summary.virtualOnly`, `setup.summary.rotation`, `setup.summary.bindings`, `setup.summary.views`, `setup.nothingChanged`, `setup.written` (`{path}`), `setup.note.inputMonitoring` (`{app}`), `setup.note.virtualOnly`, `setup.note.remapLater`, `setup.word.skip`, `setup.word.none`, `setup.word.retry`, `setup.remapped.beforeCancel`

Do not touch the daemon, the host, the views' rendering, the virtual display, `ViewState`, the theme, the remap flow or the config schema (setup writes only keys FN-08 defines).

## Data Requirements
- The config file only (FN-08's path and `AGENT_DESK_CONFIG`), written once at the end. No migration.

## Testing Strategy
- Everything runs against fakes: `FakeHidBackend` (two pads), `FakeDisplayProbe`, a fake `remap`, `ScriptedConsole`, and a config under `tmp_path`. No test opens IOKit, the real tool, a serial port or the real config, and no test needs a terminal except `test_setup_console.py`, which builds its own pipes and pty.
- `tests/test_setup_flow.py`:
  - **Happy path, first run**: two pads attached, a press on the second selects it (the acceptance case: "first device that sends input", with the other one attached earlier), the press is on the consumer page so the remap is offered and the fake remap returns `verified`; the listener was stopped before the remap and restarted after (the fake backend records start and stop order); one fake physical display, answered yes with pad key 1; rotation answered no once (pad key 2) then yes; the bindings check gets six presses; bindings kept; views kept; write confirmed. The written file loads with FN-08's `load`, and holds the second pad with its location (two identical pads present), the display identity and rotation 90.
  - **Skip every hardware step**: Enter at every question, no pads, no display probes: a valid virtual-only config is written on a first run (`load` succeeds, no devices); the same with pads present but `skip` at the pad step; the same off macOS (`pad_backend=None`).
  - **Neither device, no permission**: access denied prints the permission message and skips the pad step without opening the backend.
  - **Re-run preserves**: a config with a locale, a plugin table, a bindings override, a view name that is not installed, a pad and a rotation; Enter everywhere leaves the file byte for byte and its mtime unchanged; changing only the rotation keeps every other parsed value equal and the plugin table intact.
  - Remap outcomes: `declined`, `leaks`, `upload_failed` and `daemon_running` each continue the flow with the right line; the pad is still selected afterwards; when the pad is missing after the remap a warning is printed and the stored identity is kept.
  - Display: two candidates, the first answered no (closed), the second yes; an `unsupported` candidate is listed and never opened; a probe that raises on `open` is skipped with one line; `none` clears a configured display; a configured display not connected is kept on Enter.
  - Rotation labels: for a native `(480, 320)` fake the labels cycle landscape, portrait, landscape (flipped), portrait (flipped); for a native `(320, 480)` fake they cycle portrait first; setup never rotates a pushed image (the fake compares each pushed image with `render_setup_test` at that size and label).
  - Bindings: re-learn with key 2 for yes and key 1 for no writes exactly `{key2 = "key1", key1 = "key2"}`; pressing a used control or a knob turn is refused and asked again; keep writes nothing.
  - Views: `approval` is never asked and always in the list; `usage` answered no is removed.
  - Preflight: daemon running exits 1 before any device is opened; a broken config exits 1 and the file is unchanged; no terminal exits 1.
  - Cancel: Ctrl+C (the scripted console raises `KeyboardInterrupt`) at each step leaves the file unchanged and closes the listener and every opened display.
  - **All prompts come from the catalogs**: with the lookup monkeypatched to return `«key»` for every key, every line said is made of catalog markers plus escaped device or view names; the same run in `pt-BR` and `es` fills every placeholder.
  - Hostile names: a device name and a view name with control, bidi and 10,000 characters are escaped and capped in every line, and the log holds only the fixed texts (caplog).
- `tests/test_setup_model.py`: `changes()` for every field; `rotation_label` for both native sizes and the four rotations; `next_rotation` wraps; `bindings_from_choices` accepts permutations, refuses duplicates, knob turns and partial maps, drops identity pairs; `views_after` keeps uninstalled names and forces `approval`.
- `tests/test_device_match.py`: `stored_identity` drops the location with one pad and keeps it with two identical ones, keeps a serial, and the property test over generated sets.
- `tests/test_setup_console.py`: `await_answer` returns `Pressed` when the fake listener has a press and `Typed` when the pipe has a line, whichever is first; `TimedOut` after the timeout; with `pad_answers` set a press of a key not in the map is ignored; pending input written before the prompt is discarded on a pty; an escape-sequence-only line next to a pad press is ignored; typed words in three locales and `fullmatch` (a `"skip\n"` read line is `skip`, `"skipx"` is not).
- Mutation pass (throwaway runner, as in FN-02 and FN-07): remove the daemon refusal, the stop-listener-before-remap, the "nothing changed, no write" rule, the carry-over of untouched fields, the location rule in `stored_identity`, the permutation check, the forced `approval`, the pad-answer filter, the pending-input flush and the `finally` that closes displays; each must break a test.

## Implementation Order
1. **Spike, riskiest first: one console that reads the terminal and the pad at once.** A throwaway script in the scratchpad, on the real pad from a real terminal, using FN-09's `PadListener` over `IOKitBackend`: poll `select` on stdin and `next_press(0)` in a loop; check that a pad press and a typed line are both seen whichever comes first, that what the pad types into the terminal (escape sequences for F13 to F20, recorded by FN-09's spike) is discarded by the flush and never shows up in the next typed answer, that Ctrl+C restores the terminal, and that enumerating and listening while the daemon is stopped needs nothing but Input Monitoring. Record the findings in this issue under "Spike result". **If the terminal keeps pad bytes that the flush does not remove, stop and report**: the fallback is answering with the keyboard only while a pad listener runs, and the plan changes.
2. `core/displays.py` (`Rotation`, `OpenedDisplay`, `DisplayProbe`), `core/devices.stored_identity` and its tests. **Checkpoint (see below).**
3. `setup/model.py` and `tests/test_setup_model.py`; commit.
4. `console.py` additions, `tests/console_helpers.py`, `tests/test_setup_console.py`; commit.
5. Catalog keys; `setup/steps.py` and `setup/flow.py` with `tests/setup_helpers.py` and `tests/test_setup_flow.py`, in step order (preflight, pad, remap, display, rotation, bindings, views, write); commit after the pad and remap steps pass, and again at the end.
6. The CLI handler and `tests/test_cli.py`; README.
7. Mutation pass.
8. `make check` once, and `uv run mypy --strict --platform linux src tests`.
9. Manual check (below), from a real terminal with a temporary config.

## Security Considerations
- Setup listens to the pad while the pad still types into the focused app (no seize without root), so it refuses to run while the daemon runs: a press here must never answer a request somewhere else.
- The only hardware write is the remap, and it goes through FN-09's `remap_pad`, which asks its own confirmation and refuses on every unsafe condition. Setup never calls the tool itself and never offers the factory map.
- The config decides which device is listened to and what each control does, so setup writes it only after a summary, with FN-08's atomic `0600` writer, and only bindings that are a permutation of the four buttons: no two controls can end up meaning "allow".
- A second identical pad is told apart by location only when both are present at selection time, the same rule FN-08's `match` reads; a pad plugged in later cannot take over.
- Device names, serials and view names are untrusted: escaped and capped on screen, never logged. Logs are fixed texts.
- No network, no secret.

## Pattern to Copy
- FN-09's `src/agent_desk/remap.py` (flow over injectables, outcomes, localized lines), FN-08's `config.py` (load, carry over, atomic write), `src/agent_desk/views/system/mock.py` (calling the setup frames with a size and a label), `tests/daemon_helpers.py` (fakes and builders), and the mutation runners used in FN-02 and FN-07.

## Verification
- Command: `check` is green (lint, `mypy --strict src tests`, pytest, `uv build`), plus `uv run mypy --strict --platform linux src tests`; at least 60 new tests.
- Command: `uv run pytest tests/test_setup_model.py tests/test_setup_flow.py tests/test_setup_console.py tests/test_device_match.py -q` passes.
- Command: `AGENT_DESK_CONFIG=$(mktemp -d)/config.toml uv run agent-desk setup < /dev/null` exits 1 with the "needs a terminal" message and creates no file.
- Command: with `agent-desk run` up, `uv run agent-desk setup` in another terminal exits 1 with the daemon message and opens no device.
- Manual check, with `export AGENT_DESK_CONFIG=$(mktemp -d)/config.toml` and the pad plugged in: `agent-desk setup`, press a pad key (the pad is remapped, so no remap offer and "already uses agent-desk keys"), the virtual display only (no physical display until FN-14), the bindings check with six presses, keep, views kept, write; `agent-desk devices` shows the pad `selected`; run `agent-desk setup` again pressing only Enter and check the file is unchanged (`stat` mtime); then `agent-desk run`, `agent-desk open`, a hook request, and key 1 on the pad answers it. Optional, if the owner wants the remap path checked end to end: `agent-desk remap --factory` first, then `setup` offers the remap, accept it, and the rest of setup answers without media reacting.

## Out of Scope
- The Turing driver and the real implementation of `DisplayProbe` (FN-14); applying rotation, views or locale at runtime (FN-13, FN-14 and the issues FN-08 names); the service (FN-15); `install-hooks` (FN-11).
- Choosing the locale in setup, editing plugin settings, remapping knob turns, a TUI, colors, raw terminal mode, a `--yes` or non-interactive setup, and testing the virtual display from setup (it needs the daemon's web server; it is always on and needs no answer).
- Any write to the pad other than through `remap_pad`.

## Checkpoint
- `Checkpoint: sim`, after step 2: `DisplayProbe`, `OpenedDisplay` and `Rotation` are the contract FN-14 will implement, and `stored_identity` is the write side of FN-08's matching rule. Stop, run `check`, and show the Protocols before building the flow.

## Spike result
Run on the real pad (agent-desk map) from iTerm2, daemon stopped, with `PadListener` over `IOKitBackend` and `select` on stdin polled every 50 ms.
- A typed line and a pad press are both seen, whichever comes first. Enumerating and listening needed nothing but Input Monitoring; the listener saw the pad 0.05 s after start.
- **The HID press reaches the process before the terminal receives what the pad types.** A `tcflush` right after the press (0 ms) missed the bytes once in two tries: the next typed line was `'\x1b[1;2Pok\n'`. A flush 200 ms after the press left nothing. So the console waits a short settle time after a press before flushing.
- In every case `clean_answer` reduced the line to `ok`, including `'\x10\x10ok\n'` after key 3 (F20 is Ctrl+P in iTerm2). The doubled firmware report reaches the focused app too: every press typed its sequence twice.
- With echo on, the sequences show on screen (`^[[1;2P^[[1;2P`) next to the following line. Cosmetic: the bindings check already turns echo off (FN-09's `verify_controls`), and the questions that also take a typed answer keep echo on so the person sees what they type.
- Ctrl+C during the poll raises `KeyboardInterrupt` normally and leaves echo as it was.
- The flush did not leave pad bytes in the answer, so the keyboard-only fallback is not needed.

## Execution notes
- **Deviations from the plan.**
  - The config functions are `config.read` and `config.write`, not `load` and `dump`.
  - The steps live in four modules instead of one `steps.py`, to keep each under about 200 lines: `setup/answers.py` (what an answer means, the press sources), `setup/pad.py` (pad, remap, bindings), `setup/display.py` (display, rotation, the key frame), `setup/finish.py` (views, summary, write, notes).
  - `SetupDeps` takes `app` (the permission app) instead of `env`, and `display_listers` instead of `display_probes`: every display driver is listed, and only the `DisplayProbe` ones are offered. `Timeouts` has only `press`; the yes or no on a display waits with no limit.
  - `verify_controls` takes any `PressSource` instead of a `PadListener` (a type change only), so the bindings check reads only the chosen pad's presses. `remap._control` is now the public `control_name`.
  - The `devices` formatter moved to `src/agent_desk/devices_report.py` in three refactor commits: `listers`, `candidate_line`, `driver_lines`, `group_lines` and `DEVICE_GROUPS`.
  - `TerminalConsole(eof_cancels=True)` makes `confirm` raise at the end of input, as `choose` and `await_answer` always do, so setup cancels instead of taking a default. Remap keeps the default.
  - The console flushes 200 ms after a press (`SETTLE`), as the spike measured, and a line of only escape sequences right after an ignored press is not taken as Enter.
  - Presses from a pad other than the chosen one never answer (`FromDevice`); the plan did not say.
  - Enter on "is this the screen?" answers yes for the configured display and no for any other, so a re-run keeps the configured one.
  - The media warning before the pad press is always printed: the map is unknown until the press.
  - `Access.UNKNOWN` skips the pad step, as `remap` does.
  - Catalog keys added to the plan's list: `setup.pad.kept`, `setup.pad.cleared`, `setup.bindings.pair`, `setup.bindings.unchanged`, `setup.bindings.role.*`, `setup.summary.noPad`, `setup.summary.defaultBindings`, `setup.summary.allViews`.
- **Mutation pass:** 13 of 13 killed, after one fix. The daemon refusal, the stop-listener-before-remap, "nothing changed, no write", the carry-over of untouched fields, the location rule in `stored_identity`, the permutation check, the pad-answer filter, the flush before the prompt, the flush after a press, the `finally` that closes the listener and displays, closing a display answered no and the other-pad filter were killed at once. The forced `approval` survived: the insert after it covered every tested case but one (no list before and `approval` answered no, which must still write no list). A model test now pins that case.
- **Check:** lint, `mypy --strict` (macOS and `--platform linux`), 2048 tests (127 new, 1 skipped) and `uv build`, all green.
- **Verification commands:** `AGENT_DESK_CONFIG=$(mktemp -d)/config.toml uv run agent-desk setup < /dev/null` exits 1 with the terminal message and creates no file.
- **Found by the manual check, fixed (owner's decision).** The bindings check never received a press: "key 1 did not arrive in time" on every run, while the pad step and the re-learn, which keep the echo on, read the pad normally. A probe on the pad measured 10 presses with echo on, 0 with echo off and 20 once back on, in the same listener: with the echo off, iTerm2 treats the terminal as a password prompt and macOS stops delivering keyboard input to other readers. FN-09's `hide_typing` (echo off while the pad is pressed, added after FN-09's own manual check) is gone, from setup and from `remap`; the pad's sequences now show on screen during the check. A pty test checks that the echo stays on while `verify_controls` waits, and fails with the echo turned off.
- **Manual check on the pad** (iTerm2, pt-BR, daemon stopped, `AGENT_DESK_CONFIG` in a temporary folder, after the fix):
  - `setup`: key 1 picked the pad ("Pad escolhido: 1189:8890.", "Este pad já usa as teclas do agent-desk."), no remap offer, the virtual display only, the six controls received ("Os seis controles chegam."), Enter to keep, Enter for usage, Enter to write. The file holds only `[devices.pad] id = "1189:8890"` (no location with one pad, no views list), and `agent-desk devices` shows the pad `selecionado`.
  - `setup` again with Enter everywhere: "Mantendo o pad atual.", "Nada mudou. A configuração não foi tocada.", and `stat` gave the same mtime and size before and after (`1794967810 31`).
  - With `agent-desk run` up in another tab, `setup` refused at once with the daemon message and asked nothing.
  - `agent-desk open` showed the hook request (`echo hello from FN-10`) on the virtual display; key 1 on the pad answered it and the display went back to "Nenhum pedido pendente".
