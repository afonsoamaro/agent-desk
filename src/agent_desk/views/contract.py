"""What the view host and a view say to each other.

A view is a pure function of a read-only `ViewState`: it draws a frame, says what each key does,
and turns an input into an `Action`. It never touches the queue, the broker or a device, so it
cannot answer a request by itself: the host is the only code that turns an `Action` into a
decision. A view draws its own binding strip from `bindings(state)`, so the strip on screen and
the keys that work cannot disagree.

Actions that decide (`Decide`, `AlwaysAllow`, `Defer`) name the request the view drew. The host
runs one only when a display accepted a frame of that request with the strip the view reported
before the input, and an `AlwaysAllow` names a suggestion by position and digest: the host takes
the entry itself from the broker, so a view can never compose a rule.
"""

import datetime
from collections.abc import Hashable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Literal, Protocol

from agent_desk.core.displays import Box
from agent_desk.core.inputs import GenericInput
from agent_desk.core.usage import UsageData
from agent_desk.i18n import t
from agent_desk.theme import Theme
from agent_desk.views.quota_text import Quota
from agent_desk.views.strip import Binding

if TYPE_CHECKING:
    from PIL.Image import Image

KNOB = "◀▶"


@dataclass(frozen=True, slots=True)
class RequestInfo:
    """One open permission request, as a view may see it."""

    id: str
    request_key: str
    session_id: str
    cwd: str
    tool_name: str
    tool_input: dict[str, object]
    age_seconds: int
    # The permission updates the agent suggested, as a copy (a view cannot change the broker's).
    suggestions: tuple[dict[str, object], ...] | None = None


@dataclass(frozen=True, slots=True)
class QueueSnapshot:
    """The open requests, oldest first, and which one the knob cursor is on (1-based, 0 when
    the queue is empty)."""

    requests: tuple[RequestInfo, ...] = ()
    current: int = 0

    @property
    def count(self) -> int:
        return len(self.requests)

    @property
    def shown(self) -> RequestInfo | None:
        return self.requests[self.current - 1] if 0 < self.current <= len(self.requests) else None


@dataclass(frozen=True, slots=True)
class ViewState:
    """`monotonic` is the host's clock in seconds, for a view's timeouts: a view never reads a
    clock itself, so it stays a function of its state."""

    queue: QueueSnapshot
    theme: Theme
    loc: str | None = None
    monotonic: float = 0.0
    usage: UsageData | None = None  # the last usage read the daemon accepted; None: not yet
    # Percent used of the session window and the week, as every frame shows them. The host sets
    # it on every refresh and adds it to the frame key, so a view never has to remember it.
    quota: Quota = Quota(None, None)
    # When each shown window resets, in local time (session, week); None where it is not known.
    quota_resets: tuple[datetime.datetime | None, datetime.datetime | None] = (None, None)
    # The reserved box of the display being drawn, in frame coordinates, or None. A view that
    # supports it draws around it and leaves it as background; the host checks the frame and
    # lays out a view that draws in it beside it instead (the band of `views.reserved.place`).
    notch: Box | None = None


@dataclass(frozen=True, slots=True)
class Decide:
    """Allow or deny one request. Names the request the view drew, not "the current one"."""

    request_id: str
    request_key: str
    behavior: Literal["allow", "deny"]


@dataclass(frozen=True, slots=True)
class AlwaysAllow:
    """Allow one request and accept one of its suggested permission updates. `suggestion` is its
    position in the request's suggestions and `digest` the `input_digest` of the entry the view
    drew; the host sends the broker's copy only when both still match."""

    behavior: ClassVar[Literal["allow"]] = "allow"  # a rule is only ever accepted with an allow

    request_id: str
    request_key: str
    suggestion: int
    digest: str


@dataclass(frozen=True, slots=True)
class Defer:
    """Leave one request to the terminal."""

    request_id: str


@dataclass(frozen=True, slots=True)
class Step:
    """Move the queue cursor to the next (+1) or previous (-1) request."""

    delta: Literal[1, -1]


@dataclass(frozen=True, slots=True)
class Consumed:
    """The view handled the input by itself (scrolling, for instance): nothing for the host to do,
    and the knob is not used to switch views."""


Action = Decide | AlwaysAllow | Defer | Step | Consumed


@dataclass(frozen=True, slots=True)
class Bindings:
    """What `draw_strip` needs: the key chips and the knob hint (long form, then a short one)."""

    keys: tuple[Binding, ...]
    hint: str
    hint_short: str


def with_knob_hint(keys: Sequence[Binding], loc: str | None) -> Bindings:
    return Bindings(tuple(keys), f"{KNOB} {t('approval.knob.next', loc)}", KNOB)


def default_bindings(loc: str | None = None) -> Bindings:
    """Key 1 is yes, key 2 is no, key 3 is cancel. A view may override `bindings`."""
    return with_knob_hint(
        (
            Binding("1", t("system.key.yes", loc), "success"),
            Binding("2", t("system.key.no", loc), "destructive"),
            Binding("3", t("system.key.cancel", loc), "muted"),
        ),
        loc,
    )


class LiveView(Protocol):
    """A view the host can run."""

    def render(self, size: tuple[int, int], state: ViewState) -> Image:
        """Draw a frame of exactly `size`. With `state.notch`, leave that box as background."""
        ...

    def on_input(self, input: GenericInput, state: ViewState) -> Action | None:
        """Handle one input. `None` means "not mine": the host applies its default (knob
        rotation switches views, anything else is ignored)."""
        ...

    def bindings(self, state: ViewState) -> Bindings: ...

    def wants_focus(self, state: ViewState) -> bool:
        """True while this view must be on screen (the approval view, while a request waits)."""
        ...

    def state_key(self, state: ViewState) -> Hashable:
        """A small summary of everything the frame depends on, formatted age included. The host
        draws again only when it changes."""
        ...


class BaseLiveView:
    """Defaults for the optional parts. Subclasses implement `render` and `state_key`."""

    def render(self, size: tuple[int, int], state: ViewState) -> Image:
        raise NotImplementedError

    def state_key(self, state: ViewState) -> Hashable:
        raise NotImplementedError

    def on_input(self, input: GenericInput, state: ViewState) -> Action | None:
        return None

    def bindings(self, state: ViewState) -> Bindings:
        return default_bindings(state.loc)

    def wants_focus(self, state: ViewState) -> bool:
        return False
