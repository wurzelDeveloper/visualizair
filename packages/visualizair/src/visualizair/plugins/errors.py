"""Mistakes in plugins, described so that their author finds them."""

from __future__ import annotations

import re
import sys
import traceback
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any

from .. import keys, shell

#: More of a traceback does not help, and endless recursion would make it very long.
_MAX_DETAIL = 20_000


class PluginError(ValueError):
    """Something in a plugin is wrong. The message is for its author."""


class ParameterError(ValueError):
    """A parameter or filter that does not work. The message is for the person who runs the analysis.

    ``field`` names the parameter if it is the value of one that is wrong.
    """

    def __init__(self, message: str = "", field: str | None = None):
        super().__init__(message)
        self.field = field


class Cancelled(BaseException):
    """The user has cancelled the analysis.

    Like ``KeyboardInterrupt`` it is no ``Exception``, so that an ``except Exception`` in a plugin does not catch it.
    """


@dataclass(frozen=True)
class Problem:
    """What is wrong with a plugin and where: ``PluginProblem`` in web/sdk/src/plugin/types.ts."""

    #: Id of the plugin, or its folder if not even the id is known.
    plugin: str
    message: str
    file: str | None = None
    line: int | None = None
    #: The traceback.
    detail: str | None = None
    #: Nothing is broken; it only says what to do next.
    hint: bool = False

    def answer(self) -> dict[str, Any]:
        return {
            "plugin": self.plugin,
            "message": self.message,
            "file": self.file,
            "line": self.line,
            "detail": self.detail,
            "hint": self.hint,
        }

    def __str__(self) -> str:
        place = f"{self.file}, line {self.line}: " if self.line else f"{self.file}: " if self.file else ""
        return f"{self.plugin}: {place}{self.message}"


def problem_of(error: BaseException, folder: Path | None, plugin: str) -> Problem:
    """Describe an exception by the last place in the plugin's own code that it came through.

    What lies above that place belongs to visualizair, what lies below to a library; neither can be repaired by the
    author. Without a folder the last place of all is named.
    """
    file, line = _place(error, folder)
    # Before the cut, which could leave a part of a key that nobody recognises any more.
    detail = keys.mask("".join(traceback.format_exception(type(error), error, _own_part(error, folder))))
    if len(detail) > _MAX_DETAIL:
        half = _MAX_DETAIL // 2
        detail = f"{detail[:half]}\n[...]\n{detail[-half:]}"
    return Problem(plugin, message_of(error), file, line, detail)


def message_of(error: BaseException) -> str:
    text = str(error).strip()
    if isinstance(error, SystemExit):
        return f"The plugin ended the program (sys.exit({error.code!r})). Raise an error instead."
    if isinstance(error, MemoryError):
        return (
            "There was not enough memory. Choose a shorter time or fewer flights, or use the level 5s or 30s."
        )
    if isinstance(error, SyntaxError):
        return f"{type(error).__name__}: {error.msg}"
    if isinstance(error, (PluginError, ParameterError)):
        return text
    if package := _missing_package(error):
        # The Python in the terminal is often another one than that of visualizair.
        return (
            f"No module named '{package}'. If it is a package, install it into the Python of visualizAIR:"
            f" uv pip install --python {shell.quote(sys.executable)} {package}"
        )
    return f"{type(error).__name__}: {text}" if text else type(error).__name__


def _missing_package(error: BaseException) -> str | None:
    # DuckDB says so itself if .df() finds no pandas, but if numpy is missing too, only that is named.
    if found := re.search(r"'(\w+)' is required for this operation but it was not installed", str(error)):
        return found[1]
    if not isinstance(error, ModuleNotFoundError) or not error.name:
        return None
    name = error.name.partition(".")[0]
    last = traceback.extract_tb(error.__traceback__)[-1:]
    if name == "numpy" and last and ".df(" in (last[0].line or ""):
        return "pandas"
    return None if name == "visualizair_plugins" else name


def _place(error: BaseException, folder: Path | None) -> tuple[str | None, int | None]:
    if isinstance(error, SyntaxError) and error.filename and _inside(error.filename, folder):
        return error.filename, error.lineno
    frames = traceback.extract_tb(error.__traceback__)
    for frame in reversed(frames):
        if _inside(frame.filename, folder):
            return frame.filename, frame.lineno
    return None, None


def _own_part(error: BaseException, folder: Path | None) -> TracebackType | None:
    """The traceback from the plugin's own code on, without the way of visualizair to it."""
    part = error.__traceback__
    while part and not _inside(part.tb_frame.f_code.co_filename, folder):
        part = part.tb_next
    # A syntax error names its place itself. For all others without own code the whole way is better than nothing.
    return part if part or isinstance(error, SyntaxError) else error.__traceback__


def _inside(file: str, folder: Path | None) -> bool:
    return folder is None or Path(file).is_relative_to(folder)
