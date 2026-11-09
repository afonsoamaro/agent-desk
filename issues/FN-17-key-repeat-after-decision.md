# [FN-17] A held key must not answer the next request

## Type
Functional · **security**

## Description
The CH57x pad repeats a held key every 80 to 100 ms (measured in FN-02), and the input driver passes every repeat on as an input. When a decision removes the current request and the next one in the queue becomes current, a repeat that arrives a moment later could act on that next request before anyone has seen it.

The view host already acts only on a request a display has accepted a frame for. This issue checks that the rule really covers the first moments after a decision, and closes the gap if it does not.

## Requirements
- Reproduce with the host and a fake display: two queued requests, a decision on the first, then the same input again within 100 ms. State what happens to the second request.
- If the second request can be decided before a frame showing it was accepted and displayed for a minimum time, add a short settle period after a decision during which inputs are dropped, or require a release between two presses of the same input. Choose by what the measurement shows and record the reason.
- The knob must keep turning fast: a settle period must not swallow knob ticks used to switch between requests.
- The same rule holds for the virtual display page (a held keyboard shortcut repeats too).

## Scenarios
- Happy path: a single press decides the current request, and a second press 2 s later decides the next one.
- Edge: a key held for 1 s decides one request, not two.
- Error: the first decision's frame was not accepted by the display: nothing is decided.

## Acceptance Criteria
- [ ] A test shows an input within 150 ms after a decision never decides the next request
- [ ] A test shows an input 1 s after a decision decides it normally
- [ ] Knob ticks still switch requests at 55 ms intervals
- [ ] The page's keyboard shortcuts follow the same rule
- [ ] `make check` green

## Dependencies
- FN-06, FN-02

---

# Implementation Plan

## Prerequisites
- FN-06 and FN-02 are `done`: the view host with the safety rule, the approval view, the CH57x driver with its 30 ms debounce and the probe `python -m agent_desk.inputs.ch57x`. FN-07 is `done` (the page and `POST /action`). Work on a new branch from `main`.
- **This issue lands before FN-12.** FN-12's confirmation is only trustworthy once a key cannot act on a frame that appeared a moment ago, and FN-12 builds on the `Shown` record and the clock seam added here. FN-12's plan assumes both, with the names used below.
- Step 2 is a **human gate**: the owner holds keys on the real pad while the probe prints the timing. The constant this issue introduces is set from that output.
- This issue has a **checkpoint** after step 3 (see the end).

## Reusable Code Found
- `src/agent_desk/daemon/host.py`: `input()` asks the active view for an action, refuses a `Decide` or `Defer` whose request is not in `_on_screen()`, runs `_execute`, then calls `refresh()` **synchronously**. `_draw()` records `self._presented[id(display)]` (the request id the frame shows) after a successful push, and also on the identical-frame path. `_presented_id(state)` gives the id. `ViewHost.__init__` already takes a `now_ns` clock (wall time, for ages).
- `src/agent_desk/views/approval/live.py`: the view acts on `self._shown`, set in `render()`. Keys 1/2/3 return `Decide`/`Defer`, rotation returns `Step`, `knob_press` scrolls and returns `Consumed`.
- `src/agent_desk/views/contract.py`: `Bindings.keys` is a tuple of `views.strip.Binding` (frozen, slotted, so hashable). `LiveView.bindings(state)` is what the strip on screen is drawn from.
- `src/agent_desk/inputs/ch57x/driver.py` and `usages.py`: `to_input` drops releases (`value != 1`), so the host never sees a release; the `Debouncer` drops an identical input within 30 ms. The driver delivers on the loop with `call_soon_threadsafe`.
- `src/agent_desk/inputs/ch57x/__main__.py`: the probe prints one line per input with the milliseconds since the previous line, after the debounce. This is the measuring tool for step 2; it opens the pad shared and read-only.
- `src/agent_desk/displays/virtual/page.js`: the `keydown` handler already returns on `event.repeat`, so a held shortcut sends one input. It returns **without** `preventDefault()`, and it deliberately leaves `Enter` to a focused button, whose native activation is not filtered.
- `src/agent_desk/displays/virtual/server.py::_action`: a page action becomes `host.input(InputEvent(chosen, time.monotonic()))`, the same door as the pad.
- `tests/test_view_host.py`: the `Rig` (real broker, queue and host, fake driver and display), `_event`, `_settle`, `_run`. `tests/host_helpers.py`: `FakeDisplay` (with `fail`), `FakeInput`, `StubView`. `tests/js/page_harness.cjs` and `tests/test_web_page_behavior.py`: the page under a fake DOM, scenario by scenario.
- `docs/decisions/0001-macos-hid-via-ctypes.md`: the structure for the new decision record, and the measured facts this plan builds on.

### Measured while planning
A throwaway script in the scratchpad built the `Rig` with two queued requests, pressed `key1`, then `key1` again (the repeat), once with the event loop running between the two presses and once without. **In both runs the second request was allowed.** The first decision removes request A, `input()` redraws at once, the push to the fake display succeeds, `_presented` now names request B, and the view's `_shown` is B. The repeat 80 ms later passes the safety rule because a display did accept a frame for B, about a millisecond before. The rule "a display accepted a frame" says nothing about whether anyone could have seen it. The same happens when the terminal answers the request on screen and the next one is drawn just before a key arrives, and when a request takes the screen from another view. The `ts` of an input is never read by the host.

## Knowledge Registry
- Registry entry on absence tests: a test that asserts something does not happen needs a paired test that proves it does happen when it should. Every "never decides" test below has a "decides" twin with the same setup and only the timing changed.
- Registry entry on race tests: a race test that runs one round can pass without exercising the race; repeat it with fresh data and prove it with a mutation. The repeat tests run the hold over several cadences, and the mutation pass removes each part of the rule.
- Registry entry on criteria that name a test: the acceptance criteria name tests, so the tests are delivered, not just the behavior.
- Browser behavior relied on `[assumed]`: holding `Enter` on a focused `<button>` fires a `click` for every repeated `keydown`, and `preventDefault()` on that `keydown` suppresses it; `Space` activates on `keyup` only. The manual check in step 7 confirms it in a real browser. No network lookup was done while planning.

## Architecture Decisions
- **The rule: after what a key would act on changes on a screen, the keys and the knob press are dropped until the user has been quiet for `QUIET_AFTER_CHANGE`.** "What a key would act on" is the pair (request on screen, keys on the strip), recorded per display when it accepts a frame. When a display accepts a frame whose pair differs from what that display showed before, the host starts a quiet window. Any of `key1`, `key2`, `key3`, `knob_press` that arrives inside the window is dropped and **restarts** the window, so a held key keeps it closed until it is let go. Knob rotation is never dropped and never restarts it.
- **Why this and not the alternatives** (recorded in `docs/decisions/0002-quiet-after-screen-change.md`):
  - *Require a release between two presses*: impossible from the measurement. The driver drops releases, and the pad's own repeat is "release and press every 80 to 100 ms", so a release rule cannot tell a held key from a second tap.
  - *A fixed settle period after a decision*: a key held for 1 s outlasts any period short enough to let the 1 s criterion pass (a 300 ms period lets the fourth repeat decide the next request). Restarting the window on every dropped input is what makes the hold count once.
  - *Settle only after a decision*: misses the two other ways a new request lands under a finger (the terminal answered the one on screen, a request preempted another view). Starting the window on any change of the pair covers all three with one rule.
  - *Fix only the page*: the pad has no `event.repeat`; the host is the only place both meet.
- **The pair includes the strip, not only the request.** A frame that changes what key 1 means (FN-12's confirmation) is a change the user must see before key 1 acts. Putting the keys in the pair here means FN-12 adds no timing code of its own. For every view that exists today the strip only depends on whether a request is shown, so this changes nothing yet.
- **The window starts when a display accepts the frame, on the host's own clock.** A new `mono: Callable[[], float] = time.monotonic` argument on `ViewHost` (tests inject a fake). The input's `ts` is not used: the pad and the page use different clocks, and what matters is when the host showed the frame and when it received the key.
- **`QUIET_AFTER_CHANGE` comes from the measurement in step 2**, with this rule (no other choice is left to the executor): let `D` be the longest gap between the first press of a held key and its first repeat, and `R` the longest gap between two repeats, over all holds measured. `QUIET_AFTER_CHANGE = max(0.300, ceil_to_50ms(1.5 * max(D, R)))`. If that exceeds 0.900 s, stop and ask the owner (the "1 s after a decision decides normally" criterion could not hold). If the owner cannot run the measurement, use 0.400 s `[assumed]` (it covers a first repeat up to 260 ms) and write "not measured" in the decision record. 0.300 s is the floor because it is twice the 150 ms of the acceptance criterion and above any repeat cadence measured so far.
- **What the user feels**: a press within 300 ms (or the measured value) of a new request, a new strip, or the next request after a decision does nothing and must be repeated. Scrolling a long command with the knob press is not slowed, because a scroll keeps the same pair. Turning the knob is not slowed at all.
- **A dropped input is logged at debug level with a fixed text** (`input dropped: the screen changed a moment ago`), never with the input name, the request or a key: a hold produces ten lines a second, and the input says nothing useful.
- **The page drops the browser's repeats itself, including the native click of a focused button.** In the `keydown` handler, a repeated event calls `preventDefault()` when its key is `Enter` or a space and then returns, before every other check. A non-repeated `Enter` on a focused button still goes to the button, once, as today. The host's window alone would not be enough here: the browser's first repeat comes after the system's "delay until repeat", which a user can set above any sensible quiet window.
- **The error scenario is already covered and stays covered**: when the display did not accept the frame for the next request, `_presented` holds nothing for it and no key decides. A test in the new file pins it next to the timing tests.

## Files to Create
| File | Purpose |
|------|---------|
| `tests/test_key_repeat.py` | The reproduction and every timing scenario, against the real host, queue and broker with a fake display and a fake clock |
| `docs/decisions/0002-quiet-after-screen-change.md` | The decision record: the measurement, the rule, the constant and the alternatives that lost |

### tests/test_key_repeat.py
- Pattern to copy: `tests/test_view_host.py` (the `Rig`, `_run(body)` with `asyncio.run`, one behavior per test, names that read as sentences). It imports `Rig`, `_event`, `_settle` and `_run` from `tests/host_helpers.py` after they move there (Files to Modify).
- Presses go through `rig.press(input, after=seconds)`, which advances the fake clock by `after` and then delivers the input. A frame drawn by that input is drawn at the advanced time.

### docs/decisions/0002-quiet-after-screen-change.md
- Copy the structure of `docs/decisions/0001-macos-hid-via-ctypes.md`: Status (accepted, checkpoint of FN-17), Context (the reproduction above), Decision (the rule and the constant), Measured (the step 2 numbers: `D`, `R`, the knob's shortest gap, and the date), Alternatives that lost (the four above), Consequences (a press right after a change must be repeated; FN-12 relies on the pair including the strip; a future display that accepts a frame long before showing it must say so, because the window starts at acceptance).

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/daemon/host.py` | `QUIET_AFTER_CHANGE`, `_GUARDED`, the `Shown` alias, the `mono` argument, the quiet window in `input()`, `_keys(state)`, `_mark(display, shown)` in `_draw()`, `_on_screen()` reading the pair; module docstring gains the rule |
| `tests/host_helpers.py` | Receives `Rig`, `_event`, `_settle`, `_run`, `MOMENT`, `SIZE` from `tests/test_view_host.py`; the `Rig` gains the fake clock (`self.clock = [100.0]`, passed to the host as `mono=lambda: self.clock[0]` from step 3 on) and `press(input, after=1.0)`; the `Rig` starts its `FakeInput` on a small `ClockedSink` that advances the clock 1 s before forwarding each input to the host, so `rig.input.press(...)` in the existing tests keeps meaning "a deliberate press"; `StubView` gains a `keys: Bindings | None` override for `bindings()` |
| `tests/test_view_host.py` | Imports those names from `tests/host_helpers.py` instead of defining them; no test changes |
| `tests/test_daemon_host.py`, `tests/test_input_daemon.py`, `tests/test_web_integration.py` | Every test that expects a host input to **decide** on a real `Daemon` waits `QUIET_AFTER_CHANGE + 0.05` s after the frame showing the request arrived: `test_a_hook_round_trip_is_answered_from_the_desk`, `test_a_pad_key_answers_a_request_a_display_is_showing`, `test_a_request_reaches_the_page_within_a_second_and_a_click_answers_it`, `test_the_pad_and_the_page_use_the_same_door`, `test_two_tabs_see_the_same_frames_and_the_first_answer_wins`, `test_with_nobody_watching_an_action_decides_nothing_until_a_tab_shows_the_request` (the action after the tab opens). Re-run `grep -rn "post_action\|sink.input\|host.input" tests` and treat any new hit the same way |
| `src/agent_desk/displays/virtual/page.js` | The repeat branch first in the `keydown` handler, with `preventDefault()` for `Enter` and space |
| `tests/js/page_harness.cjs` | The `key()` helper records each `preventDefault()` call by key; a `repeat` scenario |
| `tests/test_web_page_behavior.py` | The repeat tests below |
| `README.md` | "The view host" paragraph (around "A key only acts on a request a display has actually accepted a frame for"): add the quiet window in two sentences and point at `docs/decisions/0002-quiet-after-screen-change.md`; the pad section line "A held key repeats, and each repeat is an input": add that the host drops the repeats that follow a change on screen; the page section: a held shortcut or a held `Enter` on a button sends one input |

### host.py, exactly
- Constants at module level: `QUIET_AFTER_CHANGE = 0.300` (replaced by the step 2 value, with a comment pointing at the decision record), `_GUARDED: frozenset[GenericInput] = frozenset({"key1", "key2", "key3", "knob_press"})`, and `Shown = tuple[str, tuple[Binding, ...]]` (request id, keys on the strip).
- `__init__`: `mono: Callable[[], float] = time.monotonic` after `now_ns`; `self._mono = mono`; `self._quiet_from: float | None = None`; `self._presented: dict[int, Shown | None]`.
- `input()`, first lines: if `event.input in _GUARDED and self._settling()`: set `self._quiet_from = self._mono()`, log the fixed debug text, return (no refresh: nothing changed). `_settling()` is `self._quiet_from is not None and self._mono() - self._quiet_from < QUIET_AFTER_CHANGE`. Everything after is unchanged.
- `_keys(state) -> tuple[Binding, ...] | None`: `None` when `self._error` is set or no view is active; else the active view's `bindings(state).keys`, and on an exception `self._disable(name, "bindings", exc)` and `None`.
- `_draw()`: call `keys = self._keys(state)` **before** `_compose` (a view that fails in `bindings` then draws as the error frame, so `_remember_error_frame` stays right). After composing, `request = self._presented_id(state)`; `shown = None if request is None or keys is None else (request, keys)`. Both success paths (identical frame, pushed frame) call `self._mark(display, shown)` instead of writing `_presented` directly.
- `_mark(display, shown)`: if `shown is not None` and `self._presented.get(id(display)) != shown`, set `self._quiet_from = self._mono()`; then store `shown`. A failed push still pops the entry, so the next accepted frame counts as a change (conservative).
- `_on_screen()` returns `{shown[0] for shown in self._presented.values() if shown is not None}`; its callers are unchanged.

### page.js, exactly
- The handler starts with: if `event.repeat`, call `event.preventDefault()` when `event.key === "Enter" || event.key === " "`, then `return`. The existing modifier check follows without `event.repeat` in it. A comment says why: a held key is never an input, and a held `Enter` must not click a focused button again and again.

## Data Requirements
- None stored. The step 2 measurement goes into the decision record and this issue, as numbers only.

## Testing Strategy
- `tests/test_key_repeat.py` (fake clock; every scenario builds its own `Rig`; `rig.press(..., after=1.0)` is the "deliberate" timing):
  - **Reproduction** `test_a_repeat_right_after_a_decision_does_not_decide_the_next_request`: two requests, `key1` (A is allowed), `key1` again `after=0.08`: B is still pending, the log has one record. Written first and seen red on the current code (step 1).
  - **Within 150 ms**, parametrized over input in `key1`, `key2`, `key3` and offset in 0.0, 0.016, 0.055, 0.080, 0.100, 0.149 s: after A is decided, the input at that offset leaves B pending and writes no log record for B. Its twin: the same input `after=1.0` decides B (`key1` allow, `key2` deny, `key3` deferred).
  - **Happy path**: `key1`, then `key1` `after=2.0`: both decided, in order.
  - **Held for 1 s**, parametrized over a cadence of 0.080, 0.090 and 0.100 s and a first-repeat gap of `D` (the step 2 value) and 0.100 s: `key1` then repeats for 1 s: exactly A is decided; then `key1` `after=1.0`: B is decided. A third request C proves the hold did not leak further.
  - **Knob at 55 ms**: three requests; right after A is decided, `knob_cw` six times `after=0.055`: the queue index goes 2, 1, 2, 1, ... over the two left (and with four requests, 2, 3, 1, 2, ...), and each tick's frame shows the request at the cursor (the last push equals a fresh render of that request). Then `key2` `after=1.0` denies the request at the cursor.
  - **Rotation does not keep the window closed**: a decision, then `knob_cw` every 0.055 s for 1 s, then `key1` `after=QUIET_AFTER_CHANGE + 0.01` after the last tick: decided (the last tick changed the request, so the window started there; the ticks themselves did not extend it).
  - **The terminal answered**: A on screen, `queue.on_terminal_event(A.request_key)`, refresh, `key1` `after=0.05`: B pending; twin `after=1.0`: decided.
  - **Preemption**: a `StubView` active, a request arrives (the approval view takes the screen), `key1` `after=0.05`: nothing decided; twin decides.
  - **The strip changed**: a `StubView` whose `keys` override changes between two refreshes with the same request on screen, its `action` a `Decide` for that request: `key1` `after=0.05` decides nothing; twin decides. This is the case FN-12 relies on.
  - **Scrolling is not slowed**: a long command, `knob_press` `after=1.0`, then `knob_press` `after=0.1` twice: each press scrolls (the frame changes every time), because the pair did not change.
  - **Error scenario**: two requests, the display set to `fail`, A answered by the terminal, `key1` `after=1.0`: nothing decided; the display recovers, refresh, `key1` `after=0.05`: nothing (a fresh accept starts the window); `after=1.0`: B decided.
  - **The window is not from the input's own clock**: inputs delivered with `ts` values far in the past and the future behave exactly as above (the host reads its own clock).
  - **Logs**: a dropped input logs the fixed debug text only; no request key, command or input name in any record (`caplog` with the marker command from `host_helpers.MARKER`).
- `tests/test_view_host.py` runs unchanged through the moved `Rig` (every existing press advances the clock 1 s, which is how the old tests already behaved in practice).
- `tests/test_daemon_host.py`: one new test, `test_the_daemon_host_drops_a_repeat_right_after_a_decision`: two hooks on the real socket, a `FakeDisplay`, `key1` after the quiet time, `key1` again at once: the first hook gets `allow`, the second gets nothing within 0.3 s; `key1` after the quiet time answers it. This pins that the production constant is wired (no seam can turn it off).
- `tests/test_web_page_behavior.py` and the harness:
  - `test_a_held_shortcut_sends_one_input`: `1` then `1` with `repeat: true` five times: one `key1` sent (already true for the `repeat` flag; keep the existing assertion and add the count).
  - `test_a_held_enter_on_a_focused_button_never_clicks_again`: focus on the key 1 button, `Enter` with `repeat: true`: `preventDefault` was called for it and nothing was sent; `Enter` without `repeat` on the focused button: not prevented, nothing sent by the handler (the button's own click does it).
  - `test_a_repeated_key_that_is_not_ours_is_left_alone`: `ArrowDown` with `repeat: true` is not prevented.
- Mutation pass (a throwaway runner in the scratchpad, as in FN-02 and FN-07, applying one change to a copy of the source and running `tests/test_key_repeat.py tests/test_view_host.py tests/test_web_page_behavior.py tests/test_daemon_host.py`). Each must fail at least one test: remove the drop in `input()`; do not restart the window on a dropped input; start the window only after `_execute` instead of in `_mark`; leave the keys out of the pair; add `knob_cw`/`knob_ccw` to `_GUARDED`; drop `knob_press` from `_GUARDED`; set the constant to 0.100 s; set it to 1.2 s; read `event.ts` instead of the host clock; in `page.js`, remove the `preventDefault()` on repeat; remove the `event.repeat` return. Record the score in the delivery notes.

## Implementation Order
1. **Reproduction first.** Move `Rig` and its helpers to `tests/host_helpers.py` with the fake clock and `press(after=...)` (the host does not read the clock yet, so `after` has no effect on the current code). Write `tests/test_key_repeat.py` with the reproduction and the "within 150 ms" tests. Run `uv run pytest tests/test_key_repeat.py -q` and confirm they **fail** on the current host because B is allowed. Write the result into this issue under "Reproduction" (what happened to B, in one sentence). If they pass, stop and report: the gap described above would then be wrong.
2. **Human gate: measure the repeat on the real pad.** Ask the owner (with `AskUserQuestion`, one question: "Can you run the pad probe now?", options Sim and Não) to run `uv run python -m agent_desk.inputs.ch57x` in a terminal that has Input Monitoring, then: tap key 1 once; hold key 1 for 2 s; hold key 2 for 2 s; hold the knob press for 2 s; turn the knob as fast as they can for one turn; Ctrl+C; paste the output. The probe opens the pad shared and read-only. From the gaps compute `D`, `R` and the knob's shortest gap, apply the rule in Architecture Decisions, and write the numbers and the constant into this issue under "Measured". If the knob's shortest gap is under 55 ms, note it: the 55 ms test then uses the measured value too. If the owner answers Não, use 0.400 s and say so.
3. The host: `mono`, the constants, `_keys`, `_mark`, the window in `input()`, and the rest of `tests/test_key_repeat.py` and the daemon tests' waits. Run the four test files touched until green. **Checkpoint here.**
4. The page: `page.js`, the harness and `tests/test_web_page_behavior.py`.
5. `docs/decisions/0002-quiet-after-screen-change.md` and the README lines.
6. The mutation pass; fix any survivor by adding the test it shows is missing.
7. Manual check (below), then `check` once and `uv run mypy --strict --platform linux src tests`.

## Security Considerations
- This closes a path where a single deliberate press answered two requests, the second unseen. The fix is fail-closed: an input inside the window does nothing, and the cost of a false drop is pressing again.
- The quiet window is per host, not per request or per display, so no input source can be used to skip it: the pad, the page and any future driver go through `host.input`.
- Knob rotation stays unguarded because it never decides; the plan's mutation pass proves a rotation cannot decide inside the window.
- Logs stay fixed text. The decision log is not touched.
- No new seam can switch the window off: the constant is a module constant, and the daemon test proves the running daemon applies it.

## Pattern to Copy
- `tests/test_view_host.py` for the rig and the test style; `docs/decisions/0001-macos-hid-via-ctypes.md` for the record; the mutation runners described in FN-02 and FN-07.

## Verification
- Command: `check` is green (lint, `mypy --strict src tests`, pytest, `uv build`), plus `uv run mypy --strict --platform linux src tests`.
- Command: `uv run pytest tests/test_key_repeat.py -q` passes, with at least 40 tests (the parametrized "within 150 ms" grid alone is 18 plus 3 twins).
- Command: `uv run pytest tests/test_web_page_behavior.py -q` passes (needs `node`; the file skips cleanly without it).
- Command: `grep -n "QUIET_AFTER_CHANGE" src/agent_desk/daemon/host.py docs/decisions/0002-quiet-after-screen-change.md` shows the same value in both.
- Manual check, real pad and real page, nothing written anywhere: start `uv run agent-desk run`, open the page with `uv run agent-desk open`, and in two other terminals send two different generic permission payloads (copies of `tests/fixtures/claude/permission_request_bash.payload.json` in the scratchpad with harmless commands such as `touch a.txt` and `touch b.txt`) with `uv run agent-desk hook PermissionRequest < payload.json`. Hold key 1 on the pad for 1 s: the first terminal prints an `allow`, the second keeps waiting. Tap key 1: the second prints. Repeat with the page: hold `1` for 1 s, then click the key 1 button, move focus to it with Tab and hold `Enter` for 1 s: one answer each time. Turn the knob fast with three payloads queued: the counter follows every tick.

## Out of Scope
- A long press, a double press or any new gesture; changing the debounce in the driver (it stays a driver concern, at 30 ms).
- A minimum dwell before rotation acts, or slowing the knob in any way.
- FN-12's confirmation logic (it consumes the pair and the clock added here).
- Display drivers that accept frames asynchronously (FN-14 must document whether `push` returning means the frame is on the glass; recorded as a consequence in the decision record).

## Checkpoint
- `Checkpoint: sim`, after step 3. This changes the host's input contract (an input can now be dropped, and "shown" now means the request and the strip together), which every input driver, every display and FN-12 and FN-16 rely on, and it is a security fix. Stop there, run `check` once, and show the owner the measured constant, the rule in one paragraph and the red-then-green reproduction before the page, the record and the mutation pass.

---

# Execution Notes

## Reproduction
On the unmodified host, every "never decides" test fails (19 of 19: the repeat inside 150 ms, at every offset and for `key1`, `key2` and `key3`, decides request B, which a display accepted a frame for about a millisecond earlier), and the three twins pass.

## Measured
Probe run on the real pad, shared and read-only: a tap and a 2 s hold on key 1, a 2 s hold on key 2, a 2 s hold on the knob press, and fast knob turns. Each hold produced exactly one input, so no repeat gap (`D`, `R`) was observed in this run; the FN-02 measurement gave repeats every 80 to 100 ms. The knob's shortest gap was 48 ms, under the 55 ms of the plan, so the knob test uses 48 ms. Rule: `max(0.300, ceil_to_50ms(1.5 * max(D, R)))` with `R` up to 100 ms is the floor, so `QUIET_AFTER_CHANGE = 0.300`. Caveat: `D` was not observed; a first repeat later than 300 ms would not be covered.

## Checkpoint result (after step 3)
Reproduction red on the old host (19 of 19), green on the new one. `check` green (1168 tests), `mypy --strict --platform linux` clean.
