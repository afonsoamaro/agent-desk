import json
from dataclasses import FrozenInstanceError
from importlib.resources import files

import pytest
from PIL import Image

from agent_desk.core.displays import Box, Display
from agent_desk.core.inputs import GenericInput, InputDriver, InputEvent, InputSink
from agent_desk.theme import get_theme
from agent_desk.views.contract import (
    Action,
    AlwaysAllow,
    BaseLiveView,
    Bindings,
    Consumed,
    Decide,
    Defer,
    LiveView,
    QueueSnapshot,
    RequestInfo,
    Step,
    ViewState,
    default_bindings,
    with_knob_hint,
)
from agent_desk.views.strip import Binding

THEME = get_theme("dark")


def _request(n: int) -> RequestInfo:
    return RequestInfo(f"id{n}", f"key{n}", "s1", "/work/billing-api", "Bash", {"command": "ls"}, n)


class _Sink:
    def __init__(self) -> None:
        self.events: list[InputEvent] = []

    def input(self, event: InputEvent) -> None:
        self.events.append(event)


class _Driver:
    name = "fake"

    def __init__(self) -> None:
        self.sink: InputSink | None = None

    def start(self, sink: InputSink) -> None:
        self.sink = sink

    def stop(self) -> None:
        self.sink = None


class _Screen:
    name = "fake"
    size = (480, 320)
    supports_partial = True
    reserved: Box | None = None

    def __init__(self) -> None:
        self.pushes: list[Box | None] = []

    def push(self, image: Image.Image, region: Box | None) -> None:
        self.pushes.append(region)


class _Minimal(BaseLiveView):
    def render(self, size: tuple[int, int], state: ViewState) -> Image.Image:
        return Image.new("RGB", size)

    def state_key(self, state: ViewState) -> int:
        return 0


def test_a_fake_driver_and_display_satisfy_the_contracts() -> None:
    # the annotations are the test: mypy --strict checks they are structurally compatible
    driver: InputDriver = _Driver()
    display: Display = _Screen()
    sink = _Sink()
    driver.start(sink)
    event = InputEvent("key1", 1.5)
    sink.input(event)
    display.push(Image.new("RGB", display.size), None)
    assert sink.events == [event]
    driver.stop()


def test_the_six_generic_inputs_are_the_whole_vocabulary() -> None:
    from typing import get_args

    assert set(get_args(GenericInput)) == {
        "key1",
        "key2",
        "key3",
        "knob_press",
        "knob_cw",
        "knob_ccw",
    }


def test_events_and_actions_cannot_be_changed() -> None:
    event = InputEvent("key2", 0.0)
    with pytest.raises(FrozenInstanceError):
        event.ts = 1.0  # type: ignore[misc]
    decide = Decide("id1", "key1", "allow")
    with pytest.raises(FrozenInstanceError):
        decide.behavior = "deny"  # type: ignore[misc]
    assert Decide("id1", "key1", "allow") == decide
    assert Defer("id1") != Defer("id2")
    assert Step(1) != Step(-1)


def test_every_action_is_one_of_the_five() -> None:
    actions: list[Action] = [
        Decide("a", "k", "deny"),
        AlwaysAllow("a", "k", 0, "0123456789abcdef"),
        Defer("a"),
        Step(-1),
        Consumed(),
    ]
    assert len({type(a) for a in actions}) == 5


def test_always_allow_is_frozen_and_comparable_and_carries_no_rule() -> None:
    action = AlwaysAllow("a", "k", 0, "0123456789abcdef")
    assert action == AlwaysAllow("a", "k", 0, "0123456789abcdef")
    assert action != AlwaysAllow("a", "k", 1, "0123456789abcdef")
    with pytest.raises(FrozenInstanceError):
        action.suggestion = 1  # type: ignore[misc]
    assert set(AlwaysAllow.__slots__) == {"request_id", "request_key", "suggestion", "digest"}


def test_the_new_contract_fields_default_so_old_callers_keep_working() -> None:
    assert _request(1).suggestions is None
    assert ViewState(QueueSnapshot(), THEME).monotonic == 0.0


def test_the_queue_snapshot_is_one_based_and_bounded() -> None:
    empty = QueueSnapshot()
    assert (empty.count, empty.shown) == (0, None)
    snap = QueueSnapshot((_request(1), _request(2), _request(3)), current=2)
    assert snap.count == 3
    assert snap.shown == _request(2)
    assert QueueSnapshot((_request(1),), current=0).shown is None
    assert QueueSnapshot((_request(1),), current=5).shown is None  # never an IndexError


def test_the_view_state_carries_theme_and_locale() -> None:
    state = ViewState(QueueSnapshot(), THEME, "pt-BR")
    assert state.theme is THEME and state.loc == "pt-BR"
    assert ViewState(QueueSnapshot(), THEME).loc is None


def test_default_bindings_are_yes_no_cancel_and_the_knob_hint() -> None:
    bindings = default_bindings("en")
    assert [(b.key, b.label, b.tone) for b in bindings.keys] == [
        ("1", "YES", "success"),
        ("2", "NO", "destructive"),
        ("3", "CANCEL", "muted"),
    ]
    assert bindings.hint == "◀▶ next" and bindings.hint_short == "◀▶"


def test_default_bindings_follow_the_language() -> None:
    assert [b.label for b in default_bindings("pt-BR").keys] == ["SIM", "NÃO", "CANCELAR"]
    assert [b.label for b in default_bindings("es").keys] == ["SÍ", "NO", "CANCELAR"]
    assert default_bindings("pt-BR").hint == "◀▶ próximo"


def test_with_knob_hint_keeps_the_keys_it_is_given() -> None:
    keys = (Binding("1", "GO", "success"),)
    assert with_knob_hint(keys, "en") == Bindings(keys, "◀▶ next", "◀▶")
    assert with_knob_hint([], "en").keys == ()


def test_a_view_that_only_draws_gets_sensible_defaults() -> None:
    view: LiveView = _Minimal()  # structural check for mypy
    state = ViewState(QueueSnapshot((_request(1),), 1), THEME, "en")
    assert view.wants_focus(state) is False
    assert view.bindings(state) == default_bindings("en")
    for name in ("key1", "key2", "key3", "knob_press", "knob_cw", "knob_ccw"):
        assert view.on_input(name, state) is None
    assert view.render((480, 320), state).size == (480, 320)


def test_render_and_state_key_have_no_default() -> None:
    state = ViewState(QueueSnapshot(), THEME)
    with pytest.raises(NotImplementedError):
        BaseLiveView().render((480, 320), state)
    with pytest.raises(NotImplementedError):
        BaseLiveView().state_key(state)


def test_the_cancel_label_exists_in_every_catalog() -> None:
    for loc in ("en", "pt-BR", "es"):
        raw = files("agent_desk").joinpath("messages", f"{loc}.json").read_text(encoding="utf-8")
        assert "system.key.cancel" in json.loads(raw)
