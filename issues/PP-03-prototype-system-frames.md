# [PP-03] Prototype: system frames (setup, missing device, error)

## Type
Prototype (visual only)

## Description
Frames the engine shows outside any view: during setup, when a device is missing and when a view fails. Rendered with mock data.

## Visual Elements
- Setup test frame: large "Is this the screen you want? 1 YES · 2 NO", an arrow pointing to the top edge, and the orientation name, so the user can tell if rotation is right.
- Setup key prompt: "Press any key on the pad you want to use".
- Device missing banner: a one-line overlay at the top ("Pad disconnected · reconnect it anywhere") that does not hide the active view.
- View error frame: the view name, "This view failed and was disabled", a short error id; the strip shows the knob hint so the user can move on.
- Boot frame: product name and version, shown for under a second at start.

## Layout Notes
- Same theme and binding strip as PP-01.
- The setup test frame is legible from a meter away (large type).

## Mock Data
- Orientation names: landscape, portrait, landscape (flipped), portrait (flipped).
- Error id: `view:usage#a3f9`.

## Acceptance Criteria
- [ ] Preview command renders every frame above to PNG, both orientations
- [ ] The missing-device banner composes on top of a PP-01 frame without hiding the command
- [ ] All strings from the message files

## Dependencies
- PP-01
