# [PP-06] Prototype: 3D-printed desk enclosure for the screen and the pad

## Type
Prototype (visual only). Off the software track: nothing in `src/` changes.

## Description
One printed object that holds the Turing 3.5" screen and the three-key pad together on the desk, so the kit stops being two loose parts joined by loose cables. It has to work as something used every day: the screen readable from the chair, the keys pressed without the box sliding or tipping, and the cables led out in an orderly way.

This issue stops at a drawing the owner can look at and approve. The printable file comes after, as its own issue, once the shape is chosen and the real parts are measured.

## What is known
- **Printer:** Snapmaker U1, build volume 270 x 270 x 270 mm, four tool heads. PLA, PETG, TPU, PVA and PCTG without the top cover.
- **Screen:** 87 x 56 x 8 mm, measured with a caliper on 2026-12-27 (published sizes disagree with each other), with a display area of about 74 x 49 mm. The bezel is wider on one side, so the display area is off-center.
- **Pad:** three keys and a knob in a row, in an acrylic body with screws in the corners. The body is 99 x 35 x 13 mm, measured on 2026-12-27, without the keycaps and the knob.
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
- [x] The design is agreed with the owner and written down, with the alternatives considered
- [x] A drawing shows the enclosure in perspective, front, side and back, with the screen, the pad and both cables in place
- [x] Every dimension in the drawing says whether it was measured or estimated
- [x] The owner approves the drawing, or it is redrawn until they do
- [x] The follow-up issue for the printable file is created, listing the measurements it needs

## Out of Scope
- The printable file (STL, 3MF or STEP), slicing and test prints
- Any change to the software or to the parts themselves

## Dependencies
- None

---

# Approved design (2026-12-27)

![The approved prototype: perspective, side, front and back](../docs/enclosure/prototype.png)

A small retro all-in-one: a warm beige housing with rounded edges, the screen tilted at 60 degrees behind a bezel, and the pad lying flat in a deck in front of it, inside the case it already has, so only the keys and the knob stand out. The shape is original, in the spirit of the all-in-ones of the 80s and 90s, with no logo.

Overall size: 110 x 142 x 102 mm (width, depth, height), plus 2 mm of rubber feet.

## Printed parts
- **Body:** base, sides, chin and bezel.
- **Rear cover:** roof, back with vent slots, and the top of the bezel. It slides down two guides.
- **Front bar:** a darker beige, closing the pad in after it slides in like a drawer with its plug on.

Both cables leave through one opening at the back.

## Alternatives considered

| Question | Chosen | Set aside, and why |
|---|---|---|
| Arrangement | Screen tilted behind, pad flat in front | Side by side: over 195 mm wide for two parts of nearly the same width |
| Shape | Closed housing with a rear cover | Open stand, then a stand with a sliding top trim: both worked, but the owner wanted it closed, with a retro look |
| Screen port | Facing down, cable hidden inside | Facing up as today: lower box and no config change, but the cable shows |
| Stability | Deeper base | Room for ballast: keeps the size but needs weights. A shallow base tipped with about 90 g pushed at the top, by calculation |
| Holding the cover and the bar | A printed snap (**not in the drawing yet**) | Magnets: smoother, but bought and glued. Fit alone: the cover comes off if the box is lifted by it |
| Front bar color | Darker beige | Same beige |

## What was checked, in simulation only
- The cover, the bar, the screen with its plug and the pad with its plug move along their paths without touching anything, at 13 positions each. The cables were left out.
- 200 g pushed back at the top of the screen does not move the box; with 300 g it slides instead of tipping. This assumes ordinary friction on the rubber feet.
- About 3 kg on the corner of key 1 does not tilt it.
- No part should need supports.

## Known gaps
- The bezel edge is 1.5 mm and the ribs of the front bar are 1.2 mm, under the 2 mm set as the minimum.
- Only the two bodies are measured. Ports, plugs, cable, keycap and knob heights, bezels, display area and clearances are estimates, marked as such in the model.
- Nothing has been printed.

The printable file is FN-25.
