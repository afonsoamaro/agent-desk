# Desk enclosure

A small retro all-in-one for the 3.5" screen and the three-key pad, in three printed parts: body, rear cover and front bar. The approved look is in [PP-06](../../issues/PP-06-prototype-desk-enclosure.md), the work on the print files in [FN-25](../../issues/FN-25-enclosure-print-file.md).

![The enclosure from the front, the side and the back](design.png)

**Status: nothing has been printed yet.** The files for the whole box come after the test pieces confirm the fits.

## Test pieces

![The test pieces, with the cover catch and the front bar lifted](test-pieces.png)

`test-pieces.3mf` holds five small parts, about 41 g of filament. The catches and grooves are cut out of the real parts, so they fit the same way.

| Piece | What it answers |
|---|---|
| Cover catch and its U-shaped body | Does the cover click, hold, and come off by hand? |
| Front bar and its tray | Does the bar click in and pull out by hand? |
| Flat gauge | Does the screen pass through the long slot, the plug through the small window, and the pad between the two arms? |

Print settings: PETG, 0.2 mm layers, 3 walls, 20% infill, no supports, in the orientation the file already has. Use the same filament and settings as the final box, since the fit depends on them.

## What the simulation says

Estimates for a printer that prints tight, usual or loose. Real forces can be off by half.

| Catch | Tight | Usual | Loose |
|---|---|---|---|
| Rear cover, force to pull it off | 13 N | 11 N | 6.6 N |
| Front bar, force to pull it out | 15 N | 3.5 N | does not click |

The loaded box weighs about 3 N, so the cover should carry it. The front bar weighs 6 g and stays down by gravity even without the click.

## Model

`model/` is the source, in Partdown, a text CAD language. Labels are in Portuguese. The `teste*` files are the test pieces.
