"""Shared helpers for tests that deal with real time.

A test of ordering or of a signal must pass at any load, so it waits on events, never on a sleep,
and every wait has a bound. Only a test whose assertion is about speed itself may skip when the
machine is saturated.
"""

import asyncio
import os
from collections.abc import Awaitable

import pytest


def skip_when_loaded() -> None:
    """Skip a speed assertion on a saturated machine: it says nothing about the code there."""
    load = os.getloadavg()[0]
    if load > 2 * (os.cpu_count() or 1):
        pytest.skip(f"machine too busy for a timing test (load {load:.0f})")


async def bounded[T](aw: Awaitable[T], what: str, timeout: float = 10.0) -> T:
    """Await `aw`, failing with a message after `timeout` seconds instead of waiting forever."""
    try:
        return await asyncio.wait_for(aw, timeout)
    except TimeoutError:
        raise AssertionError(f"timed out after {timeout:g}s waiting for {what}") from None
