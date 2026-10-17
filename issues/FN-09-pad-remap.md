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
- [ ] Manual check on real hardware: after `remap`, nothing happens on the Mac when pressing any control, and all six inputs arrive
- [ ] `make check` green

## Dependencies
- FN-02
