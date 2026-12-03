"""A decision source that answers from files: the reference example for agent-desk plugins.

Each waiting request is written to `<dir>/<ticket>.request.json`. To answer it, write
`<dir>/<ticket>.answer.json` with `{"behavior": "allow"}` or
`{"behavior": "deny", "message": "why"}`; the source reads it, answers, and deletes it. When the
request ends by any path, its request file is removed.

Enable it in agent-desk's `config.toml`:

    [sources]
    decide = ["file-drop"]

    [plugins.file-drop]
    dir = "/Users/you/.local/share/agent-desk-drop"

The folder is created `0700` and refused when another user owns it or others can write it: a
file dropped there approves a command. It imports nothing from agent-desk at run time, so it
installs next to any agent-desk version that speaks the same contract (`docs/plugins.md`).
"""

import asyncio
import contextlib
import dataclasses
import json
import os
import re
import stat
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agent_desk.core.sources import SourceContext, SourceRequest, SourceResolved

POLL_SECONDS = 0.25
MAX_ANSWER_BYTES = 4096
_ANSWER = re.compile(r"([0-9a-f]{32})\.answer\.json")
_TICKET = re.compile(r"[0-9a-f]{32}")


class UnsafeFolder(Exception):
    """The drop folder is not a private folder of this user."""


def _private_folder(path: Path) -> None:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise UnsafeFolder()


def _write_private(path: Path, data: bytes) -> None:
    """Write `data` to `path` atomically, readable by this user only."""
    pending = path.with_name(f".{path.name}.tmp")
    with contextlib.suppress(FileNotFoundError):
        os.unlink(pending)
    fd = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(pending, path)


def _read_answer(path: Path) -> object:
    """The JSON in an answer file of this user, or None for anything else. Never raises."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            return None
        if info.st_size > MAX_ANSWER_BYTES:
            return None
        raw = os.read(fd, MAX_ANSWER_BYTES + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    try:
        return json.loads(raw)
    except ValueError:
        return None


class FileDropSource:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._ctx: SourceContext | None = None
        self._task: asyncio.Task[None] | None = None

    async def start(self, ctx: SourceContext) -> None:
        _private_folder(self.folder)
        self._ctx = ctx
        self._task = asyncio.get_running_loop().create_task(self._poll())

    async def on_request(self, request: SourceRequest) -> None:
        data = dataclasses.asdict(request)
        payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        _write_private(self.folder / f"{request.ticket}.request.json", payload.encode("utf-8"))

    async def on_resolved(self, resolved: SourceResolved) -> None:
        for suffix in ("request", "answer"):
            with contextlib.suppress(OSError):
                os.unlink(self.folder / f"{resolved.ticket}.{suffix}.json")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _poll(self) -> None:
        while True:
            try:
                names = sorted(entry.name for entry in os.scandir(self.folder))
            except OSError:
                names = []
            for name in names:
                match = _ANSWER.fullmatch(name)
                if match is not None:
                    await self._answer(match.group(1), self.folder / name)
            await asyncio.sleep(POLL_SECONDS)

    async def _answer(self, ticket: str, path: Path) -> None:
        answer = _read_answer(path)
        with contextlib.suppress(OSError):
            os.unlink(path)
        if self._ctx is None or not isinstance(answer, dict) or _TICKET.fullmatch(ticket) is None:
            return
        behavior = answer.get("behavior")
        message = answer.get("message")
        if behavior not in ("allow", "deny") or not (message is None or isinstance(message, str)):
            return
        await self._ctx.answer(ticket, "allow" if behavior == "allow" else "deny", message)


def create_source(settings: Mapping[str, object]) -> FileDropSource:
    """The entry point: `dir` is the drop folder, an absolute path."""
    folder = settings.get("dir")
    if not isinstance(folder, str) or not os.path.isabs(folder):
        raise ValueError("file-drop needs 'dir', an absolute path")
    return FileDropSource(Path(folder))
