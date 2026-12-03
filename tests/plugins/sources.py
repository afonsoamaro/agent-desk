"""Decision sources for tests: one well-behaved, and hostile ones that each do one thing wrong."""

import asyncio
import secrets
import threading
from collections.abc import Mapping
from typing import Literal

from agent_desk.core.sources import (
    AnswerResult,
    SourceContext,
    SourceRequest,
    SourceResolved,
)


class GoodSource:
    """Records every call; tests answer through `answer_later`, from any thread."""

    def __init__(self, settings: Mapping[str, object] | None = None) -> None:
        self.settings = settings
        self.requests: list[SourceRequest] = []
        self.resolved: list[SourceResolved] = []
        self.results: list[AnswerResult] = []
        self.stopped = False
        self.ctx: SourceContext | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.seen = threading.Condition()

    async def start(self, ctx: SourceContext) -> None:
        self.ctx = ctx
        self.loop = asyncio.get_running_loop()

    async def on_request(self, request: SourceRequest) -> None:
        with self.seen:
            self.requests.append(request)
            self.seen.notify_all()

    async def on_resolved(self, resolved: SourceResolved) -> None:
        with self.seen:
            self.resolved.append(resolved)
            self.seen.notify_all()

    async def stop(self) -> None:
        self.stopped = True

    def answer_later(
        self, ticket: object, behavior: object, message: object = None
    ) -> asyncio.Future[AnswerResult]:
        """Answer from the source's own loop, as a source's task would. Returns the future."""
        assert self.loop is not None and self.ctx is not None
        ctx = self.ctx

        async def go() -> AnswerResult:
            result = await ctx.answer(ticket, behavior, message)  # type: ignore[arg-type]
            with self.seen:
                self.results.append(result)
                self.seen.notify_all()
            return result

        return asyncio.wrap_future(asyncio.run_coroutine_threadsafe(go(), self.loop))


class BlockingSource(GoodSource):
    """Blocks its own thread in `on_request` until released (10 s at most)."""

    def __init__(self, settings: Mapping[str, object] | None = None) -> None:
        super().__init__(settings)
        self.release = threading.Event()
        self.entered = threading.Event()

    async def on_request(self, request: SourceRequest) -> None:
        self.entered.set()
        self.release.wait(10.0)
        await super().on_request(request)


class SlowAsyncSource(GoodSource):
    async def on_request(self, request: SourceRequest) -> None:
        await asyncio.sleep(60)


class RaisingSource(GoodSource):
    """Raises in `on_request` while `failing` is set."""

    failing = True

    async def on_request(self, request: SourceRequest) -> None:
        await super().on_request(request)
        if self.failing:
            raise ValueError("secret /Users/someone detail")


class RaisingStartSource(GoodSource):
    async def start(self, ctx: SourceContext) -> None:
        raise RuntimeError("no start")


class SlowStartSource(GoodSource):
    async def start(self, ctx: SourceContext) -> None:
        await asyncio.sleep(60)


class HungStopSource(GoodSource):
    async def stop(self) -> None:
        threading.Event().wait(5.0)


class EagerSource(GoodSource):
    """Answers from inside `on_request`, which the contract forbids."""

    async def on_request(self, request: SourceRequest) -> None:
        await super().on_request(request)
        assert self.ctx is not None
        self.results.append(await self.ctx.answer(request.ticket, "allow"))


class FloodSource(GoodSource):
    """Sends 10,000 answers in a loop as soon as it sees a request."""

    async def on_request(self, request: SourceRequest) -> None:
        await super().on_request(request)
        assert self.ctx is not None
        ctx = self.ctx

        async def flood() -> None:
            for _ in range(10_000):
                result = await ctx.answer(secrets.token_hex(16), "allow")
                self.results.append(result)

        self.task = asyncio.get_running_loop().create_task(flood())


class WrongLoopSource(GoodSource):
    """Calls `answer` from a thread and loop of its own."""

    def answer_elsewhere(self, ticket: str) -> BaseException | None:
        assert self.ctx is not None
        ctx = self.ctx
        caught: list[BaseException] = []

        def run() -> None:
            try:
                asyncio.run(ctx.answer(ticket, "allow"))
            except BaseException as error:  # the test asserts what was raised
                caught.append(error)

        thread = threading.Thread(target=run)
        thread.start()
        thread.join(5.0)
        return caught[0] if caught else None


class SyncMethodsSource:
    """Plain methods: refused at load as `contract`."""

    def start(self, ctx: SourceContext) -> None: ...

    def on_request(self, request: SourceRequest) -> None: ...

    def on_resolved(self, resolved: SourceResolved) -> None: ...

    def stop(self) -> None: ...


def broken_factory(settings: Mapping[str, object]) -> GoodSource:
    raise RuntimeError("cannot build")


Behavior = Literal["allow", "deny"]
