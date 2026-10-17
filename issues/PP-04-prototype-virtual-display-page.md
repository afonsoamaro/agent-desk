# [PP-04] Prototype: virtual display page

## Type
Prototype (visual only)

## Description
The virtual display is the primary display in v1: a local web page that shows exactly the frame a physical screen would show, with clickable controls standing in for the macropad. This issue builds the static page with a mock frame image; no server, no live updates, no actions.

## Visual Elements
- The current frame image, centered, scaled to fit while keeping pixels crisp (nearest-neighbor scaling).
- Below it, four buttons laid out like the pad: `1`, `2`, `3` and a knob control with ◀ / ● / ▶ (counter-clockwise, press, clockwise).
- Each button shows the label of its current binding (from the frame's strip), e.g. `ALLOW`.
- A small status line: connected / disconnected, and "read-only" when the page has no action token.
- Keyboard shortcuts shown as hints: `1`, `2`, `3`, `←`, `Enter`, `→`.

## Layout Notes
- Works from 320 px wide (phone) to desktop; no horizontal scroll.
- Colors from CSS custom properties defined once; follows `prefers-color-scheme`, and `prefers-reduced-motion` disables any transition.
- Buttons are real `<button>` elements with accessible names from the message files.

## Mock Data
- One PNG exported by PP-01 (long command frame).
- Read-only variant: buttons visibly disabled with the reason in the status line.

## Acceptance Criteria
- [ ] Static page renders the mock frame and the four controls
- [ ] Layout holds at 320 px, 768 px and 1440 px widths
- [ ] Light and dark schemes both legible; reduced motion respected
- [ ] No literal colors outside the custom properties block; all strings from message files
- [ ] No server, script fetch or action wired

## Dependencies
- PP-01
