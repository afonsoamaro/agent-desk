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
- [x] For each of the four rotations, with a reserved corner, every view renders no foreground pixel inside the notch (tests on the rendered images)
- [x] The same views without a reserved area render the same pixels as before (golden comparison)
- [x] A frame with a reserved corner keeps content in the rows and columns outside the notch (test: foreground pixels exist both left of and above the notch)
- [x] A reserved area that is too large is refused by config validation with the key named
- [x] Manual check on the Turing screen at rotation 0 with the measured blemish: no information over it, and no band of the screen left empty
- [x] `make check` green

## Dependencies
- FN-22

---

# Implementation Plan

## Prerequisites
- FN-22 merged (it is): `core/reserved.py` maps the panel's corner to frame coordinates at every rotation (`frame_box`), `views/reserved.py` has `place` (the band layout) and `mark`, the host and setup already compose through them.
- Before any edit, capture the golden baseline from `main` (step 1 of the order). It cannot be recreated once the render code changes.

## Priorities
1. Nothing is ever drawn in the notch: every frame that cannot be laid out around it falls back to the FN-22 band, which is proved.
2. Frames without a reserved area keep exactly the same pixels.
3. At `rotation = 0` with the owner's area (`bottom-right`, 50x100) the rows above the notch keep the full width and the rows beside it keep their content: no empty band.
4. The plugin contract changes only by addition: a third-party view that knows nothing of the notch keeps working.

## Reusable Code Found
- `src/agent_desk/core/reserved.py`: `Reserved`, `frame_box`, `frame_size_at`, `content_box`, `fits`, `MIN_CONTENT`. Unchanged in behaviour; `content_box` stays as the fallback layout.
- `src/agent_desk/views/reserved.py`: `place` (band layout, the fallback) and `mark` (setup's warning fill).
- `src/agent_desk/daemon/host.py:447` `_compose`: the one place the host builds a frame for a display; `display.reserved` is the notch box in frame coordinates.
- `src/agent_desk/views/strip.py` `draw_strip`: already shortens the hint, then flows to two rows; it gets a narrower width beside a bottom notch.
- `src/agent_desk/views/quota.py` `slot`, `draw_compact`, `draw_block`: the compact row is right-aligned and already takes a `room`.
- `src/agent_desk/views/approval/layout.py` `layout_body`: wraps logical lines into rows and picks a window; it gets optional per-slot widths.
- `src/agent_desk/views/text.py`: `columns_for`, `wrap_chars`, `fit_text` for every width that changes.
- `tests/test_reserved_area.py`: `_only`, `_rgb`, `_host`, `_frame`, `SCENES`, the per-rotation parametrization. `tests/host_helpers.py`: `FakeDisplay(reserved=...)`, `StubView`.
- `issues/metrics/FN-22/capture.py`: the capture script to copy for the Output Check.
- `agent-desk preview <view> --out <dir>` (`src/agent_desk/cli.py:98`): renders every mock frame of `approval`, `usage` and `system`; the golden comparison runs it on `main` and on the branch.

## Knowledge Registry
- Registry entry on Python runtime (`python-runtime.md`): Pillow rectangles include their right and bottom pixel (`x1` inclusive), so a card edge at a notch must stop one pixel short; and font metrics differ between machines with and without raqm, which is why the golden comparison runs both refs on the same machine instead of committing PNGs.
- Registry entry on verification (`verification.md`): an absence test needs its pair. "No foreground in the notch" is always paired with "foreground beside it".
- Read by the implementer of `views/notch.py`, `views/strip.py`, `views/approval/render.py`, `views/usage/render.py`, `views/system/frames.py`: `python-runtime.md` (Pillow rectangle and font metrics).
- Read by the implementer of the tests: `verification.md`.

## Architecture Decisions
- **The notch reaches views through `ViewState.notch`**, a new field `notch: Box | None = None` in `views/contract.py`, in frame coordinates. `LiveView.render(size, state)` keeps its signature, so existing plugins keep working. The host sets it per display with `dataclasses.replace(state, notch=display.reserved)` inside `_compose`.
- **The host checks every notched frame and falls back to the band.** After a view draws at the full size with a notch, `_compose` checks that the notch box holds only the background (`views.reserved.clear`). If it does not (a plugin that ignores the notch, or a bug), the host logs once per view and notch `view %s draws in the reserved area; laid out beside it`, remembers the view name with the box in a set `self._banded: set[tuple[str, Box]]`, and composes that view with `place` from then on (the state's `notch` stays `None` for it). So priority 1 holds for every view, built in or not, and costs one extra render only once.
- **One rule for every element: beside the notch when it fits, otherwise clear of the notch's rows.** An element whose rows overlap the notch is laid out in the span the row has beside it. When its minimum width does not fit there, it moves out of the notch's rows instead: a bottom element (strip, quota row) ends above a bottom notch, a top element (header, title row) starts below a top notch. Since config validation already guarantees a 288x240 band at every rotation, the worst case is the FN-22 layout and the usual case (the owner's landscape) keeps every row.
- **Config validation does not change.** `fits` still requires a `MIN_CONTENT` band at every rotation, and the message stays as it is. That limit is what makes the "clear of the notch" fallback always possible, so it is also the right limit for the notched layout. The owner's 50x100 and the measured 90x100 are both accepted.
- **The geometry helper is pure and lives in `src/agent_desk/views/notch.py`.** `span(size, notch, top, bottom, margin) -> tuple[int, int]` returns the x range `[left, right)` a row occupying `[top, bottom)` may draw in, with `margin` kept from the frame edges and from the notch. A row overlaps the notch when its range meets the notch box grown by `space.sm` above and below. A notch on the left (`notch[0] == 0`) gives `(notch[2] + margin, width - margin)`; on the right `(margin, notch[0] - margin)`; no notch or no overlap gives `(margin, width - margin)`. Also `touches_top(notch)` and `touches_bottom(notch, height)`.
- **Approval card: a cut corner and per-slot widths.** The card keeps its rectangle from the header to the quota row. When the notch overlaps it, the card is drawn as before and then the notch box grown by `space.sm` on its open sides is filled with the background, so the card has a square cut at that corner. Text rows are slots of `row` pixels; each slot's columns come from `span` of its own y range inside the card padding. `layout_body` gains `slots: Sequence[int] | None = None`: with it, rows are still wrapped at the full `columns`, and each row goes into the next slot whose columns hold it, a slot that cannot is left empty; the overflow indicator is wrapped to the narrowest slot it lands in. `BodyLayout` gains `positions: tuple[int, ...] = ()` (the slot of each visible row); the renderer draws a row at `y + position * row` when positions are given. With `slots=None` nothing changes.
- **Centered text** (approval empty message, usage notice, setup test frame, error body) centers each row inside its own span and wraps at the narrowest span the block crosses.
- **The setup test frame and the error frame** take the notch as a keyword argument (`notch: Box | None = None`) and follow the same rules. Setup still `mark`s the box in the warning color afterwards. Boot and setup-key frames are not composed with a reserved area today and stay so.

## Files to Create
| File | Purpose |
|------|---------|
| `src/agent_desk/views/notch.py` | `span`, `touches_top`, `touches_bottom`: the pure geometry every view uses |
| `tests/test_reserved_notch.py` | The notched frames: nothing in the notch, content beside and above it, fallbacks, golden-free unit tests of `span` and `layout_body` slots |
| `issues/metrics/FN-24/capture.py` | Output Check capture, copied from `issues/metrics/FN-22/capture.py` |
| `issues/metrics/FN-24/golden.sh` | Runs `agent-desk preview` for `approval`, `usage` and `system` in `en`, `pt-BR` and `es` into a directory (used on `main` and on the branch) |

### src/agent_desk/views/notch.py
- Copy the module docstring style of `views/reserved.py`. Pure, no Pillow. Imports `Box` from `agent_desk.core.displays`.
- `span(size, notch, top, bottom, margin)` as described above; `top` and `bottom` may be floats (Pillow text y); compare with the notch grown by a `vertical` margin argument defaulting to the caller's `space.sm` (pass it explicitly, the module knows no theme).

### tests/test_reserved_notch.py
- Copy the helpers from `tests/test_reserved_area.py` (`_only`, `_rgb`, `_host`, `_frame`, `SCENES`); add scenes `approval-short` (the short mock request) and `usage-notice` (usage with no data).
- Notches: `Reserved("bottom-right", 50, 100)` (owner), `Reserved("bottom-right", 90, 100)` (measured blemish), and each corner at 60x40.

### issues/metrics/FN-24/golden.sh
- `#!/bin/bash`, args `<agent-desk executable> <out dir>`; for `loc` in `en pt-BR es` and `view` in `approval usage system`: `AGENT_DESK_LOCALE=$loc "$1" preview "$view" --out "$2/$loc/$view"`.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/views/contract.py` | `ViewState.notch: Box | None = None` with a comment; the `LiveView.render` docstring says a view that supports it leaves the notch as background |
| `src/agent_desk/views/reserved.py` | Add `clear(image, box, background) -> bool`; docstring: `place` is now the fallback |
| `src/agent_desk/daemon/host.py` | `_compose` and `_render_error` as described; `self._banded` |
| `src/agent_desk/views/strip.py` | `draw_strip(..., notch=None)` |
| `src/agent_desk/views/quota.py` | `slot`, `draw_compact`, `draw_block` take `notch=None` |
| `src/agent_desk/views/approval/layout.py` | `slots` and `positions` |
| `src/agent_desk/views/approval/render.py` | `render_frame(..., notch=None)`, header, card, empty message |
| `src/agent_desk/views/approval/live.py` | pass `state.notch` to `render_frame` |
| `src/agent_desk/views/usage/render.py` | `render_usage(..., notch=None)`: title row, summary, quota block, project rows, update row, notice |
| `src/agent_desk/views/usage/live.py` | pass `state.notch` |
| `src/agent_desk/views/system/frames.py` | `render_error` and `render_setup_test` take `notch=None` |
| `src/agent_desk/setup/display.py` | draw the test frame with `notch=box` instead of `place`, then `mark` |
| `src/agent_desk/core/reserved.py` | docstring only: the frame keeps the full size and draws around the box; `content_box` is the fallback layout |
| `docs/how-it-works.md` | line 160 (reserved area) and line 301 (display): the notch instead of the dropped band, and the band as the fallback |
| `docs/plugins.md` | line 182: `ViewState.notch`, and that a view ignoring it is laid out beside it |
| `CHANGELOG.md` | `[Unreleased]`: "Changed: a reserved corner is now a notch: frames keep their full size and draw around it." |
| `tests/test_reserved_area.py` | Keep the geometry, `place`, `mark` and minimum-room tests. The host tests become the fallback's (a `StubView` that paints everything) or move to the new file; nothing there may assert the band layout for built-in views anymore |

### src/agent_desk/daemon/host.py
- `_compose`: when `display.reserved is None` the code path is exactly today's. Otherwise, for the active view not in `_banded`: `state_n = dataclasses.replace(state, notch=display.reserved)`, `image = self._render_view(name, display.size, state_n)`; if `clear(image, display.reserved, background)` return it; else log, add to `_banded`, then return `place(...)` as today. The same for the error frame with `render_error(..., notch=box)`.
- An exception from the notched render is handled as today (`_disable`), not as a fallback.

### src/agent_desk/views/strip.py
- With a notch touching the bottom: `available` comes from `span` over the strip's rows. The existing loop decides one or two rows; the strip "fits" when one row fits, or when two rows hold the keys on the first and the hint on the second inside the span. If it does not fit, lay it out as today at full width but with the frame bottom taken as `notch[1] - space.sm` (above the notch). Return the divider y as today. Divider from span left to span right.

### src/agent_desk/views/quota.py
- `slot` and `draw_compact`: right edge from `span` of the row; `room` defaults to the span width. `draw_block` (usage only): label left and percent right per bar row from `span`; the track shrinks.

### src/agent_desk/views/approval/render.py
- Pass `notch` to `draw_strip` and `draw_compact`.
- `_draw_header`: left and right from `span` of the header row(s) and of the divider. If the counter plus the age plus `space.md` do not fit in the span, the header starts at `notch[3] + space.sm` (below a top notch).
- Card: as in Architecture Decisions; `slots` computed from `span` per slot, minus `space.sm` card padding on both sides and the gutter, through `columns_for`; slots narrower than `GUTTER_COLUMNS + 4` columns count as 0.
- Empty message: centered per row in its span.

### src/agent_desk/views/usage/render.py
- Title row, divider, summary flow (wrap when `x + cell` passes the span right of that summary row), the quota block, each project row (tokens and sessions right-aligned to that row's span right, the bar takes what is left, `MIN_BAR` rule per row), the update-time row and the compact quota, the notice: each from `span` of its own rows.

### src/agent_desk/views/system/frames.py
- `render_error`: heading, body rows and the id panel take their right edge from `span`; the panel stops one pixel short (Pillow rectangle). `render_setup_test`: arrow, orientation name and question centered per row in their span; the question's size loop judges the narrowest span.

## Data Requirements
- None. Config format unchanged.

## Testing Strategy
In `tests/test_reserved_notch.py`, following `tests/test_reserved_area.py`:
- `span`: no notch; row above, beside and below a bottom-right notch; a left notch; the `space.sm` vertical margin; float y.
- For every scene, every rotation, and each notch listed above: the host frame (`FakeDisplay(size, reserved=frame_box(...))`, `loc="en"`) has only background inside the notch box (AC 1), paired with "not only background" in the frame.
- Owner's notch at rotations 0 and 180, every scene except the empty ones: foreground exists in the rows the notch spans outside its columns, and in the columns it spans outside its rows (AC 3).
- The approval scene at rotation 0 with the owner's notch in `en`, `pt-BR` and `es`: the three key labels are drawn beside the notch (the strip divider sits below the notch top) and nothing is in the notch.
- Rotation 90 with the owner's notch (100 wide, 50 tall in a 320-wide frame): the strip moved above the notch (its divider y is less than the notch top) and nothing is in the notch.
- Fallback: a `StubView` (paints everything) with a notch: the frame equals `place(size, box, background, ...)`, the warning is logged once, and a second frame renders the view once, not twice.
- `layout_body` with `slots`: a row too long for a narrow slot leaves it empty and lands in the next wide one; rows keep their order; the indicator fits the narrowest slot it uses; with `slots=None` the result equals today's (existing tests in `tests/test_approval_view.py` keep passing untouched).
- Setup test frame with a notch: the notch is entirely the warning color, the rest of the frame has the arrow.
- `tests/test_config.py`: `Reserved("bottom-right", 50, 100)` and `(90, 100)` accepted; the existing too-large cases unchanged.
- AC 2 (same pixels without a reserved area) is proved by the golden comparison in Verification, not by a unit test: font metrics make committed PNGs machine-dependent.

## Implementation Order
1. Golden baseline before any edit (`S` is any scratch directory outside the repo, the same one in Verification): `git worktree add --detach "$S/main" origin/main`, `cd "$S/main" && uv sync -q`, then `bash <repo>/issues/metrics/FN-24/golden.sh "$S/main/.venv/bin/agent-desk" "$S/golden-main"` (write `golden.sh` first). Remove the worktree after.
2. `views/notch.py` and its tests.
3. `ViewState.notch`, `views.reserved.clear`, the host's `_compose` with the fallback, and the fallback tests. At this point every built-in view still ignores the notch, so every notched frame falls back to the band: run `tests/test_reserved_area.py` and the new fallback test; both must pass (this proves priority 1 before any view changes).
4. Strip and quota helpers.
5. Approval: header, `layout_body` slots, card, empty message, `live.py`.
6. Usage render and live.
7. Error and setup test frames, `setup/display.py`.
8. Docs, CHANGELOG, `core/reserved.py` docstring.
9. Capture script, golden comparison, `make check`.

## Security Considerations
- None new. Text from the agent keeps going through `sanitize` before layout, unchanged.

## Pattern to Copy
- `issues/metrics/FN-22/capture.py` for the capture script; `tests/test_reserved_area.py` for the test module; `views/reserved.py` for the small pure-helper module style.

## Verification
- Command: `make check` (lint, typecheck, test, build all green).
- Golden (AC 2): after step 9, `bash issues/metrics/FN-24/golden.sh .venv/bin/agent-desk "$S/golden-branch" && diff -r "$S/golden-main" "$S/golden-branch"` prints nothing (byte-identical PNGs, same machine).
- Manual check (AC 5, the owner): after the merge, `.venv/bin/agent-desk service restart` with the real config (`rotation = 0`, `bottom-right` 50x100); with a request waiting and on the usage view, nothing sits over the blemish and the rows beside it keep their content. If the owner wants the measured 90x100, change `width` and reload.
- Done when: `make check` green with counts per step, the golden diff empty, the Output Check captured and judged, the verify-it report, and the owner's manual check recorded in `issues/metrics/FN-24.md`.

## Output Check
- Capture: `uv run python issues/metrics/FN-24/capture.py issues/metrics/FN-24/output/r1` (1x PNGs at the frame size, 480x320 or 320x480; locale pt-BR, theme dark).
- States, with `Reserved("bottom-right", 50, 100)` at rotations 0, 90, 180 and 270, and with `Reserved("bottom-right", 90, 100)` at rotation 0 only; file names `<notch>-<rotation>-<state>.png`:
  - `approval`: the longest mock request; header, card text and three key labels never inside the notch; at landscape rotations the card keeps the full width above the notch and is cut at the notch corner, the strip and quota sit beside it.
  - `approval-short`: the short mock request; same rules, and the card shows the whole command.
  - `approval-empty`: the empty message, centered, clear of the notch.
  - `usage`: the usage view with the `week-cost` mock and the quota; right-aligned numbers stop before the notch in the rows beside it.
  - `error`: the error frame clear of the notch.
  - `setup-test`: the setup test frame with the notch filled with the warning color, in the corner the FN-22 table gives for that rotation.
- References: the FN-22 table of corners per rotation (`issues/FN-22-reserved-display-area.md`).
- Rounds: up to 2 (the look beside the notch is the deliverable).

## Out of Scope
- Changing the config format, the `fits` limit or its message.
- The smaller spot at the top-right of the glass.
- Boot, setup-key and banner frames (not composed with a reserved area today).
- The virtual display, the Turing driver, rotation mapping, the pad.
- A rounded inner corner on the card cut, or any restyling of the views.
- Changing the owner's `~/.config/agent-desk/config.toml`.

## Checkpoint
- `Checkpoint: nao`
