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
