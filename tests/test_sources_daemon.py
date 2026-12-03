"""Decision sources through a real daemon and socket: the acceptance tests of FN-16."""

import asyncio
import json
import time
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from importlib.metadata import EntryPoint
from pathlib import Path
from typing import Any

import pytest
from opentelemetry.sdk.trace import TracerProvider

from agent_desk.config import Config, SourcesConfig
from agent_desk.config import write as write_config
from agent_desk.core.events import Decision, Event
from agent_desk.core.inputs import InputEvent
from agent_desk.core.sources import SourceLimits
from agent_desk.daemon.host import QUIET_AFTER_CHANGE
from agent_desk.daemon.server import Daemon
from agent_desk.daemon.source_hub import SourceSpec, load_source_specs
from agent_desk.daemon.transport import WIRE_VERSION, encode_line
from agent_desk.i18n import t
from tests.daemon_helpers import short_dir
from tests.host_helpers import FakeDisplay
from tests.plugins.sources import BlockingSource, GoodSource

TS = datetime(2026, 12, 3, tzinfo=UTC).isoformat()


def _event(n: int = 1) -> Event:
    return Event(
        "permission_requested",
        "claude-code",
        "s1",
        "/work/billing-api",
        TS,
        request_key=f"s1:Bash:k{n}",
        tool_name="Bash",
        tool_input={"command": f"make deploy-{n}"},
    )


def _daemon(base: Path, specs: list[SourceSpec], **extra: Any) -> Daemon:
    return Daemon(
        base / "run",
        data_dir=base / "data",
        env={"AGENT_DESK_LOCALE": "en"},
        tracer=TracerProvider().get_tracer("test"),
        web_port=0,
        sources=specs,
        **extra,
    )


def _spec(name: str, source: object, decide: bool = True) -> SourceSpec:
    return SourceSpec(name, lambda _settings: source, {}, decide)


def _lines(base: Path) -> list[dict[str, Any]]:
    files = sorted((base / "data").glob("decisions-*.jsonl"))
    return [json.loads(line) for f in files for line in f.read_text().splitlines()]


async def _until(check: Callable[[], object], what: str, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not check():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        await asyncio.sleep(0.01)


async def _ask(daemon: Daemon, n: int = 1) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    reader, writer = await asyncio.open_unix_connection(daemon.socket_path)
    writer.write(encode_line({"v": WIRE_VERSION, "event": _event(n).to_dict()}))
    await writer.drain()
    return reader, writer


async def _answerable(daemon: Daemon, source: GoodSource, name: str, n: int) -> str:
    await _until(lambda: len(source.requests) >= n, f"request {n} shown")
    ticket = source.requests[n - 1].ticket
    hub = daemon.sources
    await _until(lambda: hub._sources[name].tickets[ticket].answerable, "answerable")
    return ticket


def _run(body: Callable[[], Coroutine[object, object, None]]) -> None:
    asyncio.run(body())


def test_a_source_that_blocks_for_10_s_does_not_delay_a_console_answer() -> None:
    async def body() -> None:
        with short_dir() as base:
            blocking = BlockingSource()
            daemon = _daemon(base, [_spec("blocked", blocking)])
            await daemon.start()
            try:
                display = FakeDisplay()
                daemon.host.attach_display(display)
                reader, writer = await _ask(daemon)
                await _until(blocking.entered.is_set, "the source is blocked")
                await _until(lambda: len(display.pushes) > 1, "the request on screen")
                await asyncio.sleep(QUIET_AFTER_CHANGE + 0.05)
                pressed = time.monotonic()
                daemon.host.input(InputEvent("key1", 0.0))
                reply = json.loads(await asyncio.wait_for(reader.readline(), 5))
                assert time.monotonic() - pressed < 1.0
                assert not blocking.release.is_set()  # still blocked when the answer came
                assert (reply["decision"]["behavior"], reply["decision"]["by"]) == (
                    "allow",
                    "console",
                )
                writer.close()
            finally:
                stopping = time.monotonic()
                await daemon.stop()
                assert time.monotonic() - stopping < SourceLimits().stop_timeout + 1.0
                blocking.release.set()

    _run(body)


def test_late_and_unknown_answers_from_a_source_are_refused_and_logged() -> None:
    async def body() -> None:
        with short_dir() as base:
            good = GoodSource()
            daemon = _daemon(base, [_spec("phone", good)])
            await daemon.start()
            try:
                reader, writer = await _ask(daemon)
                ticket = await _answerable(daemon, good, "phone", 1)
                (pending,) = daemon.broker.pending()
                console = Decision(pending.request_key, "deny", "console")
                assert daemon.queue.resolve(pending.id, console) == "decided"
                reply = json.loads(await asyncio.wait_for(reader.readline(), 5))
                assert reply["decision"]["by"] == "console"
                assert await good.answer_later(ticket, "allow") == "late"
                assert await good.answer_later("0" * 32, "allow") == "unknown"
                writer.close()
            finally:
                await daemon.stop()
            lines = _lines(base)
            assert [(x["reason"], x["by"], x["source"]) for x in lines] == [
                ("decided", "console", None),
                ("late", "source", "phone"),
                ("unknown_key", "source", "phone"),
            ]

    _run(body)


def test_a_source_answer_reaches_the_hook_as_by_source() -> None:
    async def body() -> None:
        with short_dir() as base:
            good = GoodSource()
            daemon = _daemon(base, [_spec("phone", good)])
            await daemon.start()
            try:
                reader, writer = await _ask(daemon)
                ticket = await _answerable(daemon, good, "phone", 1)
                assert await good.answer_later(ticket, "deny", "not now") == "accepted"
                reply = json.loads(await asyncio.wait_for(reader.readline(), 5))
                assert reply["decision"]["behavior"] == "deny"
                assert reply["decision"]["by"] == "source"
                assert reply["decision"]["message"] == "not now"
                assert "updated_permissions" not in reply["decision"]
                writer.close()
            finally:
                await daemon.stop()
            (line,) = _lines(base)
            assert (line["by"], line["source"], line["reason"]) == ("source", "phone", "decided")

    _run(body)


def test_start_says_what_each_source_can_do(capsys: pytest.CaptureFixture[str]) -> None:
    async def body() -> None:
        with short_dir() as base:
            daemon = _daemon(
                base, [_spec("phone", GoodSource()), _spec("watch", GoodSource(), False)]
            )
            await daemon.start()
            await daemon.stop()

    _run(body)
    err = capsys.readouterr().err
    assert t("sources.enabled_decide", "en", name="phone") in err
    assert t("sources.enabled_observe", "en", name="watch") in err


def test_without_sources_nothing_is_said(capsys: pytest.CaptureFixture[str]) -> None:
    async def body() -> None:
        with short_dir() as base:
            daemon = _daemon(base, [])
            await daemon.start()
            await daemon.stop()

    _run(body)
    assert "Decision source" not in capsys.readouterr().err


def test_a_reload_moves_a_source_to_observe_and_a_removal_stops_it(
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def body() -> None:
        with short_dir() as base:
            config = base / "config.toml"
            write_config(config, Config(sources=SourcesConfig(decide=("phone",))))
            good = GoodSource()
            daemon = _daemon(base, [_spec("phone", good)], config_path=config, config_poll=0.05)
            await daemon.start()
            try:
                reader, writer = await _ask(daemon)
                ticket = await _answerable(daemon, good, "phone", 1)
                write_config(config, Config(sources=SourcesConfig(observe=("phone",))))
                await _until(lambda: not daemon.sources.can_decide("phone"), "observe")
                assert await good.answer_later(ticket, "allow") == "read_only"
                write_config(config, Config(sources=SourcesConfig(decide=("phone", "other"))))
                await asyncio.sleep(0.3)
                assert not daemon.sources.can_decide("phone")  # never granted by a reload
                write_config(config, Config())
                await _until(lambda: good.stopped, "stopped")
                assert daemon.sources.state("phone") == "disabled"
                writer.close()
            finally:
                await daemon.stop()
            assert [x["reason"] for x in _lines(base)][:1] == ["read_only"]

    _run(body)
    err = capsys.readouterr().err
    assert t("sources.restart_to_enable", "en", name="other") in err
    removed = t("sources.reason.removed", "en")
    assert t("sources.disabled", "en", name="phone", reason=removed) in err


# --- the example source, end to end -------------------------------------------------------------

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "file-drop-source" / "src"


def test_the_example_source_answers_a_request_end_to_end(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(EXAMPLE))
    entry = EntryPoint("file-drop", "agent_desk_file_drop:create_source", "agent_desk.sources")

    async def body() -> None:
        with short_dir() as base:
            drop = base / "drop"
            loaded = load_source_specs(
                ["file-drop"], [], {"file-drop": {"dir": str(drop)}}, [entry]
            )
            assert loaded.problems == ()
            daemon = _daemon(base, list(loaded.specs))
            await daemon.start()
            try:
                reader, writer = await _ask(daemon)
                await _until(lambda: list(drop.glob("*.request.json")), "a request file", 10.0)
                (request_file,) = drop.glob("*.request.json")
                assert request_file.stat().st_mode & 0o777 == 0o600
                assert drop.stat().st_mode & 0o777 == 0o700
                shown = json.loads(request_file.read_text())
                assert shown["body"] == ["make deploy-1"] and shown["project"] == "billing-api"
                assert "s1" not in json.dumps(shown) and "/work" not in json.dumps(shown)
                ticket = shown["ticket"]
                await _until(
                    lambda: daemon.sources._sources["file-drop"].tickets[ticket].answerable,
                    "answerable",
                )
                (drop / f"{ticket}.answer.json").write_text('{"behavior": "allow"}')
                reply = json.loads(await asyncio.wait_for(reader.readline(), 10))
                assert (reply["decision"]["behavior"], reply["decision"]["by"]) == (
                    "allow",
                    "source",
                )
                await _until(lambda: not request_file.exists(), "the request file removed")
                writer.close()
            finally:
                await daemon.stop()
            (line,) = _lines(base)
            assert (line["source"], line["reason"], line["by"]) == (
                "file-drop",
                "decided",
                "source",
            )

    _run(body)


def test_the_example_refuses_a_folder_others_can_write(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(EXAMPLE))
    entry = EntryPoint("file-drop", "agent_desk_file_drop:create_source", "agent_desk.sources")

    async def body() -> None:
        with short_dir() as base:
            drop = base / "drop"
            drop.mkdir(mode=0o700)
            drop.chmod(0o777)
            loaded = load_source_specs(
                ["file-drop"], [], {"file-drop": {"dir": str(drop)}}, [entry]
            )
            daemon = _daemon(base, list(loaded.specs))
            await daemon.start()
            try:
                await _until(
                    lambda: daemon.sources.state("file-drop") == "disabled", "refused", 5.0
                )
            finally:
                await daemon.stop()

    _run(body)


def test_the_example_needs_an_absolute_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(EXAMPLE))
    import agent_desk_file_drop

    for bad in ({}, {"dir": "relative/drop"}, {"dir": 3}):
        with pytest.raises(ValueError):
            agent_desk_file_drop.create_source(bad)


def test_stopping_the_daemon_stops_its_sources_before_releasing_the_queue() -> None:
    async def body() -> None:
        with short_dir() as base:
            good = GoodSource()
            daemon = _daemon(base, [_spec("phone", good)])
            await daemon.start()
            reader, writer = await _ask(daemon)
            await _answerable(daemon, good, "phone", 1)
            await daemon.stop()
            assert good.stopped
            assert good.resolved == []  # no ending told for the shutdown release
            assert daemon.sources.state("phone") == "stopped"
            writer.close()

    _run(body)
