# [PP-01] Prototype: approval view frames

## Type
Prototype (visual only)

## Description
The approval view is the screen that matters most: it shows the oldest pending permission request of a coding-agent session so the user can read the whole command and answer it from the macropad. This issue renders its frames as images with mock data. No queue, no hooks, no devices.

Frames are 480×320 (landscape), rendered with Pillow, retro-terminal look: monospace font, dark background, high-contrast text. They must also render at 320×480 (portrait), because displays can be mounted either way.

## Visual Elements
- Header line: product name, "N of M" counter (e.g. "1 of 3"), session label (project folder name), relative age ("waiting 2m").
- Tool line: tool name (`Bash`, `Edit`, `Write`, an MCP tool) and its short description when the agent sent one.
- Command block: the full tool input, wrapped at the frame width, monospace. For `Edit`/`Write`, the file path on top and the first lines of the change.
- Overflow indicator when the command does not fit ("▼ 12 more lines · press knob to scroll").
- Binding strip at the bottom, above where the keys sit: `1 ALLOW` · `2 DENY` · `3 TERMINAL`, plus a small knob hint (`◀▶ next`).
- "Always allow" confirmation frame: the suggested rule shown verbatim, the strip changed to `1 CONFIRM` · `2 BACK`.
- Empty state frame: "No pending requests" with the strip showing the knob hint only.

## Layout Notes
- One theme module provides every color, font and spacing value; no literal color in the view code.
- Text never clips mid-glyph; long words (paths, URLs) break by character.
- The same view code renders both orientations; only the layout grid changes.

## Mock Data
- Short: `Bash · touch notes.txt`.
- Long: a 25-line shell pipeline.
- `Edit` on `src/app/settings.py` with a 6-line change.
- MCP tool with a JSON input of 15 keys.
- A rule suggestion: `Bash(pnpm test:*)` to local settings.

## Acceptance Criteria
- [ ] A preview command renders every frame above to PNG files, in both orientations
- [ ] All visual elements are present and readable on the PNGs at 100% zoom
- [ ] No literal color, font or spacing value outside the theme module
- [ ] Every on-screen string comes from the message files (English filled; `pt-BR` and `es` present)
- [ ] No queue, hook, device or network code involved

## Dependencies
- FN-01

## Notes
Render three or four layout variants of the main frame first and pick one before polishing. This frame is the core of the product: it is where a user decides whether a command runs.

---

# Implementation Plan

## Prerequisites
- FN-01 is `done` (theme, i18n, `agent-desk preview`, view entry-point group, bundled font). Work on a new branch `feat/PP-01-approval-frames` from `main`.
- No other prerequisite. Nothing here touches the queue, the daemon or the hook.
- This issue ends with a **human gate** (step 2): the user picks one of four layout variants before any polishing. Do not skip it and do not pick for the user.

## Reusable Code Found
- `src/agent_desk/theme.py`: `get_theme(mode)` returns `Theme(palette, material, font_sizes)`; `Palette` has `background`, `foreground`, `primary`, `primary_foreground`, `muted`, `muted_foreground`, `destructive`, `border`, `success`, `warning`; `Material` has `radius`, `border_width`, `spacing` (`xs=4, sm=8, md=16, lg=24`); `FontSizes` has `small=14, body=18, title=28, hero=48`; `font_path("regular" | "bold")` gives the bundled JetBrains Mono. Every color, size and spacing in the view comes from here.
- `src/agent_desk/i18n.py`: `t(key, loc, **params)` with `{field}` interpolation and plural objects (`one`/`other`); the three catalogs must keep identical keys and placeholders (a test enforces it).
- `src/agent_desk/core/views.py`: the `View` protocol (`mock_frames() -> dict[str, Image]`) that `agent-desk preview <view> --out <dir>` calls, and `cli._preview` which writes one PNG per frame. No change to either.
- `src/agent_desk/core/registry.py` and `pyproject.toml`: views register through the entry-point group `agent_desk.views`.
- `tests/test_theme.py`: already fails if any module except `theme.py` contains a color literal (`#rrggbb`, `rgb(`, ...). It covers this issue automatically.
- Measured while planning (JetBrains Mono, via `ImageFont.getlength`): the advance is 0.6 em (10.8 px at 18 px, 8.4 px at 14 px); `▼ ▲ ◀ ▶ · → ● ○ ✓ ✗ │ ─ ┌ ┐ └ ┘` all exist in the bundled font (checked by rendering against the missing-glyph shape), so the knob and overflow glyphs need no fallback.

## Knowledge Registry
- registro: portfolio `CLAUDE.md`, "Protótipo antes da tela" (the prototype answers a layout question; this frame is where a user decides whether a command runs), "Tema e design tokens" (no literal color, font size or spacing outside the theme), "Internacionalização" (every string from the catalogs, three locales).
- registro: `~/.claude/knowledge/` and the family registry have nothing on Pillow text layout; the facts above were measured, not recalled.
- Implementers read `~/.claude/docs/git.md` (local commit and merge after verification are pre-authorized by the user; never push).

## Architecture Decisions
- **This is the real view module, not a throwaway.** PP-01's frames come from `ApprovalView.mock_frames()`, which FN-06 will keep and feed with live data. So the code is split the way FN-06 needs it: a pure view model, pure layout, and a renderer. The variants in step 1 *are* throwaway (scratchpad scripts, not committed).
- **Package `src/agent_desk/views/approval/`** with:
  - `model.py`: `Orientation = Literal["landscape", "portrait"]`, `SIZES = {"landscape": (480, 320), "portrait": (320, 480)}`, and a frozen `ApprovalModel` (`index`, `count`, `session_label`, `age_seconds`, `tool_name`, `description: str | None`, `target: str | None` (file path for Edit/Write), `body: tuple[str, ...]` (the formatted lines), `scroll: int = 0`, `suggestion: tuple[str, ...] | None`, `confirming: bool = False`). `ApprovalModel` is what FN-06 will build from a queue item.
  - `content.py`: pure functions `describe_tool(tool_name, tool_input) -> ToolContent(target, description, body)` and `format_suggestion(suggestion) -> tuple[str, ...]`, `format_age(seconds) -> str` (`45s`, `2m`, `1h5m`). `Bash`: body = the `command` lines, description from `description`. `Edit`: target = `file_path`; body = `- ` lines of `old_string` then `+ ` lines of `new_string`. `Write`: target = `file_path`; body = the first 8 lines of `content`. Any tool whose name starts with `mcp__`, and any other tool: body = `json.dumps(tool_input, indent=2, ensure_ascii=False)` lines, key order preserved. A missing or non-string field falls back to the JSON rendering; this function never raises.
  - `layout.py`: pure `layout_body(lines, font, max_width, max_lines, scroll) -> BodyLayout(visible, hidden_below, hidden_above)`, using `views/text.py` for wrapping.
  - `render.py`: `render(model, orientation, theme, loc) -> Image`, the only module that draws.
  - `mock.py`: the mock models (see Mock Data), built from realistic raw tool inputs run through `describe_tool`, so the mocks also exercise the formatter.
  - `__init__.py`: `ApprovalView` with `mock_frames()`.
- **`src/agent_desk/views/text.py`** (shared, because the usage view PP-02 wraps text too): `wrap_chars(text, font, max_width) -> list[str]`. Breaks at newlines first; within a line breaks at spaces when a word fits, and **by character** when a single word is wider than `max_width` (paths, URLs, long flags); never drops or reorders a character, and every returned line measures `<= max_width` by `font.getlength`.
- **`src/agent_desk/views/strip.py`** (shared with PP-03, which says "same binding strip"): `draw_strip(draw, theme, size, bindings, hint, loc)` draws the bottom row of key chips (`1 ALLOW`, `2 DENY`, `3 TERMINAL`) and the knob hint. `Binding(key: str, label: str, tone: "success" | "destructive" | "muted")` selects the chip color from the palette. Returns the y where the strip starts so the content area knows its height.
- **Typography:** chrome (header, tool line, strip) uses `body`/`small`; the command block uses `small` (14 px, 8.4 px per character: about 53 columns in landscape, 34 in portrait) to fit more of the command; the empty-state title uses `title`. Bold only for the tool name, the counter and the chip labels. Never below `small`.
- **Landscape vs portrait is one code path** with a different grid: landscape has a one-row header (product left, counter and age right, session label centered or after the product); portrait splits the header into two rows (product + counter, then session + age). The content area and strip follow below. Written as two small `_header_rows(...)` layouts inside `render.py`, not two renderers.
- **Look:** retro terminal: `palette.background` fill, `foreground` text, `primary` for the tool name and counter, `muted_foreground` for metadata, a thin `border` rule under the header and above the strip, chips with `Material.radius`. No scanlines, gradients or images.
- **Orientations in `mock_frames()`:** every frame is produced twice, named `<frame>-landscape` and `<frame>-portrait`. Frames: `short`, `long`, `edit`, `mcp`, `always-allow`, `empty` → 12 PNGs. Mode is dark (the default theme for a screen); the constructor takes `mode` so tests also render light.
- **Strings (new catalog keys, same keys and placeholders in en, pt-BR, es):**
  `app.name` (`agent-desk`, same in all three), `approval.counter` (`{index} of {count}` / `{index} de {count}` / `{index} de {count}`), `approval.waiting` (`waiting {age}` / `aguardando {age}` / `esperando {age}`), `approval.overflow` (plural: `▼ {count} more line · press knob to scroll` / `… more lines …`; pt-BR `▼ mais {count} linha · gire o botão…` per CLDR `one` for 0 and 1; es likewise), `approval.key.allow` (`ALLOW` / `PERMITIR` / `PERMITIR`), `approval.key.deny` (`DENY` / `NEGAR` / `DENEGAR`), `approval.key.terminal` (`TERMINAL` ×3), `approval.key.confirm` (`CONFIRM` / `CONFIRMAR` / `CONFIRMAR`), `approval.key.back` (`BACK` / `VOLTAR` / `VOLVER`), `approval.knob.next` (`next` / `próximo` / `siguiente`), `approval.confirm.title` (`Always allow this rule?` / `Sempre permitir esta regra?` / `¿Permitir siempre esta regla?`), `approval.empty` (`No pending requests` / `Nenhum pedido pendente` / `Ninguna solicitud pendiente`), and `approval.dest.session|localSettings|projectSettings|userSettings` (`this session`, `local settings`, `project settings`, `user settings` and their translations). Text for pt-BR and es written with correct accents.
  Reword the overflow sentence in pt-BR/es to use "knob" translated naturally (`botão giratório`, `botón giratorio`) and keep the glyphs `▼`, `◀▶` identical across locales.

## Files to Create
| File | Purpose |
|------|---------|
| `src/agent_desk/views/text.py` | `wrap_chars`: pixel-width wrapping that breaks long words by character |
| `src/agent_desk/views/strip.py` | `Binding`, `draw_strip`: the shared binding strip |
| `src/agent_desk/views/approval/__init__.py` | `ApprovalView` |
| `src/agent_desk/views/approval/model.py` | `ApprovalModel`, sizes, orientation |
| `src/agent_desk/views/approval/content.py` | `describe_tool`, `format_suggestion`, `format_age` |
| `src/agent_desk/views/approval/layout.py` | `layout_body` |
| `src/agent_desk/views/approval/render.py` | `render` |
| `src/agent_desk/views/approval/mock.py` | Mock models |
| `tests/test_view_text.py` | Wrapping |
| `tests/test_approval_content.py` | Tool formatting, suggestion, age |
| `tests/test_approval_view.py` | Layout, rendering, frames, registration |

### views/text.py
- Pattern to copy: `core/registry.py` (module docstring that states the rule, small typed pure functions). Iterate the text per paragraph; accumulate words with `font.getlength(candidate) <= max_width`; for an over-wide word, accumulate characters until the next would overflow. Preserve runs of spaces inside a line (commands are indentation-sensitive): wrap on a space boundary but do not collapse spaces; leading indentation of a paragraph is kept on its first line.

### views/approval/render.py
- Shape: build `Image.new("RGB", size, palette.background)`; compute header, strip (via `draw_strip`), then the content area between them; draw tool line, target (if any) in `primary`, body lines from `layout_body`, the overflow indicator in `warning` color when `hidden_below > 0`. If `model.confirming`: replace the body with the title (`approval.confirm.title`), the suggestion lines verbatim in `foreground` on a `muted` panel, and the strip with `1 CONFIRM` / `2 BACK`. If the model is "empty" (`count == 0`): centered `approval.empty` in `title` size, strip with the knob hint only.
- Fonts via `ImageFont.truetype(font_path(weight), size)`, cached with `functools.cache` on `(weight, size)`.

## Files to Modify
| File | Changes |
|------|---------|
| `pyproject.toml` | `[project.entry-points."agent_desk.views"]` with `approval = "agent_desk.views.approval:ApprovalView"` |
| `src/agent_desk/messages/en.json`, `pt-BR.json`, `es.json` | The keys above |
| `README.md` | "Previewing views" section: `agent-desk preview approval --out frames`, the 12 files it writes, and that the frames are mock data |
| `uv.lock` | Unchanged unless uv rewrites it; commit if it does |

After editing `pyproject.toml`, run `uv sync` and, if `agent-desk preview approval` reports an unknown view, `uv sync --reinstall-package agent-desk` (an editable install snapshots entry points when it is installed).

## Data Requirements
Mock data only, in `mock.py`:
- **short:** `Bash`, command `touch notes.txt`, description `Create an empty notes file`, counter 1 of 3, session `billing-api`, age 125 s.
- **long:** `Bash`, a 25-line shell pipeline (a deploy-style script with `set -euo pipefail`, a loop over environments, a `curl` with a long URL and a long unbroken path argument, a heredoc), counter 2 of 3, age 40 s. At least one line is wider than the portrait frame so character breaking shows.
- **edit:** `Edit`, `file_path` `src/app/settings.py`, `old_string` and `new_string` of 3 lines each (6 changed lines in total), counter 1 of 1.
- **mcp:** a tool named `mcp__tracker__create_issue` whose input has exactly 15 keys (title, body, labels as a list, assignees as a list, milestone, a nested object `fields` with 3 keys, and simple scalars), formatted as indented JSON.
- **always-allow:** the `short` model with `confirming=True` and the suggestion `{"type": "addRules", "rules": [{"toolName": "Bash", "ruleContent": "pnpm test:*"}], "behavior": "allow", "destination": "localSettings"}`, shown as `allow  Bash(pnpm test:*)` and `-> local settings` (use `→`).
- **empty:** `count == 0`.
- Names in the mocks are generic (`billing-api`, `tracker`); no real project, host or person.

## Testing Strategy
- `test_view_text.py`: every returned line has `getlength <= max_width`; joining the lines (minus the wrap points) reproduces the input characters in order with nothing lost; a 120-character word with no spaces is broken by character; indentation of a paragraph's first line is preserved; an empty string gives `[""]`; the no-literal-clipping property holds for both widths (448 and 288).
- `test_approval_content.py`: `Bash` command lines and description; `Edit` produces `- ` then `+ ` lines and the target; `Write` truncates to 8 lines; an MCP tool and an unknown tool give indented JSON that parses back to the input; a missing `command` or a non-string `file_path` falls back without raising; `format_suggestion` for `addRules` gives the verbatim rule line and a destination line, for `setMode` and for an unknown `type` gives a safe generic line; `format_age` for 0, 59, 60, 125, 3599, 3600, 3900 seconds.
- `test_approval_view.py`:
  - `layout_body` with more lines than fit sets `hidden_below` to the exact remainder and shows exactly `max_lines` lines; with `scroll` it moves the window and sets `hidden_above`; with fewer lines it shows all and no indicator.
  - `mock_frames()` returns exactly the 12 names, every image has the size for its orientation (480×320 or 320×480) and mode `RGB`.
  - No clipping: in every frame, the leftmost and rightmost `Material.spacing.sm` pixel columns contain only the background color.
  - The overflow indicator text is present for `long` (its catalog string rendered is checked via `layout_body` hidden count > 0) and absent for `short`.
  - Dark and light modes both render without error (`ApprovalView(mode="light")`), and the two images differ.
  - The three catalogs hold every `approval.*` and `app.name` key (the existing i18n test already enforces identical keys; add one test that these keys exist in `en`).
  - Registration: `entry_points(group="agent_desk.views")` contains `approval`, and `cli.main(["preview", "approval", "--out", tmp])` returns 0 and writes 12 PNGs when the entry point comes from the installed metadata.
  - Locale: rendering the `short` frame with `loc="pt-BR"` differs from `loc="en"`.
- The existing `tests/test_theme.py` (no color literal outside `theme.py`) must keep passing; add `views/` to nothing, it scans the whole package.
- Visual acceptance is manual and independent: the verifier opens the 12 PNGs and checks "readable at 100% zoom" (see Verification).

## Implementation Order
1. **Variants (throwaway, not committed).** In the scratchpad, write one script that renders the `long` mock in landscape in four layouts using `theme.py` and the bundled font: (A) classic: header row, tool line, command block, strip; (B) title-bar: an inverted `primary` header bar with the counter, command below in a bordered box, strip as chips; (C) card: a large counter at left with the session and age stacked under it, the command in a panel at right; (D) prompt: no boxes, a `$ ` prompt before the command, metadata in a single dim line, strip as plain text with underlined keys. Also render A–D in portrait. Save them as PNGs.
2. **STOP: show the four landscape and portrait PNGs to the user and ask which layout to polish** (use the `AskUserQuestion` tool with the four options, and give the file paths). State a recommendation. Do not continue until the user answers; the choice changes `render.py` and the header grid.
3. `views/text.py` and `tests/test_view_text.py`; run that file only.
4. `approval/content.py`, `model.py`, `mock.py` and `tests/test_approval_content.py`; run that file only.
5. `approval/layout.py`, `views/strip.py`, `approval/render.py` in the chosen layout, `approval/__init__.py`, the catalog keys, the entry point; `uv sync`.
6. `tests/test_approval_view.py`; run `uv run agent-desk preview approval --out /tmp/pp01` and **look at all 12 PNGs** (open them with the image reader) before running anything else; fix what looks wrong (clipped text, overlapping chips, unreadable gray on gray, a glyph missing).
7. README. Then `check` once at delivery.

## Security Considerations
- Visual only, but the frame is where a user decides whether a command runs, so **the command must never be silently shortened**: the block shows the beginning of the input, states exactly how many lines are hidden, and (FN-06) lets the user scroll to the end. Never truncate with `...` in the middle of a line, and never drop lines without the indicator. Test it (`hidden_below` exact; character-level wrap loses nothing).
- Long single-line inputs must stay visible by wrapping, not by horizontal clipping: a hidden tail of a command is an approval risk.
- Mock data contains no real hostnames, tokens or paths; the `curl` in the long mock uses `example.invalid`.
- No network, no file access beyond the bundled font and the output directory.

## Pattern to Copy
- `src/agent_desk/theme.py` for frozen dataclasses with `slots`; `src/agent_desk/core/registry.py` for small pure typed modules; `tests/test_preview.py` and `tests/plugins/dummy.py` for how a view and `mock_frames()` are exercised through `cli.main(..., eps=...)`.

## Verification
- Command: `make check` (lint, `mypy --strict src tests`, pytest, `uv build` green; at least 30 new tests).
- Command: `uv sync && uv run agent-desk preview approval --out /tmp/pp01 && ls /tmp/pp01 | wc -l` prints `12`, and `ls /tmp/pp01` lists `short`, `long`, `edit`, `mcp`, `always-allow` and `empty`, each with `-landscape.png` and `-portrait.png`.
- Command: `uv run python -c "from PIL import Image; import glob; print(sorted({Image.open(p).size for p in glob.glob('/tmp/pp01/*.png')}))"` prints `[(320, 480), (480, 320)]`.
- Command: `AGENT_DESK_LOCALE=pt-BR uv run agent-desk preview approval --out /tmp/pp01-pt && AGENT_DESK_LOCALE=es uv run agent-desk preview approval --out /tmp/pp01-es` both succeed, and the Portuguese `short-landscape.png` shows `PERMITIR`, `NEGAR`, `TERMINAL`.
- Command: `uv run pytest tests/test_theme.py -q` passes (no color literal outside the theme).
- Manual check (the verifier does this too): open all 12 PNGs at 100% zoom. Each shows the header (product, `N of M`, session, age), the tool line, the command block, the binding strip with the knob hint; `long-*` shows the overflow indicator with a number; `edit-*` shows the path then `-`/`+` lines; `always-allow-*` shows the rule verbatim and `1 CONFIRM` / `2 BACK`; `empty-*` shows the empty message and only the knob hint; no text touches the edges; no glyph is a missing-character box.

## Out of Scope
- No queue, broker, daemon, socket, hook, device or network code; no key handling or knob handling; no live data (FN-06).
- No scrolling interaction (a `scroll` offset exists in the model and layout only so the indicator math is testable); no animation.
- No usage view, system frames or virtual display page (PP-02, PP-03, PP-04). The device-missing banner and the setup frames are PP-03.
- No rewriting of existing modules except adding catalog keys; do not touch `theme.py` unless a token is truly missing, and if one is, stop and tell the user first.
- Do not commit the throwaway variant scripts or their PNGs; do not commit the generated preview PNGs either.
- Do not add dependencies.

## Checkpoint
- `Checkpoint: nao`. The human gate is step 2 of the order above (layout choice), not a contract checkpoint.

---

# Layout decision (step 2 of the order, answered by the owner)

Four variants of the long `Bash` frame were rendered in both orientations: (A) classic header, (B) inverted title bar, (C) large counter beside a card, (D) bare terminal prompt. The chosen layout is a hybrid:

- **Binding strip as in D:** plain colored text (`1 ALLOW  2 DENY  3 TERMINAL`, the digit in bold), a divider above it, the knob hint on the right. No chips.
- **Command in a highlighted card, as in B and C:** a filled panel (`muted`), rounded by `Material.radius`.
- **One-line header, useful and highlighted:** counter (`2 of 3`, primary, bold), session label (bold), the task (the tool's `description`, muted), the waiting time on the right, and a divider line below. The word `Bash` is not shown: the command already starts with a `$ ` prompt. For every other tool (`Edit`, `Write`, MCP, unknown) the tool name stays visible, pinned at the top of the card, because there it is what the user is approving.
- In portrait the header does not fit one line, so the task moves to a second row; the strip flows onto a second row if a locale's labels do not fit.
