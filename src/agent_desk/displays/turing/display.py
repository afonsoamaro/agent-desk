"""The Turing screen as a `Display`, and the slot that hands frames to the writer thread.

`push` runs on the event loop and must not block it (a whole frame takes about 2 s on the wire),
so it only turns the frame to native and merges it into the pending slot; the driver's writer
thread sends it. While one transfer is on the wire, later pushes coalesce: the newest native
image and the union of the changed boxes. That is right because the host's region is always the
difference from the frame this display last accepted, so outside the union the newest frame
equals what is already on its way.

A push counts as accepted when it returns: the frame is queued on a live link. Once the link is
gone the push raises `DisplayGone`, even before the loop hears about it.
"""

import threading

from PIL import Image

from agent_desk.core.displays import Box, Rotation
from agent_desk.core.reserved import Reserved, frame_box
from agent_desk.displays.turing.geometry import frame_size, native_box, to_native
from agent_desk.displays.turing.link import TuringLink

NAME = "turing"

Pending = tuple[Image.Image, Box | None]


class DisplayGone(Exception):
    """The display's link is gone: it accepts no frame any more."""


def union(a: Box | None, b: Box | None) -> Box | None:
    """The smallest box holding both; None (the whole frame) absorbs anything."""
    if a is None or b is None:
        return None
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


class FrameSlot:
    """One pending native frame, shared by the loop (puts) and the writer thread (takes).

    `link` is the generation of the live link, or None when there is none: a put for any other
    generation raises. Changing the link empties the slot, so nothing stale reaches a new link.
    """

    def __init__(self) -> None:
        self.cond = threading.Condition()
        self._link: int | None = None
        self._pending: Pending | None = None

    def put(self, link: int, image: Image.Image, box: Box | None) -> None:
        with self.cond:
            if self._link != link:
                raise DisplayGone
            merged = box if self._pending is None else union(self._pending[1], box)
            self._pending = (image, merged)
            self.cond.notify_all()

    def take(self) -> Pending | None:
        with self.cond:
            pending, self._pending = self._pending, None
            return pending

    def has_pending(self) -> bool:
        with self.cond:
            return self._pending is not None

    def set_link(self, link: int | None) -> None:
        with self.cond:
            self._link = link
            self._pending = None
            self.cond.notify_all()


class TuringDisplay:
    """The screen attached to the host. Replaced (never reused) on a new link, rotation or
    reserved area."""

    name = NAME
    supports_partial = True

    def __init__(
        self, slot: FrameSlot, link: int, rotation: Rotation, reserved: Reserved | None = None
    ) -> None:
        self.size = frame_size(rotation)
        self.reserved: Box | None = (
            None if reserved is None else frame_box(reserved, rotation, self.size)
        )
        self.link = link
        self.dead = False
        self._slot = slot
        self._rotation = rotation

    def push(self, image: Image.Image, region: Box | None) -> None:
        if self.dead:
            raise DisplayGone
        native = to_native(image, self._rotation)
        box = None if region is None else native_box(region, self.size, self._rotation)
        self._slot.put(self.link, native, box)


class StandaloneDisplay:
    """What `open()` gives setup: writes synchronously, never attached to the host."""

    name = NAME
    supports_partial = True

    reserved: Box | None = None  # setup draws the reserved area on its test frame itself

    def __init__(self, link: TuringLink, rotation: Rotation) -> None:
        self.size = frame_size(rotation)
        self._link = link
        self._rotation = rotation
        self._closed = False

    def push(self, image: Image.Image, region: Box | None) -> None:
        if self._closed:
            raise DisplayGone
        native = to_native(image, self._rotation)
        box = None if region is None else native_box(region, self.size, self._rotation)
        self._link.send(native, box)

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._link.close()
