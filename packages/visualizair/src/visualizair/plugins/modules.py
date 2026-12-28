"""Loads the Python files of a plugin so that plugins cannot get into each other's way.

``plugin.py`` may write ``import helpers`` for a file beside it, and another plugin may have another ``helpers.py``.
So each folder becomes a package of its own below ``visualizair_plugins``, and ``import`` looks there first, but only
in code of that folder. ``sys.path`` stays as it is, and an import inside a function works too.
"""

from __future__ import annotations

import builtins
import importlib
import importlib.util
import itertools
import re
import sys
from importlib.machinery import ModuleSpec, PathFinder, SourceFileLoader
from pathlib import Path
from types import CodeType, ModuleType
from typing import Any

_ROOT = "visualizair_plugins"
_numbers = itertools.count(1)


def load_plugin_module(folder: Path) -> ModuleType:
    """Run ``plugin.py`` of a folder. A folder that is loaded again gets new modules; the old ones go on working."""
    if _ROOT not in sys.modules:
        sys.modules[_ROOT] = _package(_ROOT, [])
        sys.meta_path.insert(0, _Finder())
    readable = re.sub(r"\W", "_", folder.name)
    name = f"{_ROOT}.{readable}_{next(_numbers)}"
    sys.modules[name] = _package(name, [str(folder)])
    return importlib.import_module(f"{name}.plugin")


def _package(name: str, path: list[str]) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = path
    return module


class _Finder:
    """Finds modules as usual, but has files of plugins loaded by ``_Loader``."""

    @staticmethod
    def find_spec(name: str, path: Any = None, target: Any = None) -> ModuleSpec | None:
        if not name.startswith(f"{_ROOT}."):
            return None
        spec = PathFinder.find_spec(name, path, target)
        if spec is not None and type(spec.loader) is SourceFileLoader:
            spec.loader = _Loader(spec.loader.name, spec.loader.path)
        return spec


class _Loader(SourceFileLoader):
    def get_code(self, name: str) -> CodeType:
        """Always from the source: a stored ``.pyc`` would hide a second change within the same second."""
        path = self.get_filename(name)
        return self.source_to_code(self.get_data(path), path)

    def exec_module(self, module: ModuleType) -> None:
        package = ".".join(module.__name__.split(".")[:2])
        # Python takes the built-in functions of all code in a module from here, also ``__import__``.
        module.__dict__["__builtins__"] = vars(builtins) | {"__import__": _import_in(package)}
        super().exec_module(module)


def _has(package: str, name: str) -> bool:
    spec = _Finder.find_spec(f"{package}.{name}", sys.modules[package].__path__)
    if spec is None:
        return False
    # A folder without __init__.py, such as "json" with data, must not hide a module of that name.
    return spec.origin is not None or importlib.util.find_spec(name) is None


def _import_in(package: str) -> Any:
    def import_(
        name: str, globals: Any = None, locals: Any = None, fromlist: Any = (), level: int = 0
    ) -> Any:
        first = name.partition(".")[0]
        if level == 0 and _has(package, first):
            if fromlist:
                return builtins.__import__(f"{package}.{name}", globals, locals, fromlist, 0)
            importlib.import_module(f"{package}.{name}")
            return sys.modules[f"{package}.{first}"]
        return builtins.__import__(name, globals, locals, fromlist, level)

    return import_
