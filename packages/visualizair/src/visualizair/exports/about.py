"""What an export says about itself: ``README.txt`` for people, ``about.json`` for programs and for importing it again."""

from __future__ import annotations

import json
import re
import textwrap
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..sources.base import Area, Licence, Origin

ABOUT, README = "about.json", "README.txt"
#: Only in exports with labels: a folder with a label set, and the checksums of all files.
LABELS, SUMS = "labels", "SHA256SUMS"
FORMAT, FORMAT_VERSION = "visualizair-export", 1
#: An ``about.json`` can come from anywhere, and is read before anybody has looked at it.
_MAX_BYTES = 5_000_000
_MAX_TEXT = 2_000
_WIDTH = 100
#: The types that a column of a CSV file gets back.
_TYPE = re.compile(
    r"(BOOLEAN|U?(TINYINT|SMALLINT|INTEGER|BIGINT)|FLOAT|DOUBLE|VARCHAR|DATE|TIME(_NS)?"
    r"|TIMESTAMP( WITH TIME ZONE|_NS)?|TIMESTAMPTZ_NS"
    r"|DECIMAL\(\d{1,2},\d{1,2}\))(\[\]){0,3}"
)
#: Lines of a sheet in the usual spreadsheets.
_MAX_SHEET_ROWS = 1_048_576


@dataclass(frozen=True)
class File:
    name: str
    #: One sentence: what it holds.
    title: str
    rows: int
    #: Name, type, unit and meaning.
    columns: Sequence[tuple[str, str, str, str]]

    def answer(self) -> dict[str, Any]:
        keys = ("name", "type", "unit", "meaning")
        columns = [dict(zip(keys, column, strict=True)) for column in self.columns]
        return {"name": self.name, "title": self.title, "rows": self.rows, "columns": columns}


def write_about(folder: Path, about: Mapping[str, Any], files: Sequence[File], notes: Sequence[str]) -> None:
    """``about``: format, sources, content, filters and counts, as ``export`` puts them together."""
    content = {**about, "files": [file.answer() for file in files], "notes": list(notes)}
    text = json.dumps(content, indent=2, ensure_ascii=False, allow_nan=False)
    (folder / ABOUT).write_text(text + "\n", encoding="utf-8")
    (folder / README).write_text(_readme(about, files, notes), encoding="utf-8")


def _readme(about: Mapping[str, Any], files: Sequence[File], notes: Sequence[str]) -> str:
    verdict, *sources = about["terms"]
    counts = f"{about['flights']:,} flights"
    if about["content"]["points"]:
        counts += f", {about['positions']:,} positions"
    if period := about["time_range"]:
        counts += f", from {_minute(period[0])} to {_minute(period[1])} UTC"
    parts = [
        *_wrapped(verdict),
        "",
        *_heading("Recorded air traffic, exported with visualizAIR", "="),
        *_wrapped(f"Written on {about['created'][:10]} by visualizAIR {about['visualizair_version']}."),
        *_heading("Source and licence"),
        *(line for source in sources for line in _wrapped(source, "- ")),
        *_heading("What is in it"),
        *_wrapped(f"{counts}."),
        *_wrapped(f"Filters: {about['filters_in_words'] or 'none, this is the whole recording'}."),
        *(line for note in notes for line in _wrapped(note, "- ")),
    ]
    if labels := about.get("labels"):
        from ..labels.gold import in_words

        parts += [*_heading("Labels"), *(line for text in in_words(labels) for line in _wrapped(text, "- "))]
    for file in files:
        parts += _heading(f"{file.name}: {file.rows:,} rows")
        parts += _wrapped(file.title)
        parts.append("")
        width = min(24, max(len(name) for name, *_ in file.columns))
        for name, _, unit, meaning in file.columns:
            parts += _wrapped(f"[{unit}] {meaning}" if unit else meaning, f"{name:<{width}}  ")
    return "\n".join(parts) + "\n"


def _heading(text: str, line: str = "-") -> list[str]:
    return ["", text, line * len(text)]


def _wrapped(text: str, first: str = "") -> list[str]:
    return textwrap.wrap(
        text,
        _WIDTH,
        initial_indent=first,
        subsequent_indent=" " * len(first),
        break_long_words=False,
        break_on_hyphens=False,
    )


def _minute(moment: str) -> str:
    return moment[:16].replace("T", " ")


def sheet_note(rows: int) -> str | None:
    if rows < _MAX_SHEET_ROWS:
        return None
    return (
        f"Excel and other spreadsheets show only the first {_MAX_SHEET_ROWS:,} lines of a file, so they cannot show all"
        " positions. Read the file with a program such as R or Python, or export less: stricter filters, or the detail 30s."
    )


# --- Reading it again -------------------------------------------------------------------------------------------


def about_of(folder: Path) -> dict[str, Any] | None:
    """The content of ``about.json`` if the folder is an export."""
    file = folder / ABOUT
    try:
        if file.stat().st_size > _MAX_BYTES:
            return None
        about = json.loads(file.read_bytes())
    except (OSError, ValueError, RecursionError):
        return None
    return about if isinstance(about, dict) and about.get("format") == FORMAT else None


def files_of(about: Mapping[str, Any]) -> set[str]:
    """Names of what the export has written."""
    names = (entry.get("name") for entry in _list(about.get("files")) if isinstance(entry, dict))
    written = {name for name in names if isinstance(name, str)}
    if about.get("labels"):
        written |= {LABELS, SUMS}
    return {ABOUT, README, *written}


def positions_of(folder: Path) -> Path | None:
    """The file of an export that can be imported."""
    names = ("points.parquet", "points.csv", "traffic.parquet")
    return next((folder / name for name in names if (folder / name).is_file()), None)


def origins_of(about: Mapping[str, Any]) -> list[Origin]:
    """The sources of the data, each with its own licence."""
    sources = [entry for entry in _list(about.get("sources")) if isinstance(entry, dict)]
    return [Origin(_text(entry.get("name")) or None, _licence(entry.get("licence"))) for entry in sources]


def area_of(about: Mapping[str, Any]) -> Area | None:
    """The area to which the first import had cut the recording. Tracks that end at its edge did not vanish there."""
    try:
        return Area(**about["area"])
    except (KeyError, TypeError, ValueError):
        return None


def _licence(entry: Any) -> Licence | None:
    if not isinstance(entry, dict) or not _text(entry.get("name")):
        return None
    allowed = entry.get("redistributable")
    return Licence(
        _text(entry["name"]),
        _text(entry.get("attribution")),
        _text(entry.get("url")),
        allowed if isinstance(allowed, bool) else None,
    )


def types_of(about: Mapping[str, Any], file: str) -> dict[str, str]:
    """Column -> type for one file of the export. They become a part of a query, so only known ones are used."""
    found = [
        entry for entry in _list(about.get("files")) if isinstance(entry, dict) and entry.get("name") == file
    ]
    columns = [
        column for entry in found for column in _list(entry.get("columns")) if isinstance(column, dict)
    ]
    return {
        column["name"]: column["type"]
        for column in columns
        if isinstance(column.get("name"), str)
        and isinstance(column.get("type"), str)
        and _TYPE.fullmatch(column["type"])
    }


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _text(value: Any) -> str:
    return " ".join(value.split())[:_MAX_TEXT] if isinstance(value, str) else ""
