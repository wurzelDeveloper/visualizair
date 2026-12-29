"""Write a result for other programs: CSV and Parquet per table, charts as files, and where it all comes from."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from ..disk import names_in
from ..exports.terms import Terms
from .errors import ParameterError
from .result import Result
from .tables import plain_value, write_csv

#: A chart gets its data into the file up to here, so that it opens anywhere by itself.
_MAX_CHART_ROWS = 50_000


def export(result: Result, folder: Path, terms: Terms, overwrite: bool = False) -> list[Path]:
    """Write the files and return them. An existing folder with content needs ``overwrite``; other files in it stay.

    ``terms``: source and licence of the recording, which count for what was calculated from it too.
    """
    if folder.exists() and not folder.is_dir():
        raise ParameterError(f"{folder} is a file. Choose a folder.")
    if folder.is_dir() and names_in(folder) and not overwrite:
        raise ParameterError(f"{folder} is not empty. Choose another folder, or add --overwrite.")
    folder.mkdir(parents=True, exist_ok=True)
    files = []
    for table in result.tables:
        files += [folder / f"{table.name}.csv", folder / f"{table.name}.parquet"]
        write_csv(table.arrow, files[-2])
        pq.write_table(table.arrow, files[-1], compression="zstd")
    for number, chart in enumerate(result.charts, 1):
        if chart.image is not None:
            files.append(folder / f"chart-{number}.png")
            files[-1].write_bytes(chart.image)
        else:
            files.append(folder / f"chart-{number}.vl.json")
            _write_json(files[-1], _with_data(chart.spec, result))
    files.append(folder / "about.json")
    origin = {name: value for name, value in result.origin.items() if name != "path"}
    about = {**origin, "facts": result.facts, "notes": result.notes}
    _write_json(files[-1], {**about, "sources": terms.sources, "terms": terms.sentences})
    return files


def _with_data(spec: dict[str, Any], result: Result) -> dict[str, Any]:
    text = json.dumps(spec)
    used = [
        table
        for table in result.tables
        if json.dumps({"name": table.name}) in text and len(table) <= _MAX_CHART_ROWS
    ]
    if not used:
        return spec
    return {
        **spec,
        "datasets": {**{t.name: plain_value(t.arrow.to_pylist()) for t in used}, **spec.get("datasets", {})},
    }


def _write_json(file: Path, content: Any) -> None:
    file.write_text(json.dumps(content, indent=2, allow_nan=False, ensure_ascii=False), encoding="utf-8")
