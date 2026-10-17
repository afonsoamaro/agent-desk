# [FN-05] Approval queue and decision log

## Type
Functional

## Description
The queue holds pending permission requests across sessions, oldest first, and records every resolution to a decision log. This is the logic behind the approval view; pure and fully testable.

## Requirements
- Ordered oldest first; operations: `add`, `resolve(key, decision, by)`, `head`, `next`, `previous`, `count`.
- Resolution sources: `console` (pad or virtual display), `source` (a decision-source plugin), `terminal` (inferred from `PostToolUse` / `PermissionDenied` / `Stop`).
- First resolution wins; any later one for the same key is ignored and logged as `late`.
- Ending a session (`SessionEnd`) drops its pending requests as `abandoned`.
- Leave to terminal (`cancel`) removes the request from the queue and answers the hook with `pass`; it is logged as `deferred`.
- Decision log: JSONL in the data dir, one line per resolution: `ts`, `agent`, `session_id`, `cwd`, `tool_name`, a hash of the input (never the raw command), `decision`, `by`, `latency_ms`. Rotated by month.

## Acceptance Criteria
- [ ] Ordering, navigation and first-wins covered by unit tests, including a late console answer after a terminal answer
- [ ] `SessionEnd` and `cancel` behave as described
- [ ] The log never contains the raw tool input (test)
- [ ] Log rotation by month tested with a frozen clock
- [ ] `make check` green

## Dependencies
- FN-04
