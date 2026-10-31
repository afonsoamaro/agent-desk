"""The approval view as the host runs it: the oldest open request, and what each key does.

It acts on the request it **drew**, never on "the current one". A request can replace the one on
screen between a frame and a key press (the terminal answered the first, say); the press then
refers to what the user was looking at. If that request is gone the queue reports it as late and
nothing is applied to the request that took its place. The view never touches the queue: it
returns an `Action`, and the host is the only code that turns one into a decision.
"""

from collections.abc import Hashable
from pathlib import Path

from PIL.Image import Image

from agent_desk.core.inputs import GenericInput
from agent_desk.views.approval.content import build_model, format_age
from agent_desk.views.approval.render import approval_bindings, render_frame
from agent_desk.views.contract import (
    Action,
    BaseLiveView,
    Bindings,
    Consumed,
    Decide,
    Defer,
    RequestInfo,
    Step,
    ViewState,
)

SCROLL_ROWS = 5


def _session_label(cwd: str) -> str:
    """The project folder name, which is how a person tells sessions apart."""
    return Path(cwd).name or cwd


class ApprovalLiveView(BaseLiveView):
    def __init__(self) -> None:
        self._shown: RequestInfo | None = None  # the request in the last frame drawn
        self._scroll = 0
        self._scroll_for: str | None = None  # the request `_scroll` belongs to
        self._hidden_below = 0  # rows that did not fit in the last frame drawn

    def _scroll_of(self, request: RequestInfo) -> int:
        return self._scroll if self._scroll_for == request.id else 0

    def wants_focus(self, state: ViewState) -> bool:
        return state.queue.current > 0

    def state_key(self, state: ViewState) -> Hashable:
        request = state.queue.shown
        if request is None:
            return None
        return (
            request.id,
            state.queue.current,
            state.queue.count,
            format_age(request.age_seconds),
            self._scroll_of(request),
        )

    def bindings(self, state: ViewState) -> Bindings:
        return approval_bindings(
            has_request=state.queue.shown is not None, confirming=False, loc=state.loc
        )

    def render(self, size: tuple[int, int], state: ViewState) -> Image:
        request = state.queue.shown
        model = None
        if request is not None:
            scroll = self._scroll_of(request)
            self._scroll, self._scroll_for = scroll, request.id
            model = build_model(
                state.queue.current,
                state.queue.count,
                _session_label(request.cwd),
                request.age_seconds,
                request.tool_name,
                request.tool_input,
                scroll,
            )
        frame = render_frame(model, size, state.theme, state.loc)
        # Only after the frame exists: `_shown` is what the user can now see.
        self._shown, self._hidden_below = request, frame.hidden_below
        return frame.image

    def on_input(self, input: GenericInput, state: ViewState) -> Action | None:
        shown = self._shown
        if shown is None:
            return None  # nothing on screen to act on: the host's defaults apply
        if input == "key1":
            return Decide(shown.id, shown.request_key, "allow")
        if input == "key2":
            return Decide(shown.id, shown.request_key, "deny")
        if input == "key3":
            return Defer(shown.id)
        if input == "knob_cw":
            return Step(1)
        if input == "knob_ccw":
            return Step(-1)
        # knob_press: a page down, and back to the top once the end has been shown
        self._scroll = 0 if self._hidden_below == 0 else self._scroll_of(shown) + SCROLL_ROWS
        self._scroll_for = shown.id
        return Consumed()
