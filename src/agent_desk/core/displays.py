"""The contract of a display: a surface that shows the engine's frames.

`DisplayProbe` is the part of a physical display driver that setup needs: list what is plugged
in, and open one device at a rotation to show it a test frame. `DisplayDriver` is the whole driver
as the daemon runs it: it attaches its display to a `DisplayHost` only when the selected device is
found, and detaches it the moment the device is gone or a write fails.
"""

from typing import TYPE_CHECKING, Literal, Protocol, runtime_checkable

from agent_desk.core.devices import DeviceLister, Identity

if TYPE_CHECKING:
    from PIL.Image import Image

    from agent_desk.core.reserved import Reserved

# (left, top, right, bottom), the same convention as `Image.getbbox()`: right and bottom are
# exclusive.
Box = tuple[int, int, int, int]


class Display(Protocol):
    """A physical or virtual screen.

    `size` is what the display shows, already rotated: the engine renders at exactly that size
    and never rotates. `push` always receives the whole frame; `region` is the box that changed
    since the previous push, or `None` for "all of it". A display that cannot update a part
    sets `supports_partial` to False and then always receives `None`.

    `reserved` is the box of the frame that must show no information (a damaged spot of the
    panel), already mapped to the rotation, or `None`. The host draws the view beside it and
    leaves it as background.
    """

    name: str
    size: tuple[int, int]
    supports_partial: bool
    reserved: Box | None

    def push(self, image: Image, region: Box | None) -> None: ...


# Degrees clockwise the driver turns what it is pushed. The same values as `[display] rotation`.
Rotation = Literal[0, 90, 180, 270]


class OpenedDisplay(Display, Protocol):
    """A display opened by a probe. `close` releases the device; calling it twice is harmless."""

    def close(self) -> None: ...


@runtime_checkable
class DisplayProbe(DeviceLister, Protocol):
    """A physical display driver as setup sees it.

    `open` returns the device with `identity` turned by `rotation`: its `size` is already the
    rotated one, and the driver rotates every pushed frame itself, so the caller never does.
    It raises when the device is gone or cannot be opened.
    """

    def open(self, identity: Identity, rotation: Rotation) -> OpenedDisplay: ...


class DisplayHost(Protocol):
    """What a display attaches to: the view host. Only the event loop thread calls these."""

    def attach_display(self, display: Display) -> None: ...

    def detach_display(self, display: Display) -> None: ...


@runtime_checkable
class DisplayDriver(DisplayProbe, Protocol):
    """A physical display driver as the daemon runs it.

    A display joins only by selection: the driver attaches to `host` only a device that `select`
    named and that `match()` finds, never one that is merely present. A display counts as having
    accepted a frame once `push` returned, which for a physical driver means the frame is queued
    on a live link; when the link is lost the driver detaches the display at once, so the host
    stops treating it as showing anything. `start` never raises for a missing or broken device;
    `stop` detaches first, then releases the device, and is safe to call twice. `select` and
    `set_rotation` run on the event loop, at start and after every valid config reload, and so
    does `set_reserved`, which hands it the panel's reserved area (or `None`): a change replaces
    the attached display, which then gets a whole frame.
    """

    def start(self, host: DisplayHost) -> None: ...

    def stop(self) -> None: ...

    def select(self, identity: Identity | None) -> None: ...

    def set_rotation(self, rotation: Rotation) -> None: ...

    def set_reserved(self, reserved: Reserved | None) -> None: ...
