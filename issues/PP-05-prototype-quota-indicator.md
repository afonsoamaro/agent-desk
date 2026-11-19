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

---

# Implementation Plan

## Prerequisites
- PP-01, PP-02, PP-03 and PP-04 are `done`. Work on a new branch `feat/PP-05-quota-indicator` from `main`.
- This issue has a **human gate** (step 1): the owner picks where the compact indicator sits, from variants rendered on real frames. Do not skip it and do not pick for the owner.
- Nothing here reads data, touches the daemon, the host or the network. The frames take the quota as an argument; FN-18 wires the real numbers.

## Reusable Code Found
- `src/agent_desk/views/approval/render.py`: `_draw_header` draws row 1 as counter, session, an inline task (landscape) and the waiting time right-aligned at `age_x`; in portrait the task moves to a second row. `render_frame(model, size, theme, loc)` derives everything from the size. The quota slot has to be reserved here.
- `src/agent_desk/views/usage/render.py` (PP-02): `render_usage(model, size, theme, loc)` has the header, the summary cells, the project rows (shown by capacity) and the update line above the strip. The complete block goes between the summary and the rows, and the rows already give up lines when height runs out.
- `src/agent_desk/views/system/banner.py`: `compose_banner(frame, text, theme)` covers `y in [space.sm, space.sm + row)` over the whole width. **It would hide a top-right indicator.** `band(theme)` gives the rows it covers.
- `src/agent_desk/views/system/frames.py::render_error`: the frame that replaces a view that failed mid-session, so the user is looking at it: it shows the indicator too. The boot and setup frames appear before any data exists and do not show it `[assumed]`, to confirm at the gate.
- `src/agent_desk/views/strip.py::draw_strip`: for the bottom edge; the update line above it (usage) is the precedent for a one-line chrome row above the strip.
- `src/agent_desk/views/usage/numbers.py` (PP-02): `format_count` and friends with a per-locale table, tested against Babel (dev-only). A `format_percent` joins it.
- `src/agent_desk/theme.py`: `warning`, `destructive`, `success`, `muted`, `muted_foreground`, `foreground`; spacing and font sizes. No new token is needed.
- `src/agent_desk/displays/virtual/preview.py` draws its page from the approval `long` frames, so the indicator reaches the page through the same pixels; `tests/test_system_frames.py`, `tests/test_approval_view.py` and `tests/test_usage_view.py` hold the margin scan, hostile-input and locale patterns to copy.

## Knowledge Registry
- Entries relied on (family registry): Pillow rectangles include their last pixel (`x1 = width - margin - 1`), text is measured with `getlength` and the advance depends on libraqm, so tests compare against measured advances and never fixed column counts; number, money and time by locale with an own table and Babel as a test oracle (written at PP-02). CLDR for percent, measured while planning: `en` and `pt-BR` write `25%`, `es` writes `25` plus a no-break space plus `%`.
- The overlay-over-a-frame lesson from PP-03 applies: an overlay is safe only if every view keeps its chrome area free. A candidate entry once validated.

## Architecture Decisions
- **One module draws the indicator: `src/agent_desk/views/quota.py`.** The model (`Quota`), the state colors, the compact element, the complete block and the slot geometry live there; every view calls it, none draws its own (one canonical implementation per concept).
- **Percent already used, `int | None` per window**, 0 to 100. `Quota.of(session, week)` turns anything outside 0..100 or not an integer into `None` (the same rule FN-18 applies to a bad source value). `None` means "no data" and draws `-`, muted. A bool is not a percentage.
- **State from named constants in one place**: normal below `WARN_AT = 80`, warning from 80, destructive from `CRITICAL_AT = 95` `[assumed]`, to be confirmed by the owner at the gate; colors from `palette.foreground`, `palette.warning`, `palette.destructive`. Never color alone: the number is always printed.
- **The slot is reserved even when there is no data**, so a layout never shifts when the numbers appear or vanish. `slot_width(theme, loc)` is the measured width of the widest compact text (`100% / 100%`, with the locale's percent form), so every view reserves the same width.
- **The compact form is chosen by room**: the labeled text `session 25% · week 87%` when the slot is wide enough, else `25% / 87%`. The slot is sized for the short form; the labeled form is only used where a frame has a wider free area (decided at the gate, per variant).
- **Candidate positions** (the gate renders these; both keep the strip, the card and the project rows untouched):
  - **A, top right of the header's first row.** The task text of the approval header (landscape) yields width, and in portrait the waiting time moves to the task row, right-aligned. The usage header has the room as it is. Costs no card height. Requires the banner to stop short of the slot.
  - **B, a one-line row right above the strip divider, right-aligned.** The same row the usage view already uses for the update time (which moves to the left there). Costs one row of card height in every view and never meets the banner. Consistent across views and orientations.
  - Measured on the PP-01 `short` frame: landscape row 1 has about 264 px left for counter, session and task after the waiting time and a 92 px slot; portrait row 1 (counter and session about 150 px) fits a 92 px slot but not the waiting time next to it.
  - **Recommendation: A** (it is the corner the owner named first and takes nothing from a command or a list), with the banner narrowed. B is the fallback if A crowds the portrait header.
- **The banner narrows, it does not hide the indicator.** `compose_banner` gets a `reserve_right: int = 0` argument: the bar ends that many pixels before the right margin, and the existing one-line fit rule (full text, then the short form, then an ellipsis) applies to the narrower bar. With variant B the reserve is zero. A test proves both are visible together.
- **The virtual page needs no HTML of its own for this issue**: it shows the frame image, which now carries the indicator. A text version for screen readers needs the numbers in the page state, which is FN-18's job; this plan notes it there.
- **Frames added to the previews**: the existing frames are drawn with the mock `25% / 87%`; extra frames show the other states. Approval gets `quota-none`, `quota-low` (0% / 0%), `quota-full` (100% / 100%) and `quota-header` (a long session name and task, to prove the compact form), each in both orientations (8 frames, 20 in all). Usage gets `quota-none` and `quota-full` in both orientations (4 frames, 14 in all). Existing tests that count frames change deliberately, with the reason in the commit.

## Files to Create
| File | Purpose |
|------|---------|
| `src/agent_desk/views/quota.py` | `Quota`, state colors, `slot(size, theme, loc)`, `draw_compact`, `draw_block` |
| `tests/test_quota_indicator.py` | The model, the states, the slot, the compact and complete forms, hostile and locale cases, the views and the banner together |

### quota.py
- Pattern to copy: `src/agent_desk/views/strip.py` for a shared drawing helper that takes `draw, theme, size` and returns what it used, and `src/agent_desk/views/usage/numbers.py` for the small pure formatter style.
- `Quota` is a frozen slotted dataclass (`session: int | None`, `week: int | None`) with the classmethod `of`. `state(percent) -> Literal["normal", "warning", "critical", "none"]` and `color(theme, state)`.
- `slot(size, theme, loc) -> tuple[int, int, int, int]` is the rectangle of the reserved area for the chosen variant; views call it to reserve space and `draw_compact(draw, theme, size, quota, loc)` to fill it.
- `draw_block(draw, theme, width, y, quota, loc) -> int` draws the two labeled bars (label left, bar in the middle with the width proportional to the percent, the percent right-aligned) and returns the next y; the track is `palette.muted`, the fill is the state color, a bar for `None` is empty with `-`. Rectangles use inclusive edges: measure the bar from the drawn track, as in the usage view.
- Text uses `t("quota.session")`, `t("quota.week")` and `format_percent`; nothing is a literal.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/views/usage/numbers.py` | `format_percent(n, loc)`: `25%` (en, pt-BR), `25` + no-break space + `%` (es); clamps to 0..100 |
| `tests/test_usage_numbers.py` | Percent parity against Babel for 0, 1, 25, 87, 100 in the three locales |
| `src/agent_desk/views/approval/render.py` | `render_frame(..., quota=None)`: reserve the slot in the header (variant A) or above the strip (variant B) and call `draw_compact`; the card layout keeps using `strip_top` and the header's returned y, so nothing else changes |
| `src/agent_desk/views/approval/__init__.py`, `mock.py` | `mock_frames` draws the existing frames with the mock `25% / 87%` and adds the four `quota-*` frames |
| `src/agent_desk/views/usage/render.py` | `render_usage(..., quota=None)`: compact in the corner, `draw_block` under the summary; the project rows get what height is left by the existing capacity rule |
| `src/agent_desk/views/usage/__init__.py`, `mock.py` | Same mock quota; `quota-none` and `quota-full` frames |
| `src/agent_desk/views/system/frames.py` | `render_error(..., quota=None)` draws the compact indicator; boot and setup frames do not |
| `src/agent_desk/views/system/banner.py` | `compose_banner(frame, text, theme, reserve_right=0)` |
| `src/agent_desk/views/system/mock.py` | The banner and error frames use the mock quota |
| `src/agent_desk/messages/{en,pt-BR,es}.json` | The keys below |
| `README.md` | In "Previewing views": the quota indicator, the two forms, the states and the frames added |
| `issues/_index.md` | PP-05 `todo` to `planned` (done by the planner), then `done` |

Catalog keys (en / pt-BR / es): `quota.session`: `session` / `sessão` / `sesión`; `quota.week`: `week` / `semana` / `semana`; `quota.none`: `-` / `-` / `-`; `quota.usage.title`: `Allowance used` / `Cota usada` / `Cuota usada` (heading of the complete block, if the gate keeps a heading).

Do not touch the strip, the theme, the host, the daemon, the page HTML or `ViewState` (FN-18 adds the live quota there).

## Data Requirements
Mock data only: `25% / 87%` (normal and warning), `0% / 0%`, `100% / 100%`, `None`.

## Testing Strategy
- `tests/test_quota_indicator.py`, following `tests/test_usage_view.py`:
  - `Quota.of` turns negative, above 100, a float, a bool, a string and `None` into `None`, keeps 0 and 100, and never raises.
  - The states: 79 normal, 80 warning, 94 warning, 95 critical, `None` none; the drawn color of the percent text matches the state (pixel count of the state color in the slot region).
  - The slot: every frame of the three views reserves the same width in both orientations and all three locales; nothing is drawn outside the slot by the compact element (diff of a frame with and without the quota is contained in the slot rectangle, except for the places a view deliberately moves, which the test lists).
  - Nothing moves: for the approval `short` frame the pixels outside the header row (variant A) or outside the one extra row (variant B) are identical with and without the indicator, and the command card text is unchanged in variant A.
  - The complete block: the longest possible bar spans its track, 25 and 87 are proportional within 1 px, `None` shows an empty track and `-`; the project rows lose lines by the capacity rule, never overlap the block (rows drawn below the block bottom).
  - The banner and the indicator together: composing the banner on a frame that has the indicator leaves the indicator's slot pixels identical (variant A) and the banner text still shows its full or short form; the banner with `reserve_right=0` is unchanged from PP-03 (its existing tests pass).
  - The error frame shows the indicator; boot and setup frames do not.
  - Margins clean and hostile inputs (the PP-01 list in the session label and task) never raise, in all locales; light and dark differ; `es` writes the percent with the no-break space and the font has the glyph.
  - Existing frame-count and frame-name assertions in the three view test files are updated to the new totals, with the reason.
- Mutation pass (throwaway runner, as in PP-02): remove the clamp, the thresholds, the slot reservation, the banner reserve, the state color, the `None` handling, the bar proportion; each must break a test.
- `tests/test_theme.py` (no color literal) and `tests/test_i18n.py` (identical keys) keep passing.

## Implementation Order
1. **Variants (throwaway, not committed), then the human gate.** In the scratchpad, render the approval `short` and `quota-header` frames and the usage `week-cost` frame in both orientations, for position A and for position B, each with the banner composed on top, and one frame per state (normal, warning, critical, none) so the colors are judged too. Save the PNGs, **stop and show them with the file paths, ask the owner with `AskUserQuestion` which position to polish (state the recommendation), and ask separately whether boot and setup frames should stay without the indicator and whether 80% and 95% are the right warning and critical points.** Do not continue until the owner answers. Append the answers to this issue as a "Layout decision" section.
2. `format_percent` and its parity test; commit.
3. Catalog keys; `tests/test_i18n.py`.
4. `views/quota.py` and its unit tests.
5. Approval, usage, error frame and banner integration in the chosen position; add the mock frames; update the counting tests.
6. Run `uv run agent-desk preview approval --out /tmp/pp05-a`, `preview usage` and `preview system`, and **look at all the new and changed PNGs** in the three locales before anything else; fix a clipped percent, a shifted card, an overlap with the banner or the update line, gray on gray.
7. Mutation pass, README, `make check` once at delivery, plus `uv run mypy --strict --platform linux src tests`.

## Security Considerations
- Visual only. The percentage is an integer the renderer prints; `Quota.of` rejects anything else, so a hostile or buggy source cannot put text on the screen through this path. The only outside strings in the frames are the existing sanitized ones (session label, task, view name, project names).
- No data is read, logged or sent. The indicator reveals only how much allowance is used, to whoever can see the screen.

## Pattern to Copy
- `src/agent_desk/views/strip.py` for a shared drawing helper, `src/agent_desk/views/system/banner.py` for an overlay that proves it leaves the rest of the frame alone, and `tests/test_usage_view.py` for pixel-scan tests with numpy and the mutation runner shape.

## Verification
- Command: `check` is green (lint, `mypy --strict src tests`, pytest, `uv build`), plus `uv run mypy --strict --platform linux src tests`; at least 30 new tests.
- Command: `uv run agent-desk preview approval --out /tmp/pp05 && ls /tmp/pp05 | wc -l` prints `20`; `uv run agent-desk preview usage --out /tmp/pp05u && ls /tmp/pp05u | wc -l` prints `14`; `uv run agent-desk preview system --out /tmp/pp05s && ls /tmp/pp05s | wc -l` prints `12`.
- Command: `AGENT_DESK_LOCALE=es uv run agent-desk preview usage --out /tmp/pp05-es` succeeds and the percent is written `25` plus a no-break space plus `%`.
- Command: `uv run pytest tests/test_theme.py tests/test_i18n.py -q` passes.
- Manual check: open the approval `short`, `quota-header`, the usage `week-cost` and `quota-full`, the error and banner frames at 100% zoom in both orientations. The two percentages sit in the chosen place and do not move anything, the warning and critical colors read at a glance, `-` shows when there is no data, the banner and the indicator are both readable, and the usage view shows the complete block under its summary.

## Out of Scope
- Any real number, the source, the refresh and the stale timeout (FN-18), `ViewState`, the host, the daemon and the page's HTML or state.
- Boot and setup frames, unless the owner says otherwise at the gate.
- A new theme token, a new font size or any change to the strip.
- Choosing the position or the thresholds without the gate.

## Checkpoint
- `Checkpoint: nao`. The human gate in step 1 is a layout choice, not a contract.

## Layout decision
Gate held on 2026-11-18 with variants A and B rendered on the approval `short` and long-header frames, the usage `week-cost` frame, the banner composed on top and the four states, in both orientations (pt-BR).
- **Position B**, chosen by the owner: the compact indicator sits right-aligned on a one-line row right above the strip divider, in every view and orientation. In the usage view it shares the row with the update time, which moves to the left. The row costs one line of card height everywhere and never meets the banner, so `compose_banner` needs no `reserve_right` and is not changed.
- **Boot and setup frames stay without the indicator** (owner confirmed); the error frame and the banner's frames show it.
- **Thresholds: warning from 60%, critical from 75%** used (owner's values, replacing the planned 80 and 95).

## Execution notes
- **Deviations from the plan.**
  - Position B (owner's choice), so `compose_banner` is untouched: the banner covers the first header row and the indicator sits above the strip, and they never meet. The `reserve_right` argument and its mutant are dropped.
  - The thresholds are the owner's 60% and 75%. The mock quota is `25% / 68%` (normal and warning) instead of `25% / 87%`, which is critical with these thresholds; `quota-full` shows critical.
  - The number formatters moved from `views/usage/numbers.py` to `views/numbers.py` (refactor commit, no behavior change; `tests/test_usage_numbers.py` became `tests/test_numbers.py`). `quota.py` needs `format_percent`, and importing it from inside the usage view made an import cycle (`quota` → `usage` package → `usage.render` → `quota`).
  - `slot(size, strip_top, theme)` takes the strip top (the row sits on it) and is the whole row between the margins; its right edge is the margin column itself, because right-aligned text can put one antialiased pixel there, as the strip's hint does.
  - No `quota.usage.title` key: the complete block has no heading, the two labels say what the bars are.
  - The approval preview writes 22 frames, not 20: it already had seven situations (`offer` and `always-allow` came after the plan was written), plus the four `quota-*` frames, in both orientations.
  - Without a `quota` argument a frame is drawn exactly as before, so the live views (which FN-18 wires) are unchanged; every preview frame passes the mock quota.
- **Mutation pass:** 13 of 13 killed, after one added test. The percent clamp, both thresholds, the state color, the no-data rule and the bool rule, the approval row reservation, the bar proportion, the labeled-form fit, the usage block, the update time moving left and the mock quota on the preview frames were killed at once. The error frame's row reservation survived: its content is short on the regular sizes and never reaches the row. A test on a 150 px high error frame now shows the id panel stopping above the row.
- **Looked at** every new and changed PNG of the approval, usage and system previews in pt-BR, and the usage frames in es (`25 %` with a no-break space): the numbers sit right-aligned above the strip, nothing overlaps the card, the project rows, the update time or the keys, the banner and the indicator are both readable, and boot and setup carry no indicator.
