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
- [x] Static page renders the mock frame and the four controls
- [x] Layout holds at 320 px, 768 px and 1440 px widths
- [x] Light and dark schemes both legible; reduced motion respected
- [x] No literal colors outside the custom properties block; all strings from message files
- [x] No server, script fetch or action wired

## Dependencies
- PP-01

---

# Implementation Plan

## Prerequisites
- PP-01 is `done` (and PP-03 and FN-06 are too, though this issue needs only the frames, the tokens and the strip bindings). Work on a new branch `feat/PP-04-virtual-display-page` from `main` and open a pull request against `main` when done (the `main` branch only receives code through pull requests).
- No server, no daemon and no network. The page is generated static markup plus one stylesheet.
- This issue has a **human gate** (step 1): the owner picks the layout of the controls before any polishing. Do not skip it and do not pick for the owner.

## Reusable Code Found
- `src/agent_desk/theme.py`: `LIGHT` and `DARK` palettes (hand-written, both with `background`, `foreground`, `primary`, `primary_foreground`, `muted`, `muted_foreground`, `destructive`, `border`, `success`, `warning`), `Material` (`radius`, `border_width`, `spacing` with `xs=4, sm=8, md=16, lg=24`) and `FontSizes` (`small=14, body=18, title=28, hero=48`). The page's custom properties are generated from these, so the page can never hold a color the theme does not know. `theme.py` stays the only module with color literals (a test enforces it, and its guard scans every `.py` file).
- `src/agent_desk/assets/fonts/JetBrainsMono-Regular.ttf` and `JetBrainsMono-Bold.ttf` (SIL OFL): the same font the physical frames use. The page loads it with `@font-face`, so the frame and the page text match and no system font is assumed.
- `src/agent_desk/views/approval/render.py::approval_bindings(has_request=..., confirming=..., loc=...)` returns `Bindings(keys, hint, hint_short)` with the `Binding(key, label, tone)` chips. It is the single source of "the label of the current binding", so the page shows exactly the strip's labels. `Binding.tone` is `success`, `destructive` or `muted`.
- `src/agent_desk/views/approval/__init__.py::ApprovalView(mode, loc).mock_frames()` has the PP-01 frames `long-landscape` and `long-portrait`: these are the mock frames the issue asks for. The frame is always rendered in dark mode: it stands for the physical screen, which is dark regardless of the page's scheme.
- `src/agent_desk/cli.py::_preview` and its `_ENGINE_PREVIEWS` table (PP-03): `agent-desk preview system` already works without being an entry point. The page preview is wired the same way. `core/views.py` holds the preview protocol.
- `src/agent_desk/i18n.py::t` and the three catalogs, with the test that keeps them identical. `tests/test_system_frames.py` and `tests/test_approval_view.py` show the style (parametrize over locales, the preview wiring tests with `eps=[]`).
- `src/agent_desk/displays/` exists as an empty package (the `agent_desk.displays` entry-point group is for display drivers). FN-07 will put the virtual display driver there, so the page lives in a subpackage next to it.

## Knowledge Registry
- Entry relied on (global registry, Claude Code topic): to look at a local HTML file in a browser use the **Chrome DevTools MCP** (`new_page` with a `file://` URL), not the Playwright MCP, which blocks `file:` and cannot reach a local server. This is how the manual checks below are done.
- Entries relied on (family registry): Pillow rectangles include their last pixel (not used here, the frames come from PP-01); text metrics depend on libraqm, so nothing here asserts a pixel count.
- No registry entry covers a static prototype page, so the choices below were reasoned from the issue. Candidates for entries once validated: a page that can approve commands should ship its stylesheet as a separate file, so a strict Content-Security-Policy needs no `unsafe-inline`.

## Architecture Decisions
- **The page is generated, not hand-written.** `render_page(...)` returns the HTML and `render_css()` returns the stylesheet; both are built from the theme and the catalogs. This is what satisfies "colors from custom properties defined once" and "all strings from message files" without a second copy of either, and FN-07 serves the same output with a script added.
- **No script in this issue.** The page is markup and CSS only. The keyboard shortcuts are shown as hints and wired by FN-07.
- **The stylesheet is a separate file (`page.css`), never an inline `<style>`.** The page can approve commands once FN-07 wires it, so the server will want a Content-Security-Policy such as `default-src 'none'; style-src 'self'; img-src 'self'; font-src 'self'` with no `unsafe-inline`. Shipping the CSS as a file from the start makes that possible. There are also no inline event handlers and no inline styles.
- **Tokens as custom properties, once.** `render_css()` opens with one `:root` block of custom properties for the light palette and one `@media (prefers-color-scheme: dark)` block that redefines the same properties from the dark palette (`color-scheme: light dark`). Spacing, radius, border width and font sizes also come from the theme as custom properties. Nothing below those blocks contains a color literal, a font size in `px` or a radius in `px`: every rule reads `var(--...)`. A test checks this.
- **Motion respects the user.** Any `transition` is declared only inside `@media (prefers-reduced-motion: no-preference)`. With reduced motion there is none.
- **Crisp pixels.** The frame `<img>` has its native `width` and `height` attributes (no layout shift), `max-width: 100%`, `height: auto` and `image-rendering: pixelated` with `crisp-edges` as the fallback line before it, so scaling is nearest-neighbor. The frame never grows past twice its native width.
- **Real buttons with names.** The three keys and the three knob controls are `<button type="button">` elements. A key shows its digit and the label of its binding and has an accessible name `Key 1: ALLOW` (from the catalog). The knob controls show `◀`, `●`, `▶` and have accessible names (`Knob counter-clockwise`, `Knob press`, `Knob clockwise`). Disabled controls carry the `disabled` attribute, not just a style. Touch targets are at least 44 px. `:focus-visible` has an outline from the `primary` token.
- **Four mock states**, one HTML file each: `index.html` (connected, controls enabled, landscape frame), `portrait.html` (the same with the portrait frame), `read-only.html` (connected, no token: every button disabled and the status line says why) and `disconnected.html` (every button disabled, the status line says disconnected). A view with fewer than three bindings leaves the remaining keys disabled and empty.
- **The knob label.** The knob shows the label after the glyphs in `Bindings.hint` (`next`), obtained with `hint.removeprefix(hint_short).strip()`, so it also comes from the strip.
- **Everything interpolated is HTML-escaped** (`html.escape(text, quote=True)`), including binding labels. Today they come from the catalogs, but FN-07 will render labels from any view, and a plugin must not be able to inject markup into the page that approves commands. A test renders a hostile label.
- **The web font family is not in `theme.py`.** The theme has the font file but no web font-family token. The page module keeps one constant, `FONT_FAMILY = '"JetBrains Mono", ui-monospace, monospace'`, emitted once as `--font`. Moving it into `theme.py` (as a token) is a decision for the owner, not taken here.
- **The page preview is not an entry point.** It is previewable through the built-in table in `cli.py`, like `system`.
- **Layout.** Mobile first, a single column that works from 320 px, no horizontal scroll at 320, 768 and 1440 px. The exact arrangement of the controls is decided at the gate.

## Files to Create
| File | Purpose |
|------|---------|
| `src/agent_desk/displays/virtual/__init__.py` | Package docstring only |
| `src/agent_desk/displays/virtual/page.py` | `render_page`, `render_css`, `PageState`, the escaping |
| `src/agent_desk/displays/virtual/preview.py` | `VirtualDisplayPreview`: the mock frames and the mock files |
| `tests/test_virtual_page.py` | Markup, stylesheet, strings, escaping, locales, preview wiring |

### displays/virtual/page.py
- Pattern to copy: `views/system/frames.py` (module docstring that states the rules, pure functions, every value from `theme` and `t`, nothing from outside).
- `PageState(status: "connected" | "disconnected", read_only: bool)`. `render_page(bindings: Bindings, state: PageState, *, frame: tuple[str, int, int], loc: str | None = None) -> str` where `frame` is `(relative image path, width, height)`. The output is a whole HTML5 document with `lang` set from the locale, a `viewport` meta, a `<link rel="stylesheet" href="page.css">` and `<title>` from `app.name`. Structure, in order: a `<p role="status">` with a status dot and the status text (and the read-only reason), the `<figure>` with the `<img>` (`alt` from the catalog), the controls group, the shortcut hints.
- Controls are enabled only when `state.status == "connected"` and not `state.read_only`.
- `render_css() -> str`: first the `:root` block and the dark `@media` block built from `get_theme("light")` and `get_theme("dark")` and a `@font-face` pair for the two bundled weights (`url("fonts/JetBrainsMono-Regular.ttf")` and the bold one), then the rules, all through `var(--...)`.

### displays/virtual/preview.py
- `VirtualDisplayPreview(mode="dark", loc=None)`: `mock_frames()` returns the two PP-01 frames as `frame-landscape` and `frame-portrait` (from `ApprovalView(...).mock_frames()["long-landscape"]` and `["long-portrait"]`); `mock_files()` returns the four HTML pages, `page.css` and `fonts/JetBrainsMono-Regular.ttf` and `fonts/JetBrainsMono-Bold.ttf` (read from the package resources through `font_path`). Bindings come from `approval_bindings(has_request=True, confirming=False, loc=loc)`.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/core/views.py` | Add `FilePreviewable`, a `runtime_checkable` protocol with `mock_files() -> dict[str, bytes]`; the existing `View` protocol is unchanged |
| `src/agent_desk/cli.py` | Add `"virtual-display": ("agent_desk.displays.virtual.preview", "VirtualDisplayPreview")` to `_ENGINE_PREVIEWS`; after writing the frames, if the view is a `FilePreviewable`, write each file (creating parent folders) |
| `src/agent_desk/messages/en.json`, `pt-BR.json`, `es.json` | The keys below, identical in the three files, accents correct |
| `README.md` | In "Previewing views", the `virtual-display` preview, the files it writes and how to open it |
| `issues/_index.md` | PP-04 `todo` to `planned` (done by the planner), then `done` after the merge |

Catalog keys (en / pt-BR / es):
- `virtual.status.connected`: `Connected` / `Conectado` / `Conectado`; `virtual.status.disconnected`: `Disconnected` / `Desconectado` / `Desconectado`
- `virtual.status.readOnly`: `Read-only: open this page with agent-desk open to act` / `Somente leitura: abra esta página com agent-desk open para agir` / `Solo lectura: abre esta página con agent-desk open para actuar`
- `virtual.frame.alt`: `Current frame of the desk display` / `Quadro atual do display da mesa` / `Fotograma actual de la pantalla del escritorio`
- `virtual.pad.label`: `Controls` / `Controles` / `Controles`; `virtual.knob.label`: `Knob` / `Botão giratório` / `Botón giratorio`
- `virtual.key.aria`: `Key {key}: {label}` / `Tecla {key}: {label}` / `Tecla {key}: {label}`
- `virtual.knob.ccw`: `Knob counter-clockwise` / `Botão giratório, sentido anti-horário` / `Botón giratorio, sentido antihorario`; `virtual.knob.press`: `Knob press` / `Botão giratório, pressionar` / `Botón giratorio, pulsar`; `virtual.knob.cw`: `Knob clockwise` / `Botão giratório, sentido horário` / `Botón giratorio, sentido horario`
- `virtual.hints.label`: `Keyboard` / `Teclado` / `Teclado`; `virtual.hints.keys`: `1 2 3 ← Enter →` in the three languages

Do not touch `theme.py` (if a token is truly missing, stop and tell the owner first), the daemon, the host, any frame or the entry points in `pyproject.toml`.

## Data Requirements
Mock data only: the PP-01 `long-landscape` and `long-portrait` frames and the `approval_bindings` strip. No real project, host or person.

## Testing Strategy
- `tests/test_virtual_page.py`, parsing the generated HTML with the standard library `html.parser` (no new dependency):
  - **No behavior:** no `<script>`, no `<form>`, no `<iframe>`, no inline `style=` attribute, no `on...=` attribute, no `<style>` element, no `http://` or `https://` anywhere in the HTML or the CSS (the only external references are relative: `page.css`, the frame PNG, the two fonts).
  - **Controls:** exactly six `<button>` elements (three keys and three knob controls), each with a non-empty accessible name; in the enabled page none is `disabled`; in `read-only.html` and `disconnected.html` all six are; with fewer than three bindings the extra keys are disabled and empty. The key labels equal the `Binding` labels in order.
  - **Status:** the status text is the catalog string for the state; the read-only page adds the reason; `role="status"` is present.
  - **Image:** the `<img>` has `alt`, `width` and `height` equal to the frame's size, and a relative `src`.
  - **Stylesheet:** with the `:root` and the dark `@media (prefers-color-scheme: dark)` blocks removed, no color literal (`#hex`, `rgb(`, `hsl(`) remains; the light block holds exactly the light palette's values and the dark block the dark palette's; `prefers-reduced-motion` is present and every `transition` is inside the `no-preference` block; `image-rendering: pixelated` is present; no font size, radius or spacing in a literal `px` outside the custom properties block (rules use `var(--...)`).
  - **Strings:** every text node, every `aria-label` and the `alt` are in the set of catalog strings (rendered for the locale) plus the binding labels and the glyphs. Every locale renders and differs from `en`; `<html lang>` is `en`, `pt-BR` or `es`.
  - **Escaping:** `render_page` with a binding label of `<img src=x onerror=alert(1)>` produces no such element and shows it as text.
  - **Wiring:** `cli.main(["preview", "virtual-display", "--out", tmp], eps=[])` returns 0 and writes `index.html`, `portrait.html`, `read-only.html`, `disconnected.html`, `page.css`, `frame-landscape.png`, `frame-portrait.png` and the two fonts; the frames equal the PP-01 `long-landscape` and `long-portrait` pixels; `virtual-display` is not in the `agent_desk.views` entry points; an unknown name still returns 1.
- The existing PP-01 and PP-03 tests and `tests/test_theme.py` pass unchanged.
- The layout, the colors in both schemes and the reduced-motion behavior are checked in a real browser (see Verification), because no test in the suite can see them.

## Implementation Order
1. **Variants (throwaway, not committed), then the human gate.** In the scratchpad, write one script that generates the page in three layouts of the controls, at least for the connected landscape state, and open each at 320 px and 1440 px with the Chrome DevTools MCP, then screenshot: (A) the three keys in a row with the knob cluster (`◀ ● ▶`) as a fourth block beside them on wide screens and under them on narrow ones (recommended: it reads like the pad); (B) a two by two grid, keys 1 and 2 on top, key 3 and the knob below, like the hardware; (C) on wide screens the frame on the left and the controls stacked on the right, on narrow ones stacked. **Stop and show the owner the screenshots with the file paths, ask which to polish with the `AskUserQuestion` tool, and state the recommendation.** Do not continue until the owner answers. Append the answer to this issue as a "Layout decision" section.
2. Catalog keys in the three languages, `FilePreviewable` and the `cli.py` wiring (with a tiny test that a previewable view's files are written); run `uv run pytest tests/test_i18n.py tests/test_preview.py -q`.
3. `displays/virtual/page.py` in the chosen layout, with its tests written first for the properties that are easy to get wrong (escaping, disabled states, no literal colors).
4. `displays/virtual/preview.py`, the README section and the wiring tests.
5. Generate the preview (`uv run agent-desk preview virtual-display --out <dir>`) and check it in the browser: open the four pages at 320, 768 and 1440 px, in light and dark (`emulate` the color scheme) and with reduced motion, look at every screenshot and fix what is wrong (overflow, unreadable gray on gray, a control smaller than 44 px, a focus ring that does not show).
6. Run `make check` once at delivery. Open the pull request and merge it after the CI is green (the issue is not closed until it is on `main`).

## Security Considerations
- Visual only, but this is the page FN-07 will make able to approve commands, so the markup is built to be safe from the first version: everything interpolated is escaped, there is no inline script, no inline handler and no inline style, and the stylesheet is a separate file so a strict Content-Security-Policy is possible.
- The read-only state is a real `disabled` attribute on every button, not a style, so it cannot be bypassed by hiding or showing a class.
- No network, no cookies, no storage, no file access beyond the bundled fonts and the output directory. Mock data contains no real host, token or path.
- The page can say a button's label but cannot decide anything: nothing in this issue is wired to an action.

## Pattern to Copy
- `src/agent_desk/views/system/frames.py` and `src/agent_desk/views/system/mock.py` for pure functions over the theme and the catalogs, `tests/test_system_frames.py` for the locale, light/dark and preview-wiring tests, and the `_ENGINE_PREVIEWS` entry for `system` in `src/agent_desk/cli.py` for how a non-entry-point preview is registered.

## Verification
- Command: `make check` is green (lint, `mypy --strict src tests`, pytest, `uv build`); at least 25 new tests.
- Command: `uv run agent-desk preview virtual-display --out /tmp/pp04 && ls /tmp/pp04 /tmp/pp04/fonts` lists `index.html`, `portrait.html`, `read-only.html`, `disconnected.html`, `page.css`, `frame-landscape.png`, `frame-portrait.png` and, in `fonts/`, the two `.ttf` files.
- Command: `AGENT_DESK_LOCALE=pt-BR uv run agent-desk preview virtual-display --out /tmp/pp04-pt && AGENT_DESK_LOCALE=es uv run agent-desk preview virtual-display --out /tmp/pp04-es` both succeed, and `grep -c "Conectado" /tmp/pp04-pt/index.html` prints `1`.
- Command: `grep -cE "<script|<form|<iframe|<style|style=|https?://" /tmp/pp04/index.html /tmp/pp04/page.css` prints `0` for both files.
- Command: `uv run python -c "from importlib.metadata import entry_points; print('virtual-display' in {e.name for e in entry_points(group='agent_desk.views')})"` prints `False`.
- Command: `uv run pytest tests/test_theme.py -q` passes (no color literal outside the theme).
- Manual check in a real browser (the verifier does this too), with the Chrome DevTools MCP: open `file:///tmp/pp04/index.html`, `portrait.html`, `read-only.html` and `disconnected.html`; at 320, 768 and 1440 px wide, in light and in dark, check that `document.documentElement.scrollWidth <= window.innerWidth` (no horizontal scroll), that the frame is sharp (no smoothing), that the four controls and the status line are present, that disabled buttons look disabled, that every text is legible, that Tab shows a visible focus ring, and with reduced motion emulated that no element has a non-zero `transition-duration`.

## Out of Scope
- No server, no daemon code, no live frames, no server-sent events, no action endpoint, no token, no Origin or Host checks, no `agent-desk open` (all FN-07). No script of any kind, so the keyboard shortcuts are hints only.
- No change to `theme.py`, the host, the contracts, the queue, any frame or `pyproject.toml`. No entry point for the page.
- No framework, no bundler, no build step, no dependency, no web font other than the two bundled files.
- Do not commit the variant script, the variant screenshots or the generated preview folder.

## Checkpoint
- `Checkpoint: nao`. The human gate is step 1 (layout choice), not a contract checkpoint.

---

# Layout decision (step 1 of the order, answered by the owner)

Three layouts of the controls were built from the real theme, font and frames and measured in real viewports (320, 768 and 1440 px, light and dark): none scrolled horizontally. The chosen layout is **C**:

- **Wide screens (from 900 px):** two columns. The frame on the left, the controls stacked on the right: the three keys one per row (the digit, then the label of its binding, in a row each) and the knob control (`◀ ● ▶`, with its label under it) below them.
- **Narrow screens:** a single column: the frame, then the three keys in a row, then the knob control full width with its label under it.
- Polish carried into the implementation: the status line aligns with the layout and not with the page edge, and the empty space under the layout on a tall window is left alone (the content is not stretched).


---

# Delivery notes

What changed against the plan while building it, and why:

- **The browser check found a real accessibility defect, fixed on the page.** In the light scheme the key label `ALLOW` (14 px, the `success` color) on the `muted` button background measured 4.14:1, below the 4.5:1 that WCAG AA asks of small text. The buttons now use the page background (`--bg`) with their border, and the worst measured contrast is 4.74:1. The theme was not touched. The same measurement over the three widths, both schemes and the four pages found no horizontal scroll, the font loaded, the frame not smoothed, every control at least 91 by 56 px, a 3 px focus ring on the enabled pages, no focus on a disabled button, and no transition under reduced motion.
- **The Chrome DevTools MCP could not start in this session** (its profile was held by another running Chrome), so the checks used a headless system Chrome driven by Playwright with real viewport emulation. A plain `--window-size=320` headless run does not emulate a narrow viewport (the browser keeps a minimum window width), and showed a false horizontal overflow at first; the numbers above come from emulated viewports.
- **The placeholder `{key}` became `{number}`** in the catalog strings `virtual.key.aria` and `virtual.key.unused`: `t(key, ...)` already has a first parameter called `key`.
- **Two catalog keys were added that the plan did not list:** `virtual.key.unused` (the accessible name of a key with no binding) and `preview.writtenFiles` (the line `preview` prints for the files it wrote).
- **Previews now keep their output inside the output folder.** A previewable that writes files (and, with the same rule, frames) can come from a plugin, so a name such as `../x` or an absolute path is skipped instead of written. This was not in the plan.
- **The preview folder opens straight from disk** (`open page/index.html`): the page, `page.css`, the two frames and the two font files sit together, with no server.
- **The owner chose layout C** at the gate (frame left, controls right on wide screens), against the recommendation of A. Variant C is what shipped.
