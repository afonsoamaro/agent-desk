# [FN-18] Quota percentages: source and live indicator

## Type
Functional · discovery first

## Description
Show the session-window and weekly-quota percentages (PP-05) with real numbers on the LCD and on the virtual display page.

The open question is where the numbers come from. Do not assume: the first step is to find out, from primary documentation and from what Claude Code itself exposes locally, whether a public, supported source exists (a field the agent hands to its status line or hooks, a local file, an API), whether it needs the user's credentials, and what it reports exactly (the product shows percent already used, so a source that reports remaining is converted; which windows, how often it changes). The answer decides the design.

## Requirements
- **Discovery, recorded in `docs/decisions/`**: the source chosen, the alternatives that lost and why, what the numbers mean, the refresh rate, and what is needed from the user. A source that needs a credential the engine would have to store is rejected unless the owner decides otherwise.
- If no public source exists, the engine ships the indicator behind a **data provider** plugin (the same seam the usage view uses), shows "no data" by default and documents how a private plugin supplies the numbers.
- The view host passes the numbers to every view's frame the same way for the LCD and the page; a view never reads them itself.
- A stale reading is shown as "no data" after a timeout; the indicator never shows an old number as current.
- No percentage, token or account detail is written to logs or spans.

## Scenarios
- Happy path: with the source available, the corner shows `25% / 87%` on every frame within the refresh period.
- Edge: the source disappears mid-session; after the timeout the corner shows `- / -` and nothing else changes.
- Error: a malformed or out-of-range value (negative, above 100, not a number) is treated as no data.

## Acceptance Criteria
- [ ] Decision record written with the source, the alternatives and the meaning of the numbers
- [ ] The indicator shows real numbers on the LCD frames and on the page from the same state
- [ ] Stale, missing and malformed values render as no data (tests)
- [ ] No credential is stored by the engine, and nothing sensitive is logged
- [ ] `make check` green

## Dependencies
- PP-05
- FN-06
- FN-16 (the data provider seam, if the source is a plugin)

## Checkpoint
sim, after the decision record: the source shapes privacy and the plugin API.
