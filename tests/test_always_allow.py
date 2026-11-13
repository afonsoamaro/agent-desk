"""Always allow: a permanent rule takes two different inputs on a frame a display accepted, and it
can only be a rule Claude Code suggested for that very request.

The host part is driven by a `StubView` that returns whatever action the test wants, so each host
defence (the screen, the provenance, the copy) is tested on its own. The view part drives the real
approval view through every short input sequence.
"""

import logging
from collections.abc import Hashable
from pathlib import Path

import pytest
from PIL import Image

from agent_desk.core.events import Event, input_digest
from agent_desk.core.inputs import GenericInput
from agent_desk.daemon.broker import Pending
from agent_desk.views.contract import AlwaysAllow, Decide, ViewState, with_knob_hint
from agent_desk.views.strip import Binding
from tests.host_helpers import MARKER, Rig, StubView, _run, _settle

RULE_MARKER = "RULE-CONTENT-777"
SUGGESTION: dict[str, object] = {
    "type": "addRules",
    "rules": [{"toolName": "Bash", "ruleContent": f"pnpm test:* {RULE_MARKER}"}],
    "behavior": "allow",
    "destination": "localSettings",
}
MODE: dict[str, object] = {"type": "setMode", "mode": "acceptEdits", "destination": "session"}
DIGEST = input_digest(SUGGESTION)


def _event(
    n: int = 0,
    command: str = f"pnpm test {MARKER}",
    suggestions: list[dict[str, object]] | None = None,
    *,
    none: bool = False,
) -> Event:
    return Event(
        "permission_requested",
        "claude-code",
        f"s{n}",
        "/work/billing-api",
        "2026-01-02T03:04:05Z",
        request_key=f"s{n}:Bash:k{n}",
        tool_name="Bash",
        tool_input={"command": command},
        suggestions=None if none else [SUGGESTION, MODE] if suggestions is None else suggestions,
    )


def _sent(pending: Pending) -> list[dict[str, object]] | None:
    assert pending.future.done()
    decision = pending.future.result()
    assert decision is not None
    return decision.updated_permissions


# --- the host, driven by a stub view ------------------------------------------------------


class QueueStub(StubView):
    """A stub whose frame changes with the request on screen, like a real view's."""

    def state_key(self, state: ViewState) -> Hashable:
        shown = state.queue.shown
        return (super().state_key(state), None if shown is None else shown.id)


def _stub_rig(tmp_path: Path) -> tuple[Rig, QueueStub]:
    view = QueueStub(focus=True)
    return Rig(tmp_path, {"stub": view}), view


def test_a_matching_always_allow_sends_the_brokers_copy_of_the_suggestion(
    tmp_path: Path,
) -> None:
    async def body() -> None:
        rig, view = _stub_rig(tmp_path)
        p = rig.queue.add(_event())
        await _settle()
        rig.host.refresh()
        view.action = AlwaysAllow(p.id, p.request_key, 0, DIGEST)
        rig.press("key1")
        assert _sent(p) == [SUGGESTION]
        assert _sent(p)[0] is not p.event.suggestions[0]  # type: ignore[index]  # a copy

    _run(body)


@pytest.mark.parametrize(
    "wrong",
    [
        lambda p: AlwaysAllow(p.id, p.request_key, 0, "0" * 16),  # wrong digest
        lambda p: AlwaysAllow(p.id, p.request_key, 1, DIGEST),  # the digest of another entry
        lambda p: AlwaysAllow(p.id, p.request_key, 2, DIGEST),  # out of range
        lambda p: AlwaysAllow(p.id, p.request_key, -1, DIGEST),  # negative
        # a bool is not an index, even when the digest matches the entry it would point at
        lambda p: AlwaysAllow(p.id, p.request_key, False, DIGEST),
        lambda p: AlwaysAllow(p.id, p.request_key, True, input_digest(MODE)),
        lambda p: AlwaysAllow(p.id, "s9:Bash:k9", 0, DIGEST),  # another key
        lambda p: AlwaysAllow("ghost", p.request_key, 0, DIGEST),  # another request
    ],
)
def test_an_always_allow_that_does_not_match_the_brokers_request_decides_nothing(
    tmp_path: Path, wrong: object, caplog: pytest.LogCaptureFixture
) -> None:
    async def body() -> None:
        rig, view = _stub_rig(tmp_path)
        p = rig.queue.add(_event())
        await _settle()
        rig.host.refresh()
        view.action = wrong(p)  # type: ignore[operator]
        rig.press("key1")
        assert not p.future.done()

    with caplog.at_level(logging.INFO, logger="agent_desk.host"):
        _run(body)
    assert (
        "always allow refused: not a suggestion of that request" in caplog.text
        or "decision refused: no display shows that request" in caplog.text
    )
    assert RULE_MARKER not in caplog.text and DIGEST not in caplog.text


def test_a_request_without_suggestions_cannot_be_always_allowed(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async def body() -> None:
        rig, view = _stub_rig(tmp_path)
        p = rig.queue.add(_event(none=True))
        await _settle()
        rig.host.refresh()
        view.action = AlwaysAllow(p.id, p.request_key, 0, DIGEST)
        rig.press("key1")
        assert not p.future.done()

    with caplog.at_level(logging.INFO, logger="agent_desk.host"):
        _run(body)
    assert "always allow refused" in caplog.text


@pytest.mark.parametrize(
    "entry",
    [
        {"type": "setMode", "mode": "bypassPermissions", "destination": "session"},
        {**SUGGESTION, "behavior": "deny"},
    ],
)
def test_a_suggested_rule_that_is_not_offerable_is_refused_by_the_host(
    tmp_path: Path, entry: dict[str, object], caplog: pytest.LogCaptureFixture
) -> None:
    async def body() -> None:
        rig, view = _stub_rig(tmp_path)
        p = rig.queue.add(_event(suggestions=[entry]))
        await _settle()
        rig.host.refresh()
        view.action = AlwaysAllow(p.id, p.request_key, 0, input_digest(entry))  # digest matches
        rig.press("key1")
        assert not p.future.done()

    with caplog.at_level(logging.INFO, logger="agent_desk.host"):
        _run(body)
    assert "always allow refused" in caplog.text


class _Mutating(QueueStub):
    """Changes the suggestion it was given, then asks for the original by digest."""

    def render(self, size: tuple[int, int], state: ViewState) -> Image.Image:
        shown = state.queue.shown
        if shown is not None and shown.suggestions:
            rules = shown.suggestions[0]["rules"]
            assert isinstance(rules, list)
            rules[0]["ruleContent"] = "*"  # widen it to everything
            shown.suggestions[0]["destination"] = "userSettings"
        return super().render(size, state)


def test_a_view_that_changes_the_suggestion_it_was_given_changes_nothing_that_is_sent(
    tmp_path: Path,
) -> None:
    async def body() -> None:
        view = _Mutating(focus=True)
        rig = Rig(tmp_path, {"stub": view})
        p = rig.queue.add(_event())
        await _settle()
        rig.host.refresh()
        view.action = AlwaysAllow(p.id, p.request_key, 0, DIGEST)
        rig.press("key1")
        assert _sent(p) == [SUGGESTION]
        assert p.event.suggestions == [SUGGESTION, MODE]

    _run(body)


def test_the_view_sees_the_suggestions_and_the_hosts_clock(tmp_path: Path) -> None:
    seen: list[ViewState] = []

    class Watching(QueueStub):
        def render(self, size: tuple[int, int], state: ViewState) -> Image.Image:
            seen.append(state)
            return super().render(size, state)

    async def body() -> None:
        rig = Rig(tmp_path, {"stub": Watching(focus=True)})
        rig.queue.add(_event())
        await _settle()
        rig.host.refresh()
        shown = seen[-1].queue.shown
        assert shown is not None and shown.suggestions == (SUGGESTION, MODE)
        assert seen[-1].monotonic == rig.clock[0]

    _run(body)


def test_an_always_allow_whose_frame_no_display_accepted_is_refused(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async def body() -> None:
        rig, view = _stub_rig(tmp_path)
        p = rig.queue.add(_event())
        await _settle()
        rig.display.fail = True
        view.key, view.patch = 1, 10  # a new frame, different on screen, which the display refuses
        rig.host.refresh()
        view.action = AlwaysAllow(p.id, p.request_key, 0, DIGEST)
        rig.press("key1")
        assert not p.future.done()

    with caplog.at_level(logging.INFO, logger="agent_desk.host"):
        _run(body)
    assert "decision refused: no display shows that request" in caplog.text


CONFIRM = with_knob_hint((Binding("1", "CONFIRM", "success"), Binding("2", "BACK", "muted")), "en")


@pytest.mark.parametrize("action", ["decide", "always"])
def test_an_action_on_keys_the_screen_does_not_show_is_refused(tmp_path: Path, action: str) -> None:
    """The view reports CONFIRM while the display still shows ALLOW (or the reverse): key 1 means
    something different on the screen than in the view, so nothing is decided."""

    async def body() -> None:
        rig, view = _stub_rig(tmp_path)
        p = rig.queue.add(_event())
        await _settle()
        rig.host.refresh()  # the display shows the default strip
        view.keys = CONFIRM  # the view now reports another strip, not yet drawn
        view.action = (
            Decide(p.id, p.request_key, "allow")
            if action == "decide"
            else AlwaysAllow(p.id, p.request_key, 0, DIGEST)
        )
        rig.press("key1")
        assert not p.future.done()

    _run(body)


@pytest.mark.parametrize("action", ["decide", "always"])
def test_the_twin_an_action_on_the_keys_on_screen_is_taken(tmp_path: Path, action: str) -> None:
    async def body() -> None:
        rig, view = _stub_rig(tmp_path)
        p = rig.queue.add(_event())
        await _settle()
        view.keys = CONFIRM
        view.key = 1
        rig.host.refresh()  # drawn and accepted with the CONFIRM strip
        view.action = (
            Decide(p.id, p.request_key, "allow")
            if action == "decide"
            else AlwaysAllow(p.id, p.request_key, 0, DIGEST)
        )
        rig.press("key1")
        assert p.future.done()

    _run(body)


def test_a_view_whose_bindings_fail_on_input_is_disabled_and_decides_nothing(
    tmp_path: Path,
) -> None:
    async def body() -> None:
        rig, view = _stub_rig(tmp_path)
        p = rig.queue.add(_event())
        await _settle()
        rig.host.refresh()
        view.action = AlwaysAllow(p.id, p.request_key, 0, DIGEST)
        view.fail_in = {"bindings"}
        rig.press("key1")
        assert not p.future.done()
        assert "stub" in rig.host.disabled
        assert view.inputs == []  # the input never reached the view

    _run(body)


def test_the_log_of_an_always_allow_names_the_rule_and_never_the_command_or_its_content(
    tmp_path: Path,
) -> None:
    async def body() -> None:
        rig, view = _stub_rig(tmp_path)
        p, q = rig.queue.add(_event(0)), rig.queue.add(_event(1))
        await _settle()
        rig.host.refresh()
        view.action = AlwaysAllow(p.id, p.request_key, 0, DIGEST)
        rig.press("key1")
        await _settle()
        rig.host.refresh()
        view.action = Decide(q.id, q.request_key, "allow")
        rig.press("key1")
        first, second = rig.log()
        assert (first["decision"], first["by"], first["reason"]) == (
            "always_allow",
            "console",
            "decided",
        )
        rule = first["rule"]
        assert isinstance(rule, dict)
        assert rule["tools"] == ["Bash"] and rule["digest"] == DIGEST
        assert rule["destination"] == "localSettings"
        assert (second["decision"], second["rule"]) == ("allow", None)
        text = (tmp_path / "data" / "decisions-2026-05.jsonl").read_text()
        assert MARKER not in text and RULE_MARKER not in text and "ruleContent" not in text

    _run(body)


# --- the real approval view, every short sequence -----------------------------------------

INPUTS: tuple[GenericInput, ...] = ("key1", "key2", "key3", "knob_press", "knob_cw", "knob_ccw")
LONG = "\n".join(f"echo step {n} {MARKER}" for n in range(30))


def _outcome(pending: Pending) -> str | None:
    """How the request ended: `always`, `allow`, `deny`, `pass`, or None while it waits."""
    if not pending.future.done():
        return None
    decision = pending.future.result()
    if decision is None:
        return "pass"
    if decision.updated_permissions is not None:
        assert decision.updated_permissions == [SUGGESTION]  # exactly the suggested entry
        return "always"
    return decision.behavior


def _oracle(sequence: tuple[GenericInput, ...], offered: bool) -> str | None:
    """What a short command (the whole card fits, so the knob press offers at once) must give."""
    confirming = False
    for item in sequence:
        if confirming:
            confirming = False
            if item == "key1":
                return "always"
            continue
        if item == "key1":
            return "allow"
        if item == "key2":
            return "deny"
        if item == "key3":
            return "pass"
        if item == "knob_press" and offered:
            confirming = True
    return None


async def _real_rig(tmp_path: Path, event: Event) -> tuple[Rig, Pending]:
    rig = Rig(tmp_path)
    pending = rig.queue.add(event)
    await _settle()
    return rig, pending


@pytest.mark.parametrize("command", ["touch notes.txt", LONG], ids=["short", "long"])
@pytest.mark.parametrize("item", INPUTS)
def test_every_input_sequence_of_length_one_never_sends_a_rule(
    tmp_path: Path, item: GenericInput, command: str
) -> None:
    expected = {"key1": "allow", "key2": "deny", "key3": "pass"}.get(item)

    async def body() -> None:
        rig, p = await _real_rig(tmp_path, _event(command=command))
        rig.press(item)
        outcome = _outcome(p)
        assert outcome != "always"
        assert outcome == expected

    _run(body)


SEQUENCES = [(a, b) for a in INPUTS for b in INPUTS] + [
    (a, b, c) for a in INPUTS for b in INPUTS for c in INPUTS
]


def test_every_sequence_of_two_and_three_inputs_matches_the_oracle(tmp_path: Path) -> None:
    async def body() -> None:
        seen: set[str | None] = set()
        for n, sequence in enumerate(SEQUENCES):
            rig, p = await _real_rig(tmp_path / str(n), _event(command="touch notes.txt"))
            for item in sequence:
                rig.press(item)
            assert _outcome(p) == _oracle(sequence, offered=True), sequence
            seen.add(_outcome(p))
        assert len(SEQUENCES) == 36 + 216
        assert {"always", "allow", "deny", "pass", None} <= seen  # the twin is in the run

    _run(body)


@pytest.mark.parametrize(
    "suggestions",
    ["null", "empty", "deny-only"],
)
def test_without_an_offerable_rule_no_sequence_sends_one(tmp_path: Path, suggestions: str) -> None:
    async def body() -> None:
        for n, sequence in enumerate(SEQUENCES):
            if suggestions == "null":
                event = _event(command="touch notes.txt", none=True)
            elif suggestions == "empty":
                event = _event(command="touch notes.txt", suggestions=[])
            else:
                event = _event(
                    command="touch notes.txt", suggestions=[{**SUGGESTION, "behavior": "deny"}]
                )
            rig, p = await _real_rig(tmp_path / str(n), event)
            for item in sequence:
                rig.press(item)
            assert _outcome(p) == _oracle(sequence, offered=False), sequence

    _run(body)


def test_on_a_long_command_key1_is_a_plain_allow_at_every_scroll_position(tmp_path: Path) -> None:
    async def body() -> None:
        positions = 0
        while True:
            rig, p = await _real_rig(tmp_path / str(positions), _event(command=LONG))
            for _ in range(positions):
                rig.press("knob_press")
            bindings = rig.host.bindings()
            assert bindings is not None
            at_end = bindings.hint.endswith("always")
            rig.press("key1")
            assert _outcome(p) == "allow", positions
            if at_end:
                break
            positions += 1
            assert positions < 20
        assert positions > 1  # the command really scrolled
        rig, p = await _real_rig(tmp_path / "end", _event(command=LONG))
        for _ in range(positions + 1):
            rig.press("knob_press")  # the last one opens the confirmation
        rig.press("key1")
        assert _outcome(p) == "always"

    _run(body)


@pytest.mark.parametrize("offset", [0.0, 0.09, 0.149, 0.299])
def test_key1_too_soon_after_the_confirmation_appeared_does_nothing(
    tmp_path: Path, offset: float
) -> None:
    async def body() -> None:
        rig, p = await _real_rig(tmp_path, _event())
        rig.press("knob_press")
        rig.press("key1", after=offset)
        assert _outcome(p) is None
        rig.press("key1", after=1.0)  # the confirmation was still open
        assert _outcome(p) == "always"

    _run(body)


def test_a_held_knob_press_opens_the_confirmation_once_and_decides_nothing(
    tmp_path: Path,
) -> None:
    async def body() -> None:
        rig, p = await _real_rig(tmp_path, _event())
        rig.press("knob_press")
        for _ in range(9):
            rig.press("knob_press", after=0.09)
        assert _outcome(p) is None
        bindings = rig.host.bindings()
        assert bindings is not None and bindings.keys[0].label == "CONFIRM"
        rig.press("key2")
        assert _outcome(p) is None
        bindings = rig.host.bindings()
        assert bindings is not None and bindings.keys[0].label == "ALLOW"

    _run(body)


def test_back_then_key1_is_a_plain_allow(tmp_path: Path) -> None:
    async def body() -> None:
        rig, p = await _real_rig(tmp_path, _event())
        rig.press("knob_press")
        rig.press("key2")
        assert _outcome(p) is None and rig.queue.count() == 1
        rig.press("key1")
        assert _outcome(p) == "allow"

    _run(body)


@pytest.mark.parametrize("cancel", ["key3", "knob_press", "knob_cw", "knob_ccw"])
def test_cancel_decides_nothing_and_does_not_move_the_cursor(
    tmp_path: Path, cancel: GenericInput
) -> None:
    async def body() -> None:
        rig = Rig(tmp_path)
        p, q = rig.queue.add(_event(0)), rig.queue.add(_event(1))
        await _settle()
        rig.press("knob_press")
        rig.press(cancel)
        assert _outcome(p) is None and _outcome(q) is None
        assert rig.queue.index() == 1
        bindings = rig.host.bindings()
        assert bindings is not None and bindings.keys[0].label == "ALLOW"

    _run(body)


def test_the_confirmation_times_out_after_15_seconds(tmp_path: Path) -> None:
    async def body() -> None:
        rig, p = await _real_rig(tmp_path, _event())
        rig.press("knob_press")
        opened = rig.clock[0]
        rig.clock[0] = opened + 14.9
        rig.host.refresh()
        bindings = rig.host.bindings()
        assert bindings is not None and bindings.keys[0].label == "CONFIRM"
        rig.clock[0] = opened + 15.0
        rig.host.refresh()
        bindings = rig.host.bindings()
        assert bindings is not None and bindings.keys[0].label == "ALLOW"
        assert _outcome(p) is None

    _run(body)


def test_key1_after_the_timeout_but_before_a_redraw_only_cancels(tmp_path: Path) -> None:
    async def body() -> None:
        rig, p = await _real_rig(tmp_path, _event())
        rig.press("knob_press")
        rig.press("key1", after=15.2)  # no refresh in between: the screen still shows CONFIRM
        assert _outcome(p) is None

    _run(body)


def test_a_confirmation_no_display_accepted_cannot_be_confirmed(tmp_path: Path) -> None:
    async def body() -> None:
        rig, p = await _real_rig(tmp_path, _event())
        rig.display.fail = True
        rig.press("knob_press")
        rig.press("key1")
        assert _outcome(p) is None

    _run(body)


def test_after_back_no_display_accepted_the_old_confirmation_cannot_decide(
    tmp_path: Path,
) -> None:
    async def body() -> None:
        rig, p = await _real_rig(tmp_path, _event())
        rig.press("knob_press")
        rig.display.fail = True
        rig.press("key2")  # back, but the display still shows the confirmation
        rig.press("key1")
        assert _outcome(p) is None

    _run(body)
