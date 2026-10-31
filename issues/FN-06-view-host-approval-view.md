# [FN-06] View host and the live approval view

## Type
Functional

## Description
Connect the PP-01 frames to the real queue: the view host routes generic inputs to the active view, renders frames for each display, and lets the approval view take over the screen when a request arrives.

## Requirements
- View contract: `render(size, state) -> Image`, `on_input(input) -> Action | None`, `bindings() -> labels`, and an optional `wants_focus()` for preemption.
- Default bindings: key1 = yes, key2 = no, key3 = cancel; a view may override. The binding strip always reflects the active view's bindings.
- Knob rotation switches views unless the active view captures it; knob press selects or acts as a fourth button.
- Preemption: a new request switches to the approval view; when the queue empties, the previous view returns.
- Approval view bindings: key1 allow, key2 deny, key3 leave to terminal, knob ccw/cw previous/next request, knob press scroll the command.
- Render only on change; send changed regions to displays that support partial updates.
- A view raising during render or input is disabled and replaced by the error frame from PP-03.

## Acceptance Criteria
- [x] With a fake input driver and fake display, pressing key1 on a pending request produces an `allow` decision for that request
- [x] Preemption and return to the previous view tested
- [x] Binding strip text matches the active view in rendered frames (snapshot test)
- [x] A failing view is disabled without stopping the host
- [x] No re-render when nothing changed (test counts renders)
- [x] `make check` green

## Dependencies
- FN-05
- PP-01
- PP-03

---

# Implementation Plan

## Prerequisites
- FN-05 (queue), PP-01 (approval frames) and PP-03 (system frames) are `done`. Work on a new branch `feat/FN-06-view-host` from `main`, and open a pull request against `main` when done (the `main` branch only receives code through pull requests).
- No device, no network, no config file. The host is exercised with fake inputs and fake displays.
- This issue has a **checkpoint** after step 1 (the shared contract). Stop there, run `check` once, and show the owner the contract before building on it: the view, display and input contracts are consumed by the usage view, the always-allow flow, the virtual display, the physical display driver and the decision sources.

## Reusable Code Found
- `src/agent_desk/daemon/queue.py`: `ApprovalQueue` already has `current()`, `index()` (1-based, 0 when empty), `count()`, `next()`, `previous()`, `defer(pending_id)` and `resolve(pending_id, decision)` (first resolution wins; a late or mismatched answer is logged and applied to nothing). The host adds no decision logic of its own.
- `src/agent_desk/daemon/broker.py`: `Pending` carries `id`, `request_key`, `session_id`, `submitted_ns` (the age of a request) and the `Event`. `Broker.pending()` is oldest first. The broker only notifies on **completion** (`subscribe`); nothing tells a listener that a request was added or that the cursor moved. Step 2 adds that.
- `src/agent_desk/core/events.py`: `Decision(request_key, behavior, by, ...)` with `by="console"` for an answer that comes from the desk.
- `src/agent_desk/views/approval/`: `describe_tool` and `format_age` (`content.py`), `ApprovalModel` (`model.py`), `render(model, orientation, theme, loc)` (`render.py`), whose `layout_body` result already knows `hidden_below`. `mock.py::_model` builds a model from raw tool input: the live view needs the same builder, so it is extracted (second use).
- `src/agent_desk/views/system/frames.py::render_error(size, theme, loc, view_name, error_id)`: the frame a failed view becomes (PP-03). `views/strip.py`: `Binding` and `draw_strip` (the binding strip). `views/orientation.py`: `SIZES`, `orientation_of(size)`.
- `src/agent_desk/theme.py::get_theme`, `src/agent_desk/i18n.py::t` and `resolve_locale`.
- `src/agent_desk/daemon/server.py::Daemon`: owns the broker and the queue, runs on the event loop, has `start`/`stop`. `_route` has a comment saying the host will listen to the other event kinds; this issue does not use them (see Out of Scope).
- Tests: `tests/test_queue.py` shows the pattern (a `Clock` fake, an `_event(...)` builder, `asyncio.run(scenario())` inside a synchronous test; there is no pytest-asyncio). `tests/daemon_helpers.py::RunningDaemon` runs a real daemon on a thread.
- `src/agent_desk/core/registry.py` already names the entry-point groups `agent_desk.inputs` and `agent_desk.displays`, and both packages exist empty. Loading drivers from them is not done here.

## Knowledge Registry
- Entries relied on (family registry): Pillow rectangles include their last pixel; text advance depends on libraqm, so tests compare against measured metrics and never against a fixed column count; the color-literal guard in the theme test now ignores `<name>#<hex>` ids, which is the format of the error id built here.
- No registry entry covers a view host, so the design below was reasoned from the code and the queue's own rules. Candidates for entries once validated: (1) a decision key must act on the request that was **drawn**, not the one that is current now; (2) a UI that can approve a command needs a single door from input to decision.
- The implementer reads before touching code: the queue module docstring (it never decides anything on its own) and the PP-01 and PP-03 modules it calls.

## Architecture Decisions
- **The host never decides.** `ViewHost` turns an input into a decision only when a view returns a `Decide` action for that input. A queue change, a tick, a preemption or a display attach can never resolve a request (a test proves it by running all of them with no input). Exactly one place in the host builds a `Decision`.
- **Approve what the user saw.** The approval view remembers the request it drew (`id` and `request_key`) at render time, and `key1`, `key2` and `key3` act on **that** request, never on whatever is current when the key arrives. If it was answered in the meantime (the terminal won), `queue.resolve` reports `late`, it is logged, and nothing is applied to the request that replaced it on screen. Without this, a request replacing the one on screen between draw and press would be approved unseen.
- **Names.** The existing `agent_desk.core.views.View` is the preview contract (`mock_frames()`), kept unchanged for `agent-desk preview`. The runtime contract is `LiveView`, in the new `src/agent_desk/views/contract.py`, with a `BaseLiveView` that gives the optional parts a default. This is a deliberate deviation from the issue's "View contract" wording to avoid two types named `View`.
- **The contract takes a state object.** The issue writes `render(size, state)`, `on_input(input)` and `bindings()`. Approval needs the queue to decide what to draw and which key does what, so every method receives a read-only `ViewState`: `on_input(input, state)` and `bindings(state)`. `ViewState` holds a `QueueSnapshot` (tuples of `RequestInfo`, never the broker), the theme and the locale.
- **`LiveView` methods:** `render(size, state) -> Image`, `on_input(input, state) -> Action | None`, `bindings(state) -> Bindings`, `wants_focus(state) -> bool` (default `False`), `state_key(state) -> Hashable`. `state_key` is a small summary of everything the frame depends on, including the formatted age; the host re-renders only when it changes, which is what "render only on change" means.
- **Actions** (frozen dataclasses): `Decide(request_id, request_key, behavior)` with `behavior` `allow` or `deny`, `Defer(request_id)` (leave it to the terminal), `Step(delta)` (move the queue cursor), `Consumed()` (the view handled the input itself, for example scrolling). `on_input` returning `None` means "not mine": the host then applies the default (knob rotation switches views, anything else is ignored).
- **Default bindings** (`default_bindings(loc)`): `1 YES`, `2 NO`, `3 CANCEL`, from the catalog. A view overrides `bindings`. `Bindings(keys, hint, hint_short)` is exactly what `draw_strip` takes; the view draws its own strip from `bindings(state)`, so the strip cannot disagree with the bindings.
- **Display and input contracts** are defined here because this is the first consumer. `Display` (protocol): `name`, `size`, `supports_partial`, `push(image, region)` where `image` is the whole frame and `region` is the changed box `(left, top, right, bottom)` or `None` for a full push. `InputDriver` (protocol): `name`, `start(sink)`, `stop()`; `InputSink` (protocol): `input(event)`. `GenericInput` is `key1`, `key2`, `key3`, `knob_press`, `knob_cw`, `knob_ccw` and `InputEvent` is `(input, ts)`. Connect and disconnect reporting is added by the issue that implements a real driver; do not add it here.
- **Rendering.** For each change the host renders once **per display, at that display's own size**. It pushes the changed box only when the display supports partial updates and the frame has the same size as the last one; otherwise a full push. An identical frame is not pushed.
- **Preemption.** The first view whose `wants_focus` is true takes the screen when it starts wanting it; the view that was active is remembered, and returns when no view wants focus any more (or the first enabled view, if that one was disabled). The approval view wants focus while the queue is not empty.
- **A failing view is disabled, never fatal.** An exception from `render`, `on_input`, `wants_focus`, `state_key` or `bindings` disables that view for the rest of the run and puts the PP-03 error frame on the screen, with the view name and the id `view:<name>#<4 hex>` (first 4 hex of the SHA-256 of `<name>:<method>:<exception class>`). Any input dismisses the error frame and activates the first enabled view; that input does nothing else (the user never acts on a view they cannot see). The failure is logged as fixed text with the id and the exception **class** only, never the message or a traceback (an exception message can carry a command).
- **A failing display does not stop the host.** A `push` that raises is logged once per display as fixed text and the next frame is tried again.
- **Scrolling.** `knob_press` scrolls the command: `scroll` jumps by 5 rows, and wraps to the top when the last render had nothing hidden below. `scroll` resets to 0 when the shown request changes. The rows hidden below come from the render itself (step 3), not from a second layout computation.
- **Async wiring is thin.** `ViewHost.refresh()` and `ViewHost.input()` are synchronous and deterministic, so tests drive them directly. A queue change schedules one `refresh` with `loop.call_soon` (coalesced); `async run(interval=1.0)` calls `refresh` every second so the age on screen advances. `Daemon` creates the host with the approval view and no displays or inputs yet, starts `run` in `start()` and cancels it in `stop()`.
- **Known conflict with FN-12 (for the owner, not blocking here).** The always-allow issue says a knob press on a request that has suggestions opens the confirmation frame; this issue says a knob press scrolls the command. Here the press scrolls, as written. When FN-12 is planned, decide what the press does when a request both overflows and has suggestions (for example: scroll while the command overflows, confirm only when everything is visible).

## Files to Create
| File | Purpose |
|------|---------|
| `src/agent_desk/core/inputs.py` | `GenericInput`, `InputEvent`, `InputSink`, `InputDriver` |
| `src/agent_desk/core/displays.py` | `Box`, `Display` |
| `src/agent_desk/views/contract.py` | `LiveView`, `BaseLiveView`, `ViewState`, `QueueSnapshot`, `RequestInfo`, actions, `Bindings`, `default_bindings` |
| `src/agent_desk/views/approval/live.py` | `ApprovalLiveView`: the real approval view |
| `src/agent_desk/daemon/host.py` | `ViewHost` |
| `tests/host_helpers.py` | `FakeDisplay`, `FakeInput`, `StubView` (counts renders, can be told to raise) |
| `tests/test_view_host.py` | Routing, preemption, failure isolation, render-on-change, regions, safety |
| `tests/test_approval_live.py` | The approval view, including approve-what-was-shown |

### core/inputs.py and core/displays.py
- Pattern to copy: `core/views.py` (small `Protocol`s with a docstring that states the contract, `TYPE_CHECKING` import of Pillow). Exactly the shapes in Architecture Decisions; nothing else.

### views/contract.py
- Frozen `dataclass(slots=True)` for `RequestInfo(id, request_key, session_id, cwd, tool_name, tool_input, age_seconds)`, `QueueSnapshot(requests, current)` (`current` is 1-based like `queue.index()`, 0 when empty; `requests` oldest first), `ViewState(queue, theme, loc)`, the four actions, and `Bindings(keys: tuple[Binding, ...], hint: str, hint_short: str)`. `Binding` stays in `views/strip.py` (import it, do not move it).
- `LiveView` is a `Protocol`. `BaseLiveView` implements `on_input -> None`, `bindings -> default_bindings(state.loc)` and `wants_focus -> False`, and leaves `render` and `state_key` abstract (`NotImplementedError`).
- `default_bindings(loc)` uses `system.key.yes`, `system.key.no` and the new `system.key.cancel`, tones `success`, `destructive`, `muted`, and the hint `◀▶ <approval.knob.next>` with short form `◀▶`.

### views/approval/live.py
- `ApprovalLiveView(BaseLiveView)`. State it keeps: `_shown: RequestInfo | None`, `_scroll: int`, `_hidden_below: int`.
- `wants_focus`: `state.queue.current > 0`. `state_key`: `(id of the current request or None, current, count, format_age(age), scroll)`.
- `render(size, state)`: take `state.queue.requests[current - 1]` (or `None`), reset `_scroll` when its id differs from `_shown`'s, build the model with `build_model(...)` (session label is the folder name of `cwd`, falling back to `cwd` itself), call `render_frame`, remember `_shown` and `_hidden_below`, return the image.
- `on_input`: `key1` and `key2` return `Decide(shown.id, shown.request_key, "allow" or "deny")`; `key3` returns `Defer(shown.id)`; `knob_cw` and `knob_ccw` return `Step(+1)` and `Step(-1)` when `current > 0`; `knob_press` updates `_scroll` and returns `Consumed()`. With nothing shown every input returns `None`. It uses `_shown`, never `state.queue.current`, to pick the request.
- `bindings`: with a request shown, `1 ALLOW` (success), `2 DENY` (destructive), `3 TERMINAL` (muted) and the knob hint; with none, no keys and the knob hint. Use the existing `approval.key.*` strings.

### daemon/host.py
- Public surface: `ViewHost(queue, views, *, mode="dark", loc=None, now_ns=time.time_ns)`, `attach_display(display)` (draws one full frame immediately), `detach_display(display)`, `input(event)` (the `InputSink` method), `refresh()`, `async run(interval=1.0)`, and read-only `active_name`, `disabled` (names) and `displays`.
- `views` is an ordered `Mapping[str, LiveView]`; the first one is active at start.
- Internals as described in Architecture Decisions: `_state()` builds a `ViewState` from `queue.broker.pending()`, `queue.index()` and `now_ns`; `_apply_focus()`; `_frame_key()`; `_draw(display, state)`; `_execute(action)` (the only place that builds a `Decision`, always `by="console"`, calling `queue.resolve`; `Defer` calls `queue.defer`; `Step` calls `queue.next` or `queue.previous`); `_disable(name, method, exc)`.
- Logger name `agent_desk.host`. Fixed-text messages only.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/daemon/queue.py` | `subscribe_changes(callback)`; call the listeners after `add` (when still pending), after every completion, and when the cursor moves; a listener that raises is logged and skipped |
| `src/agent_desk/views/approval/render.py` | `render_frame(model, size, theme, loc) -> RenderedFrame(image, hidden_below)`; `render(model, orientation, theme, loc)` becomes a wrapper over it; the header derives the layout from `orientation_of(size)` |
| `src/agent_desk/views/approval/content.py` | `build_model(index, count, session_label, age_seconds, tool_name, tool_input, scroll=0) -> ApprovalModel` (calls `describe_tool`) |
| `src/agent_desk/views/approval/mock.py` | `_model` delegates to `build_model` |
| `src/agent_desk/daemon/server.py` | `Daemon` builds `ViewHost(self.queue, {"approval": ApprovalLiveView()}, loc=resolve_locale(env))`, starts `host.run()` in `start()`, cancels it in `stop()`; fix the `_route` comment |
| `src/agent_desk/messages/en.json`, `pt-BR.json`, `es.json` | `system.key.cancel`: `CANCEL` / `CANCELAR` / `CANCELAR` |
| `README.md` | A short "Views, displays and inputs" section: the three contracts in one paragraph each and the rule that a view draws its own strip from `bindings(state)` |
| `issues/_index.md` | FN-06 `todo` to `planned` (done by the planner), then `done` after the merge |

Do not touch `broker.py`, the decision-log format, the wire format, the hook, `theme.py`, or any PP-01 or PP-03 frame. The PP-01 and PP-03 tests must pass unchanged.

## Data Requirements
None. No config, no persistence. The decision log keeps the format FN-05 gave it; a decision made from the desk is already logged by the queue with `by` `console`.

## Testing Strategy
- `tests/test_view_host.py`, in the style of `tests/test_queue.py` (real `Broker` and `ApprovalQueue` with a fake clock, a scenario run with `asyncio.run`):
  - **Acceptance 1:** a real queue with one pending request, a `FakeInput` and a `FakeDisplay`: `key1` resolves that request with `allow` and `by="console"`, `key2` with `deny`, `key3` leaves it to the terminal (the hook's future completes with no decision); each is logged once by the queue.
  - **Nothing decides alone:** add requests, move the cursor, attach displays, run ticks and queue changes for several refreshes with no input: no request is resolved.
  - **Preemption and return:** a `StubView` that never wants focus is active; a request arrives, the approval view takes the screen; the request is answered, the stub returns. Also the case where the previous view was disabled meanwhile.
  - **Failure isolation:** a stub that raises in `render`, then in `on_input`, `wants_focus`, `state_key` and `bindings`: each time the view is disabled, the error frame is pushed (equal to `render_error(...)` with the id `view:<name>#<4 hex>`), the host keeps running, the other view still works, and an input dismisses the error frame and does nothing else.
  - **Render only on change:** count `StubView.render` calls: refresh twice with no change, and tick with the same formatted age: no new render; change the queue, the scroll or the age text: exactly one render per display.
  - **Regions:** a display with `supports_partial=True` gets the changed box and not the whole frame; with `False`, a full push; an identical frame is not pushed; a display of another size gets its own render; a display whose `push` raises does not stop the others and is retried on the next frame.
  - **Knob default:** with two views, rotation switches between them; with the approval view holding requests, rotation steps the queue cursor and does not switch views.
  - **Strip matches bindings (snapshot test, acceptance 3):** render the approval view through the host and compare the strip rows with a blank frame onto which `draw_strip` drew `view.bindings(state)` (same theme and size). Do the same for the stub with the default bindings. No golden image files.
  - **Logging:** a failing view logs the id and the exception class and never the exception message (use a message with a marker string and assert it is absent from the captured logs).
- `tests/test_approval_live.py`:
  - **Approve what was shown:** render request A, then complete A and let B become current without refreshing, then press `key1`: the action targets A, the queue answers `late`, B stays pending and unanswered. Same for `key2` and `key3`.
  - Scroll: a long command, `knob_press` scrolls by 5 rows and wraps to the top after the end; changing the shown request resets it.
  - `Step` on `knob_cw` and `knob_ccw`; empty queue: every input returns `None`; `wants_focus` follows the queue; `state_key` changes with the age text and not with an unrelated tick.
  - The model built for a live request equals the mock builder's for the same input (`build_model` parity), and a hostile tool input (bidi override, escape sequence) renders with the characters made visible, as in the PP-01 tests.
- `tests/test_queue.py`: `subscribe_changes` is called on add, on every completion (decided, deferred, terminal, timeout, shutdown) and on `next` and `previous`; not when a late answer changes nothing; a raising listener does not stop the others or undo the completion.
- Daemon: a test that a `Daemon` has a host with the approval view and that `stop()` cancels its task (no leaked task).
- Existing PP-01 and PP-03 tests and `tests/test_theme.py` pass unchanged.

## Implementation Order
1. **Contract first (riskiest: everything else builds on it).** Create `core/inputs.py`, `core/displays.py` and `views/contract.py`, plus `system.key.cancel` in the three catalogs, with tests for the dataclasses and `default_bindings`. Run `check` once. **Checkpoint: stop and show the owner the contract (the three new modules and the Architecture Decisions above) before continuing.**
2. `ApprovalQueue.subscribe_changes` and its tests; run `uv run pytest tests/test_queue.py -q`.
3. Approval refactor without behavior change: `render_frame` and `build_model`, `mock._model` delegating; run the PP-01 and PP-03 tests unchanged.
4. `views/approval/live.py` with `tests/test_approval_live.py`; the approve-what-was-shown test is written before the code that makes it pass.
5. `daemon/host.py` with `tests/host_helpers.py` and `tests/test_view_host.py`.
6. `Daemon` wiring and its test; README section.
7. Run `make check` once at delivery. Open the pull request and merge it after the CI is green (the issue is not closed until it is on `main`).

## Security Considerations
- This code decides whether a command runs. The rules are: a decision only ever comes from an input; it targets the request that was drawn, so a request replacing the one on screen is never approved unseen; every desk decision is `by="console"` and goes through `ApprovalQueue.resolve`, which already enforces first answer wins and the key match; a failed view or display never answers a request (the hook falls through to the terminal at the wait limit).
- Logs hold fixed text, the error id and the exception class. Never a tool input, a request key, a path or an exception message.
- A burst of inputs causes at most one refresh per loop iteration (coalesced), and a request can be resolved only once, so repeated presses are harmless.
- The approval view receives the raw tool input (it has to show it); the render path already makes every hostile character visible (`sanitize`), so a command cannot spoof the card.

## Pattern to Copy
- `src/agent_desk/daemon/queue.py` for module shape (docstring that states what the class never does, small typed methods, observers that cannot break each other), `tests/test_queue.py` for the scenario style, and `src/agent_desk/views/approval/__init__.py` for how a view class is exposed.

## Verification
- Command: `make check` is green (lint, `mypy --strict src tests`, pytest, `uv build`); at least 40 new tests.
- Command: `uv run pytest tests/test_view_host.py tests/test_approval_live.py tests/test_queue.py -q` passes.
- Command: `grep -rn "Decision(" src/agent_desk/daemon/host.py src/agent_desk/views | wc -l` prints `1` (the single place that turns an input into a decision).
- Command: `uv run pytest tests/test_approval_view.py tests/test_system_frames.py tests/test_theme.py -q` passes unchanged (the refactor kept every frame identical).
- Command: `uv run python -c "from agent_desk.daemon.server import Daemon; print(Daemon.__name__)"` imports without error (the daemon still builds).
- No manual check: no real pad or display exists yet. The pad (FN-02) and the virtual display (FN-07) are what make this visible.

## Out of Scope
- No real input driver, no virtual display page, no physical display driver, no loading of drivers from entry points, no config file, no choice of enabled views, no hot-plug and no "pad disconnected" banner trigger (FN-02, FN-07, FN-08, FN-14).
- No always-allow flow and no `confirming` state (FN-12), no usage view (FN-13), no decision sources (FN-16), no setup flow (FN-10).
- No use of the non-permission event kinds (`session_*`, `needs_input`, `stopped` as view inputs).
- No navigation overlay for choosing a view: with several views the knob rotates between them and `knob_press` does nothing by default.
- Do not change broker semantics, the decision-log format, the wire format, the hook, the theme or any existing frame. Do not add a dependency, and do not add pytest-asyncio.

## Checkpoint
- `Checkpoint: sim` after step 1 (the view, display and input contracts, shared by FN-07, FN-12, FN-13, FN-14 and FN-16). Run `check` once there, then pause for the owner to review the contract.


---

# Delivery notes

What changed against the plan while building it, and why:

- **The error frame covers the screen only when the view that failed was the one on screen.** A view that fails in the background (for example in `wants_focus`) is disabled and logged, but it never replaces the request the user is looking at. The first version covered it; the test `test_a_background_view_that_fails_never_covers_a_request` caught the case.
- **`ViewHost.bindings()` was added.** The host is where a failing `bindings` is isolated, and a display that shows labels of its own (the virtual display page) needs them.
- **One definition of the approval strip.** `approval_bindings(...)` in the approval render module is used by `render_frame` and by the live view's `bindings`, so the strip on screen and the strip reported cannot drift apart. The PP-01 and PP-03 frames stay byte for byte identical (24 frames, three languages, both modes, compared against the previous code).
- **Attaching a display refreshes the existing ones first** and then draws the new one, so it never causes a second render of an unchanged state.
- **A key acts only on a request a display has accepted.** The first version marked a request as shown when the view rendered it, so a display whose `push` failed (the frame never reached a screen) still left the keys live for a request the user had not seen. The host now records, per display, which request its last accepted frame showed, refuses a `Decide` or `Defer` naming any other request, and tries a frame nobody accepted again at the next refresh. With no display attached nothing is drawn, so no key decides anything either. Found by the automated security review of the pull request.
- **Identical pictures are not told apart.** Two requests with the same session folder, tool and command draw the same pixels, so the host counts the second as shown when the first is on screen. That is deliberate: the user sees no difference.
- **The knob press scrolls by 5 rows and wraps to the top.** The conflict with the always-allow issue (a press on a request with suggestions) is still open and belongs to that issue's plan.
