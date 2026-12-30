"""The process in which plugins run. ``workers.py`` starts it and is the other side of everything here.

Both sides send JSON, one object per line. The server writes to the standard input:

    {"folders": [...], "fatal": {...}}              once: where plugins are, and which of them to leave out
    {"id": 3, "task": "analysis", ...}              one task at a time, see ``tasks.py``
    {"cancel": 3}

and reads from the standard output:

    {"type": "loading", "plugin", "version"}        before the code of each plugin runs
    {"type": "ready", "plugins": {...}}             or {"type": "broken", "message", "detail"}
    {"type": "progress", "id": 3, "fraction", "text"}
    {"type": "folder", "id": 3, "path"}             the unfinished files of an import
    {"type": "sign-in", "id": 3, "url", "text"}     a download waits for the user; without an address no longer
    {"type": "secret", "id": 3, "text"}             what a source got for a key, to be masked in what is printed
    {"type": "finishing", "id": 3}                  the recording takes its place, and a cancel comes too late
    {"type": "done", "id": 3, "answer": {...}, "reusable": true}
    {"type": "failed", "id": 3, "message", "detail", "reusable"}   or {"type": "cancelled", "id": 3, "reusable"}

Whatever plugins print goes to the standard error, followed by a line with ``END_OF_TEXT`` after each task.
"""

from __future__ import annotations

import contextlib
import faulthandler
import gc
import json
import os
import queue
import signal
import sys
import threading
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .lifeline import end_with_server

#: A plugin whose code does nothing but wait must not keep the others from being used. The tests cannot wait so long.
LOAD_SECONDS = float(os.environ.get("VISUALIZAIR_LOAD_SECONDS", 60))
#: The page cannot show more, and a plugin may report every row.
PROGRESS_INTERVAL = 0.2
#: What an import gets to clean up after its server has ended.
FAREWELL_SECONDS = 15
END_OF_TEXT = b"\0end\0"


class Connection:
    """The worker's end. ``run`` belongs to the main thread, because only that one can be interrupted."""

    def __init__(self) -> None:
        # Nothing that a plugin prints or reads may get between the messages, not even from a library written in C.
        self._commands, self._answers = os.dup(0), os.dup(1)
        with open(os.devnull, "rb") as nothing:
            os.dup2(nothing.fileno(), 0)
        os.dup2(2, 1)
        for stream in (sys.stdout, sys.stderr):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace", line_buffering=True)
        self._lines = os.fdopen(self._commands, "rb")
        first = json.loads(self._lines.readline())
        self.folders: list[str] = first["folders"]
        self.fatal: dict[str, dict[str, Any]] = first["fatal"]
        self._sending = threading.Lock()
        self._tasks: queue.SimpleQueue[dict[str, Any] | None] = queue.SimpleQueue()
        self._current: int | None = None
        self._cancelled: int | None = None
        #: The task that a cancel does not interrupt any more.
        self._finishing: int | None = None
        #: Called besides the interruption, by another thread.
        self.on_cancel: Callable[[], None] = lambda: None
        self._latest: tuple[int, float, str] | None = None
        # Not an Event: a cancel that interrupts Event.set() can leave its lock closed, and the next task would hang.
        self._news: queue.SimpleQueue[None] = queue.SimpleQueue()

    def send(self, message: dict[str, Any]) -> None:
        data = memoryview(json.dumps(message, ensure_ascii=False).encode("utf-8", "replace") + b"\n")
        with self._sending:
            while data:
                data = data[os.write(self._answers, data) :]

    def progress(self, fraction: float, text: str = "") -> None:
        """For the task that runs. This is also where a cancel arrives if the interruption was swallowed."""
        self._check()
        if self._current is not None:
            self._latest = (self._current, float(fraction), str(text))
            if self._news.empty():
                self._news.put(None)

    def tell_folder(self, path: Path) -> None:
        self.send({"type": "folder", "id": self._current, "path": str(path)})

    def tell_sign_in(self, url: str | None, text: str) -> None:
        self.send({"type": "sign-in", "id": self._current, "url": url, "text": text[:200]})

    def tell_secret(self, text: str) -> None:
        self.send({"type": "secret", "id": self._current, "text": text})

    def finish(self) -> None:
        """From now on the task cannot be cancelled, because its result is about to be where the user sees it."""
        self._finishing = self._current
        if self._current is not None and self._current == self._cancelled:  # just before
            self._finishing = None
            self._check()
        self.send({"type": "finishing", "id": self._current})

    def run(self, tasks: dict[str, Callable[[dict[str, Any], Connection], Any]]) -> None:
        """Does one task after the other until the server ends."""
        from visualizair.labels import use_folders
        from visualizair.plugins import Cancelled

        def interrupt(*_: Any) -> None:
            self._check()

        def check() -> None:
            if self._current is not None and self._cancelled == self._current != self._finishing:
                raise Cancelled

        self._check = check
        signal.signal(signal.SIGINT, interrupt)
        for work in (self._listen, self._report):
            threading.Thread(target=work, daemon=True).start()
        while (task := self._tasks.get()) is not None:
            id, surroundings = task["id"], Surroundings()
            self.on_cancel = lambda: None
            try:
                try:
                    self._current = id
                    check()
                    use_folders(task.get("labels", ()))
                    answer = {"type": "done", "answer": tasks[task["task"]](task, self)}
                finally:
                    self._current = None
            except BaseException as error:  # also sys.exit()
                self._current = None
                # DuckDB makes another error of the interruption, and so may a plugin.
                cancelled = id == self._cancelled != self._finishing
                answer = {"type": "cancelled"} if cancelled else {"type": "failed", **explain(error)}
            gc.collect()  # closes the files and frees the memory of the dataset
            self._end_text()
            self.send({**answer, "id": id, "reusable": surroundings.unchanged()})

    def _check(self) -> None:
        """Raises if the task that runs was cancelled. ``run`` puts the real one here."""

    def _listen(self) -> None:
        for line in self._lines:
            message = json.loads(line)
            if "cancel" in message:
                self._cancel(message["cancel"])
            else:
                self._tasks.put(message)
        # The server has ended, whatever the reason.
        self._tasks.put(None)
        if self._current is not None:
            self._cancel(self._current)
        time.sleep(FAREWELL_SECONDS)
        end_group()

    def _cancel(self, id: int) -> None:
        self._cancelled = id
        self.on_cancel()
        # Ends time.sleep, a loop in Python and most queries of DuckDB.
        if hasattr(signal, "pthread_kill"):
            signal.pthread_kill(threading.main_thread().ident, signal.SIGINT)
        else:
            signal.raise_signal(signal.SIGINT)

    def _report(self) -> None:
        while True:
            self._news.get()
            id, fraction, text = self._latest
            self.send({"type": "progress", "id": id, "fraction": fraction, "text": text[:200]})
            time.sleep(PROGRESS_INTERVAL)

    def _end_text(self) -> None:
        for stream in (sys.stdout, sys.stderr):
            with contextlib.suppress(Exception):  # a plugin may have put something else there
                stream.flush()
        os.write(2, END_OF_TEXT + b"\n")


class Surroundings:
    """What a task must leave as it was. Otherwise the next one gets a new process."""

    def __init__(self) -> None:
        self._threads = set(threading.enumerate())
        self._state = self._look()

    def unchanged(self) -> bool:
        threads = set(threading.enumerate()) - self._threads
        return not threads and not _has_children() and self._look() == self._state

    @staticmethod
    def _look() -> tuple[Any, ...]:
        try:
            folder = os.getcwd()
        except OSError:
            folder = ""
        return folder, signal.getsignal(signal.SIGINT), sys.stdout, sys.stderr


def _has_children() -> bool:
    if sys.platform == "win32":  # there the server counts them
        return False
    try:
        if hasattr(os, "waitid"):
            os.waitid(os.P_ALL, 0, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        else:  # macOS before Python 3.13. If there is one, nobody asks for its exit code, because the process ends.
            os.waitpid(-1, os.WNOHANG)
    except ChildProcessError:
        return False
    return True


def explain(error: BaseException) -> dict[str, Any]:
    """Message and traceback. What the user has to put right, such as a wrong parameter, needs no traceback."""
    from visualizair.plugins import ParameterError, problem_of
    from visualizair.sources.base import ReaderError

    from .tasks import Failure

    if isinstance(error, Failure):
        return {"message": error.args[0], "detail": error.args[1]}
    if isinstance(error, (ParameterError, ReaderError, OSError)):
        return {"message": str(error), "detail": None}
    found = problem_of(error, None, "")
    return {"message": found.message, "detail": found.detail}


def end_group() -> None:
    """Ends this process and all that plugins have started."""
    if hasattr(os, "killpg"):
        os.killpg(0, signal.SIGKILL)
    os._exit(1)


def give_way() -> None:
    """The map comes first: with the processor, and if memory runs out. On Windows ``workers.py`` does it."""
    if hasattr(os, "nice"):
        os.nice(10)
    with contextlib.suppress(OSError):  # only Linux has this file
        Path("/proc/self/oom_score_adj").write_text("500")


def main(arguments: list[str]) -> None:
    connection = Connection()
    faulthandler.enable()  # shows where a library crashed
    if arguments:
        end_with_server(arguments[0])
    give_way()

    def too_slow() -> None:
        frame = sys._current_frames()[threading.main_thread().ident]
        connection.send(
            {
                "type": "broken",
                "message": f"Loading took longer than {LOAD_SECONDS:g} seconds. The traceback shows where.",
                "detail": "".join(traceback.format_stack(frame)),
            }
        )
        end_group()

    alarm = threading.Timer(LOAD_SECONDS, too_slow)
    alarm.daemon = True
    alarm.start()
    try:
        from . import tasks

        def begin(plugin: str, version: str) -> None:
            connection.send({"type": "loading", "plugin": plugin, "version": version})

        found = tasks.load(connection.folders, connection.fatal, begin)
    except BaseException as error:
        connection.send(
            {"type": "broken", "message": f"The plugins cannot be loaded: {explain(error)['message']}"}
            | {"detail": "".join(traceback.format_exception(error))}
        )
        return
    finally:
        alarm.cancel()
    alarm.join()
    connection._end_text()
    connection.send({"type": "ready", "plugins": found})
    connection.run(tasks.TASKS)
    end_group()


if __name__ == "__main__":
    main(sys.argv[1:])
