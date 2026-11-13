# [FN-12] "Always allow" with two-step confirmation

## Type
Functional · **security**

## Description
Claude Code sends `permission_suggestions` with a request (for example, an allow rule for `pnpm test:*`). Accepting one makes a permanent rule, so it must never take a single press.

## Requirements
- Approval view: knob press on a request that has suggestions opens the PP-01 confirmation frame with the rule shown verbatim (tool, rule content, destination).
- `1 CONFIRM` sends `allow` with `updatedPermissions` set to exactly that suggestion; `2 BACK` returns without deciding. Any other input or 15 s without input cancels the confirmation.
- Only rules Claude Code suggested can be accepted; the console never composes a rule.
- Logged as `always_allow` with the rule (rules are not secrets; the raw command still is not logged).
- Available on the virtual display under the same token rules.

## Acceptance Criteria
- [ ] One press never produces `updatedPermissions` (test every input sequence of length one)
- [ ] Confirm sends exactly the suggested entry; back and timeout send nothing
- [ ] A request with `permission_suggestions: null` offers no always-allow path
- [ ] `make check` green

## Dependencies
- FN-06

---

# Implementation Plan

## Prerequisites
- FN-06 and FN-07 are `done` (host, approval view, the PP-01 confirmation frame, the page and its token). **FN-17 is `done` first**: this plan relies on its quiet window (a key within `QUIET_AFTER_CHANGE` of a change on screen is dropped, and a held key keeps it closed) and on its `Shown` record, which is the pair (request id, keys on the strip) per display, plus the host's `mono` clock. Without FN-17 a held knob press followed by a stray key 1, or a key 1 a few milliseconds after the confirmation appeared, would reach a frame nobody had read. Work on a new branch from `main` after FN-17 is merged.
- Step 1 is a **human gate** (the hint that tells the user the knob press offers "always allow", and the input sequence). Do not skip it and do not pick for the owner.
- This issue has a **checkpoint** after step 3 (see the end).
- No test, script or manual check writes a rule into any real Claude Code settings file. The hook only prints the decision; tests read its stdout.

## Reusable Code Found
- `src/agent_desk/core/events.py`: `Event.suggestions: list[dict[str, object]] | None` (null and a missing key both become `None`), `Decision.updated_permissions`, and `input_digest()` (canonical JSON with sorted keys, then SHA-256), the one canonical JSON in the repo.
- `src/agent_desk/agents/claude_code.py`: `_suggestions()` keeps `permission_suggestions` as given when it is a list of objects; `render_decision()` echoes `updated_permissions` as `updatedPermissions` on `allow` only, and its docstring leaves "which suggestions may be echoed" to the caller. This plan is that caller.
- `src/agent_desk/hook.py::_decision_from_reply`: checks the reply's shape and that `updated_permissions` is a list of objects. The hook holds the payload Claude Code itself sent (`result.suggestions`), which is the most trustworthy copy there is.
- `src/agent_desk/daemon/server.py`: rebuilds the event from the wire with `suggestions` as a list of objects or `None`, and replies with `decision.to_dict()`.
- `src/agent_desk/daemon/queue.py`: `resolve()` checks the request exists and the key matches, then calls `broker.decide`; `_on_complete()` writes one record per ending from a whitelist; `_classify()` maps outcome and `released_by` to `decision`, `by`, `reason`. The broker sets the future's result before it calls the observers, so `_on_complete` can read the decision from `pending.future`.
- `src/agent_desk/daemon/host.py` (after FN-17): `input()`, `_execute()` (the only place a `Decision` is built), `_state()` (builds `RequestInfo` from `queue.broker.pending()`), `_presented` as `Shown` pairs, `_keys(state)`, `self._mono`.
- `src/agent_desk/views/approval/live.py`: `_shown` and `_hidden_below` from the last frame drawn; `knob_press` pages down by `SCROLL_ROWS` and wraps to the top once the end was shown.
- `src/agent_desk/views/approval/render.py`: `_lines()` already draws the confirmation (`approval.confirm.title` heading, then the suggestion lines); `approval_bindings(confirming=True)` gives `1 CONFIRM` and `2 BACK`; `_clean()` sanitizes the suggestion lines like any agent text.
- `src/agent_desk/views/approval/content.py`: `format_suggestion()` shows `addRules` as `allow  Tool(content)`, `setMode` as `mode  <mode>`, `addDirectories` as `+ <dir>`, then `→ <destination>` for the four known destinations.
- `src/agent_desk/views/approval/model.py`: `ApprovalModel.suggestion` and `confirming` exist since PP-01. `mock.py` builds the `always-allow` frame from a mock suggestion.
- Catalogs: `approval.confirm.title`, `approval.key.confirm`, `approval.key.back`, `approval.dest.*` exist in the three locales.
- `tests/fixtures/claude/permission_request_bash.payload.json`: a real-shaped suggestion. Its `ruleContent` is the **whole command** (`rm -rf node_modules`), which matters for the log (below).
- `tests/host_helpers.py` (after FN-17): the `Rig` with a fake clock and `press(input, after=...)`.

## Knowledge Registry
- Registry entry on absence tests: every "never produces `updatedPermissions`" test has a twin that produces it with the same setup and the right sequence, so a suite that can never produce it cannot pass.
- Registry entry on criteria that name a test: "test every input sequence of length one" is delivered as that test, literally, at the host level.
- Product facts from the discovery notes: a `PermissionRequest` hook may return `updatedPermissions` with `allow`. The entry shapes this plan relies on (`addRules` with `rules`, `behavior`, `destination`; `setMode` with `mode`, `destination`; `addDirectories` with `directories`, `destination`; destinations `session`, `localSettings`, `projectSettings`, `userSettings`) are what `format_suggestion` was written against; step 1 confirms them in the Claude Code hooks reference (read only).

## Architecture Decisions
- **The input sequence** (the conflict FN-06 left open), confirmed at the gate:
  - Normal mode, for a request with an offerable suggestion: keys 1, 2, 3 and the knob rotation are unchanged. The card gets one more line at its very end, `● press knob: always allow…` (catalog `approval.offer`). The knob press pages down while part of the card is hidden below, exactly as today. Once the end of the card (that line included) is on screen, the next press opens the confirmation instead of wrapping to the top. So the press that opens it is always one made after the user has seen the whole command and the hint.
  - Without an offerable suggestion (`permission_suggestions` null, missing, empty, or nothing offerable in it) the press behaves exactly as today: page down, then back to the top. No hint line.
  - Confirmation mode: the card shows `Always allow this rule?` and the rule verbatim with its destination, and the strip shows `1 CONFIRM` and `2 BACK`. Key 1 allows the request with that one suggestion. Key 2 goes back without deciding. Key 3, the knob press and either knob rotation cancel without deciding (rotation does not move the cursor while it cancels). After back or cancel the card shows the command from the top, so the press cycle is pages, confirmation, top.
  - 15 s after it opened, the confirmation is gone: the view stops reporting it, the host's one-second refresh redraws the normal frame, and an input that arrives after the 15 s but before that redraw only cancels.
  - From FN-17: opening changes the strip, so the quiet window starts when a display accepts the confirmation frame. A key 1 inside it is dropped. Accepting a rule therefore takes two different inputs, the second at least `QUIET_AFTER_CHANGE` after the confirmation was on a screen, with nothing in between. A single press, a held key, or a repeat cannot do it.
- **Only one suggestion per confirmation, the first offerable one** `[assumed]`: the issue says "exactly that suggestion" and the frame has room for one. `updatedPermissions` is always a one-element list.
- **Offerable** (`content.offerable(entry) -> bool`, pure) means the frame can show it verbatim and it only grants what its words say: `destination` is one of the four known; and either `type == "addRules"` with `behavior == "allow"` and a non-empty list of objects each with a string `toolName` (and a string `ruleContent` when present), or `type == "setMode"` with `mode == "acceptEdits"`, or `type == "addDirectories"` with a non-empty list of strings. Anything else is not offered `[assumed]`: a `deny` or `ask` rule is not "always allow", a mode such as `bypassPermissions` must never be one press away, and a type the frame cannot spell out cannot be shown verbatim.
- **The rule must be fully visible to be confirmed.** The confirmation card cannot scroll (the knob press cancels it). If any display's render of the confirmation had rows hidden below, key 1 cancels instead of confirming, and the card shows the existing overflow indicator. Only a very long rule triggers this; a test pins it.
- **New action `AlwaysAllow(request_id, request_key, suggestion: int, digest: str)`** in `views/contract.py`. The view names the suggestion by position and by `input_digest` of the entry it drew. It never passes the entry: the host takes it from the broker. `Action` becomes `Decide | AlwaysAllow | Defer | Step | Consumed`.
- **Contract additions, with defaults so every existing caller keeps working**: `RequestInfo.suggestions: tuple[dict[str, object], ...] | None = None` (trailing field) and `ViewState.monotonic: float = 0.0` (seconds on the host's monotonic clock, "for timeouts", documented in the docstring). The view stays a pure function of its state: it never reads a clock.
- **Where each defence lives** (each one is mutation-tested):
  1. View: only an offerable suggestion opens the confirmation, key 1 in normal mode is always a plain `Decide`, every input in confirmation mode ends it, it is tied to one request id and to 15 s, and a clipped rule cannot be confirmed.
  2. Host, the screen: an `AlwaysAllow`, `Decide` or `Defer` runs only if some display's `Shown` pair equals (the action's request id, the keys the view reported **before** it handled the input). A confirmation whose frame no display accepted, or a back whose frame no display accepted, is refused. This replaces the request-only check in `input()`.
  3. Host, the timing: FN-17's quiet window, unchanged.
  4. Host, the provenance: `_execute` looks the request up in the broker, takes `pending.event.suggestions[index]`, refuses unless `input_digest(entry) == action.digest`, and builds `Decision(key, "allow", "console", updated_permissions=[copy.deepcopy(entry)])`.
  5. Host, the copy: `_state()` gives views `copy.deepcopy` of the suggestions, so a view that mutated what it was given cannot change what the broker holds and the host sends.
  6. Queue: `resolve()` refuses any decision (console or source) whose `updated_permissions` is not `None` unless the behavior is `allow` and it is exactly one entry equal, as canonical JSON, to one of the request's own suggestions. Refused attempts are logged with reason `rule_mismatch` and return a new `Resolution` value `"refused"`. This also covers FN-16's decision sources `[assumed: they decide through queue.resolve]`.
  7. Hook: `_decision_from_reply` accepts `updated_permissions` only on `allow` and only as exactly one entry equal, as canonical JSON, to an entry of the `permission_suggestions` this very hook process received from Claude Code; anything else becomes no output, so the terminal prompt carries on.
- **One canonical comparison**: `canonical_json(value) -> str` and `is_suggested(updated, suggestions) -> bool` go into `core/events.py` (`input_digest` is rewritten on top of `canonical_json`, same output). The queue and the hook both call `is_suggested`; the hook cannot import the queue (it pulls asyncio) and the comparison must not exist twice. Values that do not serialize make `is_suggested` return `False`.
- **The decision log**: an always-allow ends as `decision: "always_allow"`, `by: "console"`, `reason: "decided"`, plus a `rule` object; every other record gets `rule: null`. `rule` holds `type`, `behavior`, `destination`, `mode` (each copied only when it is a string of at most 64 characters), `tools` (the sorted distinct `toolName` strings of `rules`, at most 8, each at most 64 characters), `directories` (a count, not the paths) and `digest` (`input_digest` of the entry). **`ruleContent` and directory paths are not logged** `[assumed]`: the issue says rules are not secrets, but Claude Code's suggestion for a shell command can be the whole command (the fixture's is), so logging it would log the raw command, which the issue and the log's own rule forbid. The rule itself ends up in the settings file Claude Code writes; the digest finds it there. A late or mismatched always-allow attempt is logged with `decision: "always_allow"` too. `_on_complete` reads the decision from `pending.future` only when it is done and not cancelled.
- **Python logs stay fixed text**: `always allow refused: not a suggestion of that request` (host) and the existing `decision refused: ...` line; never the rule, the digest or the tool.
- **The page needs no code change.** It sends `knob_press` (Enter) and `key1` through `POST /action` with the token, the frame carries the confirmation, and the key labels come from `host.bindings()`, which now reports `CONFIRM`, `BACK` and an unused third key. Integration tests prove it, including the token refusal.
- **The overflow hint is mistranslated today** and this issue fixes it, since it is the same affordance: `approval.overflow` in `pt-BR` and `es` says "turn the knob to scroll" (`gire o botão`, `gira el botón`) while the knob **press** scrolls. New text: `▼ mais {count} linha · pressione o botão para rolar` / `▼ {count} línea más · pulsa el botón para desplazar` (and the plural forms).

## Files to Create
| File | Purpose |
|------|---------|
| `tests/test_always_allow.py` | The whole chain at the host level: every sequence of length one, the exhaustive short sequences, timing, back, cancel, timeout, the screen, provenance and copy defences, and the log |

### tests/test_always_allow.py
- Pattern to copy: `tests/test_key_repeat.py` (FN-17) for the `Rig` with the fake clock and `rig.press(input, after=...)`, and `tests/test_view_host.py` for `_run(body)`. Requests are added with a local `_event(n, command, suggestions)` helper modelled on `tests/host_helpers._event`, using generic names (`billing-api`, `pnpm test:*`, `touch notes.txt`). A marker string goes into the command and into `ruleContent` to prove neither reaches the log.

## Files to Modify
| File | Changes |
|------|---------|
| `src/agent_desk/core/events.py` | `canonical_json`, `is_suggested`; `input_digest` on top of `canonical_json` |
| `src/agent_desk/views/contract.py` | `RequestInfo.suggestions`, `ViewState.monotonic`, `AlwaysAllow`, the `Action` union, the module docstring line on actions |
| `src/agent_desk/daemon/host.py` | `_state()` (deep-copied suggestions, `monotonic=self._mono()`), `input()` (keys before `on_input`, the pair check for the three deciding actions), `_execute()` (`AlwaysAllow` from the broker's copy), `_suggestion_of(action)` |
| `src/agent_desk/daemon/queue.py` | `"refused"` in `Resolution`; the `is_suggested` check in `resolve()`; `rule` in `_write()`; `_rule_summary(entry)`; the decision read from the future in `_on_complete()`; `_log_attempt()` labels an attempt with updates as `always_allow` |
| `src/agent_desk/hook.py` | `_decision_from_reply(reply, request_key, suggestions)` with the `is_suggested` check; `run_hook` passes `result.suggestions` |
| `src/agent_desk/views/approval/content.py` | `offerable(suggestion)` |
| `src/agent_desk/views/approval/model.py` | `offer: bool = False` |
| `src/agent_desk/views/approval/render.py` | `_lines()`: when `model.offer` and not confirming, append `Line(t("approval.offer", loc), "option")` last |
| `src/agent_desk/views/approval/live.py` | The confirmation state, `CONFIRM_TIMEOUT = 15.0`, the new `on_input`, `bindings`, `state_key` and `render` (below); module docstring describes the sequence |
| `src/agent_desk/views/approval/mock.py` | A mock frame `offer` (the `short` request with `offer=True`), in both orientations |
| `src/agent_desk/messages/en.json`, `pt-BR.json`, `es.json` | `approval.offer`: `● press knob: always allow…` / `● pressione o botão: sempre permitir…` / `● pulsa el botón: permitir siempre…` (wording final after the gate); the `approval.overflow` fix in `pt-BR` and `es` |
| `tests/test_approval_live.py` | The view's state machine (below) |
| `tests/test_approval_view.py` | `FRAMES` gains `offer`; the written-file count grows by 2 (12 today, 20 if PP-05 landed first, so 14 or 22) |
| `tests/test_approval_content.py` | `offerable` table |
| `tests/test_queue.py` | The `resolve` check, `refused`, the `always_allow` record and its `rule`, the marker absence |
| `tests/test_hook.py` | The hook-side check with a fake transport, next to `test_a_reply_that_does_not_match_the_request_is_ignored` |
| `tests/test_events.py` | `canonical_json` and `input_digest` unchanged on a few inputs; `is_suggested` table |
| `tests/test_view_contract.py` | `test_every_action_is_one_of_the_four` becomes five, with `AlwaysAllow` frozen and comparable |
| `tests/test_web_integration.py` | The page path (below) |
| `README.md` | "Decision log" paragraph: `always_allow` among the `decision` values, the `rule` field and what it never holds; the view contract paragraph: the `AlwaysAllow` action; a short "Always allow" paragraph under the approval view: the sequence, the 15 s, the quiet window, and that only a suggestion Claude Code sent can be accepted; the preview paragraph: the new frame count |

### live.py, exactly
- `_Confirm` (frozen, slotted): `request_id`, `index`, `digest`, `opened` (the `state.monotonic` at opening), `clipped: bool = False` (set with `dataclasses.replace` when any render of the confirmation had `hidden_below > 0`, and never reset while it is open).
- `_offer(request) -> tuple[int, Mapping[str, object]] | None`: the first `(index, entry)` with `offerable(entry)`; `None` when `request.suggestions` is `None` or nothing is offerable.
- `_live(state) -> _Confirm | None`: `self._confirm` when the shown request has its id, `state.monotonic - opened < CONFIRM_TIMEOUT`, and `request.suggestions[index]` still has that digest; else `None`.
- `state_key`: the existing tuple plus `self._live(state) is not None`.
- `bindings`: `confirming=self._live(state) is not None`.
- `render`: if `_live(state)` is `None`, clear `self._confirm`. With a live confirmation, draw `replace(model, confirming=True, suggestion=format_suggestion(entry, state.loc))` and record `clipped` when the frame has rows hidden below; otherwise, when `_offer(request)` exists, draw `replace(model, offer=True)`.
- `on_input`: with `self._confirm` set, clear it first; return `AlwaysAllow(shown.id, shown.request_key, index, digest)` only for `key1` when it was live for `shown` and not clipped; return `Consumed()` for everything else, and reset the scroll to the top. Without a confirmation: keys and rotation as today; `knob_press` pages down while `_hidden_below > 0`, else opens a `_Confirm` when `_offer(shown)` exists, else goes back to the top; `Consumed()`.

### host.py, exactly (on top of FN-17)
- `_state()`: `suggestions=None if p.event.suggestions is None else tuple(copy.deepcopy(s) for s in p.event.suggestions)`; `ViewState(..., monotonic=self._mono())`.
- `input()`: after the FN-17 window check, build `state` once; `keys = view.bindings(state).keys` in its own `try` (on failure `_disable(name, "bindings", exc)`, refresh, return), then `on_input` in its `try` as today. Refuse `Decide | AlwaysAllow | Defer` when `(action.request_id, keys)` is not one of the non-`None` values in `self._presented` (log the existing fixed line).
- `_execute()`: for `AlwaysAllow`, `entry = self._suggestion_of(action)`; `None` logs `always allow refused: not a suggestion of that request` and returns; otherwise `self._queue.resolve(...)` with the one-entry list. `_suggestion_of` returns `None` when the request is gone, its key differs, it has no suggestions, the index is not an `int` in range, or the digest differs.

## Data Requirements
- No storage beyond the decision log's new `rule` field and decision value. Test data is inline and generic: `{"type": "addRules", "rules": [{"toolName": "Bash", "ruleContent": "pnpm test:*"}], "behavior": "allow", "destination": "localSettings"}`, a `setMode` `acceptEdits` entry for `session`, an `addDirectories` entry, a `deny` rule, a `bypassPermissions` mode, an unknown type, and a rule with a 2,000-character `ruleContent` (the clipped case).

## Testing Strategy
- `tests/test_always_allow.py` (host level, real queue and broker, fake display, fake clock, every press `after=1.0` unless the test is about timing):
  - **Every input sequence of length one** (the criterion, literally): for each of the six inputs, on a fresh `Rig` with one request carrying an offerable suggestion, for a short command and for a long one: no decision carries `updated_permissions`; `key1` gives a plain `allow`, `key2` a `deny`, `key3` the terminal, the rest decide nothing.
  - **Every sequence of length two and three** (36 and 216, short command, 1 s apart): the request ends with `updated_permissions` if and only if a small oracle in the test says so (a `knob_press` that opened the confirmation, immediately followed by `key1`), and then with exactly `[suggestion]`. The same exhaustive run on a request with `null` suggestions never produces it.
  - **Long command, targeted**: press the knob until the hint line is on screen, pressing `key1` on a fresh rig at every one of those scroll positions: always a plain `allow`; on the rig that reached the end, one more press opens the confirmation and `key1` then gives the always allow.
  - **The twin**: `knob_press`, then `key1` `after=1.0`: the hook-facing decision is `allow` with `updated_permissions == [suggestion]`, deep-equal to what the event carried.
  - **Too fast**: `knob_press`, then `key1` `after=0.09`, `0.149` or any offset under `QUIET_AFTER_CHANGE`: nothing decided; then `key1` `after=1.0`: always allow (the confirmation was still live).
  - **Held knob press**: `knob_press` then nine repeats at 0.09 s: no decision; the confirmation is open; then `key2` `after=1.0`: back, nothing decided.
  - **Back**: `knob_press`, `key2`: nothing decided, request pending, normal frame on screen; then `key1`: plain `allow` without updates.
  - **Cancel**: with two requests queued, for each of `key3`, `knob_press`, `knob_cw`, `knob_ccw` in confirmation mode: nothing decided, the cursor did not move (still 1 of 2), normal frame from the top.
  - **Timeout**: open, advance the clock 14.9 s, refresh: still the confirmation; advance to 15.0 s, refresh: the normal frame, nothing decided; a `key1` delivered at 15.2 s before any refresh: nothing decided.
  - **No offer**: requests with `permission_suggestions` null, missing, `[]`, and with only non-offerable entries: no hint line, and the exhaustive length-three run never produces updates.
  - **The screen**: the display fails while the confirmation is drawn, `key1`: refused, nothing decided. The display fails while back is drawn (it still shows the confirmation), `key1`: refused.
  - **Provenance**: a `StubView` returning `AlwaysAllow` with a wrong digest, an index out of range, a `bool` index, another request's id, or a request whose suggestions are `None`: nothing decided and the fixed refusal line logged; with the right digest: decided with the broker's entry.
  - **The copy**: a `StubView` that mutates `state.queue.shown.suggestions[0]` in `render` and then returns a correct `AlwaysAllow` for the original digest: what is sent equals the event's original entry, untouched.
  - **Clipped rule**: the 2,000-character rule at 320×480: the confirmation shows the overflow indicator and `key1` cancels; the twin with a short rule confirms.
  - **The log**: after an always allow, the record has `decision == "always_allow"`, `by == "console"`, `reason == "decided"`, `rule.tools == ["Bash"]`, `rule.digest == input_digest(suggestion)`, `rule.destination == "localSettings"`; the log file contains neither the command marker nor the `ruleContent` marker; every other record has `rule: null`.
- `tests/test_approval_live.py`: the state machine without a host (offer line drawn only at the end of the card; the press at the end opens; back and cancel reset the scroll; `state_key` and `bindings` change on open, on close and at the 15 s mark; a confirmation does not follow the cursor to another request and is gone when its request leaves; the strip on screen equals `bindings` in confirmation mode, extending `test_the_strip_on_screen_is_the_strip_the_view_reports`).
- `tests/test_approval_content.py`: `offerable` true for the three good shapes and false for each bad one listed in Data Requirements, for a missing or unknown destination, an empty `rules` list and a rule without `toolName`.
- `tests/test_queue.py`: `resolve` with updates that are the suggestion: decided; with a changed `ruleContent`, an extra key, two entries, an entry from another request, updates on `deny`, or updates on a request without suggestions: `"refused"`, the request still pending, one `rule_mismatch` attempt logged; for `by="source"` too.
- `tests/test_hook.py`: with a fake transport replying `allow` plus updates equal to the payload's suggestion: stdout carries `updatedPermissions` equal to it; with a changed entry, two entries, updates on `deny`, or a payload with `permission_suggestions: null`: stdout is empty.
- `tests/test_web_integration.py`, through the real daemon and page server: a request with a suggestion, a tab watching; `POST /action knob_press`; the next `state` event has keys `CONFIRM`, `BACK` and an unused third slot; wait `QUIET_AFTER_CHANGE + 0.05`; `POST /action key1`: the hook reply carries `updated_permissions == [suggestion]`. The same with a wrong token: 403 twice and the request still waits.
- Mutation pass (throwaway runner in the scratchpad, as in FN-02 and FN-07; each change must fail a test): open the confirmation on any request (ignore `offerable`); let key 1 in normal mode return `AlwaysAllow`; do not clear the confirmation on input; drop the 15 s check; drop the request-id tie; drop the clipped check; compare only the request id in the host (FN-06's old check); skip the digest comparison; pass the view's copy instead of the broker's; drop the deep copy in `_state()`; drop the queue check; let the queue accept two entries; drop the hook check; let the hook accept updates on `deny`; log `ruleContent`; write `allow` instead of `always_allow`; remove the `bool` index guard. Record the score in the delivery notes.

## Implementation Order
1. **Facts, variants, and the human gate (riskiest first: the sequence decides the rest).**
   - Read the Claude Code hooks reference (read only) for `permission_suggestions` and `updatedPermissions`, and confirm the entry shapes and destinations listed under Knowledge Registry; write what was found into this issue under "Facts confirmed". If a common shape is missing from `offerable`, list it there and keep it out.
   - In the scratchpad, render with the real renderer: the `short` and `long` requests with the hint line at the end of the card (variant A), the same with no card line and the strip's knob hint reading `◀▶ next · ● always` once the end is visible (variant B), and the confirmation frame, each in landscape and portrait, in `en` and `pt-BR`.
   - **Stop and ask the owner with `AskUserQuestion`, two questions in one call**: "Where should the always-allow hint go?" (A, the last card line (Recommended); B, the strip's knob hint) and "Keep the sequence: knob presses page through the command, the press after the end opens the confirmation, back and cancel return to the top?" (Sim, Não). Give the PNG paths. If the answer to the second is Não, stop and ask what the sequence should be; do not invent another. Append the answers to this issue as "Gate decisions".
2. `core/events.py` (`canonical_json`, `is_suggested`) and the contract additions, with `tests/test_events.py` and `tests/test_view_contract.py`.
3. The host (`_state`, the pair check, `_execute`, `_suggestion_of`) and the queue (`resolve` check, the log), with the host and queue parts of `tests/test_always_allow.py` driven by a `StubView`, and `tests/test_queue.py`. **Checkpoint here.**
4. The hook check and `tests/test_hook.py`.
5. The view: `offerable`, `model.offer`, `_lines`, `live.py`, the mock frame, the catalog keys and the overflow fix; `tests/test_approval_content.py`, `tests/test_approval_live.py`, `tests/test_approval_view.py`; the exhaustive sequences in `tests/test_always_allow.py`. Run `uv run agent-desk preview approval --out <scratch dir>` and **look at** the `offer` and `always-allow` frames in both orientations before going on.
6. `tests/test_web_integration.py` and the README.
7. The mutation pass, the manual check, then `check` once and `uv run mypy --strict --platform linux src tests`.

## Security Considerations
- A permanent rule is the most powerful thing the console can send. It needs two different inputs, with the confirmation frame accepted by a display and left alone for the quiet window before the second; it cannot come from one press, a hold or a repeat.
- The console never composes a rule. The view names an index and a digest; the host sends the broker's copy; the queue refuses anything that is not one of the request's own suggestions; the hook refuses anything that is not one of the suggestions Claude Code gave that very process. Each layer is mutation-tested on its own.
- `deny`/`ask` rules, modes other than `acceptEdits` and unknown types are never offered, and a rule that does not fit the screen cannot be confirmed: what is accepted is what was shown.
- The token rules of the page are unchanged and tested on this path; a read-only tab cannot open or confirm.
- The decision log never holds the tool input, a `ruleContent` or a directory path; Python logs are fixed texts.
- A mismatch at the hook (layer 7) means the broker logged an always allow that the hook then dropped, so the terminal prompts. That can only happen through a bug in an earlier layer, and it fails toward the terminal.

## Pattern to Copy
- `tests/test_key_repeat.py` and `tests/test_view_host.py` for the rig; `tests/test_queue.py` for log assertions; `tests/test_hook.py` (`test_a_reply_that_does_not_match_the_request_is_ignored`) for the fake transport; `src/agent_desk/views/approval/content.py` for a pure predicate with a table test; the mutation runners described in FN-02 and FN-07.

## Verification
- Command: `check` is green (lint, `mypy --strict src tests`, pytest, `uv build`), plus `uv run mypy --strict --platform linux src tests`.
- Command: `uv run pytest tests/test_always_allow.py -q` passes, including the 6 single-input tests (times two commands) and the 36 and 216 exhaustive sequences.
- Command: `uv run agent-desk preview approval --out "$(mktemp -d)"` writes two more PNGs than before, among them `offer-landscape.png` and `offer-portrait.png`.
- Command: `grep -rn "ruleContent" src/agent_desk/daemon/queue.py` finds nothing (the log never names it).
- Manual check, nothing written to any Claude Code settings: `uv run agent-desk run`, `uv run agent-desk open`, then in another terminal a generic payload with an `addRules` suggestion (a copy of `tests/fixtures/claude/permission_request_bash.payload.json` in the scratchpad with `touch notes.txt` as command and `ruleContent`) piped into `uv run agent-desk hook PermissionRequest`. On the pad and on the page: the hint line shows; knob press opens the confirmation with the rule and destination; key 2 goes back; key 1 then prints a plain `allow`. Again with a fresh payload: knob press, wait a second, key 1: the hook prints `updatedPermissions` equal to the payload's entry. Again: knob press and wait 16 s: the normal frame returns and nothing is printed. A payload with `"permission_suggestions": null`: no hint line, and the knob press only scrolls.

## Out of Scope
- More than one suggestion per confirmation, editing a rule, or any rule the console builds; `replaceRules`, `removeRules`, `removeDirectories` and modes other than `acceptEdits`.
- The rule-suggestion view that learns from the decision log (a later plugin).
- Scrolling inside the confirmation; a long-press or double-press gesture.
- Decision sources sending always-allow (FN-16 gets the queue check for free; designing their API is FN-16's job).
- Page HTML, the page script and its token handling.

## Facts confirmed
Read on 2026-11-13 in the Claude Code hooks reference (PermissionRequest section), read only:

- `permission_suggestions` is optional and holds permission update entries; `updatedPermissions` takes the same entries, on `allow` only. The reference says a hook can echo one of the suggestions it received as its own `updatedPermissions`.
- Entry types: `addRules`, `replaceRules`, `removeRules` (each with `rules` as `{toolName, ruleContent?}`, `behavior` `allow`/`deny`/`ask`, `destination`), `setMode` (`mode`, `destination`), `addDirectories` and `removeDirectories` (`directories` as path strings, `destination`). This matches `format_suggestion` and the plan's `offerable`.
- Destinations: `session` (memory only), `localSettings`, `projectSettings`, `userSettings`. The four in the plan.
- Modes: `default`, `auto`, `acceptEdits`, `dontAsk`, `bypassPermissions`, `plan`, `manual`. `auto`, `dontAsk` and `bypassPermissions` widen what runs without asking, so `offerable` keeps only `acceptEdits` as planned.
- The array is not the exact list of options the terminal dialog shows: some dialogs ignore it and some hide options whose suggestion stays in it. The console offers what the array holds, filtered by `offerable`; it does not try to mirror the terminal dialog.
- An allow rule for an MCP tool must leave `ruleContent` out, or it matches nothing. Nothing to change: the console only echoes what Claude Code suggested.
- A hook `allow` does not override a matching deny rule (deny and ask rules are still evaluated).

## Gate decisions
Asked on 2026-11-13 with the renders of both variants and the confirmation frame, in landscape and portrait, `en` and `pt-BR`:

- **Where the hint goes: B, the strip's knob hint.** Once the end of the card is on screen and the request has an offerable suggestion, the hint reads `◀▶ next · ● always` (`◀▶ · ●` when the strip is too narrow, as in portrait). There is no card line, so the `approval.offer` key and `model.offer` drawing a line are dropped; the catalog gains `approval.knob.always` instead.
- **The sequence is kept** as written under Architecture Decisions.
- **The confirmation's strip says what the knob does there:** `◀▶ cancel` (`approval.knob.cancel`), since rotating only cancels.

What B changes in the plan:
- `approval_bindings(*, has_request, confirming, offered, loc)`: `offered` adds the always hint; `confirming` uses the cancel hint.
- The strip's height can depend on its hint, and the card's height on the strip, so `render_frame` draws in two passes when `model.offer` is set and it is not confirming: first with the plain hint; when that leaves nothing hidden below, again with the always hint, kept only if it still leaves nothing hidden. `RenderedFrame` gains `offered: bool`, true only when the frame on screen shows the always hint.
- `live.py` keeps `self._offered` from the last frame: `bindings` reports `offered` from it, and the knob press opens the confirmation only when the last frame drawn showed the hint. So the press that opens it is still one made after the whole command and the hint were on screen.
- The mock frame `offer` is the `short` request with `offer=True`, so the preview shows the always hint on the strip.

## Execution notes
- **Checkpoint after step 3**: `check` green (1660 tests), shown to the owner with the contract diff and the list of defences, approved before the view, the hook and the page.
- **`AlwaysAllow.behavior`** is a class constant (`"allow"`) and the host builds the decision from it. An existing guard test forbids any daemon module from writing `Decision(..., "allow", ...)` as a literal; keeping the literal in the view contract keeps that guard meaningful.
- **`offerable` is checked in every layer, not only the view** (owner decision during execution, after an automated security review raised it). It moved to `core/events.py` next to `is_suggested`, and `is_acceptable(updated, suggestions)` (one suggested entry that is offerable) is what the queue and the hook call; the host checks `offerable` in `_suggestion_of`. So a `setMode bypassPermissions` that Claude Code suggests can never be accepted, even through a bug in one layer. Decision sources (FN-16) inherit the same limit through the queue.
- **`offerable` also refuses an entry or a rule with a field the frame does not show** (only `type`, `rules`, `behavior`, `destination`; `mode`; `directories`; and `toolName`, `ruleContent` per rule). The plan listed the required fields; refusing extra ones follows its own rule that what is accepted is what was shown.
- **The hint is on the strip** (gate decision B), drawn in two passes as described under Gate decisions. In `pt-BR` portrait the keys leave no room even for `◀▶ · ●`, so the strip takes two rows and shows the full hint; this is `draw_strip`'s normal behavior and reads well.
- **The confirmation's knob hint is `◀▶ cancel`** (gate decision).
- **The overflow hint** in `pt-BR` and `es` now says to press the knob, not turn it.
- **The page needed no change**: its third key shows as unused (`Key 3: not in use`) during the confirmation.
- **Mutation pass**: 26 mutations, all caught. A first run caught 22 of 23; the survivor (the `bool` index guard) passed for the wrong reason, because the test's digest did not match the entry the bool would point at. The test now uses a matching digest. Then 4 more for the per-layer `offerable` checks (host, queue, hook) and the strengthened bool test, all caught.
- **Manual check** on the real pad and the page, through the real daemon in a scratch runtime folder, the hook fed generic payloads (`touch notes.txt`), nothing written to any Claude Code settings: the strip showed `◀▶ próximo · ● sempre`; the knob press opened the confirmation with the rule and its destination; key 2 went back; key 1 then printed a plain `allow` (log `allow`, `rule: null`). With a fresh request, knob press, a second, key 1: the hook printed `updatedPermissions` equal to the payload's entry, and the log has `always_allow` with the rule summary and no command text. Knob press and 16 s: the confirmation closed by itself and key 2 denied (`deny`, `rule: null`). A request with `permission_suggestions: null`: no `● sempre`, and the knob press opened nothing.
- The exhaustive sequence tests take about 40 s of the suite, because every press draws real frames.

## Checkpoint
- `Checkpoint: sim`, after step 3. This changes the shared view contract (`RequestInfo`, `ViewState`, the `Action` union that every view and the host speak) and the host's decision rule (a decision now needs the request and the strip on screen), and it is the security core of the issue (provenance from the broker, the queue check). Stop there, run `check` once, and show the owner the contract diff and the list of defences with their tests before the view, the hook and the page are built on them.
