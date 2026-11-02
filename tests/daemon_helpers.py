"""Shared helpers for daemon tests."""

import asyncio
import contextlib
import shutil
import tempfile
import threading
import time
from collections.abc import Coroutine, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TypeVar

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace import Tracer

from agent_desk.core.events import Decision
from agent_desk.daemon.server import Daemon

T = TypeVar("T")


@contextmanager
def short_dir() -> Iterator[Path]:
    """A directory under /tmp: pytest's tmp_path is far too long for a unix socket path."""
    path = Path(tempfile.mkdtemp(dir="/tmp", prefix="ad-"))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


class RunningDaemon:
    """A real `Daemon` on a background thread with its own event loop.

    Tests (sync, like the hook) talk to it through a socket; `decide` and `pending_ids` hop
    onto the daemon's loop, so nothing touches the broker from the wrong thread.
    """

    def __init__(
        self,
        runtime_dir: Path,
        *,
        wait_limit: float = 30.0,
        tracer: Tracer | None = None,
        data_dir: Path | None = None,
    ) -> None:
        self._runtime_dir = runtime_dir
        # never the real data directory: tests must not write to the user's decision log
        self.data_dir = data_dir or runtime_dir.parent / "data"
        self._wait_limit = wait_limit
        self._tracer = tracer or TracerProvider().get_tracer("test")  # no exporter: quiet
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self.daemon: Daemon

    @property
    def socket_path(self) -> Path:
        return self.daemon.socket_path

    def __enter__(self) -> RunningDaemon:
        self._thread.start()

        async def build() -> None:
            self.daemon = Daemon(
                self._runtime_dir,
                wait_limit=self._wait_limit,
                data_dir=self.data_dir,
                env={},
                tracer=self._tracer,
                web_port=0,  # never the real port: tests must not collide with a running daemon
            )
            await self.daemon.start()

        self._call(build())
        return self

    def __exit__(self, *_exc: object) -> None:
        with contextlib.suppress(Exception):
            self._call(self.daemon.stop())
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(5)
        self._loop.close()

    def _call(self, coro: Coroutine[object, object, T]) -> T:
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(10)

    def stop_daemon(self) -> None:
        self._call(self.daemon.stop())

    def pending_ids(self) -> list[str]:
        async def read() -> list[str]:
            return [p.id for p in self.daemon.broker.pending()]

        return self._call(read())

    def wait_for_pending(self, count: int, timeout: float = 5.0) -> list[str]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            ids = self.pending_ids()
            if len(ids) >= count:
                return ids
            time.sleep(0.01)
        raise AssertionError(f"expected {count} pending request(s)")

    def decide(self, pending_id: str, decision: Decision) -> bool:
        async def go() -> bool:
            return self.daemon.broker.decide(pending_id, decision)

        return self._call(go())

    def request_key_of(self, pending_id: str) -> str:
        async def go() -> str:
            for p in self.daemon.broker.pending():
                if p.id == pending_id:
                    return p.request_key
            raise KeyError(pending_id)

        return self._call(go())
