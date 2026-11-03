import asyncio
import threading
from collections.abc import Callable

import pytest

from agent_desk.core.inputs import InputEvent
from agent_desk.inputs.ch57x import Access, Ch57xDriver, InputPermissionError
from agent_desk.inputs.ch57x.driver import ValueHandler, permission_app
from agent_desk.inputs.ch57x.usages import CONSUMER_PAGE, KEYBOARD_PAGE


class FakeBackend:
    """Stands in for IOKit: tests push values from a thread of their own, like the real one."""

    def __init__(self) -> None:
        self.on_value: ValueHandler | None = None
        self.on_attach: Callable[[], None] | None = None
        self.on_detach: Callable[[], None] | None = None
        self.started = 0
        self.stopped = 0

    def start(
        self,
        on_value: ValueHandler,
        on_attach: Callable[[], None],
        on_detach: Callable[[], None],
    ) -> None:
        self.on_value, self.on_attach, self.on_detach = on_value, on_attach, on_detach
        self.started += 1

    def stop(self) -> None:
        self.stopped += 1

    def press(self, page: int, usage: int, ts: float, value: int = 1) -> None:
        assert self.on_value is not None
        errors: list[BaseException] = []

        def call() -> None:
            assert self.on_value is not None
            try:
                self.on_value(page, usage, value, ts)
            except BaseException as exc:  # a thread would swallow it and the test would pass
                errors.append(exc)

        t = threading.Thread(target=call)
        t.start()
        t.join()
        if errors:
            raise errors[0]


class Sink:
    def __init__(self) -> None:
        self.events: list[InputEvent] = []
        self.threads: set[int] = set()

    def input(self, event: InputEvent) -> None:
        self.events.append(event)
        self.threads.add(threading.get_ident())


def _driver(access: Access = Access.GRANTED) -> tuple[Ch57xDriver, FakeBackend, Sink]:
    backend = FakeBackend()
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
        assert backend.on_detach is not None and backend.on_attach is not None
        backend.on_detach()
        backend.on_attach()
        backend.press(KEYBOARD_PAGE, 0x6E, 5.0)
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
