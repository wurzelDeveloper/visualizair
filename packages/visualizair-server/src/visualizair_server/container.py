"""What is different for the user if the server runs in a container: folders have other names, and so has the terminal."""

from __future__ import annotations

import os
import platform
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
    # The name of the computer is the number of the container, unless the user has set another one.
    return f"docker exec {platform.node()} {command}" if in_container() else command
