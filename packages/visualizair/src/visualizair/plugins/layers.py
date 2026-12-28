"""What a result draws on the map: ``vz.layers``.

    vz.layers.Hexagons(cells, fill="minutes")
    vz.layers.Points(airports, radius="movements", label="airport")
    vz.layers.Flights(delays, color=vz.layers.Color("delay_min", scale="number", domain=(0, 60)))

``fill`` and ``color`` are the name of a column, a colour ("#a04300", or a name of the palette such as "orange", which
follows the dark and the light mode), or ``Color`` for a column with its own scale. Every layer also takes ``title``,
``tooltip`` (a list of columns; default: all visible ones), ``opacity`` (0 to 1) and ``visible``.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal

import duckdb
import pyarrow as pa
import pyarrow.compute as pc

from .. import hexagons
from ..style import load as load_style
from ..style.colors import UnknownColor, check_color, suggest, to_hex
from ..style.domain import robust_domain
from .errors import PluginError
from .tables import Table, plain_value

__all__ = ["Color", "Custom", "Flights", "Hexagons", "Lines", "Points", "Polygons"]

#: The style has so many colours that can be told apart. All further values are "other".
MAX_CATEGORIES = 5


@dataclass(frozen=True)
class Color:
    """Colour by the values of a column.

    ``scale``: a scale of the style ("density", "altitude", "speed", ...) or a colour map ("viridis", ...).
    ``type``: "linear" or "log"; None: as in the scale, but linear if there are values below zero. ``domain``: values of
    the first and the last colour; None: the range of the data without the outermost 1 % on each side. Values beyond get
    the colour of the end, which the legend marks with ≤ and ≥. On a log scale zero gets the first colour, and values
    below zero that of "no value".
    A column of texts gets one colour for each of its most frequent values instead; ``scale`` is not used then.
    """

    by: str
    scale: str = "density"
    type: Literal["linear", "log"] | None = None
    domain: tuple[float, float] | None = None

    def __post_init__(self) -> None:
        if self.type not in ("linear", "log", None):
            raise PluginError(f'type of a colour scale must be "linear" or "log", not {self.type!r}')
        if self.domain is None:
            return
        try:
            low, high = map(float, self.domain)
        except (TypeError, ValueError):
            low = high = math.nan
        if not (math.isfinite(low) and math.isfinite(high) and low < high):
            raise PluginError(f"domain must be two numbers, the smaller one first, not {self.domain!r}")
        if self.type == "log" and low <= 0:
            raise PluginError("domain of a log scale must begin above 0")
        object.__setattr__(self, "domain", (low, high))


Paint = str | Color


@dataclass(kw_only=True)
class Layer:
    """What all layers have. ``specification`` gives ``LayerSpec`` of web/sdk/src/plugin/types.ts."""

    kind: ClassVar[str]
    table: Table = field(kw_only=False)
    title: str | None = None
    tooltip: Sequence[str] | None = None
    opacity: float | None = None
    visible: bool = True

    def __post_init__(self) -> None:
        name = type(self).__name__
        if not isinstance(self.table, Table):
            raise PluginError(f"{name} needs a table made by ctx.table, not {type(self.table).__name__}")
        if self.title is not None and not isinstance(self.title, str):
            raise PluginError(f"{name}: title must be a text, not {self.title!r}")
        if self.tooltip is not None:
            if isinstance(self.tooltip, str) or not isinstance(self.tooltip, Sequence):
                raise PluginError(
                    f'{name}: tooltip must be a list of columns, such as ["minutes", "flights"]'
                )
            for column in self.tooltip:
                self.table.check_column(column)
        if self.opacity is not None and not (
            isinstance(self.opacity, (int, float)) and 0 <= self.opacity <= 1
        ):
            raise PluginError(f"{name}: opacity must be a number from 0 to 1, not {self.opacity!r}")
        self._check()

    def _check(self) -> None:
        """Mistakes in the fields of this kind of layer."""

    def _fields(self, look: Look) -> dict[str, Any]:
        raise NotImplementedError

    def specification(self, id: str, look: Look) -> dict[str, Any]:
        tooltip = self.tooltip
        if tooltip is None:
            names = self.table.arrow.column_names
            tooltip = [n for n in names if not self.table.column(n).hidden and self.table.kind(n) != "list"]
        return {
            "kind": self.kind,
            "id": id,
            "title": self.title or self.table.title or self.table.name,
            "table": self.table.name,
            "tooltip": list(tooltip),
            "opacity": self.opacity,
            "visible": bool(self.visible),
            **self._fields(look),
        }


@dataclass
class Hexagons(Layer):
    """Cells of the hexagon grid (``hex_cell`` in SQL). All cells of one layer have the same level."""

    kind: ClassVar[str] = "hexagons"
    cell: str = "cell"
    fill: Paint = field(kw_only=True)

    def _check(self) -> None:
        self.table.check_whole_numbers(self.cell, "cells of hex_cell()")
        _check_paint(self.table, self.fill)
        self.table.hide(self.cell)

    def _fields(self, look: Look) -> dict[str, Any]:
        level = _level(self.table, self.cell)
        return {"cell": self.cell, "level": level, "fill": look.paint(self.table, self.fill)}


@dataclass
class Points(Layer):
    """Circles. ``radius`` in pixels, or a column: then the area is proportional to the value, and the largest value
    gets the second number of ``radius_range``. ``label`` is a column with a text beside each point."""

    kind: ClassVar[str] = "points"
    longitude: str = "longitude"
    latitude: str = "latitude"
    radius: float | str = 6
    radius_range: tuple[float, float] = (4, 30)
    fill: Paint = "blue"
    label: str | None = None

    def _check(self) -> None:
        self.table.check_numbers(self.longitude)
        self.table.check_numbers(self.latitude)
        if isinstance(self.radius, str):
            self.table.check_numbers(self.radius)
        elif not _is_size(self.radius):
            raise PluginError(
                f"Points: radius must be a number of pixels or the name of a column, not {self.radius!r}"
            )
        if len(self.radius_range) != 2 or not all(map(_is_size, self.radius_range)):
            raise PluginError("Points: radius_range must be two numbers of pixels, such as (4, 30)")
        if self.label is not None:
            self.table.check_column(self.label)
        _check_paint(self.table, self.fill)

    def _fields(self, look: Look) -> dict[str, Any]:
        radius: Any = self.radius
        if isinstance(radius, str):
            largest = pc.max(_finite(self.table, radius)).as_py()
            radius = {
                "by": radius,
                "max": largest if largest is not None and largest > 0 else 1.0,
                "range": list(self.radius_range),
            }
        return {
            "longitude": self.longitude,
            "latitude": self.latitude,
            "radius": radius,
            "fill": look.paint(self.table, self.fill),
            "label": self.label,
        }


@dataclass
class Lines(Layer):
    """Straight lines from ``start`` to ``end``, each a pair of columns (longitude, latitude). ``width`` in pixels."""

    kind: ClassVar[str] = "lines"
    start: tuple[str, str] = field(kw_only=True)
    end: tuple[str, str] = field(kw_only=True)
    color: Paint = "blue"
    width: float = 2

    def _check(self) -> None:
        for name, pair in (("start", self.start), ("end", self.end)):
            if isinstance(pair, str) or len(pair) != 2:
                raise PluginError(f"Lines: {name} must be two columns, longitude and latitude")
            for column in pair:
                self.table.check_numbers(column)
        if not _is_size(self.width):
            raise PluginError(f"Lines: width must be a number of pixels, not {self.width!r}")
        _check_paint(self.table, self.color)

    def _fields(self, look: Look) -> dict[str, Any]:
        return {
            "start": list(self.start),
            "end": list(self.end),
            "color": look.paint(self.table, self.color),
            "width": self.width,
        }


@dataclass
class Polygons(Layer):
    """Areas. ``ring`` is a column with a list of [longitude, latitude] per row. ``line``: a colour for the border."""

    kind: ClassVar[str] = "polygons"
    ring: str = "ring"
    fill: Paint = "blue"
    line: str | None = None

    def _check(self) -> None:
        self.table.check_column(self.ring)
        type_ = self.table.arrow.schema.field(self.ring).type
        point = type_.value_type if pa.types.is_list(type_) else None
        number = point.value_type if point and pa.types.is_list(point) else None
        if number is None or not (
            pa.types.is_floating(number) or pa.types.is_integer(number) or pa.types.is_decimal(number)
        ):
            raise PluginError(
                f'Table "{self.table.name}": the column "{self.ring}" must hold a list of [longitude, latitude]'
                " in each row"
            )
        _check_paint(self.table, self.fill)
        if self.line is not None:
            _check_color(self.line)
        self.table.hide(self.ring)

    def _fields(self, look: Look) -> dict[str, Any]:
        line = None if self.line is None else _color(self.line)
        return {"ring": self.ring, "fill": look.paint(self.table, self.fill), "line": line}


@dataclass
class Flights(Layer):
    """Colours the tracks by one value per flight. Flights that are not in the table are dimmed."""

    kind: ClassVar[str] = "flights"
    flight: str = "flight_id"
    color: Paint = field(kw_only=True)

    def _check(self) -> None:
        self.table.check_whole_numbers(self.flight, "flight ids")
        _check_paint(self.table, self.color)

    def _fields(self, look: Look) -> dict[str, Any]:
        return {"flight": self.flight, "color": look.paint(self.table, self.color)}


class Custom(Layer):
    """Drawn by the layer ``kind`` that ``web/index.js`` of the plugin defines. It gets all further ``options``."""

    def __init__(
        self,
        kind: str,
        table: Table,
        /,
        *,
        title: str | None = None,
        tooltip: Sequence[str] | None = None,
        opacity: float | None = None,
        visible: bool = True,
        **options: Any,
    ):
        if not isinstance(kind, str) or not kind:
            raise PluginError(
                f"Custom: the first argument is the name of the layer in web/index.js, not {kind!r}"
            )
        self.layer = kind
        self.options = plain_value(options)
        super().__init__(table, title=title, tooltip=tooltip, opacity=opacity, visible=visible)

    kind = "custom"

    def _fields(self, look: Look) -> dict[str, Any]:
        return {"layer": self.layer, "options": self.options}


class Look:
    """Turns ``fill`` and ``color`` into ``ColorSpec``, with the scales of a style."""

    def __init__(self, scales: dict[str, Any] | None = None):
        self._scales = load_style().values["scales"] if scales is None else scales

    def paint(self, table: Table, paint: Paint) -> dict[str, Any]:
        if isinstance(paint, str):
            if paint not in table.arrow.column_names:
                return {"color": _color(paint)}
            paint = Color(paint)
        if table.kind(paint.by) in ("text", "boolean"):
            values = _most_frequent(table, paint.by)
            return {"by": paint.by, "scale": None, "type": None, "domain": None, "values": values}
        if paint.scale not in self._scales:
            raise PluginError(
                f'There is no colour scale "{paint.scale}"{suggest(paint.scale, list(self._scales))}'
            )
        type_ = paint.type
        if type_ is None and self._scales[paint.scale]["type"] == "log" and _has_negative(table, paint.by):
            type_ = "linear"
        log = (type_ or self._scales[paint.scale]["type"]) == "log"
        return {
            "by": paint.by,
            "scale": paint.scale,
            "type": type_,
            "domain": list(paint.domain or _domain(table, paint.by, log)),
            "values": None,
        }


def specifications(layers: Sequence[Layer], look: Look) -> list[dict[str, Any]]:
    """The layers for the page. The ids stay the same when the analysis runs again, so that settings are kept."""
    found: list[dict[str, Any]] = []
    for layer in layers:
        id = base = f"{layer.table.name}-{layer.layer if isinstance(layer, Custom) else layer.kind}"
        number = 1
        while any(id == other["id"] for other in found):
            number += 1
            id = f"{base}-{number}"
        found.append(layer.specification(id, look))
    return found


def layer_of(spec: dict[str, Any], tables: dict[str, Table]) -> Layer:
    """The layer that a stored specification came from."""
    common = {name: spec[name] for name in ("title", "tooltip", "opacity", "visible")}
    table = tables[spec["table"]]
    if spec["kind"] == "custom":
        return Custom(spec["layer"], table, **common, **spec["options"])
    given = {k: v for k, v in spec.items() if k not in (*common, "kind", "id", "table", "level")}
    for name in ("fill", "color"):
        if name in given:
            given[name] = _paint_of(given[name])
    if isinstance(radius := given.get("radius"), dict):
        given |= {"radius": radius["by"], "radius_range": tuple(radius["range"])}
    layer = next(kind for kind in Layer.__subclasses__() if kind.kind == spec["kind"])
    return layer(table, **common, **given)


def _paint_of(spec: dict[str, Any]) -> Paint:
    if "color" in spec:
        return spec["color"]
    if spec["scale"] is None:
        return Color(spec["by"])
    return Color(spec["by"], spec["scale"], spec["type"], tuple(spec["domain"]))


def _check_paint(table: Table, paint: Paint) -> None:
    if isinstance(paint, Color):
        table.check_column(paint.by)
        by = paint.by
    elif isinstance(paint, str):
        if paint not in table.arrow.column_names:
            _check_color(paint, table)
            return
        by = paint
    else:
        raise PluginError(
            f'A colour must be a column, a colour such as "#a04300", or Color(...), not {paint!r}'
        )
    if table.kind(by) == "list":
        raise PluginError(f'Table "{table.name}": the column "{by}" holds lists, which have no colour')


def _check_color(text: str, table: Table | None = None) -> None:
    palette = load_style().values["palette"]
    try:
        check_color(text, palette)
    except UnknownColor:
        names = [*(table.arrow.column_names if table else ()), *palette]
        where = (
            f'a column of the table "{table.name}" nor a colour' if table else "a colour nor in the palette"
        )
        raise PluginError(f'"{text}" is neither {where}{suggest(text, names)}') from None
    except ValueError as error:
        raise PluginError(str(error)) from None


def _color(text: str) -> str:
    """Names of the palette stay, because they mean another colour in the dark than in the light mode."""
    return text if text in load_style().values["palette"] else to_hex(text)


def _is_size(value: Any) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(value) and value >= 0


def _finite(table: Table, name: str) -> pa.ChunkedArray:
    """The usable values of a column of numbers or times (as seconds since 1970)."""
    values = numbers(table.arrow[name])
    return values.filter(pc.is_finite(values))


def numbers(values: pa.ChunkedArray) -> pa.ChunkedArray:
    """Numbers, or times as seconds since 1970, as float64 with nulls."""
    type_ = values.type
    if pa.types.is_date(type_):
        values = values.cast(pa.timestamp("s"))
        type_ = values.type
    if pa.types.is_timestamp(type_):
        ticks = {"s": 1.0, "ms": 1e3, "us": 1e6, "ns": 1e9}[type_.unit]
        return pc.divide(values.cast(pa.int64()).cast(pa.float64(), safe=False), ticks)
    return values.cast(pa.float64(), safe=False)


def _domain(table: Table, name: str, log: bool) -> tuple[float, float]:
    """The range of the values without outliers, so that a few wrong ones do not use up the scale."""
    values = _finite(table, name)
    if log:
        values = values.filter(pc.greater(values, 0.0))
    if len(values) == 0:
        return (1.0, 10.0) if log else (0.0, 1.0)
    low, high = pc.quantile(values, q=[0.01, 0.99]).to_pylist()
    return robust_domain([low], [high], 1.0, log)


def _has_negative(table: Table, name: str) -> bool:
    return bool(pc.any(pc.less(_finite(table, name), 0.0)).as_py())


def _most_frequent(table: Table, name: str) -> list[str]:
    counts = pc.value_counts(table.arrow[name].cast(pa.string()).drop_null()).to_pylist()
    counts.sort(key=lambda entry: (-entry["counts"], entry["values"]))
    return [entry["values"] for entry in counts[:MAX_CATEGORIES]]


def _level(table: Table, name: str) -> int:
    facts = query_cells("min(hex_level(cell)) AS lowest, max(hex_level(cell)) AS highest", table.arrow[name])
    lowest, highest = facts["lowest"][0].as_py(), facts["highest"][0].as_py()
    if lowest is None:  # no cells
        return hexagons.LEVELS[0]
    if not hexagons.LEVELS[0] <= lowest <= highest <= hexagons.LEVELS[1]:
        raise PluginError(f'Table "{table.name}": the column "{name}" does not hold cells made by hex_cell()')
    if lowest != highest:
        raise PluginError(
            f'Table "{table.name}": the cells in "{name}" are of several levels ({lowest} to {highest}).'
            " Make a table and a layer for each"
        )
    return lowest


def query_cells(columns: str, cells: pa.ChunkedArray) -> pa.Table:
    """Use the SQL functions of the hexagon grid on a column ``cell``, in the order of the rows."""
    with duckdb.connect(config={"threads": 2}) as con:
        for macro in hexagons.MACROS:
            con.execute(macro)
        con.register("cells", pa.table({"cell": cells.cast(pa.int64())}))
        return con.sql(f"SELECT {columns} FROM cells").to_arrow_table()
