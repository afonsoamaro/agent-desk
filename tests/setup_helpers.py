"""Fakes for setup: displays that record what they are shown, a remap, and a deps builder."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from agent_desk.console import Console
from agent_desk.core.devices import Candidate, DeviceInfo, DeviceLister, Identity, Status
from agent_desk.core.displays import Box, Rotation
from agent_desk.core.inputs import GenericInput
from agent_desk.i18n import t
from agent_desk.inputs.ch57x.driver import Access, Ch57xDriver
from agent_desk.inputs.ch57x.maps import PadMap
from agent_desk.remap import RemapOutcome, control_name
from agent_desk.setup import SetupDeps, Timeouts
from agent_desk.theme import get_theme
from tests.ch57x_helpers import PAD, FakeBackend
from tests.console_helpers import ScriptedConsole, next_ts

SCREEN = Identity(0x1D6B, 0x0121, serial="USB35INCHIPSV2")
SCREEN_B = Identity(0x1D6B, 0x0122, serial="OTHER")
THEME = get_theme("dark")


class FakeOpenedDisplay:
    """A display opened at a rotation: its size is the native one turned by the driver."""

    supports_partial = False
    reserved: Box | None = None

    def __init__(self, probe: FakeDisplayProbe, identity: Identity, rotation: Rotation) -> None:
        w, h = probe.native
        self.name = probe.name
        self.size = (h, w) if rotation in (90, 270) else (w, h)
        self.identity = identity
        self.rotation = rotation
        self.pushes: list[Image.Image] = []
        self.closed = 0
        self._probe = probe

    def push(self, image: Image.Image, region: Box | None) -> None:
        if self._probe.fail_push:
            raise OSError("write failed")
        self.pushes.append(image)

    def close(self) -> None:
        self.closed += 1


@dataclass
class FakeDisplayProbe:
    """A physical display driver: lists `devices` and opens them, recording every open."""

    devices: list[tuple[Identity, Status]] = field(default_factory=lambda: [(SCREEN, "available")])
    native: tuple[int, int] = (480, 320)
    name: str = "fake-display"
    fail_open: bool = False
    fail_push: bool = False
    fail_list: bool = False
    opened: list[FakeOpenedDisplay] = field(default_factory=list)

    def candidates(self, selected: Identity | None) -> list[Candidate]:
        if self.fail_list:
            raise OSError("cannot list")
        out = []
        for identity, status in self.devices:
            note = "devices.note.ambiguous" if status == "unsupported" else None
            out.append(Candidate(identity, "Turing 3.5", self.name, "display", status, note))
        return out

    def open(self, identity: Identity, rotation: Rotation) -> FakeOpenedDisplay:
        if self.fail_open:
            raise OSError("cannot open")
        display = FakeOpenedDisplay(self, identity, rotation)
        self.opened.append(display)
        return display

    @property
    def rotations(self) -> list[Rotation]:
        return [d.rotation for d in self.opened]

    def all_closed(self) -> bool:
        return all(d.closed >= 1 for d in self.opened)


class FakeListerOnly:
    """A display driver that lists devices but is not a `DisplayProbe`."""

    name = "lister-only"

    def candidates(self, selected: Identity | None) -> list[Candidate]:
        return [Candidate(SCREEN_B, "Other", self.name, "display", "available")]


@dataclass
class FakeRemap:
    """Stands in for `remap_pad`: records what the pad's listener looked like when it ran."""

    outcome: RemapOutcome = RemapOutcome.VERIFIED
    backend: FakeBackend | None = None
    calls: int = 0
    listeners_stopped_at_call: list[bool] = field(default_factory=list)

    def __call__(self, console: Console) -> RemapOutcome:
        self.calls += 1
        if self.backend is not None:
            self.listeners_stopped_at_call.append(self.backend.stopped == self.backend.started)
        return self.outcome


def press_on_ask(
    backend: FakeBackend, pad_map: PadMap, loc: str = "en", device: DeviceInfo = PAD
) -> Callable[[str], None]:
    """An `on_say` that presses each control the bindings check asks for, from `device`."""
    asks: dict[str, tuple[int, int]] = {}
    for control, page, usage in pad_map.expected():
        name = control_name(control, loc)
        for key in ("remap.verify.press", "remap.verify.turn"):
            asks[t(key, loc, control=name)] = (page, usage)

    def on_say(line: str) -> None:
        if line in asks:
            page, usage = asks[line]
            backend.press(page, usage, next_ts(), device=device)

    return on_say


def usage_of(pad_map: PadMap, control: GenericInput) -> tuple[int, int]:
    for name, page, usage in pad_map.expected():
        if name == control:
            return page, usage
    raise KeyError(control)


def make_deps(
    tmp_path: Path,
    console: ScriptedConsole,
    *,
    backend: FakeBackend | None = None,
    no_backend: bool = False,
    access: Access = Access.GRANTED,
    probes: Sequence[DeviceLister] = (),
    views: Sequence[str] = ("approval", "usage"),
    remap: FakeRemap | None = None,
    daemon_running: bool = False,
    loc: str = "en",
    app: str = "iTerm.app",
) -> SetupDeps:
    pad_backend = None if no_backend else (backend or FakeBackend(()))
    if pad_backend is not None:
        console.pad = pad_backend
    fake_remap = remap or FakeRemap(backend=pad_backend)
    if fake_remap.backend is None:
        fake_remap.backend = pad_backend
    inputs = [] if pad_backend is None else [("ch57x", Ch57xDriver(pad_backend, lambda: access))]
    return SetupDeps(
        console=console,
        loc=loc,
        config_path=tmp_path / "agent-desk" / "config.toml",
        daemon_running=lambda: daemon_running,
        pad_backend=None if pad_backend is None else (lambda: pad_backend),
        access=lambda: access,
        app=app,
        input_listers=inputs,
        display_listers=[(p.name, p) for p in probes],
        view_names=list(views),
        remap=fake_remap,
        theme=THEME,
        timeouts=Timeouts(press=1.0),
    )
