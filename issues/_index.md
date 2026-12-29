# Issues Index

Execution order: FN-00 → FN-00b → FN-01 → FN-02 (riskiest: macOS input) → prototypes → the rest by dependency. FN-98 can run any time after FN-00b. Issues marked **security** carry explicit protections; issues with a checkpoint stop for review after the step named in them.

## Setup

| Issue | Name | Status | Dependencies |
|-------|------|--------|--------------|
| FN-00 | Quality baseline: the four checks | done | — |
| FN-00b | Git repository and GitHub | done | FN-00 |
| FN-01 | Scaffold: layout, CLI, theme, i18n, telemetry, plugin groups | done | FN-00b |
| FN-98 | CI running the same four checks | done | FN-00, FN-00b |

## Prototype Issues (visual skeleton first)

| Issue | Name | Status | Dependencies |
|-------|------|--------|--------------|
| PP-01 | Prototype: approval view frames | done | FN-01 |
| PP-02 | Prototype: usage view frames | done | FN-01, PP-01 |
| PP-03 | Prototype: system frames | done | PP-01 |
| PP-04 | Prototype: virtual display page | done | PP-01 |
| PP-05 | Prototype: quota indicator on every frame | done | PP-01, PP-02, PP-03, PP-04 |
| PP-06 | Prototype: 3D-printed desk enclosure for the screen and the pad | done | — |

## Functional Issues

| Issue | Name | Status | Dependencies |
|-------|------|--------|--------------|
| FN-02 | macOS input driver: CH57x pad in shared mode | done | FN-01 |
| FN-03 | Neutral event schema and Claude Code adapter (checkpoint) | done | FN-01 |
| FN-04 | Daemon, socket and hook round trip (security, checkpoint) | done | FN-03 |
| FN-05 | Approval queue and decision log | done | FN-04 |
| FN-06 | View host and live approval view | done | FN-05, PP-01, PP-03 |
| FN-07 | Virtual display server (security, checkpoint) | done | FN-06, PP-04 |
| FN-08 | Device identity, `devices` and config file | done | FN-02 |
| FN-09 | `remap`: pad keys that never reach other apps | done | FN-02, FN-08 |
| FN-10 | `setup`: interactive device selection | done | FN-08, FN-09, PP-03 |
| FN-11 | `install-hooks` / `uninstall-hooks` (security) | done | FN-04 |
| FN-12 | "Always allow" with two-step confirmation (security) | done | FN-06, FN-17 |
| FN-13 | Usage view from local transcripts | done | FN-06, PP-02, FN-08 |
| FN-14 | Turing 3.5" display driver (experimental on macOS) | done | FN-06, FN-08, FN-10 |
| FN-15 | `service`: run at login on macOS | done | FN-04, FN-02 |
| FN-16 | Decision sources plugin API (security, checkpoint) | done | FN-05, FN-08 |
| FN-17 | A held key must not answer the next request (security) | done | FN-06, FN-02 |
| FN-18 | Quota percentages: source and live indicator (discovery first) | done | PP-05, FN-06, FN-08, FN-13 |
| FN-19 | Tests that pass under any system locale | done | FN-01 |
| FN-20 | Block the pad's keys before they reach the focused app | done | FN-08, FN-09 |
| FN-21 | A liveness probe is not an off-contract request | done | FN-04, FN-10 |
| FN-22 | Reserved area: keep information off a damaged part of the screen | done | FN-06, FN-10, FN-14 |
| FN-23 | Timing tests that fail or hang on a loaded machine | done | FN-19 |
| FN-24 | Reserved area as a notch: give up only the corner, not a whole band | done | FN-22 |
| FN-25 | Printable file for the desk enclosure (waits for the owner to print the test pieces) | todo | PP-06 |
| FN-99 | Finishing and opening the repository (security) | done | all |

## First usable milestone

FN-00 → FN-00b → FN-01 → FN-03 → FN-04 → FN-05 → PP-01 → PP-03 → FN-06 → PP-04 → FN-07 → FN-11: approving a real Claude Code prompt from the browser. The pad joins with FN-02 → FN-08 → FN-09.
