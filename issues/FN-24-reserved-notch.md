# [FN-24] Reserved area as a notch: give up only the corner, not a whole band

## Type
Functional

## Description
FN-22 keeps information off a damaged spot by dropping the whole band of rows or columns that holds it, so the content stays a rectangle. On the real Turing unit the blemish sits a little above the bottom-right corner, roughly 90 by 100 pixels at `rotation = 0`. Covering it costs either the 100 bottom rows (more than the approval view can spare) or a full-height strip of columns on the right, and the owner judged every strip wide enough to clear the spot as too much lost screen. A second, smaller spot at the top-right corner does not get in the way.

What the owner wants is the corner only: the frame keeps its full width and height and every view draws around a rectangular notch at the reserved corner.

## Requirements
- `[display.reserved]` keeps its meaning (a corner and a size, in the panel's own terms at `rotation = 0`). The frame no longer drops a band: views get the full frame plus the notch box in frame coordinates, after the rotation mapping FN-22 already does.
- Every view (approval, usage, system frames, the quota indicator and the key strip) keeps text, labels and indicators out of the notch and lays out around it. Typical cases: a right-aligned hint or percentage moves left of the notch or to another row; a line that would cross the notch is shortened or wrapped.
- Nothing is painted over: the notch shows only the background.
- Config validation keeps refusing an area that leaves the approval view unable to show a request with its three key labels, now judged on the notched layout; the limit is a planning decision.
- The virtual display has no reserved area and renders exactly as today. A frame without a reserved area renders the same pixels as before.
- The README section on the reserved area describes the notch instead of the dropped band.

## Acceptance Criteria
- [ ] For each of the four rotations, with a reserved corner, every view renders no foreground pixel inside the notch (tests on the rendered images)
- [ ] The same views without a reserved area render the same pixels as before (golden comparison)
- [ ] A frame with a reserved corner keeps content in the rows and columns outside the notch (test: foreground pixels exist both left of and above the notch)
- [ ] A reserved area that is too large is refused by config validation with the key named
- [ ] Manual check on the Turing screen at rotation 0 with the measured blemish: no information over it, and no band of the screen left empty
- [ ] `make check` green

## Dependencies
- FN-22
