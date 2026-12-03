"""Decision sources: other ways to answer a permission request, as plugins.

A decision source (a chat bot, a phone app, another machine) is shown the requests that are
waiting and may answer them with `allow` or `deny`. The pad and the virtual display keep working
as before; the first answer wins, whoever gives it, and the terminal prompt is always live too.

Four rules a source author must know:

1. Answer from a task of your own, never from inside `on_request`. A ticket becomes answerable
   only after `on_request` returned cleanly; an answer sent before that is `not_ready`.
2. Only `allow` or `deny`. A source can never leave a request to the terminal (`pass`) and never
   accept a permanent rule; a message is allowed only with `deny`.
3. A source sees what the approval card shows, not the raw request: the command, the edit or the
   text, rendered, with hidden characters made visible. `allow` is refused for a request whose
   detail was cut (`complete` is false); `deny` is still accepted.
4. Raising never answers. A call that raises or overruns its time limit revokes that ticket, and
   repeated failures disable the source until the daemon restarts.

Every method runs on the source's own thread and event loop, so a source that blocks only blocks
itself. The full contract, the limits and the threat model are in `docs/plugins.md`.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal, Protocol

__all__ = [
    "NAME_PATTERN",
    "AnswerResult",
    "BodyKind",
    "DecisionSource",
    "ResolvedBy",
    "ResolvedOutcome",
    "SourceContext",
    "SourceFactory",
    "SourceLimits",
    "SourceRequest",
    "SourceResolved",
]

NAME_PATTERN = r"[a-z0-9][a-z0-9_-]{0,31}"
"""What a source name looks like, in the config and as an entry point (matched whole)."""

AnswerResult = Literal[
    "accepted",  # this answer decided the request
    "late",  # the request was already decided or ended
    "unknown",  # no such ticket for this source
    "not_ready",  # on_request for this ticket has not returned yet
    "invalid",  # bad ticket, behavior or message
    "incomplete",  # allow on a request whose detail was cut
    "read_only",  # the source is enabled to observe, not to decide
    "rate_limited",  # too many answers too fast, or too many waiting
    "disabled",  # the source is disabled, stopping, or got no verdict in time
]

BodyKind = Literal["shell", "diff", "text"]
"""How the lines of a request's body read: shell command lines, `-`/`+` edit lines, plain text.
The approval card uses the same kinds."""

ResolvedOutcome = Literal["allow", "deny", "pass"]
ResolvedBy = Literal["console", "terminal", "source", "system"]


@dataclass(frozen=True, slots=True)
class SourceRequest:
    """One waiting request, as a source sees it. Built from the card, never from the raw input.

    `ticket` is this source's handle for the request: 32 lowercase hex, issued per source and per
    request, meaningless to any other source. `project` is the last component of the session's
    working directory; `session_tag` is 8 hex that groups the requests of one session in this
    daemon run and cannot be linked to the session id. `body` holds lines of `body_kind`
    (`shell` command lines, `diff` lines starting with `-` or `+`, `text`); `extras` are
    `key: value` lines for every input field the card does not show otherwise. Every string has
    its control, bidi and invisible characters escaped. `complete` is false when any of it was
    cut to fit the limits, and then `allow` is refused. `requested_at` is the RFC 3339 UTC time
    the request arrived.
    """

    ticket: str
    agent: str
    project: str
    session_tag: str
    tool_name: str
    body_kind: BodyKind
    body: tuple[str, ...]
    description: str | None
    target: str | None
    extras: tuple[str, ...]
    complete: bool
    requested_at: str


@dataclass(frozen=True, slots=True)
class SourceResolved:
    """How a request this source was shown ended.

    `outcome` is `allow`, `deny` or `pass` (nobody here decided it). `by` is `console` (the pad or
    the virtual display, including leaving it to the terminal), `terminal` (answered in the
    agent's own prompt), `source` (a decision source) or `system` (the session ended, the daemon
    stopped, the request timed out). `mine` is true when this source's answer decided it. Another
    source's name is never given.
    """

    ticket: str
    outcome: ResolvedOutcome
    by: ResolvedBy
    mine: bool


class SourceContext(Protocol):
    """What the daemon hands a source in `start`."""

    @property
    def name(self) -> str:
        """The source's name from the config."""
        ...

    async def answer(
        self, ticket: str, behavior: Literal["allow", "deny"], message: str | None = None
    ) -> AnswerResult:
        """Answer a request this source was shown.

        Await it on the source's own loop (any other loop raises `RuntimeError` and nothing is
        decided). It never raises for a bad answer: the result says what happened. It waits for
        the daemon's verdict at most `SourceLimits.call_timeout` and returns `disabled` when none
        comes.
        """
        ...


class DecisionSource(Protocol):
    """A decision source. All four methods must be coroutine functions.

    `start` is called once, in the background after the daemon is listening; a source that needs
    a long-running job (a connection, a poll loop) creates its own task there. `on_request` is
    called once per request, oldest first, for every request still waiting when the source is
    ready. `on_resolved` is called once per ticket the source was shown, when the request ends
    by any path. `stop` is called on daemon shutdown, when the source is disabled, or when the
    config stops naming it. Calls are one at a time and each has a time limit (`SourceLimits`).
    """

    async def start(self, ctx: SourceContext) -> None: ...

    async def on_request(self, request: SourceRequest) -> None: ...

    async def on_resolved(self, resolved: SourceResolved) -> None: ...

    async def stop(self) -> None: ...


SourceFactory = Callable[[Mapping[str, object]], DecisionSource]
"""The entry point in `agent_desk.sources`: called on the source's own thread with a read-only
copy of its `[plugins.<name>]` table from the config."""


@dataclass(frozen=True, slots=True)
class SourceLimits:
    """The limits the daemon holds every source to. `docs/plugins.md` lists the same values."""

    call_timeout: float = 2.0  # seconds for on_request, on_resolved, and an answer's verdict
    start_timeout: float = 10.0  # seconds for the factory and start to return
    stop_timeout: float = 2.0  # seconds for stop to return
    hung_after: float = 30.0  # seconds a call may keep the source's thread busy past its limit
    max_failures: int = 3  # consecutive raises or timeouts before the source is disabled
    answer_rate: float = 5.0  # answers per second, sustained
    answer_burst: int = 20  # answers at once
    answers_in_flight: int = 8  # answers waiting for a verdict at once
    refusal_limit: int = 50  # refused answers per window before the source is disabled
    refusal_window: float = 60.0  # seconds
    detail_chars: int = 16384  # characters of detail shown per request
    detail_lines: int = 500  # lines of detail shown per request
    message_chars: int = 280  # characters of a deny message
    max_sources: int = 8  # sources enabled at once
    tombstones: int = 1024  # ended tickets remembered per source, to answer `late`
