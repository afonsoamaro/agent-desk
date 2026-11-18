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
