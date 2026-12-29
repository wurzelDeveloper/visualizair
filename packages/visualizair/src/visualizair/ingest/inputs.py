"""What the user passes in: paths of several kinds, and options."""

from __future__ import annotations

import glob
import os
from collections import defaultdict
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ..dataset import MANIFEST, is_dataset
from ..disk import is_companion, is_hidden, is_of_system, is_passed_over, walk
from ..sources.base import ImportOptions, ReaderError

PathLike = str | os.PathLike
#: Up to this many folders are looked at one by one. More of them are a way of filing (one folder per day or per
#: address), not separate areas.
MAX_GROUPS = 20


def make_options(values: dict[str, Any]) -> ImportOptions:
    """Validated options; ``area`` may be a tuple (west, south, east, north)."""
    area = values.get("area")
    if isinstance(area, list | tuple):
        if len(area) != 4:
            raise ReaderError("area needs four numbers: west, south, east, north")
        values = {**values, "area": dict(zip(("west", "south", "east", "north"), area, strict=True))}
    try:
        return ImportOptions(**values)
    except ValidationError as error:
        problems = (
            f"{'.'.join(map(str, e['loc'])) or 'options'}: {e['msg'].removeprefix('Value error, ')}"
            for e in error.errors()
        )
        raise ReaderError("Invalid option: " + "; ".join(problems)) from error


def expand_paths(paths: PathLike | Iterable[PathLike]) -> list[Path]:
    """Existing files and folders, with wildcards resolved. What is in a folder is for the readers to judge.

    Finished datasets are not input: a dataset may lie in the folder of the data it was made from.
    """
    if isinstance(paths, str | os.PathLike):
        paths = [paths]
    found = [match for path in paths for match in _matches(Path(path).expanduser())]
    if not found:
        raise ReaderError("No input files given")
    inputs = [path for match in found for path in _without_datasets(match.absolute())]
    if not inputs:
        raise ReaderError(f"{found[0]} is a finished dataset. Open it instead of importing it.")
    return list(dict.fromkeys(inputs))


def _matches(path: Path) -> list[Path]:
    if path.exists():
        return [path]
    matches = sorted(map(Path, glob.glob(str(path), recursive=True)))
    matches = [match for match in matches if not (is_hidden(match) or is_of_system(match))]
    if not matches:
        raise ReaderError(f"{path} does not exist")
    return matches


def _without_datasets(path: Path) -> list[Path]:
    """The path itself, or if it is a folder with datasets inside, all of its content but these."""
    if not path.is_dir():
        return [path]
    datasets = [here for here, names in walk(path, _refuse) if MANIFEST in names and is_dataset(here)]
    if not datasets:
        return [path]
    if path in datasets:
        return []
    # From here on each of them counts as named by the user, so what is hidden has to go now.
    children = [child for child in sorted(path.iterdir()) if not child.name.startswith(".")]
    children = [child for child in children if not is_companion(child.name)]
    children = [child for child in children if not (child.is_dir() and _is_left_out(child))]
    return [kept for child in children for kept in _without_datasets(child)]


def _is_left_out(folder: Path) -> bool:
    """Links are followed here, because they may lead to recordings on another disk. One that leads back would never end."""
    if folder.is_symlink():
        return folder.resolve() in {above.resolve() for above in folder.parents}
    return is_passed_over(folder)


def _refuse(error: OSError) -> None:
    """Without this, a folder that cannot be opened would be left out without a word."""
    raise ReaderError(
        f"The folder {error.filename} cannot be opened: {error.strerror}. Change its permissions, or pass only the "
        "folders to import."
    ) from error


def group_by_folder(files: Sequence[Path]) -> dict[str, list[Path]]:
    """One import may hold several separate areas, one folder each. Their edges must be found one by one."""
    folders = defaultdict(list)
    for file in files:
        folders[file.parent].append(file)
    common = _common_folder(folders)
    if not 1 < len(folders) <= MAX_GROUPS:
        return {(common.name or "/") if common else "several disks": list(files)}
    return {_name(folder, common): members for folder, members in folders.items()}


def _common_folder(folders: Iterable[Path]) -> Path | None:
    try:
        return Path(os.path.commonpath(list(folders)))
    except ValueError:  # on several disks of Windows
        return None


def _name(folder: Path, common: Path | None) -> str:
    """The same on every system. It is "." for the common folder itself."""
    return (folder.relative_to(common) if common else folder).as_posix()
