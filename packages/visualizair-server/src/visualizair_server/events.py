"""Tells open pages that something on the disk has changed."""

from __future__ import annotations

import asyncio
import contextlib
import sys
import traceback
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from starlette.websockets import WebSocket, WebSocketDisconnect, WebSocketState

from .library import Library

#: Seconds between two looks at the disk. Looking at a handful of files takes well under a millisecond. Unlike messages
#: from the system, this also works in folders shared with a container and for files that do not exist yet.
STYLE_INTERVAL = 0.5
DATASET_INTERVAL = 2.0
PLUGIN_INTERVAL = 1.0
#: A page that has not taken so many messages gets no more. It asks for everything when it connects again.
MAX_WAITING = 1000


class Events:
    """The open pages. Each has its own list of messages, so a page that does not take them holds up no other."""

    def __init__(self) -> None:
        self._open: dict[WebSocket, asyncio.Queue[dict[str, Any]]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None

    async def listen(self, socket: WebSocket) -> None:
        await socket.accept()
        self._loop = asyncio.get_running_loop()
        self._open[socket] = waiting = asyncio.Queue(MAX_WAITING)
        sending = asyncio.create_task(_pass_on(waiting, socket))
        try:
            while True:
                await socket.receive()  # nothing is expected, but this is how the end is noticed
                if socket.client_state is WebSocketState.DISCONNECTED:
                    return
        except WebSocketDisconnect:
            pass
        finally:
            self._open.pop(socket, None)
            sending.cancel()

    def send(self, message: dict[str, Any]) -> None:
        for socket, waiting in list(self._open.items()):
            try:
                waiting.put_nowait(message)
            except (
                asyncio.QueueFull
            ):  # asleep, for example in a background tab; it asks again when it wakes up
                del self._open[socket]

    def send_from_thread(self, message: dict[str, Any]) -> None:
        if self._loop:  # else no page was ever open
            with contextlib.suppress(RuntimeError):  # the server has just ended
                self._loop.call_soon_threadsafe(self.send, message)


async def _pass_on(waiting: asyncio.Queue[dict[str, Any]], socket: WebSocket) -> None:
    with contextlib.suppress(RuntimeError, WebSocketDisconnect):  # it has just gone
        while True:
            await socket.send_json(await waiting.get())


async def watch(
    events: Events,
    library: Library,
    style_file: Callable[[], Path],
    look_at_plugins: Callable[[], Awaitable[None]],
    look_at_aero: Callable[[], Awaitable[None]],
    look_at_labels: Callable[[], None],
) -> None:
    """Runs until it is cancelled."""
    style = _state(style_file())
    problems = library.problems

    async def look_at_style() -> None:
        nonlocal style
        now = await asyncio.to_thread(lambda: _state(style_file()))
        if now != style:
            style = now
            events.send({"type": "style"})

    async def look_at_datasets() -> None:
        nonlocal problems
        changed = await asyncio.to_thread(library.refresh)
        for problem in library.problems:
            if problem not in problems:
                print(f"Note: {problem}", file=sys.stderr, flush=True)
        problems = library.problems
        if changed:
            events.send({"type": "datasets"})

    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(_repeat(STYLE_INTERVAL, look_at_style))
        tasks.create_task(_repeat(DATASET_INTERVAL, look_at_datasets))
        tasks.create_task(_repeat(PLUGIN_INTERVAL, look_at_plugins))
        tasks.create_task(_repeat(DATASET_INTERVAL, look_at_aero))
        tasks.create_task(_repeat(DATASET_INTERVAL, lambda: asyncio.to_thread(look_at_labels)))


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
