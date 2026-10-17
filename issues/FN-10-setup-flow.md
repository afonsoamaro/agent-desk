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
