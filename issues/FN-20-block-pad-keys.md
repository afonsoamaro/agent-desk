# [FN-20] Block the pad's keys before they reach the focused app

## Type
Functional · hardware

## Description
After `agent-desk remap` (FN-09) the pad sends F13, F16 to F20, which macOS does not bind to media, volume or brightness. The key events still reach the app in focus, because a shared IOKit read does not stop them: during FN-09's spike Notes marked the open note as edited on every press, and iTerm2 received an escape sequence for each key (F20 arrives as Ctrl+P, which the shell reads as "previous line"). On the approval flow that means pressing key 3 to cancel can also move Claude Code's prompt history.

The same spike found a way out without root: a per-device `UserKeyMapping` set through the HID event system (`hidutil property --matching '{"VendorID":0x1189,"ProductID":0x8890}' --set '{"UserKeyMapping":[...]}'`, each of the six usages mapped to `0x700000000`). With it, `cat -v` showed nothing, Notes no longer marked the note, and the daemon's IOKit reader still received all six controls. The mapping does not survive a replug: the pad comes back with new registry ids and no mapping.

## Requirements
- While the daemon reads a pad, that pad's six agent-desk keys are mapped to no key in the HID event system, so no app receives them. The daemon applies the mapping when the selected pad attaches (FN-08's attach) and again after every replug.
- Only the selected pad is touched: match by its full identity (VID, PID and, with two identical pads, `LocationID`), never every keyboard. Another keyboard plugged in keeps working.
- When the daemon stops, or the pad is no longer the selected one, the mapping is cleared, so no system state outlives the daemon.
- No root and no sudo. Whether to call `hidutil` (with the same safe-executable and fixed-argv rules as FN-09's tool wrapper) or the event system API through ctypes is decided in the plan.
- A pad on the factory map is out of scope unless the plan shows that a consumer-page `UserKeyMapping` works the same way (not tested yet).
- `agent-desk remap` stops saying that the keys still reach the focused app once the daemon blocks them, and its check keeps working (it runs with the daemon stopped).

## Scenarios
- Happy path: daemon running, the pad pressed in Notes and in iTerm2: nothing happens, the approval view gets every input.
- Replug: unplug and plug the pad (accepting the accessory prompt): the mapping is back before the first press.
- Stop: Ctrl+C on `agent-desk run`: `hidutil property --matching ... --get UserKeyMapping` shows no mapping.
- Two pads: only the selected one is mapped.
- Error: the mapping cannot be set: the daemon logs it once and keeps reading the pad.

## Acceptance Criteria
- [ ] With the daemon running, pressing every control in a text editor and in a terminal changes nothing there, and all six inputs reach the daemon (manual check on the pad)
- [ ] After a replug the mapping is applied again without a restart
- [ ] After the daemon stops no `UserKeyMapping` is left on the pad
- [ ] Another keyboard is never mapped (test with a fake event system)
- [ ] `make check` green

## Dependencies
- FN-08, FN-09

---

# Implementation Plan

## Prerequisites
- FN-08 and FN-09 are done (`issues/_index.md`).
- Branch `feat/FN-20-block-pad-keys` from `main`; the machines row for FN-20 is pushed to the config repo.
- The pad plugged in and remapped to the agent-desk map for step 1 and for the manual check (the owner accepts the accessory prompt).

## Priorities
1. Never map any device other than the selected pad (another keyboard, a twin pad on another port).
2. The daemon keeps reading the pad whatever happens to the mapping: a failure to block is logged, never raised into the driver.
3. No system state left behind by a clean stop.
4. The acceptance criteria as written.

## Reusable Code Found
- `src/agent_desk/inputs/ch57x/tool.py`: `Runner` protocol, `run_process` (fixed argv, own session, timeout reported not raised, Ctrl+C lets the child finish), `CompletedRun`. Reuse both for `hidutil`; do not write a second subprocess helper.
- `src/agent_desk/inputs/ch57x/maps.py`: `AGENT_DESK.expected()` gives `(control, page, usage)` for the six controls; the blocked usages come from it, not from a new table.
- `src/agent_desk/inputs/ch57x/usages.py`: `VENDOR_ID`, `PRODUCT_ID`.
- `src/agent_desk/inputs/ch57x/driver.py`: `Ch57xDriver._rematch` already computes the one active pad (selection, ambiguity, replug); `_attached`/`_detached` run on the loop thread; `stop()`.
- `src/agent_desk/inputs/ch57x/__init__.py` `create_driver`: where the macOS pieces are wired.
- `src/agent_desk/core/devices.py`: `Identity` (vendor, product, serial, location), `DeviceInfo`.
- Tests: `tests/ch57x_helpers.py` (`FakeBackend`, `PAD`, `TWIN`, `PORT_A/B/C`), `tests/test_ch57x_driver.py` (loop-thread delivery, replug, two pads), `tests/test_ch57x_tool.py` (fake `Runner`), `tests/test_input_daemon.py:135` (daemon stop stops every driver).

## Knowledge Registry
- Relied on: `~/.claude/knowledge/macos.md`, entry "Tecla de pad lida em modo compartilhado ainda chega ao app em foco; `hidutil` `UserKeyMapping` por aparelho bloqueia sem root e o IOKit continua lendo" (the mapping, `0x700000000` as destination, no sudo, lost on replug, clear with `[]`), and "iTerm2 manda F13–F20 como sequências com Shift, e o F20 como Ctrl+P".
- Implementers of `block.py` and its tests read `~/Code/afonsoamaro/.claude/knowledge/python-runtime.md` (the `subprocess`/Ctrl+C entry, `sys.platform` and mypy).
- Measured while planning (2026-12-09, macOS 27, no pad plugged in): `hidutil property --matching` accepts decimal numbers and `LocationID`; when nothing matches it exits 0 and prints nothing. So the exit code never proves the mapping took: the plan confirms with `--get`. Becomes a registry entry once step 1 confirms the `--get` output with the pad.

## Architecture Decisions
- **`/usr/bin/hidutil`, not the event system API through ctypes.** It is the path the FN-09 spike validated on the hardware, it needs no CF array building, and the argv is fully fixed. The path is absolute (never from `PATH`), and the guard refuses to run it unless it is a regular file owned by root and not writable by group or others (`os.stat`), logging once.
- **Argv built only from integers.** `--matching` is `json.dumps` of `{"VendorID": int, "ProductID": int}` plus `"LocationID": int` when the identity has a location and `"SerialNumber": str` only when it has a serial (the CH57x has none; a serial comes from IOKit and is passed as a JSON string, never into a shell). `--set` is `json.dumps({"UserKeyMapping": [...]})` with each source `(page << 32) | usage` from `AGENT_DESK.expected()` and destination `0x700000000`. Clearing is `{"UserKeyMapping": []}`.
- **The identity mapped is the attached device's own** (`DeviceInfo.identity`, which carries the `LocationID` IOKit read), not the configured selection. So a pad selected by VID:PID alone is still matched by its port, and a twin on another port is never touched.
- **A `KeyGuard` with one worker thread** owns every `hidutil` call, so the loop thread never waits on a subprocess. The driver tells it the desired state; the worker applies requests in order (FIFO queue): `block(identity)` clears the previously blocked identity when it differs, sets the mapping, then confirms with `--get UserKeyMapping`; `clear()` clears the blocked identity. `close(timeout=3.0)` queues a clear, waits for the worker and stops it.
- **When the driver calls it:** in `_rematch`, compute `target` = identity of the active pad or `None`. Call `guard.block(target)` when `target` differs from the last one sent, and also from `_attached` when the attached device becomes the active one (a replug of the same pad has the same identity but lost its mapping). Call `guard.clear()` when `target` becomes `None`. `stop()` calls `guard.close()` after `backend.stop()`.
- **Failure:** any non-zero exit, timeout, unsafe executable, or a `--get` that does not show the mapping on every matched service logs one warning with fixed text (`"could not block the pad's keys; they still reach the app in focus"`), once until a block succeeds again. The guard never raises to the driver.
- **Limit, documented:** a daemon killed with SIGKILL (or a crash) leaves the mapping until the pad is replugged. Clearing stale mappings at start is out of scope: it would mean touching pads that are not the selected one.
- **Factory map:** not blocked (consumer-page mappings are untested). The guard maps the six keyboard usages only; on a pad with the factory map the mapping is harmless and the keys behave as today.
- **`create_driver`** builds `HidutilGuard(run_process)` and passes it as `Ch57xDriver(..., guard=...)`. The parameter defaults to `None` (no blocking), so every existing driver test runs unchanged.

## Files to Create
| File | Purpose |
|------|---------|
| `src/agent_desk/inputs/ch57x/block.py` | `KeyGuard` protocol, `HidutilGuard`, `matching_json(identity)`, `mapping_json(block: bool)`, `is_blocked(output)`. |
| `tests/test_ch57x_block.py` | Argv, matching, worker order, failure logging, safe-executable check. |
| `tests/fixtures/hidutil/` | `get-blocked.txt` and `get-cleared.txt`, the real `--get UserKeyMapping` output captured in step 1. |

### src/agent_desk/inputs/ch57x/block.py
- Module docstring in the style of `tool.py`: why the mapping exists, that it is per device and lost on replug, and the SIGKILL limit.
- `HIDUTIL = Path("/usr/bin/hidutil")`, `TIMEOUT = 5.0`, `NO_KEY = 0x700000000`.
- `class KeyGuard(Protocol)`: `block(self, identity: Identity) -> None`, `clear(self) -> None`, `close(self, timeout: float = 3.0) -> None`. All three return at once except `close`.
- `matching_json(identity) -> str` and `mapping_json(block: bool) -> str`: pure, `json.dumps(..., separators=(",", ":"))`.
- `is_blocked(output: str) -> bool`: true when the output has at least one service row and every row lists the six keys mapped to no key. Measured in step 1: a cleared mapping reads back as an empty list, not `(null)`. Written against the fixtures from step 1, not from memory.
- `class HidutilGuard`: `__init__(self, run: Runner = run_process, executable: Path = HIDUTIL, check: Callable[[Path], bool] = safe_executable)`. A `queue.SimpleQueue` and one daemon thread started lazily on the first request. `safe_executable(path)`: regular file, `st_uid == 0`, `st_mode & 0o022 == 0`.
- Each call: `run([str(executable), "property", "--matching", matching_json(identity), "--set", mapping_json(True)], b"", TIMEOUT)`, then the `--get UserKeyMapping` call with the same matching, `is_blocked(output)`.

### tests/test_ch57x_block.py
- Copy the fake `Runner` style of `tests/test_ch57x_tool.py`. The fake records every argv and answers from the fixtures.
- See Testing Strategy.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/inputs/ch57x/driver.py` | `guard: KeyGuard \| None = None` in `__init__`; `_blocked: Identity \| None`; calls in `_rematch`, `_attached`, `stop`. |
| `src/agent_desk/inputs/ch57x/__init__.py` | `create_driver` passes `HidutilGuard()`. |
| `src/agent_desk/remap.py:325` | Say the new message key. |
| `src/agent_desk/messages/en.json`, `pt-BR.json`, `es.json` | Replace `remap.keysStillReachApps` with `remap.keysBlockedWhileRunning`: "While agent-desk runs it keeps these keys from reaching the app in focus. With it stopped, they arrive as F keys." (translated). |
| `tests/test_ch57x_driver.py` | New cases with a fake guard. |
| `tests/test_remap.py` | Update the case that asserts the old message. |
| `README.md:170` | Replace the "keys still reach the focused app" bullet: the daemon blocks them while it runs, only on the selected pad, without root; they reach apps while it is stopped (setup, remap) and after a SIGKILL until the pad is replugged. |

### src/agent_desk/inputs/ch57x/driver.py
- Keep the backend thread untouched. All guard calls happen on the loop thread, in `_rematch` and `_attached` (see Architecture Decisions); `stop()` calls `self._guard.close()` after `self._backend.stop()`, and resets `_blocked` to `None`.
- Never call the guard from `candidates()`.

## Data Requirements
- None.

## Testing Strategy
- `tests/test_ch57x_block.py`:
  - `matching_json(PAD.identity)` is exactly `{"VendorID":4489,"ProductID":34960,"LocationID":<PORT_A>}`; without a location there is no `LocationID` key.
  - `mapping_json(True)` lists the six sources from `AGENT_DESK.expected()` (`0x700000068` etc.), all to `0x700000000`; `mapping_json(False)` is `{"UserKeyMapping":[]}`.
  - The argv starts with `/usr/bin/hidutil`, has exactly the elements above, and stdin is empty.
  - `block(PAD)` then `block(TWIN)`: the worker clears PAD before setting TWIN; the order of argv is set, get, clear, set, get.
  - `close()` after `block(PAD)` clears PAD and returns within its timeout; a hung runner makes `close` return after the timeout.
  - A runner that exits non-zero, times out, or a `--get` showing `(null)`: one warning (caplog), and a second failure in a row logs nothing new; a success then a failure logs again.
  - An executable that is not root-owned or is group-writable is never run (the fake runner records no call), one warning.
  - `is_blocked` on both fixtures.
- `tests/test_ch57x_driver.py` (fake guard recording calls):
  - The only pad attaches: `block(PAD.identity)`.
  - Two identical pads with `PAD` selected by location: only `PAD.identity` is ever blocked; `TWIN` never appears. With no selection and two pads: nothing blocked.
  - A pad of another model, or a selection that matches nothing: nothing blocked (this is the "another keyboard is never mapped" criterion).
  - Unplug and replug of the active pad: `clear()` on unplug, `block(PAD.identity)` again on replug, without a restart.
  - Selecting another identity live: `block` with the new one.
  - `stop()`: `close()` called once; stop twice calls it once.
  - A guard whose `block` raises still lets the next key press reach the sink.
- `tests/test_remap.py`: the new message key.

## Implementation Order
1. **Spike with the pad (riskiest):** plug the pad, run by hand `hidutil property --matching '{"VendorID":4489,"ProductID":34960,"LocationID":<location from hidutil list>}' --set <mapping_json(True)>`, then `--get UserKeyMapping`, save the output to `tests/fixtures/hidutil/get-blocked.txt`; clear with `[]`, save `--get` to `get-cleared.txt`. Confirm `cat -v` shows nothing for the six controls while blocked. If `LocationID` in `--matching` does not match the pad, stop and report: the identity plan needs changing.
2. `block.py` and `tests/test_ch57x_block.py`.
3. Driver changes and driver tests.
4. `create_driver` wiring.
5. Remap message in the three catalogs, `remap.py`, `tests/test_remap.py`.
6. README.
7. `make check`, then the manual check.

## Security Considerations
- Absolute path to a root-owned system binary, checked before each run; no `PATH` lookup, no shell, no text from config or user in the argv (identity values are integers read from IOKit; a serial would go inside a JSON string).
- Fixed-text log lines only.
- The mapping is scoped to one device by `--matching`; the tests prove no argv ever matches without `VendorID`, `ProductID` and (when known) `LocationID`.

## Pattern to Copy
- `src/agent_desk/inputs/ch57x/tool.py`: module docstring, `Runner` injection, result handling.
- `tests/test_ch57x_tool.py`: fake runner.
- `tests/test_ch57x_driver.py:163` (replug) and `:233` (two pads) for the driver cases.

## Verification
- Command: `uv run pytest tests/test_ch57x_block.py tests/test_ch57x_driver.py tests/test_remap.py tests/test_input_daemon.py -q` (all pass), then `make check`.
- Manual check (owner, on the pad, daemon running from this branch):
  - Notes and iTerm2 in focus, press all six controls: nothing changes in either; the approval view gets every input.
  - Unplug and replug (accept the prompt): `hidutil property --matching '{"VendorID":4489,"ProductID":34960}' --get UserKeyMapping` shows the mapping before the first press.
  - Ctrl+C on `agent-desk run`: the same `--get` shows no mapping: an empty list, `(` and `)`.
- Acceptance criteria and their measurer: text editor and terminal (manual check); replug (driver test plus manual); nothing left after stop (block test `close`, driver test, manual `--get`); another keyboard never mapped (driver tests with the fake guard and the argv test); `make check`.
- Done when: `make check` green, verify-it at 75 or more without veto; the delivery carries the check counts per step, the verify-it report and the owner's answer on the manual check (or "pending").

## Out of Scope
- Blocking the factory (consumer-page) map.
- Clearing mappings left by a killed daemon at start, or any pad other than the selected one.
- The event system API through ctypes.
- Changes to setup or remap flows beyond the one message (they run with the daemon stopped).
- FN-21, FN-22 leftovers, any change to the host or views.

## Checkpoint
- `Checkpoint: nao`
