"""Tells open pages that something on the disk has changed."""

from __future__ import annotations

import asyncio
import sys
import traceback
from collections.abc import Awaitable, Callable
from pathlib import Path

from starlette.websockets import WebSocket, WebSocketDisconnect, WebSocketState

from .library import Library

#: Seconds between two looks at the disk. Looking at a handful of files takes well under a millisecond. Unlike messages
#: from the system, this also works in folders shared with a container and for files that do not exist yet.
STYLE_INTERVAL = 0.5
DATASET_INTERVAL = 2.0


class Events:
    def __init__(self) -> None:
        self._open: set[WebSocket] = set()

    async def listen(self, socket: WebSocket) -> None:
        await socket.accept()
        self._open.add(socket)
        try:
            while True:
                await socket.receive()  # nothing is expected, but this is how the end is noticed
                if socket.client_state is WebSocketState.DISCONNECTED:
                    return
        except WebSocketDisconnect:
            pass
        finally:
            self._open.discard(socket)

    async def send(self, type: str) -> None:
        for socket in list(self._open):
            try:
                await asyncio.wait_for(socket.send_json({"type": type}), 5)
            except (TimeoutError, RuntimeError, WebSocketDisconnect):
                self._open.discard(socket)


async def watch(events: Events, library: Library, style_file: Callable[[], Path]) -> None:
    """Runs until it is cancelled."""
    style = _state(style_file())
    problems = library.problems

    async def look_at_style() -> None:
        nonlocal style
        now = await asyncio.to_thread(lambda: _state(style_file()))
        if now != style:
            style = now
            await events.send("style")

    async def look_at_datasets() -> None:
        nonlocal problems
        changed = await asyncio.to_thread(library.refresh)
        for problem in library.problems:
            if problem not in problems:
                print(f"Note: {problem}", file=sys.stderr, flush=True)
        problems = library.problems
        if changed:
            await events.send("datasets")

    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(_repeat(STYLE_INTERVAL, look_at_style))
        tasks.create_task(_repeat(DATASET_INTERVAL, look_at_datasets))


async def _repeat(interval: float, look: Callable[[], Awaitable[None]]) -> None:
    """A look that fails is no reason to stop looking. The same failure is printed only once."""
    failure = ""
    while True:
        await asyncio.sleep(interval)
        try:
            await look()
            failure = ""
        except Exception as error:
            if repr(error) != failure:
                traceback.print_exc()
            failure = repr(error)


def _state(file: Path) -> tuple[int, int, int] | None:
    try:
        info = file.stat()
    except OSError:
        return None
    return info.st_mtime_ns, info.st_size, info.st_ino
