# [FN-23] Timing tests that fail on a loaded machine

## Type
Functional · test hygiene

## Description
A few tests assert on real time: a signal arriving mid-write, keystrokes landing within a window, a loop reading at most once per interval. On a quiet machine they pass. With the machine loaded (another full pytest running alongside, as during FN-19's verification), each failed at least once in a full run and passed again alone:

- `tests/test_ch57x_tool.py::test_a_ctrl_c_during_the_write_lets_the_tool_finish`
- `tests/test_setup_console.py::test_a_line_of_only_pad_bytes_right_after_an_ignored_press_is_not_an_answer` (failing at line 181)
- `tests/test_providers.py::test_the_loop_reads_at_most_once_per_interval`

They failed on `main` as well as on the FN-19 branch, so the cause is the tests, not a change. A red run that a rerun turns green teaches everyone to rerun, and a real regression then hides behind "it's just flaky".

One test already handles this: `tests/test_hook.py::test_daemon_down_exits_0_with_empty_stdout_in_under_200_ms` skips when the load average is above twice the CPU count. That guard fits a test that measures speed; it does not fit a test of ordering or of a signal, which should pass at any load.

## Requirements
- Each of the three tests either stops depending on wall-clock time (a fake clock, an event the test waits on, a barrier instead of a sleep) or, only where the assertion is about speed itself, uses the same load guard as `tests/test_hook.py`, shared from one helper instead of copied.
- What each test proves stays the same: a weaker assertion is not a fix.
- Find the rest of the family before fixing: list every test that sleeps or reads `time.monotonic`/`time.time` against a fixed bound, and fix the ones that fail under load in the same way.
- No production code change, unless a test shows the code itself misbehaves under load (then the fix and its test go in this issue, with the finding written down).

## Acceptance Criteria
- [ ] The three tests pass 20 times in a row each while the machine runs a second full suite in parallel (stress command recorded in the issue)
- [ ] Two full suites run at the same time both finish with 0 failed
- [ ] Any test left on a load guard skips with a reason that names the load, and the guard lives in one helper
- [ ] `make check` green

## Dependencies
- FN-19
