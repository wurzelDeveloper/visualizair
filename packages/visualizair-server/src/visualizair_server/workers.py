"""The processes in which plugins run, seen from the server. ``worker.py`` is the program in them.

Each process has a pipe for tasks, one for answers and one for what plugins print, with a thread for each of the last two
and one that waits for the end. The threads only pass on what they get, so nothing a plugin does can keep the server.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Any, Literal

from visualizair import keys

from .worker import END_OF_TEXT, LOAD_SECONDS

if TYPE_CHECKING:
    from .windows_job import Job

#: What a plugin may print during one analysis. An endless loop with a print in it is stopped here.
MAX_TEXT = 20_000_000
LAST_LINES = 100
MAX_LINE = 1000
#: Bytes of an unfinished line that are kept until it is masked, and the length up to which a key can be written.
KEPT_LINE = 200_000
LONGEST_SECRET = 12 * keys.MAX_LENGTH
#: In front of a line whose beginning is lost.
_LOST = "\0"
#: After so much idle time a process gives its memory back. A new one is ready within about a second.
IDLE_SECONDS = 600
#: More idle processes are not kept.
MAX_IDLE = 2
#: After a failed start, the next one within this time is not tried.
RETRY_SECONDS = 5
_WINDOWS_CRASHES = {
    0xC0000005: "access violation",
    0xC0000017: "out of memory",
    0xC00000FD: "stack overflow",
    0xC0000374: "heap corruption",
    0xC0000409: "abort",
}
#: Gets the address at which the user has to sign in, and a sentence about it. None: that is over.
SignIn = Callable[[str | None, str], None]
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


@dataclass(frozen=True)
class Outcome:
    kind: Literal["done", "failed", "cancelled"]
    answer: Any = None
    message: str = ""
    detail: str | None = None
    #: The last lines that were printed.
    text: str = ""


class StartFailure(Exception):
    """No process can be started, or it ended while the plugins were loaded. ``args``: message, detail.

    ``during``: name and version of the plugin whose code ran at that moment.
    """

    during: tuple[str, str] | None = None

    @property
    def detail(self) -> str | None:
        return self.args[1]


class Worker:
    """One process. Its methods belong to the event loop."""

    def __init__(self, folders: list[str], fatal: dict[str, dict[str, Any]], generation: int):
        self.generation = generation
        #: What ``tasks.load`` found.
        self.plugins: dict[str, Any] = {}
        self.reusable = True
        #: Hidden folder of the import that runs. The process removes it, unless it has to be ended or a file is in use.
        self.unfinished: str | None = None
        self._first = {"folders": folders, "fatal": fatal}
        self._during: tuple[str, str] | None = None
        self._loop = asyncio.get_running_loop()
        self._waiting: asyncio.Future[dict[str, Any]] | None = None
        self._id = 0
        self._progress: Callable[[float, str], None] = lambda fraction, text: None
        self._sign_in: SignIn = lambda url, text: None
        self._text = Text()
        self._sending = threading.Lock()
        self._cancelled = False
        #: The task has reached the point from which on it cannot be cancelled.
        self._finishing = False
        self._reason = ""
        self._process: subprocess.Popen[bytes] | None = None
        #: Only on Windows, with the number of processes in it as long as no plugin starts one.
        self._job: Job | None = None
        self._usual = 0

    @property
    def pid(self) -> int | None:
        return self._process and self._process.pid

    async def start(self) -> None:
        """Returns when the plugins are loaded. Raises ``StartFailure``."""
        self._waiting = self._loop.create_future()
        try:
            await asyncio.to_thread(self._start)
        except OSError as error:
            raise StartFailure(f"No process for plugins can be started: {error}", None) from None
        # The process reports by itself when loading takes too long, unless a library does not even let it do that.
        deadline = self._loop.call_later(LOAD_SECONDS + 10, self.end, "Loading took too long.")
        answer = await self._answer()
        deadline.cancel()
        if answer["type"] != "ready":
            self.end()
            text = await asyncio.to_thread(self._text.last)
            failure = StartFailure(answer["message"], with_text(answer.get("detail"), text))
            failure.during = self._during
            raise failure
        self.plugins = answer["plugins"]
        self._usual = self._job.count() if self._job else 0
        print_text("plugins", await asyncio.to_thread(self._text.last))

    async def run(
        self,
        task: dict[str, Any],
        progress: Callable[[float, str], None],
        sign_in: SignIn = lambda url, text: None,
    ) -> Outcome:
        self._id += 1
        self._progress, self._sign_in = progress, sign_in
        self._cancelled = self._finishing = False
        self._text.clear()
        self._waiting = self._loop.create_future()
        # Not here: a list of flights is larger than what fits into the pipe at once.
        await asyncio.to_thread(self._send, {**task, "id": self._id})
        answer = await self._answer()
        self.reusable = self.reusable and answer.get("reusable", False)
        if self._job and self._job.count() > self._usual:  # elsewhere the process sees by itself what is left
            self.reusable = False
        # What goes wrong after a cancel that came too late has to be told.
        stopped = self._cancelled and not self._finishing and answer["type"] != "done"
        kind = "cancelled" if stopped else answer["type"]
        text = await asyncio.to_thread(self._text.last)
        return Outcome(kind, answer.get("answer"), answer.get("message", ""), answer.get("detail"), text)

    def cancel(self, seconds: float) -> None:
        """Interrupts the task. If it has not stopped after so many seconds, the process is ended, unless it is putting a
        finished recording into its place."""
        self._cancelled = True
        id = self._id
        # Not here either: the task itself may still be on its way.
        self._loop.run_in_executor(None, self._send, {"cancel": id})

        def give_up() -> None:
            if self._id == id and self._waiting and not self._finishing:
                self.end()

        self._loop.call_later(seconds, give_up)

    def end(self, reason: str = "") -> None:
        """Ends the process and all that it has started."""
        self.reusable = False
        self._reason = self._reason or reason
        if self._process and self._process.returncode is None:
            self._end_group()

    async def _answer(self) -> dict[str, Any]:
        try:
            return await self._waiting
        finally:
            self._waiting = None

    # --- Process and threads ------------------------------------------------------------------------------------

    def _start(self) -> None:
        # -P: without it, a file json.py in the folder the user works in would be used instead of the real one.
        command = [sys.executable, "-P", "-m", "visualizair_server.worker"]
        streams = dict.fromkeys(("stdin", "stdout", "stderr"), subprocess.PIPE)
        if sys.platform == "win32":
            self._start_on_windows(command, streams)
        else:
            theirs, self._life = os.pipe()  # nobody writes into it: see worker.end_with_server
            try:
                self._process = subprocess.Popen(
                    [*command, str(theirs)], bufsize=0, pass_fds=[theirs], start_new_session=True, **streams
                )
            except OSError:
                os.close(self._life)
                raise
            finally:
                os.close(theirs)
        self._readers = [
            threading.Thread(target=read, daemon=True) for read in (self._read_answers, self._read_text)
        ]
        for thread in (*self._readers, threading.Thread(target=self._wait, daemon=True)):
            thread.start()
        self._send(self._first)

    def _start_on_windows(self, command: list[str], streams: dict[str, int]) -> None:
        from .windows_job import Job

        self._job = Job()
        # In a virtual environment sys.executable only starts the real Python, which would have another number and could
        # escape from the job. multiprocessing does the same.
        launched = sys.prefix != sys.base_prefix
        self._process = subprocess.Popen(
            [sys._base_executable if launched else sys.executable, *command[1:], self._job.name],
            bufsize=0,
            env={**os.environ, "__PYVENV_LAUNCHER__": sys.executable} if launched else None,
            # Without a window, Ctrl+C in the terminal reaches only the server. The priority is for worker.give_way.
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS,
            **streams,
        )
        try:
            self._job.add(self._process)  # before its first message it starts nothing
        except OSError:
            self._process.kill()
            raise

    def _send(self, message: dict[str, Any]) -> None:
        data = memoryview(json.dumps(message).encode() + b"\n")
        with self._sending, contextlib.suppress(OSError, ValueError):  # it has ended, and _wait tells it
            while data:
                data = data[self._process.stdin.write(data) :]

    def _read_answers(self) -> None:
        with contextlib.suppress(OSError, ValueError):
            for line in self._process.stdout:
                message = json.loads(line)
                if message["type"] == "secret":  # here, so that it is known before anything is shown
                    keys.hide(message["text"])
                    continue
                if message["type"] not in ("loading", "progress", "folder", "sign-in", "finishing"):
                    self._text.wait()
                self._tell(message)

    def _read_text(self) -> None:
        with contextlib.suppress(OSError, ValueError):
            while data := os.read(self._process.stderr.fileno(), 65536):
                if self._text.add(data) > MAX_TEXT:
                    self._loop.call_soon_threadsafe(
                        self.end, f"The plugin printed more than {MAX_TEXT // 1_000_000} MB of text."
                    )
                    return
        self._text.end()  # a process that was ended has not said so itself

    def _wait(self) -> None:
        code = self._process.wait()
        self._end_group()  # what the plugin has started and not ended
        for thread in self._readers:
            thread.join(2)  # longer than Text.wait, or its last message would be lost
        message = {"type": "failed", "message": self._reason or _why(code)}
        self._tell(message)
        if not self._job:
            os.close(self._life)

    def _end_group(self) -> None:
        if self._job:
            self._job.end()
        else:
            # macOS says PermissionError if only the dead are left.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self._process.pid, signal.SIGKILL)

    def _tell(self, message: dict[str, Any]) -> None:
        with contextlib.suppress(RuntimeError):  # the server has ended
            self._loop.call_soon_threadsafe(self._told, message)

    def _told(self, message: dict[str, Any]) -> None:
        ended = "id" not in message
        if ended and message["type"] == "failed":
            self.reusable = False
        elif message.get("id", self._id) != self._id:
            return
        if self._waiting is None or self._waiting.done():
            return
        if message["type"] == "loading":
            self._during = message["plugin"], message["version"]
        elif message["type"] == "progress":
            self._progress(message["fraction"], message["text"])
        elif message["type"] == "sign-in":
            self._sign_in(message["url"], message["text"])
        elif message["type"] == "folder":
            self.unfinished = message["path"]
        elif message["type"] == "finishing":
            self._finishing = True
        else:
            self._waiting.set_result(message)


def _why(code: int) -> str:
    """What the end of a process means that nobody has ended on purpose."""
    if code == -9:
        return "The process of the plugin was ended from outside, probably because the computer ran out of memory."
    if code >= 0xC0000000:  # Windows: the number of an exception
        name = _WINDOWS_CRASHES.get(code, f"0x{code:08X}")
        return f"The process of the plugin crashed ({name})."
    if code < 0:
        try:
            name = signal.Signals(-code).name
        except ValueError:
            name = f"signal {-code}"
        return f"The process of the plugin crashed ({name})."
    return f"The plugin ended its process (exit code {code}). It must raise an error instead."


class Text:
    """The last lines of what a process prints. Filled by one thread, read by another.

    Nothing is cut before it is masked: nobody recognises half a key. The process masks what Python prints, but not what comes
    from other programs or from libraries written in C.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ended = threading.Event()
        self.clear()

    def clear(self) -> None:
        with self._lock:
            # More than are shown, because a key can be broken into several lines.
            self._lines: deque[tuple[bytes, bool]] = deque(maxlen=2 * LAST_LINES)
            #: The line that has no end yet, and whether its beginning is lost.
            self._rest, self._lost = b"", False
            self._bytes = 0
            self._ended.clear()

    def add(self, data: bytes) -> int:
        """Returns the number of bytes since the last ``clear``."""
        with self._lock:
            self._bytes += len(data)
            *lines, rest = (self._rest + data).split(b"\n")
            for line in lines:
                lost, self._lost = self._lost, False
                if line.endswith(END_OF_TEXT):
                    line = line.removesuffix(END_OF_TEXT)
                    self._ended.set()
                    if not line:
                        continue
                self._lines.append((line, lost))
            self._lost = self._lost or len(rest) > KEPT_LINE
            self._rest = rest[-KEPT_LINE:]
            return self._bytes

    def end(self) -> None:
        self._ended.set()

    def wait(self) -> None:
        """Until everything of the task has arrived; it comes through another pipe than its answer."""
        self._ended.wait(1)

    def last(self) -> str:
        with self._lock:
            lines = [*self._lines, (self._rest, self._lost)] if self._rest else [*self._lines]
            has_end = not self._rest
        text = "\n".join(
            _LOST * lost + _CONTROL.sub("", line.decode("utf-8", "replace")) for line, lost in lines
        )
        shown = keys.mask(text).split("\n")
        # What is left of a key at the lost beginning is not recognised, so as much as the longest one goes, too.
        shown = [line[LONGEST_SECRET + 1 :] if line.startswith(_LOST) else line for line in shown]
        # Of a line without an end, such as one that shows the progress, the latest part says more.
        end = shown[-1][:MAX_LINE] if has_end else shown[-1][-MAX_LINE:]
        return "\n".join([*(line[:MAX_LINE] for line in shown[:-1]), end][-LAST_LINES:])


class Workers:
    """All processes. They are started when they are needed and kept for the next task."""

    def __init__(self, folders: list[str]):
        self._folders = folders
        self._generation = 0
        self._all: set[Worker] = set()
        self._starting: set[Worker] = set()
        self._idle: list[tuple[Worker, asyncio.TimerHandle]] = []
        self._failure: tuple[float, StartFailure] | None = None
        #: Plugins that end or hang the process while they are loaded: see ``tasks.load``.
        self._fatal: dict[str, dict[str, Any]] = {}

    async def take(self) -> Worker:
        """A process with the current plugins, for one task. ``give_back`` has to follow. Raises ``StartFailure``."""
        while True:
            while self._idle:
                worker, timer = self._idle.pop()
                timer.cancel()
                if worker.reusable:
                    return worker
                self._all.discard(worker)
            if self._failure and time.monotonic() - self._failure[0] < RETRY_SECONDS:
                raise self._failure[1]
            worker = Worker(self._folders, self._fatal.copy(), self._generation)
            starting = asyncio.create_task(self._start(worker))
            try:
                await asyncio.shield(starting)
                return worker
            except asyncio.CancelledError:  # nobody needs it now, but the next task is likely to
                starting.add_done_callback(partial(self._keep, worker))
                raise
            except StartFailure:
                if worker.generation == self._generation and self._failure:
                    raise
                # The plugins were changed in the meantime, or the one that is to blame is left out from now on.

    async def _start(self, worker: Worker) -> None:
        self._all.add(worker)
        self._starting.add(worker)
        try:
            await worker.start()
        except StartFailure as failure:
            self._all.discard(worker)
            if worker.generation == self._generation:
                self._failure = None if self._leave_out(failure) else (time.monotonic(), failure)
            raise
        finally:
            self._starting.discard(worker)

    def _leave_out(self, failure: StartFailure) -> bool:
        """One plugin must not disturb the others. False if none is to blame, or if leaving it out did not help."""
        name, version = failure.during or ("", "")
        if not name or self._fatal.get(name, {}).get("version") == version:
            return False
        message = f"{failure.args[0]} It is left out until its files change."
        problem = {"plugin": name, "message": message, "detail": failure.detail}
        self._fatal[name] = {"version": version, "problem": problem}
        return True

    def _keep(self, worker: Worker, starting: asyncio.Task[None]) -> None:
        if not starting.cancelled() and starting.exception() is None:
            self.give_back(worker)

    def give_back(self, worker: Worker) -> None:
        old = worker.generation != self._generation
        if old or not worker.reusable or len(self._idle) >= MAX_IDLE:
            worker.end()
            self._all.discard(worker)
            return
        timer = asyncio.get_running_loop().call_later(IDLE_SECONDS, self._end_idle, worker)
        self._idle.append((worker, timer))

    def renew(self) -> None:
        """The plugins have changed. Tasks that run are finished with the old ones."""
        self._generation += 1
        self._failure = None
        for worker, _ in list(self._idle):
            self._end_idle(worker)
        for worker in self._starting:  # one of them may wait forever in the code that was just repaired
            worker.end()

    def close(self) -> None:
        for _, timer in self._idle:
            timer.cancel()
        for worker in self._all:
            worker.end()

    def _end_idle(self, worker: Worker) -> None:
        for entry in self._idle:
            if entry[0] is worker:
                entry[1].cancel()
                self._idle.remove(entry)
                worker.end()
                self._all.discard(worker)
                return


def with_text(detail: str | None, text: str) -> str | None:
    """A traceback, and below it what was printed."""
    printed = f"Last lines that were printed:\n{text}" if text else None
    return "\n\n".join(part for part in (detail, printed) if part) or None


def print_text(name: str, text: str) -> None:
    """Shows in the terminal of the server what a plugin has printed."""
    for line in text.splitlines():
        print(f"[{name}] {line}", file=sys.stderr, flush=True)
