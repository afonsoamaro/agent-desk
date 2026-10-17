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
- [ ] With a fake input driver and fake display, pressing key1 on a pending request produces an `allow` decision for that request
- [ ] Preemption and return to the previous view tested
- [ ] Binding strip text matches the active view in rendered frames (snapshot test)
- [ ] A failing view is disabled without stopping the host
- [ ] No re-render when nothing changed (test counts renders)
- [ ] `make check` green

## Dependencies
- FN-05
- PP-01
- PP-03
