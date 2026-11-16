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
