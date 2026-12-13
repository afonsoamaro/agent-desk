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
- [x] For each of the four rotations, with a reserved corner, every view renders no foreground pixel inside the mapped area (tests on the rendered images)
- [x] The same views without a reserved area render the same pixels as before (golden comparison)
- [x] A reserved area that is too large is refused by config validation with the key named
- [x] A reload that changes the reserved area redraws the physical display with a whole frame
- [x] Manual check on the Turing screen at rotations 0 and 180: no information under the blemish
- [x] `make check` green

## Dependencies
- FN-06, FN-10, FN-14

---

# Implementation Plan

## Prerequisites
- FN-06, FN-10 and FN-14 are done (`issues/_index.md`).
- Branch `feat/FN-22-reserved-display-area` from `main`; the machines row for FN-22 is pushed to the config repo before the first commit.

## Priorities
1. Every frame that already exists stays pixel-identical when no reserved area is configured (the virtual display, and the Turing screen without the setting).
2. No foreground pixel inside the mapped area, at every rotation, for every frame the host composes.
3. A key still decides only what a display accepted: nothing in this issue touches the host's decision rules.
4. Small config surface: one table, three keys.

## Reusable Code Found
- `src/agent_desk/core/displays.py`: `Box` (exclusive right and bottom, like `getbbox`), `Rotation`, the `Display`, `OpenedDisplay` and `DisplayDriver` protocols.
- `src/agent_desk/displays/turing/geometry.py`: `frame_size(rotation)` and `native_box`; same box conventions.
- `src/agent_desk/displays/turing/driver.py:149` `set_rotation` and `_replace_display`: the pattern for "a reload replaces the display, which then gets a whole frame".
- `src/agent_desk/daemon/host.py:445` `_compose`: the one place every frame (views, error frame, blank frame) is drawn for a display.
- `src/agent_desk/daemon/server.py:476` `_configure_display`: where a reload hands the driver its settings.
- Every view already draws at any size (`render_frame(model, size, ...)`, `render_usage(..., size, ...)`, `render_error(size, ...)`), and the strip, the quota indicator and the card lay out from `size`. So a smaller content box reflows the whole frame with no change inside any view.
- `src/agent_desk/config.py`: `_only`, `_table`, `_is_int`, `ConfigError(code, key=...)`, `dump`.
- `src/agent_desk/setup/display.py`: `_open_test`, `_start` (configured rotation only for the configured display), `pick_display`, `pick_rotation`, `DisplayPick`.
- `src/agent_desk/views/system/frames.py:63` `render_setup_test`.
- Tests: `tests/host_helpers.py` (`FakeDisplay`, host rig), `tests/turing_helpers.py` and `tests/test_turing_driver.py:372` (rotation replaces the display), `tests/test_turing_daemon.py` (daemon with a fake screen, config reload), `tests/setup_helpers.py` (`FakeDisplayProbe`, `FakeOpenedDisplay`), `tests/test_config.py` (parametrized error cases, `test_every_error_reads_in_every_locale`, round trip).

## Knowledge Registry
- No app registry exists for agent-desk. Family `python-runtime.md` read: nothing on Pillow geometry beyond "Pillow rectangles include `x1`" (`draw.rectangle` is inclusive, `Box` here is exclusive; use `image.paste` or `Image.new(...).paste` with exclusive boxes, and subtract 1 only when calling `draw.rectangle`).
- Implementers of `config.py` and the tests read `~/Code/afonsoamaro/.claude/knowledge/python-runtime.md` (mypy strict, `sys.platform`).

## Architecture Decisions
- **Shape: a named corner with a width and a height.** A corner covers every blemish seen so far and keeps the reflow rule simple (drop one band); an arbitrary rectangle in the middle of the glass has no reflow that keeps a frame readable and is out of scope.
- **Panel terms = the frame at `rotation = 0`** (landscape 480x320, USB plug on top). `corner`, `width` and `height` describe the spot as seen at that mounting, so they never change when `rotation` changes. At rotation `r` the spot is the rotation-0 box turned `r` degrees clockwise: bottom-right at 0 lands bottom-left at 90, top-left at 180 and top-right at 270, which is the measured table in this issue. Generic geometry, no Turing import.
- **Reflow by drawing the view smaller.** The host computes a content box: the frame minus one full band (the rows or the columns that hold the reserved box). It renders the view at the content box's size and pastes it on a background-filled frame. The reserved box and the rest of its band stay background. Views are not touched. Band choice: among the bands whose content box is at least `MIN_CONTENT`, the one that removes fewer pixels; on a tie, the rows (keeps the full width for the strip).
- **`MIN_CONTENT = (288, 240)`**, measured: the approval strip with its three key labels needs 232 px in en, 264 in pt-BR and 280 in es (labels plus gaps plus margins, `theme.material.spacing` md=16, sm=8, small font 14); 288 keeps one sm margin. 240 tall leaves the header, at least three body rows, the quota row and a two-row strip. Config validation refuses a reserved area for which some rotation has no valid band, naming `display.reserved`.
- **Who maps it:** the physical driver. `DisplayDriver` gains `set_reserved(reserved: Reserved | None)`, called by `_configure_display` next to `set_rotation`. A change replaces the attached display like a rotation change, so the host sends it a whole frame at once. `Display` gains `reserved: Box | None`, the box already mapped into the frame (`None` on the virtual display, on `StandaloneDisplay` and on every fake).
- **Setup** draws the configured reserved area on the test frame of the configured display, in the warning color, mapped by the rotation being shown, with the test frame reflowed into the content box like every other frame. Setup has no step to edit it (the owner edits the config, a reload applies it).
- The virtual display keeps `reserved = None`: its frames go through the unchanged path (`place` returns the view's own image when the box is `None`).

## Files to Create
| File | Purpose |
|------|---------|
| `src/agent_desk/core/reserved.py` | `Corner`, `Reserved`, `MIN_CONTENT`, `frame_box`, `content_box`, `fits`. Pure, no Pillow. |
| `src/agent_desk/views/reserved.py` | `place(size, box, background, draw)` and `mark(image, box, color)`. Pillow only. |
| `tests/test_reserved_area.py` | Geometry, placement, the no-foreground test for every frame at four rotations, the golden test, the minimum-room test. |
| `issues/metrics/FN-22/capture.py` | Writes the Output Check PNGs. |

### src/agent_desk/core/reserved.py
- Copy the module style of `src/agent_desk/core/displays.py` (docstring explaining the convention, `Box` imported from there).
- `Corner = Literal["top-left", "top-right", "bottom-left", "bottom-right"]`, `CORNERS = get_args(Corner)`.
- `@dataclass(frozen=True, slots=True) class Reserved: corner: Corner; width: int; height: int`, sizes in pixels at rotation 0.
- `MIN_CONTENT = (288, 240)`.
- `frame_box(reserved, rotation, size) -> Box`: `size` is the frame size at `rotation`. Reference size is `size` for 0 and 180 and `size` swapped for 90 and 270. Build the corner box in the reference frame (exclusive ends), then turn it clockwise `rotation` degrees: for a point turn of 90 on a frame `(W, H)`, the box `(l, t, r, b)` becomes `(H - b, l, H - t, r)` in a frame `(H, W)`; apply it `rotation // 90` times. Clamp to the frame.
- `content_box(size, box) -> Box | None`: the two candidates are the frame minus the rows `box[1]:box[3]` (keep the part above or below, whichever side the box is not on, as the box always touches an edge) and the frame minus the columns `box[0]:box[2]`. Keep candidates at least `MIN_CONTENT` wide and tall; return the one with the larger area, rows on a tie; `None` when neither fits.
- `fits(reserved) -> bool`: `content_box` is not `None` at all four rotations, with sizes `(480, 320)` for 0 and 180 and `(320, 480)` for 90 and 270 (import nothing from views: define `LANDSCAPE = (480, 320)` here with a comment that it is the frame at rotation 0, the same as `views.orientation.SIZES["landscape"]`).

### src/agent_desk/views/reserved.py
- `place(size, box, background, draw: Callable[[tuple[int, int]], Image]) -> Image`: `box is None` returns `draw(size)` untouched (the golden path). Otherwise compute `content_box(size, box)` (assert not `None`: validation guarantees it), call `draw((w, h))` of the content box, raise `ValueError("frame size")` if the result has another size, paste it on `Image.new("RGB", size, background)` at the content box's top-left.
- `mark(image, box, color) -> None`: fill the box (exclusive ends) with `color`, used only by setup.

### tests/test_reserved_area.py
- Copy the style of `tests/test_turing_geometry.py` (parametrized pure tests) and `tests/test_view_host.py` (host rig from `tests/host_helpers.py`).
- See Testing Strategy.

### issues/metrics/FN-22/capture.py
- Standalone script (no test framework): for rotations 0, 90, 180 and 270 and `Reserved("bottom-right", 60, 40)`, write `r1/<rotation>-<frame>.png` for: approval with the mock request that has the longest body (`views/approval/mock.py`), approval empty, usage with the mock data (`views/usage/mock.py`), the error frame (`render_error`), and the setup test frame with the mark. Each frame is composed with `views.reserved.place` exactly as the host does (and `mark` for setup). Output folder from `sys.argv[1]`.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/core/displays.py` | `Display.reserved: Box \| None`; `DisplayDriver.set_reserved`; docstrings. |
| `src/agent_desk/daemon/host.py` | `_compose(display, state)` composes through `place` with `display.reserved`. |
| `src/agent_desk/displays/turing/display.py` | `TuringDisplay(slot, link, rotation, reserved)` sets `self.reserved = frame_box(...)` or `None`; `StandaloneDisplay.reserved = None`. |
| `src/agent_desk/displays/turing/driver.py` | `self._reserved`, `set_reserved` (replace the display on change, like `set_rotation`), pass it in `_replace_display`. |
| `src/agent_desk/displays/virtual/display.py` | `reserved: Box \| None = None` class attribute. |
| `src/agent_desk/daemon/server.py` | `_configure_display` also calls `display.set_reserved(self.config.reserved)`; docstring of `_apply_config`. |
| `src/agent_desk/config.py` | `Config.reserved: Reserved \| None = None` (last field); parse `[display.reserved]`; `dump`. |
| `src/agent_desk/messages/en.json`, `pt-BR.json`, `es.json` | `config.error.reserved_corner`, `config.error.reserved_size`, `config.error.reserved_room` (snake_case, like `unknown_key` and `missing_key`). |
| `src/agent_desk/views/system/frames.py` | Nothing: setup composes the test frame through `place` and `mark`. |
| `src/agent_desk/setup/display.py` | `_open_test(..., reserved)`, `pick_display(..., reserved)`, `DisplayPick.reserved`, `pick_rotation` uses it. |
| `src/agent_desk/setup/flow.py` | Pass `old.reserved` to `pick_display`. |
| `tests/host_helpers.py`, `tests/setup_helpers.py`, and the local fakes in `tests/test_quota_daemon.py`, `tests/test_view_contract.py`, `tests/test_usage_live.py`, `tests/test_view_host.py` | `reserved = None` on every fake display (mypy strict needs it for the protocol). `FakeDisplay` takes an optional `reserved` keyword. |
| `tests/test_config.py`, `tests/test_turing_driver.py`, `tests/test_turing_daemon.py`, `tests/test_setup_flow.py` | New cases, see Testing Strategy. |
| `README.md` | The rotation table of this issue next to `[display] rotation` in the Turing section; the `[display.reserved]` setting in the config example and in the Turing section; "What a reload applies today" lists it; the display contract line (`README.md:317`) mentions `reserved`. |

### src/agent_desk/config.py
- In `parse`, the `display` table allows `("rotation", "reserved")`. `reserved` must be a table (`_table(value, "display.reserved")`), keys only `corner`, `width`, `height` (`_only(..., "display.reserved.")`), all three required (a missing one raises the existing `ConfigError("missing_key", key="display.reserved.<name>")`).
- `corner` not in `CORNERS`: `ConfigError("reserved_corner", key="display.reserved.corner")`.
- `width` and `height`: `_is_int`, 1 to 480 for width and 1 to 320 for height, else `ConfigError("reserved_size", key="display.reserved.width"|"...height")`.
- `fits(reserved)` false: `ConfigError("reserved_room", key="display.reserved")`. The message names the key and says the frame must keep at least 288x240 at every rotation.
- `dump`: `data["display"]` holds `rotation` when it is not 0 and `reserved = {corner, width, height}` when set; the table is left out when neither.

### src/agent_desk/daemon/host.py
- `_draw` calls `self._compose(display, state)`. `_compose` keeps its loop; each branch builds its image through `place(display.size, display.reserved, self._theme.palette.background, lambda size: ...)`: the error frame `render_error(size, ...)`, the blank frame `Image.new(...)`, a view's `render(size, state)` followed by the existing size and mode checks. A view that returns the wrong size is still disabled.
- Nothing else in the host changes: diffs, regions, `_presented` and the quiet window work on the full composed frame.

### src/agent_desk/displays/turing/driver.py
- `set_reserved(reserved)`: same body shape as `set_rotation` (return when equal, store, `_replace_display(self._display.link)` when a display is attached). `_replace_display` builds `TuringDisplay(self._slot, gen, self._rotation, self._reserved)`.

### src/agent_desk/setup/display.py
- `_open_test(probe, identity, rotation, theme, loc, reserved)`: when `reserved` is set, `box = frame_box(reserved, rotation, opened.size)`, the image is `place(opened.size, box, background, lambda s: render_setup_test(s, theme, loc, label))` then `mark(image, box, theme.palette.warning)`.
- `pick_display(..., reserved)`: passes `reserved` only for the item whose identity is `configured` (the same test `_start` makes), and stores it in `DisplayPick.reserved` when that display is chosen. `pick_rotation` passes `pick.reserved` to `_open_test`.
- Key frames (`key_frames`) stay as they are.

## Data Requirements
- None (config file only, new optional table).

## Testing Strategy
- `tests/test_reserved_area.py`:
  - `frame_box` for `Reserved("bottom-right", 60, 40)` at 0, 90, 180, 270 lands bottom-right, bottom-left, top-left and top-right with the expected exact boxes, and the 90 box is 40 wide and 60 tall. Every corner at every rotation: the box touches the two edges of the expected corner.
  - Physical consistency: for every corner and rotation, turning the rotation-`r` frame to native with `displays.turing.geometry.to_native` puts the box on the same native pixels as at rotation 0 (draw the box white on black at both rotations, compare the native images). This is the proof the spot stays on the glass.
  - `content_box`: never intersects the box, is at least `MIN_CONTENT`, prefers rows on a tie, returns `None` when neither band fits.
  - `fits`: `Reserved("bottom-right", 60, 40)` fits; `Reserved("top-left", 200, 100)` does not (landscape: rows leave 220 tall and columns leave 280 wide).
  - No foreground: for each rotation and each frame the host composes (approval with a request and the quota indicator, approval empty, the usage view with mock data, the error frame of a failing view), a host rig with a `FakeDisplay(size=frame_size(r), reserved=frame_box(...))` pushes a frame whose pixels inside the box are all `theme.palette.background`, and whose content box is not all background.
  - Golden: with `reserved=None`, the host's frame for each of those states equals, pixel for pixel, the view's own `render(size, state)` (and `render_error` for the error frame). `ImageChops.difference(...).getbbox() is None`.
  - Minimum room: `render_frame` of the approval view with a request at `MIN_CONTENT` in en, pt-BR and es keeps the rightmost sm margin (`x >= 288 - 8`) all background and shows at least one body row (`hidden_below` lower than the total rows of a long request, or a short request fully shown).
- `tests/test_config.py`: add to the parametrized error cases `display.reserved.corner` (`"middle"`), `display.reserved.width` (`0`, `481`, `"60"`), `display.reserved.height` (`0`, `321`), an unknown `display.reserved.colour` (unknown_key), a missing `height` (`missing_key`), and the room error on `display.reserved` (`top-left`, 200, 100); add the new errors to `test_every_error_reads_in_every_locale`; a config with `[display.reserved]` round-trips through `dump`/`parse`.
- `tests/test_turing_driver.py`: next to `test_a_rotation_change_replaces_the_display_with_a_whole_frame`, `test_a_reserved_change_replaces_the_display_with_a_whole_frame` (detached old display, new display has the mapped `reserved`, the next write is the whole native frame); setting the same value twice does nothing.
- `tests/test_turing_daemon.py`: a reload that adds `[display.reserved]` makes the screen's new display report the mapped box and the next frame written to the fake transport is whole (copy the reload pattern of `test_a_reload_that_clears_the_selection_detaches_the_screen`).
- `tests/test_setup_flow.py`: with `[display.reserved]` in the old config, the test frame pushed to the configured display has the warning color on the mapped box at rotation 0 and on the moved box after one "no" (rotation 90); a display that is not the configured one gets no mark.

## Implementation Order
1. `core/reserved.py` and its pure tests (geometry, physical consistency against `to_native`, `content_box`, `fits`). Riskiest step: if the physical-consistency test fails, the mapping direction is wrong and everything after inherits it.
2. `views/reserved.py`.
3. `core/displays.py` protocol changes, `reserved = None` on the virtual display, `StandaloneDisplay` and every fake.
4. `host.py` `_compose` through `place`; the golden and no-foreground tests.
5. `config.py` and the three message catalogs; config tests.
6. Turing `display.py` and `driver.py`; `server.py` `_configure_display`; driver and daemon tests.
7. Setup (`display.py`, `flow.py`) and its test.
8. `README.md`.
9. `issues/metrics/FN-22/capture.py`, run it, then `make check`.

## Security Considerations
- The config is a trusted file already (owner, mode); the new values are integers and a closed set of names, validated before use, so nothing reaches Pillow unbounded.
- No logging added. If a log line is needed in the driver, fixed text only (no sizes from the config are secret, but keep the existing rule of fixed text).

## Pattern to Copy
- `src/agent_desk/displays/turing/driver.py:149` `set_rotation` for `set_reserved`.
- `tests/test_turing_driver.py:372` for the driver test.
- `src/agent_desk/displays/turing/geometry.py` for the pure geometry module and its docstring style.

## Verification
- Command: `uv run pytest tests/test_reserved_area.py tests/test_config.py tests/test_turing_driver.py tests/test_turing_daemon.py tests/test_setup_flow.py -q` (all pass), then `make check` (lint, format, mypy strict, tests, build all green).
- Each acceptance criterion and what measures it:
  - Four rotations, no foreground in the mapped area: the no-foreground test in `tests/test_reserved_area.py`.
  - Same pixels without a reserved area: the golden test in `tests/test_reserved_area.py`.
  - Too large refused with the key named: `tests/test_config.py` room and size cases.
  - Reload redraws with a whole frame: `tests/test_turing_daemon.py` reload case and `tests/test_turing_driver.py`.
  - Manual check at rotations 0 and 180: the owner, on the Turing screen, with `[display.reserved]` set to cover the blemish; recorded in the delivery notes as the owner's answer.
- Done when: `make check` green, verify-it at 75 or more without veto, Output Check PNGs written; the delivery carries the check counts per step, the verify-it report and the owner's answer on the manual check (or "pending" if the owner has not looked yet).

## Output Check
- Capture: `uv run python issues/metrics/FN-22/capture.py issues/metrics/FN-22/output/r1` (writes 1x PNGs at the frame size, 480x320 or 320x480).
- States, each at rotations 0, 90, 180 and 270 with `Reserved("bottom-right", 60, 40)`:
  - `approval`: the longest mock request; the card, header and three key labels all outside the reserved corner, which is plain background; the frame reflowed (not cut).
  - `approval-empty`: the empty message centered in the content box.
  - `usage`: the usage view with mock data, the table and strip inside the content box.
  - `error`: the error frame inside the content box.
  - `setup-test`: the arrow, orientation name and question inside the content box, and the reserved corner filled with the warning color, in the corner the table of this issue gives for that rotation.
- References: the table in this issue (corner per rotation).
- Rounds: up to 1.

## Out of Scope
- A setup step to edit or measure the reserved area, and a debug pattern for it.
- Any change inside a view's layout code (approval, usage, quota, strip, system frames): reflow comes from the smaller size.
- Reserved areas on the virtual display, more than one reserved area, or a rectangle away from a corner.
- The stale "No physical display driver ships yet" sentence in the README setup section, and any other README cleanup.
- FN-20, FN-21 and any change to the host's decision rules.

## Checkpoint
- `Checkpoint: nao`
