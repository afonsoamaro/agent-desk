"""Fakes for the view host tests: a display, an input driver and a view you can steer."""

from collections.abc import Hashable

from PIL import Image, ImageDraw

from agent_desk.core.displays import Box
from agent_desk.core.inputs import GenericInput, InputEvent, InputSink
from agent_desk.views.contract import Action, BaseLiveView, Bindings, ViewState, default_bindings

MARKER = "SECRET-CMD-123"


class FakeDisplay:
    def __init__(
        self,
        size: tuple[int, int] = (480, 320),
        *,
        supports_partial: bool = True,
        name: str = "fake",
    ) -> None:
        self.name = name
        self.size = size
        self.supports_partial = supports_partial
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
        return default_bindings(state.loc)
