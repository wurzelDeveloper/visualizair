"""Colour and opacity of each flight, for charts that look like the map.

The browser has the same steps in web/sdk/src/style/flights.ts; tests/style_cases.json keeps the two together.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from typing import Any, NamedTuple

from .domain import robust_domain, scale_index
from .match import Value, matches, plain
from .vocabulary import COLUMNS, VARIABLES, default_scale

#: Palette names for the values of a column when the style names no colours, most frequent value first.
CATEGORIES = ("blue", "orange", "green", "yellow", "purple")


class FlightLook(NamedTuple):
    #: "#rrggbb", or None if the colour changes along the track.
    color: str | None
    #: 0 if a rule hides the flight.
    opacity: float


def auto_opacity(flights: int) -> float:
    """The opacity "auto": the more flights are drawn, the fainter each one, so that few can be seen and many read.

    0.8 up to 30 flights, 0.53 for 150, 0.32 for 1,000 and 0.15 from about 19,000 on, a full day over a country.
    """
    return min(0.8, max(0.15, 0.8 * (30 / max(flights, 1)) ** 0.26))


def flight_looks(style: dict[str, Any], flights: Any) -> list[FlightLook]:
    """``flights`` is an Arrow table, a DuckDB relation, or a list of dictionaries; all flights, as the range counts."""
    if hasattr(flights, "to_arrow_table"):
        flights = flights.to_arrow_table()
    rows = flights.to_pylist() if hasattr(flights, "to_pylist") else list(flights)
    tracks = style["tracks"]
    colors = _colors(style, rows)
    looks = []
    for row, color in zip(rows, colors, strict=True):
        opacity, hidden = None, False
        for rule in tracks["rules"]:
            if all(
                name in row and matches(wanted, plain(row[name])) for name, wanted in rule["when"].items()
            ):
                color = rule.get("color", color)
                opacity = rule.get("opacity", opacity)
                hidden = hidden or "show" in rule  # for good: no later rule shows the flight again
        looks.append((color, 0 if hidden else opacity))
    base = tracks["opacity"]
    if base == "auto":
        base = auto_opacity(sum(opacity != 0 for _, opacity in looks))
    return [FlightLook(color, base if opacity is None else opacity) for color, opacity in looks]


def _colors(style: dict[str, Any], rows: list[Mapping[str, Any]]) -> list[str | None]:
    color = style["tracks"]["color"]
    if isinstance(color, str):
        return [color] * len(rows)
    by = color["by"]
    if by in VARIABLES:
        return [None] * len(rows)
    grey = style["palette"]["grey"]
    if not any(by in row for row in rows):
        return [grey] * len(rows)
    # Empty text is a missing value, as in the filters of the page.
    values = [None if row.get(by) == "" else plain(row.get(by)) for row in rows]
    if "scale" not in color and any(isinstance(row.get(by), dt.date) for row in rows):
        color = {**color, "scale": "time"}
    return list(map(_paint(style, color, values), values))


def _paint(style: dict[str, Any], color: dict[str, Any], values: list[Value]) -> Callable[[Value], str]:
    other = color.get("other", style["palette"]["grey"])
    numbers = [value for value in values if _is_number(value)]
    if "values" in color:
        colors = color["values"]
    elif numbers:
        return _scale_paint(
            style["scales"][color.get("scale", default_scale(color["by"]))], color["by"], numbers
        )
    else:
        colors = dict(
            zip(_by_frequency(values), (style["palette"][name] for name in CATEGORIES), strict=False)
        )
    return lambda value: other if value is None else colors.get(_text(value), other)


def _scale_paint(scale: dict[str, Any], by: str, numbers: list[float]) -> Callable[[Value], str]:
    column = COLUMNS.get(by)
    to_si = column.to_si if column and scale["unit"] else 1.0
    log = scale["type"] == "log"
    si = [number * to_si for number in numbers]
    domain = scale["domain"] or robust_domain(si, si, scale["factor"], log) or (0.0, 1.0)

    def paint(value: Value) -> str:
        if not _is_number(value):
            return scale["missing"]
        return scale["colors"][scale_index(value * to_si, domain, log)]

    return paint


def _is_number(value: Value) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _by_frequency(values: Iterable[Value]) -> list[str]:
    counts = Counter(_text(value) for value in values if value is not None)
    return sorted(counts, key=lambda text: (-counts[text], text))


def _text(value: Value) -> str:
    """As JavaScript writes it: true, 1, 2.5."""
    if isinstance(value, bool):
        return str(value).lower()
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)
