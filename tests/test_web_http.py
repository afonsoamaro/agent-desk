import asyncio
import random
import re

import pytest

from agent_desk.displays.virtual.http import (
    BODY_LIMIT,
    HEAD_LIMIT,
    HEADER_COUNT_LIMIT,
    LINE_LIMIT,
    METHODS,
    SECURITY_HEADERS,
    HttpError,
    Request,
    error_response,
    read_request,
    response,
    sse_event,
    sse_head,
    sse_ping,
    sse_retry,
)

HOST = b"Host: 127.0.0.1:4230\r\n"
BODY = b'{"input":"key1"}'
GET = b"GET / HTTP/1.1\r\n" + HOST + b"\r\n"


def _post(*, headers: bytes = b"", body: bytes = BODY, length: bytes | None = None) -> bytes:
    declared = str(len(body)).encode() if length is None else length
    return (
        b"POST /action HTTP/1.1\r\n"
        + HOST
        + b"Origin: http://127.0.0.1:4230\r\nContent-Type: application/json\r\n"
        + b"Content-Length: "
        + declared
        + b"\r\n"
        + headers
        + b"\r\n"
        + body
    )


POST = _post()


def _read(
    raw: bytes,
    *,
    eof: bool = True,
    head_timeout: float = 5.0,
    body_timeout: float = 5.0,
    limit: int = HEAD_LIMIT,
) -> Request | None:
    async def go() -> Request | None:
        reader = asyncio.StreamReader(limit=limit)
        reader.feed_data(raw)
        if eof:
            reader.feed_eof()
        return await read_request(reader, head_timeout=head_timeout, body_timeout=body_timeout)

    return asyncio.run(go())


def _refused(
    raw: bytes,
    *,
    eof: bool = True,
    head_timeout: float = 5.0,
    body_timeout: float = 5.0,
    limit: int = HEAD_LIMIT,
) -> HttpError:
    with pytest.raises(HttpError) as caught:
        _read(raw, eof=eof, head_timeout=head_timeout, body_timeout=body_timeout, limit=limit)
    return caught.value


# --- what is accepted ----------------------------------------------------------------------


def test_a_plain_get_and_a_plain_post_are_read() -> None:
    get = _read(GET)
    assert get is not None and (get.method, get.path, get.query, get.body) == ("GET", "/", "", b"")
    assert get.headers == {"host": "127.0.0.1:4230"}
    post = _read(POST)
    assert post is not None and (post.method, post.path, post.body) == ("POST", "/action", BODY)
    assert post.headers["content-type"] == "application/json"


def test_header_names_are_lower_cased_and_values_trimmed() -> None:
    request = _read(b"GET / HTTP/1.1\r\nHOST:   127.0.0.1:4230  \r\nAccept: */*\r\n\r\n")
    assert request is not None and request.headers == {"host": "127.0.0.1:4230", "accept": "*/*"}


def test_a_short_query_on_a_plain_path_is_kept_for_the_router() -> None:
    request = _read(b"GET /frame.png?seq=12 HTTP/1.1\r\n" + HOST + b"\r\n")
    assert request is not None and (request.path, request.query) == ("/frame.png", "seq=12")


def test_a_content_length_with_leading_zeros_and_padding_is_valid() -> None:
    request = _read(_post(length=b"0016 "))
    assert request is not None and request.body == BODY


def test_a_tab_inside_a_header_value_is_allowed() -> None:
    request = _read(b"GET / HTTP/1.1\r\n" + HOST + b"X-Note: a\tb\r\n\r\n")
    assert request is not None and request.headers["x-note"] == "a\tb"


# --- what is refused, with the status it earns ---------------------------------------------

LONG_LINE = b"GET /" + b"a" * LINE_LIMIT + b" HTTP/1.1\r\n" + HOST + b"\r\n"
MANY = b"".join(b"X-%d: a\r\n" % n for n in range(HEADER_COUNT_LIMIT + 1))

REFUSED = [
    pytest.param(LONG_LINE, 414, id="request-line-too-long"),
    pytest.param(
        b"GET / HTTP/1.1\r\n" + b"X-A: " + b"a" * HEAD_LIMIT + b"\r\n\r\n", 431, id="head-too-large"
    ),
    pytest.param(b"GET / HTTP/1.1\r\n" + HOST + MANY + b"\r\n", 431, id="too-many-headers"),
    pytest.param(_post(body=b"x" * (BODY_LIMIT + 1)), 413, id="body-too-large"),
    pytest.param(
        b"GET / HTTP/1.1\r\nHost: 127.0.0.1:4230\nOrigin: http://evil\r\n\r\n",
        400,
        id="bare-lf-header",
    ),
    pytest.param(
        b"GET / HTTP/1.1\r\nHost: 127.0.0.1:4230\rOrigin: http://evil\r\n\r\n", 400, id="bare-cr"
    ),
    pytest.param(
        b"GET / HTTP/1.1\r\nHost: 127.0.0.1:4230\x00.evil\r\n\r\n", 400, id="nul-in-value"
    ),
    pytest.param(b"GET / HTTP/1.1\r\nHo\x01st: 127.0.0.1:4230\r\n\r\n", 400, id="control-in-name"),
    pytest.param(b"GET / HTTP/1.1\r\nHost: 127.0.0.1:4230\x7f\r\n\r\n", 400, id="del-byte"),
    pytest.param(b"GET / HTTP/1.1\r\n" + HOST + b" folded\r\n\r\n", 400, id="fold-space"),
    pytest.param(b"GET / HTTP/1.1\r\n" + HOST + b"\tfolded\r\n\r\n", 400, id="fold-tab"),
    pytest.param(
        b"GET / HTTP/1.1\r\nHost: 127.0.0.1:4230\r\n   evil\r\n\r\n", 400, id="fold-after-host"
    ),
    pytest.param(
        b"GET / HTTP/1.1\r\nHost: 127.0.0.1:4230\xc3\xa9\r\n\r\n", 400, id="non-ascii-value"
    ),
    pytest.param(
        b"GET / HTTP/1.1\r\nH\xc3\xb6st: 127.0.0.1:4230\r\n\r\n", 400, id="non-ascii-name"
    ),
    pytest.param(b"GET / HTTP/1.1\r\nBad Name: x\r\n\r\n", 400, id="space-in-name"),
    pytest.param(b"GET / HTTP/1.1\r\nno colon here\r\n\r\n", 400, id="no-colon"),
    pytest.param(b"GET / HTTP/1.1\r\n: empty-name\r\n\r\n", 400, id="empty-name"),
    pytest.param(
        b"GET / HTTP/1.1\r\n" + HOST + b"Host: evil.example\r\n\r\n", 400, id="duplicate-host"
    ),
    pytest.param(
        b"GET / HTTP/1.1\r\n" + HOST + b"host: evil.example\r\n\r\n", 400, id="duplicate-host-case"
    ),
    pytest.param(_post(headers=b"Origin: http://evil.example\r\n"), 400, id="duplicate-origin"),
    pytest.param(_post(headers=b"Content-Length: 1\r\n"), 400, id="two-content-length"),
    pytest.param(_post(length=b"abc"), 400, id="length-not-a-number"),
    pytest.param(_post(length=b"-1"), 400, id="length-negative"),
    pytest.param(_post(length=b"1e2"), 400, id="length-exponent"),
    pytest.param(_post(length=b"+5"), 400, id="length-plus"),
    pytest.param(_post(length=b"1 6"), 400, id="length-inner-space"),
    pytest.param(_post(headers=b"Transfer-Encoding: chunked\r\n"), 400, id="chunked"),
    pytest.param(b"POST /action HTTP/1.1\r\n" + HOST + b"\r\n", 411, id="post-without-length"),
    pytest.param(
        b"GET / HTTP/1.1\r\n" + HOST + b"Content-Length: 4\r\n\r\nabcd", 400, id="body-on-get"
    ),
    pytest.param(_post(headers=b"Expect: 100-continue\r\n"), 400, id="expect"),
    pytest.param(
        b"GET http://evil.example/ HTTP/1.1\r\n" + HOST + b"\r\n", 400, id="absolute-form"
    ),
    pytest.param(b"GET //x HTTP/1.1\r\n" + HOST + b"\r\n", 400, id="double-slash"),
    pytest.param(b"GET /../x HTTP/1.1\r\n" + HOST + b"\r\n", 400, id="dot-dot"),
    pytest.param(b"GET /a/./b HTTP/1.1\r\n" + HOST + b"\r\n", 400, id="dot-segment"),
    pytest.param(b"GET /%2e%2e/x HTTP/1.1\r\n" + HOST + b"\r\n", 400, id="percent-escape"),
    pytest.param(b"GET /a\x00b HTTP/1.1\r\n" + HOST + b"\r\n", 400, id="nul-in-target"),
    pytest.param(b"GET /a%20b HTTP/1.1\r\n" + HOST + b"\r\n", 400, id="percent-space"),
    pytest.param(b"GET /?" + b"a" * 65 + b" HTTP/1.1\r\n" + HOST + b"\r\n", 400, id="long-query"),
    pytest.param(b"GET /x?<script> HTTP/1.1\r\n" + HOST + b"\r\n", 400, id="markup-in-query"),
    pytest.param(b"GET /a b HTTP/1.1\r\n" + HOST + b"\r\n", 400, id="space-in-target"),
    pytest.param(b"GET / HTTP/1.0\r\n" + HOST + b"\r\n", 400, id="http-1-0"),
    pytest.param(b"GET / HTTP/2.0\r\n" + HOST + b"\r\n", 400, id="http-2"),
    pytest.param(b"GET / HTTP/1.1 \r\n" + HOST + b"\r\n", 400, id="trailing-space-request-line"),
    pytest.param(b"get / HTTP/1.1\r\n" + HOST + b"\r\n", 400, id="lower-case-method"),
    pytest.param(b"\r\nGET / HTTP/1.1\r\n" + HOST + b"\r\n", 400, id="leading-blank-line"),
    pytest.param(b"GET  / HTTP/1.1\r\n" + HOST + b"\r\n", 400, id="two-spaces"),
]


@pytest.mark.parametrize(("raw", "status"), REFUSED)
def test_a_hostile_request_is_refused_with_its_status(raw: bytes, status: int) -> None:
    error = _refused(raw)
    assert error.status == status, error.reason


REASONS = [
    pytest.param(
        b"GET / HTTP/1.1\r\nHost: 127.0.0.1:4230\nOrigin: http://evil\r\n\r\n",
        "bare_line_ending",
        id="bare-lf",
    ),
    pytest.param(
        b"GET / HTTP/1.1\r\nHost: 127.0.0.1:4230\rOrigin: http://evil\r\n\r\n",
        "bare_line_ending",
        id="bare-cr",
    ),
    pytest.param(b"GET / HTTP/1.1\r\nHost: 127.0.0.1:4230\x00.evil\r\n\r\n", "bad_byte", id="nul"),
    pytest.param(b"GET / HTTP/1.1\r\nHost: 127.0.0.1:4230\x7f\r\n\r\n", "bad_byte", id="del"),
    pytest.param(
        b"GET / HTTP/1.1\r\nHost: 127.0.0.1:4230\xc3\xa9\r\n\r\n", "bad_byte", id="non-ascii"
    ),
    pytest.param(
        b"GET / HTTP/1.1\r\n" + HOST + b" folded\r\n\r\n", "folded_header", id="fold-space"
    ),
    pytest.param(
        b"GET / HTTP/1.1\r\n" + HOST + b"\tfolded\r\n\r\n", "folded_header", id="fold-tab"
    ),
    pytest.param(b"GET / HTTP/1.1\r\nBad Name: x\r\n\r\n", "bad_header", id="bad-name"),
    pytest.param(
        b"GET / HTTP/1.1\r\n" + HOST + b"Host: evil.example\r\n\r\n", "duplicate_header", id="dup"
    ),
    pytest.param(
        _post(headers=b"Transfer-Encoding: chunked\r\n"), "unsupported_header", id="chunked"
    ),
    pytest.param(_post(headers=b"Expect: 100-continue\r\n"), "unsupported_header", id="expect"),
    pytest.param(
        b"GET http://evil.example/ HTTP/1.1\r\n" + HOST + b"\r\n", "bad_target", id="absolute"
    ),
    pytest.param(b"GET /../x HTTP/1.1\r\n" + HOST + b"\r\n", "bad_target", id="dotdot"),
    pytest.param(b"GET / HTTP/1.0\r\n" + HOST + b"\r\n", "bad_version", id="http10"),
    pytest.param(b"get / HTTP/1.1\r\n" + HOST + b"\r\n", "bad_request_line", id="lowercase"),
    pytest.param(_post(length=b"abc"), "bad_length", id="length"),
    pytest.param(
        b"GET / HTTP/1.1\r\n" + HOST + b"Content-Length: 4\r\n\r\nabcd",
        "body_on_get",
        id="body-on-get",
    ),
    pytest.param(b"POST /action HTTP/1.1\r\n" + HOST + b"\r\n", "length_required", id="no-length"),
]


@pytest.mark.parametrize(("raw", "reason"), REASONS)
def test_each_refusal_names_the_layer_that_caught_it(raw: bytes, reason: str) -> None:
    """Several layers overlap on purpose (a bare newline is also a control byte); checking the
    reason keeps every layer individually tested, so none can be dropped unnoticed."""
    assert _refused(raw).reason == reason


@pytest.mark.parametrize(
    "method", ["PUT", "DELETE", "OPTIONS", "HEAD", "CONNECT", "PATCH", "TRACE"]
)
def test_another_method_is_405_and_says_which_are_allowed(method: str) -> None:
    error = _refused(f"{method} / HTTP/1.1\r\n".encode() + HOST + b"\r\n")
    assert error.status == 405 and error.allow == "GET, POST"
    assert b"Allow: GET, POST" in error_response(error)


def test_the_reason_never_holds_what_the_client_sent() -> None:
    sent = b"EVIL-MARKER-123"
    for raw in (
        b"GET /" + sent + b"%00 HTTP/1.1\r\n" + HOST + b"\r\n",
        b"GET / HTTP/1.1\r\nX-" + sent + b" Bad: a\r\n\r\n",
        b"GET / HTTP/1.1\r\n" + HOST + b"Host: " + sent + b"\r\n\r\n",
    ):
        error = _refused(raw)
        assert sent.decode() not in error.reason and sent not in error_response(error)


# --- a peer that stops, stalls or goes away ------------------------------------------------


def test_a_head_ended_with_bare_newlines_never_becomes_a_request() -> None:
    lf_only = b"GET / HTTP/1.1\nHost: 127.0.0.1:4230\n\n"
    assert _read(lf_only) is None  # no CRLF CRLF: nothing is ever parsed
    assert _refused(lf_only, eof=False, head_timeout=0.05).reason == "head_timeout"


def test_an_empty_stream_and_a_half_head_are_dropped_without_a_reply() -> None:
    assert _read(b"") is None
    assert _read(b"GET / HTTP/1.1\r\nHost: 127.0.0.1") is None


def test_a_slow_reader_times_out() -> None:
    error = _refused(b"GET / HTTP/1.1\r\nHost: 127", eof=False, head_timeout=0.05)
    assert (error.status, error.reason) == (408, "head_timeout")


def test_a_body_that_never_arrives_times_out_and_a_short_one_is_refused() -> None:
    declared = _post(body=b"abc", length=b"10")
    assert _refused(declared, eof=False, body_timeout=0.05).reason == "body_timeout"
    assert _refused(declared).reason == "short_body"


def test_the_head_limit_holds_even_if_the_stream_would_buffer_more() -> None:
    """The stream limit and the parser's own check overlap on purpose; this tests the parser's."""
    big = b"GET / HTTP/1.1\r\n" + HOST + b"X-A: " + b"a" * HEAD_LIMIT + b"\r\n\r\n"
    error = _refused(big, limit=1 << 20)
    assert (error.status, error.reason) == (431, "head_too_large")


def test_a_head_that_never_ends_is_cut_off_at_the_limit() -> None:
    error = _refused(b"G" * (HEAD_LIMIT + 100), eof=False)
    assert error.status == 431


# --- the property that matters: whatever is accepted is canonical --------------------------

NASTY = [0x00, 0x09, 0x0A, 0x0D, 0x20, 0x7F, 0x80, 0xFF, ord(":"), ord("%"), ord("/"), ord(".")]


def _mutate(rng: random.Random, raw: bytes) -> bytes:
    data = bytearray(raw)
    kind = rng.randrange(9)
    if kind == 0 and data:
        data[rng.randrange(len(data))] = rng.randrange(256)
    elif kind == 1:
        data.insert(rng.randrange(len(data) + 1), rng.choice(NASTY))
    elif kind == 2 and data:
        start = rng.randrange(len(data))
        del data[start : start + rng.randrange(1, 12)]
    elif kind == 3:
        lines = bytes(data).split(b"\r\n")
        lines.insert(rng.randrange(len(lines) + 1), rng.choice(lines))
        return b"\r\n".join(lines)
    elif kind == 4:
        return bytes(data).replace(b"\r\n", b"\n")
    elif kind == 5 and data:
        return bytes(data[: rng.randrange(len(data))])
    elif kind == 6:
        return bytes(data).replace(
            b"\r\n\r\n", b"\r\nX-Pad: " + b"a" * rng.randrange(20) + b"\r\n" * 2, 1
        )
    elif kind == 7:
        lines = bytes(data).split(b"\r\n")
        if len(lines) > 2:
            i, j = rng.randrange(len(lines)), rng.randrange(len(lines))
            lines[i], lines[j] = lines[j], lines[i]
        return b"\r\n".join(lines)
    elif kind == 8:
        data.extend(bytes(rng.randrange(256) for _ in range(rng.randrange(1, 8))))
    return bytes(data)


def _canonical(request: Request) -> None:
    assert request.method in METHODS
    assert re.fullmatch(r"/[A-Za-z0-9._~/\-]*", request.path)
    assert "//" not in request.path and ".." not in request.path.split("/")
    assert re.fullmatch(r"[A-Za-z0-9=&._~\-]{0,64}", request.query)
    assert len(request.body) <= BODY_LIMIT
    if request.method == "GET":
        assert request.body == b""
    for name, value in request.headers.items():
        assert name == name.lower() and re.fullmatch(r"[!#$%&'*+.^_`|~0-9a-z\-]+", name)
        assert all(c == "\t" or " " <= c <= "~" for c in value), (name, value)
    assert "transfer-encoding" not in request.headers and "expect" not in request.headers


def test_whatever_the_parser_accepts_is_canonical_and_nothing_else_escapes() -> None:
    rng = random.Random(20261101)
    seeds = [
        GET,
        POST,
        _post(headers=b"X-Agent-Desk-Token: abcdef\r\n"),
        b"GET /frame.png?seq=3 HTTP/1.1\r\n" + HOST + b"\r\n",
    ]
    outcomes = {"accepted": 0, "refused": 0, "dropped": 0}

    async def run() -> None:
        for _ in range(2000):
            raw = rng.choice(seeds)
            for _ in range(rng.randrange(1, 4)):
                raw = _mutate(rng, raw)
            reader = asyncio.StreamReader(limit=HEAD_LIMIT)
            reader.feed_data(raw)
            reader.feed_eof()
            try:
                request = await asyncio.wait_for(read_request(reader), 2)
            except HttpError:
                outcomes["refused"] += 1
            else:
                if request is None:
                    outcomes["dropped"] += 1
                else:
                    outcomes["accepted"] += 1
                    _canonical(request)

    asyncio.run(run())
    assert all(count > 50 for count in outcomes.values()), outcomes  # the fuzz is not trivial


# --- the replies ---------------------------------------------------------------------------


def test_every_reply_has_the_security_headers_and_closes() -> None:
    raw = response(200, b"hello")
    head, _, body = raw.partition(b"\r\n\r\n")
    assert body == b"hello" and head.startswith(b"HTTP/1.1 200 OK\r\n")
    for name, value in SECURITY_HEADERS.items():
        assert f"{name}: {value}".encode() in head
    assert b"Content-Length: 5" in head and b"Connection: close" in head
    assert b"Cache-Control: no-store" in head


def test_a_static_reply_may_be_cached_and_a_204_has_no_body() -> None:
    assert b"no-store" not in response(200, b"x", cache=True)
    raw = response(204)
    assert raw.endswith(b"\r\n\r\n")
    assert b"\r\nContent-Length:" not in raw and b"\r\nContent-Type:" not in raw


def test_no_reply_has_a_cors_header_or_a_cookie() -> None:
    for status in (200, 204, 400, 403, 404, 405, 413, 431, 503):
        lowered = response(status, b"x").lower()
        assert b"access-control" not in lowered and b"set-cookie" not in lowered
    assert b"access-control" not in sse_head().lower()


def test_a_header_value_cannot_carry_a_line_break() -> None:
    with pytest.raises(ValueError):
        response(200, headers={"X-A": "a\r\nSet-Cookie: x=1"})
    with pytest.raises(ValueError):
        response(200, headers={"X-A\r\nB": "a"})


def test_the_event_stream_helpers_write_well_formed_events() -> None:
    assert sse_retry(1000) == b"retry: 1000\n\n"
    assert sse_ping() == b": ping\n\n"
    assert sse_event("state", '{"seq":1}') == b'event: state\ndata: {"seq":1}\n\n'
    assert sse_event("state", "a\nb") == b"event: state\ndata: a\ndata: b\n\n"
    with pytest.raises(ValueError):
        sse_event("bad name\n", "x")
    head = sse_head()
    assert b"Content-Type: text/event-stream" in head and b"Content-Length" not in head
