# [FN-25] Printable file for the desk enclosure

## Type
Functional. Off the software track: nothing in `src/` changes.

## Description
Turn the drawing approved in PP-06 into files the owner can print on a Snapmaker U1, sized from the real parts instead of estimates.

## Blocked by these measurements
With a caliper, in millimeters, facing the front of each part:
- [ ] Pad: total height with the keycaps, and with the knob
- [ ] Pad: knob diameter
- [ ] Pad: distance from the left edge to the center of the USB port, and from the bottom of the case to that center
- [ ] Screen: distance from the left edge to the center of the USB port, with the port facing down, and from the back of the case to that center
- [ ] Screen: width of the four borders around the lit area, with the port facing down
- [ ] Both plugs: width, thickness, and how far they stick out when plugged in, up to where the cable bends
- [ ] Both cables: diameter

## What to do
1. Put the measurements in the model and check the paths, the lit area and the stability again.
2. Add a printed snap to the rear cover and to the front bar, so the box can be lifted by the cover.
3. Thicken the bezel edge (1.5 mm) and the ribs of the front bar (1.2 mm) to at least 2 mm.
4. Make small test pieces for the snap and the sliding fit, to print before the whole body.
5. Export the print files and version them here, with the model's source.

## Acceptance Criteria
- [ ] No fit depends on a dimension still marked as estimated
- [ ] The test pieces are printed, and the owner confirms the snap and the sliding fit
- [ ] The cover and the bar stay on when the box is lifted by the cover, and open without tools
- [ ] No printed wall is under 2 mm
- [ ] The three parts print on the U1 without supports, the front bar in a darker beige
- [ ] The screen and the pad go in and come out with their plugs on, in the printed box
- [ ] The files and the print settings are in the repository
- [ ] With the screen mounted port down, the picture is upright and the reserved area covers the blemish (`rotation = 180`, and the corner that matches it)

## Out of Scope
- Changes to the software, the screen or the pad

## Dependencies
- PP-06
