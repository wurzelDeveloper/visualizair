"""``import-options.json``: how the files of a download are imported, for those who keep them.

A source knows more about its files than they say themselves: the unit of a column, how long a pause may be, whose data it
is and what is missing. It lies beside the files, so that an import of them makes the same recording again.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from ..sources.base import Area, ImportOptions, Licence, ReaderError
from .inputs import make_options

FILE = "import-options.json"
FORMAT, FORMAT_VERSION = "visualizair-import-options", 1
_ABOUT = (
    "visualizAIR has downloaded the files in this folder. If you import the folder again, it reads here how."
    " What you state yourself goes first."
)
#: The file can come from anywhere, and is read before anybody has looked at it.
_MAX_BYTES = 5_000_000
#: What an import may take of the computer is not a matter of the files.
_NOT_TAKEN = {"threads", "memory_limit"}


@dataclass(frozen=True)
class Kept:
    """What the import gets instead of what the user has given."""

    inputs: list[Path]
    options: ImportOptions
    #: What the user has to know about it.
    notes: list[str] = field(default_factory=list)
    #: ``download`` for the manifest, and the licence of the source.
    facts: dict[str, Any] | None = None
    licence: Licence | None = None


class _Web(BaseModel):
    """The page makes links of the addresses."""

    @field_validator("url", check_fields=False)
    @classmethod
    def _is_safe(cls, value: str) -> str:
        if value and not value.startswith("https://"):
            raise ValueError("must begin with https://")
        return value


class _Licence(_Web):
    name: str = Field(min_length=1)
    attribution: str = ""
    url: str = ""
    redistributable: bool | None = None


class _Origin(_Web):
    source: str
    title: str = Field(min_length=1)
    url: str = ""
    plugin: str = ""
    options: dict[str, Any] = {}
    area: Area | None = None
    time: str = Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d")
    licence: _Licence


class _Content(BaseModel):
    model_config = ConfigDict(extra="ignore")
    format_version: Literal[1]
    files: list[str] = Field(min_length=1)
    options: dict[str, Any]
    notes: list[str] = []
    origin: _Origin

    @field_validator("files")
    @classmethod
    def _lie_beside_it(cls, value: list[str]) -> list[str]:
        for name in value:
            if not _is_inside(name):
                raise ValueError("a file does not lie in this folder")
        return value


def _is_inside(name: str) -> bool:
    """Readers pass over what is hidden, too."""
    if name.startswith("/") or re.search(r"^[A-Za-z]:|[\\\0]", name):
        return False
    return not any(part.startswith(".") for part in PurePosixPath(name).parts)


def write_options(
    folder: Path,
    files: Sequence[Path],
    options: Mapping[str, Any],
    facts: Mapping[str, Any],
    licence: Licence,
) -> None:
    """``files``, ``options``, ``facts`` and ``licence`` are those of a ``Fetched``."""
    inside = [file.relative_to(folder).as_posix() for file in files if file.is_relative_to(folder)]
    if not (inside := [name for name in inside if _is_inside(name)]):
        return
    content = {
        "about": _ABOUT,
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "files": inside,
        "options": dict(options),
        "notes": facts["notes"],
        "origin": {
            **{name: value for name, value in facts.items() if name != "notes"},
            "licence": vars(licence),
        },
    }
    (folder / FILE).write_text(json.dumps(content, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def as_downloaded(inputs: list[Path], options: ImportOptions) -> Kept:
    """The same if there is nothing beside the files, or nothing that holds for them."""
    if chosen := [path for path in inputs if path.name == FILE and _is_ours(path)]:
        # Whoever takes all files of the folder takes this one, too. Alone it stands for its folder.
        inputs = [path for path in inputs if path not in chosen] or [path.parent for path in chosen]
    folders = {path if path.is_dir() else path.parent for path in inputs}
    described = [folder for folder in sorted(folders) if _is_ours(folder / FILE)]
    if not described:
        return Kept(inputs, options)
    if len(folders) > 1:
        names = ", ".join(folder.name for folder in described)
        note = (
            f"Not used: {FILE} in {names}. It holds the units and other options of a download, and it is used only if you"
            " import its folder alone."
        )
        return Kept(inputs, options, [note])
    (folder,) = described
    content = _content(folder / FILE)
    listed = {folder / name for name in content.files}
    if folder not in inputs and not listed.issuperset(inputs):
        others = ", ".join(sorted(path.name for path in inputs if path not in listed))
        return Kept(
            inputs, options, [f"Not used: {FILE} beside the files, because it does not name {others}."]
        )
    notes = []
    if folder in inputs:
        there = [folder / name for name in content.files if (folder / name).exists()]
        if len(there) < len(listed):
            gone = ", ".join(sorted(path.relative_to(folder).as_posix() for path in listed.difference(there)))
            notes.append(f"{FILE} names files that are not there any more: {gone}.")
        inputs = there or inputs
    theirs = _options(folder / FILE, content)
    own = {name: getattr(options, name) for name in options.model_fields_set}
    used = {name: value for name, value in theirs.items() if name not in own}
    for name in ("columns", "units"):  # one answer does not take the others away
        if name in theirs and name in own:
            used[name] = {role: value for role, value in theirs[name].items() if role not in own[name]}
            own[name] = {**theirs[name], **own[name]}
    used = {name: value for name, value in used.items() if value not in (None, {})}
    text = f"The files are from a download, and {FILE} beside them says how to import them."
    if used:
        text += f" Used from it: {'; '.join(f'{name} {_shown(value)}' for name, value in used.items())}."
    if stated := [name for name, value in theirs.items() if name not in used and value not in (None, {})]:
        text += f" You have stated yourself: {', '.join(stated)}."
    origin = content.origin.model_dump(mode="json")
    licence = Licence(**origin.pop("licence"))
    facts = {**origin, "notes": content.notes}
    return Kept(inputs, make_options({**theirs, **own}), [text, *notes], facts, licence)


def _is_ours(file: Path) -> bool:
    """Another program could have a file of this name. One that cannot be read is told about, because it may be ours."""
    if not os.path.isfile(file):  # also False in a folder that lets nobody in, which the reader explains
        return False
    given = _read(file)
    return isinstance(given, dict) and given.get("format") == FORMAT


def _read(file: Path) -> Any:
    problem = "it is damaged"
    try:
        if file.is_symlink():
            problem = "it is a link"
        elif file.stat().st_size > _MAX_BYTES:
            problem = "it is too large"
        else:
            return json.loads(file.read_bytes())
    except OSError as error:
        problem = error.strerror or type(error).__name__
    except (ValueError, RecursionError):
        pass
    raise _unusable(file, problem)


def _unusable(file: Path, problem: str) -> ReaderError:
    return ReaderError(
        f"{file} says how to import the files beside it, but it cannot be used: {problem}. Repair it, or delete it and"
        " state units and other options yourself."
    )


def _content(file: Path) -> _Content:
    try:
        return _Content.model_validate(_read(file))
    except ValidationError as error:
        first = error.errors()[0]
        place = ".".join(map(str, first["loc"]))
        raise _unusable(file, f"{place}: {first['msg'].removeprefix('Value error, ')}") from None


def _options(file: Path, content: _Content) -> dict[str, Any]:
    """Checked, so that a mistake is not taken for one of the user."""
    from ..sources.profiles import named_profile  # not above: profiles need the plugins

    given = {name: value for name, value in content.options.items() if name not in _NOT_TAKEN}
    try:
        options = make_options(given)
        if options.profile:
            if not re.fullmatch(r"[\w-]+", options.profile):  # a path could lead anywhere
                raise ReaderError("profile must be the name of a table profile, not a path")
            named_profile(options.profile)
    except ReaderError as error:
        raise _unusable(file, str(error).removesuffix(".")) from None
    # In the order of the fields, because the names are shown.
    return {
        name: getattr(options, name)
        for name in ImportOptions.model_fields
        if name in options.model_fields_set
    }


def _shown(value: Any) -> str:
    if isinstance(value, Area):
        value = value.model_dump()
    if isinstance(value, Mapping):
        return ", ".join(f"{name}={_shown(entry)}" for name, entry in value.items())
    if isinstance(value, float):
        return f"{value:g}"
    return value.isoformat() if hasattr(value, "isoformat") else str(value)
