"""Mistakes in Vega-Lite charts that would leave them empty in the page without a word."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from ..style.colors import suggest
from .errors import PluginError
from .tables import Table

_MARKS = (
    *(
        "arc",
        "area",
        "bar",
        "boxplot",
        "circle",
        "errorband",
        "errorbar",
        "geoshape",
        "image",
        "line",
        "point",
    ),
    *("rect", "rule", "square", "text", "tick", "trail"),
)
#: Charts in a chart.
_PARTS = ("layer", "concat", "hconcat", "vconcat", "spec")
#: What these make has names that depend on the data or on further settings.
_FREE_NAMES = {"pivot", "fold", "lookup", "regression", "loess", "density", "quantile", "flatten"}

Spec = Mapping[str, Any]


def check_chart(spec: Spec, tables: list[Table]) -> None:
    """Looks for wrong tables, columns and marks. What a chart calculates itself is not checked."""
    _check_data(spec, [table.name for table in tables])
    by_name = {table.name: table for table in tables if table.name not in spec.get("datasets", {})}
    _check_part(spec, by_name, {}, [], {})


def _check_part(
    spec: Spec, tables: dict[str, Table], data: Spec, transforms: list[Any], encoding: Spec
) -> None:
    """``data``, ``transforms`` and ``encoding`` come from the charts around this one."""
    if spec.get("data") is not None:
        data, transforms = spec["data"], []
    transforms = [*transforms, *(spec.get("transform") or [])]
    encoding = {**encoding, **(spec.get("encoding") or {})}
    inner = [part for name in _PARTS for part in _listed(spec.get(name))]
    for part in inner:
        if isinstance(part, Mapping):
            _check_part(part, tables, data, transforms, encoding)
    mark = spec.get("mark")
    if inner or mark is None:
        return
    mark = mark.get("type") if isinstance(mark, Mapping) else mark
    if mark not in _MARKS:
        raise PluginError(
            f'A chart has the mark "{mark}", which Vega-Lite does not know{suggest(str(mark), _MARKS)}'
        )
    table = tables.get(str(data.get("name"))) if _is_reference(data) else None
    if table is None or any(_FREE_NAMES & set(step) for step in transforms if isinstance(step, Mapping)):
        return
    made = set(_made(transforms))
    for field in _fields(encoding):
        _check_field(field, table, made)


def _check_field(field: str, table: Table, made: set[str]) -> None:
    names = table.arrow.column_names
    if field in names and re.search(r"[.\[\]]", field):
        escaped = re.sub(r"([.\[\]])", r"\\\\\1", field)
        raise PluginError(
            f'A chart uses the column "{field}". Vega-Lite takes the . and [ in it for a part of another column.'
            f' Rename the column, or write "{escaped}"'
        )
    # The part before the first . or [ that has no backslash is the column.
    name = re.sub(r"\\(.)", r"\1", re.match(r"(?:\\.|[^.\[\\])*", field)[0])
    if name not in names and name not in made:
        raise PluginError(
            f'A chart uses the column "{name}", which the table "{table.name}" does not have'
            f"{suggest(name, [*names, *sorted(made)])}"
        )


def _fields(encoding: Spec) -> Iterable[str]:
    for channel in encoding.values():
        for definition in _listed(channel):
            if isinstance(definition, Mapping):
                # {"repeat": "column"} stands for several fields.
                if isinstance(definition.get("field"), str):
                    yield definition["field"]
                yield from _fields({"condition": definition.get("condition")})


def _made(transforms: list[Any]) -> Iterable[str]:
    """The names after "as", wherever they are in a transform."""
    for step in transforms:
        if isinstance(step, Mapping):
            for key, value in step.items():
                if key == "as":
                    yield from (name for name in _listed(value) if isinstance(name, str))
                else:
                    yield from _made(_listed(value))


def _listed(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [] if value is None else [value]


def _check_data(spec: Spec, tables: list[str]) -> None:
    used = list(_data_of(spec))
    # Data in the chart itself can have a name too: {"name": ..., "values": ...} or {"name": ..., "sequence": ...}.
    own = [*spec.get("datasets", {}), *(data.get("name") for data in used if not _is_reference(data))]
    for data in used:
        if "url" in data:
            raise PluginError(
                f"A chart loads its data from {data['url']!r}, which the page does not allow. Make a table of the data"
            )
        if _is_reference(data) and data["name"] not in (*own, *tables):
            raise PluginError(
                f'A chart uses the table "{data["name"]}", which the result does not have'
                f"{suggest(str(data['name']), tables)}"
            )


def _is_reference(data: Spec) -> bool:
    return "name" in data and set(data) <= {"name", "format"}


def _data_of(value: Any) -> Iterable[Spec]:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if key == "data" and isinstance(item, Mapping):
                yield item
            # These hold data, in which "data" can be the name of a column.
            if key not in ("datasets", "values"):
                yield from _data_of(item)
    elif isinstance(value, list):
        for item in value:
            yield from _data_of(item)
