"""Fakes for the view host tests: a display, an input driver and a view you can steer."""

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Hashable, Mapping
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image, ImageDraw

from agent_desk.core.displays import Box
from agent_desk.core.events import Event
from agent_desk.core.inputs import GenericInput, InputEvent, InputSink
from agent_desk.daemon.broker import Broker, Pending
from agent_desk.daemon.decision_log import DecisionLog
from agent_desk.daemon.host import ViewHost
from agent_desk.daemon.queue import ApprovalQueue
from agent_desk.views.approval.live import ApprovalLiveView
from agent_desk.views.contract import (
    Action,
    BaseLiveView,
    Bindings,
    LiveView,
    ViewState,
    default_bindings,
)

MARKER = "SECRET-CMD-123"
MOMENT = datetime(2026, 5, 6, 7, 8, 9, 123000, tzinfo=UTC)
SIZE = (480, 320)


class FakeDisplay:
    def __init__(
        self,
        size: tuple[int, int] = (480, 320),
        *,
        supports_partial: bool = True,
        name: str = "fake",
        reserved: Box | None = None,
    ) -> None:
        self.name = name
        self.size = size
        self.supports_partial = supports_partial
        self.reserved = reserved
        self.pushes: list[tuple[Image.Image, Box | None]] = []
        self.fail = False

    def push(self, image: Image.Image, region: Box | None) -> None:
        if self.fail:
            raise OSError(MARKER)
        self.pushes.append((image.copy(), region))

    @property
    def last(self) -> Image.Image:
        return self.pushes[-1][0]


class FakeInput:
    name = "fake"

    def __init__(self) -> None:
        self.sink: InputSink | None = None

    def start(self, sink: InputSink) -> None:
        self.sink = sink

    def stop(self) -> None:
        self.sink = None

    def press(self, input: GenericInput, ts: float = 0.0) -> None:
        assert self.sink is not None, "start() the driver first"
        self.sink.input(InputEvent(input, ts))


class StubView(BaseLiveView):
    """A solid-colored view. `key` is its state key; `patch` draws a small square at (n, n);
    `fail_in` names the methods that raise; `action` is what `on_input` returns."""

    def __init__(self, color: str = "red", *, focus: bool = False) -> None:
        self.color = color
        self.focus = focus
        self.key: Hashable = 0
        self.patch: int | None = None
        self.renders = 0
        self.inputs: list[GenericInput] = []
        self.fail_in: set[str] = set()
        self.action: Action | None = None
        self.wrong_size = False
        self.keys: Bindings | None = None  # overrides `bindings()`

    def _maybe(self, where: str) -> None:
        if where in self.fail_in:
            raise RuntimeError(MARKER)

    def render(self, size: tuple[int, int], state: ViewState) -> Image.Image:
        self.renders += 1
        self._maybe("render")
        width = size[0] + 1 if self.wrong_size else size[0]
        image = Image.new("RGB", (width, size[1]), self.color)
        if self.patch is not None:
            ImageDraw.Draw(image).rectangle(
                (self.patch, self.patch, self.patch + 19, self.patch + 19), fill="white"
            )
        return image

    def state_key(self, state: ViewState) -> Hashable:
        self._maybe("state_key")
        return self.key

    def on_input(self, input: GenericInput, state: ViewState) -> Action | None:
        self.inputs.append(input)
        self._maybe("on_input")
        return self.action

    def wants_focus(self, state: ViewState) -> bool:
        self._maybe("wants_focus")
        return self.focus

    def bindings(self, state: ViewState) -> Bindings:
        self._maybe("bindings")
        return self.keys if self.keys is not None else default_bindings(state.loc)


def _event(n: int = 0, command: str = "ls") -> Event:
    return Event(
        "permission_requested",
        "claude-code",
        f"s{n}",
        "/work/billing-api",
        "2026-01-02T03:04:05Z",
        request_key=f"s{n}:Bash:k{n}",
        tool_name="Bash",
        tool_input={"command": command},
    )


class ClockedSink:
    """Advances the fake clock by one second before each input: `rig.input.press(...)` means a
    deliberate press, long after the last change on screen."""

    def __init__(self, host: ViewHost, clock: list[float]) -> None:
        self._host = host
        self._clock = clock

    def input(self, event: InputEvent) -> None:
        self._clock[0] += 1.0
        self._host.input(event)


class Rig:
    """A real broker and queue, a real host, a fake driver and a fake display."""

    def __init__(
        self,
        base: Path,
        views: Mapping[str, LiveView] | None = None,
        *,
        display: bool = True,
    ) -> None:
        self.base = base
        self.seconds = [0]  # added to the host's clock, to age the requests
        self.clock = [100.0]  # the host's monotonic clock
        self.queue = ApprovalQueue(
            Broker(), DecisionLog(base / "data", now=lambda: MOMENT), now=lambda: MOMENT
        )
        self.host = ViewHost(
            self.queue,
            {"approval": ApprovalLiveView()} if views is None else views,
            loc="en",
            now_ns=lambda: time.time_ns() + self.seconds[0] * 1_000_000_000,
            mono=lambda: self.clock[0],
        )
        self.input = FakeInput()
        self.input.start(ClockedSink(self.host, self.clock))
        self.display = FakeDisplay()
        if display:
            self.host.attach_display(self.display)

    def add(self, n: int = 0, command: str = "ls") -> Pending:
        return self.queue.add(_event(n, command))

    def press(self, input: GenericInput, after: float = 1.0, ts: float = 0.0) -> None:
        """Deliver an input `after` seconds from now on the host's clock, past the sink."""
        self.clock[0] += after
        self.host.input(InputEvent(input, ts))

    def log(self) -> list[dict[str, object]]:
        path = self.base / "data" / "decisions-2026-05.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


async def _settle() -> None:
    for _ in range(3):
        await asyncio.sleep(0)


def _run(body: Callable[[], Awaitable[None]]) -> None:
    asyncio.run(body())
