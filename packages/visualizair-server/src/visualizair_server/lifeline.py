"""How a process for plugins ends with its server, even if the server is killed. ``workers.py`` prepares it."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .windows_job import Hold

_job = ""
_hold: Hold | None = None
#: Only on macOS: the pipe, and the number of the process that waits for its end.
_pipe = -1
_watcher: int | None = None
#: Nobody writes into the pipe, so "read" ends when the server does. Then the whole group is ended, the shell with it. It
#: runs in the background of another shell that ends at once, so it is no child of this process: see ``worker._has_children``.
_WATCH = "exec 3<&0; (exec <&3 >/dev/null 2>&1; read _; kill -9 0) & echo $!"


def end_with_server(link: str) -> None:
    """Let the system end this process and its children as soon as the server has gone.

    The thread that listens notices that too, but it gets no turn while a library holds Python's lock: a careless
    regular expression alone can do so for years.

    ``link`` is the number of a pipe that closes with the server; on Windows the name of the job, which ends by itself.
    """
    global _job, _pipe
    if sys.platform == "win32":
        _job = link
        return
    _pipe = int(link)
    if sys.platform != "darwin":
        import fcntl

        fcntl.fcntl(_pipe, fcntl.F_SETOWN, -os.getpgrp())
        fcntl.fcntl(_pipe, fcntl.F_SETFL, fcntl.fcntl(_pipe, fcntl.F_GETFL) | os.O_ASYNC)
    stay_with_server(False)


def stay_with_server(stay: bool) -> None:
    """``stay``: go on for a moment after the server has gone, to remove files. ``Connection._listen`` ends it then."""
    global _hold
    if sys.platform == "win32":
        if stay and not _hold and _job:
            from .windows_job import Hold

            _hold = Hold(_job)
        elif not stay and _hold:
            _hold.release()
            _hold = None
    elif sys.platform == "darwin":
        # There the signal does nothing by itself, and a function in Python would have to wait for the lock.
        _stop_watching() if stay else _watch()
    else:
        signal.signal(signal.SIGIO, signal.SIG_IGN if stay else signal.SIG_DFL)


def _watch() -> None:
    global _watcher
    if _watcher is None and _pipe >= 0:
        with contextlib.suppress(OSError, ValueError):  # without it, the thread that listens has to do
            _watcher = int(
                subprocess.run(["/bin/sh", "-c", _WATCH], stdin=_pipe, stdout=subprocess.PIPE).stdout
            )


def _stop_watching() -> None:
    global _watcher
    if _watcher is not None:
        with contextlib.suppress(ProcessLookupError):
            os.kill(_watcher, signal.SIGKILL)
        _watcher = None
