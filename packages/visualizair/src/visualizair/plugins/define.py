"""What the author of a plugin writes: ``Plugin`` and its decorators."""

from __future__ import annotations

import inspect
import re
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

from pydantic import BaseModel

from ..aero.model import AeroError, AeroReader, AeroSource, as_source
from ..aero.model import as_reader as as_aero_reader
from ..disk import is_device
from ..sources.base import TrajectoryReader, as_reader
from ..sources.download import TrajectorySource, as_trajectory_source
from .errors import PluginError
from .names import check_not_built_in
from .parameters import parameters_of, schema_of

if TYPE_CHECKING:
    from .context import Context
    from .result import Result
    from .tables import Table

#: The version of the plugin interface.
API = 1
_ID = re.compile(r"[a-z][a-z0-9_-]{0,49}")

F = TypeVar("F", bound=Callable[..., Any])


class Analysis:
    """A calculation with its parameters. Made by ``@plugin.analysis``."""

    def __init__(
        self,
        plugin: Plugin,
        id: str,
        title: str,
        description: str,
        function: Callable[..., Result],
        labels: bool = False,
    ):
        self.plugin = plugin
        self.id = id
        self.title = title
        self.description = description
        self.function = function
        #: Whether it reads labels, so that its result is out of date after somebody has labelled.
        self.labels = labels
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
            "labels": self.labels,
        }


class FlightAttributes:
    """A calculation that gives values to flights, for filtering. Made by ``@plugin.flight_attributes``."""

    def __init__(
        self,
        plugin: Plugin,
        id: str,
        title: str,
        description: str,
        function: Callable[..., Table | Result],
        labels: bool = False,
    ):
        self.plugin = plugin
        self.id = id
        self.title = title
        self.description = description
        self.function = function
        #: Whether they read labels, so that they are out of date after somebody has labelled.
        self.labels = labels
        if parameters_of(function) is not None:
            raise PluginError(
                f"{function.__name__} can only take the context: def {function.__name__}(ctx: vz.Context)."
                " Attributes have no parameters; put what a user may change into style.toml"
            )

    @property
    def name(self) -> str:
        """``airports.runways``"""
        return f"{self.plugin.id}.{self.id}"

    def __repr__(self) -> str:
        return f"FlightAttributes({self.name!r})"

    def answer(self) -> dict[str, Any]:
        """``AttributesInfo`` in web/sdk/src/plugin/types.ts."""
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "labels": self.labels,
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
        check_not_built_in(id)
        if api != API:
            raise PluginError(
                f"The plugin {id} was written for version {api!r} of the plugin interface, but this visualizair has"
                f" version {API}. Update {'visualizair' if isinstance(api, int) and api > API else 'the plugin'}."
            )
        self.id = id
        self.title = _text(title, "title") or id
        self.description = _text(description, "description")
        self.analyses: dict[str, Analysis] = {}
        self.attributes: dict[str, FlightAttributes] = {}
        self.readers: dict[str, TrajectoryReader] = {}
        self.trajectory_sources: dict[str, TrajectorySource] = {}
        self.aero_sources: dict[str, AeroSource] = {}
        self.aero_readers: dict[str, AeroReader] = {}
        #: Filled in when the plugin is found in a folder or package.
        self.folder: Path | None = None
        self.version = ""
        #: The defaults from ``style.toml``.
        self.settings: dict[str, Any] = {}
        self.bundled = False

    def __repr__(self) -> str:
        parts = [*self.analyses, *self.attributes]
        return f"Plugin({self.id!r}, analyses and attributes: {', '.join(parts) or 'none'})"

    def analysis(
        self, id: str, title: str = "", description: str = "", labels: bool = False
    ) -> Callable[[F], F]:
        """Makes an analysis of a function that takes the context and, if needed, a Pydantic model with parameters.

        The function stays a plain function. Without a description, the first paragraph of its docstring is used.
        ``labels=True`` lets it read labels with ``ctx.attributes("labels.<set>.<column>")``. Then its result is calculated
        again after somebody has labelled.
        """
        check_id(id, "an analysis")
        return self._adder(id, title, description, "analysis", self.analyses, Analysis, labels)

    def flight_attributes(
        self, id: str, title: str = "", description: str = "", labels: bool = False
    ) -> Callable[[F], F]:
        """Makes a filter of a function that takes the context and returns a table.

        The table has the column ``flight_id`` and at least one more, and one row per event, such as a landing: a flight
        can have none, one or several. It is calculated once for the whole recording. Then the page filters flights by its
        columns, and so do ``vz.Scope(attributes=...)`` and ``ctx.attributes``. ``labels`` as in ``analysis``.
        """
        check_id(id, "attributes of flights")
        return self._adder(
            id, title, description, "flight_attributes", self.attributes, FlightAttributes, labels
        )

    def _adder(
        self,
        id: str,
        title: str,
        description: str,
        decorator: str,
        known: dict[str, Any],
        kind: type,
        labels: bool,
    ) -> Callable[[F], F]:
        if not isinstance(labels, bool):
            raise PluginError(f"labels must be True or False, not {labels!r}")

        def add(function: F) -> F:
            if not callable(function) or not hasattr(function, "__name__"):
                raise PluginError(f"@plugin.{decorator}({id!r}) must stand above a function")
            before = known.get(id)
            # A cell of a notebook that is run again defines the same function again.
            if before and _place(before.function) != _place(function):
                what = "analyses" if kind is Analysis else "attributes"
                raise PluginError(f"The plugin {self.id} has two {what} with the id {id!r}. Change one.")
            text = _text(description, "description") or _first_paragraph(function)
            found = known[id] = kind(self, id, _text(title, "title") or id, text, function, labels)
            setattr(function, f"__visualizair_{decorator}__", found)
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

    def trajectory_source(self, source: Any) -> Any:
        """Adds somebody from whom recordings can be downloaded, a class like ``vz.TrajectorySource``."""
        try:
            made = as_trajectory_source(source)
        except TypeError as error:
            raise PluginError(str(error)) from error
        self.trajectory_sources[made.id] = made
        return source

    def aero_source(self, source: Any) -> Any:
        """Adds somebody who offers aeronautical data for download, a class like ``vz.aero.AeroSource``."""
        return self._add_aero(source, as_source, self.aero_sources)

    def aero_reader(self, reader: Any) -> Any:
        """Adds a reader for files with aeronautical data, a class like ``vz.aero.AeroReader``."""
        return self._add_aero(reader, as_aero_reader, self.aero_readers)

    @staticmethod
    def _add_aero(given: Any, check: Callable[[Any], Any], known: dict[str, Any]) -> Any:
        try:
            made = check(given)
        except AeroError as error:
            raise PluginError(str(error)) from error
        known[made.id] = made
        return given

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
            "attributes": [attributes.answer() for attributes in self.attributes.values()],
            "web": f"/api/plugins/{self.id}/web/{self.version}/index.js" if self.web_folder else None,
        }


def check_id(id: Any, what: str) -> None:
    if not isinstance(id, str) or not _ID.fullmatch(id):
        raise PluginError(
            f"{id!r} cannot be the id of {what}: use small letters, digits, - and _, and begin with a letter"
        )
    if is_device(id):
        raise PluginError(f"{id!r} cannot be the id of {what}: Windows allows no file with this name")


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str):
        raise PluginError(f"{name} must be a text, not {value!r}")
    return value.strip()


def _first_paragraph(function: Callable[..., Any]) -> str:
    text = inspect.getdoc(function) or ""
    return " ".join(text.split("\n\n")[0].split())


def _place(function: Callable[..., Any]) -> tuple[str, str]:
    return function.__module__, function.__qualname__
