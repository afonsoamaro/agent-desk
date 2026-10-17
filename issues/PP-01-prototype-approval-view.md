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
