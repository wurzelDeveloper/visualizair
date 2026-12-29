"""What leaves the store: tables for the page, and the volumes of one airspace for the search for flights."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from . import heights, turns
from .model import AeroMissing, Limit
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
#: Columns of ``page_table(set, "procedures")``: one row per procedure.
PROCEDURES = pa.schema(
    [
        ("number", pa.int32()),  # of the procedure in the set, from 0: the number of its row
        *((name, pa.string()) for name in ("uid", "name", "designator", "kind", "airport")),
        ("runways", pa.string()),  # "05/23", null if there are none
        ("rnav", pa.bool_()),
        *((name, pa.string()) for name in ("description", "remarks", "incomplete", "source_type")),
        ("has_path", pa.bool_()),
    ]
)
#: Columns of ``page_table(set, "procedure_legs")``: one row per leg, ordered by procedure, part and leg.
PROCEDURE_LEGS = pa.schema(
    [
        *(
            (name, pa.int32()) for name in ("procedure", "part")
        ),  # ``procedure`` is ``number`` of ``PROCEDURES``
        *((name, pa.string()) for name in ("part_name", "part_role")),
        ("part_runways", pa.string()),  # like ``runways``
        ("leg", pa.int32()),
        *((name, pa.string()) for name in ("type", "start_fix", "end_fix")),
        *((name, pa.float64()) for name in ("longitude", "latitude")),  # of the fix at the end
        ("height_text", pa.string()),  # "at or above 5000 ft MSL", null if nothing is published
        *((name, pa.string()) for name in ("lower_text", "upper_text")),  # the same without the rule
        ("height_rule", pa.string()),
        ("speed_text", pa.string()),  # "max 220 kt"
        *((name, pa.float64()) for name in ("course", "length_m")),
        ("turn", pa.string()),
        ("fly_over", pa.bool_()),
        ("turn_speed_text", pa.string()),  # "210 kt": of the estimated turn at its end; null if there is none
        # Of a hold with a racetrack, "230 kt", and whether it is published for the "hold" or its "leg", or that of "icao".
        *((name, pa.string()) for name in ("hold_speed_text", "hold_speed_from")),
        ("remarks", pa.string()),
        # Heights for drawing, metres. Also a leg without a path can have them: that is the height at its fix.
        *((name, pa.float64()) for name in ("start_height_m", "end_height_m")),
        ("calculated_m", pa.float64()),  # metres of ``path`` that are not from the file, such as a turn
        ("path", pa.list_(_CORNER)),  # empty if there is none
        # Where the pieces of ``path`` begin: [0], or [0, 14] if it is cut at 180 degrees. Empty without a path.
        ("path_starts", pa.list_(pa.int32())),
        ("heights", pa.list_(pa.float64())),  # one for each corner of ``path``; null if no height is known
    ]
)
#: Columns of ``page_table(set, "procedure_lines")``: what is drawn of the procedures, one row per piece of line. Ordered by
#: leg: first the pieces of its path along the way, then the turns at its end.
PROCEDURE_LINES = pa.schema(
    [
        ("procedure", pa.int32()),
        # Numbers of rows in ``PROCEDURE_LEGS``. ``next_leg``: the one after the turn, null for the others.
        *((name, pa.int32()) for name in ("leg", "next_leg")),
        # "solid": published. "corner": published, but cut off by the turn. "turn": estimated. "hold": a whole racetrack,
        # instead of the published inbound track.
        ("kind", pa.string()),
        ("speed_kt", pa.float64()),  # of a turn or a hold
        ("path", pa.list_(_CORNER)),  # already cut at 180 degrees
        ("heights", pa.list_(pa.float64())),  # one for each corner; null if no height is known
    ]
)
_NAVAIDS = ("uid", "name", "ident", "kind", "frequency_khz", "channel", "longitude", "latitude")
_POINTS = (
    *("uid", "name", "kind", "compulsory", "longitude", "latitude"),
    *("ident", "airports", "remarks"),
)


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
        table = found.table("points", _POINTS)
        place = table.schema.get_field_index("airports")
        return _one_batch(table.set_column(place, "airports", _joined(table["airports"])))
    if name == "procedures":
        return _procedures(found)
    if name == "procedure_legs":
        return _procedure_legs(found)
    if name == "procedure_lines":
        return _procedure_lines(found)
    raise AeroMissing(
        f"There is no table {name!r}, only airspaces, navaids, points, procedures, procedure_legs and "
        "procedure_lines."
    )


def _procedures(found: AeroSet) -> pa.Table:
    table = found.table("procedures", PROCEDURES.names[1:])
    columns = {
        **{name: table[name] for name in table.schema.names},
        "number": pa.array(range(len(table)), pa.int32()),
        "runways": _joined(table["runways"]),
    }
    return _one_batch(pa.table([columns[name] for name in PROCEDURES.names], schema=PROCEDURES))


def _procedure_legs(found: AeroSet) -> pa.Table:
    legs = found.table("procedure_legs")
    path, starts, along = _paths(legs["geometry"])
    lower, upper = (_published(legs, side) for side in ("lower", "upper"))
    texts = zip(lower, upper, legs["height_rule"].to_pylist(), strict=True)
    speeds = zip(legs["speed_kt"].to_pylist(), legs["speed_rule"].to_pylist(), strict=True)
    special: dict[str, Any] = {
        "procedure": _numbers_of_procedures(found, legs),
        "part_runways": _joined(legs["part_runways"]),
        "height_text": pa.array([heights.with_rule(*one) for one in texts], pa.string()),
        "lower_text": pa.array(lower, pa.string()),
        "upper_text": pa.array(upper, pa.string()),
        "speed_text": pa.array([_speed(*one) for one in speeds], pa.string()),
        "turn_speed_text": _turn_speeds(found, legs),
        **_hold_speeds(found, legs),
        "path": path,
        "path_starts": starts,
        "heights": along,
    }
    columns = [special[name] if name in special else legs[name] for name in PROCEDURE_LEGS.names]
    return _one_batch(pa.table(columns, schema=PROCEDURE_LEGS))


def _procedure_lines(found: AeroSet) -> pa.Table:
    columns = ("uid", "part", "leg", "corner_start_m", "corner_end_m", "geometry")
    legs = found.table("procedure_legs", columns)
    procedures = _numbers_of_procedures(found, legs).to_pylist()
    corners = zip(*(pc.fill_null(legs[name], 0.0).to_pylist() for name in columns[3:5]), strict=True)
    paths = _pieces(legs["geometry"])
    estimated = found.table("procedure_turns").to_pylist()
    arcs = _pieces(pa.chunked_array([[turn["geometry"] for turn in estimated]], pa.binary()))
    numbers = _numbers_of_legs(legs)
    after: dict[int, list[tuple[int, float, list[np.ndarray]]]] = {}
    for turn, arc in zip(estimated, arcs, strict=True):
        leg, following = (
            numbers[turn["uid"], turn[f"{which}part"], turn[f"{which}leg"]] for which in ("", "next_")
        )
        after.setdefault(leg, []).append((following, turn["speed_kt"], arc))
    waits = found.table("procedure_holds").to_pylist()
    rounds = _pieces(pa.chunked_array([[hold["geometry"] for hold in waits]], pa.binary()))
    racetracks = {
        numbers[hold["uid"], hold["part"], hold["leg"]]: (hold["speed_kt"], pieces)
        for hold, pieces in zip(waits, rounds, strict=True)
    }
    lines: list[tuple[int, int, int | None, str, float | None]] = []
    drawn: list[np.ndarray] = []
    for leg, (path, (start_m, end_m)) in enumerate(zip(paths, corners, strict=True)):
        if leg in racetracks:
            speed, pieces = racetracks[leg]
            lines += [(procedures[leg], leg, None, "hold", speed)] * len(pieces)
            drawn += pieces
            continue
        pieces = turns.cut(path, start_m, end_m) if start_m or end_m else ([], path, [])
        for kind, some in zip(("corner", "solid", "corner"), pieces, strict=True):
            lines += [(procedures[leg], leg, None, kind, None)] * len(some)
            drawn += some
        for following, speed, arc in after.get(leg, ()):
            lines += [(procedures[leg], leg, following, "turn", speed)] * len(arc)
            drawn += arc
    counts = [len(one) for one in drawn]
    starts = np.append(0, np.cumsum(counts)).astype(np.int32)
    all_corners = np.concatenate([np.empty((0, 3)), *drawn])
    facts = zip(*lines, strict=True) if lines else [()] * 5
    columns_of_facts = zip(facts, PROCEDURE_LINES.types[:5], strict=True)
    path = pa.ListArray.from_arrays(starts, _places(all_corners))
    line_of_corner = np.repeat(np.arange(len(drawn)), counts)
    return pa.table(
        [
            *(pa.array(one, kind) for one, kind in columns_of_facts),
            *(path, _heights(all_corners, starts, line_of_corner)),
        ],
        schema=PROCEDURE_LINES,
    )


def _numbers_of_procedures(found: AeroSet, legs: pa.Table) -> pa.ChunkedArray:
    return pc.index_in(legs["uid"], found.table("procedures", ("uid",))["uid"].combine_chunks())


def _numbers_of_legs(legs: pa.Table) -> dict[tuple[str, int, int], int]:
    keys = zip(*(legs[name].to_pylist() for name in ("uid", "part", "leg")), strict=True)
    return {key: number for number, key in enumerate(keys)}


def _turn_speeds(found: AeroSet, legs: pa.Table) -> pa.Array:
    """Of the turns at the end of each leg. If it leads on into several parts, there can be several."""
    speeds: dict[int, list[float]] = {}
    numbers = _numbers_of_legs(legs)
    for turn in found.table("procedure_turns", ("uid", "part", "leg", "speed_kt")).to_pylist():
        speeds.setdefault(numbers[turn["uid"], turn["part"], turn["leg"]], []).append(turn["speed_kt"])
    texts: list[str | None] = [None] * len(legs)
    for leg, some in speeds.items():
        texts[leg] = f"{' to '.join(sorted({_knots(min(some)), _knots(max(some))}, key=float))} kt"
    return pa.array(texts, pa.string())


def _hold_speeds(found: AeroSet, legs: pa.Table) -> dict[str, pa.Array]:
    numbers = _numbers_of_legs(legs)
    texts: list[str | None] = [None] * len(legs)
    sources: list[str | None] = [None] * len(legs)
    for hold in found.table("procedure_holds", ("uid", "part", "leg", "speed_kt", "speed_from")).to_pylist():
        leg = numbers[hold["uid"], hold["part"], hold["leg"]]
        texts[leg], sources[leg] = f"{_knots(hold['speed_kt'])} kt", hold["speed_from"]
    return {
        "hold_speed_text": pa.array(texts, pa.string()),
        "hold_speed_from": pa.array(sources, pa.string()),
    }


def _pieces(geometry: pa.ChunkedArray) -> list[list[np.ndarray]]:
    """Longitude, latitude and height of the corners of each piece of each path."""
    import shapely

    shapes = shapely.from_wkb(np.array(geometry.to_pylist(), object))
    lines, shape_of_line = shapely.get_parts(shapes, return_index=True)
    corners, line_of_corner = shapely.get_coordinates(lines, include_z=True, return_index=True)
    pieces: list[list[np.ndarray]] = [[] for _ in shapes]
    ends = np.searchsorted(line_of_corner, np.arange(1, len(lines)))
    for shape, piece in zip(shape_of_line, np.split(corners, ends) if len(lines) else (), strict=True):
        pieces[shape].append(piece)
    return pieces


def _joined(lists: pa.ChunkedArray) -> pa.Array:
    return pa.array(["/".join(one) if one else None for one in lists.to_pylist()], pa.string())


def _published(legs: pa.Table, side: str) -> list[str | None]:
    """The text of a height, None instead of "not published"."""
    nothing = heights.text(Limit())
    return [None if text == nothing else text for text in legs[f"{side}_text"].to_pylist()]


def _knots(speed: float) -> str:
    """Without the many digits that a speed in km/h has after its conversion."""
    return f"{round(speed, 1):.10g}"


def _speed(knots: float | None, rule: str | None) -> str | None:
    if knots is None:
        return None
    word = {"at_or_above": "min ", "at_or_below": "max "}.get(rule or "", "")
    return f"{word}{_knots(knots)} kt"


def _paths(geometry: pa.ChunkedArray) -> tuple[pa.Array, pa.Array, pa.Array]:
    """The corners of each path, where its pieces begin, and the height at each corner."""
    import shapely

    shapes = shapely.from_wkb(np.array(geometry.to_pylist(), object))  # None for legs without a path
    lines, leg_of_line = shapely.get_parts(shapes, return_index=True)
    corners, line_of_corner = shapely.get_coordinates(lines, include_z=True, return_index=True)
    leg_of_corner = leg_of_line[line_of_corner]
    legs = np.arange(len(shapes) + 1)
    corner_starts = np.searchsorted(leg_of_corner, legs).astype(np.int32)
    line_starts = np.searchsorted(leg_of_line, legs).astype(np.int32)
    begins = np.searchsorted(line_of_corner, np.arange(len(lines))) - corner_starts[leg_of_line]
    return (
        pa.ListArray.from_arrays(corner_starts, _places(corners)),
        pa.ListArray.from_arrays(line_starts, pa.array(begins.astype(np.int32))),
        _heights(corners, corner_starts, leg_of_corner),
    )


def _places(corners: np.ndarray) -> pa.Array:
    return pa.FixedSizeListArray.from_arrays(pa.array(corners[:, :2].ravel()), 2)


def _heights(corners: np.ndarray, starts: np.ndarray, line_of_corner: np.ndarray) -> pa.Array:
    """Those of each line, null for a line without any. ``starts``: first corner of each line, and their number."""
    has_heights = np.zeros(len(starts) - 1, bool)
    has_heights[line_of_corner[np.isfinite(corners[:, 2])]] = True
    kept = corners[has_heights[line_of_corner], 2]
    kept_starts = np.append(0, np.cumsum(np.where(has_heights, np.diff(starts), 0))).astype(np.int32)
    return pa.ListArray.from_arrays(pa.array(kept_starts), pa.array(kept), mask=pa.array(~has_heights))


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
