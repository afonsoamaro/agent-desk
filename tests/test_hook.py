import io
import json
import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from agent_desk.agents.claude_code import MAX_RAW, render_decision
from agent_desk.core.events import Behavior, Decision
from agent_desk.daemon import server
from agent_desk.daemon.transport import (
    UnixTransport,
    bind_unix_socket,
    is_running,
    prepare_runtime_dir,
)
from agent_desk.hook import run_hook
from tests.daemon_helpers import RunningDaemon, short_dir
from tests.timing_helpers import skip_when_loaded

FIXTURES = Path(__file__).parent / "fixtures" / "claude"
NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
POOL = ThreadPoolExecutor(max_workers=8)


def _payload(name: str) -> bytes:
    return (FIXTURES / f"{name}.payload.json").read_bytes()


class Result:
    def __init__(self, code: int, out: str) -> None:
        self.code = code
        self.out = out


def _hook(
    event: str, payload: bytes, daemon_path: Path, env: Mapping[str, str] | None = None
) -> Result:
    out = io.StringIO()
    code = run_hook(
        event,
        stdin=io.BytesIO(payload),
        stdout=out,
        env=env or {},
        now=NOW,
        transport=UnixTransport(daemon_path),
    )
    return Result(code, out.getvalue())


def _start(event: str, name: str, d: RunningDaemon) -> Future[Result]:
    return POOL.submit(_hook, event, _payload(name), d.socket_path)


def _daemon(base: Path, **kwargs: object) -> RunningDaemon:
    return RunningDaemon(base / "agent-desk", **kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize("behavior", ["allow", "deny", "pass"])
def test_allow_deny_and_pass_produce_the_right_stdout(behavior: Behavior) -> None:
    with short_dir() as base, _daemon(base) as d:
        future = _start("PermissionRequest", "permission_request_bash", d)
        (pending_id,) = d.wait_for_pending(1)
        decision = Decision(d.request_key_of(pending_id), behavior, "console", "not now")
        assert d.decide(pending_id, decision)
        result = future.result(5)
        assert result.code == 0
        assert result.out == render_decision(decision)
        assert (result.out == "") == (behavior == "pass")


def test_daemon_down_exits_0_with_empty_stdout_in_under_200_ms() -> None:
    skip_when_loaded()
    env = {**os.environ, "XDG_RUNTIME_DIR": "/tmp/ad-nobody-home"}
    durations: list[float] = []
    for _ in range(5):
        started = time.monotonic()
        proc = subprocess.run(
            [sys.executable, "-m", "agent_desk", "hook", "PermissionRequest"],
            input=_payload("permission_request_bash"),
            capture_output=True,
            env=env,
            check=False,
        )
        durations.append(time.monotonic() - started)
        assert proc.returncode == 0
        assert proc.stdout == b""
    assert min(durations) < 0.2, durations


def test_end_to_end_through_the_real_command() -> None:
    with short_dir() as base, _daemon(base) as d:
        env = {**os.environ, "XDG_RUNTIME_DIR": str(base)}
        future: Future[subprocess.CompletedProcess[bytes]] = POOL.submit(
            subprocess.run,
            [sys.executable, "-m", "agent_desk", "hook", "PermissionRequest"],
            input=_payload("permission_request_bash"),
            capture_output=True,
            env=env,
            check=False,
        )
        (pending_id,) = d.wait_for_pending(1)
        decision = Decision(d.request_key_of(pending_id), "allow", "console")
        assert d.decide(pending_id, decision)
        proc = future.result(10)
        assert proc.returncode == 0
        assert proc.stdout.decode() == render_decision(decision)


@pytest.mark.parametrize(
    ("event", "fixture"),
    [
        ("PostToolUse", "post_tool_use_bash"),
        ("PermissionDenied", "permission_denied_bash"),
        ("Stop", "stop"),
    ],
)
def test_a_terminal_side_event_releases_the_waiting_hook_with_pass(
    event: str, fixture: str
) -> None:
    with short_dir() as base, _daemon(base) as d:
        waiting = _start("PermissionRequest", "permission_request_bash", d)
        (pending_id,) = d.wait_for_pending(1)
        key = d.request_key_of(pending_id)
        assert _hook(event, _payload(fixture), d.socket_path).out == ""
        result = waiting.result(5)
        assert (result.code, result.out) == (0, "")
        assert d.pending_ids() == []
        # the late answer finds nothing to decide
        assert not d.decide(pending_id, Decision(key, "allow", "console"))


def test_two_simultaneous_identical_requests_each_get_their_own_decision() -> None:
    with short_dir() as base, _daemon(base) as d:
        first = _start("PermissionRequest", "permission_request_bash", d)
        second = _start("PermissionRequest", "permission_request_bash", d)
        ids = d.wait_for_pending(2)
        assert len(set(ids)) == 2
        key = d.request_key_of(ids[0])
        assert d.decide(ids[0], Decision(key, "allow", "console"))
        assert d.decide(ids[1], Decision(key, "deny", "console", "no"))
        outs = {first.result(5).out, second.result(5).out}
        assert outs == {
            render_decision(Decision(key, "allow", "console")),
            render_decision(Decision(key, "deny", "console", "no")),
        }


def test_daemon_stopped_while_a_hook_waits_hands_the_prompt_back_quickly() -> None:
    with short_dir() as base, _daemon(base) as d:
        waiting = _start("PermissionRequest", "permission_request_bash", d)
        d.wait_for_pending(1)
        started = time.monotonic()
        d.stop_daemon()
        result = waiting.result(5)
        assert (result.code, result.out) == (0, "")
        assert time.monotonic() - started < 2


def test_the_wait_limit_releases_the_hook_with_pass() -> None:
    with short_dir() as base, _daemon(base, wait_limit=0.3) as d:
        started = time.monotonic()
        result = _hook("PermissionRequest", _payload("permission_request_bash"), d.socket_path)
        assert (result.code, result.out) == (0, "")
        assert 0.25 < time.monotonic() - started < 3
        assert d.pending_ids() == []


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[object] = []

    def send(self, message: Mapping[str, object]) -> None:
        self.calls.append(message)

    def ask(self, message: Mapping[str, object], timeout: float) -> dict[str, object] | None:
        self.calls.append(message)
        return None


@pytest.mark.parametrize("raw", [b"", b"{", b"[]", b" " * (MAX_RAW + 1), b'{"session_id": 1}'])
def test_malformed_stdin_sends_nothing_and_prints_nothing(raw: bytes) -> None:
    recorder = _Recorder()
    out = io.StringIO()
    code = run_hook(
        "PermissionRequest",
        stdin=io.BytesIO(raw),
        stdout=out,
        env={},
        now=NOW,
        transport=recorder,
    )
    assert (code, out.getvalue(), recorder.calls) == (0, "", [])


def test_a_transport_that_explodes_still_exits_0_quietly() -> None:
    class Exploding:
        def send(self, message: Mapping[str, object]) -> None:
            raise RuntimeError("boom")

        def ask(self, message: Mapping[str, object], timeout: float) -> dict[str, object] | None:
            raise RuntimeError("boom")

    out = io.StringIO()
    code = run_hook(
        "PermissionRequest",
        stdin=io.BytesIO(_payload("permission_request_bash")),
        stdout=out,
        env={},
        now=NOW,
        transport=Exploding(),
    )
    assert (code, out.getvalue()) == (0, "")


def _rogue_server(base: Path, reply: Callable[[dict[str, object]], bytes]) -> Path:
    runtime = base / "agent-desk"
    prepare_runtime_dir(runtime, os.getuid())
    path = runtime / "d.sock"
    sock = bind_unix_socket(path, os.getuid())
    sock.setblocking(True)

    def serve() -> None:
        conn, _ = sock.accept()
        with conn:
            line = conn.makefile("rb").readline()
            conn.sendall(reply(json.loads(line)))

    threading.Thread(target=serve, daemon=True).start()
    return path


@pytest.mark.parametrize(
    "tamper",
    [
        lambda key: {
            "v": 1,
            "decision": {"request_key": "x:y:z", "behavior": "allow", "by": "console"},
        },
        lambda key: {
            "v": 2,
            "decision": {"request_key": key, "behavior": "allow", "by": "console"},
        },
        lambda key: {
            "v": 1,
            "decision": {"request_key": key, "behavior": "maybe", "by": "console"},
        },
        lambda key: {"v": 1, "decision": {"request_key": key, "behavior": "allow", "by": "pad"}},
        lambda key: {
            "v": 1,
            "decision": {
                "request_key": key,
                "behavior": "allow",
                "by": "console",
                "updated_permissions": "all",
            },
        },
        lambda key: {"v": 1, "decision": "allow"},
    ],
)
def test_a_reply_that_does_not_match_the_request_is_ignored(
    tamper: Callable[[str], dict[str, object]],
) -> None:
    with short_dir() as base:

        def reply(request: dict[str, object]) -> bytes:
            event = request["event"]
            assert isinstance(event, dict)
            return json.dumps(tamper(str(event["request_key"]))).encode() + b"\n"

        path = _rogue_server(base, reply)
        result = _hook("PermissionRequest", _payload("permission_request_bash"), path)
        assert (result.code, result.out) == (0, "")


SUGGESTED: dict[str, object] = json.loads(_payload("permission_request_bash"))[
    "permission_suggestions"
][0]


def _reply_with(behavior: str, updated: object) -> Callable[[dict[str, object]], bytes]:
    def reply(request: dict[str, object]) -> bytes:
        event = request["event"]
        assert isinstance(event, dict)
        decision = {
            "request_key": event["request_key"],
            "behavior": behavior,
            "by": "console",
            "updated_permissions": updated,
        }
        return json.dumps({"v": 1, "decision": decision}).encode() + b"\n"

    return reply


def test_an_allow_with_the_suggested_rule_reaches_claude_code() -> None:
    with short_dir() as base:
        path = _rogue_server(base, _reply_with("allow", [SUGGESTED]))
        result = _hook("PermissionRequest", _payload("permission_request_bash"), path)
        out = json.loads(result.out)
        decision = out["hookSpecificOutput"]["decision"]
        assert decision["behavior"] == "allow"
        assert decision["updatedPermissions"] == [SUGGESTED]


WIDER = {**SUGGESTED, "rules": [{"toolName": "Bash", "ruleContent": "rm -rf *"}]}


@pytest.mark.parametrize(
    ("behavior", "updated", "payload_suggestions"),
    [
        ("allow", [WIDER], None),  # the rule was changed
        ("allow", [{**SUGGESTED, "destination": "userSettings"}], None),
        ("allow", [SUGGESTED, SUGGESTED], None),  # two entries
        ("allow", [], None),
        ("allow", "all", None),
        ("deny", [SUGGESTED], None),  # updates only go with allow
        ("allow", [SUGGESTED], "null"),  # Claude Code suggested nothing
        ("allow", [SUGGESTED], "absent"),
    ],
)
def test_a_rule_that_claude_code_did_not_suggest_to_this_hook_prints_nothing(
    behavior: str, updated: object, payload_suggestions: str | None
) -> None:
    payload = json.loads(_payload("permission_request_bash"))
    if payload_suggestions == "null":
        payload["permission_suggestions"] = None
    elif payload_suggestions == "absent":
        del payload["permission_suggestions"]
    with short_dir() as base:
        path = _rogue_server(base, _reply_with(behavior, updated))
        result = _hook("PermissionRequest", json.dumps(payload).encode(), path)
        assert (result.code, result.out) == (0, "")


def test_a_suggested_mode_that_is_not_offerable_prints_nothing() -> None:
    bypass = {"type": "setMode", "mode": "bypassPermissions", "destination": "session"}
    payload = json.loads(_payload("permission_request_bash"))
    payload["permission_suggestions"] = [bypass]
    with short_dir() as base:
        path = _rogue_server(base, _reply_with("allow", [bypass]))
        result = _hook("PermissionRequest", json.dumps(payload).encode(), path)
        assert (result.code, result.out) == (0, "")


def _send_raw(path: Path, data: bytes, *, read: bool = False) -> bytes:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(5)
        s.connect(str(path))
        s.sendall(data)
        if not read:
            return b""
        return s.recv(65536)


def test_a_client_that_vanishes_while_waiting_releases_its_request() -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    with short_dir() as base, _daemon(base, tracer=provider.get_tracer("t")) as d:
        line = json.dumps({"v": 1, "event": json.loads(_event_json())}).encode() + b"\n"
        _send_raw(d.socket_path, line)  # connection closes right after sending
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and "daemon.time_to_decision" not in _spans(exporter):
            time.sleep(0.01)
        released = _spans(exporter)["daemon.time_to_decision"]
        assert released == [{"agent_desk.outcome": "pass", "agent_desk.released_by": "terminal"}]
        assert d.pending_ids() == []


def _event_json() -> str:
    return (FIXTURES / "permission_request_bash.event.json").read_text()


def test_off_contract_lines_are_dropped_and_the_daemon_keeps_serving() -> None:
    with short_dir() as base, _daemon(base) as d:
        for junk in (b"garbage\n", b'{"v":9}\n', b'{"v":1,"event":{"kind":"nope"}}\n', b"\n"):
            _send_raw(d.socket_path, junk)
        assert d.pending_ids() == []
        future = _start("PermissionRequest", "permission_request_bash", d)
        (pending_id,) = d.wait_for_pending(1)
        assert d.decide(pending_id, Decision(d.request_key_of(pending_id), "deny", "console"))
        assert future.result(5).out != ""


def _wait_for_spans(exporter: InMemorySpanExporter, name: str, count: int) -> None:
    deadline = time.monotonic() + 5
    while len(_spans(exporter).get(name, [])) < count:
        assert time.monotonic() < deadline, f"fewer than {count} {name} spans"
        time.sleep(0.01)


def test_a_liveness_probe_leaves_no_warning_and_no_span(
    caplog: pytest.LogCaptureFixture,
) -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    with short_dir() as base, _daemon(base, tracer=provider.get_tracer("t")) as d:
        for _ in range(5):
            assert is_running(d.socket_path)
        # Connections are taken in order, so this event's span comes after the probes are done.
        _hook("SessionStart", _payload("session_start"), d.socket_path)
        _wait_for_spans(exporter, "daemon.hook_round_trip", 1)
    assert _spans(exporter)["daemon.hook_round_trip"] == [
        {"agent_desk.event_kind": "session_started"}
    ]
    assert [r for r in caplog.records if r.levelname not in ("DEBUG", "INFO")] == []


@pytest.mark.parametrize("junk", [b"garbage\n", b"\n", b'{"v":1,"event"', b'{"v":9}\n'])
def test_an_off_contract_line_still_warns_and_records_its_span(
    junk: bytes, caplog: pytest.LogCaptureFixture
) -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    with short_dir() as base, _daemon(base, tracer=provider.get_tracer("t")) as d:
        _send_raw(d.socket_path, junk)
        _wait_for_spans(exporter, "daemon.hook_round_trip", 1)
    assert _spans(exporter)["daemon.hook_round_trip"] == [{}]
    assert caplog.text.count("request off-contract; dropped") == 1


def test_a_connection_from_another_user_is_dropped_without_touching_the_broker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(server, "peer_uid", lambda _sock: os.getuid() + 1)
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    with short_dir() as base, _daemon(base, tracer=provider.get_tracer("t")) as d:
        line = json.dumps({"v": 1, "event": json.loads(_event_json())}).encode() + b"\n"
        _send_raw(d.socket_path, line)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and "daemon.hook_round_trip" not in _spans(exporter):
            time.sleep(0.01)
        spans = _spans(exporter)
        # the handler ran and ended at the peer check: no event was read, nothing was submitted
        assert spans["daemon.hook_round_trip"] == [{}]
        assert "daemon.time_to_decision" not in spans
        assert d.pending_ids() == []


def _spans(exporter: InMemorySpanExporter) -> dict[str, list[dict[str, object]]]:
    found: dict[str, list[dict[str, object]]] = {}
    for span in exporter.get_finished_spans():
        found.setdefault(span.name, []).append(dict(span.attributes or {}))
    return found


def test_spans_cover_the_round_trip_and_time_to_decision_without_leaking_content() -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    with short_dir() as base, _daemon(base, tracer=provider.get_tracer("t")) as d:
        future = _start("PermissionRequest", "permission_request_bash", d)
        (pending_id,) = d.wait_for_pending(1)
        d.decide(pending_id, Decision(d.request_key_of(pending_id), "allow", "console"))
        future.result(5)
        _hook("SessionStart", _payload("session_start"), d.socket_path)
        time.sleep(0.2)
    spans = _spans(exporter)
    assert {"agent_desk.outcome": "allow", "agent_desk.released_by": "console"} in spans[
        "daemon.time_to_decision"
    ]
    kinds = {str(a.get("agent_desk.event_kind")) for a in spans["daemon.hook_round_trip"]}
    assert {"permission_requested", "session_started"} <= kinds
    everything = json.dumps([a for group in spans.values() for a in group])
    assert "rm -rf" not in everything
    assert "billing-api" not in everything
    assert "abc123" not in everything


def test_the_decision_is_logged_without_the_raw_command() -> None:
    with short_dir() as base, _daemon(base) as d:
        future = _start("PermissionRequest", "permission_request_bash", d)
        (pending_id,) = d.wait_for_pending(1)
        key = d.request_key_of(pending_id)
        assert d.decide(pending_id, Decision(key, "allow", "console"))
        future.result(5)
        (path,) = list(d.data_dir.glob("decisions-*.jsonl"))
        (line,) = path.read_text().splitlines()
        record = json.loads(line)
        assert (record["decision"], record["by"], record["reason"]) == (
            "allow",
            "console",
            "decided",
        )
        assert record["tool_name"] == "Bash"
        assert record["session_id"] == "abc123"
        assert "rm -rf" not in line and "node_modules" not in line
        assert oct(path.stat().st_mode & 0o777) == "0o600"
