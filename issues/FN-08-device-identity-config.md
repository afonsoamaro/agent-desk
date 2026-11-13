# [FN-08] Device identity, `agent-desk devices` and the config file

## Type
Functional

## Description
Find devices wherever they are plugged in (hub, direct port, adapter) and keep the user's selection in a config file, so moving a cable never requires setup again.

## Requirements
- Match devices by USB identity: VID:PID, serial number when present, physical location only to disambiguate identical devices. Never by port path. (The CH57x pad reports no serial; the Turing LCD reports `USB35INCHIPSV2`.)
- `agent-desk devices` lists candidates per driver with identity, driver name and status (selected / available / unsupported).
- Config at `~/.config/agent-desk/config.toml`: devices (identity per role), display rotation, bindings overrides, enabled views, locale, plugin settings. Read with `tomllib`, written with `tomli-w`. `AGENT_DESK_CONFIG` overrides the path.
- Validation with clear messages; an invalid config keeps the last valid one running.
- Reload on file change without restarting.
- Hot-plug: a selected device that disappears and reappears is re-matched by identity; the virtual display keeps working meanwhile.

## Acceptance Criteria
- [ ] Identity matching tested with fixtures: same device on another port matches; two identical pads are told apart by location
- [ ] `devices` output covered by a snapshot test with fake drivers
- [ ] Invalid config does not replace a running valid one (test)
- [ ] Reload on change tested
- [ ] `make check` green

## Dependencies
- FN-02

---

# Implementation Plan

## Prerequisites
- FN-02 is `done`: the CH57x driver, its `HidBackend` Protocol and the IOKit backend exist. Work on a new branch `feat/FN-08-device-identity-config` from `main`.
- **The pad plugged in** for step 1 (a spike on real hardware) and for the manual check at the end. Without it the spike cannot run: stop and say so.
- `tomli-w` is already a dependency and `tomllib` is the standard library; no new dependency.

## Reusable Code Found
- `src/agent_desk/paths.py`: `config_dir(env)` and `config_file(env)` already resolve `~/.config/agent-desk/config.toml` and the `AGENT_DESK_CONFIG` override. Use them, do not recompute.
- `src/agent_desk/inputs/ch57x/driver.py` and `iokit.py` (FN-02): the driver takes a `HidBackend` (`start(on_value, on_attach, on_detach)`, `stop`), debounces, checks the permission and hands inputs to the loop. The backend already matches by `VendorID`/`ProductID` and counts three interfaces as one device. This issue gives each device an identity and lets the driver pick which one it listens to.
- `src/agent_desk/core/inputs.py`: `GenericInput` and `InputSink`; the bindings overrides in the config are a map over `GenericInput`.
- `src/agent_desk/core/registry.py`: `load_group("agent_desk.inputs")` and `"agent_desk.displays"` load the `create_driver`-style factories; the `devices` command asks each loaded driver for its candidates.
- `src/agent_desk/cli.py`: the `handlers` table (`"devices"` is a stub that exits 2) and `tests/test_cli.py`, where `["devices"]` is in the stub parametrization and must come out.
- `src/agent_desk/daemon/server.py`: `Daemon(..., drivers=())`, `_start_inputs`, `stop()`; the place a config store and its poller attach. `src/agent_desk/displays/virtual/session.py` is the pattern for a file that is written atomically with mode `0600` (temp file, `os.replace`) and read back with ownership and permission checks.
- `src/agent_desk/i18n.py` and the catalogs: every message the user can read; `tests/test_i18n.py` enforces identical keys and placeholders.
- `tests/daemon_helpers.py` and `tests/test_input_daemon.py`: `FakeDriver`, `drivers=` and `web_port=0` seams for daemon tests.

## Knowledge Registry
- Registry (macOS notes): IOKit by ctypes with a shared open, `IOHIDCheckAccess`, and the delivery-lag measurement; a device `ioreg` does not list is a cable or port, not a permission.
- Registry (Python runtime notes): `re.match` with `$` accepts a trailing newline, so every validator of an id or a hex string uses `fullmatch` and keeps a test with `"\n"` at the end.
- The identity properties IOKit exposes (`SerialNumber`, `LocationID`, `Product`) for this pad are not in the registry; the spike measures them and the result is a candidate entry.

## Architecture Decisions
- **One identity type, in `core/devices.py`.** `Identity(vendor_id: int, product_id: int, serial: str | None, location: int | None)`, frozen. In the config a device is written as `id = "1189:8890"` (lowercase hex, `fullmatch` on `[0-9a-f]{4}:[0-9a-f]{4}`), `serial = "..."` and `location = 1234` only when present. **Location is stored only when the identity is ambiguous at selection time** (two identical devices connected), because it changes when a cable moves.
- **The matching rule is a pure function and the heart of the issue**: `match(selected: Identity, present: Sequence[Identity]) -> Match`, returning `found(identity)`, `missing`, or `ambiguous`. Steps: keep the devices with the same vendor and product id; if `selected.serial` is set keep those with that serial; if exactly one is left it is the match; if several are left and `selected.location` is set keep those at that location and accept exactly one; anything else is `ambiguous` (several candidates and no way to tell) or `missing` (none). **Ambiguous never guesses**: no input is read from a device that could be a different pad, and the daemon logs a fixed text once.
- **Never by port path.** No path, no `bsd name`, no registry id is stored or compared.
- **The driver learns devices, not just values.** `HidBackend` changes: `on_attach(DeviceInfo)` and `on_detach(device_id)` carry an opaque `device_id: int` and the `Identity` read from IOKit (`kIOHIDVendorIDKey`, `kIOHIDProductIDKey`, `kIOHIDSerialNumberKey`, `kIOHIDLocationIDKey`, `kIOHIDProductKey` for the display name), and `on_value(device_id, page, usage, value, ts)` says which device spoke. The three interfaces of one pad collapse into one `DeviceInfo` (same identity, the first interface's id wins, the others map to it). `Ch57xDriver` keeps the set of present devices, recomputes the match whenever the set or the selection changes, and delivers only the values of the matched device. With no selection in the config the driver keeps today's behavior (every pad with this VID:PID, which is correct while there is a single pad); with two identical pads and no selection it listens to none and says so.
- **Enumeration is a backend method, not a second code path**: `HidBackend.enumerate() -> list[DeviceInfo]` starts a short-lived manager, waits for the attach callbacks (0.3 s), and stops. The `devices` command and the setup flow (FN-10) use it; the daemon does not (it already has the live set).
- **Candidates are a contract in `core/devices.py`**: `Candidate(identity, name, driver, role, status, note)` with `status` one of `selected`, `available`, `unsupported` and `note` a catalog key or `None`. A driver says `unsupported` when it recognizes a device of its family that it cannot drive (a different revision, a missing permission); the CH57x driver reports `available` for a pad it can read and `unsupported` with the note `devices.note.permission` when Input Monitoring is not granted. A driver exposes `candidates(selected: Identity | None) -> list[Candidate]`; the Protocol `DeviceLister` is added next to `InputDriver`.
- **Config is a small hand-written schema, not a framework.** `src/agent_desk/config.py` reads with `tomllib`, validates field by field and raises `ConfigError` with a message naming the file, the key and the line when the syntax error has one. Written with `tomli-w`. Sections: `locale` (`en`/`pt-BR`/`es`), `[devices.pad]` and `[devices.display]` (identity, as above), `[display] rotation` (`0`, `90`, `180`, `270`), `[bindings]` (a map from a physical `GenericInput` to the `GenericInput` it acts as, e.g. `knob_press = "key3"`; both sides validated against the six names; `[assumed]`, the SPECS does not define the shape and a remap between generic inputs is the safe reading, since it cannot name an action the views did not offer), `[views] enabled` (a list of names; an unknown name is a warning, never an error, because a plugin may be uninstalled), `[plugins.<name>]` (a free table of strings, numbers, booleans and lists of them, checked to be TOML-serializable and at most 64 KiB in all). **An unknown key anywhere else is an error naming the key**: a typo in a config that controls inputs must not pass silently.
- **`[bindings]` must be one-to-one.** Two physical inputs mapped to the same target are an error naming both (two controls that both mean `key1` would both mean "allow"); an input left out acts as itself, and a target no input maps to is allowed only when that target's own input is mapped elsewhere, so the result is always a permutation of the six inputs. Setup (FN-10) only writes permutations.
- **The schema is extended by later issues and the unknown-key error stays.** FN-16 adds `[sources]` (`decide`, `observe`), FN-13 adds `[usage]`, and FN-14 fixes what `rotation` means (`0` landscape, `90` portrait, `180` landscape flipped, `270` portrait flipped; default `0`). Each of those issues extends `config.py` with its own table, defaults and tests; nothing here accepts a key that no issue defines.
- **Precedence**: an environment variable beats the file for the settings that have one today (`AGENT_DESK_LOCALE`, `AGENT_DESK_WEB_PORT` stay env-only), and the file beats the defaults. Tests build the config from `AGENT_DESK_CONFIG`.
- **The file is trusted input and is checked like it**: it must be a regular file owned by the user and not writable by group or others, or it is refused with a message (a config another user can write could remap the pad). Written atomically with mode `0600`.
- **`ConfigStore` holds the last valid config.** `ConfigStore(path)` has `current`, `error`, and `poll() -> bool`. `poll` compares `(st_dev, st_ino, st_mtime_ns, st_size)` with the last read, reloads on a difference, and **keeps `current` when the new file is invalid**, recording `error` and logging a fixed text once per distinct failure. No new dependency and no filesystem-event library: the daemon polls once a second, which is cheap and works the same everywhere.
- **What the daemon applies live in this issue**: the device selection (the driver re-matches), the bindings remap (a sink wrapper between the driver and the host that maps `event.input`), and nothing else. `locale`, `rotation`, `views.enabled` and `plugins` are stored, validated, published on `daemon.config` and logged as "config reloaded"; the issues that consume them (FN-13, FN-14, FN-16) apply them, because only they know what a change means. This is stated in the README so nobody expects a rotation change to move a screen yet.
- **Hot-plug** falls out of the driver change: unplug fires `on_detach`, the matched device disappears, the driver logs "input device disconnected", and the next attach of any device runs the matching again. The virtual display is untouched because it is not a driver of this kind.
- **`agent-desk devices`** prints one block per driver (`input` and `display` groups), one line per candidate: identity (`1189:8890`), serial or `-`, location only when the identity needs it to be told apart, the name, and the status with its note, all through the catalogs. Exit 0 when it listed (even if empty), 1 on a config error. A driver that fails to load or enumerate prints one fixed line and does not stop the others.

## Files to Create
| File | Purpose |
|------|---------|
| `src/agent_desk/core/devices.py` | `Identity`, `DeviceInfo`, `Candidate`, `Match`, `match()`, `DeviceLister` Protocol, hex parse and format |
| `src/agent_desk/config.py` | `Config` and its parts, `load`, `dump`, `ConfigError`, `ConfigStore` |
| `tests/test_device_match.py` | The matching rule over fixtures, the parse and format of identities |
| `tests/test_config.py` | Valid and invalid files, precedence, permissions, atomic write, round trip |
| `tests/test_config_reload.py` | `ConfigStore.poll` and the daemon applying a reload |
| `tests/test_devices_cli.py` | The `devices` output with fake drivers (golden strings), errors, exit codes |

### core/devices.py
- Pure and stdlib only. Pattern to copy: `src/agent_desk/core/inputs.py` (frozen slotted dataclasses and Protocols with a short docstring that states the contract). `Identity.parse("1189:8890")` and `Identity.format()` use `fullmatch`; serials are kept as given, printed through the same `sanitize` the views use (a serial comes from a device).

### config.py
- Pattern to copy: `src/agent_desk/displays/virtual/session.py` for the file checks and the atomic `0600` write, and `src/agent_desk/paths.py` for the environment handling (takes an `env` mapping so tests never read the real one). Validation functions are small and named by what they check; messages come from the catalogs with `{path}`, `{key}`, `{detail}` placeholders. `dump(config) -> bytes` writes only what differs from the defaults plus the devices, so a file the user edited by hand is not drowned in defaults.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/inputs/ch57x/driver.py` | `DeviceInfo`-aware callbacks, the present-device set, the selection, `candidates()`, delivery only from the matched device, `select(identity | None)` |
| `src/agent_desk/inputs/ch57x/iokit.py` | Read the four properties per device, map interfaces to one device, pass the device id with each value, `enumerate()` |
| `src/agent_desk/inputs/ch57x/__main__.py` | The debug tool prints the device identity on attach |
| `src/agent_desk/daemon/server.py` | `config_path` argument, `ConfigStore`, a poll task every second, apply the selection and the bindings remap, fixed-text logs, stop the task first on shutdown |
| `src/agent_desk/cli.py` | The `devices` handler; `tests/test_cli.py`: remove `["devices"]` from the stub parametrization |
| `src/agent_desk/messages/{en,pt-BR,es}.json` | The `devices.*` and `config.*` keys (header, columns, statuses, notes, each error) |
| `tests/test_ch57x_driver.py`, `tests/test_ch57x_iokit.py`, `tests/test_input_daemon.py` | Adapt to the new callbacks and add the matching cases |
| `README.md` | A "Configuration" section: the file, every key, the precedence, what a reload applies today, the permission rule |
| `issues/_index.md` | FN-08 `todo` to `planned` (done by the planner), then `done` |

Do not touch the views, the host, the virtual display, `ViewState` or the theme.

## Data Requirements
- The config file only. No migration and nothing outside `~/.config/agent-desk/config.toml` (or `AGENT_DESK_CONFIG`).

## Testing Strategy
- `tests/test_device_match.py`: the same pad on another port still matches (same vendor, product, no serial, new location); two identical pads with a stored location are told apart; two identical pads and a moved location are `ambiguous` and match nothing; with a serial two identical models are told apart without a location; a different product is never a match; no present device is `missing`; the hex parser accepts `1189:8890` and refuses `1189:889`, `1189:8890\n`, uppercase if the rule is lowercase, and an empty string. A parametrized table drives the cases.
- `tests/test_config.py`: a minimal valid file; every section; an unknown key names the key; a wrong type names the key and the expected type; a syntax error carries the line; `rotation` outside the four values; `bindings` with an unknown input on either side; a plugin table over 64 KiB; a file owned by another user, a group-writable file and a symlink are refused; a round trip (`load(dump(c)) == c`); the atomic write leaves no temp file after a failure; `AGENT_DESK_CONFIG` selects the file.
- `tests/test_config_reload.py`: `poll()` is false when nothing changed; true after an edit; an invalid edit keeps `current` and sets `error`; a fixed edit clears it; replacing the file by `os.replace` is noticed (same size, new inode); a daemon with a fake driver re-selects after a valid edit and keeps the old selection after an invalid one, and the bindings remap changes what reaches the host.
- `tests/test_devices_cli.py`: golden strings for two fake drivers (one with a selected device, one with an unsupported one and a note), an empty driver, a driver that raises on `candidates()` (one fixed line, the other driver still listed), a config error (exit 1), and the three locales.
- Driver tests with the fake backend: a second identical pad never delivers; unplug and replug of the selected pad delivers again; selecting another identity switches live; no selection with one pad behaves as before.
- Hostile input: a device serial with control, bidi and 10,000 characters, and a plugin table with such strings, never break `devices` output or the log (the log carries no serial or location).
- Mutation pass (throwaway runner as in FN-07 and FN-02): remove each matching step, the ambiguity refusal, the permission check, the keep-last-valid rule, the unknown-key error, the inode in the change detection and the remap; each must break a test.

## Implementation Order
1. **Spike on the real pad (riskiest first).** A throwaway script that, through `iokit.py`, prints for each attached HID interface the four properties and the pointer the value callback reports for a key press, and checks that the pointer the value callback gives is the same one the attach callback gave (or that the element's device is). Record: whether `SerialNumber` is absent for this pad, the `LocationID` and how it changes on another port, and that the three interfaces share a location. **If the value callback cannot be tied to its device, stop and report**: the plan then falls back to one manager per matched device. Write the result into this issue under "Spike result".
2. `core/devices.py` and `tests/test_device_match.py` until green; commit.
3. `config.py`, the catalog keys, `tests/test_config.py`; commit.
4. `HidBackend` and driver changes (`DeviceInfo`, selection, `candidates()`), the IOKit implementation, adapting the existing driver tests; commit.
5. `ConfigStore` poll, the daemon wiring, the bindings remap; `tests/test_config_reload.py` and the daemon test; commit.
6. The `devices` handler and `tests/test_devices_cli.py`; README.
7. Manual check on the pad: `agent-desk devices` lists it as `available` and, once selected in a hand-written config, as `selected`; move the cable to another port and it is still selected; unplug and replug while `agent-desk run` is up and it keeps answering; edit the config while it runs (valid, then invalid) and check the log text.
8. Mutation pass, `make check` once, `uv run mypy --strict --platform linux src tests`.

## Security Considerations
- The config can change which device is listened to and how inputs are remapped, so it is checked as trusted input: a regular file, owned by the user, not group or other writable, refused otherwise. Writing is atomic and `0600`.
- An ambiguous match listens to nothing. A second pad plugged in later can never take over the selected one's role.
- Everything that comes from a device (serial, name) or from a plugin table is sanitized before it is printed and never reaches a log line. Logs carry fixed texts only.
- The bindings remap can only produce a `GenericInput` the engine already accepts; it cannot name an action or a request, and the host's rule that a key acts only on a request a display accepted a frame for is unchanged.
- No network, no secret. Plugin settings are plain data; a plugin that needs a secret reads its own environment variable (FN-16 documents it).

## Pattern to Copy
- `src/agent_desk/displays/virtual/session.py` for a private file written atomically and read back with checks, `src/agent_desk/core/inputs.py` for contracts, `tests/test_input_daemon.py` for the daemon tests with fake drivers, and `tests/test_web_open.py` for the file-permission and ownership cases.

## Verification
- Command: `check` is green (lint, `mypy --strict src tests`, pytest, `uv build`), plus `uv run mypy --strict --platform linux src tests`; at least 60 new tests.
- Command: `AGENT_DESK_CONFIG=/nonexistent uv run agent-desk devices` exits 0 and lists the pad when it is plugged in (`1189:8890`, `available`).
- Command: with a hand-written config selecting `id = "1189:8890"`, the same command shows the pad as `selected`; with `id = "1189:8891"` it shows it as `available` and exits 0; with an unknown key it exits 1 and names the key.
- Command: `uv run pytest tests/test_device_match.py tests/test_config.py tests/test_config_reload.py tests/test_devices_cli.py -q` passes.
- Manual check: the steps in order 7 above, on the real pad.

## Out of Scope
- `agent-desk setup` and the "press a key to pick the pad" flow (FN-10), `remap` (FN-09), the Turing display's enumeration and rotation (FN-14), and applying `locale`, `rotation`, `views.enabled` and `plugins` at runtime (their own issues).
- A filesystem-event library, a config GUI, a TOML comment-preserving writer, environment variables for the new keys, and any device that is not the CH57x pad.
- Storing a port path, a registry id or a bsd name for any reason.

## Spike result
Measured on the real pad (`1189:8890`) through a throwaway script on top of `iokit.py`, on an M1 Mac with macOS 27.2:

- The pad shows up as three HID interfaces (primary usage page 1, usages 6, 6 and 2). All three report `VendorID` 0x1189 and `ProductID` 0x8890 and the same `LocationID`.
- `SerialNumber`, `Product` and `Manufacturer` are absent on every interface. The only identity the pad gives is VID:PID plus the location.
- `LocationID` follows the port: 0x01100000 on one port, 0x00100000 on the other. A stored location would go stale the first time the cable moves, which is why it is stored only to tell two identical pads apart.
- The value callback can be tied to its device: its `sender` argument is the device pointer that the attach callback reported for that interface, and `IOHIDElementGetDevice` on the value's element returns the same pointer. Every key press and knob value came from one interface (usage page 7), so the other two stay silent. The plan stands, with no fallback to one manager per device.

## Execution notes
- `enumerate()` reads `IOHIDManagerCopyDevices` from a manager that is never opened or scheduled, instead of starting one and waiting 0.3 s for attach callbacks. Measured on the pad: one entry, 4 ms, no thread. It also means listing does not need the manager open.
- Device text (serial, name) and config keys are escaped with the `safe_text.visible` helper added by FN-11, not with the view `sanitize`, which needs a font and is meant for drawing.
- The `Daemon` reads a config only when it is given `config_path`; `agent-desk run` passes `paths.config_file()`. Tests that build a `Daemon` without one never read the owner's real file.
- `run` prints a different line when the file is invalid at start ("running with the default settings") than on a reload ("the previous settings stay in use").
- macOS on Apple silicon asks the owner to allow the accessory every time the pad is plugged in, so the hot-plug check includes that click. The README says so.
- Manual check, on the real pad through the real daemon with INFO logs on: the selected pad answered; a valid edit swapping `key1` and `key2` was applied within a second ("config reloaded", the left key arrived as `key2`); an invalid edit was refused with the key named on stderr and the swap stayed in effect; unplugging and replugging on another port (location 0x01100000 to 0x00100000) logged "disconnected" and "connected" and the key answered again with no restart.
- Mutation pass: 23 mutations over the matching steps, the id parser, the unknown-key error, the file checks, the one-to-one bindings, the plugin cap, keep-last-valid, the inode in the change detection, the once-per-failure log, the ambiguity refusal, delivery from the matched device only, the permission note, the remap and the selection in the daemon, and the CLI going on after a failing driver. All 23 broke a test.

## Checkpoint
- `Checkpoint: nao`. The spike in step 1 is a feasibility check, not a contract decision; the one thing that would change the design (a value that cannot be tied to its device) is reported at that step.
