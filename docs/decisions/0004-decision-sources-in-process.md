# 0004. Run decision sources in the daemon's process, one thread and event loop each

Status: accepted (checkpoint of FN-16).

## Context

A decision source is third-party code that can answer permission requests (`docs/plugins.md`). It may be slow, hang, block its thread, raise, or flood. None of that may delay the pad, the virtual display or a console answer: the issue's acceptance test is a source that blocks for 10 seconds while the pad answers at once.

Three ways to run it were weighed.

## Decision

Each enabled source runs in the daemon's process, on a daemon thread of its own with its own `asyncio` loop. The daemon loop hands a call over with `asyncio.run_coroutine_threadsafe` and measures the time limit on its own loop. A wrapper on the source loop signals completion back with `call_soon_threadsafe` in a `finally`. When the limit fires the call is cancelled (effective when the source loop next awaits), the source stays busy until the completion signal arrives, and no new call is sent meanwhile. A source busy longer than `hung_after` is disabled and its thread abandoned; it dies with the process.

## Spike result

Measured on 2026-12-03 on the owner's Mac (Apple Silicon, Python 3.14.7, switch interval 5 ms, load average about 12), with a throwaway script: a daemon loop with a 10 ms heartbeat and a source loop on a second thread, a 2 s limit on the daemon side.

| Case | Worst heartbeat lag | Notes |
|---|---|---|
| (a) the source calls `time.sleep(10)` | 11 ms | the limit fired at 2.00 s; the completion signal arrived at 10.00 s |
| (b) a pure-Python busy loop for 3 s | 20 ms | a few switch intervals; the limit fired at 2.01 s |
| (c) one C call holding the GIL (`sum(range(...))`, about 1 s here) | 1002 ms | the daemon loop stalls for the whole call |
| (d) a call cancelled while its loop is blocked for 1.5 s, then awaiting | 2 ms | the limit fired at 0.50 s; the coroutine saw `CancelledError` when its loop woke, and the completion signal arrived at 1.51 s |
| (e) completion signalled after the daemon loop closed | | `call_soon_threadsafe` raised `RuntimeError`, and nothing else |

The threshold set before the spike was 100 ms for case (b); above it, process isolation would have gone back to the owner.

## Alternatives that lost

- **Async on the daemon loop, with `asyncio.wait_for` around each call.** A source that blocks synchronously freezes the loop, and `wait_for` cannot fire while the loop is frozen: it fails the 10-second test by construction.
- **A subprocess per source.** It adds a wire protocol, a second schema, a process lifecycle and serialization. It still does not stop a malicious source: running as the same user, it can read the virtual display's token file and approve through the page, or read every transcript. What it would add is protection against a segfault, memory exhaustion and C code holding the GIL. For a first version those fail safe (the hook falls through to the terminal prompt) or are the same "trust the code you enable" problem.

## Consequences

- Not protected, and said so in `docs/plugins.md`: a malicious enabled source, C code that holds the GIL (case c), interpreter crashes and memory.
- The runner (`daemon/plugin_runner.py`) is generic: any plugin call with a daemon-side limit can use it.
- If a source with C-heavy work appears, or process isolation is ever wanted for another reason, the contract does not change: `SourceRequest`, `SourceResolved` and the answer results are plain data and can cross a process boundary as they are.
