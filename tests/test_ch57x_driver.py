import asyncio
import threading

import pytest

from agent_desk.core.devices import DeviceInfo, Identity
from agent_desk.core.inputs import InputEvent
from agent_desk.inputs.ch57x import Access, Ch57xDriver, InputPermissionError
from agent_desk.inputs.ch57x.driver import (
    permission_app,
)
from agent_desk.inputs.ch57x.usages import CONSUMER_PAGE, KEYBOARD_PAGE
from tests.ch57x_helpers import PAD, PORT_B, PORT_C, TWIN, FakeBackend, FakeGuard


class Sink:
    def __init__(self) -> None:
        self.events: list[InputEvent] = []
        self.threads: set[int] = set()

    def input(self, event: InputEvent) -> None:
        self.events.append(event)
        self.threads.add(threading.get_ident())


def _driver(
    access: Access = Access.GRANTED, devices: tuple[DeviceInfo, ...] = (PAD,)
) -> tuple[Ch57xDriver, FakeBackend, Sink]:
    backend = FakeBackend(devices)
    return Ch57xDriver(backend, lambda: access, env={"TERM_PROGRAM": "Warp"}), backend, Sink()


async def _settle() -> None:
    await asyncio.sleep(0)
    await asyncio.sleep(0)


def test_a_key_press_reaches_the_sink_on_the_loop_thread() -> None:
    async def run() -> None:
        driver, backend, sink = _driver()
        driver.start(sink)
        backend.press(KEYBOARD_PAGE, 0x6E, 1.0)
        await _settle()
        assert sink.events == [InputEvent("key2", 1.0)]
        assert sink.threads == {threading.get_ident()}  # not the backend's thread
        driver.stop()

    asyncio.run(run())


def test_the_factory_map_works_through_the_driver_too() -> None:
    async def run() -> None:
        driver, backend, sink = _driver()
        driver.start(sink)
        backend.press(CONSUMER_PAGE, 0xE9, 2.0)
        await _settle()
        assert [e.input for e in sink.events] == ["knob_cw"]
        driver.stop()

    asyncio.run(run())


def test_a_release_and_a_foreign_usage_deliver_nothing_but_a_press_does() -> None:
    async def run() -> None:
        driver, backend, sink = _driver()
        driver.start(sink)
        backend.press(KEYBOARD_PAGE, 0x68, 1.0, value=0)
        backend.press(KEYBOARD_PAGE, 0x69, 1.1)
        await _settle()
        assert sink.events == []
        backend.press(KEYBOARD_PAGE, 0x68, 1.2)
        await _settle()
        assert [e.input for e in sink.events] == ["key1"]  # the pair: the path itself works
        driver.stop()

    asyncio.run(run())


def test_a_doubled_report_is_delivered_once() -> None:
    async def run() -> None:
        driver, backend, sink = _driver()
        driver.start(sink)
        backend.press(KEYBOARD_PAGE, 0x68, 1.000)
        backend.press(KEYBOARD_PAGE, 0x68, 1.010)
        backend.press(KEYBOARD_PAGE, 0x68, 1.100)
        await _settle()
        assert [e.ts for e in sink.events] == [1.000, 1.100]
        driver.stop()

    asyncio.run(run())


@pytest.mark.parametrize("access", [Access.DENIED, Access.UNKNOWN])
def test_without_the_permission_start_raises_naming_the_app_and_opens_nothing(
    access: Access,
) -> None:
    async def run() -> None:
        driver, backend, sink = _driver(access)
        with pytest.raises(InputPermissionError) as caught:
            driver.start(sink)
        assert caught.value.app == "Warp"
        assert backend.started == 0

    asyncio.run(run())


@pytest.mark.parametrize("loc", ["en", "pt-BR", "es"])
def test_the_permission_message_names_the_app_and_where_to_grant_it(loc: str) -> None:
    from agent_desk.i18n import t

    text = t("input.permissionMissing", loc, app="Warp")
    assert "Warp" in text and "{" not in text
    assert (
        ("Input Monitoring" in text)
        or ("Monitoramento de Entrada" in text)
        or ("Monitorización de entrada" in text)
    )


def test_the_app_falls_back_to_the_interpreter_when_there_is_no_terminal() -> None:
    assert permission_app({}).startswith("python")
    assert permission_app({"TERM_PROGRAM": "Warp"}) == "Warp"


def test_nothing_arrives_after_stop_even_if_it_was_already_queued() -> None:
    async def run() -> None:
        driver, backend, sink = _driver()
        driver.start(sink)
        backend.press(KEYBOARD_PAGE, 0x68, 1.0)  # queued on the loop, not yet delivered
        driver.stop()
        await _settle()
        assert sink.events == [] and backend.stopped == 1
        backend.press(KEYBOARD_PAGE, 0x68, 2.0)
        await _settle()
        assert sink.events == []

    asyncio.run(run())


def test_stop_twice_and_stop_before_start_are_safe() -> None:
    async def run() -> None:
        driver, backend, sink = _driver()
        driver.stop()
        driver.start(sink)
        driver.stop()
        driver.stop()
        assert backend.started == 1 and backend.stopped == 1

    asyncio.run(run())


def test_start_twice_opens_the_backend_once() -> None:
    async def run() -> None:
        driver, backend, sink = _driver()
        driver.start(sink)
        driver.start(sink)
        assert backend.started == 1
        driver.stop()

    asyncio.run(run())


def test_unplug_and_replug_keep_delivering_without_a_restart(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def run() -> None:
        driver, backend, sink = _driver()
        driver.start(sink)
        backend.press(KEYBOARD_PAGE, 0x68, 1.0)
        backend.unplug(PAD)
        backend.press(KEYBOARD_PAGE, 0x6F, 2.0)  # nothing is plugged in: nothing to read
        moved = DeviceInfo(7, Identity(0x1189, 0x8890, location=PORT_C))  # another port
        backend.plug(moved)
        backend.press(KEYBOARD_PAGE, 0x6E, 5.0, device=moved)
        await _settle()
        assert [e.input for e in sink.events] == ["key1", "key2"]
        driver.stop()

    with caplog.at_level("INFO", logger="agent_desk.inputs"):
        asyncio.run(run())
    assert "input device disconnected" in caplog.text
    assert "input device connected" in caplog.text


def test_a_value_after_the_loop_has_closed_is_dropped_quietly() -> None:
    made: list[tuple[Ch57xDriver, FakeBackend]] = []

    async def run() -> None:
        driver, backend, sink = _driver()
        driver.start(sink)
        made.append((driver, backend))

    asyncio.run(run())
    _, backend = made[0]
    backend.press(KEYBOARD_PAGE, 0x68, 1.0)  # the loop is closed: must not raise


def test_a_restart_forgets_the_debounce_of_the_previous_run() -> None:
    async def run() -> None:
        driver, backend, sink = _driver()
        driver.start(sink)
        backend.press(KEYBOARD_PAGE, 0x68, 1.000)
        await _settle()
        driver.stop()
        driver.start(sink)
        backend.press(KEYBOARD_PAGE, 0x68, 1.010)  # 10 ms later, but a new run
        await _settle()
        assert [e.ts for e in sink.events] == [1.000, 1.010]
        driver.stop()

    asyncio.run(run())


# --- selection and identity (FN-08) -------------------------------------------------------


def _keys(sink: Sink) -> list[str]:
    return [e.input for e in sink.events]


def test_with_no_selection_the_only_pad_is_listened_to() -> None:
    async def run() -> None:
        driver, backend, sink = _driver()
        driver.start(sink)
        backend.press(KEYBOARD_PAGE, 0x68, 1.0)
        await _settle()
        assert _keys(sink) == ["key1"]
        driver.stop()

    asyncio.run(run())


def test_with_no_selection_two_identical_pads_are_both_ignored(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def run() -> None:
        driver, backend, sink = _driver(devices=(PAD, TWIN))
        driver.start(sink)
        backend.press(KEYBOARD_PAGE, 0x68, 1.0)
        backend.press(KEYBOARD_PAGE, 0x6E, 2.0, device=TWIN)
        await _settle()
        assert sink.events == []
        backend.unplug(TWIN)  # one pad again: it is the one
        backend.press(KEYBOARD_PAGE, 0x6E, 3.0)
        await _settle()
        assert _keys(sink) == ["key2"]
        driver.stop()

    with caplog.at_level("WARNING", logger="agent_desk.inputs"):
        asyncio.run(run())
    assert caplog.text.count("listening to neither") == 1


def test_a_second_identical_pad_plugged_in_later_never_delivers() -> None:
    async def run() -> None:
        driver, backend, sink = _driver()
        driver.start(sink)
        driver.select(PAD.identity)
        backend.plug(TWIN)
        backend.press(KEYBOARD_PAGE, 0x68, 1.0, device=TWIN)
        backend.press(KEYBOARD_PAGE, 0x6E, 2.0)
        await _settle()
        assert _keys(sink) == ["key2"]  # the selected one, told apart by its location
        driver.stop()

    asyncio.run(run())


def test_a_pad_of_another_model_never_delivers() -> None:
    async def run() -> None:
        other = DeviceInfo(9, Identity(0x1189, 0x8891, location=PORT_B))
        driver, backend, sink = _driver(devices=(PAD, other))
        driver.start(sink)
        driver.select(Identity(0x1189, 0x8890))
        backend.press(KEYBOARD_PAGE, 0x68, 1.0, device=other)
        backend.press(KEYBOARD_PAGE, 0x6E, 2.0)
        await _settle()
        assert _keys(sink) == ["key2"]
        driver.stop()

    asyncio.run(run())


def test_the_selected_pad_unplugged_and_replugged_on_another_port_delivers_again() -> None:
    async def run() -> None:
        driver, backend, sink = _driver()
        driver.start(sink)
        driver.select(Identity(0x1189, 0x8890))  # what a config with one pad stores
        backend.unplug(PAD)
        moved = DeviceInfo(3, Identity(0x1189, 0x8890, location=PORT_B))
        backend.plug(moved)
        backend.press(KEYBOARD_PAGE, 0x68, 1.0, device=moved)
        await _settle()
        assert _keys(sink) == ["key1"]
        driver.stop()

    asyncio.run(run())


def test_selecting_another_identity_switches_live() -> None:
    async def run() -> None:
        driver, backend, sink = _driver(devices=(PAD, TWIN))
        driver.start(sink)
        driver.select(PAD.identity)
        backend.press(KEYBOARD_PAGE, 0x68, 1.0)
        backend.press(KEYBOARD_PAGE, 0x6E, 2.0, device=TWIN)
        await _settle()
        driver.select(TWIN.identity)
        backend.press(KEYBOARD_PAGE, 0x68, 3.0)
        backend.press(KEYBOARD_PAGE, 0x6F, 4.0, device=TWIN)
        await _settle()
        assert _keys(sink) == ["key1", "key3"]
        driver.stop()

    asyncio.run(run())


def test_a_selection_that_matches_nothing_listens_to_nothing() -> None:
    async def run() -> None:
        driver, backend, sink = _driver()
        driver.start(sink)
        driver.select(Identity(0x1189, 0x8891))
        backend.press(KEYBOARD_PAGE, 0x68, 1.0)
        await _settle()
        assert sink.events == []
        driver.select(None)  # back to "the only pad"
        backend.press(KEYBOARD_PAGE, 0x68, 2.0)
        await _settle()
        assert _keys(sink) == ["key1"]
        driver.stop()

    asyncio.run(run())


def test_a_value_from_an_unknown_device_is_dropped() -> None:
    async def run() -> None:
        driver, backend, sink = _driver()
        driver.start(sink)
        backend.press(KEYBOARD_PAGE, 0x68, 1.0, device=DeviceInfo(99, PAD.identity))
        await _settle()
        assert sink.events == []
        driver.stop()

    asyncio.run(run())


def test_a_selection_made_before_start_is_kept() -> None:
    async def run() -> None:
        driver, backend, sink = _driver(devices=(PAD, TWIN))
        driver.select(TWIN.identity)
        driver.start(sink)
        backend.press(KEYBOARD_PAGE, 0x68, 1.0)
        backend.press(KEYBOARD_PAGE, 0x6E, 2.0, device=TWIN)
        await _settle()
        assert _keys(sink) == ["key2"]
        driver.stop()

    asyncio.run(run())


def test_candidates_list_the_pads_and_mark_the_selected_one() -> None:
    driver, _, _ = _driver(devices=(PAD, TWIN))
    found = driver.candidates(TWIN.identity)
    assert [(c.identity, c.status, c.note) for c in found] == [
        (PAD.identity, "available", "devices.note.ambiguous"),
        (TWIN.identity, "selected", None),
    ]
    assert {(c.driver, c.role, c.name) for c in found} == {("ch57x", "pad", "CH57x")}


def test_candidates_without_a_selection_are_available() -> None:
    driver, _, _ = _driver()
    [only] = driver.candidates(None)
    assert (only.status, only.note) == ("available", None)


def test_candidates_keep_the_name_the_device_gives() -> None:
    named = DeviceInfo(1, PAD.identity, "Macro Pad")
    driver, _, _ = _driver(devices=(named,))
    assert driver.candidates(None)[0].name == "Macro Pad"


@pytest.mark.parametrize("access", [Access.DENIED, Access.UNKNOWN])
def test_candidates_without_the_permission_are_unsupported(access: Access) -> None:
    driver, _, _ = _driver(access)
    [only] = driver.candidates(PAD.identity)
    assert (only.status, only.note) == ("unsupported", "devices.note.permission")


def test_candidates_start_nothing() -> None:
    driver, backend, _ = _driver()
    driver.candidates(None)
    assert backend.started == 0


# --- asking for the permission (the run-at-login service) ------------------------------------


def _asking(access: Access, answer: bool) -> tuple[Ch57xDriver, FakeBackend, Sink, list[int]]:
    backend = FakeBackend((PAD,))
    asked: list[int] = []

    def request() -> bool:
        asked.append(1)
        return answer

    driver = Ch57xDriver(backend, lambda: access, env={}, request_access=request)
    return driver, backend, Sink(), asked


def test_an_unasked_permission_is_requested_once_and_a_grant_starts_the_pad() -> None:
    async def run() -> None:
        driver, backend, sink, asked = _asking(Access.UNKNOWN, True)
        driver.start(sink)
        assert asked == [1] and backend.started == 1

    asyncio.run(run())


def test_a_refused_request_raises_with_unknown_and_opens_nothing() -> None:
    async def run() -> None:
        driver, backend, sink, asked = _asking(Access.UNKNOWN, False)
        with pytest.raises(InputPermissionError) as caught:
            driver.start(sink)
        assert caught.value.access is Access.UNKNOWN
        assert asked == [1] and backend.started == 0

    asyncio.run(run())


@pytest.mark.parametrize("access", [Access.DENIED, Access.GRANTED])
def test_a_permission_already_decided_is_never_requested(access: Access) -> None:
    async def run() -> None:
        driver, _backend, sink, asked = _asking(access, True)
        if access is Access.DENIED:
            with pytest.raises(InputPermissionError) as caught:
                driver.start(sink)
            assert caught.value.access is Access.DENIED
        else:
            driver.start(sink)
        assert asked == []

    asyncio.run(run())


def test_without_a_requester_unknown_still_raises_as_before() -> None:
    async def run() -> None:
        driver, backend, sink = _driver(Access.UNKNOWN)
        with pytest.raises(InputPermissionError) as caught:
            driver.start(sink)
        assert caught.value.access is Access.UNKNOWN and backend.started == 0

    asyncio.run(run())


def test_the_permission_error_pickles_with_both_fields() -> None:
    import pickle

    error = pickle.loads(pickle.dumps(InputPermissionError("python3.14", Access.UNKNOWN)))
    assert (error.app, error.access) == ("python3.14", Access.UNKNOWN)
    assert InputPermissionError("Warp").access is Access.DENIED


# --- keeping the keys from the app in focus ---------------------------------------------------


def _guarded(
    *devices: DeviceInfo, fail: bool = False
) -> tuple[Ch57xDriver, FakeBackend, Sink, FakeGuard]:
    backend, guard = FakeBackend(devices), FakeGuard(fail)
    driver = Ch57xDriver(backend, lambda: Access.GRANTED, env={}, guard=guard)
    return driver, backend, Sink(), guard


def test_the_only_pad_is_blocked_and_released_once_on_stop() -> None:
    async def run() -> None:
        driver, _, sink, guard = _guarded(PAD)
        driver.start(sink)
        await _settle()
        assert guard.calls == [PAD.identity]
        driver.stop()
        driver.stop()
        assert guard.calls == [PAD.identity, "close"]

    asyncio.run(run())


def test_a_replugged_pad_is_blocked_again_without_a_restart() -> None:
    async def run() -> None:
        driver, backend, sink, guard = _guarded(PAD)
        driver.start(sink)
        await _settle()
        backend.unplug(PAD)
        backend.plug(PAD)
        await _settle()
        assert guard.calls == [PAD.identity, "clear", PAD.identity]
        driver.stop()

    asyncio.run(run())


def test_a_pad_that_reconnects_before_its_removal_is_seen_is_blocked_again() -> None:
    async def run() -> None:
        driver, backend, sink, guard = _guarded(PAD)
        driver.start(sink)
        backend.plug(PAD)
        await _settle()
        assert guard.calls == [PAD.identity, PAD.identity]
        driver.stop()

    asyncio.run(run())


def test_only_the_selected_one_of_two_pads_is_blocked() -> None:
    async def run() -> None:
        driver, backend, sink, guard = _guarded(PAD, TWIN)
        driver.select(PAD.identity)
        driver.start(sink)
        await _settle()
        backend.unplug(TWIN)
        backend.plug(TWIN)
        await _settle()
        assert guard.calls == [PAD.identity]
        driver.select(TWIN.identity)
        assert guard.calls == [PAD.identity, TWIN.identity]
        driver.stop()

    asyncio.run(run())


def test_a_second_pad_with_no_selection_releases_the_first() -> None:
    async def run() -> None:
        driver, backend, sink, guard = _guarded(PAD)
        driver.start(sink)
        backend.plug(TWIN)
        await _settle()
        assert guard.calls == [PAD.identity, "clear"]
        driver.stop()

    asyncio.run(run())


def test_a_device_that_is_not_the_selected_pad_is_never_blocked() -> None:
    async def run() -> None:
        driver, _, sink, guard = _guarded(DeviceInfo(9, Identity(0x05AC, 0x0250)))
        driver.select(PAD.identity)
        driver.start(sink)
        await _settle()
        assert guard.calls == []
        driver.stop()

    asyncio.run(run())


def test_nothing_is_blocked_after_stop() -> None:
    async def run() -> None:
        driver, _, sink, guard = _guarded(PAD, TWIN)
        driver.start(sink)  # the attaches are still queued on the loop
        driver.stop()
        await _settle()
        driver.select(PAD.identity)
        assert guard.calls == ["close"]

    asyncio.run(run())


def test_a_guard_that_fails_does_not_stop_the_keys() -> None:
    async def run() -> None:
        driver, backend, sink, guard = _guarded(PAD, fail=True)
        driver.start(sink)
        backend.press(KEYBOARD_PAGE, 0x68, 1.0)
        await _settle()
        assert guard.calls == [PAD.identity]
        assert _keys(sink) == ["key1"]
        driver.stop()

    asyncio.run(run())
