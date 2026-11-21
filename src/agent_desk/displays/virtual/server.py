"""The virtual display server: a tiny HTTP server on the daemon's event loop, loopback only.

It runs on the same loop as the view host, so a click calls `host.input` directly and a frame
reaches the browsers without a bridge between threads. It never builds a decision and never
touches the queue: an action is an input, and the host turns it into a decision under its own
rule. What the client sends never reaches a log (it is attacker-controlled): a rejection logs a
fixed reason code and nothing else.
"""

import asyncio
import contextlib
import ipaddress
import json
import logging
import re
import time
from importlib.resources import files
from pathlib import Path
from typing import Protocol, cast, get_args

from agent_desk.core.inputs import GenericInput, InputEvent
from agent_desk.displays.virtual.display import VirtualDisplay
from agent_desk.displays.virtual.http import (
    HEAD_LIMIT,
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
from agent_desk.displays.virtual.page import (
    FONT_FILES,
    FrameRef,
    PageState,
    controls_state,
    render_css,
    render_page,
)
from agent_desk.displays.virtual.security import Rejection, check_action, check_common
from agent_desk.theme import font_path
from agent_desk.views.contract import Bindings
from agent_desk.views.quota_text import Quota, quota_sentence

MAX_CONNECTIONS = 32
MAX_STREAMS = 8
PING_INTERVAL = 15.0
RETRY_MS = 1000
_INPUTS = frozenset(get_args(GenericInput))
_FRAME_QUERY = re.compile(r"seq=[0-9]{1,9}")
_NO_BINDINGS = Bindings((), "", "")

_log = logging.getLogger("agent_desk.web")


class Console(Protocol):
    """What the server needs of the view host: an input door and the current key labels."""

    def input(self, event: InputEvent) -> None: ...

    def bindings(self) -> Bindings | None: ...

    def quota(self) -> Quota: ...


def check_loopback(bind: str) -> None:
    """Raise unless `bind` is an IPv4 loopback address. IPv6 and names are not served."""
    try:
        address = ipaddress.ip_address(bind)
    except ValueError:
        raise ValueError("the virtual display binds to an IPv4 loopback address only") from None
    if address.version != 4 or not address.is_loopback:
        raise ValueError("the virtual display binds to an IPv4 loopback address only")


class VirtualDisplayServer:
    def __init__(
        self,
        console: Console,
        display: VirtualDisplay,
        token: str,
        *,
        port: int,
        bind: str = "127.0.0.1",
        loc: str | None = None,
        ping_interval: float = PING_INTERVAL,
    ) -> None:
        check_loopback(bind)
        self._console = console
        self._display = display
        self._token = token
        self._requested_port = port
        self._bind = bind
        self._loc = loc
        self._ping_interval = ping_interval
        self._server: asyncio.Server | None = None
        self._port = port
        self._tasks: set[asyncio.Task[None]] = set()
        self._streams = 0
        self._css = render_css().encode("utf-8")
        self._js = files("agent_desk.displays.virtual").joinpath("page.js").read_bytes()
        self._fonts = {
            name: Path(font_path("regular" if weight == 400 else "bold")).read_bytes()
            for weight, name in FONT_FILES.items()
        }

    @property
    def port(self) -> int:
        return self._port

    async def start(self) -> None:
        """Bind and listen. Raises `OSError` when the port is taken."""
        self._server = await asyncio.start_server(
            self._handle, self._bind, self._requested_port, limit=HEAD_LIMIT
        )
        address = self._server.sockets[0].getsockname()
        if not ipaddress.ip_address(address[0]).is_loopback:  # belt and braces
            self._server.close()
            raise ValueError("the virtual display must listen on the loopback only")
        self._port = int(address[1])

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    # --- one connection ------------------------------------------------------------------

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._tasks.add(task)
        try:
            await self._serve(reader, writer)
            await writer.drain()
        except asyncio.CancelledError:
            raise
        except ConnectionError, asyncio.IncompleteReadError:
            pass  # the peer went away: nothing to report
        except Exception:
            _log.error("connection failed")
        finally:
            if task is not None:
                self._tasks.discard(task)
            with contextlib.suppress(Exception):
                writer.close()
                await writer.wait_closed()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            request = await read_request(reader)
            if request is None:
                return
            rejection = check_common(request, self._port)
            if rejection is not None:
                writer.write(self._reject(rejection))
            elif len(self._tasks) > MAX_CONNECTIONS:
                # answered only after the request was read: closing with unread data would reset
                # the connection and the client would never see the 503
                writer.write(response(503, b"Service Unavailable"))
            elif request.method == "GET" and request.path == "/events" and not request.query:
                await self._stream(reader, writer)
            else:
                writer.write(self._respond(request))
        except HttpError as error:
            writer.write(error_response(error))
        except asyncio.CancelledError, ConnectionError, asyncio.IncompleteReadError:
            raise
        except Exception:
            _log.error("request failed")
            writer.write(response(500, b"Internal Server Error"))

    def _reject(self, rejection: Rejection) -> bytes:
        _log.warning("rejected request: %s", rejection.value)
        return response(403, b"Forbidden")

    # --- routes ------------------------------------------------------------------------------

    def _respond(self, request: Request) -> bytes:
        if request.method == "POST":
            return (
                self._action(request) if request.path == "/action" else response(404, b"Not Found")
            )
        path = request.path
        if path == "/frame.png" and (not request.query or _FRAME_QUERY.fullmatch(request.query)):
            return response(200, self._display.frame_png(), content_type="image/png")
        if request.query:
            return response(404, b"Not Found")
        if path == "/favicon.ico":
            return response(204)  # browsers ask for it; "no icon" is not an error in the console
        if path == "/":
            return response(
                200, self._page().encode("utf-8"), content_type="text/html; charset=utf-8"
            )
        if path == "/page.css":
            return response(200, self._css, content_type="text/css; charset=utf-8")
        if path == "/page.js":
            return response(200, self._js, content_type="text/javascript; charset=utf-8")
        if path.startswith("/fonts/") and path[len("/fonts/") :] in self._fonts:
            font = self._fonts[path[len("/fonts/") :]]
            return response(200, font, content_type="font/ttf", cache=True)
        return response(404, b"Not Found")

    def _bindings(self) -> Bindings:
        return self._console.bindings() or _NO_BINDINGS

    def _page(self) -> str:
        width, height = self._display.size
        frame = FrameRef(f"frame.png?seq={self._display.seq}", width, height)
        return render_page(
            self._bindings(),
            PageState("connected", True),  # read-only until the script finds a token
            frame=frame,
            loc=self._loc,
            live=True,
            quota_text=self._quota_text(),
        )

    def _quota_text(self) -> str:
        return quota_sentence(self._console.quota(), self._loc)

    def _state(self) -> str:
        width, height = self._display.size
        state = {
            "seq": self._display.seq,
            "width": width,
            "height": height,
            **controls_state(self._bindings(), self._loc).to_dict(),
            "quota": self._quota_text(),
        }
        return json.dumps(state, separators=(",", ":"), ensure_ascii=True)

    # --- the event stream ------------------------------------------------------------------

    async def _stream(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._streams >= MAX_STREAMS:
            writer.write(response(503, b"Service Unavailable"))
            return
        queue = self._display.subscribe()
        self._streams += 1
        gone = asyncio.ensure_future(reader.read(1))  # a tab that closes ends the stream at once
        try:
            sent = self._display.seq
            writer.write(sse_head() + sse_retry(RETRY_MS) + sse_event("state", self._state()))
            await writer.drain()
            while True:
                waiting = asyncio.ensure_future(queue.get())
                done, _ = await asyncio.wait(
                    {waiting, gone},
                    timeout=self._ping_interval,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if gone in done:
                    waiting.cancel()
                    return
                if waiting in done:
                    seq = waiting.result()
                    if seq <= sent:
                        continue  # that frame is the one the connect already described
                    sent = seq
                    writer.write(sse_event("state", self._state()))
                else:
                    waiting.cancel()
                    writer.write(sse_ping())
                await writer.drain()
        finally:
            gone.cancel()
            self._display.unsubscribe(queue)
            self._streams -= 1

    # --- the action ------------------------------------------------------------------------

    def _action(self, request: Request) -> bytes:
        rejection = check_action(request, self._port, self._token)
        if rejection is not None:
            return self._reject(rejection)
        kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if kind != "application/json":
            return response(415, b"Unsupported Media Type")
        chosen = _parse_input(request.body)
        if chosen is None:
            return response(400, b"Bad Request")
        self._console.input(InputEvent(chosen, time.monotonic()))
        return response(204)


def _parse_input(body: bytes) -> GenericInput | None:
    try:
        data = json.loads(body.decode("utf-8"))
    except ValueError:
        return None
    if not isinstance(data, dict) or set(data) != {"input"}:
        return None
    chosen = data["input"]
    if not isinstance(chosen, str) or chosen not in _INPUTS:
        return None
    return cast(GenericInput, chosen)
