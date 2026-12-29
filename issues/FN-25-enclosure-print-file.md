# [FN-25] Printable file for the desk enclosure

## Type
Functional. Off the software track: nothing in `src/` changes.

## Description
Turn the drawing approved in PP-06 into files the owner can print on a Snapmaker U1, sized from the real parts instead of estimates.

## Measurements
From the owner, with a caliper (2026-12-29), in millimeters, facing the front of each part:

| Part | Measured |
|---|---|
| Pad, tallest point | 28.5 |
| Pad, knob diameter | 18 |
| Pad, USB port | 70 from the left edge and 20 from the right, so a 9 mm opening centered 74.5 from the left |
| Screen, USB port (facing down) | 38 from each side, so centered |
| Screen, borders (port facing down) | left 8; top, right and bottom 3, so a lit area of 76 x 50 |
| Plugs | 12 wide, 7 thick, 20 long. Given as "20 wide, 12 long"; read this way because a photo shows straight plugs |
| Cables | 3.5 in diameter |

Still missing:
- [ ] Pad: from the bottom of the case to the center of the USB port. The window fits a center between 3.5 and 7.5 mm
- The depth of the screen's port was not given either, but the opening under the screen fits any position

## What to do
1. Put the measurements in the model and check the paths, the lit area and the stability again.
2. Add a printed snap to the rear cover and to the front bar, so the box can be lifted by the cover.
3. Thicken the bezel edge (1.5 mm) and the ribs of the front bar (1.2 mm) to at least 2 mm.
4. Make small test pieces for the snap and the sliding fit, to print before the whole body.
5. Export the print files and version them here, with the model's source.

## Progress (2026-12-29)
Steps 1 to 4 are done in the model, in simulation only. The test pieces are ready to print: [docs/enclosure](../docs/enclosure/README.md).

- **Rear cover:** a springy catch under each rail clicks into a notch in the side wall.
- **Front bar:** a leaf spring hidden in each end clicks into the groove of the body. On a printer that prints loose it may not click.
- **Walls:** at least 2 mm in the three parts, by measurement of the model.
- **Movement:** the screen and the pad go in and out with their plugs on, at 13 positions each, cables left out.
- **Stability:** 200 g pushed at the top of the screen does not move the box, 300 g slides it without tipping.
- **Supports:** none needed, for the box or the test pieces.

Next: the owner prints the test pieces. Then the fits are adjusted if needed, and the box is exported.

## Acceptance Criteria
- [ ] No fit depends on a dimension still marked as estimated
- [ ] The test pieces are printed, and the owner confirms the snap and the sliding fit
- [ ] The cover and the bar stay on when the box is lifted by the cover, and open without tools
- [x] No printed wall is under 2 mm (measured in the model)
- [ ] The three parts print on the U1 without supports, the front bar in a darker beige
- [ ] The screen and the pad go in and come out with their plugs on, in the printed box
- [ ] The files and the print settings are in the repository
- [ ] With the screen mounted port down, the picture is upright and the reserved area covers the blemish (`rotation = 180`, and the corner that matches it)

## Out of Scope
- Changes to the software, the screen or the pad

## Dependencies
- PP-06
