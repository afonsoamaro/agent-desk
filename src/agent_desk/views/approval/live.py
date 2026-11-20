"""The approval view as the host runs it: the oldest open request, and what each key does.

It acts on the request it **drew**, never on "the current one". A request can replace the one on
screen between a frame and a key press (the terminal answered the first, say); the press then
refers to what the user was looking at. If that request is gone the queue reports it as late and
nothing is applied to the request that took its place. The view never touches the queue: it
returns an `Action`, and the host is the only code that turns one into a decision.

Always allow takes two different inputs. The knob press pages down through the card; once the
whole card is on screen and the request carries a rule Claude Code suggested that can be shown
verbatim, the strip says so (`● always`) and the next press opens the confirmation: the rule, its
destination, `1 CONFIRM` and `2 BACK`. Key 1 then accepts that one rule; every other input ends
the confirmation without deciding and the card starts again from the top. The confirmation belongs
to one request, lasts `CONFIRM_TIMEOUT`, and cannot be confirmed when the rule did not fit on a
screen. Key 1 outside a confirmation is always a plain allow.
"""

from collections.abc import Hashable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from PIL.Image import Image

from agent_desk.core.events import input_digest
from agent_desk.core.inputs import GenericInput
from agent_desk.views.approval.content import (
    build_model,
    format_age,
    format_suggestion,
    offerable,
)
from agent_desk.views.approval.render import approval_bindings, render_frame
from agent_desk.views.contract import (
    Action,
    AlwaysAllow,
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
CONFIRM_TIMEOUT = 15.0


@dataclass(frozen=True, slots=True)
class _Confirm:
    request_id: str
    index: int
    digest: str
    opened: float  # `state.monotonic` when it opened
    clipped: bool = False  # some frame of it had rows hidden below: it cannot be confirmed


def _offer(request: RequestInfo) -> tuple[int, Mapping[str, object]] | None:
    """The first suggestion of the request that can be always allowed, with its position."""
    for index, entry in enumerate(request.suggestions or ()):
        if offerable(entry):
            return index, entry
    return None


def _session_label(cwd: str) -> str:
    """The project folder name, which is how a person tells sessions apart."""
    return Path(cwd).name or cwd


class ApprovalLiveView(BaseLiveView):
    def __init__(self) -> None:
        self._shown: RequestInfo | None = None  # the request in the last frame drawn
        self._scroll = 0
        self._scroll_for: str | None = None  # the request `_scroll` belongs to
        self._hidden_below = 0  # rows that did not fit in the last frame drawn
        self._offered = False  # the last frame drawn said the knob press offers "always allow"
        self._confirm: _Confirm | None = None

    def _scroll_of(self, request: RequestInfo) -> int:
        return self._scroll if self._scroll_for == request.id else 0

    def _live(self, state: ViewState) -> _Confirm | None:
        """The open confirmation, if it still belongs to the request on screen, is not older than
        `CONFIRM_TIMEOUT`, and its rule is still the one it was opened for."""
        confirm, request = self._confirm, state.queue.shown
        if confirm is None or request is None or request.id != confirm.request_id:
            return None
        if state.monotonic - confirm.opened >= CONFIRM_TIMEOUT:
            return None
        suggestions = request.suggestions or ()
        if not 0 <= confirm.index < len(suggestions):
            return None
        return confirm if input_digest(suggestions[confirm.index]) == confirm.digest else None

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
            self._live(state) is not None,
        )

    def bindings(self, state: ViewState) -> Bindings:
        request = state.queue.shown
        confirming = self._live(state) is not None
        offered = (
            not confirming
            and self._offered
            and request is not None
            and self._shown is not None
            and self._shown.id == request.id
        )
        return approval_bindings(
            has_request=request is not None,
            confirming=confirming,
            loc=state.loc,
            offered=offered,
        )

    def render(self, size: tuple[int, int], state: ViewState) -> Image:
        request = state.queue.shown
        live = self._live(state)
        if live is None:
            self._confirm = None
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
            if live is not None and request.suggestions is not None:
                entry = request.suggestions[live.index]
                model = replace(
                    model, confirming=True, suggestion=format_suggestion(entry, state.loc)
                )
            elif _offer(request) is not None:
                model = replace(model, offer=True)
        frame = render_frame(model, size, state.theme, state.loc, state.quota)
        if live is not None and frame.hidden_below > 0:
            self._confirm = replace(live, clipped=True)  # this screen could not show all of it
        # Only after the frame exists: `_shown` is what the user can now see.
        self._shown, self._hidden_below = request, frame.hidden_below
        self._offered = frame.offered
        return frame.image

    def on_input(self, input: GenericInput, state: ViewState) -> Action | None:
        shown = self._shown
        if shown is None:
            return None  # nothing on screen to act on: the host's defaults apply
        confirm = self._confirm
        if confirm is not None:
            # Every input ends the confirmation; only key 1 on a live, fully shown one accepts.
            live = self._live(state) is not None and confirm.request_id == shown.id
            self._confirm = None
            self._scroll, self._scroll_for = 0, shown.id
            if input == "key1" and live and not confirm.clipped:
                return AlwaysAllow(shown.id, shown.request_key, confirm.index, confirm.digest)
            return Consumed()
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
        # knob_press: a page down; once the end has been shown, the confirmation when the strip
        # offered it, else back to the top
        offer = _offer(shown) if self._offered and self._hidden_below == 0 else None
        if self._hidden_below > 0:
            self._scroll = self._scroll_of(shown) + SCROLL_ROWS
        elif offer is not None:
            index, entry = offer
            self._confirm = _Confirm(shown.id, index, input_digest(entry), state.monotonic)
            self._scroll = 0  # the confirmation is drawn from its first line
        else:
            self._scroll = 0
        self._scroll_for = shown.id
        return Consumed()
