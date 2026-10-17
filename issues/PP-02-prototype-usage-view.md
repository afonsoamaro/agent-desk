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
- [ ] Preview command renders today, week, empty and cost/no-cost frames to PNG, both orientations
- [ ] Number formatting follows the active locale (`en`, `pt-BR`, `es`)
- [ ] No literal color, font or spacing outside the theme module
- [ ] No file reading or real data involved

## Dependencies
- FN-01
- PP-01 (shares header, strip and theme)
