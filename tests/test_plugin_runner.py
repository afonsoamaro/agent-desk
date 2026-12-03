"""The plugin runner: calls that return, raise, overrun, block their thread, outlive the loop."""

import asyncio
import threading
import time
from collections.abc import Callable, Coroutine, Iterator

import pytest

from agent_desk.daemon.plugin_runner import Busy, Ok, PluginRunner, Raised, TimedOut


@pytest.fixture
def runner() -> Iterator[PluginRunner]:
    created = PluginRunner("test")
    created.start_thread()
    yield created
    created.shutdown()


def _run(body: Callable[[], Coroutine[object, object, None]]) -> None:
    asyncio.run(body())


async def _heartbeat(stop: asyncio.Event, lags: list[float]) -> None:
    last = time.perf_counter()
    while not stop.is_set():
        await asyncio.sleep(0.01)
        now = time.perf_counter()
        lags.append(now - last - 0.01)
        last = now


async def _until_idle(runner: PluginRunner, limit: float = 5.0) -> None:
    deadline = time.monotonic() + limit
    while runner.busy and time.monotonic() < deadline:
        await asyncio.sleep(0.01)


def test_a_call_returns_its_value(runner: PluginRunner) -> None:
    async def answer() -> int:
        await asyncio.sleep(0)
        return 42

    async def body() -> None:
        assert await runner.call(answer, 1.0) == Ok(42)
        assert not runner.busy

    _run(body)


def test_a_call_runs_on_the_plugin_thread(runner: PluginRunner) -> None:
    async def where() -> str:
        return threading.current_thread().name

    async def body() -> None:
        assert await runner.call(where, 1.0) == Ok("agent-desk-plugin-test")

    _run(body)


def test_a_plain_function_is_called_on_the_plugin_thread(runner: PluginRunner) -> None:
    async def body() -> None:
        assert await runner.call_sync(lambda: threading.current_thread().name, 1.0) == Ok(
            "agent-desk-plugin-test"
        )

    _run(body)


def test_a_raise_becomes_its_class_name_only(runner: PluginRunner) -> None:
    async def boom() -> None:
        raise ValueError("secret detail /Users/someone")

    async def body() -> None:
        result = await runner.call(boom, 1.0)
        assert result == Raised("ValueError")
        assert "secret" not in repr(result)

    _run(body)


@pytest.mark.parametrize("error", [SystemExit, KeyboardInterrupt])
def test_an_exit_from_a_plugin_is_a_raise_and_the_loop_survives(
    runner: PluginRunner, error: type[BaseException]
) -> None:
    async def leave() -> None:
        raise error

    async def fine() -> str:
        return "still here"

    async def body() -> None:
        assert await runner.call(leave, 1.0) == Raised(error.__name__)
        await _until_idle(runner)
        assert await runner.call(fine, 1.0) == Ok("still here")

    _run(body)


def test_an_async_overrun_times_out_and_the_call_is_cancelled(runner: PluginRunner) -> None:
    seen: list[str] = []

    async def slow() -> None:
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            seen.append("cancelled")
            raise

    async def body() -> None:
        started = time.monotonic()
        assert await runner.call(slow, 0.2) == TimedOut()
        assert time.monotonic() - started < 1.0
        await _until_idle(runner)
        assert seen == ["cancelled"] and not runner.busy

    _run(body)


def test_a_blocked_thread_times_out_on_time_and_the_daemon_loop_keeps_ticking(
    runner: PluginRunner,
) -> None:
    release = threading.Event()

    async def blocking() -> None:
        release.wait(1.0)

    async def body() -> None:
        stop, lags = asyncio.Event(), list[float]()
        beat = asyncio.create_task(_heartbeat(stop, lags))
        started = time.monotonic()
        assert await runner.call(blocking, 0.2) == TimedOut()
        assert time.monotonic() - started < 0.6
        assert runner.busy and runner.busy_for() > 0
        assert isinstance(await runner.call(blocking, 0.2), Busy)
        await _until_idle(runner)
        assert not runner.busy and runner.busy_for() == 0
        stop.set()
        await beat
        assert max(lags) < 0.1, f"daemon loop lagged {max(lags):.3f}s"

    _run(body)


def test_a_completion_after_the_daemon_loop_closed_does_not_raise(runner: PluginRunner) -> None:
    release = threading.Event()
    finished = threading.Event()

    async def blocking() -> None:
        release.wait(5.0)
        finished.set()

    async def body() -> None:
        assert await runner.call(blocking, 0.05) == TimedOut()

    _run(body)  # the daemon loop is closed now
    release.set()
    assert finished.wait(2.0)
    time.sleep(0.05)
    assert runner.loop.is_running()  # the plugin loop survived the dropped signal


def test_shutdown_returns_quickly_with_a_blocked_thread() -> None:
    runner = PluginRunner("blocked")
    runner.start_thread()
    hold = threading.Event()

    async def blocking() -> None:
        hold.wait(5.0)

    async def body() -> None:
        assert await runner.call(blocking, 0.05) == TimedOut()

    _run(body)
    started = time.monotonic()
    runner.shutdown()
    assert time.monotonic() - started < 0.8
    hold.set()
    runner.shutdown()  # once the thread is free, a second shutdown closes the loop
    assert runner.loop.is_closed()


def test_a_call_after_shutdown_is_a_raise_not_a_hang() -> None:
    runner = PluginRunner("gone")
    runner.start_thread()
    runner.shutdown()

    async def fine() -> None:
        return None

    async def body() -> None:
        assert await runner.call(fine, 0.2) == Raised("RuntimeError")
        assert not runner.busy

    _run(body)


def test_cancelling_the_daemon_side_cancels_the_call(runner: PluginRunner) -> None:
    seen: list[str] = []

    async def slow() -> None:
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            seen.append("cancelled")
            raise

    async def body() -> None:
        task = asyncio.create_task(runner.call(slow, 10.0))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await _until_idle(runner)
        assert seen == ["cancelled"]

    _run(body)


def test_back_to_back_calls_never_find_the_runner_busy(runner: PluginRunner) -> None:
    """The result can reach the daemon loop before the completion signal does."""

    async def quick() -> int:
        return 1

    async def body() -> None:
        for _ in range(500):
            assert await runner.call(quick, 5.0) == Ok(1)
            assert not runner.busy

    _run(body)


def test_a_finished_call_frees_the_runner_without_waiting_for_the_signal(
    runner: PluginRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "_finished", lambda call: None)  # the signal never arrives

    async def quick() -> int:
        return 1

    async def body() -> None:
        assert await runner.call(quick, 5.0) == Ok(1)
        assert not runner.busy
        assert await runner.call(quick, 5.0) == Ok(1)

    _run(body)


def test_a_late_signal_of_a_timed_out_call_does_not_free_the_next_one(runner: PluginRunner) -> None:
    first = threading.Event()
    second = threading.Event()

    async def blocks_on(event: threading.Event) -> None:
        event.wait(5.0)

    async def body() -> None:
        assert await runner.call(lambda: blocks_on(first), 0.05) == TimedOut()
        first.set()
        await _until_idle(runner)
        assert await runner.call(lambda: blocks_on(second), 0.05) == TimedOut()
        runner._finished(1)  # the first call's number: must not free the second
        assert runner.busy
        second.set()
        await _until_idle(runner)

    _run(body)
