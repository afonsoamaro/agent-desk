# [FN-13] Usage view from local transcripts

## Type
Functional

## Description
Fill the PP-02 frames with real data from the user's local Claude Code session transcripts, so the console is useful when nothing is pending.

## Requirements
- Reader for the JSONL transcripts under the Claude Code projects directory: per session, project (from `cwd`), timestamps and token usage fields.
- Incremental: remember file offsets; never re-read whole files every refresh.
- Today and this week, per project, top 5 + "+N more"; refresh at most once a minute.
- Cost only when a price table is configured; otherwise hidden (no guessed prices).
- Reads only; never writes to the transcripts directory. Lines it cannot parse are skipped and counted.
- Implemented as a `agent_desk.sources`-style data provider so another usage source can replace it by config.

## Acceptance Criteria
- [ ] Aggregation tested on fixture transcripts, including a malformed line and a session crossing midnight
- [ ] Incremental read tested (second refresh reads only appended bytes)
- [ ] Cost hidden without a price table
- [ ] Frames render with real fixture data (snapshot)
- [ ] `make check` green

## Dependencies
- FN-06
- PP-02
