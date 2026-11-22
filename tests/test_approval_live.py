from dataclasses import replace

import pytest
from PIL import Image, ImageDraw

from agent_desk.core.inputs import GenericInput
from agent_desk.daemon.host import NO_QUOTA
from agent_desk.theme import get_theme
from agent_desk.views.approval.content import build_model, format_suggestion
from agent_desk.views.approval.live import SCROLL_ROWS, ApprovalLiveView
from agent_desk.views.approval.render import render
from agent_desk.views.contract import (
    AlwaysAllow,
    Consumed,
    Decide,
    Defer,
    QueueSnapshot,
    RequestInfo,
    Step,
    ViewState,
)
from agent_desk.views.orientation import SIZES
from agent_desk.views.strip import draw_strip

THEME = get_theme("dark")
SIZE = (480, 320)
LONG = "\n".join(f"echo step {n}" for n in range(25))
ALL_INPUTS: tuple[GenericInput, ...] = (
    "key1",
    "key2",
    "key3",
    "knob_press",
    "knob_cw",
    "knob_ccw",
)


def _req(n: int, command: str = "touch notes.txt", age: int = 125) -> RequestInfo:
    return RequestInfo(
        f"id{n}", f"key{n}", "s1", "/work/billing-api", "Bash", {"command": command}, age
    )


def _state(*requests: RequestInfo, current: int = 1, loc: str = "en") -> ViewState:
    return ViewState(QueueSnapshot(tuple(requests), current if requests else 0), THEME, loc)


def _press(view: ApprovalLiveView, state: ViewState) -> bytes:
    assert view.on_input("knob_press", state) == Consumed()
    return view.render(SIZE, state).tobytes()


def test_it_wants_the_screen_while_a_request_waits() -> None:
    view = ApprovalLiveView()
    assert view.wants_focus(_state()) is False
    assert view.wants_focus(_state(_req(1))) is True


def test_a_request_is_drawn_like_the_prototype_frame() -> None:
    request = _req(1)
    expected = render(
        build_model(1, 1, "billing-api", 125, "Bash", {"command": "touch notes.txt"}),
        "landscape",
        THEME,
        "en",
        NO_QUOTA,
    )
    assert ApprovalLiveView().render(SIZE, _state(request)).tobytes() == expected.tobytes()


def test_no_request_draws_the_empty_frame_at_any_size() -> None:
    view = ApprovalLiveView()
    for orientation, size in SIZES.items():
        assert (
            view.render(size, _state()).tobytes()
            == render(None, orientation, THEME, "en", NO_QUOTA).tobytes()
        )


def test_the_session_label_is_the_folder_name() -> None:
    root = RequestInfo("i", "k", "s", "/", "Bash", {"command": "ls"}, 1)
    deep = RequestInfo(
        "i", "k", "s", "/Users/dev/projects/billing-api", "Bash", {"command": "ls"}, 1
    )
    view = ApprovalLiveView()
    assert (
        view.render(SIZE, _state(deep)).tobytes()
        == render(
            build_model(1, 1, "billing-api", 1, "Bash", {"command": "ls"}),
            "landscape",
            THEME,
            "en",
            NO_QUOTA,
        ).tobytes()
    )
    assert (
        view.render(SIZE, _state(root)).tobytes()
        == render(
            build_model(1, 1, "/", 1, "Bash", {"command": "ls"}), "landscape", THEME, "en", NO_QUOTA
        ).tobytes()
    )


def test_the_keys_act_on_the_request_that_is_drawn() -> None:
    view = ApprovalLiveView()
    state = _state(_req(1), _req(2), current=2)
    view.render(SIZE, state)
    assert view.on_input("key1", state) == Decide("id2", "key2", "allow")
    assert view.on_input("key2", state) == Decide("id2", "key2", "deny")
    assert view.on_input("key3", state) == Defer("id2")


@pytest.mark.parametrize("key", ["key1", "key2", "key3"])
def test_a_key_never_acts_on_a_request_that_replaced_the_one_on_screen(key: GenericInput) -> None:
    view = ApprovalLiveView()
    a, b = _req(1), _req(2)
    view.render(SIZE, _state(a, b))  # the user is looking at A
    # A was answered at the terminal and B is now first, but nothing was drawn since
    after = _state(b)
    action = view.on_input(key, after)
    assert action in (Decide("id1", "key1", "allow"), Decide("id1", "key1", "deny"), Defer("id1"))
    assert "id2" not in repr(action) and "key2" not in repr(action)


def test_with_nothing_drawn_no_input_is_taken() -> None:
    view = ApprovalLiveView()
    state = _state(_req(1))  # a request exists, but no frame has shown it yet
    assert [view.on_input(i, state) for i in ALL_INPUTS] == [None] * 6
    view.render(SIZE, _state())  # an empty frame
    assert [view.on_input(i, state) for i in ALL_INPUTS] == [None] * 6


def test_the_knob_steps_the_cursor() -> None:
    view = ApprovalLiveView()
    state = _state(_req(1), _req(2))
    view.render(SIZE, state)
    assert view.on_input("knob_cw", state) == Step(1)
    assert view.on_input("knob_ccw", state) == Step(-1)


def test_a_press_scrolls_a_long_command_and_wraps_to_the_top() -> None:
    view = ApprovalLiveView()
    state = _state(_req(1, LONG))
    first = view.render(SIZE, state).tobytes()
    seen = [first]
    for _ in range(20):
        seen.append(_press(view, state))
        if seen[-1] == first:
            break
    assert seen[-1] == first and len(seen) >= 3  # it moved, then came back to the top
    assert len(set(seen[:-1])) == len(seen) - 1  # every page was different
    assert SCROLL_ROWS == 5


def test_a_press_on_a_command_that_fits_changes_nothing() -> None:
    view = ApprovalLiveView()
    state = _state(_req(1))
    before = view.render(SIZE, state).tobytes()
    assert _press(view, state) == before


def test_scrolling_starts_over_for_another_request() -> None:
    view = ApprovalLiveView()
    long = _state(_req(1, LONG))
    view.render(SIZE, long)
    _press(view, long)
    other = _state(_req(2, LONG))
    fresh = ApprovalLiveView().render(SIZE, other).tobytes()
    assert view.render(SIZE, other).tobytes() == fresh


def test_the_state_key_changes_with_what_changes_the_frame_and_nothing_else() -> None:
    view = ApprovalLiveView()
    base = view.state_key(_state(_req(1, age=125)))
    assert view.state_key(_state(_req(1, age=125))) == base
    assert view.state_key(_state(_req(1, age=130))) == base  # still "2m"
    assert view.state_key(_state(_req(1, age=185))) != base  # "3m"
    assert view.state_key(_state(_req(2, age=125))) != base  # another request
    assert view.state_key(_state(_req(1), _req(2))) != base  # the counter moved
    assert view.state_key(_state()) is None
    long = _state(_req(1, LONG))
    view.render(SIZE, long)
    before = view.state_key(long)
    _press(view, long)
    assert view.state_key(long) != before  # scrolling changes the frame


def test_the_state_key_is_stable_across_a_render() -> None:
    view = ApprovalLiveView()
    state = _state(_req(1, LONG))
    before = view.state_key(state)
    view.render(SIZE, state)
    assert view.state_key(state) == before  # drawing does not make it look changed


def test_the_bindings_are_allow_deny_terminal_and_the_knob() -> None:
    view = ApprovalLiveView()
    shown = view.bindings(_state(_req(1)))
    assert [(b.key, b.label, b.tone) for b in shown.keys] == [
        ("1", "ALLOW", "success"),
        ("2", "DENY", "destructive"),
        ("3", "TERMINAL", "muted"),
    ]
    assert shown.hint == "◀▶ next" and shown.hint_short == "◀▶"
    empty = view.bindings(_state())
    assert empty.keys == () and empty.hint == "◀▶ next"
    assert [b.label for b in view.bindings(_state(_req(1), loc="pt-BR")).keys] == [
        "PERMITIR",
        "NEGAR",
        "TERMINAL",
    ]


@pytest.mark.parametrize("requests", [(), (_req(1),), (_req(1, LONG),)])
def test_the_strip_on_screen_is_the_strip_the_view_reports(
    requests: tuple[RequestInfo, ...],
) -> None:
    view = ApprovalLiveView()
    state = _state(*requests)
    frame = view.render(SIZE, state)
    reported = view.bindings(state)
    blank = Image.new("RGB", SIZE, THEME.palette.background)
    top = draw_strip(
        ImageDraw.Draw(blank), THEME, SIZE, reported.keys, reported.hint, reported.hint_short
    )
    box = (0, top, SIZE[0], SIZE[1])
    assert frame.crop(box).tobytes() == blank.crop(box).tobytes()


# --- always allow (FN-12) -----------------------------------------------------------------

SUG: dict[str, object] = {
    "type": "addRules",
    "rules": [{"toolName": "Bash", "ruleContent": "pnpm test:*"}],
    "behavior": "allow",
    "destination": "localSettings",
}
DENY_RULE: dict[str, object] = {**SUG, "behavior": "deny"}


def _offering(
    n: int = 1, command: str = "touch notes.txt", suggestions: tuple[object, ...] = (SUG,)
) -> RequestInfo:
    return RequestInfo(
        f"id{n}",
        f"key{n}",
        "s1",
        "/work/billing-api",
        "Bash",
        {"command": command},
        125,
        suggestions=tuple(dict(s) if isinstance(s, dict) else s for s in suggestions),  # type: ignore[misc]
    )


def _at(t: float, *requests: RequestInfo, current: int = 1, size_loc: str = "en") -> ViewState:
    return ViewState(QueueSnapshot(tuple(requests), current), THEME, size_loc, monotonic=t)


def _open(view: ApprovalLiveView, request: RequestInfo, t: float = 100.0) -> ViewState:
    """Page to the end of the card and press once more: the confirmation is open and drawn."""
    state = _at(t, request)
    view.render(SIZE, state)
    for _ in range(20):
        if view.bindings(state).hint.endswith("always"):
            break
        assert view.on_input("knob_press", state) == Consumed()
        view.render(SIZE, state)
    assert view.on_input("knob_press", state) == Consumed()
    view.render(SIZE, state)
    assert [b.label for b in view.bindings(state).keys] == ["CONFIRM", "BACK"]
    return state


def test_the_strip_offers_always_allow_once_the_whole_card_is_on_screen() -> None:
    view = ApprovalLiveView()
    state = _at(100.0, _offering())
    view.render(SIZE, state)
    assert view.bindings(state).hint == "◀▶ next · ● always"
    assert [b.label for b in view.bindings(state).keys] == ["ALLOW", "DENY", "TERMINAL"]


def test_a_long_card_offers_it_only_at_its_end_and_the_press_there_opens_it() -> None:
    from agent_desk.core.events import input_digest

    view = ApprovalLiveView()
    request = _offering(command=LONG)
    state = _at(100.0, request)
    view.render(SIZE, state)
    hints = [view.bindings(state).hint]
    while not hints[-1].endswith("always"):
        assert view.on_input("knob_press", state) == Consumed()
        view.render(SIZE, state)
        hints.append(view.bindings(state).hint)
        assert len(hints) < 20
    assert len(hints) > 1 and all(h == "◀▶ next" for h in hints[:-1])
    assert view.on_input("knob_press", state) == Consumed()
    view.render(SIZE, state)
    assert view.on_input("key1", state) == AlwaysAllow("id1", "key1", 0, input_digest(SUG))


@pytest.mark.parametrize(
    "suggestions",
    [None, (), (DENY_RULE,), ({"type": "setMode", "mode": "bypassPermissions"},)],
)
def test_without_an_offerable_rule_the_press_only_scrolls_and_never_offers(
    suggestions: tuple[object, ...] | None,
) -> None:
    view = ApprovalLiveView()
    request = RequestInfo(
        "id1",
        "key1",
        "s1",
        "/work/billing-api",
        "Bash",
        {"command": LONG},
        1,
        suggestions=suggestions,  # type: ignore[arg-type]
    )
    state = _at(100.0, request)
    for _ in range(12):
        view.render(SIZE, state)
        assert "always" not in view.bindings(state).hint
        assert view.on_input("knob_press", state) == Consumed()
        assert [b.label for b in view.bindings(state).keys] == ["ALLOW", "DENY", "TERMINAL"]


def test_the_rule_with_a_deny_first_is_skipped_for_the_first_offerable_one() -> None:
    from agent_desk.core.events import input_digest

    view = ApprovalLiveView()
    state = _open(view, _offering(suggestions=(DENY_RULE, SUG)))
    assert view.on_input("key1", state) == AlwaysAllow("id1", "key1", 1, input_digest(SUG))


def test_the_confirmation_shows_the_rule_and_says_the_knob_cancels() -> None:
    view = ApprovalLiveView()
    state = _open(view, _offering())
    assert view.bindings(state).hint == "◀▶ cancel"
    frame = view.render(SIZE, state)
    expected = render(
        replace(
            build_model(1, 1, "billing-api", 125, "Bash", {"command": "touch notes.txt"}),
            confirming=True,
            suggestion=format_suggestion(SUG, "en"),
        ),
        "landscape",
        THEME,
        "en",
        NO_QUOTA,
    )
    assert frame.tobytes() == expected.tobytes()


def test_key1_outside_a_confirmation_is_always_a_plain_allow() -> None:
    view = ApprovalLiveView()
    state = _at(100.0, _offering())
    view.render(SIZE, state)
    assert view.on_input("key1", state) == Decide("id1", "key1", "allow")


def test_back_returns_without_deciding_and_then_key1_is_a_plain_allow() -> None:
    view = ApprovalLiveView()
    state = _open(view, _offering(command=LONG))
    assert view.on_input("key2", state) == Consumed()
    view.render(SIZE, state)
    assert [b.label for b in view.bindings(state).keys] == ["ALLOW", "DENY", "TERMINAL"]
    assert view.bindings(state).hint == "◀▶ next"  # the long card is back at its top
    assert view.on_input("key1", state) == Decide("id1", "key1", "allow")


@pytest.mark.parametrize("cancel", ["key3", "knob_press", "knob_cw", "knob_ccw"])
def test_every_other_input_cancels_without_deciding_or_moving(cancel: GenericInput) -> None:
    view = ApprovalLiveView()
    state = _open(view, _offering())
    assert view.on_input(cancel, state) == Consumed()  # no Step, no Defer
    view.render(SIZE, state)
    assert [b.label for b in view.bindings(state).keys] == ["ALLOW", "DENY", "TERMINAL"]


def test_the_confirmation_lasts_15_seconds() -> None:
    view = ApprovalLiveView()
    request = _offering()
    opened = _open(view, request, t=100.0)
    key = view.state_key(opened)
    late = _at(114.9, request)
    assert [b.label for b in view.bindings(late).keys] == ["CONFIRM", "BACK"]
    gone = _at(115.0, request)
    assert view.state_key(gone) != key  # the host draws again
    assert [b.label for b in view.bindings(gone).keys] == ["ALLOW", "DENY", "TERMINAL"]
    assert view.on_input("key1", _at(115.2, request)) == Consumed()  # before any redraw


def test_the_confirmation_does_not_follow_the_cursor_or_outlive_its_request() -> None:
    view = ApprovalLiveView()
    first, second = _offering(1), _offering(2)
    opened = _open(view, first)
    other = _at(100.0, first, second, current=2)
    assert [b.label for b in view.bindings(other).keys] == ["ALLOW", "DENY", "TERMINAL"]
    alone = _at(100.0, second)
    assert [b.label for b in view.bindings(alone).keys] == ["ALLOW", "DENY", "TERMINAL"]
    assert view.bindings(opened).keys[0].label == "CONFIRM"  # still its own while it is shown


def test_a_rule_that_changed_since_the_confirmation_opened_cannot_be_confirmed() -> None:
    view = ApprovalLiveView()
    _open(view, _offering())
    changed = _at(100.0, _offering(suggestions=({**SUG, "destination": "userSettings"},)))
    assert view.bindings(changed).keys[0].label == "ALLOW"
    view.render(SIZE, changed)
    assert view.on_input("key1", changed) == Decide("id1", "key1", "allow")


def test_a_rule_too_long_for_the_screen_cannot_be_confirmed() -> None:
    long_rule = {**SUG, "rules": [{"toolName": "Bash", "ruleContent": "x" * 2000}]}
    view = ApprovalLiveView()
    state = _open(view, _offering(suggestions=(long_rule,)))
    portrait = view.render(SIZES["portrait"], state)
    assert portrait.size == SIZES["portrait"]
    assert view.on_input("key1", state) == Consumed()


def test_the_twin_a_short_rule_on_the_same_screen_is_confirmed() -> None:
    from agent_desk.core.events import input_digest

    view = ApprovalLiveView()
    state = _open(view, _offering())
    view.render(SIZES["portrait"], state)
    assert view.on_input("key1", state) == AlwaysAllow("id1", "key1", 0, input_digest(SUG))


@pytest.mark.parametrize("mode", ["offered", "confirming"])
def test_the_strip_on_screen_is_the_strip_the_view_reports_with_always_allow(mode: str) -> None:
    view = ApprovalLiveView()
    request = _offering()
    state = _at(100.0, request) if mode == "offered" else _open(view, request)
    frame = view.render(SIZE, state)
    reported = view.bindings(state)
    blank = Image.new("RGB", SIZE, THEME.palette.background)
    top = draw_strip(
        ImageDraw.Draw(blank), THEME, SIZE, reported.keys, reported.hint, reported.hint_short
    )
    box = (0, top, SIZE[0], SIZE[1])
    assert frame.crop(box).tobytes() == blank.crop(box).tobytes()


def test_hidden_characters_in_a_command_are_made_visible() -> None:
    view = ApprovalLiveView()
    hostile = view.render(SIZE, _state(_req(1, "rm‮ -rf /\x1b[2J"))).tobytes()
    escaped = view.render(SIZE, _state(_req(1, "rm<U+202E> -rf /^[[2J"))).tobytes()
    assert hostile == escaped
