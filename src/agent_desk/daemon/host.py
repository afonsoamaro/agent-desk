"""The view host: runs the views, routes inputs to the active one, keeps the displays current.

The host never decides anything. An input becomes a decision only when the active view returns a
`Decide` or an `AlwaysAllow` for it, and `_execute` is the one place that turns it into a
`Decision`. A queue change, a tick, a preemption or a display attached can never resolve a
request.

A decision is only taken for what a display has actually accepted: the request the action names,
with the keys the view reported just before the input. A frame that was drawn but never reached a
screen (every push failed) shows the user nothing, so a key must not act on it, and a key 1 that
means CONFIRM must not act while the screen still shows ALLOW, or the other way round. An
`AlwaysAllow` names a suggestion by position and digest only: the entry sent is the broker's own
copy of what the agent suggested, never anything a view handed over.

A view that raises is disabled for the rest of the run and replaced by the error frame, and a
display that raises is skipped. Neither stops the host and neither answers a request: the
hook falls through to the terminal at the wait limit. Logs hold fixed text, the error id and the
exception class, never an exception message (it can carry a command).

A key also never acts on a screen that appeared a moment ago. What a key would act on is the pair
(request on screen, keys on the strip), recorded per display when it accepts a frame. When that
pair changes, the keys and the knob press are dropped until the user has been quiet for
`QUIET_AFTER_CHANGE`; a dropped input restarts the window, so a held key counts once. Knob
rotation is never dropped. See docs/decisions/0002-quiet-after-screen-change.md.
"""

import asyncio
import copy
import dataclasses
import datetime
import hashlib
import logging
import time
from collections.abc import Callable, Hashable, Mapping
from functools import partial

from PIL import Image, ImageChops

from agent_desk.core.displays import Box, Display
from agent_desk.core.events import Decision, input_digest, offerable
from agent_desk.core.inputs import GenericInput, InputEvent
from agent_desk.core.usage import UsageData
from agent_desk.daemon.queue import ApprovalQueue
from agent_desk.theme import Mode, get_theme
from agent_desk.views.contract import (
    Action,
    AlwaysAllow,
    Bindings,
    Decide,
    Defer,
    LiveView,
    QueueSnapshot,
    RequestInfo,
    Step,
    ViewState,
)
from agent_desk.views.quota import Resets
from agent_desk.views.quota_text import Quota
from agent_desk.views.reserved import clear, place
from agent_desk.views.strip import Binding
from agent_desk.views.system.frames import render_error

_log = logging.getLogger("agent_desk.host")
_NS = 1_000_000_000
_UNSET = object()

# How long the user must be quiet after the screen changed before a key may act (measured, see the
# decision record: no repeat was seen on the pad, so this is the floor of the rule).
QUIET_AFTER_CHANGE = 0.300
_GUARDED: frozenset[GenericInput] = frozenset({"key1", "key2", "key3", "knob_press"})
Shown = tuple[str, tuple[Binding, ...]]  # (request id on screen, keys on the strip)
NO_QUOTA = Quota(None, None)
NO_RESETS: Resets = (None, None)


class ViewHost:
    def __init__(
        self,
        queue: ApprovalQueue,
        views: Mapping[str, LiveView],
        *,
        mode: Mode = "dark",
        loc: str | None = None,
        now_ns: Callable[[], int] = time.time_ns,
        mono: Callable[[], float] = time.monotonic,
        usage: Callable[[], UsageData | None] | None = None,
        quota: Callable[[], Quota] | None = None,
        quota_resets: Callable[[], Resets] | None = None,
    ) -> None:
        self._queue = queue
        self._usage = usage
        self._quota = quota
        self._quota_resets = quota_resets
        self._views = dict(views)
        self._order = list(views)  # the enabled views, in order
        self._disabled: dict[str, str] = {}  # name -> error id
        self._theme = get_theme(mode)
        self._loc = loc
        self._now_ns = now_ns
        self._mono = mono
        self._quiet_from: float | None = None  # when the screen last changed or a key was dropped
        self._active: str | None = self._order[0] if self._order else None
        self._error: tuple[str, str] | None = None  # (view name, error id) on screen
        # (view name, reserved box) of views that drew in a reserved box: laid out beside it
        self._banded: set[tuple[str, Box]] = set()
        self._preempted = False
        self._return_to: str | None = None
        self._displays: list[Display] = []
        self._frames: dict[int, Image.Image] = {}  # id(display) -> last frame it accepted
        self._push_failed: set[int] = set()
        self._presented: dict[int, Shown | None] = {}  # id(display) -> what its frame shows
        self._last_key: object = _UNSET
        self._scheduled = False
        queue.subscribe_changes(self._on_queue_change)

    # --- what the host shows ---------------------------------------------------------------

    @property
    def active_name(self) -> str | None:
        return self._active

    @property
    def disabled(self) -> tuple[str, ...]:
        return tuple(self._disabled)

    @property
    def displays(self) -> tuple[Display, ...]:
        return tuple(self._displays)

    def bindings(self) -> Bindings | None:
        """What the keys do right now, for a display that shows labels of its own."""
        if self._error is not None or self._active is None:
            return None
        name = self._active
        try:
            return self._views[name].bindings(self._state())
        except Exception as exc:
            self._disable(name, "bindings", exc)
            self.refresh()
            return None

    # --- displays --------------------------------------------------------------------------

    def attach_display(self, display: Display) -> None:
        """Start feeding a display; it gets a whole frame at once."""
        self.refresh()  # the displays it already feeds are current before another joins
        self._displays.append(display)
        accepted = self._draw(display, self._state())
        self._remember_error_frame()
        if not accepted:
            self._last_key = _UNSET  # it showed nothing: try again at the next refresh

    def detach_display(self, display: Display) -> None:
        if display in self._displays:
            self._displays.remove(display)
        self._frames.pop(id(display), None)
        self._push_failed.discard(id(display))
        self._presented.pop(id(display), None)

    # --- inputs ----------------------------------------------------------------------------

    def input(self, event: InputEvent) -> None:
        """Handle one input (this is the `InputSink` a driver delivers to)."""
        if event.input in _GUARDED and self._settling():
            self._quiet_from = self._mono()  # a held key keeps the window closed
            _log.debug("input dropped: the screen changed a moment ago")
            return
        if self._error is not None:
            # the user could not see the view this would have reached: just dismiss the frame
            self._error = None
            self._keep_or_first()
            self.refresh()
            return
        name = self._active
        if name is None:
            return
        view, state = self._views[name], self._state()
        try:
            keys = view.bindings(state).keys  # before the input: what the strip on screen said
        except Exception as exc:
            self._disable(name, "bindings", exc)
            self.refresh()
            return
        try:
            action = view.on_input(event.input, state)
        except Exception as exc:
            self._disable(name, "on_input", exc)
            self.refresh()
            return
        if (
            isinstance(action, Decide | AlwaysAllow | Defer)
            and (action.request_id, keys) not in self._shown_pairs()
        ):
            _log.info("decision refused: no display shows that request")
        elif action is not None:
            self._execute(action)
        elif event.input == "knob_cw":
            self._switch(1)
        elif event.input == "knob_ccw":
            self._switch(-1)
        self.refresh()

    def _settling(self) -> bool:
        return self._quiet_from is not None and self._mono() - self._quiet_from < QUIET_AFTER_CHANGE

    def _execute(self, action: Action) -> None:
        """The only place an input becomes a decision, and only through the queue."""
        if isinstance(action, Decide):
            self._queue.resolve(
                action.request_id, Decision(action.request_key, action.behavior, "console")
            )
        elif isinstance(action, AlwaysAllow):
            entry = self._suggestion_of(action)
            if entry is None:
                _log.info("always allow refused: not a suggestion of that request")
                return
            self._queue.resolve(
                action.request_id,
                Decision(
                    action.request_key, action.behavior, "console", updated_permissions=[entry]
                ),
            )
        elif isinstance(action, Defer):
            self._queue.defer(action.request_id)
        elif isinstance(action, Step):
            self._queue.next() if action.delta > 0 else self._queue.previous()

    def _suggestion_of(self, action: AlwaysAllow) -> dict[str, object] | None:
        """The broker's copy of the suggestion the action names, if position and digest match."""
        pending = self._queue.broker.get(action.request_id)
        if pending is None or pending.request_key != action.request_key:
            return None
        suggestions = pending.event.suggestions
        index = action.suggestion
        if suggestions is None or type(index) is not int or not 0 <= index < len(suggestions):
            return None
        entry = suggestions[index]
        if not offerable(entry):
            return None  # suggested, but not a kind a press may ever accept
        try:
            if not isinstance(entry, dict) or input_digest(entry) != action.digest:
                return None
        except TypeError, ValueError:
            return None
        return copy.deepcopy(entry)

    def _switch(self, delta: int) -> None:
        if self._active is None or len(self._order) < 2:
            return
        index = self._order.index(self._active)
        self._active = self._order[(index + delta) % len(self._order)]
        self._preempted, self._return_to = False, None

    def _keep_or_first(self) -> None:
        if self._active is None or self._active not in self._order:
            self._active = self._order[0] if self._order else None

    # --- refreshing ------------------------------------------------------------------------

    def refresh(self) -> None:
        """Draw again if, and only if, what the active view shows has changed."""
        self._scheduled = False
        state = self._state()
        self._apply_focus(state)
        key = self._frame_key(state)
        if key == self._last_key:
            return
        self._last_key = key
        accepted = [self._draw(display, state) for display in list(self._displays)]
        self._remember_error_frame()
        if accepted and not any(accepted):
            self._last_key = _UNSET  # no display took the frame: try it again, do not call it shown

    def _remember_error_frame(self) -> None:
        """A view that failed while drawing became the error frame: that is what is shown now."""
        if self._error is not None:
            self._last_key = ("error", self._error[1])

    async def run(self, interval: float = 1.0) -> None:
        """Refresh every `interval` seconds, so the age on screen advances."""
        while True:
            await asyncio.sleep(interval)
            try:
                self.refresh()
            except Exception as exc:
                _log.error("view host refresh failed: %s", type(exc).__name__)

    def _on_queue_change(self) -> None:
        if self._scheduled:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # no loop: whoever drives the host calls `refresh`
        self._scheduled = True
        loop.call_soon(self.refresh)

    def _state(self) -> ViewState:
        now = self._now_ns()
        requests = tuple(
            RequestInfo(
                p.id,
                p.request_key,
                p.session_id,
                p.event.cwd,
                p.event.tool_name or "",
                dict(p.event.tool_input or {}),
                max(0, (now - p.submitted_ns) // _NS),
                # a copy: a view that changed what it was given cannot change what is sent
                None
                if p.event.suggestions is None
                else tuple(copy.deepcopy(s) for s in p.event.suggestions),
            )
            for p in self._queue.broker.pending()
        )
        snapshot = QueueSnapshot(requests, self._queue.index())
        usage = self._usage() if self._usage is not None else None
        return ViewState(
            snapshot,
            self._theme,
            self._loc,
            monotonic=self._mono(),
            usage=usage,
            quota=self.quota(),
            quota_resets=self._resets(),
        )

    def _resets(self) -> Resets:
        if self._quota_resets is None:
            return NO_RESETS
        try:
            value = self._quota_resets()
        except Exception:
            return NO_RESETS
        ok = isinstance(value, tuple) and len(value) == 2
        if not ok or not all(v is None or isinstance(v, datetime.datetime) for v in value):
            return NO_RESETS
        return value

    def quota(self) -> Quota:
        """The quota every frame shows now, the same for the screens and the page. A source
        that fails is no data."""
        if self._quota is None:
            return NO_QUOTA
        try:
            value = self._quota()
        except Exception:
            return NO_QUOTA
        return value if isinstance(value, Quota) else NO_QUOTA

    def _apply_focus(self, state: ViewState) -> None:
        focus = None
        for name in list(self._order):
            try:
                wants = self._views[name].wants_focus(state)
            except Exception as exc:
                self._disable(name, "wants_focus", exc)
                continue
            if wants:
                focus = name
                break
        if focus is not None:
            if self._active != focus:
                if not self._preempted:
                    self._return_to, self._preempted = self._active, True
                self._active, self._error = focus, None
        elif self._preempted:
            back, self._return_to, self._preempted = self._return_to, None, False
            if back is not None and back in self._order:
                self._active = back
            else:
                self._active = self._order[0] if self._order else None

    def _frame_key(self, state: ViewState) -> Hashable:
        # The quota is on every frame: a change redraws whatever is on screen.
        return (self._view_key(state), state.quota)

    def _view_key(self, state: ViewState) -> Hashable:
        while True:
            if self._error is not None:
                return ("error", self._error[1])
            name = self._active
            if name is None:
                return ("none",)
            try:
                return (name, self._views[name].state_key(state))
            except Exception as exc:
                self._disable(name, "state_key", exc)

    # --- drawing ---------------------------------------------------------------------------

    def _shown_pairs(self) -> set[Shown]:
        """(request, keys) that a display has accepted a frame for: the only things a key may act
        on."""
        return {shown for shown in self._presented.values() if shown is not None}

    def _keys(self, state: ViewState) -> tuple[Binding, ...] | None:
        if self._error is not None or self._active is None:
            return None
        name = self._active
        try:
            return self._views[name].bindings(state).keys
        except Exception as exc:
            self._disable(name, "bindings", exc)
            return None

    def _mark(self, display: Display, shown: Shown | None) -> None:
        """Record what a display now shows; a change starts the quiet window."""
        if shown is not None and self._presented.get(id(display)) != shown:
            self._quiet_from = self._mono()
        self._presented[id(display)] = shown

    def _presented_id(self, state: ViewState) -> str | None:
        if self._error is not None or self._active is None:
            return None
        shown = state.queue.shown
        return None if shown is None else shown.id

    def _draw(self, display: Display, state: ViewState) -> bool:
        """Draw one display. True when it now shows this frame (sent, or already showing it)."""
        keys = self._keys(state)  # before composing: a view failing here draws as the error frame
        image = self._compose(display, state)
        request = self._presented_id(state)  # after composing: a view may have just failed
        presented = None if request is None or keys is None else (request, keys)
        previous = self._frames.get(id(display))
        region: Box | None = None
        if previous is not None and previous.size == image.size:
            changed = ImageChops.difference(previous, image).getbbox()
            if changed is None:
                self._mark(display, presented)
                return True  # the same frame: nothing to send, and it is what the display shows
            if display.supports_partial:
                region = changed
        try:
            display.push(image, region)
        except Exception as exc:
            self._frames.pop(id(display), None)  # whatever is on it is unknown: next push is whole
            self._presented.pop(id(display), None)
            if id(display) not in self._push_failed:
                self._push_failed.add(id(display))
                _log.error(
                    "display %s did not accept a frame: %s", display.name, type(exc).__name__
                )
            return False
        self._push_failed.discard(id(display))
        self._frames[id(display)] = image
        self._mark(display, presented)
        return True

    def _compose(self, display: Display, state: ViewState) -> Image.Image:
        """The frame for `display`, drawn around its reserved area when it has one."""
        background = self._theme.palette.background
        while True:
            if self._error is not None:
                failed, error_id = self._error
                return self._around(
                    display, state, "", partial(self._render_error, failed, error_id)
                )
            name = self._active
            if name is None:
                return Image.new("RGB", display.size, background)
            try:
                return self._around(display, state, name, partial(self._render_view, name))
            except Exception as exc:
                self._disable(name, "render", exc)

    def _around(
        self,
        display: Display,
        state: ViewState,
        name: str,
        draw: Callable[[tuple[int, int], ViewState], Image.Image],
    ) -> Image.Image:
        """Draw at the full size with the reserved box as a notch; a frame that draws in it is
        drawn again beside it (`place`), and so is that view from then on."""
        box = display.reserved
        background = self._theme.palette.background
        if box is not None and (name, box) not in self._banded:
            image = draw(display.size, dataclasses.replace(state, notch=box))
            if clear(image, box, background):
                return image
            self._banded.add((name, box))
            _log.warning("view %s draws in the reserved area; laid out beside it", name or "error")
        return place(display.size, box, background, lambda size: draw(size, state))

    def _render_error(
        self, failed: str, error_id: str, size: tuple[int, int], state: ViewState
    ) -> Image.Image:
        return render_error(
            size, self._theme, self._loc, failed, error_id, state.quota, notch=state.notch
        )

    def _render_view(self, name: str, size: tuple[int, int], state: ViewState) -> Image.Image:
        image = self._views[name].render(size, state)
        if image.size != size:
            raise ValueError("frame size")
        return image if image.mode == "RGB" else image.convert("RGB")

    # --- failures --------------------------------------------------------------------------

    def _disable(self, name: str, method: str, exc: Exception) -> None:
        """Take a view out for the rest of the run. Only the error frame of the view that was on
        screen replaces the screen: a view that fails in the background must never cover the
        request the user is looking at."""
        digest = hashlib.sha256(f"{name}:{method}:{type(exc).__name__}".encode()).hexdigest()
        error_id = f"view:{name}#{digest[:4]}"
        if name in self._order:
            self._order.remove(name)
        self._disabled[name] = error_id
        if self._active == name:
            self._active = None
            self._preempted, self._return_to = False, None
            self._error = (name, error_id)
        _log.error("view disabled: %s (%s in %s)", error_id, type(exc).__name__, method)
