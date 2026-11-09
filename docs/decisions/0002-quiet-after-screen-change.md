# 0002. Drop the keys for a quiet window after the screen changes

Status: accepted (checkpoint of FN-17).

## Context

A held pad key repeats every 80 to 100 ms (measured in FN-02), and the driver passes every repeat on. The host acts only on a request a display has accepted a frame for, but that rule says nothing about whether anyone could have seen the frame. Reproduced with the real host, queue and broker, a fake display and two queued requests: a key press decides request A, the host redraws at once, the display accepts the frame for B about a millisecond later, and a repeat 80 ms after the press passes the rule and decides B, unseen. The same happens when the terminal answers the request on screen and the next one is drawn just before a key arrives, and when a request takes the screen from another view.

## Decision

What a key would act on is the pair (request on screen, keys on the strip), recorded per display when it accepts a frame. When a display accepts a frame whose pair differs from what it showed before, the host starts a quiet window of `QUIET_AFTER_CHANGE` = 0.300 s. While it is open, `key1`, `key2`, `key3` and `knob_press` are dropped, and each dropped input restarts the window, so a held key keeps it closed until it is let go. Knob rotation is never dropped and never restarts the window. The window runs on the host's own monotonic clock, started when the display accepts the frame; the input's own timestamp is never read.

The page drops the browser's repeats too, including the native click of a focused button on a held `Enter` or space, because the browser's first repeat comes after the system's "delay until repeat", which can be longer than any sensible window.

## Measured on the owner's Mac

Pad probe, shared and read-only, with a tap and a 2 s hold on key 1, a 2 s hold on key 2, a 2 s hold on the knob press and fast knob turns. Each hold produced one input, so no repeat gap was observed in this run (`D` and `R` not measured here; FN-02 saw repeats every 80 to 100 ms). The knob's shortest gap was 48 ms. The rule `max(0.300, ceil_to_50ms(1.5 * max(D, R)))` gives its floor, 0.300 s, for repeats up to 100 ms.

## Alternatives that lost

- Require a release between two presses: the driver drops releases, and the pad's repeat is a release and a press every 80 to 100 ms, so a release cannot tell a held key from a second tap.
- A fixed settle period after a decision: a key held for 1 s outlasts any period short enough to let a press 1 s later decide normally. Restarting the window on every dropped input is what makes a hold count once.
- Settle only after a decision: misses the two other ways a request lands under a finger (the terminal answered, a request preempted another view).
- Fix only the page: the pad has no `event.repeat`, and the host is the only place both inputs meet.

## Consequences

- A press right after a change on screen does nothing and must be repeated. Scrolling with the knob press is not slowed (a scroll keeps the pair), and turning the knob is not slowed at all.
- The keys are part of the pair, so a frame that changes what a key means (the "always allow" confirmation) is a change the user must see before a key acts. That confirmation needs no timing code of its own.
- The window starts when the display accepts the frame. A display that accepts a frame long before showing it must say so; the Turing display driver must document whether `push` returning means the frame is on the glass.
- A first repeat later than the window would not be covered. Re-measure with `python -m agent_desk.inputs.ch57x` if the pad or its firmware changes.
