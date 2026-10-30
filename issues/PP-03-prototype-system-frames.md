# [PP-03] Prototype: system frames (setup, missing device, error)

## Type
Prototype (visual only)

## Description
Frames the engine shows outside any view: during setup, when a device is missing and when a view fails. Rendered with mock data.

## Visual Elements
- Setup test frame: large "Is this the screen you want? 1 YES · 2 NO", an arrow pointing to the top edge, and the orientation name, so the user can tell if rotation is right.
- Setup key prompt: "Press any key on the pad you want to use".
- Device missing banner: a one-line overlay at the top ("Pad disconnected · reconnect it anywhere") that does not hide the active view.
- View error frame: the view name, "This view failed and was disabled", a short error id; the strip shows the knob hint so the user can move on.
- Boot frame: product name and version, shown for under a second at start.

## Layout Notes
- Same theme and binding strip as PP-01.
- The setup test frame is legible from a meter away (large type).

## Mock Data
- Orientation names: landscape, portrait, landscape (flipped), portrait (flipped).
- Error id: `view:usage#a3f9`.

## Acceptance Criteria
- [x] Preview command renders every frame above to PNG, both orientations
- [x] The missing-device banner composes on top of a PP-01 frame without hiding the command
- [x] All strings from the message files

## Dependencies
- PP-01

---

# Implementation Plan

## Prerequisites
- PP-01 is `done`: theme, i18n, the shared binding strip, text helpers and the `agent-desk preview` command exist. Work on a new branch `feat/PP-03-system-frames` from `main`.
- This issue has a **human gate** (step 1): the owner picks the layout of the setup test frame and of the banner before any polishing. Do not skip it and do not pick for the owner.
- Nothing here touches the queue, the daemon, the hook, a device or the network.

## Reusable Code Found
- `src/agent_desk/theme.py`: `get_theme(mode)` gives `Theme(palette, material, font_sizes)`. Palette tokens used here: `background`, `foreground`, `primary`, `muted`, `muted_foreground`, `destructive`, `warning`, `success`, `border`. `Material.spacing` has `xs=4, sm=8, md=16, lg=24`, `Material.radius` and `FontSizes` has `small=14, body=18, title=28, hero=48`. The `hero` size is already there and is what makes the setup test legible from a meter. No theme change is needed.
- `src/agent_desk/views/strip.py`: `draw_strip(draw, theme, size, bindings, hint, hint_short) -> int` draws the bottom row and returns the y of its divider. The setup test frame and the error frame use it as is (the issue says "same theme and binding strip as PP-01"). With no bindings and an empty hint it draws only the divider, so frames that need no strip simply do not call it.
- `src/agent_desk/views/text.py`: `columns_for`, `wrap_chars`, `fit_text` and `sanitize`. `sanitize` makes control, invisible and bidi characters visible (`^[`, `<U+202E>`); view names come from third-party plugins, so every plugin-supplied string goes through it.
- `src/agent_desk/views/fonts.py`: `font(weight, size)` cached loader.
- `src/agent_desk/views/approval/render.py`: `render(model, orientation, theme, loc)` draws the PP-01 frames; `mock.py` has `mock_models()` (the `short` model is the one the banner is composed on); the card is drawn at `(space.sm, content_top, width - space.sm - 1, strip_top - space.sm)`.
- `src/agent_desk/views/approval/model.py`: `Orientation` and `SIZES` (480x320 and 320x480). A second module now needs them, so they move to a shared module (step 2).
- `src/agent_desk/core/views.py`: the `View` protocol (`mock_frames() -> dict[str, Image]`) that `preview` calls. `src/agent_desk/cli.py::_preview` resolves the view name through the `agent_desk.views` entry points.
- `src/agent_desk/i18n.py`: `t(key, loc, **params)`; the three catalogs must keep identical keys and placeholders (a test enforces it). `approval.knob.next` already exists and is reused; `app.name` does **not** exist yet and is added (`agent-desk` in the three catalogs).
- `tests/test_theme.py` fails if any module except `theme.py` contains a color literal. It covers this issue automatically.
- Measured on the real PP-01 frames while planning (`short`, `long`, `edit`, both orientations): the ink of the first header row spans y 12 to 25; the header divider is at y 34 (landscape, or portrait without a task) or y 52 (portrait with a task); the command card starts at y 42 or y 60; in portrait the second header row (the task) starts below y 26. So a band covering exactly `y in [space.sm, space.sm + row)` with `row = font_sizes.small + space.xs` (that is y 8 to 25) hides the first header row and nothing else. These numbers are the geometry of the banner.

## Knowledge Registry
- Entries relied on (family registry): Pillow rectangles include their last pixel, so the right and bottom edge are `x1 = width - margin - 1`; text in the bundled font is measured with `getlength` and the advance depends on whether libraqm is available (8.4 px with it, 8.0 px without at 14 px), so tests compare against the measured advance and never against a fixed column count.
- No registry entry covers system frames or overlay composition; the geometry above was measured, not recalled. It is a candidate for an entry once validated: a banner that overlays a frame without cooperation from the view is safe only because every view keeps its first band as chrome.

## Architecture Decisions
- **System frames are engine frames, not a view.** They live in `src/agent_desk/views/system/` but are **not** registered in the `agent_desk.views` entry-point group. FN-06's host will iterate that group to load the views the user navigates with the knob; registering `system` there would put the boot frame and the error frame into the navigation. `agent-desk preview system` works through a small built-in table in `cli.py` instead (see Files to Modify). A test asserts `system` is not in the group.
- **Pure render functions that take `size`, not an orientation name.** FN-06's contract is `render(size, state)` and FN-10 draws the setup frames on whatever display it is testing, so each function takes `size: tuple[int, int]` and derives the layout (`width >= height` is landscape) from it. The preview passes `SIZES[orientation]`.
- **The banner is a function over an existing frame**: `compose_banner(frame, text, theme) -> Image`. It returns a copy and never mutates its input. It draws one rounded bar inset by `space.sm` on the left, right and top, exactly `y in [space.sm, space.sm + row)`, and writes one line of text in it. Nothing below that band changes, which is the testable meaning of "does not hide the active view". This relies on every view keeping its first band as chrome (header), which PP-01 does; say so in the module docstring so FN-06 and PP-02 keep it.
- **One line, never wrapped.** If the full banner text does not fit the bar, drop everything after the first ` · ` (the guidance part); if the first part still does not fit, use `fit_text` with an ellipsis. Measured: the English text is 40 characters and does not fit in portrait (34 columns), so portrait shows `Pad disconnected`. A test covers this fallback.
- **Strings come from the catalogs.** Every on-screen string uses `t(...)`. Only the identifiers a plugin supplies (view name, error id) and the product version are data, and they pass through `sanitize` and `fit_text`.
- **Typography:** the setup question and the boot name use `hero` and `title` (legible from a meter); chrome uses `body` and `small`; bold for the product name, the view name and the key labels; never below `small`.
- **Flipped orientations** are the same frame rotated 180 degrees (`Image.rotate(180)`): that is what a display mounted upside down would show, which is the point of the arrow.
- **Look:** retro terminal as in PP-01: `palette.background`, `foreground` text, `primary` for emphasis, `muted_foreground` for metadata, `warning` for the banner, `destructive` for the failed view, rounded shapes use `Material.radius`. No gradients or images. The pad glyph is drawn from rectangles and an ellipse with palette colors.

## Files to Create
| File | Purpose |
|------|---------|
| `src/agent_desk/views/orientation.py` | `Orientation`, `SIZES`, `orientation_of(size)`: shared by the approval and system frames |
| `src/agent_desk/views/system/__init__.py` | `SystemFrames` with `mock_frames()`; not an entry point |
| `src/agent_desk/views/system/frames.py` | `render_boot`, `render_setup_test`, `render_setup_key`, `render_error` |
| `src/agent_desk/views/system/banner.py` | `BANNER_*` geometry and `compose_banner` |
| `src/agent_desk/views/system/mock.py` | The mock data and the table of frames |
| `tests/test_system_frames.py` | Frames, geometry, locale, hostile input, preview wiring |

### views/orientation.py
- Move `Orientation` and `SIZES` out of `views/approval/model.py` unchanged, add `orientation_of(size) -> Orientation` (`"landscape"` when `width >= height`). In `approval/model.py` import them and list them in `__all__` so existing imports (`from agent_desk.views.approval.model import SIZES`) keep working under `mypy --strict`. This is a behavior-preserving refactor: the existing approval tests must pass unchanged. Commit it separately.

### views/system/frames.py
- Pattern to copy: `views/approval/render.py` (module docstring that states the rule, `Image.new("RGB", size, palette.background)`, fonts only through `font(...)`, every color from `theme.palette`). Reuse `columns_for` and `wrap_chars` for centered wrapped blocks; add one private helper that draws a list of lines centered horizontally and returns the next y.
- `render_boot(size, theme, loc, version)`: product name (`app.name`) in `hero` bold `primary`, centered vertically; below it `system.boot.version` in `body` `muted_foreground`. No strip.
- `render_setup_test(size, theme, loc, orientation_key)`: the layout chosen at the gate. Content: an arrow glyph `▲` at the top edge center (the glyph exists in the bundled font), the question `system.setup.test.question` in `hero` wrapped to the frame (3 rows in both sizes by arithmetic from the 0.6 em advance), the orientation name (`system.orientation.<key>`) in `body` `muted_foreground`, and the strip via `draw_strip` with `1 YES` (success) and `2 NO` (destructive) and an empty hint. `orientation_key` is one of `landscape`, `portrait`, `landscapeFlipped`, `portraitFlipped` and only selects the label; the rotation by 180 degrees is done by the caller (`mock.py`), because the real driver rotates the pushed image.
- `render_setup_key(size, theme, loc)`: a pad glyph (three rounded key squares side by side, one filled `primary`, and a knob circle drawn with `ImageDraw.ellipse`, all from palette colors, key side `font_sizes.hero`, gap `space.md`), above `system.setup.key.prompt` in `title`, wrapped, centered. No strip.
- `render_error(size, theme, loc, view_name, error_id)`: the view name in `title` bold `destructive` (through `sanitize` and `fit_text`), `system.error.title` in `body` wrapped, then `system.error.id` with the error id in `small` inside a `muted` rounded panel, and the strip with no bindings and the hint `◀▶ {approval.knob.next}` (short form `◀▶`) so the user can move on.

### views/system/banner.py
- Constants computed from the theme, not literals: `top = space.sm`, `bottom = space.sm + (font_sizes.small + space.xs)` (exclusive), `left = space.sm`, `right = width - space.sm - 1`.
- `compose_banner(frame, text, theme)`: `result = frame.copy()`, draw the rounded bar with `Material.radius`, fit the text per the rule above in `small` bold, vertically centered in the band. Everything outside the band is untouched.

### views/system/mock.py
- Mock data: version `0.1.0`; view name `usage`; error id `view:usage#a3f9`; banner base frame is the PP-01 `short` model rendered with `render(...)`.
- A table producing the 12 frames: `boot`, `setup-key`, `view-error` and `banner` in both orientations (`<frame>-landscape`, `<frame>-portrait`), and `setup-test` four times: `setup-test-landscape`, `setup-test-portrait`, `setup-test-landscape-flipped`, `setup-test-portrait-flipped` (the flipped ones are the 180-degree rotation of a frame labeled `landscapeFlipped` and `portraitFlipped`).

### views/system/__init__.py
- `SystemFrames(mode="dark", loc=None)` with `mock_frames()`; same shape as `views/approval/__init__.py`.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/views/approval/model.py` | Import `Orientation` and `SIZES` from `views/orientation.py`, add `__all__`; nothing else |
| `src/agent_desk/cli.py` | In `_preview`, after the entry-point lookup finds nothing, look the name up in a built-in table `{"system": "agent_desk.views.system:SystemFrames"}` and load it lazily; an entry point of the same name wins; unknown names still print `preview.unknown_view` and return 1 |
| `src/agent_desk/messages/en.json`, `pt-BR.json`, `es.json` | The keys below, identical in the three files, accents correct |
| `README.md` | In "Previewing views", add `agent-desk preview system --out frames`, the 12 files it writes, and that they are mock data |
| `issues/_index.md` | PP-03 `todo` to `planned` (done by the planner), then `done` after delivery |

Catalog keys (en / pt-BR / es):
- `app.name`: `agent-desk` / `agent-desk` / `agent-desk`
- `system.boot.version`: `version {version}` / `versão {version}` / `versión {version}`
- `system.setup.test.question`: `Is this the screen you want?` / `Esta é a tela que você quer?` / `¿Es esta la pantalla que quieres?`
- `system.key.yes`: `YES` / `SIM` / `SÍ`; `system.key.no`: `NO` / `NÃO` / `NO`
- `system.orientation.landscape`: `landscape` / `paisagem` / `horizontal`; `system.orientation.portrait`: `portrait` / `retrato` / `vertical`; `system.orientation.landscapeFlipped`: `landscape (flipped)` / `paisagem (invertida)` / `horizontal (invertida)`; `system.orientation.portraitFlipped`: `portrait (flipped)` / `retrato (invertido)` / `vertical (invertida)`
- `system.setup.key.prompt`: `Press any key on the pad you want to use` / `Pressione qualquer tecla do pad que você quer usar` / `Pulsa cualquier tecla del pad que quieres usar`
- `system.banner.padDisconnected`: `Pad disconnected · reconnect it anywhere` / `Pad desconectado · reconecte em qualquer porta` / `Pad desconectado · reconéctalo en cualquier puerto`
- `system.error.title`: `This view failed and was disabled` / `Esta visualização falhou e foi desativada` / `Esta vista falló y se desactivó`
- `system.error.id`: `error id {id}` / `id do erro {id}` / `id del error {id}`

Do not touch `Makefile`, `pyproject.toml` (no entry point is added), `theme.py` (if a token is truly missing, stop and tell the owner first) or any PP-01 frame.

## Data Requirements
Mock data only, in `mock.py`; see above. Names are generic (`usage`, `0.1.0`); no real project, host or person.

## Testing Strategy
- `tests/test_system_frames.py`, following `tests/test_approval_view.py` (parametrize over `SIZES`, the margin scan, the hostile inputs):
  - `mock_frames()` returns exactly the 12 names; every image is `RGB` and `(480, 320)` for landscape names (including `landscape-flipped`) and `(320, 480)` for portrait names.
  - No clipping: in every frame the leftmost and rightmost `space.sm` pixel columns hold only the background color (if the owner picks a setup layout that draws to an edge on purpose, exclude that frame by name with a comment saying why).
  - Banner geometry: composing on the PP-01 `short` frame leaves every pixel with `y >= space.sm + row` identical to the original, and every pixel with `y < space.sm` identical; the original has no `palette.muted` (card) pixel above that band, so the band never covers the command; the input frame object is not mutated.
  - Banner text: in landscape English it shows the full sentence; in portrait English it shows the short form `Pad disconnected` (compare the bar region of the portrait frame with a bar rendered from the short text alone); `pt-BR` and `es` differ from `en`.
  - Setup test: the four orientation frames differ from each other; the flipped frame equals the unflipped frame rotated 180 degrees except for the label.
  - Hostile input: `render_error` with view names and ids from the PP-01 hostile list (bidi override, ESC, NUL, 10,000 characters, CJK, emoji) never raises and keeps the margin columns clean.
  - Locale and mode: every frame renders in `en`, `pt-BR`, `es` and differs between `en` and `pt-BR`; `mode="light"` renders and differs from dark.
  - Catalog: every `system.*` key exists in `en` (the existing i18n test already enforces the three catalogs stay identical).
  - Wiring: `cli.main(["preview", "system", "--out", tmp], eps=[])` returns 0 and writes 12 PNGs; `agent-desk preview ghost` still returns 1; `entry_points(group="agent_desk.views")` has no `system`.
  - Refactor parity: the existing approval tests pass unchanged after step 2.
- `tests/test_theme.py` must keep passing (no color literal outside `theme.py`).
- Visual acceptance is manual: the verifier opens the 12 PNGs at 100% zoom (see Verification).

## Implementation Order
1. **Variants (throwaway, not committed), then the human gate.** In the scratchpad, write one script that renders in both orientations: three variants of the setup test frame and two of the banner on the PP-01 `short` frame. Setup test: (A) arrow glyph at the top edge, the question in `hero`, the orientation name under the arrow, the strip at the bottom (recommended: it is the most legible from a meter and keeps the issue's wording); (B) a solid `primary` bar along the top edge carrying the arrow, the question in `title`, the orientation name in `body`, the strip; (C) a large arrow at the left (landscape) or on top (portrait) and the text column beside or under it. Banner: (A) a `warning` bar with dark text (recommended: it cannot be mistaken for content); (B) a `muted` bar with `warning` text and a `●` marker. Save the PNGs, **stop and show them to the owner with the file paths, ask which to polish with the `AskUserQuestion` tool, and state the recommendation.** Do not continue until the owner answers. Append the answer to this issue as a "Layout decision" section.
2. Extract `views/orientation.py` and update `approval/model.py`; run `uv run pytest tests/test_approval_view.py tests/test_approval_content.py -q`; commit on its own.
3. Catalog keys in the three languages; run `uv run pytest tests/test_i18n.py -q`.
4. `views/system/banner.py`, `frames.py`, `mock.py`, `__init__.py` in the chosen layout.
5. `cli.py` fallback and the README section; `uv sync` if the install needs a refresh.
6. `tests/test_system_frames.py`; then run `uv run agent-desk preview system --out /tmp/pp03` and **look at all 12 PNGs** with the image reader before running anything else; fix clipped text, overlapping shapes, unreadable gray on gray and any missing glyph.
7. Run `make check` once, at delivery.

## Security Considerations
- Visual only. The two strings that come from outside the engine are the view name and the error id, both supplied by plugin code. They go through `sanitize` (control, invisible and bidi characters become visible escapes) and `fit_text`, so a hostile name cannot spoof the failure message or hide behind a right-to-left override. Test it.
- The banner never reduces what the user can see of a command: the band is fixed and outside the command area, and a test proves the pixels below it are identical.
- No network, no file access beyond the bundled font and the output directory. Mock data contains no real host, token or path.

## Pattern to Copy
- `src/agent_desk/views/approval/render.py` for drawing (theme tokens only, `font(...)`, `draw_strip`, margins), `src/agent_desk/views/approval/__init__.py` for the `mock_frames()` shape, and `tests/test_approval_view.py` for the margin scan, the hostile list and the preview wiring tests.

## Verification
- Command: `make check` is green (lint, `mypy --strict src tests`, pytest, `uv build`); at least 20 new tests.
- Command: `uv run agent-desk preview system --out /tmp/pp03 && ls /tmp/pp03 | wc -l` prints `12`, and `ls /tmp/pp03` lists `boot`, `setup-key`, `view-error` and `banner` each with `-landscape.png` and `-portrait.png`, plus `setup-test-landscape`, `setup-test-portrait`, `setup-test-landscape-flipped` and `setup-test-portrait-flipped`.
- Command: `uv run python -c "from PIL import Image; import glob; print(sorted({Image.open(p).size for p in glob.glob('/tmp/pp03/*.png')}))"` prints `[(320, 480), (480, 320)]`.
- Command: `AGENT_DESK_LOCALE=pt-BR uv run agent-desk preview system --out /tmp/pp03-pt && AGENT_DESK_LOCALE=es uv run agent-desk preview system --out /tmp/pp03-es` both succeed.
- Command: `uv run python -c "from importlib.metadata import entry_points; print('system' in {e.name for e in entry_points(group='agent_desk.views')})"` prints `False`.
- Command: `uv run pytest tests/test_theme.py -q` passes.
- Manual check (the verifier does this too): open all 12 PNGs at 100% zoom. The setup test frame shows the question in large type, the arrow at the top edge, the orientation name and `1 YES` / `2 NO`; the setup key frame shows the pad glyph and the prompt; the banner frames show the full PP-01 `short` frame with the bar over the first header row only, the command and its card fully visible; the error frame shows the view name, the failure message, the error id and the knob hint; the boot frame shows the product name and version; no text touches an edge and no glyph is a missing-character box.

## Out of Scope
- No detection of a missing device or of a failing view (FN-08 and FN-06), no error-id generation (FN-06 builds `view:<name>#<hash>`), no boot timing, no setup logic or key handling (FN-10), no host, queue, input or display driver code.
- No entry-point registration for `system`, no change to `pyproject.toml`.
- No change to any PP-01 frame or to `theme.py`; the only edit to approval code is moving `Orientation` and `SIZES` (step 2) and nothing else.
- No usage view frames or virtual display page (PP-02, PP-04). No animation.
- Do not commit the variant script, the variant PNGs or the generated preview PNGs. Do not add dependencies.

## Checkpoint
- `Checkpoint: nao`. The human gate is step 1 (layout choice), not a contract checkpoint.

---

# Layout decision (step 1 of the order, answered by the owner)

Three variants of the setup test frame and two of the banner were rendered in both orientations. The chosen layouts:

- **Setup test frame, variant A:** the arrow `▲` centered at the top edge, the orientation name directly under it in `body` muted, the question in `hero` bold wrapped to the frame width, and the strip at the bottom (`1 YES` success, `2 NO` destructive, no hint). It is the most legible from a meter and keeps the wording of the issue.
- **Banner, variant A:** a rounded `warning` bar over exactly the first header row, with dark text (`palette.background`) in bold `small`. High contrast, so it cannot pass for command content. The short-form fallback applies in portrait.
