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
- [ ] Decision record written, with the alternative and why it lost
- [ ] Manual check on real hardware: all six controls arrive as generic inputs with the remapped map and with the factory map
- [ ] No root, no seize, no `hidapi` on macOS
- [ ] Missing permission produces the actionable error (unit-tested by injecting the access check)
- [ ] Usage-to-input mapping and debounce covered by unit tests that run on any OS
- [ ] macOS-only code is skipped cleanly on non-macOS CI
- [ ] `make check` green

## Dependencies
- FN-01

## Checkpoint
sim, after the decision record: the choice shapes packaging and the service installer.
