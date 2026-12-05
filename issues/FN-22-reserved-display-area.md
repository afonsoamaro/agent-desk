# [FN-22] Reserved area: keep information off a damaged part of the screen

## Type
Functional

## Description
A cheap screen can come with a dead or stained spot. The Turing 3.5" unit used for FN-14 has a blemish at one corner of the panel. In landscape with the USB plug on top (`rotation = 0`) it covers the bottom-right corner, which is where the approval view draws the end of its footer ("semana", "próximo"). Rotating the screen moves the blemish but does not make it harmless: with the plug at the bottom (`rotation = 180`) it lands on the top-left corner, where the approval view draws "1 de 1" and the project name.

`[display] rotation` already lets the owner pick the mounting, so the cable can come out on whichever side suits the desk. Measured on the real screen in FN-14 (the 180 row confirmed by the owner on 2026-12-05, the portrait rows derived from the native orientation measured in the spike):

| `rotation` | Orientation | USB plug | Blemish on this unit |
|---|---|---|---|
| 0 | landscape | top | bottom-right |
| 180 | landscape, flipped | bottom | top-left |
| 90 | portrait | right | bottom-left |
| 270 | portrait, flipped | left | top-right |

What is missing is a way to say "this part of the panel is unusable" so every frame keeps its information out of it, whatever the rotation.

## Requirements
- A config setting for a reserved area of a physical display, stored in the panel's own terms, so it stays on the same physical spot when `rotation` changes `[assumed]`: the defect belongs to the glass, not to the frame. Its shape (a named corner with a size, or a rectangle) is a planning decision.
- The host composes frames for that display with the reserved area mapped into the frame's coordinates. Every view (approval, usage, system frames, the quota indicator) keeps text, key labels and indicators out of it and fills it with the background. Layouts reflow; nothing is just painted over.
- The virtual display has no reserved area and renders exactly as today.
- Config validation refuses a reserved area that leaves too little room for the approval view to show a request with its three key labels (the limit is a planning decision), with a message that names the key.
- A reload applies a new reserved area at once, like `rotation`.
- Setup can show the reserved area on the test frame, so the owner sees where it falls before saving `[assumed]`.
- The README documents the table above (rotation by plug side) next to `[display] rotation`, and the new setting.

## Acceptance Criteria
- [ ] For each of the four rotations, with a reserved corner, every view renders no foreground pixel inside the mapped area (tests on the rendered images)
- [ ] The same views without a reserved area render the same pixels as before (golden comparison)
- [ ] A reserved area that is too large is refused by config validation with the key named
- [ ] A reload that changes the reserved area redraws the physical display with a whole frame
- [ ] Manual check on the Turing screen at rotations 0 and 180: no information under the blemish
- [ ] `make check` green

## Dependencies
- FN-06, FN-10, FN-14
