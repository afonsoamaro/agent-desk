# [PP-05] Prototype: quota indicator on every frame

## Type
Prototype (visual only)

## Description
The user wants to see, on every screen of the desk, how much of the agent's usage allowance is spent: the current session window and the weekly quota, as two percentages (for example `25% / 87%`). It appears on the physical LCD frames and on the virtual display page, tucked into a corner where there is room (top right or bottom right), so it never takes space from a command or a list.

Frames rendered with mock data only. The numbers are the percentage **already used** (the owner's decision): they grow toward 100%, and the warning state is near 100%. Where they come from is decided in FN-18; the prototype fixes how they look.

## Two forms, one rule
- **Compact, on every frame, always.** Every screen of the desk shows the two percentages in a free corner, including each pending approval request, so the user never has to leave the main screen to know how close the limit is. On the main (approval) screen it is the only quota element.
- **Complete, on the usage view only.** The usage view shows the same two numbers in a fuller block: a labeled bar for the session window and one for the weekly quota, each with its percentage and state color, with any extra detail the data source provides (decided in FN-18, not assumed here). The compact corner element is still drawn there, so the rule "always visible" has no exception.
- PP-02 does not change: its frames stay without the quota. This issue adds the block to the usage layout, and the project list gives up rows by its capacity rule if the block needs the height.

## Visual Elements
- The compact element: two percentages with a short label each (session, week), in the corner the layout leaves free: top right of the header for the approval and usage views, and the same spot on the system frames that have a header.
- The complete block on the usage view: two labeled bars with percentage, in the same theme tokens.
- A compact form for tight frames (portrait, long header): `25% / 87%` with no labels, and the full form `session 25% · week 87%` when there is room.
- A state color per value from theme tokens only: normal, warning from a threshold, destructive near 100% used. The thresholds are named constants in one place (to confirm in the prototype review).
- A "no data" state (the source is unavailable): `- / -`, muted, never a stale number shown as current.
- The same element in the virtual display page, driven by the same frame so the two cannot drift apart.

## Layout Notes
- It must not move or clip anything already in the frame: in the approval view the top right holds the waiting time, in the usage view the update time sits above the strip, and the strip's right side holds the knob hint. Pick the corner per frame by what is free, and say which in the review.
- Renders at 480x320 and 320x480.

## Mock Data
- `25% / 87%` (normal and warning), `0% / 0%`, `100% / 100%`, no data, and one frame with a long approval header to prove the compact form.

## Acceptance Criteria
- [ ] Preview renders the compact indicator on the approval (every state of a request, long headers included), usage and system frames, both orientations, in the states above
- [ ] The usage view shows the complete block as well as the compact corner element
- [ ] The indicator never covers or shifts a command, a project row or a key label (pixel check against the same frame without it)
- [ ] Colors, sizes and spacing come from the theme only; labels come from the catalogs in `en`, `pt-BR`, `es`
- [ ] The virtual display page shows the same indicator
- [ ] No data and no network involved

## Dependencies
- PP-01
- PP-02 (shares the usage header)
- PP-03
- PP-04
