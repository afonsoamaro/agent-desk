import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import cast
from unittest.mock import patch

import pytest

from agent_desk.displays.virtual.http import Request
from agent_desk.displays.virtual.security import (
    Rejection,
    check_action,
    check_common,
    host_of,
    new_token,
    origin_of,
)
from agent_desk.displays.virtual.server import VirtualDisplayServer
from tests.web_helpers import FakeConsole as Sink
from tests.web_helpers import make_server

TOKEN = "T" * 43
BODY = b'{"input":"key1"}'
MARKER = "EVIL-MARKER-7421"


def _build(
    port: int,
    overrides: Mapping[str, str | None] | None = None,
    *,
    method: str = "POST",
    path: str = "/action",
    body: bytes = BODY,
) -> bytes:
    """A request as raw bytes. An override replaces a default header value; `None` leaves it
    out; `{port}` and `{port1}` in a value are filled in."""
    values: dict[str, str | None] = {
        "host": "127.0.0.1:{port}",
        "origin": "http://127.0.0.1:{port}",
        "token": TOKEN,
        "ctype": "application/json",
        "fetch_site": None,
    }
    values.update(overrides or {})
    names = {
        "host": "Host",
        "origin": "Origin",
        "token": "X-Agent-Desk-Token",
        "ctype": "Content-Type",
        "fetch_site": "Sec-Fetch-Site",
    }
    lines = [f"{method} {path} HTTP/1.1"]
    for key, name in names.items():
        value = values[key]
        if value is not None:
            lines.append(f"{name}: {value.format(port=port, port1=port + 1)}")
    if method == "POST":
        lines.append(f"Content-Length: {len(body)}")
    raw = "\r\n".join(lines).encode() + b"\r\n\r\n"
    return raw + (body if method == "POST" else b"")


async def _exchange(port: int, raw: bytes) -> tuple[int, dict[str, str], bytes]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(raw)
    await writer.drain()
    data = await asyncio.wait_for(reader.read(), 5)
    writer.close()
    if not data:
        return 0, {}, b""
    head, _, body = data.partition(b"\r\n\r\n")
    lines = head.decode().split("\r\n")
    headers = {}
    for line in lines[1:]:
        name, _, value = line.partition(": ")
        headers[name.lower()] = value
    return int(lines[0].split()[1]), headers, body


def _serving(scenario: Callable[[VirtualDisplayServer, Sink], Awaitable[None]]) -> None:
    async def run() -> None:
        server, sink, _, _ = make_server(token=TOKEN)
        await server.start()
        try:
            await scenario(server, sink)
        finally:
            await server.stop()

    asyncio.run(run())


# --- the one request that is accepted ------------------------------------------------------


def test_a_valid_action_is_accepted_and_reaches_the_sink() -> None:
    async def scenario(server: VirtualDisplayServer, sink: Sink) -> None:
        status, headers, body = await _exchange(server.port, _build(server.port))
        assert (status, body) == (204, b"")
        assert [e.input for e in sink.events] == ["key1"]
        assert "access-control-allow-origin" not in headers

    _serving(scenario)


@pytest.mark.parametrize("site", ["same-origin", "none"])
def test_a_same_origin_fetch_site_is_accepted(site: str) -> None:
    async def scenario(server: VirtualDisplayServer, sink: Sink) -> None:
        status, _, _ = await _exchange(server.port, _build(server.port, {"fetch_site": site}))
        assert status == 204 and len(sink.events) == 1

    _serving(scenario)


@pytest.mark.parametrize("name", ["key1", "key2", "key3", "knob_press", "knob_cw", "knob_ccw"])
def test_each_of_the_six_inputs_can_be_sent(name: str) -> None:
    async def scenario(server: VirtualDisplayServer, sink: Sink) -> None:
        body = b'{"input":"' + name.encode() + b'"}'
        status, _, _ = await _exchange(server.port, _build(server.port, body=body))
        assert status == 204 and [e.input for e in sink.events] == [name]

    _serving(scenario)


# --- what is refused with a 403, and why ----------------------------------------------------

CASES = [
    # the token
    pytest.param({"token": None}, Rejection.NO_TOKEN, id="no-token"),
    pytest.param({"token": ""}, Rejection.NO_TOKEN, id="empty-token"),
    pytest.param({"token": "W" * 43}, Rejection.BAD_TOKEN, id="wrong-token"),
    pytest.param({"token": TOKEN[:-1]}, Rejection.BAD_TOKEN, id="token-one-short"),
    pytest.param({"token": TOKEN + "x"}, Rejection.BAD_TOKEN, id="token-one-long"),
    pytest.param({"token": TOKEN.lower()}, Rejection.BAD_TOKEN, id="token-lower-cased"),
    pytest.param({"token": "T" * 21 + " " + "T" * 21}, Rejection.BAD_TOKEN, id="token-inner-space"),
    pytest.param({"token": "T" * 5000}, Rejection.BAD_TOKEN, id="token-5000-chars"),
    # the Host
    pytest.param({"host": "localhost:{port}"}, Rejection.BAD_HOST, id="host-localhost"),
    pytest.param({"host": "127.0.0.1"}, Rejection.BAD_HOST, id="host-no-port"),
    pytest.param({"host": "127.0.0.1:{port1}"}, Rejection.BAD_HOST, id="host-other-port"),
    pytest.param({"host": "127.0.0.1:0{port}"}, Rejection.BAD_HOST, id="host-leading-zero"),
    pytest.param({"host": "[::1]:{port}"}, Rejection.BAD_HOST, id="host-ipv6"),
    pytest.param({"host": "evil.example"}, Rejection.BAD_HOST, id="host-evil"),
    pytest.param({"host": "evil.example:{port}"}, Rejection.BAD_HOST, id="host-evil-with-port"),
    pytest.param({"host": "127.0.0.1:{port}.evil.example"}, Rejection.BAD_HOST, id="host-suffix"),
    pytest.param({"host": "127.0.0.2:{port}"}, Rejection.BAD_HOST, id="host-other-loopback"),
    pytest.param({"host": None}, Rejection.BAD_HOST, id="host-missing"),
    # the Origin
    pytest.param({"origin": "http://evil.example"}, Rejection.BAD_ORIGIN, id="origin-evil"),
    pytest.param({"origin": "null"}, Rejection.BAD_ORIGIN, id="origin-null"),
    pytest.param(
        {"origin": "http://localhost:{port}"}, Rejection.BAD_ORIGIN, id="origin-localhost"
    ),
    pytest.param(
        {"origin": "http://127.0.0.1:{port}.evil.example"}, Rejection.BAD_ORIGIN, id="origin-suffix"
    ),
    pytest.param({"origin": "https://127.0.0.1:{port}"}, Rejection.BAD_ORIGIN, id="origin-https"),
    pytest.param({"origin": "http://127.0.0.1"}, Rejection.BAD_ORIGIN, id="origin-no-port"),
    pytest.param(
        {"origin": "http://127.0.0.1:{port}/"}, Rejection.BAD_ORIGIN, id="origin-trailing-slash"
    ),
    pytest.param(
        {"origin": "http://127.0.0.1:{port1}"}, Rejection.BAD_ORIGIN, id="origin-other-port"
    ),
    pytest.param({"origin": None}, Rejection.NO_ORIGIN, id="origin-missing"),
    # the fetch metadata a browser adds
    pytest.param({"fetch_site": "cross-site"}, Rejection.CROSS_SITE, id="fetch-cross-site"),
    pytest.param({"fetch_site": "same-site"}, Rejection.CROSS_SITE, id="fetch-same-site"),
    pytest.param({"fetch_site": ""}, Rejection.CROSS_SITE, id="fetch-empty"),
]


@pytest.mark.parametrize(("override", "reason"), CASES)
def test_a_hostile_action_is_a_403_and_decides_nothing(
    override: dict[str, str | None], reason: Rejection, caplog: pytest.LogCaptureFixture
) -> None:
    async def scenario(server: VirtualDisplayServer, sink: Sink) -> None:
        status, headers, body = await _exchange(server.port, _build(server.port, override))
        assert status == 403 and body == b"Forbidden"
        assert sink.events == []  # a rejected request never reaches the host
        assert "access-control-allow-origin" not in headers and "set-cookie" not in headers

    with caplog.at_level(logging.WARNING, logger="agent_desk.web"):
        _serving(scenario)
    assert [r.getMessage() for r in caplog.records] == [f"rejected request: {reason.value}"]


def test_the_checks_run_in_a_fixed_order() -> None:
    """A wrong Host wins over a wrong Origin, which wins over a missing token."""

    async def scenario(server: VirtualDisplayServer, sink: Sink) -> None:
        for override in (
            {"host": "evil.example", "origin": "http://evil.example", "token": None},
            {"origin": "http://evil.example", "token": None},
            {"origin": None, "token": None},
        ):
            status, _, _ = await _exchange(server.port, _build(server.port, override))
            assert status == 403
        assert sink.events == []

    with patch("agent_desk.displays.virtual.server._log") as log:
        _serving(scenario)
    reasons = [call.args[1] for call in log.warning.call_args_list]
    assert reasons == ["bad_host", "bad_origin", "no_origin"]


@pytest.mark.parametrize(
    "path", ["/", "/events", "/frame.png", "/page.css", "/page.js", "/favicon.ico", "/nope"]
)
def test_a_foreign_host_is_a_403_on_every_path_even_one_that_does_not_exist(path: str) -> None:
    async def scenario(server: VirtualDisplayServer, sink: Sink) -> None:
        for host in ("evil.example", "localhost:{port}", None):
            raw = _build(
                server.port, {"host": host, "origin": None, "token": None}, method="GET", path=path
            )
            status, _, _ = await _exchange(server.port, raw)
            assert status == 403, (path, host)

    _serving(scenario)


def test_the_hostile_matrix_never_reaches_the_host() -> None:
    async def scenario(server: VirtualDisplayServer, sink: Sink) -> None:
        for param in CASES:
            override = cast(dict[str, str | None], param.values[0])
            await _exchange(server.port, _build(server.port, override))
        assert sink.events == []

    _serving(scenario)


def test_the_token_is_compared_in_constant_time() -> None:
    async def scenario(server: VirtualDisplayServer, sink: Sink) -> None:
        await _exchange(server.port, _build(server.port, {"token": "W" * 43}))

    with patch(
        "agent_desk.displays.virtual.security.hmac.compare_digest", return_value=False
    ) as compare:
        _serving(scenario)
    assert compare.call_count == 1


# --- what is not even an action -------------------------------------------------------------


def test_a_cors_preflight_is_refused_and_no_cors_header_is_ever_sent() -> None:
    async def scenario(server: VirtualDisplayServer, sink: Sink) -> None:
        raw = (
            f"OPTIONS /action HTTP/1.1\r\nHost: 127.0.0.1:{server.port}\r\n"
            "Origin: http://evil.example\r\nAccess-Control-Request-Method: POST\r\n"
            "Access-Control-Request-Headers: x-agent-desk-token\r\n\r\n"
        ).encode()
        status, headers, _ = await _exchange(server.port, raw)
        assert status == 405 and headers["allow"] == "GET, POST"
        assert not [h for h in headers if h.startswith("access-control")]

    _serving(scenario)


def test_a_wrong_content_type_is_a_415_but_only_for_an_authorized_caller() -> None:
    async def scenario(server: VirtualDisplayServer, sink: Sink) -> None:
        bad_type = {"ctype": "text/plain"}
        status, _, _ = await _exchange(server.port, _build(server.port, bad_type))
        assert status == 415
        status, _, _ = await _exchange(
            server.port, _build(server.port, {**bad_type, "token": None})
        )
        assert status == 403  # no hint about the body to someone without the token
        status, _, _ = await _exchange(server.port, _build(server.port, {"ctype": None}))
        assert status == 415
        assert sink.events == []

    _serving(scenario)


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"[]",
        b'"key1"',
        b"{}",
        b'{"input":"key9"}',
        b'{"input":1}',
        b'{"input":null}',
        b'{"input":"key1","extra":1}',
        b'{"inputs":"key1"}',
        b'{"input":["key1"]}',
        b"\xff\xfe",
    ],
)
def test_a_body_that_is_not_exactly_one_known_input_is_a_400(body: bytes) -> None:
    async def scenario(server: VirtualDisplayServer, sink: Sink) -> None:
        status, _, _ = await _exchange(server.port, _build(server.port, body=body))
        assert status == 400 and sink.events == []

    _serving(scenario)


def test_an_unknown_path_and_a_post_elsewhere_are_404_for_a_caller_with_the_right_host() -> None:
    async def scenario(server: VirtualDisplayServer, sink: Sink) -> None:
        for raw in (
            _build(server.port, {"origin": None, "token": None}, method="GET", path="/nope"),
            _build(server.port, path="/"),
            _build(server.port, path="/actions"),
        ):
            status, _, _ = await _exchange(server.port, raw)
            assert status == 404
        assert sink.events == []

    _serving(scenario)


def test_nothing_the_client_sent_reaches_a_log(caplog: pytest.LogCaptureFixture) -> None:
    async def scenario(server: VirtualDisplayServer, sink: Sink) -> None:
        for override in (
            {"host": MARKER},
            {"origin": f"http://{MARKER}"},
            {"token": MARKER},
            {"fetch_site": MARKER},
        ):
            await _exchange(server.port, _build(server.port, override))
        await _exchange(server.port, _build(server.port, path=f"/{MARKER}"))
        await _exchange(server.port, f"GET /{MARKER}%00 HTTP/1.1\r\n\r\n".encode())

    with caplog.at_level(logging.DEBUG):
        _serving(scenario)
    assert MARKER not in caplog.text and MARKER.lower() not in caplog.text.lower()


# --- loopback only --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bind",
    ["0.0.0.0", "::", "::1", "192.168.1.10", "10.0.0.1", "localhost", "", "8.8.8.8", "127.0.0"],
)
def test_the_server_refuses_to_bind_to_anything_but_ipv4_loopback(bind: str) -> None:
    with pytest.raises(ValueError):
        make_server(bind=bind)


@pytest.mark.parametrize("bind", ["127.0.0.1", "127.0.0.2", "127.255.255.254"])
def test_an_ipv4_loopback_address_is_accepted(bind: str) -> None:
    make_server(bind=bind)  # does not raise


def test_the_listening_socket_really_is_on_the_loopback() -> None:
    async def scenario(server: VirtualDisplayServer, sink: Sink) -> None:
        assert server._server is not None
        names = {s.getsockname()[0] for s in server._server.sockets}
        assert names == {"127.0.0.1"} and server.port > 0

    _serving(scenario)


def test_a_busy_port_raises_os_error_and_leaves_the_first_server_working() -> None:
    async def scenario(server: VirtualDisplayServer, sink: Sink) -> None:
        second, _, _, _ = make_server()
        second._requested_port = server.port
        with pytest.raises(OSError):
            await second.start()
        status, _, _ = await _exchange(server.port, _build(server.port))
        assert status == 204

    _serving(scenario)


def test_a_stopped_server_accepts_no_connection() -> None:
    async def run() -> None:
        server, _, _, _ = make_server()
        await server.start()
        port = server.port
        await server.stop()
        with pytest.raises(OSError):
            await asyncio.open_connection("127.0.0.1", port)

    asyncio.run(run())


# --- the pure checks and the token ---------------------------------------------------------


def _request(**headers: str) -> Request:
    return Request("POST", "/action", "", {k.replace("_", "-"): v for k, v in headers.items()}, b"")


def test_the_pure_checks_agree_with_the_server() -> None:
    port = 4230
    good = {"host": host_of(port), "origin": origin_of(port), "x_agent_desk_token": TOKEN}
    assert check_common(_request(**good), port) is None
    assert check_action(_request(**good), port, TOKEN) is None
    assert check_common(_request(host="x", origin=origin_of(port)), port) is Rejection.BAD_HOST
    assert check_action(_request(host=host_of(port)), port, TOKEN) is Rejection.NO_ORIGIN
    assert (
        check_action(_request(host=host_of(port), origin=origin_of(port)), port, TOKEN)
        is Rejection.NO_TOKEN
    )
    assert host_of(4230) == "127.0.0.1:4230" and origin_of(4230) == "http://127.0.0.1:4230"


def test_a_new_token_has_256_bits_and_is_never_repeated() -> None:
    tokens = {new_token() for _ in range(2000)}
    assert len(tokens) == 2000
    assert all(len(t) >= 43 and all(c.isalnum() or c in "-_" for c in t) for t in tokens)
