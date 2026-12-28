"""Tables as the page reads them: Arrow with few types, so that a column is one typed array without conversion.

One record batch without compression. Numbers and times are float64, times in seconds since 1970; null, NaN and infinity
are null. Whole numbers beyond 2**53, which float64 would round, are texts. Texts are dictionary-encoded where that is
smaller. Lists hold float64, texts or lists.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc

from .layers import numbers, query_cells
from .tables import EXACT, Table

#: More rows do not help on a map and take much memory. Exports are complete.
MAX_ROWS = 2_000_000


@dataclass(frozen=True)
class PageTable:
    arrow: pa.Table
    #: ``TableInfo`` in web/sdk/src/plugin/types.ts
    info: dict[str, Any]


def page_table(table: Table, cells: Iterable[str] = (), max_rows: int | None = None) -> PageTable:
    """``cells`` are columns with hexagons. Their centres are added as ``<cell>_longitude`` and ``<cell>_latitude``."""
    if max_rows is None:
        max_rows = MAX_ROWS
    rows = table.arrow.slice(0, max_rows)
    fields, columns, infos = [], [], []
    for name in rows.column_names:
        kind = table.kind(name)
        values = _values(rows[name])
        if kind == "number" and not pa.types.is_floating(values.type):
            kind = "text"
        fields.append(pa.field(name, values.type, metadata={"kind": "time"} if kind == "time" else None))
        columns.append(values)
        described = table.column(name)
        infos.append(
            {
                "name": name,
                "title": described.title or name,
                "unit": described.unit,
                "decimals": described.decimals,
                "hidden": described.hidden,
                "event": described.event,
                "kind": kind,
            }
        )
    for cell in cells:
        centres = query_cells("hex_longitude(cell), hex_latitude(cell)", rows[cell])
        for name, values in zip(("longitude", "latitude"), centres.columns, strict=True):
            if f"{cell}_{name}" not in rows.column_names:
                fields.append(pa.field(f"{cell}_{name}", pa.float64()))
                columns.append(values.cast(pa.float64()))
    arrow = pa.table(columns, schema=pa.schema(fields)).combine_chunks()
    link = table.link
    return PageTable(
        arrow,
        {
            "name": table.name,
            "title": table.title or table.name,
            "rows": len(table),
            "truncated": len(table) > max_rows,
            "columns": infos,
            "flights": link and {"table": link.table.name, "on": link.on, "flight": link.flight},
        },
    )


def write_arrow(arrow: pa.Table, file: Path) -> None:
    batches = arrow.to_batches()  # one, because its columns have one chunk; none if there are no rows
    batch = batches[0] if batches else pa.RecordBatch.from_pylist([], schema=arrow.schema)
    with pa.OSFile(str(file), "wb") as sink, pa.ipc.new_stream(sink, arrow.schema) as stream:
        stream.write_batch(batch)


def _values(values: pa.ChunkedArray) -> pa.ChunkedArray:
    type_ = values.type
    if pa.types.is_boolean(type_):
        return values
    if pa.types.is_list(type_):
        return values.cast(_list_type(type_), safe=False)
    if pa.types.is_string(type_):
        return _texts(values)
    whole = pa.types.is_integer(type_) or (pa.types.is_decimal(type_) and type_.scale == 0)
    if whole and (largest := pc.max(pc.abs(values)).as_py()) is not None and abs(largest) > EXACT:
        return _texts(values.cast(pa.string()))
    plain = numbers(values)
    if plain.null_count < len(plain):
        plain = pc.if_else(pc.is_finite(plain), plain, pa.scalar(None, pa.float64()))
    return plain


def _list_type(type_: pa.DataType) -> pa.DataType:
    if pa.types.is_list(type_):
        return pa.list_(_list_type(type_.value_type))
    return type_ if pa.types.is_string(type_) or pa.types.is_boolean(type_) else pa.float64()


def _texts(values: pa.ChunkedArray) -> pa.ChunkedArray:
    """An encoded text costs 4 bytes and shares its letters; the page then also makes each text only once."""
    encoded = values.combine_chunks().dictionary_encode()
    if isinstance(encoded, pa.ChunkedArray):
        encoded = encoded.unify_dictionaries().combine_chunks()
    if encoded.nbytes < values.nbytes:
        return pa.chunked_array([encoded])
    return values
