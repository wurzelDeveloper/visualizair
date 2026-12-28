"""What leaves the store: tables for the page, and the volumes of one airspace for the search for flights."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from .model import AeroMissing
from .store import AeroSet, newest_like, open_set

if TYPE_CHECKING:
    from shapely.geometry.base import BaseGeometry

#: A corner: longitude, latitude.
_CORNER = pa.list_(pa.float64(), 2)
#: Columns of ``page_table(set, "airspaces")``: one row per volume, ordered by airspace.
AIRSPACES = pa.schema(
    [
        ("airspace", pa.int32()),  # number of the airspace in the set, from 0
        *((name, pa.string()) for name in ("uid", "match_key", "name", "designator", "kind", "group")),
        *((name, pa.string()) for name in ("activity", "icao_class", "source_type", "activation")),
        *((name, pa.string()) for name in ("remarks", "covered_by")),
        *((name, pa.float64()) for name in ("lower_m", "upper_m")),  # null: ``..._basis`` says why
        *((name, pa.string()) for name in ("lower_text", "upper_text", "lower_basis", "upper_basis")),
        *((name, pa.float64()) for name in ("label_longitude", "label_latitude")),
        # Without the repeated last corner. The first ring of a polygon is its outside, counter-clockwise; the others are
        # holes, clockwise. Edges that only come from the cut at 180 degrees lie exactly on 180 or -180.
        ("rings", pa.list_(pa.list_(_CORNER))),
        ("ring_polygon", pa.list_(pa.int32())),
    ]
)
_NAVAIDS = ("uid", "name", "ident", "kind", "frequency_khz", "channel", "longitude", "latitude")
_POINTS = ("uid", "name", "kind", "compulsory", "longitude", "latitude")


def page_table(found: AeroSet, name: str) -> pa.Table:
    if name == "airspaces":
        return _airspaces(found)
    if name == "navaids":
        table = found.table("navaids", _NAVAIDS)
        frequencies = zip(
            table["frequency_khz"].to_pylist(),
            table["channel"].to_pylist(),
            table["kind"].to_pylist(),
            strict=True,
        )
        texts = pa.array([_frequency(*one) for one in frequencies], pa.string())
        place = table.schema.get_field_index("frequency_khz")
        return _one_batch(table.set_column(place, "frequency", texts).drop_columns("channel"))
    if name == "points":
        return _one_batch(found.table("points", _POINTS))
    raise AeroMissing(f"There is no table {name!r}, only airspaces, navaids and points.")


def _airspaces(found: AeroSet) -> pa.Table:
    airspaces, volumes = found.table("airspaces"), found.table("volumes")
    number = pc.index_in(volumes["uid"], airspaces["uid"].combine_chunks())
    of_airspace = airspaces.take(number)
    rings, polygons = _rings(volumes["geometry"])
    special: dict[str, Any] = {
        "airspace": number,
        "group": of_airspace["kind_group"],
        "remarks": _remarks(of_airspace),
        "rings": rings,
        "ring_polygon": polygons,
    }
    columns = [
        special[name] if name in special else (volumes if name in volumes.schema.names else of_airspace)[name]
        for name in AIRSPACES.names
    ]
    return _one_batch(pa.table(columns, schema=AIRSPACES))


def _remarks(airspaces: pa.Table) -> pa.Array:
    """With what is missing from the shape in front, because nobody can see it on the map."""
    both = zip(airspaces["incomplete"].to_pylist(), airspaces["remarks"].to_pylist(), strict=True)
    texts = (". ".join(filter(None, (missing and f"Incomplete: {missing}", text))) for missing, text in both)
    return pa.array([text or None for text in texts], pa.string())


def _one_batch(table: pa.Table) -> pa.Table:
    """The page reads the buffers as they are, which is easiest if there is one of each."""
    return table.combine_chunks()


def _rings(geometry: pa.ChunkedArray) -> tuple[pa.Array, pa.Array]:
    import shapely

    if not len(geometry):
        return pa.array([], AIRSPACES.field("rings").type), pa.array([], AIRSPACES.field("ring_polygon").type)
    polygons, shape_of_polygon = shapely.get_parts(shapely.from_wkb(geometry.to_numpy()), return_index=True)
    shapes = shapely.multipolygons(polygons, indices=shape_of_polygon)
    _, corners, (ring_starts, polygon_starts, shape_starts) = shapely.to_ragged_array(shapes)
    keep = np.ones(len(corners), bool)
    keep[ring_starts[1:] - 1] = False  # the repeated last corner of each ring
    ring_starts = ring_starts - np.arange(len(ring_starts))
    rings_of_shape = polygon_starts[shape_starts].astype(np.int32)
    ring_polygon = np.repeat(np.arange(len(polygon_starts) - 1), np.diff(polygon_starts))
    first_polygon = np.repeat(shape_starts[:-1], np.diff(rings_of_shape))
    corners = pa.FixedSizeListArray.from_arrays(pa.array(corners[keep].ravel()), 2)
    rings = pa.ListArray.from_arrays(ring_starts.astype(np.int32), corners)
    return (
        pa.ListArray.from_arrays(rings_of_shape, rings),
        pa.ListArray.from_arrays(rings_of_shape, pa.array((ring_polygon - first_polygon).astype(np.int32))),
    )


def _frequency(khz: float | None, channel: str | None, kind: str) -> str | None:
    """ "113.60 MHz", "427 kHz", with the channel if there is one. The frequency of a DME or TACAN is only its channel."""
    text = None
    if khz is not None:
        text = f"{khz:.10g} kHz" if khz < 3000 else f"{_megahertz(khz)} MHz"
    return ", ".join(part for part in (text, channel and f"channel {channel}") if part) or None


def _megahertz(khz: float) -> str:
    """At least two digits, a third only if it says something."""
    text = f"{khz / 1000:.3f}"
    return text.removesuffix("0")


# ---------------------------------------------------------------- flights through an airspace


@dataclass(frozen=True)
class SearchVolume:
    """A volume for the search for flights. A flight is inside if it is so in area and height at one time."""

    #: Each polygon is a list of rings: the outside, then holes; each ring a list of (longitude, latitude) without the
    #: repeated last corner.
    polygons: list[list[list[tuple[float, float]]]]
    #: None: not known, so nothing can be said against a flight.
    lower_m: float | None
    #: None: unlimited or not known.
    upper_m: float | None
    #: ``model.Basis``: what the heights are measured from, and why they are None.
    lower_basis: str
    upper_basis: str


def volumes_of(given: AeroSet | str, uid: str, match_key: str | None = None) -> list[SearchVolume]:
    import shapely

    found = _set_with(given)
    rows = _volumes(found, "uid", uid)
    if not rows and match_key:
        same = found.table("airspaces", ("uid", "match_key"))
        same = same.filter(pc.equal(same["match_key"], match_key))
        rows = _volumes(found, "uid", same["uid"][0].as_py()) if len(same) else []
    if not rows:
        raise AeroMissing(f"The airspace is not in {found.id} any more. Choose it on the map again.")
    return [
        SearchVolume(
            _polygons(shapely.from_wkb(row["geometry"])),
            *(row[name] for name in ("lower_m", "upper_m", "lower_basis", "upper_basis")),
        )
        for row in rows
    ]


def _set_with(given: AeroSet | str) -> AeroSet:
    if isinstance(given, AeroSet):
        return given
    try:
        return open_set(given)
    except AeroMissing:
        if newer := newest_like(given):
            return newer
        raise


def _volumes(found: AeroSet, column: str, value: str) -> list[dict[str, Any]]:
    columns = ("uid", "geometry", "lower_m", "upper_m", "lower_basis", "upper_basis")
    table = found.table("volumes", columns)
    return table.filter(pc.equal(table[column], value)).to_pylist()


def _polygons(shape: BaseGeometry) -> list[list[list[tuple[float, float]]]]:
    import shapely

    return [
        [list(ring.coords)[:-1] for ring in (polygon.exterior, *polygon.interiors)]
        for polygon in shapely.get_parts(shape)
    ]
