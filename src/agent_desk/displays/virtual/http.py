"""A strict HTTP/1.1 subset, written for the virtual display and nothing else.

This server can approve a command, so what it accepts it accepts exactly. The standard library's
header parser is lenient on purpose (it takes a duplicated `Host`, a bare newline, a NUL byte and
a folded line), and a `Host` or `Origin` check built on it can be bypassed. So the head is checked
byte by byte before it is split, and anything the standard parser would forgive is a 400.

Only `GET` and `POST`; every reply closes the connection except the event stream; no keep-alive, no
chunked body, no `Expect`, no absolute-form target, no percent escapes. The limits are named at the
top and a request over any of them is answered with the right status and dropped.
"""

import asyncio
import re
from dataclasses import dataclass

HEAD_LIMIT = 8 * 1024
LINE_LIMIT = 1024
HEADER_COUNT_LIMIT = 32
BODY_LIMIT = 256
HEAD_TIMEOUT = 5.0
BODY_TIMEOUT = 5.0
METHODS = ("GET", "POST")

# `application/json` is the only body type; the common headers below go on every reply.
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
        "font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; "
        "frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
}

REASONS = {
    200: "OK",
    204: "No Content",
    400: "Bad Request",
    403: "Forbidden",
    404: "Not Found",
    405: "Method Not Allowed",
    408: "Request Timeout",
    411: "Length Required",
    413: "Content Too Large",
    414: "URI Too Long",
    415: "Unsupported Media Type",
    431: "Request Header Fields Too Large",
    500: "Internal Server Error",
    503: "Service Unavailable",
}

_REQUEST_LINE = re.compile(rb"([A-Z]+) (\S+) (HTTP/\d\.\d)")
_TARGET = re.compile(r"(/[A-Za-z0-9._~/\-]*)(?:\?([A-Za-z0-9=&._~\-]{1,64}))?")
_HEADER = re.compile(r"([!#$%&'*+.^_`|~0-9A-Za-z\-]+):[ \t]*(.*?)[ \t]*")
_LENGTH = re.compile(r"[0-9]{1,6}")


class HttpError(Exception):
    """A request that must be refused. `reason` is a fixed code, never anything the client sent."""

    def __init__(self, status: int, reason: str, allow: str | None = None) -> None:
        super().__init__(f"{status} {reason}")
        self.status = status
        self.reason = reason
        self.allow = allow


@dataclass(frozen=True, slots=True)
class Request:
    method: str
    path: str
    query: str
    headers: dict[str, str]  # names lower-cased; a name never appears twice
    body: bytes


def _valid_text(line: bytes) -> bool:
    """Visible ASCII and tab only: no NUL, no other control byte, nothing above 0x7e."""
    return all(b == 0x09 or 0x20 <= b <= 0x7E for b in line)


def _parse_target(raw: bytes) -> tuple[str, str]:
    match = _TARGET.fullmatch(raw.decode("ascii"))
    if match is None:
        raise HttpError(400, "bad_target")
    path, query = match.group(1), match.group(2) or ""
    if "//" in path or any(part in (".", "..") for part in path.split("/")):
        raise HttpError(400, "bad_target")
    return path, query


def _parse_head(head: bytes) -> tuple[str, str, str, dict[str, str]]:
    if len(head) > HEAD_LIMIT:
        raise HttpError(431, "head_too_large")
    lines = head.split(b"\r\n")
    if any(b"\r" in line or b"\n" in line for line in lines):
        raise HttpError(400, "bare_line_ending")
    if len(lines[0]) > LINE_LIMIT:
        raise HttpError(414, "line_too_long")
    if not all(_valid_text(line) for line in lines):
        raise HttpError(400, "bad_byte")
    request_line = _REQUEST_LINE.fullmatch(lines[0])
    if request_line is None:
        raise HttpError(400, "bad_request_line")
    method = request_line.group(1).decode("ascii")
    if request_line.group(3) != b"HTTP/1.1":
        raise HttpError(400, "bad_version")
    if method not in METHODS:
        raise HttpError(405, "bad_method", allow=", ".join(METHODS))
    path, query = _parse_target(request_line.group(2))
    if len(lines) - 1 > HEADER_COUNT_LIMIT:
        raise HttpError(431, "too_many_headers")
    headers: dict[str, str] = {}
    for raw in lines[1:]:
        text = raw.decode("ascii")
        if text[:1] in (" ", "\t"):
            raise HttpError(400, "folded_header")
        match = _HEADER.fullmatch(text)
        if match is None:
            raise HttpError(400, "bad_header")
        name = match.group(1).lower()
        if name in headers:
            raise HttpError(400, "duplicate_header")
        headers[name] = match.group(2)
    if "transfer-encoding" in headers or "expect" in headers:
        raise HttpError(400, "unsupported_header")
    return method, path, query, headers


def _body_length(method: str, headers: dict[str, str]) -> int:
    declared = headers.get("content-length")
    if declared is None:
        if method == "POST":
            raise HttpError(411, "length_required")
        return 0
    if _LENGTH.fullmatch(declared) is None:
        raise HttpError(400, "bad_length")
    length = int(declared)
    if length > BODY_LIMIT:
        raise HttpError(413, "body_too_large")
    if method == "GET" and length:
        raise HttpError(400, "body_on_get")
    return length


async def read_request(
    reader: asyncio.StreamReader,
    *,
    head_timeout: float = HEAD_TIMEOUT,
    body_timeout: float = BODY_TIMEOUT,
) -> Request | None:
    """Read one request. None when the peer went away before finishing; HttpError to refuse it."""
    try:
        raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), head_timeout)
    except asyncio.IncompleteReadError:
        return None
    except asyncio.LimitOverrunError:
        raise HttpError(431, "head_too_large") from None
    except TimeoutError:
        raise HttpError(408, "head_timeout") from None
    method, path, query, headers = _parse_head(raw[:-4])
    length = _body_length(method, headers)
    body = b""
    if length:
        try:
            body = await asyncio.wait_for(reader.readexactly(length), body_timeout)
        except asyncio.IncompleteReadError:
            raise HttpError(400, "short_body") from None
        except TimeoutError:
            raise HttpError(408, "body_timeout") from None
    return Request(method, path, query, headers, body)


def _line(name: str, value: str) -> bytes:
    if "\r" in name + value or "\n" in name + value:
        raise ValueError("header injection")
    return f"{name}: {value}\r\n".encode("ascii")


def response(
    status: int,
    body: bytes = b"",
    *,
    content_type: str = "text/plain; charset=utf-8",
    headers: dict[str, str] | None = None,
    cache: bool = False,
) -> bytes:
    """A whole reply. Every one carries the security headers, closes the connection and says
    `no-store` unless it is a static file that may be cached."""
    reason = REASONS[status]
    head = f"HTTP/1.1 {status} {reason}\r\n".encode("ascii")
    if status != 204:
        head += _line("Content-Type", content_type) + _line("Content-Length", str(len(body)))
    for name, value in SECURITY_HEADERS.items():
        head += _line(name, value)
    if not cache:
        head += _line("Cache-Control", "no-store")
    head += _line("Connection", "close")
    for name, value in (headers or {}).items():
        head += _line(name, value)
    return head + b"\r\n" + (b"" if status == 204 else body)


def error_response(error: HttpError) -> bytes:
    extra = {"Allow": error.allow} if error.allow else None
    return response(error.status, REASONS[error.status].encode("ascii"), headers=extra)


def sse_head() -> bytes:
    """The head of an event stream: no length, kept open, never cached."""
    head = b"HTTP/1.1 200 OK\r\n" + _line("Content-Type", "text/event-stream; charset=utf-8")
    for name, value in SECURITY_HEADERS.items():
        head += _line(name, value)
    return head + _line("Cache-Control", "no-store") + _line("Connection", "close") + b"\r\n"


def sse_retry(milliseconds: int) -> bytes:
    return f"retry: {int(milliseconds)}\n\n".encode("ascii")


def sse_event(name: str, data: str) -> bytes:
    if not re.fullmatch(r"[a-z]+", name):
        raise ValueError("event name")
    lines = "".join(f"data: {part}\n" for part in data.split("\n"))
    return f"event: {name}\n{lines}\n".encode()


def sse_ping() -> bytes:
    return b": ping\n\n"
