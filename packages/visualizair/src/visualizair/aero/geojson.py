"""Any GeoJSON file with areas, lines or places: study regions, airspaces and VFR routes drawn in a map program.

An area becomes an airspace, a line a procedure and a point a reporting point. All of them can be in one file. Where a
corner of a line is one of the points, the line gets the name of that point there.

Such a file has no fixed names. ``detect`` proposes which property is what, and the user confirms what it cannot know.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field

from .model import (
    CLASSES,
    KINDS,
    POINT_KINDS,
    PROCEDURE_KINDS,
    AeroError,
    Airspace,
    Document,
    Issue,
    Leg,
    Limit,
    Match,
    Point,
    Probe,
    Procedure,
    ProcedurePart,
    Record,
    SetFields,
    Volume,
)

if TYPE_CHECKING:
    import numpy as np
    from shapely.geometry.base import BaseGeometry

#: Usual names of properties, in small letters without spaces and signs and with "ae" for "ä", the best first.
_USUAL = {
    "name": ("name", "title", "label", "designator", "ident", "bezeichnung", "id"),
    "lower": (
        "lower",
        "lowerlimit",
        "floor",
        "base",
        "bottom",
        "minalt",
        "altmin",
        "lowerm",
        "lowerft",
        *("untergrenze", "unterkante", "mindesthoehe", "minhoehe", "hoehemin"),
    ),
    "upper": (
        *("upper", "upperlimit", "ceiling", "top", "maxalt", "altmax", "upperm", "upperft"),
        *("obergrenze", "oberkante", "hoechsthoehe", "maxhoehe", "hoehemax"),
    ),
    "kind": ("kind", "type", "category", "airspacetype", "typ", "art", "kategorie"),
    "icao_class": ("icaoclass", "airspaceclass", "class", "klasse"),
    "airport": (
        *("airport", "airports", "aerodrome", "icao", "icaocode", "airporticao"),
        *("flugplatz", "flugplatzicao", "flughafen", "platz"),
    ),
    "runways": ("runways", "runway", "rwy", "rwys", "pisten", "piste", "landebahn", "bahn"),
    "ident": ("ident", "identifier", "shortname", "abbreviation", "kurzname", "kuerzel", "kennung"),
    "compulsory": (
        "compulsory",
        "mandatory",
        "pflicht",
        "pflichtmeldepunkt",
        "meldepflichtig",
        "meldepflicht",
    ),
    "remarks": (
        *("remarks", "remark", "description", "desc", "note", "notes", "comment"),
        *("bemerkung", "bemerkungen", "beschreibung", "hinweis", "anmerkung", "kommentar"),
    ),
}
#: How files write kinds that have another name here.
_KINDS = {
    **{kind: kind for kind in KINDS},
    **{
        "r": "restricted",
        "d": "danger",
        "p": "prohibited",
        "w": "warning",
        "mcta": "cta",
        "tiz": "info_zone",
    },
    **{"class": "class_area", "gliding": "activity", "matz": "atz", "mctr": "ctr", "mta": "mil_training"},
}
#: The same for lines and points.
_LINE_KINDS = {
    **{kind: kind for kind in PROCEDURE_KINDS},
    **dict.fromkeys(("departure", "standard_instrument_departure", "abflugstrecke"), "sid"),
    **dict.fromkeys(("arrival", "standard_arrival", "standard_instrument_arrival"), "star"),
    **dict.fromkeys(("iap", "instrument_approach", "instrument_approach_procedure", "anflug"), "approach"),
    **dict.fromkeys(("vfr", "vfr_routes", "vfr_procedure", "vfr_corridor", "vfr_strecke"), "vfr_route"),
    **dict.fromkeys(("route", "sichtflugroute", "sichtflugstrecke"), "vfr_route"),
    **dict.fromkeys(("einflugstrecke", "ausflugstrecke", "einflugroute", "ausflugroute"), "vfr_route"),
    **dict.fromkeys(("platzrunde", "circuit", "traffic_circuit", "traffic_pattern", "pattern"), "other"),
}
_POINT_KINDS = {
    **{kind: kind for kind in POINT_KINDS},
    **dict.fromkeys(("vrp", "vfr_point", "vfr_reporting_point", "reporting_point", "meldepunkt"), "vfr"),
    **dict.fromkeys(("compulsory", "mandatory", "pflichtmeldepunkt"), "vfr"),
    **dict.fromkeys(("on_request", "bedarfsmeldepunkt"), "vfr"),
    **dict.fromkeys(("waypoint", "wegpunkt", "fix", "intersection", "ifr_point"), "ifr"),
}
#: Words of a property that says whether a report is compulsory, or of the kind of a point.
_COMPULSORY = {
    **dict.fromkeys(("true", "yes", "ja", "1", "x", "compulsory", "mandatory", "pflicht"), True),
    **dict.fromkeys(("pflichtmeldepunkt",), True),
    **dict.fromkeys(("false", "no", "nein", "0", "on_request", "bedarf", "bedarfsmeldepunkt"), False),
}
_AREAS = ("Polygon", "MultiPolygon")
_LINES = ("LineString", "MultiLineString")
_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
#: "all runways"
_ALL = {"ALL", "ANY", "ALLE", "BEIDE", "BOTH"}
_RUNWAY = re.compile(r"(?<![0-9A-Z])(0?[1-9]|[12]\d|3[0-6])([LRC]?)(?![0-9A-Z])")
#: A corner of a line that is closer than this to a point is that point.
_ON_CORNER_M = 200.0
_UNITS = {"ft": "FT", "feet": "FT", "'": "FT", "m": "M", "metres": "M", "meters": "M", "fl": "FL"}
_REFERENCES = {
    **{"msl": "MSL", "amsl": "MSL", "alt": "MSL", "std": "STD", "qne": "STD"},
    **{"agl": "SFC", "gnd": "SFC", "sfc": "SFC", "asfc": "SFC"},
}
_GROUND = {"gnd", "sfc", "surface", "ground"}
_UNLIMITED = {"unl", "unltd", "unlimited"}
_HEIGHT = re.compile(r"(?:(fl)\s*)?(-?\d+(?:\.\d+)?)\s*([a-z']+)?\.?\s*([a-z]+)?", re.IGNORECASE)


class Options(BaseModel):
    name: str = Field("", title="Property with the name", description="empty: areas are numbered")
    lower: str = Field("", title="Property with the lower limit", description="empty: not in the file")
    upper: str = Field("", title="Property with the upper limit", description="empty: not in the file")
    unit: Literal["ft", "m", "FL"] = Field("ft", title="Unit of heights that have none")
    reference: Literal["MSL", "AGL", "STD", "not known"] = Field(
        "not known", title="Heights without a reference are measured from"
    )
    kind: str = Field("", title="Property with the kind", description="empty: all have the kinds below")
    default_kind: Literal[tuple(KINDS)] = Field("other", title="Kind of all other areas")  # type: ignore[valid-type]
    default_line_kind: Literal[PROCEDURE_KINDS] = Field("vfr_route", title="Kind of all other lines")
    default_point_kind: Literal[POINT_KINDS] = Field("vfr", title="Kind of all other points")
    icao_class: str = Field("", title="Property with the class, A to G", description="empty: not in the file")
    airport: str = Field(
        "", title="Property with the airport of a line or point", description="empty: not in the file"
    )
    runways: str = Field(
        "", title="Property with the runways of a line", description="empty: not in the file"
    )
    ident: str = Field(
        "", title="Property with the short name of a point", description="empty: not in the file"
    )
    compulsory: str = Field(
        "",
        title="Property that says whether a report at a point is compulsory",
        description="empty: not in the file",
    )
    remarks: str = Field("", title="Property with remarks", description="empty: not in the file")


class GeoJsonReader:
    id = "geojson"
    title = "GeoJSON"
    Options = Options

    def detect(self, probe: Probe) -> Match | None:
        mine = [document for document in probe.documents if _features(document)]
        if not mine:
            return None
        features = [feature for document in mine for feature in _features(document)]
        for document in mine:
            _check_coordinates(document)
        names = list(dict.fromkeys(name for feature in features for name in _properties(feature)))
        given = {name: value for name, value in probe.given.items() if name in Options.model_fields}
        options = {option: _best(names, usual) for option, usual in _USUAL.items()}
        if options["ident"] == options["name"]:
            options["ident"] = ""
        options |= given
        contents = [
            ("areas", sum(_is_area(feature) for feature in features)),
            ("routes and other lines", sum(_is_line(feature) for feature in features)),
            ("points", sum(len(_places(feature)) for feature in features)),
        ]
        others = sum(not (_is_area(one) or _is_line(one) or _places(one)) for one in features)
        used = {options.get(option) for option in _USUAL}
        unused = [name for name in names if name not in used]
        return Match(
            0.3,
            "GeoJSON",
            options=options,
            confirm=_unclear(features, options),
            choices={option: ["", *names] for option in _USUAL},
            notes=[f"Properties that are not used: {', '.join(unused)}"] if unused else [],
            contents=[*((label, count) for label, count in contents if count)]
            + ([("others, not read", others)] if others else []),
            fields=SetFields(title=_stem(mine[0]) if len(mine) == 1 else "GeoJSON files"),
            documents=mine,
        )

    def read(self, documents: Sequence[Document], options: Options) -> Iterable[Record]:
        fixes = _named_points(documents, options)
        #: Whose kind it is and which kind they get -> values that are not known.
        unknown: dict[tuple[str, str], set[str]] = {}
        for document in documents:
            for number, feature in enumerate(_features(document), 1):
                try:
                    yield from _record(feature, number, document, options, fixes, unknown)
                except Exception as error:
                    detail = f"record {number}: {type(error).__name__}: {error}"
                    yield Issue("rejected", "unreadable", detail, document=document)
        for (what, instead), found in unknown.items():
            values = ", ".join(sorted(found)[:20])
            detail = (
                f'"{options.kind}" has values that are no kinds of {what}, stored as "{instead}": {values}'
            )
            yield Issue("info", "unknown_kind", detail, document=documents[0])


def _stem(document: Document) -> str:
    """The name without its folder and ending. The path can be a generated one, for files out of a zip."""
    return PurePosixPath(document.name).stem


def _features(document: Document) -> list[Any]:
    """The features, also of a file that is a single one or only a shape."""
    content = document.json()
    if not isinstance(content, dict):
        return []
    if content.get("type") == "FeatureCollection":
        features = content.get("features")
        return features if isinstance(features, list) else []
    if content.get("type") == "Feature":
        return [content]
    if content.get("type") in (*_AREAS, *_LINES, "Point", "MultiPoint"):
        return [{"type": "Feature", "properties": {}, "geometry": content}]
    return []


def _properties(feature: Any) -> dict[str, Any]:
    properties = feature.get("properties") if isinstance(feature, dict) else None
    return properties if isinstance(properties, dict) else {}


def _type(feature: Any) -> str | None:
    geometry = feature.get("geometry") if isinstance(feature, dict) else None
    return geometry.get("type") if isinstance(geometry, dict) else None


def _is_area(feature: Any) -> bool:
    return _type(feature) in _AREAS


def _is_line(feature: Any) -> bool:
    return _type(feature) in _LINES


def _places(feature: Any) -> list[Any]:
    """The positions of a point, or of several: some map programs write every point as a list of one."""
    kind = _type(feature)
    if kind not in ("Point", "MultiPoint"):
        return []
    given = feature["geometry"].get("coordinates")
    return [given] if kind == "Point" else given if isinstance(given, list) else []


def _position(given: Any) -> tuple[float, float, float] | None:
    """Longitude, latitude and height, NaN if there is none. What some programs write after them is not used."""
    if not isinstance(given, list) or len(given) < 2:
        return None
    try:
        longitude, latitude = map(float, given[:2])
        height = float(given[2]) if len(given) > 2 and given[2] is not None else math.nan
    except (TypeError, ValueError, OverflowError):
        return None
    return longitude, latitude, height


def _check_coordinates(document: Document) -> None:
    """GeoJSON is always WGS84, but older map programs could write something else. Some of them said so."""
    crs = document.json().get("crs")
    text = json.dumps(crs) if crs else ""
    again = "Export it with longitude and latitude (WGS84, EPSG:4326)."
    if crs and not any(known in text for known in ("CRS84", "4326", "4258")):
        raise AeroError(f"{document.name} uses another coordinate system ({text:.100}). {again}")
    begins = [found for feature in _features(document) if (found := _begin(feature))]
    if begins and not any(abs(x) <= 360 and abs(y) <= 90 for x, y, _ in begins):
        x, y, _ = begins[0]
        raise AeroError(
            f"{document.name} uses another coordinate system: {x:.10g}, {y:.10g} is no place on the earth. {again}"
        )


def _begin(feature: Any) -> tuple[float, float, float] | None:
    """The first position of a feature, whatever its shape is."""
    given = feature["geometry"].get("coordinates") if _type(feature) else None
    while isinstance(given, list) and given and isinstance(given[0], list):
        given = given[0]
    return _position(given)


def _best(names: Sequence[str], usual: Sequence[str]) -> str:
    plain = {re.sub(r"[^a-z]", "", _without_umlauts(name)): name for name in reversed(names)}
    return next((plain[name] for name in usual if name in plain), "")


def _without_umlauts(name: str) -> str:
    """In small letters. Some systems write "ö" as two characters, so they are put together first."""
    return unicodedata.normalize("NFC", name).lower().translate(_UMLAUTS)


def _unclear(features: Sequence[Any], options: dict[str, Any]) -> list[str]:
    """What the file leaves open: a limit without its partner, numbers without unit or reference."""
    sides = [side for side in ("lower", "upper") if options.get(side)]
    open_ones: list[str] = []
    parsed = []
    for feature in features:
        if not (_is_area(feature) or _is_line(feature)):
            continue
        values = [value for side in sides if (value := _properties(feature).get(options[side])) is not None]
        parsed += map(_height, values)
        # A line can have only one: "at or below 2000 ft".
        if values and _is_area(feature) and not open_ones:
            open_ones = [side for side in ("lower", "upper") if side not in sides]
    if any(limit and limit.value and limit.unit is None for limit in parsed):
        open_ones.append("unit")
    if any(limit and limit.value and limit.unit != "FL" and limit.ref is None for limit in parsed):
        open_ones.append("reference")
    return open_ones


def _record(
    feature: Any,
    number: int,
    document: Document,
    options: Options,
    fixes: _Fixes,
    unknown: dict[tuple[str, str], set[str]],
) -> Iterable[Record]:
    from shapely.geometry import shape

    properties = _properties(feature)
    name = str(_whole(properties.get(options.name)) or "") or f"{_stem(document)} {number}"
    native_id = str(feature.get("id") or "") or _content_id(feature)
    given = str(properties.get(options.kind) or "")

    def kind_of(what: str, known: dict[str, str], instead: str) -> str:
        kind = known.get(_word(given))
        if given and kind is None:
            unknown.setdefault((what, instead), set()).add(given)
        return kind or instead

    remarks = _text(properties.get(options.remarks))
    airports = _airports(properties.get(options.airport))
    if places := _places(feature):
        compulsory = _COMPULSORY.get(_word(properties.get(options.compulsory)))
        if compulsory is None and _word(given) in _POINT_KINDS:
            compulsory = _COMPULSORY.get(_word(given))
        for n, place in enumerate(places, 1):
            id = native_id if n == 1 else f"{native_id}-{n}"
            position = _position(place)
            if position is None:
                yield Issue("rejected", "no_position", "it has no position", name, id, document)
                continue
            yield Point(
                native_id=id,
                name=name,
                kind=kind_of("point", _POINT_KINDS, options.default_point_kind),
                source_type=given or "GeoJSON point",
                longitude=position[0],
                latitude=position[1],
                document=document,
                compulsory=compulsory,
                ident=_text(properties.get(options.ident)),
                airports=airports,
                remarks=remarks,
            )
        return
    if _type(feature) in (None, "MultiPoint"):
        yield Issue("rejected", "no_shape", "it has no shape", name, native_id, document)
        return
    if not (_is_area(feature) or _is_line(feature)):
        detail = f"it is a {_type(feature)}, not an area, a line or a point"
        yield Issue("rejected", "shape_not_read", detail, name, native_id, document)
        return
    limits = []
    for side in ("lower", "upper"):
        value = properties.get(getattr(options, side))
        limit = _height(value) if value is not None else Limit()
        if limit is None:
            detail = f"{side} limit {value!r:.80} is not a height and counts as not published"
            yield Issue("warning", "unreadable_limit", detail, name, native_id, document)
            limit = Limit(note=f'"{value}"')
        limits.append(_completed(limit, options))
    if _is_line(feature):
        pieces, problems = _pieces(feature["geometry"])
        if not pieces:
            detail = "; ".join(problems) or "it has no line"
            yield Issue("rejected", "no_path", detail, name, native_id, document)
            return
        for problem in problems:
            yield Issue("warning", "no_path", f"{problem} and is left out", name, native_id, document)
        if len(airports) > 1:
            detail = f"it can belong to one airport only: {', '.join(airports[1:])} is left out"
            yield Issue("warning", "several_airports", detail, name, native_id, document)
        lower, upper, rule = _rule(*limits)
        yield Procedure(
            native_id=native_id,
            name=name,
            kind=kind_of("route or procedure", _LINE_KINDS, options.default_line_kind),
            source_type=given or "GeoJSON line",
            parts=[
                ProcedurePart(
                    [
                        Leg(path, start=start, end=end, lower=lower, upper=upper, height_rule=rule)
                        for path, start, end in _legs(piece, fixes)
                    ]
                )
                for piece in pieces
            ],
            document=document,
            airport=airports[0] if airports else None,
            runways=_runways(properties.get(options.runways)),
            remarks=remarks,
        )
        return
    icao_class = str(properties.get(options.icao_class) or "").strip()
    yield Airspace(
        native_id=native_id,
        name=name,
        kind=kind_of("airspace", _KINDS, options.default_kind),
        source_type=given or "GeoJSON area",
        volumes=[
            Volume(
                shape(feature["geometry"]),
                *limits,
                icao_class.upper() if icao_class.upper() in CLASSES else icao_class or None,
            )
        ],
        document=document,
        remarks=remarks,
    )


def _word(value: Any) -> str:
    """As the tables above write it: "VFR route" is "vfr_route", true is "true"."""
    return re.sub(r"[ _-]+", "_", str("" if value is None else value).strip().lower())


def _text(value: Any) -> str | None:
    return None if value is None else str(_whole(value)).strip() or None


def _whole(value: Any) -> Any:
    """23 for 23.0. A column of whole numbers with an empty cell comes out of many programs like that."""
    return int(value) if isinstance(value, float) and value.is_integer() else value


# ---------------------------------------------------------------- lines


@dataclass
class _Fixes:
    """The named points of all files."""

    names: list[str]
    #: Longitude and latitude of each.
    places: np.ndarray


def _named_points(documents: Sequence[Document], options: Options) -> _Fixes:
    import numpy as np

    names, places = [], []
    for document in documents:
        for feature in _features(document):
            name = _text(_properties(feature).get(options.name))
            for position in map(_position, _places(feature) if name else []):
                if position:  # the others are reported when they are read
                    names.append(name)
                    places.append(position[:2])
    return _Fixes(names, np.array(places).reshape(-1, 2))


def _pieces(geometry: dict[str, Any]) -> tuple[list[np.ndarray], list[str]]:
    """The corners of each line, with their heights if there are some, and what is wrong with the lines that are none."""
    import numpy as np

    lines = geometry.get("coordinates")
    several = geometry["type"] == "MultiLineString"
    pieces, problems = [], []
    for number, line in enumerate((lines if isinstance(lines, list) else []) if several else [lines], 1):
        corners = [_position(corner) for corner in line] if isinstance(line, list) else []
        which = f"line {number} of it" if several else "its line"
        if None in corners:
            problems.append(f"{which} has a corner without a position")
        elif len(corners) < 2:
            problems.append(f"{which} has fewer than two corners")
        else:
            pieces.append(np.array(corners))
    # Map programs write 0 for every corner if they know no height. That must not hide the limits.
    has_heights = any(np.nan_to_num(piece[:, 2]).any() for piece in pieces)
    return pieces if has_heights else [piece[:, :2] for piece in pieces], problems


def _legs(corners: np.ndarray, fixes: _Fixes) -> Iterable[tuple[BaseGeometry, str | None, str | None]]:
    """The line in one piece, or divided at the corners that have a name: path, name of the start, name of the end."""
    from shapely.geometry import LineString

    names = _names_of(corners, fixes)
    ends = sorted({0, len(corners) - 1, *names})
    for start, end in pairwise(ends):
        yield LineString(corners[start : end + 1]), names.get(start), names.get(end)


def _names_of(corners: np.ndarray, fixes: _Fixes) -> dict[int, str]:
    """Number of a corner -> name of the point there. A point names only the nearest of several corners in a row."""
    import numpy as np

    from .profile import distances

    found: dict[int, tuple[float, str]] = {}
    south, north = corners[:, 1].min() - 0.01, corners[:, 1].max() + 0.01
    for number in np.flatnonzero((fixes.places[:, 1] > south) & (fixes.places[:, 1] < north)):
        away = distances(corners, fixes.places[number])
        near = np.flatnonzero(away <= _ON_CORNER_M)
        for run in np.split(near, np.flatnonzero(np.diff(near) > 1) + 1):
            if not len(run):
                continue
            corner = int(run[np.argmin(away[run])])
            if corner not in found or away[corner] < found[corner][0]:
                found[corner] = float(away[corner]), fixes.names[number]
    return {corner: name for corner, (_, name) in found.items()}


def _rule(lower: Limit, upper: Limit) -> tuple[Limit, Limit, str | None]:
    """The limits of a line, and how they are meant. From the ground up to a height is the same as at or below it."""
    if lower.value == 0 and upper.value is not None:
        lower = Limit()
    if upper.unlimited:
        upper = Limit()
    if lower.value is None and upper.value is None:
        return lower, upper, None
    if upper.value is None:
        return lower, upper, "at_or_above"
    if lower.value is None:
        return lower, upper, "at_or_below"
    return lower, upper, "at" if lower == upper else "between"


def _airports(value: Any) -> list[str]:
    """ "EDDF", "EDDF, EDFE" or a list of them."""
    texts = value if isinstance(value, list) else [value]
    return [
        code
        for text in texts
        if text is not None
        for code in re.split(r"[/,;\s]+", str(text).upper())
        if code
    ]


def _runways(value: Any) -> list[str]:
    """ "23", 5, 23.0, "RWY 05/23" or a list of them. Empty: for all."""
    found = []
    for one in value if isinstance(value, list) else [value]:
        text = re.sub(r"RUNWAYS?|RWYS?|RW|PISTEN?", " ", (_text(one) or "").upper()).strip()
        text = re.sub(r"(?<=\d)\.0+(?!\d)", "", text)
        numbers = [number.zfill(2) + side for number, side in _RUNWAY.findall(text)]
        found += numbers or [
            part for part in re.split(r"[/,;\s]+", text) if part.strip("0") and part not in _ALL
        ]
    return found


def _content_id(feature: Any) -> str:
    """Stays the same as long as the feature does, wherever it stands in the file."""
    return hashlib.sha256(json.dumps(feature, sort_keys=True).encode()).hexdigest()[:16]


def _height(value: Any) -> Limit | None:
    """ "FL 100", "2500 ft AGL", "GND", 1500. Unit and reference are None if they are not there; None: no height."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return Limit(value)
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", str(value)).strip()  # 10,000
    if not text:
        return Limit()
    if text.lower() in _GROUND:
        return Limit(0, "FT", "SFC")
    if text.lower() in _UNLIMITED:
        return Limit(unlimited=True)
    found = _HEIGHT.fullmatch(text)
    if not found:
        return None
    level, number, unit, reference = found.groups()
    if reference is None and unit and unit.lower() in _REFERENCES:  # "2500 AGL"
        unit, reference = None, unit
    if (unit and unit.lower() not in _UNITS) or (reference and reference.lower() not in _REFERENCES):
        return None
    unit = "FL" if level else _UNITS[unit.lower()] if unit else None
    return Limit(float(number), unit, _REFERENCES[reference.lower()] if reference else None)


def _completed(limit: Limit, options: Options) -> Limit:
    if limit.value is None:
        return limit
    limit.unit = limit.unit or options.unit.upper()
    if limit.unit == "FL":
        limit.ref = "STD"
    elif limit.ref is None and options.reference != "not known":
        limit.ref = {"AGL": "SFC"}.get(options.reference, options.reference)
    return limit
