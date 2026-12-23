# [PP-06] Prototype: 3D-printed desk enclosure for the screen and the pad

## Type
Prototype (visual only). Off the software track: nothing in `src/` changes.

## Description
One printed object that holds the Turing 3.5" screen and the three-key pad together on the desk, so the kit stops being two loose parts joined by loose cables. It has to work as something used every day: the screen readable from the chair, the keys pressed without the box sliding or tipping, and the cables led out in an orderly way.

This issue stops at a drawing the owner can look at and approve. The printable file comes after, as its own issue, once the shape is chosen and the real parts are measured.

## What is known
- **Printer:** Snapmaker U1, build volume 270 x 270 x 270 mm, four tool heads. PLA, PETG, TPU, PVA and PCTG without the top cover.
- **Screen:** published sizes disagree (85 x 55 x 8 mm in one source, 88 x 60 x 8.5 mm in another), with a display area of about 74 x 49 mm. The bezel is wider on one side, so the display area is off-center.
- **Pad:** three keys and a knob in a row, in an acrylic body with screws in the corners. No published size found.
- **Cables:** with `rotation = 0` the screen's cable leaves from the top edge. The screen needs a USB-A port, so its cable is A-to-C.
- **Rotation is configurable** (`[display] rotation`), so the screen can be mounted with the cable on another side if the box asks for it.

## Must hold
- The screen and the pad fit without being modified, and both can be taken out again.
- Keys press and the knob turns and presses without touching the box, and the box stays put.
- Both cables have a path out, with room for the plug and for the bend, and can be unplugged without breaking anything.
- The whole display area is visible.
- It prints on the U1.

## Open questions (for the brainstorming)
- How it sits and is used on the desk, and what bothers the owner about the kit today
- One piece or parts that join; how it closes
- Screen angle, and where the pad goes in relation to it
- Where the cables leave, and whether the slack is stored inside
- Material, colors and finish

## Measurements to take (before the printable file, not before the drawing)
With a caliper, in millimeters:
- Screen: width, height, thickness; the four bezel widths; position and size of the USB-C port; size of the plug body with the cable in
- Pad: width, depth, body thickness; total height with the keycaps and with the knob; corner radius; position of the USB port; size of the plug body
- Cables: diameter

## Acceptance Criteria
- [ ] The design is agreed with the owner and written down, with the alternatives considered
- [ ] A drawing shows the enclosure in perspective, front, side and back, with the screen, the pad and both cables in place
- [ ] Every dimension in the drawing says whether it was measured or estimated
- [ ] The owner approves the drawing, or it is redrawn until they do
- [ ] The follow-up issue for the printable file is created, listing the measurements it needs

## Out of Scope
- The printable file (STL, 3MF or STEP), slicing and test prints
- Any change to the software or to the parts themselves

## Dependencies
- None
