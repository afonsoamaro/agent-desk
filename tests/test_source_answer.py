"""The shape of a source's answer, the token bucket and the refusal window."""

import threading

import pytest

from agent_desk.core.sources import SourceLimits
from agent_desk.daemon.source_answer import Problem, RefusalWindow, TokenBucket, check_answer

TICKET = "0123456789abcdef0123456789abcdef"
LIMITS = SourceLimits()


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


@pytest.mark.parametrize(
    ("ticket", "behavior", "message", "problem"),
    [
        (TICKET, "allow", None, None),
        (TICKET, "deny", None, None),
        (TICKET, "deny", "not on prod", None),
        (TICKET, "deny", "x" * 280, None),
        (TICKET, "deny", "não, obrigado", None),
        (TICKET, "pass", None, "behavior"),
        (TICKET, "ALLOW", None, "behavior"),
        (TICKET, "allow ", None, "behavior"),
        (TICKET, 1, None, "behavior"),
        (TICKET, None, None, "behavior"),
        (TICKET[:31], "allow", None, "ticket"),
        (TICKET + "0", "allow", None, "ticket"),
        (TICKET.upper(), "allow", None, "ticket"),
        (TICKET + "\n", "allow", None, "ticket"),
        ("g" * 32, "allow", None, "ticket"),
        (int("1" * 32, 16), "allow", None, "ticket"),
        (None, "allow", None, "ticket"),
        (TICKET, "allow", "fine", "message"),
        (TICKET, "deny", "", "message"),
        (TICKET, "deny", "x" * 281, "message"),
        (TICKET, "deny", "line one\nline two", "message"),
        (TICKET, "deny", "safe \u202eevil", "message"),
        (TICKET, "deny", "zero\u200bwidth", "message"),
        (TICKET, "deny", "nul\x00", "message"),
        (TICKET, "deny", "tab\there", "message"),
        (TICKET, "deny", 42, "message"),
    ],
)
def test_the_shape_table(
    ticket: object, behavior: object, message: object, problem: Problem | None
) -> None:
    assert check_answer(ticket, behavior, message, LIMITS) == problem


def test_the_message_cap_follows_the_limits() -> None:
    small = SourceLimits(message_chars=3)
    assert check_answer(TICKET, "deny", "abc", small) is None
    assert check_answer(TICKET, "deny", "abcd", small) == "message"


def test_the_bucket_gives_the_burst_then_the_rate() -> None:
    clock = Clock()
    bucket = TokenBucket(rate=5.0, burst=3, clock=clock)
    assert [bucket.take() for _ in range(4)] == [True, True, True, False]
    clock.t += 0.1
    assert bucket.take() is False
    clock.t += 0.1
    assert bucket.take() is True
    clock.t += 100
    assert [bucket.take() for _ in range(4)] == [True, True, True, False]


def test_a_clock_going_back_adds_no_tokens() -> None:
    clock = Clock()
    bucket = TokenBucket(rate=5.0, burst=1, clock=clock)
    assert bucket.take()
    clock.t -= 100
    assert bucket.take() is False


def test_the_bucket_is_safe_across_threads() -> None:
    bucket = TokenBucket(rate=0.0, burst=1000, clock=Clock())
    taken: list[bool] = []
    lock = threading.Lock()

    def worker() -> None:
        for _ in range(500):
            got = bucket.take()
            with lock:
                taken.append(got)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert taken.count(True) == 1000


def test_the_window_trips_past_the_limit_inside_the_window() -> None:
    clock = Clock()
    window = RefusalWindow(limit=3, window=60.0, clock=clock)
    assert [window.add() for _ in range(3)] == [False, False, False]
    clock.t += 59
    assert window.add() is True


def test_the_window_does_not_trip_when_spread_over_two_windows() -> None:
    clock = Clock()
    window = RefusalWindow(limit=3, window=60.0, clock=clock)
    assert [window.add() for _ in range(3)] == [False, False, False]
    clock.t += 60
    assert [window.add() for _ in range(3)] == [False, False, False]
