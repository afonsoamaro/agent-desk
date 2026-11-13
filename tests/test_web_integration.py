import asyncio
import json
import logging
import os
import stat
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

import pytest
from opentelemetry.sdk.trace import TracerProvider
from PIL import Image

from agent_desk.core.events import Decision, Event
from agent_desk.core.inputs import InputEvent
from agent_desk.daemon.host import QUIET_AFTER_CHANGE
from agent_desk.daemon.server import Daemon
from agent_desk.daemon.transport import WIRE_VERSION, encode_line
from agent_desk.displays.virtual.session import SESSION_NAME, Session, read_session
from tests.daemon_helpers import short_dir
from tests.web_helpers import Stream, action_request, fetch, post_action

UID = os.getuid()
TS = datetime(2026, 5, 6, tzinfo=UTC).isoformat()


def _event(command: str = "touch notes.txt") -> Event:
    return Event(
        "permission_requested",
        "claude-code",
        "s1",
        "/work/billing-api",
        TS,
        request_key="s1:Bash:k1",
        tool_name="Bash",
        tool_input={"command": command},
    )


def _daemon(base: Path, web_port: int = 0) -> Daemon:
    return Daemon(
        base / "run",
        data_dir=base / "data",
        env={},
        tracer=TracerProvider().get_tracer("test"),
        web_port=web_port,
    )


async def _hook(daemon: Daemon) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """A hook asking for permission over the unix socket, like Claude Code's."""
    reader, writer = await asyncio.open_unix_connection(daemon.socket_path)
    writer.write(encode_line({"v": WIRE_VERSION, "event": _event().to_dict()}))
    await writer.drain()
    return reader, writer


async def _pending(daemon: Daemon, count: int = 1) -> None:
    for _ in range(300):
        if len(daemon.broker.pending()) >= count:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the request never arrived")


async def _reply(reader: asyncio.StreamReader, timeout: float = 5.0) -> dict[str, object]:
    reply: dict[str, object] = json.loads(await asyncio.wait_for(reader.readline(), timeout))
    return reply


def _run(scenario: Callable[[Daemon, Session], Awaitable[None]]) -> None:
    async def run() -> None:
        with short_dir() as base:
            daemon = _daemon(base)
            await daemon.start()
            try:
                session = read_session(base / "run", UID)
                assert session is not None
                await scenario(daemon, session)
            finally:
                await daemon.stop()

    asyncio.run(run())


# --- the happy path -------------------------------------------------------------------------


def test_a_request_reaches_the_page_within_a_second_and_a_click_answers_it() -> None:
    async def scenario(daemon: Daemon, session: Session) -> None:
        stream = await Stream.open(session.port)
        first = await stream.state()
        _, _, blank = await fetch(session.port, "/frame.png")
        reader, writer = await _hook(daemon)
        loop = asyncio.get_running_loop()
        started = loop.time()
        state = await stream.state(timeout=1.0)
        assert loop.time() - started < 1.0  # acceptance: frames follow a queue change in a second
        assert int(str(state["seq"])) > int(str(first["seq"]))
        keys = state["keys"]
        assert isinstance(keys, list) and [k["label"] for k in keys] == [
            "ALLOW",
            "DENY",
            "TERMINAL",
        ]
        _, _, shown = await fetch(session.port, "/frame.png")
        assert Image.open(BytesIO(shown)).size == (480, 320) and shown != blank
        await asyncio.sleep(QUIET_AFTER_CHANGE + 0.05)  # past the quiet window of the new frame
        assert await post_action(session.port, session.token, "key1") == 204
        decision = await _reply(reader)
        assert decision["decision"] is not None
        body = decision["decision"]
        assert isinstance(body, dict) and (body["behavior"], body["by"]) == ("allow", "console")
        writer.close()
        await stream.close()

    _run(scenario)


def test_the_pad_and_the_page_use_the_same_door() -> None:
    async def scenario(daemon: Daemon, session: Session) -> None:
        stream = await Stream.open(session.port)
        await stream.state()
        reader, writer = await _hook(daemon)
        await stream.state(timeout=1.0)
        await asyncio.sleep(QUIET_AFTER_CHANGE + 0.05)  # past the quiet window of the new frame
        daemon.host.input(InputEvent("key2", 0.0))  # the pad's key 2, while a tab is watching
        body = (await _reply(reader))["decision"]
        assert isinstance(body, dict) and body["behavior"] == "deny"
        writer.close()
        await stream.close()

    _run(scenario)


def test_two_tabs_see_the_same_frames_and_the_first_answer_wins() -> None:
    async def scenario(daemon: Daemon, session: Session) -> None:
        one, two = await Stream.open(session.port), await Stream.open(session.port)
        await one.state()
        await two.state()
        reader, writer = await _hook(daemon)
        assert (await one.state(timeout=1.0))["seq"] == (await two.state(timeout=1.0))["seq"]
        await asyncio.sleep(QUIET_AFTER_CHANGE + 0.05)  # past the quiet window of the new frame
        assert await post_action(session.port, session.token, "key1") == 204
        assert await post_action(session.port, session.token, "key2") == 204  # too late, harmless
        body = (await _reply(reader))["decision"]
        assert isinstance(body, dict) and body["behavior"] == "allow"
        assert daemon.queue.count() == 0
        writer.close()
        await one.close()
        await two.close()

    _run(scenario)


# --- what must not decide --------------------------------------------------------------------


def test_an_action_without_the_right_token_is_refused_and_the_request_waits() -> None:
    async def scenario(daemon: Daemon, session: Session) -> None:
        stream = await Stream.open(session.port)
        await stream.state()
        reader, writer = await _hook(daemon)
        await stream.state(timeout=1.0)
        assert await post_action(session.port, "W" * 43, "key1") == 403
        with pytest.raises(TimeoutError):
            await _reply(reader, timeout=0.3)  # nothing was decided
        assert daemon.queue.count() == 1
        writer.close()
        await stream.close()

    _run(scenario)


SUGGESTION: dict[str, object] = {
    "type": "addRules",
    "rules": [{"toolName": "Bash", "ruleContent": "touch notes.txt"}],
    "behavior": "allow",
    "destination": "localSettings",
}


async def _hook_suggesting(
    daemon: Daemon,
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    event = _event().to_dict()
    event["suggestions"] = [SUGGESTION]
    reader, writer = await asyncio.open_unix_connection(daemon.socket_path)
    writer.write(encode_line({"v": WIRE_VERSION, "event": event}))
    await writer.drain()
    return reader, writer


def test_the_page_opens_the_confirmation_and_confirms_the_suggested_rule() -> None:
    async def scenario(daemon: Daemon, session: Session) -> None:
        stream = await Stream.open(session.port)
        await stream.state()
        reader, writer = await _hook_suggesting(daemon)
        await stream.state(timeout=1.0)
        await asyncio.sleep(QUIET_AFTER_CHANGE + 0.05)
        assert await post_action(session.port, session.token, "knob_press") == 204
        state = await stream.state(timeout=1.0)
        keys = state["keys"]
        assert isinstance(keys, list) and [k["label"] for k in keys] == ["CONFIRM", "BACK", ""]
        assert keys[2]["aria"] == "Key 3: not in use"
        await asyncio.sleep(QUIET_AFTER_CHANGE + 0.05)  # the confirmation is new on screen
        assert await post_action(session.port, session.token, "key1") == 204
        body = (await _reply(reader))["decision"]
        assert isinstance(body, dict)
        assert (body["behavior"], body["updated_permissions"]) == ("allow", [SUGGESTION])
        writer.close()
        await stream.close()

    _run(scenario)


def test_without_the_token_the_page_can_neither_open_nor_confirm() -> None:
    async def scenario(daemon: Daemon, session: Session) -> None:
        stream = await Stream.open(session.port)
        await stream.state()
        reader, writer = await _hook_suggesting(daemon)
        await stream.state(timeout=1.0)
        await asyncio.sleep(QUIET_AFTER_CHANGE + 0.05)
        assert await post_action(session.port, "W" * 43, "knob_press") == 403
        await asyncio.sleep(QUIET_AFTER_CHANGE + 0.05)
        assert await post_action(session.port, "W" * 43, "key1") == 403
        with pytest.raises(TimeoutError):
            await _reply(reader, timeout=0.3)
        assert daemon.queue.count() == 1
        bindings = daemon.host.bindings()
        assert bindings is not None and bindings.keys[0].label == "ALLOW"
        writer.close()
        await stream.close()

    _run(scenario)


def test_a_page_on_another_origin_cannot_approve() -> None:
    """The issue's scenario: a foreign page posts to /action with all but the right Origin."""

    async def scenario(daemon: Daemon, session: Session) -> None:
        stream = await Stream.open(session.port)
        await stream.state()
        reader, writer = await _hook(daemon)
        await stream.state(timeout=1.0)
        origin = f"http://127.0.0.1:{session.port}".encode()
        forged = action_request(session.port, session.token).replace(origin, b"http://evil.example")
        client_reader, client_writer = await asyncio.open_connection("127.0.0.1", session.port)
        client_writer.write(forged)
        await client_writer.drain()
        data = await asyncio.wait_for(client_reader.read(), 5)
        assert data.split(b" ", 2)[1] == b"403"
        with pytest.raises(TimeoutError):
            await _reply(reader, timeout=0.3)
        assert daemon.queue.count() == 1
        client_writer.close()
        writer.close()
        await stream.close()

    _run(scenario)


def test_with_nobody_watching_an_action_decides_nothing_until_a_tab_shows_the_request() -> None:
    async def scenario(daemon: Daemon, session: Session) -> None:
        reader, writer = await _hook(daemon)
        await _pending(daemon)
        assert daemon.host.displays == ()  # no tab: no display is attached
        assert await post_action(session.port, session.token, "key1") == 204
        with pytest.raises(TimeoutError):
            await _reply(reader, timeout=0.3)  # a valid token, and still nothing was decided
        assert daemon.queue.count() == 1
        stream = await Stream.open(session.port)  # now a tab shows it
        await stream.state()
        await asyncio.sleep(QUIET_AFTER_CHANGE + 0.05)  # past the quiet window of the new frame
        assert await post_action(session.port, session.token, "key1") == 204
        body = (await _reply(reader))["decision"]
        assert isinstance(body, dict) and body["behavior"] == "allow"
        writer.close()
        await stream.close()

    _run(scenario)


# --- the display, the session and the lifecycle ----------------------------------------------


def test_the_display_is_attached_only_while_a_tab_is_watching() -> None:
    async def scenario(daemon: Daemon, session: Session) -> None:
        assert daemon.host.displays == ()
        stream = await Stream.open(session.port)
        await stream.state()
        assert len(daemon.host.displays) == 1 and daemon.host.displays[0].name == "virtual"
        await stream.close()
        await asyncio.sleep(0.1)
        assert daemon.host.displays == ()

    _run(scenario)


def test_the_session_file_is_private_and_matches_the_server_and_goes_away_on_stop() -> None:
    async def run() -> None:
        with short_dir() as base:
            daemon = _daemon(base)
            await daemon.start()
            path = base / "run" / SESSION_NAME
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
            session = read_session(base / "run", UID)
            assert session is not None and len(session.token) >= 43
            status, _, _ = await fetch(session.port, "/")
            assert status == 200
            await daemon.stop()
            assert not path.exists()
            with pytest.raises(OSError):
                await asyncio.open_connection("127.0.0.1", session.port)

    asyncio.run(run())


def test_each_run_has_its_own_token() -> None:
    async def run() -> None:
        tokens = set()
        for _ in range(3):
            with short_dir() as base:
                daemon = _daemon(base)
                await daemon.start()
                session = read_session(base / "run", UID)
                assert session is not None
                tokens.add(session.token)
                await daemon.stop()
        assert len(tokens) == 3

    asyncio.run(run())


def test_stopping_the_daemon_ends_the_open_streams() -> None:
    async def run() -> None:
        with short_dir() as base:
            daemon = _daemon(base)
            await daemon.start()
            session = read_session(base / "run", UID)
            assert session is not None
            stream = await Stream.open(session.port)
            await stream.state()
            await daemon.stop()
            with pytest.raises(EOFError):
                await stream.block()

    asyncio.run(run())


def test_a_port_that_is_taken_does_not_stop_the_daemon_or_a_hook_round_trip(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def run() -> None:
        blocker = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
        taken = blocker.sockets[0].getsockname()[1]
        with short_dir() as base, caplog.at_level(logging.WARNING, logger="agent_desk.daemon"):
            daemon = _daemon(base, web_port=taken)
            await daemon.start()  # does not raise
            assert read_session(base / "run", UID) is None and daemon._web is None
            reader, writer = await _hook(daemon)
            await _pending(daemon)
            pending = daemon.broker.pending()[0]
            decision = Decision(pending.request_key, "allow", "console")
            assert daemon.broker.decide(pending.id, decision)
            body = (await _reply(reader))["decision"]
            assert isinstance(body, dict) and body["behavior"] == "allow"
            writer.close()
            await daemon.stop()
        blocker.close()

    asyncio.run(run())
    assert "virtual display disabled: port unavailable" in caplog.text


def test_the_default_port_is_the_one_reserved_for_this_app() -> None:
    from agent_desk.daemon.server import DEFAULT_WEB_PORT

    assert DEFAULT_WEB_PORT == 4230


def test_a_bad_port_in_the_environment_falls_back_to_the_default(
    caplog: pytest.LogCaptureFixture,
) -> None:
    from agent_desk.daemon.server import DEFAULT_WEB_PORT, web_port_from

    with caplog.at_level(logging.WARNING, logger="agent_desk.daemon"):
        for bad in ("abc", "80", "70000", "", "-1", "4230.5", "١٢٣٤"):
            assert web_port_from({"AGENT_DESK_WEB_PORT": bad}) == DEFAULT_WEB_PORT
    assert web_port_from({}) == DEFAULT_WEB_PORT
    assert web_port_from({"AGENT_DESK_WEB_PORT": "4999"}) == 4999
    assert "AGENT_DESK_WEB_PORT" in caplog.text
