"""Text for the terminal, and for the files and programs that take its place."""

from __future__ import annotations

import os
import signal
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager


def prepare_output() -> None:
    """No name of a file or an airspace may end a command, only because it cannot be written.

    For files and pipes Windows would take an old encoding with a few hundred characters. UTF-8 is what most other programs
    write there, and Python itself from 3.15 on. The window of the terminal can show everything already.
    """
    if os.environ.get("PYTHONIOENCODING"):  # the user has chosen
        return
    for stream in (sys.stdout, sys.stderr):
        if not hasattr(
            stream, "reconfigure"
        ):  # a notebook has its own, and a program without a window has none
            continue
        if sys.platform == "win32" and not stream.isatty():
            stream.reconfigure(encoding="utf-8")
        if stream.errors == "strict":
            stream.reconfigure(errors="backslashreplace")


@contextmanager
def finishing() -> Iterator[Callable[[], None]]:
    """Gives a function. From its call on, Ctrl+C does nothing until the end of the block.

    For the last moments of an import, in which the message that nothing was written would not be true any more.
    """
    before: list[tuple[int, object]] = []

    def begin() -> None:
        if not before and threading.current_thread() is threading.main_thread():  # no other one may do this
            before.extend(
                (number, signal.signal(number, signal.SIG_IGN)) for number in (signal.SIGINT, signal.SIGTERM)
            )

    try:
        yield begin
    finally:
        for number, handler in before:
            signal.signal(number, handler or signal.SIG_DFL)


class LiveLine:
    """One line on standard error that is written again and again.

    With spaces over the rest of the line before, because the old window of Windows shows escape codes as text.
    """

    def __init__(self) -> None:
        self._length = 0

    def show(self, text: str) -> None:
        text = text[: _columns() - 1]  # "\r" goes back only one line, so none may become two
        print(f"\r{text.ljust(self._length)}", end="", file=sys.stderr, flush=True)
        self._length = len(text)


def _columns() -> int:
    try:
        return os.get_terminal_size(sys.stderr.fileno()).columns or 80
    except (OSError, ValueError, AttributeError):
        return 80
