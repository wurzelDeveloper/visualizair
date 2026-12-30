"""What an analysis returns: tables, layers of the map, charts, facts and notes."""

from __future__ import annotations

import base64
import contextlib
import datetime as dt
import html
import json
import math
import numbers
import os
import sys
import tempfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from .. import patient
from ..style.colors import suggest
from .chart_check import check_chart
from .errors import PluginError
from .layers import Hexagons, Layer, Look, layer_of, specifications
from .page import MAX_ROWS, page_table, write_arrow
from .recurring import clock_at
from .scope import Scope, in_words
from .tables import Column, Table, plain_value

#: What a notebook and a terminal show of a table.
SHOWN_ROWS, SHOWN_COLUMNS = 10, 12
#: A chart of Vega-Lite has at least one of these.
_VEGA_LITE = ("mark", "layer", "facet", "repeat", "concat", "hconcat", "vconcat")


class Chart:
    """A chart with a title.

    ``spec`` is a Vega-Lite chart (a dictionary, or a chart of Altair), or a figure of matplotlib. With
    ``{"data": {"name": "cells"}}`` a Vega-Lite chart uses the table "cells" of the same result.
    """

    def __init__(self, spec: Any, title: str = ""):
        if not isinstance(title, str):
            raise PluginError(f"The title of a chart must be a text, not {title!r}")
        self.title = title
        #: One of the two is set.
        self.spec: dict[str, Any] | None = None
        self.image: bytes | None = None
        if hasattr(spec, "savefig"):
            self.image = _picture(spec)
        else:
            self.spec = _vega_lite(spec)

    def __repr__(self) -> str:
        return f"Chart({'picture' if self.image else 'Vega-Lite'}, title={self.title!r})"

    def answer(self) -> dict[str, Any]:
        """``ChartSpec`` in web/sdk/src/plugin/types.ts."""
        if self.spec is None:
            return {"kind": "image", "title": self.title}
        return {"kind": "vega-lite", "title": self.title, "spec": self.spec}

    @classmethod
    def _of_image(cls, image: bytes, title: str) -> Chart:
        chart = cls.__new__(cls)
        chart.title, chart.spec, chart.image = title, None, image
        return chart


@dataclass(eq=False, repr=False)
class Result:
    """The result of an analysis.

    ``facts``: a name and a number or text each, shown on top. ``notes``: what a reader must know to interpret the
    result. ``hide_tracks`` hides the tracks of the map while the result is new, for example below a density map.
    Tables that only a layer or ``flights_from`` uses are added by themselves.
    """

    tables: list[Table] = field(default_factory=list)
    layers: list[Layer] = field(default_factory=list)
    charts: list[Chart | Any] = field(default_factory=list)
    facts: dict[str, float | str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    hide_tracks: bool = False

    def __post_init__(self) -> None:
        self._complete()
        #: How the result came about: a part of ``ResultInfo``. Filled in by ``execute``.
        self.origin: dict[str, Any] = {}
        #: The version of the labels that were read, ``labels.version``. None if none were.
        self.labels: str | None = None
        #: Specifications of the layers, with the scales of the style that was used.
        self._layer_specs: list[dict[str, Any]] | None = None
        #: How many rows of a table the page gets.
        self._page_rows = MAX_ROWS

    def _complete(self) -> None:
        """Check everything, and bring it into one form."""
        self.tables = _listed("tables", self.tables, Table, "made by ctx.table, such as tables=[t]")
        self.layers = _listed("layers", self.layers, Layer, "such as layers=[vz.layers.Points(t)]")
        self.notes = _listed(
            "notes", self.notes, str, 'such as notes=["Below 1,000 ft many aircraft are missing."]'
        )
        self.charts = [
            chart if isinstance(chart, Chart) else Chart(chart)
            for chart in _listed("charts", self.charts, object, "such as charts=[figure]")
        ]
        self.facts = _facts(self.facts)
        self._add_used_tables()
        for chart in self.charts:
            if chart.spec is not None:
                check_chart(chart.spec, self.tables)

    def table(self, name: str) -> Table:
        for table in self.tables:
            if table.name == name:
                return table
        raise KeyError(f"There is no table {name!r}{suggest(name, [table.name for table in self.tables])}")

    def prepare(self, look: Look | None = None) -> None:
        """Calculate what the page needs of the layers. Also finds mistakes that only the data show."""
        if self._layer_specs is None:
            self._complete()  # the lists can have grown since the result was made
            self._layer_specs = specifications(self.layers, look or Look())

    def save(self, folder: str | os.PathLike[str], meta: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Write everything into a new folder and return ``ResultInfo``, which is also in ``result.json``.

        ``meta`` are further fields of ``ResultInfo``, such as ``id``, ``dataset`` and ``datasetVersion``. The folder
        appears only when it is complete, and only the user can read it. One that is there already is replaced.
        """
        folder = Path(folder)
        folder.parent.mkdir(parents=True, exist_ok=True)
        # Beside the target, so that it can take its place in one step. mkdtemp makes it private.
        unfinished = Path(tempfile.mkdtemp(prefix=".unfinished-", dir=folder.parent))
        try:
            info = self._write(unfinished, meta or {})
            _replace(folder, unfinished)
        except BaseException:
            patient.remove_folder(unfinished)
            raise
        return info

    def _write(self, folder: Path, meta: Mapping[str, Any]) -> dict[str, Any]:
        self.prepare()
        cells: dict[str, list[str]] = {table.name: [] for table in self.tables}
        for layer in self.layers:
            if isinstance(layer, Hexagons) and layer.cell not in cells[layer.table.name]:
                cells[layer.table.name].append(layer.cell)
        tables = []
        for table in self.tables:
            page = page_table(table, cells[table.name], self._page_rows)
            write_arrow(page.arrow, folder / f"{table.name}.arrow")
            pq.write_table(table.arrow, folder / f"{table.name}.parquet", compression="zstd")
            tables.append(page.info)
        for number, chart in enumerate(self.charts):
            if chart.image is not None:
                (folder / f"chart-{number}.png").write_bytes(chart.image)
        info = {
            **{name: self.origin.get(name, nothing) for name, nothing in _NO_ORIGIN.items()},
            **meta,
            "facts": [{"label": label, "value": value} for label, value in self.facts.items()],
            "notes": self.notes,
            "hideTracks": bool(self.hide_tracks),
            "tables": tables,
            "layers": self._layer_specs,
            "charts": [chart.answer() for chart in self.charts],
        }
        text = json.dumps(info, allow_nan=False, ensure_ascii=False)
        (folder / "result.json").write_text(text, encoding="utf-8")
        return info

    @classmethod
    def load(cls, folder: str | os.PathLike[str]) -> Result:
        """Read a result that ``save`` has written."""
        folder = Path(folder)
        info = json.loads((folder / "result.json").read_text(encoding="utf-8"))
        tables = {}
        for entry in info["tables"]:
            arrow = pq.read_table(folder / f"{entry['name']}.parquet")
            table = tables[entry["name"]] = Table(entry["name"], arrow, entry["title"])
            for column in entry["columns"]:
                time_ = "time" if column["kind"] == "time" else None
                table.columns[column["name"]] = Column(
                    *(column[name] for name in ("title", "unit", "decimals", "hidden")),
                    time_,
                    column.get("event", False),  # results from before there was this field are still good
                )
        for entry in info["tables"]:
            if link := entry["flights"]:
                tables[entry["name"]].flights_from(tables[link["table"]], link["on"], link["flight"])
        result = cls(
            tables=list(tables.values()),
            layers=[layer_of(spec, tables) for spec in info["layers"]],
            charts=[
                Chart(chart["spec"], chart["title"])
                if chart["kind"] == "vega-lite"
                else Chart._of_image((folder / f"chart-{number}.png").read_bytes(), chart["title"])
                for number, chart in enumerate(info["charts"])
            ],
            facts={fact["label"]: fact["value"] for fact in info["facts"]},
            notes=info["notes"],
            hide_tracks=info["hideTracks"],
        )
        result.origin = {name: info[name] for name in _NO_ORIGIN}
        result._layer_specs = info["layers"]
        return result

    def show(self) -> None:
        """Show this result on the map of a page that is open: start it with ``visualizair serve`` before."""
        from .show import show

        show(self)

    def __str__(self) -> str:
        """As a terminal shows it."""
        parts = []
        if self.origin.get("title"):
            parts.append(self.origin["title"])
        if only := in_words(self.origin.get("scope", {})):
            parts.append(f"Only: {only}")
        if self.facts:
            width = max(map(len, self.facts))
            parts.append(
                "\n".join(f"{label:<{width}}  {format_value(value)}" for label, value in self.facts.items())
            )
        parts += [_text_table(table) for table in self.tables]
        if self._pictures:
            parts.append(f"Also: {self._pictures}")
        parts += [f"Note: {note}" for note in self.notes]
        return "\n\n".join(parts) or "An empty result"

    __repr__ = __str__

    def _repr_html_(self) -> str:
        """As a notebook shows it: plain HTML, in which everything from the data is escaped."""
        parts = []
        if self.origin.get("title"):
            parts.append(f"<h4>{html.escape(self.origin['title'])}</h4>")
        if only := in_words(self.origin.get("scope", {})):
            parts.append(f"<p>Only: {html.escape(only)}</p>")
        if self.facts:
            rows = "".join(
                f"<tr><th style='text-align:left'>{html.escape(label)}</th><td>{html.escape(format_value(value))}</td></tr>"
                for label, value in self.facts.items()
            )
            parts.append(f"<table>{rows}</table>")
        parts += [_html_table(table) for table in self.tables]
        for chart in self.charts:
            if chart.image is not None:
                data = base64.b64encode(chart.image).decode()
                title = html.escape(chart.title, quote=True)
                parts.append(
                    f"<p>{title}</p><img alt='{title}' src='data:image/png;base64,{data}' width='600'>"
                )
        if self._pictures:
            parts.append(f"<p>Also: {self._pictures}. result.show() shows them in the open page.</p>")
        parts += [f"<p>Note: {html.escape(note)}</p>" for note in self.notes]
        return "\n".join(parts) or "<p>An empty result</p>"

    @property
    def _pictures(self) -> str:
        """What needs the page to be seen."""
        interactive = sum(chart.spec is not None for chart in self.charts)
        counts = (
            (len(self.layers), "layer of the map", "layers of the map"),
            (interactive, "chart", "charts"),
        )
        return ", ".join(f"{n} {one if n == 1 else many}" for n, one, many in counts if n)

    def _add_used_tables(self) -> None:
        for used in [layer.table for layer in self.layers]:
            if all(used is not table for table in self.tables):
                self.tables.append(used)
        for table in self.tables:  # grows while a linked table has a link itself
            if table.link and all(table.link.table is not other for other in self.tables):
                self.tables.append(table.link.table)
        names = [table.name.lower() for table in self.tables]  # as files they must differ on every system
        for table in self.tables:
            if names.count(table.name.lower()) > 1:
                raise PluginError(f'The result has two tables with the name "{table.name}". Rename one.')


#: The fields of ``ResultInfo`` that say where a result comes from.
_NO_ORIGIN: dict[str, Any] = {
    "id": "",
    "analysis": "",
    "title": "",
    "dataset": "",
    "datasetVersion": "",
    "params": {},
    "scope": Scope().answer(0),
    "flights": 0,
    "created": 0,
    "seconds": 0,
}


def _listed(name: str, given: Any, kind: type, example: str) -> list[Any]:
    if isinstance(given, (str, bytes, Mapping, Table)) or not isinstance(given, Iterable):
        raise PluginError(f"Result: {name} must be a list, {example}")
    values = list(given)
    for value in values:
        if not isinstance(value, kind):
            raise PluginError(f"Result: {name} holds {type(value).__name__}, but must be a list {example}")
    return values


def _facts(given: Any) -> dict[str, float | str]:
    if not isinstance(given, Mapping):
        raise PluginError('Result: facts must be a dictionary, such as facts={"Flights": 12}')
    facts = {}
    for label, value in given.items():
        plain = plain_value(value)
        if isinstance(plain, bool):
            plain = "yes" if plain else "no"
        elif plain is None:
            plain = "unknown"
        elif not isinstance(plain, (int, float, str)):
            raise PluginError(
                f'Result: the fact "{label}" must be a number or a text, not {type(value).__name__}'
            )
        facts[str(label)] = plain
    return facts


def _picture(figure: Any) -> bytes:
    """A figure as PNG with twice the points, so that it is sharp on every screen."""
    import io

    stream = io.BytesIO()
    figure.savefig(stream, format="png", dpi=2 * figure.dpi, bbox_inches="tight")
    pyplot = sys.modules.get("matplotlib.pyplot")
    if pyplot is not None:
        # pyplot keeps every figure in memory, and a notebook would show it a second time.
        pyplot.close(figure)
    return stream.getvalue()


def _vega_lite(spec: Any) -> dict[str, Any]:
    if not isinstance(spec, Mapping) and hasattr(spec, "to_dict"):
        spec = spec.to_dict()
    if not isinstance(spec, Mapping):
        hint = ". Give the figure: axes.figure" if hasattr(spec, "figure") else ""
        raise PluginError(
            "A chart must be a Vega-Lite chart (a dictionary, or a chart of Altair) or a figure of matplotlib,"
            f" not {type(spec).__name__}{hint}"
        )
    if "/vega/" in str(spec.get("$schema", "")) or not any(name in spec for name in _VEGA_LITE):
        raise PluginError(
            'This dictionary is not a Vega-Lite chart, which has "mark" and "encoding". Charts of Plotly and Vega cannot be shown'
        )
    return plain_value(spec)


def _replace(folder: Path, new: Path) -> None:
    if not folder.exists():
        patient.rename(new, folder)
        return
    aside = Path(tempfile.mkdtemp(prefix=".unfinished-", dir=folder.parent))
    old = aside / "old"
    try:
        patient.rename(folder, old)
        patient.rename(new, folder)
    finally:
        if old.exists() and not folder.exists():
            patient.rename(old, folder)
        patient.remove_folder(aside)


# --- Text -------------------------------------------------------------------------------------------------------


def format_value(value: Any, decimals: int | None = None) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        return str(value)
    if decimals is not None:
        return f"{value:,.{decimals}f}"
    if isinstance(value, float) and not value.is_integer():
        return f"{value:,.4g}" if abs(value) < 1000 else f"{value:,.1f}"
    return f"{value:,.0f}"


def _cells(table: Table) -> tuple[list[str], list[list[str]], list[bool]]:
    """Head, first rows and which columns hold numbers, without hidden columns."""
    names = [name for name in table.arrow.column_names if not table.column(name).hidden][:SHOWN_COLUMNS]
    columns = [table.column(name) for name in names]
    head = [
        f"{c.title or name} [{c.unit}]" if c.unit else c.title or name
        for name, c in zip(names, columns, strict=True)
    ]
    texts = []
    for row in table.arrow.select(names).slice(0, SHOWN_ROWS).to_pylist():
        texts.append([_cell(row[name], table, name) for name in names])
    return head, texts, [table.kind(name) == "number" for name in names]


def _cell(value: Any, table: Table, name: str) -> str:
    column = table.column(name)
    if isinstance(value, dt.datetime):
        utc = value.astimezone(dt.UTC) if value.tzinfo else value
        return f"{utc:%Y-%m-%d %H:%M:%S}"
    if column.kind == "time" and isinstance(value, (int, float)) and math.isfinite(value):
        with contextlib.suppress(OverflowError):  # a number that is no time
            return f"{clock_at(math.floor(value)):%Y-%m-%d %H:%M:%S}"
    # Ids are names, not amounts: without commas.
    text = str(value) if name.endswith("_id") and value is not None else format_value(value, column.decimals)
    return text if len(text) <= 40 else f"{text[:39]}…"


def _size(table: Table) -> str:
    hidden = sum(table.column(name).hidden for name in table.arrow.column_names)
    more = table.arrow.num_columns - hidden - SHOWN_COLUMNS
    text = f"{len(table):,} {'row' if len(table) == 1 else 'rows'}"
    return f"{text}, {more:,} more columns" if more > 0 else text


def _text_table(table: Table) -> str:
    head, rows, numeric = _cells(table)
    widths = [max(map(len, column)) for column in zip(head, *rows, strict=True)]
    lines = [
        "  ".join(
            text.rjust(width) if right else text.ljust(width)
            for text, width, right in zip(line, widths, numeric, strict=True)
        ).rstrip()
        for line in (head, *rows)
    ]
    if len(table) > SHOWN_ROWS:
        lines.append("...")
    return "\n".join([f"{table.title or table.name} ({_size(table)})", *(f"  {line}" for line in lines)])


def _html_table(table: Table) -> str:
    head, rows, numeric = _cells(table)

    def line(tag: str, texts: list[str]) -> str:
        cells = (
            f"<{tag} style='text-align:{'right' if right else 'left'}'>{html.escape(text)}</{tag}>"
            for text, right in zip(texts, numeric, strict=True)
        )
        return f"<tr>{''.join(cells)}</tr>"

    body = "".join(line("td", row) for row in rows)
    title = f"{html.escape(table.title or table.name)} ({_size(table)})"
    return f"<table><caption>{title}</caption><thead>{line('th', head)}</thead><tbody>{body}</tbody></table>"
