"""Where things of the user live on each system. The server uses the same folders."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from ..style import default_path


def config_folder() -> Path:
    """What the user writes: the style file, own plugins."""
    return default_path().parent


def plugins_folder() -> Path:
    """Own plugins. In a container it is a link to where the user has put them, and messages name that place."""
    return (config_folder() / "plugins").resolve()


def data_folder() -> Path:
    """What the program must not lose."""
    return _folder("XDG_DATA_HOME", ".local/share")


def cache_folder() -> Path:
    """What can be calculated again."""
    folder = _folder("XDG_CACHE_HOME", ".cache")
    return folder / "cache" if sys.platform == "win32" else folder


def results_folder() -> Path:
    """One folder per stored result, named by its id."""
    return cache_folder() / "results"


def servers_folder() -> Path:
    """One file ``<port>.json`` per running server: ``{"address": "http://127.0.0.1:8765", "token": ..., "pid": ...}``."""
    return data_folder() / "servers"


def _folder(variable: str, usual: str) -> Path:
    """``variable`` chooses another place on every system."""
    if chosen := os.environ.get(variable):
        base = Path(chosen)
    elif sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path.home() / usual
    return base / "visualizair"
