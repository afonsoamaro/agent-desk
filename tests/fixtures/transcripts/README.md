# Transcript fixtures

Synthetic Claude Code session transcripts for the usage provider's tests. The shape (one JSON object
per line, `assistant` lines with `message.usage`, streamed repeats of one response, a resumed
session that copies earlier lines, a subagent file under `<session>/subagents/`) mirrors what was
measured on real transcripts while planning FN-13; no line comes from a real transcript. Names, ids
and models are generic (`/work/billing-api`, `msg_0001`, `claude-example-1`).

The week is Monday 2026-11-16 to Sunday 2026-11-22; the tests read it at 2026-11-18 15:00 in
`America/Sao_Paulo` (UTC-3). `session-d.jsonl` holds the malformed lines on purpose (bad JSON, a
JSON array, a naive timestamp, a synthetic zero line and a final line without a newline).
