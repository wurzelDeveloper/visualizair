"""What is different for the user if the server runs in a container: folders have other names, and so has the terminal."""

from __future__ import annotations

import os
import platform
from collections.abc import Sequence
from importlib.metadata import entry_points
from pathlib import Path

from visualizair import shell

#: Set in the image, see ``docker/Dockerfile``.
VARIABLE = "VISUALIZAIR_CONTAINER"


def in_container() -> bool:
    return bool(os.environ.get(VARIABLE))


def example_command(target: Path | None) -> str | None:
    """What to type for a made-up recording that appears in the folder ``target``, which this server shows.

    None if the package for it is not installed, or if new datasets have no place here.
    """
    if target is None or not entry_points(group="visualizair.commands", name="testdata"):
        return None
    out = shell.quote(str(target / "example-day"))
    command = f"visualizair testdata example --out {out}"
    return f"docker exec {_container()} {command}" if in_container() else command


def key_command(plugins: Sequence[Path] = ()) -> str:
    """What to type to save a key where this server finds it, with VARIABLE in the place of its name.

    ``plugins`` are the folders that the server was started with: the other command does not know them.
    """
    folders = [word for folder in plugins for word in ("--plugins", str(folder))]
    command = shell.join(["visualizair", "keys", *folders, "set", "VARIABLE"])
    return f"docker exec -it {_container()} {command}" if in_container() else command


def _container() -> str:
    """The name of the computer is the number of the container, unless the user has set another one."""
    return platform.node()
