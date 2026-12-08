# [FN-23] Timing tests that fail or hang on a loaded machine

## Type
Functional · test hygiene

## Description
A few tests assert on real time: a signal arriving mid-write, keystrokes landing within a window, a loop reading at most once per interval. On a quiet machine they pass. With the machine loaded (another full pytest running alongside, as during FN-19's verification), each failed at least once in a full run and passed again alone:

- `tests/test_ch57x_tool.py::test_a_ctrl_c_during_the_write_lets_the_tool_finish`
- `tests/test_setup_console.py::test_a_line_of_only_pad_bytes_right_after_an_ignored_press_is_not_an_answer` (failing at line 181)
- `tests/test_providers.py::test_the_loop_reads_at_most_once_per_interval`

They failed on `main` as well as on the FN-19 branch, so the cause is the tests, not a change. A red run that a rerun turns green teaches everyone to rerun, and a real regression then hides behind "it's just flaky".

A worse case showed up on CI right after FN-19 merged (run 47948366642, attempt 1, commit 28cb663): the suite stopped printing after `tests/test_source_hub.py` (66%) and hung until the job's 15-minute timeout cancelled it. A rerun of the same commit passed in 70 s, and the three source files passed 15 times in a row locally. A test that can hang is a stronger signal than one that fails: something waits without a bound, in the test or in the code it drives.

One test already handles this: `tests/test_hook.py::test_daemon_down_exits_0_with_empty_stdout_in_under_200_ms` skips when the load average is above twice the CPU count. That guard fits a test that measures speed; it does not fit a test of ordering or of a signal, which should pass at any load.

## Requirements
- Each of the three tests either stops depending on wall-clock time (a fake clock, an event the test waits on, a barrier instead of a sleep) or, only where the assertion is about speed itself, uses the same load guard as `tests/test_hook.py`, shared from one helper instead of copied.
- What each test proves stays the same: a weaker assertion is not a fix.
- Find the rest of the family before fixing: list every test that sleeps or reads `time.monotonic`/`time.time` against a fixed bound, and fix the ones that fail under load in the same way.
- Find what hung on CI: give every wait in the source hub tests and the code they drive a bound, so a stuck wait fails with a message instead of running into the job timeout. Reproduce under load (two suites at once, or Linux in a container) before calling it fixed.
- No production code change, unless a test shows the code itself misbehaves under load (then the fix and its test go in this issue, with the finding written down).

## Acceptance Criteria
- [ ] The three tests pass 20 times in a row each while the machine runs a second full suite in parallel (stress command recorded in the issue)
- [ ] Two full suites run at the same time both finish with 0 failed
- [ ] Any test left on a load guard skips with a reason that names the load, and the guard lives in one helper
- [ ] No test can wait without a bound: a stuck wait in the source hub tests fails within seconds with a message (shown by a mutation that blocks the wait)
- [ ] `make check` green

## Dependencies
- FN-19

---

# Implementation Plan

## Prerequisites
- FN-19 merged (the suite pins `AGENT_DESK_LOCALE=en` in `tests/conftest.py`).
- Branch `chore/FN-23-load-sensitive-tests` from `main`.

## Priorities
1. What each test proves stays the same (a weaker assertion is not a fix).
2. No test can wait without a bound.
3. Pass under load without a load guard; the guard is only for assertions about speed itself.
4. No production code change (none is needed: see Findings).

## Findings from planning (reproduced, not guessed)
- **The CI hang is in the last 7 tests of `tests/test_source_hub.py`.** The GitHub log only shows complete lines: the 47-dot line of `test_source_hub.py` printed, and the line holding the remaining 7 tests (48 to 54 in collection order, from `test_a_name_provided_twice_loads_neither` to `test_too_many_refused_answers_disable_a_source_as_flood`) never completed. The async ones there await `good.answer_later(...)` and `asyncio.gather(*answers)` with no bound: `answer_later` wraps `run_coroutine_threadsafe` on the source's loop, and if that loop stops or the source is disabled before the coroutine runs, the future never resolves. The test file has 26 such unbounded awaits (`answer_later`, `gather`, `pending.future`, `answer`).
- **`test_a_line_of_only_pad_bytes_right_after_an_ignored_press_is_not_an_answer` is a test defect, not a code defect.** On a pipe, when the pad bytes and `yes\n` arrive in one read, `TextIOWrapper.readline` takes both into its buffer, `select` on the fd then sees nothing, and the answer is lost until the timeout. Probe: both lines written at once gives `TimedOut()` after 2.01 s. A real terminal in canonical mode returns one line per `read`, and setup only runs on a terminal (`setup/flow.py:193` refuses a non-interactive console), so production can't hit this. The fix is to run the test on a pty, as production does.
- **`test_a_ctrl_c_during_the_write_lets_the_tool_finish`** fires `_thread.interrupt_main` from a 0.2 s timer. Under load the `Popen` fork and exec can take longer than 0.2 s, so the KeyboardInterrupt lands before `run_process` enters its `try` and escapes. `interrupt_main` also only sets a flag, which a blocked `select` does not see, so the test only works because the child exits by itself at 0.6 s.
- **`test_the_loop_reads_at_most_once_per_interval`** counts reads inside a fixed 0.22 s window (`3 <= reads <= 6`). Under load fewer than 3 reads fit. The upper bound is what the test name claims, and it can be proved from the gaps between reads instead of a count in a window.
- Other upper-bound speed assertions (the family, to stress before touching): `tests/test_plugin_runner.py:114,134,141,178`, `tests/test_setup_console.py:125`, `tests/test_statusline.py:365`, `tests/test_sources_daemon.py:109,119`, `tests/test_source_hub.py:617`. The existing guard is `tests/test_hook.py:78-81`.

## Reusable Code Found
- `tests/test_hook.py:77-81`: the load guard (`os.getloadavg()[0] > 2 * cpu_count` gives `pytest.skip` with the load in the reason). It moves to the shared helper, and `test_hook.py` imports it.
- `tests/test_console.py:95-125`: the pty pattern (`os.openpty()`, `os.fdopen(terminal, "r", closefd=False)`, both fds closed in `finally`, `skipif win32`).
- `tests/test_source_hub.py:111-116`: `until()`, the bounded polling wait with an `AssertionError` message. The new `bounded()` follows its style.
- `tests/daemon_helpers.py`: the helper-module style (module docstring, plain functions).
- `ProviderPoller` already takes injectable `call`, `clock` and `monotonic_ns` (`src/agent_desk/daemon/providers.py:45-66`). Nothing needs to be added to it.

## Knowledge Registry
- `~/Code/afonsoamaro/.claude/knowledge/python-runtime.md`: `subprocess.run` that kills the child on Ctrl+C (why `run_process` loops on `Popen.communicate`), and the end signal by `call_soon_threadsafe` that arrives after the result (the FN-16 runner bug under load). Read both before touching `tests/test_ch57x_tool.py` and `tests/test_source_hub.py`.
- `~/Code/afonsoamaro/.claude/knowledge/testing-vitest.md`: "leitura de disco dentro do timeout cronometrado estoura sob carga" and "teste de corrida de uma rodada só" (prove by mutation). The principles apply to pytest too.

## Architecture Decisions
- **One helper module, `tests/timing_helpers.py`**, with `skip_when_loaded()` (the guard moved from `test_hook.py`) and `async bounded(aw, what, timeout=10.0)` (`asyncio.wait_for` that raises `AssertionError(f"timed out after {timeout}s waiting for {what}")`). 10 s is far above any normal wait here (the slowest bounded wait in these tests is `call_timeout=10.0` in the capped test, so that test passes `timeout=20.0`) and far below the CI job's 15 minutes.
- **`faulthandler_timeout = 120` in `[tool.pytest.ini_options]`.** It is built into pytest (no new dependency). If any test still hangs on CI, the log then shows every thread's stack after 2 minutes instead of a silent cancel. It reports and does not fail, so it is a diagnostic, not a fix.
- **The console test moves to a pty.** That is the production condition, and it makes "pad bytes and the answer in one write" safe. Ordering comes from events, not sleeps: the listener sets an event when the press is handed out, and the test writes the pad line only after the post-press discard has run (`_discard_pending` spied through `monkeypatch` on `agent_desk.console._discard_pending`, which sets an event on its first call after the press). `STRAY` is raised to 30 s in this test only, so "right after the press" doesn't depend on scheduling. The sibling test `..._with_no_press_nearby_is_an_enter` stays as it is.
- **The Ctrl+C test uses a real SIGINT aimed at the main thread** (`signal.pthread_kill(threading.main_thread().ident, signal.SIGINT)`), sent by a watcher thread once the child has written a `started` marker file. The child then waits for a `go` marker (bounded, 10 s) before it reads stdin, and `on_interrupt` creates `go`. So the interrupt always lands while `run_process` is in `communicate`, the tool finishes only after the interrupt was handled, and no sleep is involved. A real SIGINT interrupts the blocked `select` (PEP 475 runs the handler), which `interrupt_main` doesn't.
- **The poller test proves the bound from the gaps between reads.** `FakeProvider.read` records `time.monotonic()`. The test waits (with `bounded`) until 4 reads have happened, stops, and asserts every gap `>= interval - time.get_clock_info("monotonic").resolution`. asyncio may fire a timer up to one clock resolution early, which is why the tolerance is there. The "keeps reading" side is the 4 reads arriving within the bound.
- **No load guard on the three named tests.** The guard is only applied to a family test that fails under stress *and* asserts speed itself (an upper bound on elapsed time); an ordering or signal test gets restructured instead.

## Files to Create
| File | Purpose |
|------|---------|
| `tests/timing_helpers.py` | `skip_when_loaded()` and `bounded()` |

### tests/timing_helpers.py
- Copy the docstring and plain-function style of `tests/daemon_helpers.py`.
- `skip_when_loaded() -> None`: the body of `tests/test_hook.py:78-81`, unchanged in behaviour; the skip reason names the load: `f"machine too busy for a timing test (load {load:.0f})"`.
- `async def bounded[T](aw: Awaitable[T], what: str, timeout: float = 10.0) -> T`: `asyncio.wait_for`, and on `TimeoutError` raise `AssertionError(f"timed out after {timeout:g}s waiting for {what}")` from `None`.

## Files to Modify
| File | Changes |
|------|---------|
| `pyproject.toml` | `faulthandler_timeout = 120` under `[tool.pytest.ini_options]` |
| `tests/test_source_hub.py` | every await on `answer_later`, `gather`, `pending.future` and a stored answer future goes through `bounded()` |
| `tests/plugins/sources.py` | nothing, unless step 1 shows the hang is in a source |
| `tests/test_setup_console.py` | the pad-bytes test on a pty with event ordering |
| `tests/test_ch57x_tool.py` | the Ctrl+C test with markers and a real SIGINT; `_script` gains `wait_for_go` |
| `tests/test_providers.py` | the interval test by gaps; `FakeProvider` records read times |
| `tests/test_hook.py` | imports `skip_when_loaded` instead of its inline guard |
| family files | only those that fail the stress in step 5, each fixed the same way |
| `issues/FN-23-load-sensitive-tests.md` | the stress command and the results |

### tests/test_source_hub.py
- `bounded(good.answer_later(...), "answer accepted")`, `bounded(asyncio.gather(*answers), "capped answers", timeout=20.0)`, `bounded(pending.future, "decision")`, and the same for every other unbounded await (26 sites by `grep -n "await good.answer_later\|await asyncio.gather\|await pending.future\|await answer\b"`, plus other sources' `answer_later`).
- Keep `until()` as it is. Don't change any limit or assertion.

### tests/test_setup_console.py
- A small pty fixture next to `pipe`: `os.openpty()`, reader `os.fdopen(terminal, "r", encoding="utf-8", closefd=False)`, yields `(reader, controller)`, closes both in `finally`; `skipif win32`.
- In `test_a_line_of_only_pad_bytes_right_after_an_ignored_press_is_not_an_answer`, the press is queued directly (no timer). `FakeListener` gets an optional `taken: threading.Event` set when `next_press` returns a press. `_discard_pending` is wrapped so that a call after `taken` is set sets `flushed`. A writer thread waits `flushed.wait(10)` (an assert on its result) and then writes `"\x1b[1;2P\nyes\n"` in one `os.write` to the controller. `STRAY` is set to 30 via `monkeypatch.setattr(TerminalConsole, "STRAY", 30.0)`. Same assertion: `answer == Typed("yes")`.

### tests/test_ch57x_tool.py
- `_script(..., wait_for_go: Path | None = None)`: when given, the child writes `<record>.started` before anything else, then polls for `wait_for_go` every 10 ms for at most 10 s, then reads stdin as today.
- The test: a watcher thread waits for the `started` file (bounded 10 s), then `signal.pthread_kill(main_ident, signal.SIGINT)`; `on_interrupt` appends `"wait"` and touches `go`. Same three assertions as today. The watcher is joined in `finally`.

### tests/test_providers.py
- `FakeProvider.read` appends `time.monotonic()` to `self.read_at`.
- The test: start, `await bounded(until-4-reads, "4 reads")` (a local polling loop on `provider.reads` with `asyncio.sleep(0.01)`, wrapped in `bounded`; don't import from `test_source_hub.py`), stop, then assert every consecutive gap is `>= 0.05 - resolution`, with the gaps in the failure message.

## Data Requirements
- None.

## Testing Strategy
- The changed tests are the tests. Each fix is proved by mutation, run by hand and recorded in the issue:
  - Poller: remove `await asyncio.sleep(self._interval)` from `ProviderPoller.run`, and the gap test must fail.
  - Ctrl+C: make `run_process` re-raise `KeyboardInterrupt`, and the test must fail.
  - Console: set `STRAY = 0` in the test, and it must fail with `Typed("")`.
  - Hang: in `tests/plugins/sources.py`, make `answer_later`'s `go()` await a never-set `asyncio.Event` first. `test_answers_waiting_for_a_verdict_are_capped` must fail within ~20 s with the `bounded` message (acceptance criterion 4).
- Restore each mutant, and run with `PYTHONDONTWRITEBYTECODE=1` after deleting `__pycache__` (registry: `python-runtime.md`, the mutation `.pyc` pitfall).

## Implementation Order
1. **Riskiest first: reproduce the hang.** Add `faulthandler_timeout = 120` (shortened to 20 for this run only, via `-o faulthandler_timeout=20`) and run `tests/test_source_hub.py` 30 times while a full suite runs in a loop in the background (the stress command below). If a stack dump appears, write the test and the awaited call into the issue's Delivery notes; if it points at production code (the hub, the runner), stop and report before fixing. If 30 runs don't reproduce it, write that down too and go on: `bounded()` is the fix either way.
2. `tests/timing_helpers.py`, and `tests/test_hook.py` switched to it.
3. `tests/test_source_hub.py` through `bounded()`.
4. The three named tests (console, ch57x, providers).
5. The family stress: two full suites at once, 3 times. Fix only the tests that fail, each by restructuring, or by `skip_when_loaded()` if it asserts an upper bound on elapsed time.
6. Mutations (Testing Strategy), acceptance runs, delivery notes in the issue, then `check`.

## Stress command (recorded for the acceptance criteria)
Run with `bash` from the repo root:
```bash
( while true; do uv run pytest -q -p no:cacheprovider >/dev/null 2>&1; done ) & BG=$!
ok=0
for i in $(seq 20); do
  uv run pytest -q -p no:cacheprovider \
    "tests/test_ch57x_tool.py::test_a_ctrl_c_during_the_write_lets_the_tool_finish" \
    "tests/test_setup_console.py::test_a_line_of_only_pad_bytes_right_after_an_ignored_press_is_not_an_answer" \
    "tests/test_providers.py::test_the_loop_reads_at_most_once_per_interval" && ok=$((ok+1))
done
pkill -P $BG; kill $BG
echo "passed $ok of 20"
```
Two suites at once: `uv run pytest -q -p no:cacheprovider > /tmp/fn23-a.txt 2>&1 & uv run pytest -q -p no:cacheprovider > /tmp/fn23-b.txt 2>&1; wait; tail -1 /tmp/fn23-a.txt /tmp/fn23-b.txt`.

## Security Considerations
- Tests stay inside temp dirs (`short_dir`, `tmp_path`); no test touches the real home, config, data dirs or `~/Library/LaunchAgents`. No `service` or `launchctl` call.
- The SIGINT goes only to this process's own main thread, never to a process group.

## Pattern to Copy
- `tests/test_console.py:95-125` for the pty test.
- `tests/test_source_hub.py:111-116` (`until`) for `bounded`'s message style.
- `tests/daemon_helpers.py` for the helper module.

## Verification
- Command: the stress command above (expected `passed 20 of 20`), the two-suites command (expected `0 failed` in both tails), and `check`.
- Every number in the acceptance criteria is measured by the stress commands above (20 of 20, 0 failed), by the mutation run of `bounded` (fails within ~20 s), and by `check`'s counts.
- Done when: `check` is green, both stress commands pass, and the 4 mutations are killed. The delivery carries `check` counts per step, the stress outputs, the mutation results, the step-1 reproduction result, and the verify-it report.

## Out of Scope
- No production code change, unless step 1 shows production misbehaving. The pipe buffering finding above is test-only (setup refuses a non-terminal).
- Don't add `pytest-timeout`, `pytest-xdist` or any other dependency.
- Don't loosen any bound or count (`3 <= reads <= 6` becomes the gap proof, not `1 <= reads`).
- Don't touch the CI workflow's timeout.
- Don't refactor the other `test_setup_console.py` tests onto the pty.

## Checkpoint
- `Checkpoint: nao`

---

# Delivery notes

## Step 1: reproducing the hang
`tests/test_source_hub.py` ran 30 times with `-o faulthandler_timeout=20` while a full suite looped in the background: 30 of 30 passed (5 to 10 s each), no stack dump. The hang did not reproduce on the Mac. Every await in the file now goes through `bounded()` (35 sites: 21 `answer_later`, 7 `pending.future`, the capped `gather`, a stored answer, 3 `hub.stop`, `to_thread` and `verdict`), and `faulthandler_timeout = 120` makes any future CI hang print every thread's stack.

## What changed
- `tests/timing_helpers.py`: `skip_when_loaded()` (moved from `tests/test_hook.py`, which now imports it) and `bounded()`.
- `tests/test_setup_console.py`: the pad-bytes test runs on a pty, ordered by events (`FakeListener.taken`, a spy on `_discard_pending`), with `STRAY` widened to 30 s in that test only.
- `tests/test_ch57x_tool.py`: the Ctrl+C test is ordered by marker files and sends a real SIGINT to the main thread. **Deviation from the plan:** the test also installs `signal.default_int_handler` for its duration and restores the previous one. The first stress round showed why: a suite started with `&` by a script inherits SIGINT ignored (`signal.getsignal` gives `1`), so no Ctrl+C arrives at all, and the test failed 3 of 3 times in the background suite while passing in the foreground one. That is deterministic, not load; the old `interrupt_main` version had the same blind spot.
- `tests/test_providers.py`: the interval test proves the bound from the gaps between reads (every gap `>= interval - clock resolution`) after 4 reads, bounded.
- No production code changed.

## Stress results
- The three tests, 20 runs with a full suite looping in parallel (command in the plan): `passed 20 of 20`.
- Two full suites at once, 3 rounds, after the SIGINT fix: 3113 passed in all six suites, 0 failed.
- Family: no other timing test failed in the six concurrent suites, so no other test was changed and no test besides `test_hook.py`'s uses the load guard.

## Mutations (all killed)
| Mutant | Result |
|---|---|
| `ProviderPoller.run` sleeps `0` instead of the interval | gap test fails |
| `run_process` re-raises `KeyboardInterrupt` | the interrupt escapes, the run aborts (`no tests ran`) |
| `STRAY = 0` in the pad-bytes test | fails with `Typed("")` |
| `answer_later`'s coroutine awaits a never-set event | fails in 20 s with `timed out after 20s waiting for capped answers` (and 10 s for a plain answer), instead of hanging |

## Found, out of scope
- One of the six concurrent suites printed a `PytestUnraisableExceptionWarning`: an asyncio `_SelectorTransport` left open by an earlier test was collected during `tests/test_quota_indicator.py`. A warning, not a failure, and unrelated to timing.
