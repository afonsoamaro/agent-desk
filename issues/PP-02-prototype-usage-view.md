# [PP-02] Prototype: usage view frames

## Type
Prototype (visual only)

## Description
The usage view is what the display shows when nothing is pending: how much the user's agent sessions consumed today and this week, per project. Frames rendered with mock data only.

## Visual Elements
- Header: view name and the period (`today` / `this week`).
- Totals row: tokens (input, output, cache read), sessions, and cost only when a price is known.
- Per-project list: project name, tokens, a horizontal bar relative to the largest project, sessions count. Top 5, then "+N more".
- Footer: last update time and the binding strip for this view (`1 TODAY` · `2 WEEK` · `3 —`).
- Empty state: "No sessions yet today".

## Layout Notes
- Numbers right-aligned and formatted by locale (thousands separators, compact form for millions).
- Bars use theme colors only; the longest bar spans the available width.
- Renders at 480×320 and 320×480.

## Mock Data
- 7 projects with tokens from 12k to 4.2M, one with zero sessions this week.
- One frame with cost hidden (no price table), one with cost shown.

## Acceptance Criteria
- [x] Preview command renders today, week, empty and cost/no-cost frames to PNG, both orientations
- [x] Number formatting follows the active locale (`en`, `pt-BR`, `es`)
- [x] No literal color, font or spacing outside the theme module
- [x] No file reading or real data involved

## Dependencies
- FN-01
- PP-01 (shares header, strip and theme)

---

# Implementation Plan

## Prerequisites
- PP-01 and PP-03 are `done`: the theme, the catalogs, the shared binding strip, the text helpers and the `agent-desk preview` command exist. Work on a new branch `feat/PP-02-usage-frames` from `main`.
- This issue has a **human gate** (step 1): the owner picks the layout of the frame before any polishing. Do not skip it and do not pick for the owner.
- Nothing here reads a file, touches the queue, the daemon, a device or the network. Mock data only.

## Reusable Code Found
- `src/agent_desk/theme.py`: `get_theme(mode)` gives `Theme(palette, material, font_sizes)`. Palette tokens used: `background`, `foreground`, `primary`, `muted`, `muted_foreground`, `border`, `success`, `warning`. `Material.spacing` has `xs=4, sm=8, md=16, lg=24`, `Material.radius`, and `FontSizes` has `small=14, body=18, title=28, hero=48`. No theme change is needed; if a token is truly missing, stop and tell the owner.
- `src/agent_desk/views/strip.py`: `Binding(key, label, tone)` and `draw_strip(draw, theme, size, bindings, hint, hint_short) -> int` (returns the y of the strip's divider). The usage strip is `1 TODAY`, `2 WEEK`, `3 -` plus the knob hint, built with `with_knob_hint(keys, loc)` from `src/agent_desk/views/contract.py`.
- `src/agent_desk/views/text.py`: `columns_for`, `wrap_chars`, `fit_text`, `sanitize`. Project names come from directory names on the user's disk, which is outside input: every name goes through `sanitize` and `fit_text`.
- `src/agent_desk/views/fonts.py`: `font(weight, size)`. `src/agent_desk/views/orientation.py`: `SIZES`, `orientation_of(size)`.
- `src/agent_desk/views/approval/render.py`: the closest sibling for drawing: header row at `y = space.sm`, divider, content, strip at the bottom, margins `space.md`, every color from `theme.palette`. `render_frame(model, size, theme, loc)` takes a **size**, not an orientation name, which the host needs; copy that signature.
- `src/agent_desk/views/approval/__init__.py` (`ApprovalView.mock_frames`) and `views/approval/mock.py`: the shape of the view class and of the mock table.
- `src/agent_desk/i18n.py`: `t(key, loc, **params)` with CLDR plural objects (`one`/`other`; `pt-BR` uses `one` for 0 and 1). There is **no** number, currency or time formatter in the project, and no Babel at runtime.
- `src/agent_desk/cli.py::_preview`: resolves the name through the `agent_desk.views` entry points first, then `_ENGINE_PREVIEWS`.
- `tests/test_system_frames.py` and `tests/test_approval_view.py`: the margin scan, the hostile-input list, the locale and mode tests and the preview wiring tests to copy. `tests/test_theme.py` fails on any color literal outside `theme.py` and covers this issue automatically.

## Knowledge Registry
- Entries relied on (family registry): Pillow rectangles include their last pixel, so a right or bottom edge is `x1 = width - margin - 1`; text in the bundled font is measured with `getlength` and the advance depends on whether libraqm is present (8.4 px with it, 8.0 px without, at 14 px), so tests compare against the measured advance and never a fixed column count.
- No entry covers locale number formatting; the reference values below were measured against CLDR (Babel, in a throwaway environment) while planning, and are a candidate entry once validated.

## Architecture Decisions
- **A real view, registered like `approval`.** `usage = "agent_desk.views.usage:UsageView"` goes under `[project.entry-points."agent_desk.views"]`, so `agent-desk preview usage` works through the normal lookup and FN-13 adds the live behavior to the same package. The host (FN-06) builds its views from an explicit table, not from the group, so a frames-only view in the group is safe today; FN-13 owns making it navigable.
- **A pure render function that takes `size`**: `render_usage(model, size, theme, loc) -> Image`, layout derived from `orientation_of(size)`, so a physical display of any size and the virtual page can draw it. The preview passes `SIZES[orientation]`.
- **Model separate from drawing**, as in the approval view: `UsageModel` is plain data (`period`, `projects`, `totals`, `updated_at`), `render.py` only draws. FN-13 fills the same model from transcripts.
- **Per-project "tokens" is input plus output tokens**; cache-read tokens appear only in the totals row. `[assumed]`: cache reads dwarf the rest and would flatten every bar, but FN-13 confirms this against real transcripts and changes the model if it is wrong.
- **Cost is `float | None` and the currency is USD** `[assumed]` (public price tables are quoted in dollars; SPECS leaves the price table as an open question). `None` hides the cost cell and shows nothing in its place.
- **Top 5 by capacity.** The list shows up to 5 projects sorted by tokens descending, then `+N more`. If fewer than 5 rows fit the height (landscape is the short one), it shows as many as fit and `N` counts everything not shown. A test covers both the full and the reduced case. A project with zero sessions renders `0`, no bar and a muted name; it sorts last.
- **Bars are the primary color, scaled to the largest project in the list as shown plus the hidden ones** (the largest overall), so the longest bar spans the full bar column and a hidden project can never outgrow it. Width in whole pixels: `round(tokens / largest * column_width)`, at least 1 px for any non-zero value so a 12k project next to 4.2M stays visible.
- **Number formatting is done by a small module of our own, verified against Babel in tests** (`views/usage/numbers.py`). Babel is added as a **dev-only** dependency and is never imported by the package: it gives a parity test against CLDR without putting a 10 MB library in the runtime, which matters for a small open-source tool.
  - Grouped integer: `en` `12,345`, `pt-BR` and `es` `12.345`; below 1,000 no separator. (CLDR's minimum-grouping rule for `es` is not applied by Babel either, so `1.234` is the reference.)
  - Compact, used only from 1,000,000 up, one decimal with a trailing `.0` dropped, a no-break space before the unit: `en` `4.2M` / `1.2B`; `pt-BR` `4,2 mi` / `1,2 bi`; `es` `4,2 M` and, with no billion unit in Spanish, `1234,6 M`. Below 1,000,000 the full grouped number is shown. A value that rounds up to the next unit (999.95 M) carries to it.
  - Money: `en` `$12.34`, `pt-BR` `US$ 12,34`, `es` `12,34 US$` (no-break spaces), grouping as above.
  - Time of the last update (a `datetime.time`): `en` `2:32 PM`, `pt-BR` `14:32`, `es` `14:32` and `9:05` without a leading zero (`pt-BR` `09:05`).
  - Every one of these is asserted against Babel over a table of values for the three locales (the exact strings above are the planning measurements).
- **Every on-screen string comes from the catalogs.** The strip's third key is `-` (the issue writes an em dash; a plain hyphen keeps the key label independent of font coverage and of the house rule on dashes). Project names and the time are data.
- **Typography and look:** retro terminal as in PP-01: `foreground` for numbers, `muted_foreground` for labels and the update time, `primary` for the bars and the view title, `success` for the active period key, `muted` for the bar track, `warning` only for `+N more`. Never below `small`. No gradients.
- **Frames**: `today` (no price table), `today-cost`, `week` (no price table), `week-cost` and `empty` (today, nothing yet), each in both orientations: 10 files named `<frame>-<orientation>`. Mock numbers: 7 projects, week tokens `4.2M, 2.1M, 880k, 410k, 96k, 12k, 0` (the last has zero sessions this week); today is a smaller subset of 4 of them.

## Files to Create
| File | Purpose |
|------|---------|
| `src/agent_desk/views/usage/__init__.py` | `UsageView(mode, loc)` with `mock_frames()` |
| `src/agent_desk/views/usage/model.py` | `Period`, `ProjectUsage`, `Totals`, `UsageModel` |
| `src/agent_desk/views/usage/numbers.py` | `format_count`, `format_compact`, `format_money`, `format_time` |
| `src/agent_desk/views/usage/render.py` | `render_usage(model, size, theme, loc)` and `usage_bindings(period, loc)` |
| `src/agent_desk/views/usage/mock.py` | The mock models and the table of 5 frames |
| `tests/test_usage_numbers.py` | Formatting against fixed values and against Babel |
| `tests/test_usage_view.py` | Frames, geometry, bars, top-5 rule, hostile input, locale, wiring |

### numbers.py
- A table per locale (`group`, `decimal`, the compact units, the money pattern, the time pattern) and four small functions taking `loc: str | None`; an unknown locale falls back to `en` like `t`. Pure, no I/O, no clock. Pattern to copy for module style: `views/approval/content.py::format_age` (small pure formatter with a docstring that states the rule).

### model.py
- Frozen slotted dataclasses like `views/approval/model.py`. `UsageModel(period, projects, totals, updated_at: datetime.time)`; `Totals(input_tokens, output_tokens, cache_read_tokens, sessions, cost: float | None)`; `ProjectUsage(name, tokens, sessions)`. No validation beyond types: the renderer clamps negatives to 0.

### render.py
- Pattern to copy: `views/approval/render.py` (module docstring that states the layout rule, `Image.new("RGB", size, palette.background)`, fonts only through `font(...)`, colors only from `theme.palette`, `draw_strip` for the bottom).
- Layout (the shape the gate refines): header row (title `usage.title` in bold `primary`, period in `muted_foreground`), divider, totals block, project list, then `usage.updated` in `small` `muted_foreground` right above the strip. The empty frame replaces the totals and the list with the centered `usage.empty.today` message in `title`, like `approval.empty`.
- `usage_bindings(period, loc) -> Bindings`: one place that defines the strip (the live view in FN-13 and the frame both use it): key 1 `usage.key.today` and key 2 `usage.key.week`, the active one `success`, the other `muted`, key 3 `usage.key.none` `muted`.

### mock.py and __init__.py
- Generic names only: `billing-api`, `web-store`, `docs-site`, `data-pipeline`, `mobile-app`, `infra`, `scripts`. No real project, host or person. `UsageView` has the same shape as `views/approval/__init__.py::ApprovalView`.

## Files to Modify
| File | Changes |
|------|---------|
| `pyproject.toml` | Entry point `usage = "agent_desk.views.usage:UsageView"`; dev dependency `babel` pinned to the latest stable at execution (`uv pip` / the registry, checked then, not recalled) |
| `src/agent_desk/messages/en.json`, `pt-BR.json`, `es.json` | The keys below, identical placeholders, accents correct |
| `README.md` | In "Previewing views", `agent-desk preview usage --out frames`, the 10 files and that they are mock data |
| `issues/_index.md` | PP-02 `todo` to `planned` (done by the planner), then `done` after delivery |

Catalog keys (en / pt-BR / es):
- `usage.title`: `Usage` / `Uso` / `Uso`
- `usage.period.today`: `today` / `hoje` / `hoy`; `usage.period.week`: `this week` / `esta semana` / `esta semana`
- `usage.total.input`: `input` / `entrada` / `entrada`; `usage.total.output`: `output` / `saída` / `salida`; `usage.total.cache`: `cache read` / `cache lido` / `caché leída`; `usage.total.cost`: `cost` / `custo` / `coste`
- `usage.total.sessions` (plural on `count`): `{count} session` + `{count} sessions` / `{count} sessão` + `{count} sessões` / `{count} sesión` + `{count} sesiones`
- `usage.more`: `+{count} more` / `+{count} mais` / `+{count} más`
- `usage.updated`: `updated {time}` / `atualizado às {time}` / `actualizado {time}`
- `usage.empty.today`: `No sessions yet today` / `Nenhuma sessão hoje ainda` / `Aún no hay sesiones hoy`
- `usage.key.today`: `TODAY` / `HOJE` / `HOY`; `usage.key.week`: `WEEK` / `SEMANA` / `SEMANA`; `usage.key.none`: `-` / `-` / `-`

Do not touch `Makefile`, `theme.py`, any PP-01 or PP-03 frame, or the daemon and host.

## Data Requirements
Mock data only, in `mock.py`; see Architecture Decisions.

## Testing Strategy
- `tests/test_usage_numbers.py`: the fixed strings in the Architecture Decisions for each locale; a parity test against Babel over a table of values (0, 999, 1,000, 12,345, 999,999, 1,000,000, 4,200,000, 999,950,000, 1,234,567,890) for count, compact above 1M, money and times (`2:32 PM`, `9:05`, `14:32`); the rounding carry (999.95 M becomes `1B` in `en`); negative and zero inputs do not raise.
- `tests/test_usage_view.py`, following `tests/test_system_frames.py`:
  - `mock_frames()` returns exactly the 10 names, `RGB`, `(480, 320)` for landscape and `(320, 480)` for portrait.
  - No clipping: the leftmost and rightmost `space.sm` pixel columns hold only the background color in every frame.
  - Bars: in the `week` frame the longest project's bar has the full column width in `primary` pixels (counted on its row), the others are proportional within 1 px, and a non-zero project has at least 1 px; a zero-session project has no bar pixels. Measure on a model built in the test with 3 projects so the rows are in view (the 7-project frame hides the zero one behind `+N more`).
  - Top 5: 7 projects give `+2 more` when 5 rows fit; with a model forced into a small size only the rows that fit are shown and `N` counts the rest (assert the count in the text region by rendering the same text alone and comparing pixels, as the system-frames tests do for the banner).
  - Cost: `today` and `today-cost` differ only where the cost cell is; the `week` frame without a price has no `usage.total.cost` label pixels (compare with a render of the same model plus a cost).
  - Hostile names from the PP-01 list (bidi override, ESC, NUL, 10,000 characters, CJK, emoji): never raise, margins clean, and the sanitized text is what is drawn.
  - Locale and mode: every frame renders in `en`, `pt-BR`, `es`, differs between `en` and `pt-BR` in the number text, and `mode="light"` differs from dark; numbers are right-aligned (the right edge of the token column is the same for every row, by pixel scan).
  - Strip: `usage_bindings` marks the active period `success` and the other `muted`; the strip text appears in the frame.
  - Wiring: `agent-desk preview usage --out tmp` writes 10 PNGs through the entry point; `usage` is in `entry_points(group="agent_desk.views")`; `preview ghost` still returns 1.
  - No file or real data: a test greps the package for `open(`, `Path(` and `os.` imports and finds none in `views/usage/`.
- `tests/test_theme.py`, `tests/test_i18n.py` (identical keys and placeholders in the three catalogs) must keep passing.
- Visual acceptance is manual: open the 10 PNGs at 100% zoom.

## Implementation Order
1. **Variants (throwaway, not committed), then the human gate.** In the scratchpad, one script renders the `week-cost` frame in both orientations in three layouts: (A) four stat cells in a row (small muted label over a bold value) for input, output, cache read and sessions, plus cost as a fifth cell, then project rows with the name left, the bar in the middle and tokens and sessions right-aligned (recommended: the numbers line up as a column, it is what the issue describes, and it reads at a glance); (B) one large total of tokens in `hero` with the breakdown on a muted line under it, then the same project rows; (C) the same cells as A, but each project is two lines (name and numbers on top, the bar under it across the full width), the same in both orientations. Save the PNGs, **stop and show them to the owner with the file paths, ask which to polish with the `AskUserQuestion` tool, and state the recommendation.** Do not continue until the owner answers. Append the answer to this issue as a "Layout decision" section.
2. Dev dependency `babel` (version read from the registry at that moment), then `numbers.py` and `tests/test_usage_numbers.py` until green; commit.
3. Catalog keys in the three languages; run `uv run pytest tests/test_i18n.py -q`.
4. `model.py`, `render.py`, `mock.py`, `__init__.py` in the chosen layout; entry point in `pyproject.toml`; `uv sync`.
5. `tests/test_usage_view.py`; run `uv run agent-desk preview usage --out /tmp/pp02` and **look at all 10 PNGs** with the image reader before anything else; fix clipped text, overlapping shapes, unreadable gray on gray, a bar that does not reach the column edge.
6. README section; `make check` once, at delivery; also `uv run mypy --strict --platform linux src tests`.

## Security Considerations
- Visual only. The strings that come from outside the engine are the project names (directory names on the user's disk, so effectively attacker-influenced if a repo is cloned under a hostile name). They go through `sanitize` (control, invisible and bidi characters become visible escapes) and `fit_text`, so a name cannot spoof another row or hide behind a right-to-left override. Tested.
- No file read, no network, no real data; the test above enforces it.

## Pattern to Copy
- `src/agent_desk/views/approval/render.py` for drawing, `src/agent_desk/views/approval/__init__.py` for `mock_frames()`, `src/agent_desk/views/approval/content.py::format_age` for a small pure formatter, and `tests/test_system_frames.py` for the margin scan, the hostile list and the preview wiring tests.

## Verification
- Command: `check` is green (lint, `mypy --strict src tests`, pytest, `uv build`), plus `uv run mypy --strict --platform linux src tests`; at least 25 new tests.
- Command: `uv run agent-desk preview usage --out /tmp/pp02 && ls /tmp/pp02 | wc -l` prints `10`, and the files are `today`, `today-cost`, `week`, `week-cost` and `empty`, each as `-landscape.png` and `-portrait.png`.
- Command: `uv run python -c "from PIL import Image; import glob; print(sorted({Image.open(p).size for p in glob.glob('/tmp/pp02/*.png')}))"` prints `[(320, 480), (480, 320)]`.
- Command: `AGENT_DESK_LOCALE=pt-BR uv run agent-desk preview usage --out /tmp/pp02-pt && AGENT_DESK_LOCALE=es uv run agent-desk preview usage --out /tmp/pp02-es` both succeed.
- Command: `uv run python -c "from importlib.metadata import entry_points; print('usage' in {e.name for e in entry_points(group='agent_desk.views')})"` prints `True`.
- Manual check: open the 10 PNGs and the `pt-BR` and `es` sets at 100% zoom. Numbers are right-aligned with the locale's separators, the longest bar spans its column, `+2 more` is the last list line in the `week` frames, cost shows only in the `-cost` frames, the footer shows the update time above the strip, no text touches an edge and no glyph is a missing-character box.

## Out of Scope
- Reading transcripts, any file or real data, the live view, the host, navigation by the knob, and the price table (FN-13).
- Adding Babel to the runtime dependencies, or any date or number library beyond the dev parity test.
- Changing the theme, the strip, the approval view or the system frames.
- Choosing the layout without the gate.

## Checkpoint
- `Checkpoint: nao`. The human gate in step 1 is a layout choice, not a contract.


---

# Layout decision

Chosen by the owner at the gate: **layout A** (stat cells for the totals, then one row per project with the name on the left, the bar in the middle and the tokens and sessions right-aligned), with one change: **the total tokens also sit in the summary**, as the first cell. The total is input plus output tokens, the same measure as the project rows, so the bars add up to it; cache reads stay in their own cell.

Consequences for the plan: the summary has six cells (tokens, input, output, cache, sessions, cost), laid out as a flow that wraps to a second row when a locale's labels or the money do not fit one row (measured widths, not fixed columns). The labels are short (`tokens`, `in`, `out`, `cache`, `sessions`, `cost`) and the sessions cell shows the count under the word `sessions`, so the plural message becomes a plain label. The column widths of the project rows are measured from the longest string shown, so `880,000` or `880.000` never crowds the bar.


---

# Delivery notes

- **Layout A with the total in the summary**, as the owner chose at the gate (see "Layout decision"). The summary is a flow of six cells (tokens, input, output, cache, sessions, cost) measured per locale, so Portuguese and Spanish money and words wrap to a second row instead of clipping.
- **A real bug found by the bar test**: Pillow rectangles include their last pixel, so the longest bar was 1 px shorter than its track. The bar width is now measured from the drawn track. The same trap the registry already records for margins.
- **Formatting is a small module of our own, verified against CLDR.** `babel` is a dev-only dependency used by a parity test (`tests/test_usage_numbers.py`): counts, compact values from a million, money and times for the three locales match Babel except for one documented difference, a plain space before AM/PM because CLDR's narrow no-break space has no glyph in the display font. A 999.95 M value carries up to `1B` like CLDR does not (CLDR prints `1000M`), a deliberate improvement noted in the test.
- **Mutation pass**: 23 of 23 mutants in the formatter and the renderer are caught. Five survived the first time: a mutation that hit a comment instead of the table, a missing test that the drawn text is the sanitized name, the `+N more` line overlapping the update line on short displays (now checked at 25 heights), the zero-session project's name color, and the vertical centring of the empty message.
- **Top 5 by capacity**: five rows when they fit, fewer on a short display, with the count of everything not shown, and a display too short for any row still renders.
- **Assumptions left for FN-13 to confirm**: per-project tokens are input plus output (cache reads only in the totals), and the currency is US dollars.
- **Found while working, written as new issues** (their own PR): the quota percentages the owner wants on every frame, as a prototype (PP-05) and a data-source issue with discovery first (FN-18). The compact form is on every screen, including each approval request, and the usage view gets the complete block.
