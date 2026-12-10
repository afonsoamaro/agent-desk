# [FN-21] A liveness probe is not an off-contract request

## Type
Functional

## Description
`setup` and `remap` refuse to run while the daemon runs, and they find out with `transport.is_running`: it connects to the socket and closes without sending anything. The daemon reads that empty connection as a request line, finds nothing it can parse, and logs `request off-contract; dropped`. It also emits a `daemon.hook_round_trip` span with no attributes. Seen during FN-10's manual check: one warning and one empty span in `agent-desk run` for every refused `setup`.

The warning is meant for a malformed request, which is worth noticing. A probe is expected traffic, and today it is indistinguishable from a broken hook in the log.

## Requirements
- A connection that ends before sending any byte closes silently: no warning and no span.
- A connection that sends something that is not a valid request keeps the current warning, and the round-trip span stays as it is.
- `is_running` keeps working as now (a connect is live, refused or missing is dead). The fix lives in the daemon, not in the probe.

## Acceptance Criteria
- [ ] An empty connection logs nothing and records no span (test with caplog and the in-memory span exporter)
- [ ] An off-contract line still logs `request off-contract; dropped`
- [ ] `setup` refusing while the daemon runs leaves nothing in the daemon's log (manual check)
- [ ] `make check` green

## Dependencies
- FN-04, FN-10

---

# Implementation Plan

## Prerequisites
- FN-04 and FN-10 are done. Branch `fix/FN-21-silent-liveness-probe` from `main`.

## Priorities
1. A connection from another user still warns and still records its span: the peer check runs before anything is read.
2. A malformed line still warns.
3. An empty connection leaves no trace.

## Reusable Code Found
- `src/agent_desk/daemon/server.py` `_handle`: the only place a connection is read. `_record_decision_span` already passes `start_time` to a span created late.
- `tests/test_hook.py`: `_daemon`, `_send_raw`, `_spans`, `InMemorySpanExporter`.
- `src/agent_desk/daemon/transport.py` `is_running`: unchanged, used by the test as the real probe.

## Knowledge Registry
- Nothing in the registry answers this.
- Measured (2026-12-10, macOS): 300 of 300 probes end in `request off-contract; dropped`; none trips the peer check.

## Architecture Decisions
- `readline()` returning `b""` is the end of the stream with nothing sent: that, and only that, is a probe. A bare newline stays off-contract, and so does a partial line.
- The span is created at the end, with the start time taken when the connection arrived, so a probe never starts one that is then left open.
- A connection that stays open and sends nothing keeps its timeout warning: it did not end.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/daemon/server.py` | `_handle`: return silently on an empty line, span recorded in `finally` unless it was a probe. |
| `tests/test_hook.py` | The probe test and the off-contract test. |

## Testing Strategy
- `is_running` several times, then one valid event: the log has no warning, and the only round-trip span is the event's.
- Each kind of junk line (including a bare newline and a line cut before its newline) logs the warning once and records one span.

## Implementation Order
1. Tests (the probe one fails). 2. `_handle`. 3. `make check`.

## Pattern to Copy
- `tests/test_hook.py`: `test_a_connection_from_another_user_is_dropped_without_touching_the_broker`.

## Verification
- Command: `uv run pytest tests/test_hook.py tests/test_transport.py -q`, then `make check`.
- Manual check: `agent-desk setup` with the service running, and nothing new in the service's log.
- Done when: `make check` green and verify-it at 75 or more without veto.

## Out of Scope
- Changing the probe, or the timeout warning of a silent open connection.

## Checkpoint
- `Checkpoint: nao`
