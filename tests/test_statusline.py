"""`agent-desk statusline`: the payload parser, the client in both forms, the marker, the wire
schema and the startup budget."""

import contextlib
import io
import json
import os
import re
import socket
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from agent_desk.agents.claude_code import (
    MAX_STATUSLINE,
    StatusReport,
    parse_statusline,
    statusline_marker,
)
from agent_desk.core.events import Ignored
from agent_desk.core.quota import Window
from agent_desk.daemon.transport import UnixTransport, prepare_runtime_dir
from agent_desk.statusline import CONNECT_TIMEOUT, report_message, run_statusline
from tests.daemon_helpers import short_dir

FIXTURES = Path(__file__).parent / "fixtures" / "claude"
SCHEMA = json.loads((Path(__file__).parent.parent / "schema" / "v1" / "quota.json").read_text())
FULL_SESSION = Window(23.5, 1_900_000_000.0)
FULL_WEEK = Window(87.9, 1_900_400_000.0)
# Strings of the full fixture that must never leave the client.
PRIVATE = (
    "fixture-session-7f3a",
    "fixture-user",
    "fixture-project",
    "fixture-model-id",
    "Fixture Model",
    "0.4321",
    "2.1.329",
)


def fixture(name: str) -> bytes:
    return (FIXTURES / f"statusline_{name}.json").read_bytes()


class FakeTransport:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[Mapping[str, object]] = []
        self.fail = fail
        self.stdout_closed_when_sent: list[bool] = []
        self.stdout: io.BytesIO | None = None

    def send(self, message: Mapping[str, object]) -> None:
        if self.stdout is not None:
            self.stdout_closed_when_sent.append(self.stdout.closed)
        if self.fail:
            raise OSError("down")
        self.sent.append(message)

    def ask(self, message: Mapping[str, object], timeout: float) -> dict[str, object] | None:
        raise AssertionError("the status line never waits for a reply")


class KeptBytes(io.BytesIO):
    """A stdout whose content survives `close()`."""

    def close(self) -> None:
        self.kept = self.getvalue()
        super().close()


def run(
    raw: bytes, *args: str, loc: str | None = "en", transport: FakeTransport | None = None
) -> tuple[int, bytes, FakeTransport]:
    link = transport or FakeTransport()
    out = KeptBytes()
    link.stdout = out
    code = run_statusline(
        list(args), stdin=io.BytesIO(raw), stdout=out, env={}, loc=loc, transport=link
    )
    data = out.kept if out.closed else out.getvalue()
    return code, data, link


# --- parse_statusline ------------------------------------------------------------------------


def test_the_full_payload_gives_both_windows_and_a_marker() -> None:
    report = parse_statusline(fixture("full"))
    assert isinstance(report, StatusReport)
    assert (report.session, report.week) == (FULL_SESSION, FULL_WEEK)
    assert report.marker is not None


def test_integers_are_accepted() -> None:
    report = parse_statusline(fixture("integers"))
    assert isinstance(report, StatusReport)
    assert report.session == Window(25.0, 1_900_000_000.0)
    assert report.week == Window(87.0, 1_900_400_000.0)


def test_no_rate_limits_is_ignored() -> None:
    assert parse_statusline(fixture("no_rate_limits")) == Ignored("no_rate_limits")


def test_one_window_only_leaves_the_other_empty() -> None:
    report = parse_statusline(fixture("session_only"))
    assert isinstance(report, StatusReport)
    assert (report.session, report.week) == (FULL_SESSION, None)


def test_a_spend_limit_alone_gives_two_empty_windows() -> None:
    report = parse_statusline(fixture("spend_limit_only"))
    assert isinstance(report, StatusReport)
    assert (report.session, report.week) == (None, None)


@pytest.mark.parametrize("name", ["negative", "above", "nan_string", "bool", "string"])
def test_a_bad_used_value_empties_only_its_window(name: str) -> None:
    report = parse_statusline(fixture(f"bad_{name}"))
    assert isinstance(report, StatusReport)
    assert (report.session, report.week) == (None, FULL_WEEK)


def test_a_bad_reset_time_empties_only_its_window() -> None:
    report = parse_statusline(fixture("bad_resets_at"))
    assert isinstance(report, StatusReport)
    assert (report.session, report.week) == (FULL_SESSION, None)


@pytest.mark.parametrize(
    "limits",
    [
        {"five_hour": {"used_percentage": float("nan"), "resets_at": 1}},
        {"five_hour": {"used_percentage": 1e309, "resets_at": 1}},
        {"five_hour": {"used_percentage": 10, "resets_at": True}},
        {"five_hour": {"used_percentage": 10, "resets_at": -1}},
        {"five_hour": {"used_percentage": 10, "resets_at": 2**41}},
        {"five_hour": {"used_percentage": 10}},
        {"five_hour": [10, 1]},
        {"five_hour": None},
    ],
)
def test_other_malformed_windows_are_no_data(limits: dict[str, object]) -> None:
    raw = json.dumps({"rate_limits": limits}).replace("Infinity", "1e309").encode()
    report = parse_statusline(raw)
    assert isinstance(report, StatusReport)
    assert report.session is None


def test_a_payload_over_the_limit_is_not_parsed() -> None:
    raw = fixture("full")
    padded = raw[:-2] + b', "padding": "' + b"x" * MAX_STATUSLINE + b'"}\n'
    assert parse_statusline(padded) == Ignored("too_large")


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        (b"", "not_json"),
        (b"{not json", "not_json"),
        (b"\xff\xfe", "not_json"),
        (b"[1, 2]", "not_an_object"),
        (b'"text"', "not_an_object"),
        (b'{"rate_limits": [1]}', "no_rate_limits"),
    ],
)
def test_bad_input_never_raises(raw: bytes, reason: str) -> None:
    assert parse_statusline(raw) == Ignored(reason)


def test_deep_nesting_never_raises() -> None:
    # Whether the parser hits the recursion limit depends on the interpreter's stack; either
    # way the result is a fixed reason, never an exception.
    for raw in (b"[" * 100_000 + b"]" * 100_000, b'{"a":' * 100_000 + b"1" + b"}" * 100_000):
        result = parse_statusline(raw)
        assert isinstance(result, Ignored)
        assert result.reason in ("too_deep", "not_an_object", "no_rate_limits")


# --- the marker ------------------------------------------------------------------------------


def test_the_marker_is_stable_for_the_same_session_and_duration() -> None:
    data = {"session_id": "s", "cost": {"total_api_duration_ms": 10}}
    assert statusline_marker(data) == statusline_marker(dict(data))


def test_the_marker_changes_when_the_duration_grows() -> None:
    a = statusline_marker({"session_id": "s", "cost": {"total_api_duration_ms": 10}})
    b = statusline_marker({"session_id": "s", "cost": {"total_api_duration_ms": 11}})
    c = statusline_marker({"session_id": "t", "cost": {"total_api_duration_ms": 10}})
    assert len({a, b, c}) == 3


def test_the_marker_is_sixteen_lowercase_hex_characters() -> None:
    marker = statusline_marker({"session_id": "s", "cost": {"total_api_duration_ms": 10}})
    assert marker is not None and re.fullmatch(r"[0-9a-f]{16}", marker)


@pytest.mark.parametrize(
    "data",
    [
        {"cost": {"total_api_duration_ms": 10}},
        {"session_id": "", "cost": {"total_api_duration_ms": 10}},
        {"session_id": 5, "cost": {"total_api_duration_ms": 10}},
        {"session_id": "s"},
        {"session_id": "s", "cost": {}},
        {"session_id": "s", "cost": {"total_api_duration_ms": True}},
        {"session_id": "s", "cost": {"total_api_duration_ms": "10"}},
        {"session_id": "s", "cost": 10},
    ],
)
def test_no_marker_without_both_fields(data: dict[str, object]) -> None:
    assert statusline_marker(data) is None


def test_the_marker_never_carries_the_session_id() -> None:
    report = parse_statusline(fixture("full"))
    assert isinstance(report, StatusReport) and report.marker is not None
    assert "fixture" not in report.marker


# --- the client ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("loc", "text"),
    [
        ("en", "session 23% · week 87%\n"),
        ("pt-BR", "sessão 23% · semana 87%\n"),
        ("es", "sesión 23\u00a0% · semana 87\u00a0%\n"),
    ],
)
def test_the_default_form_prints_the_labeled_text(loc: str, text: str) -> None:
    code, out, link = run(fixture("full"), loc=loc)
    assert code == 0
    assert out.decode() == text
    assert len(link.sent) == 1


def test_a_missing_window_prints_a_dash() -> None:
    _, out, _ = run(fixture("session_only"))
    assert out.decode() == "session 23% · week -\n"


def test_no_rate_limits_prints_dashes_and_sends_nothing() -> None:
    code, out, link = run(fixture("no_rate_limits"))
    assert (code, out.decode(), link.sent) == (0, "session - · week -\n", [])


def test_pass_copies_the_input_byte_for_byte_and_still_sends() -> None:
    raw = fixture("full")
    code, out, link = run(raw, "--pass")
    assert (code, out) == (0, raw)
    assert len(link.sent) == 1


def test_pass_closes_stdout_before_sending() -> None:
    _, _, link = run(fixture("full"), "--pass")
    assert link.stdout_closed_when_sent == [True]


def test_pass_copies_invalid_utf8_and_a_huge_payload() -> None:
    for raw in (b"\xff\xfe\x00 not text", b"x" * (MAX_STATUSLINE + 10)):
        code, out, link = run(raw, "--pass")
        assert (code, out, link.sent) == (0, raw, [])


def test_a_daemon_that_is_down_changes_nothing() -> None:
    for args in ((), ("--pass",)):
        healthy = run(fixture("full"), *args)
        down = run(fixture("full"), *args, transport=FakeTransport(fail=True))
        assert (down[0], down[1]) == (healthy[0], healthy[1])


def test_the_message_has_exactly_the_schema_fields() -> None:
    _, _, link = run(fixture("full"))
    (message,) = link.sent
    assert set(message) == {"v", "quota"}
    quota = message["quota"]
    assert isinstance(quota, dict)
    assert set(quota) == {"session", "week", "marker"}
    assert quota["session"] == {"used": 23.5, "resets_at": 1_900_000_000}
    Draft202012Validator(SCHEMA).validate(quota)


def test_nothing_private_leaves_the_client() -> None:
    for args in ((), ("--pass",)):
        _, _, link = run(fixture("full"), *args)
        wire = json.dumps(link.sent)
        for private in PRIVATE:
            assert private not in wire


# --- the wire schema -------------------------------------------------------------------------


def test_the_schema_is_valid() -> None:
    Draft202012Validator.check_schema(SCHEMA)


@pytest.mark.parametrize(
    "name", ["full", "integers", "session_only", "spend_limit_only", "bad_negative"]
)
def test_every_report_validates(name: str) -> None:
    report = parse_statusline(fixture(name))
    assert isinstance(report, StatusReport)
    Draft202012Validator(SCHEMA).validate(report_message(report)["quota"])


@pytest.mark.parametrize(
    "bad",
    [
        {"session": None, "week": None, "marker": None, "extra": 1},
        {"session": None, "week": None},
        {"session": {"used": 1, "resets_at": 1, "x": 1}, "week": None, "marker": None},
        {"session": {"used": 101, "resets_at": 1}, "week": None, "marker": None},
        {"session": {"used": 1, "resets_at": 1.5}, "week": None, "marker": None},
        {"session": None, "week": None, "marker": "abc"},
        {"session": None, "week": None, "marker": "ABCDEF0123456789"},
    ],
)
def test_the_schema_rejects_what_the_daemon_rejects(bad: dict[str, object]) -> None:
    assert not Draft202012Validator(SCHEMA).is_valid(bad)


# --- startup ---------------------------------------------------------------------------------


def test_the_client_imports_nothing_heavy() -> None:
    code = (
        "import agent_desk.statusline, agent_desk.cli, sys; "
        "print(sorted(m for m in ('PIL', 'asyncio', 'opentelemetry') if m in sys.modules))"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert proc.stdout.strip() == "[]"


def test_the_connect_gives_up_quickly() -> None:
    assert CONNECT_TIMEOUT == 0.25
    with short_dir() as base:
        prepare_runtime_dir(base, os.getuid())
        path = base / "s"
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(str(path))
        listener.listen(0)
        # Fill the backlog so a further connect blocks instead of completing.
        fillers = []
        try:
            for _ in range(8):
                filler = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                filler.setblocking(False)
                with contextlib.suppress(OSError):  # BlockingIOError: the backlog is full
                    filler.connect(str(path))
                fillers.append(filler)
            link = UnixTransport(path, connect_timeout=CONNECT_TIMEOUT)
            started = time.monotonic()
            link.send({"v": 1, "quota": {"session": None, "week": None, "marker": None}})
            assert time.monotonic() - started < 1.0
        finally:
            for filler in fillers:
                filler.close()
            listener.close()


def test_the_real_command_in_both_forms() -> None:
    env = {**os.environ, "XDG_RUNTIME_DIR": "/tmp/ad-nobody-home", "AGENT_DESK_LOCALE": "en"}
    raw = fixture("full")
    plain = subprocess.run(
        [sys.executable, "-m", "agent_desk", "statusline"],
        input=raw,
        capture_output=True,
        env=env,
        check=False,
    )
    assert (plain.returncode, plain.stdout, plain.stderr) == (
        0,
        "session 23% · week 87%\n".encode(),
        b"",
    )
    passed = subprocess.run(
        [sys.executable, "-m", "agent_desk", "statusline", "--pass"],
        input=raw,
        capture_output=True,
        env=env,
        check=False,
    )
    assert (passed.returncode, passed.stdout, passed.stderr) == (0, raw, b"")
