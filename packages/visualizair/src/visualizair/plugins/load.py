"""Find and load plugins: the bundled ones, those of installed packages, of the user's folder, and of given folders."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import threading
import warnings
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import cache
from importlib.metadata import EntryPoint, entry_points
from pathlib import Path
from types import MappingProxyType, ModuleType
from typing import Any

from .. import shell
from ..aero.model import AeroReader, AeroSource
from ..disk import files_like, is_of_system
from ..sources.base import ReaderError, TrajectoryReader
from ..sources.download import TrajectorySource
from ..sources.profiles import load_profile
from ..style import plugin_defaults
from ..style.colors import suggest
from .define import Analysis, FlightAttributes, Plugin, check_id
from .errors import PluginError, Problem, problem_of
from .folders import plugins_folder
from .modules import load_plugin_module

GROUP = "visualizair.plugins"
#: What makes a folder a plugin. Any one of them is enough.
_PARTS = ("plugin.py", "web/index.js", "profiles", "style.toml")
#: Folders in a plugin that do not belong to it.
_FOREIGN = {"node_modules", "__pycache__", "venv"}
#: Larger files are compared by size and date only.
_MAX_READ = 4_000_000

Folders = Sequence[str | os.PathLike[str]]


@dataclass(frozen=True)
class Place:
    """Where a plugin is. ``name`` stands for it as long as its id is unknown."""

    name: str
    folder: Path | None
    bundled: bool = False
    entry: EntryPoint | None = None


@dataclass
class Plugins:
    """The plugins that can be used, and what is wrong with them and with the others."""

    plugins: list[Plugin] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)

    def describe(self) -> list[dict[str, Any]]:
        """``PluginInfo[]`` of web/sdk/src/plugin/types.ts, plain JSON."""
        return [plugin.answer() for plugin in self.plugins]

    def analysis(self, name: str) -> Analysis:
        """By its full name, such as "density.map"."""
        return self._find(
            name, {found.name: found for p in self.plugins for found in p.analyses.values()}, "analysis"
        )

    def attributes(self, name: str) -> FlightAttributes:
        """By their full name, such as "airports.runways"."""
        return self._find(
            name,
            {found.name: found for p in self.plugins for found in p.attributes.values()},
            "table of attributes",
        )

    def _find(self, name: str, known: dict[str, Any], what: str) -> Any:
        if name in known:
            return known[name]
        plugin = name.partition(".")[0]
        for problem in self.problems:
            if plugin == problem.plugin or plugin == Path(problem.plugin).name:
                raise PluginError(f"The plugin {plugin} cannot be used. {problem}")
        text = f'There is no {what} "{name}"{suggest(name, list(known))}'
        if plugin not in (loaded.id for loaded in self.plugins):
            text += (
                f". Own plugins have to be in {plugins_folder()}. Others are used after"
                ' vz.plugins.load("FOLDER") in Python, or with --plugins FOLDER in a shell'
            )
        raise PluginError(text)


_lock = threading.RLock()
_folders: tuple[Path, ...] = ()
_loaded: tuple[dict[str, str], Plugins] | None = None
_instead: Plugins | None = None


def load(
    folders: Folders | str | os.PathLike[str] = (),
    skip: Mapping[str, Problem] = MappingProxyType({}),
    begin: Callable[[str], None] | None = None,
) -> Plugins:
    """Load all plugins anew. ``folders`` are plugins, or folders with plugins, beside those that are always found.

    This runs the code of the plugins. From now on ``current``, and with it every import, uses this set.
    ``skip`` are plugins not to be loaded, with the reason, by their names in ``fingerprint``. ``begin`` is told the name
    of each other one before its code runs, because this code can end the process.
    """
    global _folders, _loaded
    if isinstance(folders, str | os.PathLike):
        folders = [folders]
    with _lock:
        _folders = tuple(Path(folder).expanduser().absolute() for folder in folders)
        versions, loaded = fingerprint(_folders), Plugins()
        # Visible to a plugin that itself looks at the plugins while it is loaded, which else would never end.
        _loaded = versions, loaded
        places, loaded.problems[:] = _places(_folders)
        for place in places:
            if place.name in skip:
                loaded.problems.append(skip[place.name])
                continue
            if begin:
                begin(place.name)
            _load_one(place, versions.get(place.name, ""), loaded)
        return loaded


def current() -> Plugins:
    """The plugins as they are on the disk now, with the folders of the last ``load``. Loads only after a change."""
    with _lock:
        if _instead is not None:
            return _instead
        if _loaded is None or _loaded[0] != fingerprint(_folders):
            for problem in load(_folders).problems:
                if not problem.hint:
                    warnings.warn(f"A plugin cannot be used. {problem}", stacklevel=2)
        return _loaded[1]


@contextmanager
def instead(plugins: Sequence[Plugin]) -> Iterator[None]:
    """Inside of it, ``current`` returns these: for a plugin on trial that asks for attributes of its own."""
    global _instead
    _instead = Plugins(list(plugins))
    try:
        yield
    finally:
        _instead = None


def fingerprint(folders: Folders = ()) -> dict[str, str]:
    """Folder, or name of the package, of every plugin and a version that changes with its files.

    Runs no code of a plugin, and is fast enough to be called every second.
    """
    return {place.name: _version(place) for place in _places(folders)[0]}


def plugin_folders(folder: Path) -> list[Path]:
    """The folder itself if it is a plugin, else the plugins in it."""
    if _is_plugin(folder):
        return [folder]
    return [
        inner for inner in sorted(folder.iterdir()) if not inner.name.startswith(".") and _is_plugin(inner)
    ]


def load_folder(folder: Path, others: Sequence[Plugin] = ()) -> tuple[Plugin | None, list[Problem]]:
    """Load only the plugin in this folder and compare it with ``others``."""
    if not _is_plugin(folder):
        what = (
            "holds none of plugin.py, web/index.js, profiles, style.toml"
            if folder.is_dir()
            else "is not a folder"
        )
        return None, [Problem(str(folder), f"{folder} {what}")]
    place, loaded = Place(str(folder), folder), Plugins(list(others))
    _load_one(place, _version(place), loaded)
    return next((plugin for plugin in loaded.plugins if plugin.folder == folder), None), loaded.problems


def readers() -> dict[str, TrajectoryReader]:
    """Trajectory readers of all plugins, for the import."""
    return {id: reader for plugin in current().plugins for id, reader in plugin.readers.items()}


def trajectory_sources() -> dict[str, TrajectorySource]:
    """Those from whom recordings can be downloaded, of all plugins. visualizAIR itself brings none."""
    return {id: source for plugin in current().plugins for id, source in plugin.trajectory_sources.items()}


def aero_sources() -> dict[str, AeroSource]:
    """Those who offer aeronautical data for download, of all plugins."""
    return {id: source for plugin in current().plugins for id, source in plugin.aero_sources.items()}


def aero_readers() -> dict[str, AeroReader]:
    """Readers of aeronautical data of all plugins."""
    return {id: reader for plugin in current().plugins for id, reader in plugin.aero_readers.items()}


def profile_folders() -> list[Path]:
    """Folders with table profiles of all plugins, for the import."""
    folders = (plugin.folder / "profiles" for plugin in current().plugins if plugin.folder)
    return [folder for folder in folders if folder.is_dir()]


def style_defaults() -> dict[str, dict[str, Any]]:
    """The settings that plugins declare in ``style.toml``, by plugin: ``style.load(file, plugins=...)``.

    Also of plugins without settings, because the user's file may only name plugins that exist.
    """
    return {plugin.id: plugin.settings for plugin in current().plugins}


# --- Finding ----------------------------------------------------------------------------------------------------


def _places(folders: Folders) -> tuple[list[Place], list[Problem]]:
    """All plugins in the order in which they win, and the given folders that hold none."""
    problems: list[Problem] = []
    places = [Place(str(folder), folder, bundled=True) for folder in _inside(_bundled_folder())]
    places += [_place_of_package(entry) for entry in sorted(entry_points(group=GROUP), key=lambda e: e.name)]
    places += [Place(str(folder), folder) for folder in _inside(plugins_folder())]
    for given in folders:
        folder = Path(given).expanduser().absolute()
        found = _inside(folder)
        if not found:
            message = f"{folder} is not a folder"
            if folder.is_dir():
                message = (
                    f"There is no plugin in {folder} yet."
                    f" Begin one with: visualizair plugin new NAME --in {shell.quote(str(folder))}"
                )
            problems.append(Problem(str(folder), message, hint=folder.is_dir()))
        places += [Place(str(inner), inner) for inner in found]
    seen: set[Path] = set()
    different = []
    for place in places:  # the same folder can be found in two ways
        real = place.folder.resolve() if place.folder and not place.entry else Path(place.name)
        if real not in seen:
            seen.add(real)
            different.append(place)
    return different, problems


def _bundled_folder() -> Path:
    return Path(__file__).parent.parent / "bundled"


def _inside(folder: Path) -> list[Path]:
    try:
        return plugin_folders(folder)
    except OSError:  # it does not exist, or must not be read
        return []


def _is_plugin(folder: Path) -> bool:
    """A folder that must not be read counts as one: else somebody looks for a plugin that nobody mentions."""
    if _refusal(folder):
        return not is_of_system(folder)  # every disk has one, and a volume can be a disk
    return any(os.path.exists(folder / part) for part in _PARTS)


def _refusal(folder: Path) -> str | None:
    """Why the content of the folder must not be read."""
    try:
        with os.scandir(folder):
            return None
    except PermissionError as error:
        return error.strerror
    except OSError:  # no folder, or none any more
        return None


def _place_of_package(entry: EntryPoint) -> Place:
    """The folder of the module, found without running any code of the package."""
    first, *rest = entry.module.split(".")
    try:
        spec = importlib.util.find_spec(first)
    except (ImportError, ValueError):
        spec = None
    folder = None
    if spec is not None and spec.submodule_search_locations:
        folder = Path(next(iter(spec.submodule_search_locations)), *rest)
        if not folder.is_dir():  # the last part is a file
            folder = folder.parent
    return Place(f"package:{entry.name}", folder, entry=entry)


def _version(place: Place) -> str:
    digest = hashlib.sha256()
    if place.entry and place.entry.dist:
        digest.update(f"{place.entry.dist.name} {place.entry.dist.version}".encode())
    if place.folder:
        for file in _files(place.folder):
            digest.update(file.relative_to(place.folder).as_posix().encode("utf-8", "surrogateescape"))
            try:
                stat = file.stat()
                digest.update(_digest_of(file, stat.st_mtime_ns, stat.st_size, stat.st_ino))
            except OSError:  # it has just been removed
                continue
    return digest.hexdigest()[:16]


def _files(folder: Path) -> Iterator[Path]:
    for path, folders, files in os.walk(folder):
        if "pyvenv.cfg" in files:  # an environment of Python under any name
            folders.clear()
            continue
        folders[:] = sorted(name for name in folders if name not in _FOREIGN and not name.startswith("."))
        yield from (Path(path, name) for name in sorted(files) if not name.startswith("."))


@cache
def _digest_of(file: Path, changed: int, size: int, number: int) -> bytes:
    """By content, so that a copy of a plugin has the same version. Read again only if the date has changed."""
    if size > _MAX_READ:
        return f"{changed} {size}".encode()
    return hashlib.sha256(file.read_bytes()).digest()


# --- Loading ----------------------------------------------------------------------------------------------------


def _load_one(place: Place, version: str, loaded: Plugins) -> None:
    known = place.name
    try:
        plugin = _of_package(place) if place.entry else _of_folder(place.folder)
        known = plugin.id
        _check_new(plugin, loaded.plugins)
        plugin.folder, plugin.version, plugin.bundled = place.folder, version, place.bundled
        if plugin.folder:
            loaded.problems += _read_settings(plugin)
            loaded.problems += _broken_profiles(plugin)
    except KeyboardInterrupt:
        raise
    except BaseException as error:  # also sys.exit(): one broken plugin must not disturb the others
        loaded.problems.append(problem_of(error, place.folder, known))
    else:
        loaded.plugins.append(plugin)


def _of_folder(folder: Path) -> Plugin:
    if reason := _refusal(folder):
        raise PluginError(
            f"The folder {folder} cannot be read: {reason}. Give it the owner and rights of its neighbours. In a container,"
            " SELinux can be the reason too; then mount it with :z at the end, such as -v ./plugins:/plugins:z"
        )
    if (folder / "plugin.py").is_file():
        return _plugin_in(load_plugin_module(folder), "plugin.py")
    check_id(folder.name, "a plugin (the name of its folder, because there is no plugin.py)")
    return Plugin(folder.name, api=1, title=folder.name.replace("-", " ").replace("_", " ").capitalize())


def _of_package(place: Place) -> Plugin:
    found = place.entry.load()
    if isinstance(found, Plugin):
        return found
    if isinstance(found, ModuleType):
        return _plugin_in(found, place.entry.value)
    raise PluginError(f"{place.entry.value} is {type(found).__name__}, but must be a vz.Plugin")


def _plugin_in(module: ModuleType, name: str) -> Plugin:
    found = {id(value): value for value in vars(module).values() if isinstance(value, Plugin)}
    if not found:
        raise PluginError(f"{name} makes no plugin. It needs: plugin = vz.Plugin(id=..., api=1, title=...)")
    if len(found) > 1:
        ids = ", ".join(plugin.id for plugin in found.values())
        raise PluginError(f"{name} makes several plugins ({ids}). Give each a folder of its own")
    return next(iter(found.values()))


def _check_new(plugin: Plugin, others: list[Plugin]) -> None:
    for other in others:
        where = "bundled with visualizair" if other.bundled else f"in {other.folder}"
        if other.id == plugin.id:
            raise PluginError(
                f'There is already a plugin "{plugin.id}" {where}, and it stays in use. Change the id of one of them'
            )
        for what, mine, theirs in (
            ("reader", plugin.readers, other.readers),
            ("source of recordings", plugin.trajectory_sources, other.trajectory_sources),
            ("source of aeronautical data", plugin.aero_sources, other.aero_sources),
            ("reader of aeronautical data", plugin.aero_readers, other.aero_readers),
        ):
            for id in mine.keys() & theirs.keys():
                raise PluginError(f'There is already a {what} "{id}" {where}. Change the id of one of them')


def _read_settings(plugin: Plugin) -> list[Problem]:
    file = plugin.folder / "style.toml"
    if not file.is_file():
        return []
    plugin.settings, mistakes = plugin_defaults(file)
    return [Problem(plugin.id, str(mistake.message), str(file), mistake.line) for mistake in mistakes]


def _broken_profiles(plugin: Plugin) -> list[Problem]:
    problems = []
    for file in files_like(plugin.folder / "profiles", "*.toml"):
        try:
            load_profile(file)
        except ReaderError as error:
            problems.append(Problem(plugin.id, str(error), str(file)))
    return problems
