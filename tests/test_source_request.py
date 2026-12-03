"""What a decision source is shown: the card's rendering, revealed, capped, never the raw event."""

import asyncio
import dataclasses
from collections.abc import Iterator

import pytest

from agent_desk.core.events import Decision, Event
from agent_desk.core.sources import SourceLimits, SourceRequest
from agent_desk.daemon.broker import Pending
from agent_desk.daemon.source_request import build_request, reveal, session_tag

TICKET = "0123456789abcdef0123456789abcdef"
KEY = b"k" * 32
SESSION = "8f1e2d3c-session-id-4b5a"
CWD = "/Users/someone/work/billing-api"
REQUEST_KEY = f"{SESSION}:Bash:abcdef0123456789"
SUGGESTION_TEXT = "SUGGESTED-RULE-TEXT"


@pytest.fixture
def loop() -> Iterator[asyncio.AbstractEventLoop]:
    created = asyncio.new_event_loop()
    yield created
    created.close()


def _pending(
    loop: asyncio.AbstractEventLoop,
    tool_name: str = "Bash",
    tool_input: dict[str, object] | None = None,
    cwd: str = CWD,
    session_id: str = SESSION,
) -> Pending:
    event = Event(
        "permission_requested",
        "claude-code",
        session_id,
        cwd,
        "2026-12-03T10:11:12Z",
        request_key=REQUEST_KEY,
        tool_name=tool_name,
        tool_input={"command": "make deploy"} if tool_input is None else tool_input,
        suggestions=[
            {"type": "addRules", "rules": [{"toolName": "Bash", "ruleContent": SUGGESTION_TEXT}]}
        ],
    )
    future: asyncio.Future[Decision | None] = loop.create_future()
    return Pending(event, future)


def _build(pending: Pending, limits: SourceLimits | None = None) -> SourceRequest:
    return build_request(pending, TICKET, KEY, limits or SourceLimits())


# --- field by field ---------------------------------------------------------------------------


def test_a_bash_request_shows_the_command_description_and_extras(
    loop: asyncio.AbstractEventLoop,
) -> None:
    tool_input: dict[str, object] = {
        "command": "make deploy\nmake verify",
        "description": "Deploy and verify",
        "run_in_background": True,
    }
    request = _build(_pending(loop, tool_input=tool_input))
    assert request.ticket == TICKET
    assert request.agent == "claude-code"
    assert request.project == "billing-api"
    assert request.tool_name == "Bash"
    assert request.body_kind == "shell"
    assert request.body == ("make deploy", "make verify")
    assert request.description == "Deploy and verify"
    assert request.target is None
    assert request.extras == ("run_in_background: true",)
    assert request.complete is True
    assert request.requested_at == "2026-12-03T10:11:12Z"


def test_an_edit_shows_the_target_and_the_minus_plus_lines(loop: asyncio.AbstractEventLoop) -> None:
    tool_input: dict[str, object] = {
        "file_path": "/srv/app/config.py",
        "old_string": "DEBUG = True",
        "new_string": "DEBUG = False",
        "replace_all": True,
    }
    request = _build(_pending(loop, "Edit", tool_input))
    assert request.body_kind == "diff"
    assert request.body == ("- DEBUG = True", "+ DEBUG = False")
    assert request.target == "/srv/app/config.py"
    assert request.extras == ("replace_all: true",)


def test_an_unknown_tool_shows_its_input_as_json_lines(loop: asyncio.AbstractEventLoop) -> None:
    request = _build(_pending(loop, "WebFetch", {"url": "https://example.com", "prompt": "x"}))
    assert request.body_kind == "text"
    assert request.body[0] == "{"
    assert '  "url": "https://example.com",' in request.body


def test_the_fields_are_exactly_the_contract() -> None:
    assert [f.name for f in dataclasses.fields(SourceRequest)] == [
        "ticket",
        "agent",
        "project",
        "session_tag",
        "tool_name",
        "body_kind",
        "body",
        "description",
        "target",
        "extras",
        "complete",
        "requested_at",
    ]


def test_the_identifying_fields_never_reach_a_source_and_the_command_does(
    loop: asyncio.AbstractEventLoop,
) -> None:
    pending = _pending(loop, tool_input={"command": "rm -rf build"})
    shown = repr(_build(pending))
    for withheld in (
        SESSION,
        REQUEST_KEY,
        "/Users/someone",
        "someone/work",
        pending.id,
        SUGGESTION_TEXT,
    ):
        assert withheld not in shown, withheld
    assert "rm -rf build" in shown and "billing-api" in shown


@pytest.mark.parametrize(
    ("hidden", "shown"),
    [("\u202e", "\\u202e"), ("\u200b", "\\u200b"), ("\x1b[2J", "\\x1b[2J"), ("\x00", "\\x00")],
)
def test_hidden_characters_arrive_revealed(
    loop: asyncio.AbstractEventLoop, hidden: str, shown: str
) -> None:
    tool_input: dict[str, object] = {"command": f"echo ok{hidden}", "description": f"d{hidden}"}
    request = _build(_pending(loop, tool_input=tool_input, cwd=f"/x/proj{hidden}"))
    assert request.body == (f"echo ok{shown}",)
    assert request.description == f"d{shown}"
    assert request.project == f"proj{shown}"
    assert hidden not in repr(request.body)


def test_a_root_cwd_is_its_own_project(loop: asyncio.AbstractEventLoop) -> None:
    assert _build(_pending(loop, cwd="/")).project == "/"


# --- the cap ----------------------------------------------------------------------------------


def _command(loop: asyncio.AbstractEventLoop, lines: list[str]) -> Pending:
    return _pending(loop, tool_input={"command": "\n".join(lines)})


def test_a_body_exactly_at_the_character_budget_is_complete(
    loop: asyncio.AbstractEventLoop,
) -> None:
    limits = SourceLimits(detail_chars=10, detail_lines=100)
    request = _build(_command(loop, ["abcde", "fghij"]), limits)
    assert request.body == ("abcde", "fghij") and request.complete


def test_one_character_over_is_cut_and_incomplete(loop: asyncio.AbstractEventLoop) -> None:
    limits = SourceLimits(detail_chars=10, detail_lines=100)
    request = _build(_command(loop, ["abcde", "fghijk"]), limits)
    assert request.body == ("abcde", "fghij") and not request.complete


def test_a_body_exactly_at_the_line_budget_is_complete(loop: asyncio.AbstractEventLoop) -> None:
    limits = SourceLimits(detail_chars=1000, detail_lines=3)
    request = _build(_command(loop, ["a", "b", "c"]), limits)
    assert request.body == ("a", "b", "c") and request.complete


def test_one_line_over_is_cut_and_incomplete(loop: asyncio.AbstractEventLoop) -> None:
    limits = SourceLimits(detail_chars=1000, detail_lines=3)
    request = _build(_command(loop, ["a", "b", "c", ""]), limits)
    assert request.body == ("a", "b", "c") and not request.complete


def test_the_budget_is_spent_in_display_order(loop: asyncio.AbstractEventLoop) -> None:
    tool_input: dict[str, object] = {"command": "abc", "description": "12345", "timeout": 5}
    limits = SourceLimits(detail_chars=7, detail_lines=100)
    request = _build(_pending(loop, tool_input=tool_input), limits)
    assert request.description == "12345"
    assert request.body == ("ab",)
    assert request.extras == ()
    assert not request.complete


def test_extras_past_the_budget_make_it_incomplete(loop: asyncio.AbstractEventLoop) -> None:
    tool_input: dict[str, object] = {"command": "ls", "dangerouslyDisableSandbox": True}
    limits = SourceLimits(detail_chars=1000, detail_lines=1)
    request = _build(_pending(loop, tool_input=tool_input), limits)
    assert request.body == ("ls",) and request.extras == () and not request.complete


def test_revealing_counts_against_the_budget(loop: asyncio.AbstractEventLoop) -> None:
    limits = SourceLimits(detail_chars=6, detail_lines=10)
    request = _build(_command(loop, ["\u202e"]), limits)
    assert request.body == ("\\u202e",) and request.complete
    request = _build(_command(loop, ["a\u202e"]), limits)
    assert request.body == ("a\\u202",) and not request.complete


def test_the_default_budget_holds_a_long_command(loop: asyncio.AbstractEventLoop) -> None:
    request = _build(_command(loop, ["x" * 100] * 100))
    assert request.complete and len(request.body) == 100


# --- the session tag --------------------------------------------------------------------------


def test_the_session_tag_is_stable_for_one_key_and_differs_for_another() -> None:
    assert session_tag(KEY, SESSION) == session_tag(KEY, SESSION)
    assert len(session_tag(KEY, SESSION)) == 8
    assert session_tag(KEY, SESSION) != session_tag(b"other-key", SESSION)
    assert session_tag(KEY, SESSION) != session_tag(KEY, "another-session")


def test_the_request_carries_the_tag_of_its_session(loop: asyncio.AbstractEventLoop) -> None:
    assert _build(_pending(loop)).session_tag == session_tag(KEY, SESSION)


def test_reveal_never_cuts() -> None:
    assert reveal("a" * 10_000) == "a" * 10_000
    assert reveal("ok\n") == "ok\\x0a"
