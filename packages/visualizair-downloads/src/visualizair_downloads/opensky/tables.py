"""Files with what OpenSky has sent. Each is there only if it is complete, so a download that broke goes on behind it."""

from __future__ import annotations

import errno
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import TYPE_CHECKING

import visualizair as vz
from visualizair import patient

if TYPE_CHECKING:
    import pyarrow as pa

#: Of the positions, with the names that the profile "opensky-state-vectors" of the engine knows.
COLUMNS = {
    "time": "int64",
    "icao24": "string",
    "lat": "double",
    "lon": "double",
    "velocity": "double",
    "heading": "double",
    "vertrate": "double",
    "callsign": "string",
    "onground": "bool",
    "squawk": "string",
    "baroaltitude": "double",
    "geoaltitude": "double",
    "lastposupdate": "double",
    "lastcontact": "double",
}
#: Rows that are collected before they are written.
GROUP_ROWS = 200_000


def schema_of(columns: Mapping[str, str]) -> pa.Schema:
    import pyarrow as pa

    return pa.schema([(name, pa.type_for_alias(kind)) for name, kind in columns.items()])


def write(path: Path, schema: pa.Schema, batches: Iterator[pa.RecordBatch]) -> int:
    """Beside it first. Without rows the file is there as well, because it says that this time is done."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    new = path.with_name(f"{path.name}.part")
    rows = 0
    try:
        with pq.ParquetWriter(new, schema, compression="zstd") as writer:
            for group in _groups(batches):
                writer.write_table(pa.Table.from_batches(group, schema))
                rows += sum(batch.num_rows for batch in group)
        patient.replace(new, path)
    except OSError as error:
        if error.errno != errno.ENOSPC:
            raise
        problem = f"The disk with {path.parent.parent} is full. Make room and start the download again."
    else:
        return rows
    finally:
        patient.unlink(new)
    raise vz.DownloadError(problem)


def _groups(batches: Iterator[pa.RecordBatch]) -> Iterator[list[pa.RecordBatch]]:
    """A page of the server is small, and many small groups make a file slow to read."""
    group: list[pa.RecordBatch] = []
    rows = 0
    for batch in batches:
        group.append(batch)
        rows += batch.num_rows
        if rows >= GROUP_ROWS:
            yield group
            group, rows = [], 0
    if group:
        yield group


def rows_in(path: Path) -> int | None:
    """None: it is not there, or it was damaged and is gone now."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    try:
        return pq.read_metadata(path).num_rows
    except FileNotFoundError:
        return None
    except (pa.ArrowException, OSError):
        patient.unlink(path)
        return None
