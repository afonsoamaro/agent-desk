"""Fakes and clients for the virtual display tests: a console, a host, a server, a stream."""

import asyncio
import json

from PIL import Image

from agent_desk.core.displays import Display
from agent_desk.core.inputs import InputEvent
from agent_desk.displays.virtual.display import VirtualDisplay
from agent_desk.displays.virtual.server import VirtualDisplayServer
from agent_desk.views.approval.render import approval_bindings
from agent_desk.views.contract import Bindings
from agent_desk.views.quota_text import Quota

TOKEN = "T" * 43


class FakeConsole:
    """The input door and the labels of the keys: what the server needs of the view host."""

    def __init__(self, bindings: Bindings | None = None) -> None:
        self.events: list[InputEvent] = []
        self.quota_value = Quota(None, None)
        self.current: Bindings | None = (
            bindings
            if bindings is not None
            else approval_bindings(has_request=True, confirming=False, loc="en")
        )

    def input(self, event: InputEvent) -> None:
        self.events.append(event)

    def bindings(self) -> Bindings | None:
        return self.current

    def quota(self) -> Quota:
        return self.quota_value


class FakeHost:
    """Records attach and detach; a frame set on it is pushed when a display is attached."""

    def __init__(self, frame: Image.Image | None = None) -> None:
        self.frame = frame
        self.attached: list[Display] = []
        self.attaches = 0
        self.detaches = 0

    def attach_display(self, display: Display) -> None:
        self.attached.append(display)
        self.attaches += 1
        if self.frame is not None:
            display.push(self.frame, None)

    def detach_display(self, display: Display) -> None:
        self.detaches += 1
        if display in self.attached:
            self.attached.remove(display)


def make_server(
    console: FakeConsole | None = None,
    host: FakeHost | None = None,
    *,
    token: str = TOKEN,
    bind: str = "127.0.0.1",
    ping_interval: float = 15.0,
) -> tuple[VirtualDisplayServer, FakeConsole, FakeHost, VirtualDisplay]:
    console = console or FakeConsole()
    host = host or FakeHost()
    display = VirtualDisplay(host)
    server = VirtualDisplayServer(
        console, display, token, port=0, bind=bind, ping_interval=ping_interval
    )
    return server, console, host, display


def get_request(port: int, path: str, **headers: str) -> bytes:
    extra = "".join(f"{name}: {value}\r\n" for name, value in headers.items())
    return f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{extra}\r\n".encode()


async def fetch(port: int, path: str) -> tuple[int, dict[str, str], bytes]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(get_request(port, path))
    await writer.drain()
    data = await asyncio.wait_for(reader.read(), 5)
    writer.close()
    head, _, body = data.partition(b"\r\n\r\n")
    lines = head.decode().split("\r\n")
    headers = {}
    for line in lines[1:]:
        name, _, value = line.partition(": ")
        headers[name.lower()] = value
    return int(lines[0].split()[1]), headers, body


class Stream:
    """A client of the event stream: reads events as they arrive."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader, self.writer = reader, writer
        self.buffer = b""

    @classmethod
    async def open(cls, port: int) -> Stream:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(get_request(port, "/events"))
        await writer.drain()
        return cls(reader, writer)

    async def block(self, timeout: float = 3.0) -> str:
        """The next block of text up to a blank line (head lines come as the first block)."""
        while b"\n\n" not in self.buffer.replace(b"\r\n\r\n", b"\n\n"):
            chunk = await asyncio.wait_for(self.reader.read(4096), timeout)
            if not chunk:
                raise EOFError
            self.buffer += chunk
        text = self.buffer.replace(b"\r\n\r\n", b"\n\n").decode()
        block, _, rest = text.partition("\n\n")
        self.buffer = rest.encode()
        return block

    async def head(self) -> dict[str, str]:
        block = (await self.block()).replace("\r\n", "\n")
        lines = block.split("\n")
        assert lines[0] == "HTTP/1.1 200 OK"
        return {k.lower(): v for k, _, v in (line.partition(": ") for line in lines[1:])}

    async def state(self, timeout: float = 3.0) -> dict[str, object]:
        while True:
            block = await self.block(timeout)
            if block.startswith("event: state"):
                data = block.split("data: ", 1)[1]
                parsed: dict[str, object] = json.loads(data)
                return parsed

    async def close(self) -> None:
        self.writer.close()
        await asyncio.sleep(0.05)


def action_request(port: int, token: str, name: str = "key1") -> bytes:
    """A complete, valid `POST /action` as raw bytes."""
    body = json.dumps({"input": name}).encode()
    return (
        f"POST /action HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nOrigin: http://127.0.0.1:{port}\r\n"
        f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n"
        f"X-Agent-Desk-Token: {token}\r\n\r\n"
    ).encode() + body


async def post_action(port: int, token: str, name: str = "key1") -> int:
    """Send an action and return the status line's code."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(action_request(port, token, name))
    await writer.drain()
    data = await asyncio.wait_for(reader.read(), 5)
    writer.close()
    return int(data.split(b" ", 2)[1])
