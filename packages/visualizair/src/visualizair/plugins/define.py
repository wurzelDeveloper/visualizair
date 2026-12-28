"""What the author of a plugin writes: ``Plugin`` and its decorators."""

from __future__ import annotations

import inspect
import re
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

from pydantic import BaseModel

from ..sources.base import TrajectoryReader, as_reader
from .errors import PluginError
from .parameters import parameters_of, schema_of

if TYPE_CHECKING:
    from .context import Context
    from .result import Result

#: The version of the plugin interface.
API = 1
_ID = re.compile(r"[a-z][a-z0-9_-]{0,49}")

F = TypeVar("F", bound=Callable[..., Any])


class Analysis:
    """A calculation with its parameters. Made by ``@plugin.analysis``."""

    def __init__(
        self, plugin: Plugin, id: str, title: str, description: str, function: Callable[..., Result]
    ):
        self.plugin = plugin
        self.id = id
        self.title = title
        self.description = description
        self.function = function
        #: Class of the parameters, None if there are none.
        self.parameters: type[BaseModel] | None = parameters_of(function)

    @property
    def name(self) -> str:
        """``density.map``"""
        return f"{self.plugin.id}.{self.id}"

    def __repr__(self) -> str:
        return f"Analysis({self.name!r})"

    def __call__(self, ctx: Context, parameters: BaseModel | None) -> Any:
        return self.function(ctx) if self.parameters is None else self.function(ctx, parameters)

    def answer(self) -> dict[str, Any]:
        """``AnalysisInfo`` in web/sdk/src/plugin/types.ts."""
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "parameters": schema_of(self.parameters),
        }


class Plugin:
    """The parts of a plugin. A file ``plugin.py`` makes exactly one.

    plugin = vz.Plugin(id="slow-traffic", api=1, title="Slow traffic")

    @plugin.analysis(id="cells", title="Where is traffic slow?")
    def cells(ctx: vz.Context, p: Params) -> vz.Result: ...
    """

    def __init__(self, id: str, *, api: int, title: str = "", description: str = ""):
        """``api`` is the version of this interface for which the plugin was written: 1."""
        check_id(id, "a plugin")
        if api != API:
            raise PluginError(
                f"The plugin {id} was written for version {api!r} of the plugin interface, but this visualizair has"
                f" version {API}. Update {'visualizair' if isinstance(api, int) and api > API else 'the plugin'}."
            )
        self.id = id
        self.title = _text(title, "title") or id
        self.description = _text(description, "description")
        self.analyses: dict[str, Analysis] = {}
        self.readers: dict[str, TrajectoryReader] = {}
        #: Filled in when the plugin is found in a folder or package.
        self.folder: Path | None = None
        self.version = ""
        #: The defaults from ``style.toml``.
        self.settings: dict[str, Any] = {}
        self.bundled = False

    def __repr__(self) -> str:
        return f"Plugin({self.id!r}, analyses: {', '.join(self.analyses) or 'none'})"

    def analysis(self, id: str, title: str = "", description: str = "") -> Callable[[F], F]:
        """Makes an analysis of a function that takes the context and, if needed, a Pydantic model with parameters.

        The function stays a plain function. Without a description, the first paragraph of its docstring is used.
        """
        check_id(id, "an analysis")

        def add(function: F) -> F:
            if not callable(function) or not hasattr(function, "__name__"):
                raise PluginError(f"@plugin.analysis({id!r}) must stand above a function")
            before = self.analyses.get(id)
            # A cell of a notebook that is run again defines the same function again.
            if before and _place(before.function) != _place(function):
                raise PluginError(f"The plugin {self.id} has two analyses with the id {id!r}. Change one.")
            text = _text(description, "description") or _first_paragraph(function)
            found = Analysis(self, id, _text(title, "title") or id, text, function)
            self.analyses[id] = found
            function.__visualizair_analysis__ = found
            return function

        return add

    def trajectory_reader(self, reader: Any) -> Any:
        """Adds a reader for recordings, a class with ``id``, ``title``, ``inspect`` and ``read``."""
        try:
            instance = as_reader(reader)
        except TypeError as error:
            raise PluginError(str(error)) from error
        self.readers[instance.id] = instance
        return reader

    @property
    def web_folder(self) -> Path | None:
        """Folder of the module for the page, None if there is none."""
        folder = self.folder and self.folder / "web"
        return folder if folder and (folder / "index.js").is_file() else None

    def answer(self) -> dict[str, Any]:
        """``PluginInfo`` in web/sdk/src/plugin/types.ts."""
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "version": self.version,
            "bundled": self.bundled,
            "analyses": [analysis.answer() for analysis in self.analyses.values()],
            "web": f"/api/plugins/{self.id}/web/{self.version}/index.js" if self.web_folder else None,
        }


def check_id(id: Any, what: str) -> None:
    if not isinstance(id, str) or not _ID.fullmatch(id):
        raise PluginError(
            f"{id!r} cannot be the id of {what}: use small letters, digits, - and _, and begin with a letter"
        )


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str):
        raise PluginError(f"{name} must be a text, not {value!r}")
    return value.strip()


def _first_paragraph(function: Callable[..., Any]) -> str:
    text = inspect.getdoc(function) or ""
    return " ".join(text.split("\n\n")[0].split())


def _place(function: Callable[..., Any]) -> tuple[str, str]:
    return function.__module__, function.__qualname__
