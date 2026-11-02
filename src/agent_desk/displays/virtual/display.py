"""The virtual display: a `Display` whose screen is a browser tab.

It keeps the latest frame as a PNG and tells every connected tab that a new one exists. It is
attached to the view host only while at least one tab is watching and detached when the last one
leaves, so with nobody looking no display has accepted a frame, and the host's rule (a key acts
only on a request a display has accepted a frame for) means nothing is decided that nobody can see.
"""

import asyncio
from io import BytesIO
from typing import Protocol

from PIL import Image

from agent_desk.core.displays import Box, Display
from agent_desk.theme import get_theme

SIZE = (480, 320)


class DisplayHost(Protocol):
    def attach_display(self, display: Display) -> None: ...

    def detach_display(self, display: Display) -> None: ...


def _png(image: Image.Image) -> bytes:
    buffer = BytesIO()
    image.save(buffer, "PNG", compress_level=1)
    return buffer.getvalue()


class VirtualDisplay:
    name = "virtual"
    supports_partial = False

    def __init__(self, host: DisplayHost, size: tuple[int, int] = SIZE) -> None:
        self.size = size
        self._host = host
        self.seq = 0
        self._png = _png(Image.new("RGB", size, get_theme("dark").palette.background))
        self._clients: set[asyncio.Queue[int]] = set()

    def push(self, image: Image.Image, region: Box | None) -> None:
        """Keep the frame and wake every tab. Always a whole frame: no partial updates here."""
        self._png = _png(image)
        self.seq += 1
        for client in self._clients:
            if client.full():
                client.get_nowait()  # a slow tab only ever needs the newest
            client.put_nowait(self.seq)

    def frame_png(self) -> bytes:
        """The latest frame, or a blank one of the display's size before the first push."""
        return self._png

    @property
    def watchers(self) -> int:
        return len(self._clients)

    def subscribe(self) -> asyncio.Queue[int]:
        """A tab started watching. The first one attaches the display (which draws at once)."""
        client: asyncio.Queue[int] = asyncio.Queue(maxsize=1)
        first = not self._clients
        self._clients.add(client)
        if first:
            self._host.attach_display(self)
        return client

    def unsubscribe(self, client: asyncio.Queue[int]) -> None:
        """A tab stopped watching. The last one to leave detaches the display."""
        if client in self._clients:
            self._clients.discard(client)
            if not self._clients:
                self._host.detach_display(self)
