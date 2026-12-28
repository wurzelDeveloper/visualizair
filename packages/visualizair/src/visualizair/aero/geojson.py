"""Any GeoJSON file with areas or places: study regions, airspaces from a map program.

Such a file has no fixed names. ``detect`` proposes which property is what, and the user confirms what it cannot know.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Sequence
from pathlib import PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, Field

from .model import (
    CLASSES,
    KINDS,
    AeroError,
    Airspace,
    Document,
    Issue,
    Limit,
    Match,
    Point,
    Probe,
    Record,
    SetFields,
    Volume,
)

#: Usual names of properties, in small letters without spaces and signs, the best first.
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
        "untergrenze",
    ),
    "upper": ("upper", "upperlimit", "ceiling", "top", "maxalt", "altmax", "upperm", "upperft", "obergrenze"),
    "kind": ("kind", "type", "category", "airspacetype", "typ"),
    "icao_class": ("icaoclass", "airspaceclass", "class", "klasse"),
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
    kind: str = Field(
        "", title="Property with the kind of airspace", description="empty: all have the kind below"
    )
    default_kind: Literal[tuple(KINDS)] = Field("other", title="Kind of all others")  # type: ignore[valid-type]
    icao_class: str = Field("", title="Property with the class, A to G", description="empty: not in the file")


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
        options = {**{option: _best(names, usual) for option, usual in _USUAL.items()}, **given}
        contents = [
            ("areas", sum(_is_area(feature) for feature in features)),
            ("points", sum(_type(feature) == "Point" for feature in features)),
        ]
        others = len(features) - sum(count for _, count in contents)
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
            + ([("lines and others, not read", others)] if others else []),
            fields=SetFields(title=_stem(mine[0]) if len(mine) == 1 else "GeoJSON areas"),
            documents=mine,
        )

    def read(self, documents: Sequence[Document], options: Options) -> Iterable[Record]:
        unknown_kinds: set[str] = set()
        for document in documents:
            for number, feature in enumerate(_features(document), 1):
                try:
                    yield from _record(feature, number, document, options, unknown_kinds)
                except Exception as error:
                    detail = f"record {number}: {type(error).__name__}: {error}"
                    yield Issue("rejected", "unreadable", detail, document=document)
        if unknown_kinds:
            values = ", ".join(sorted(unknown_kinds)[:20])
            detail = f'"{options.kind}" has values that are no kinds of airspace, stored as "{options.default_kind}"'
            yield Issue("info", "unknown_kind", f"{detail}: {values}", document=documents[0])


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
    if content.get("type") in ("Polygon", "MultiPolygon", "Point"):
        return [{"type": "Feature", "properties": {}, "geometry": content}]
    return []


def _properties(feature: Any) -> dict[str, Any]:
    properties = feature.get("properties") if isinstance(feature, dict) else None
    return properties if isinstance(properties, dict) else {}


def _type(feature: Any) -> str | None:
    geometry = feature.get("geometry") if isinstance(feature, dict) else None
    return geometry.get("type") if isinstance(geometry, dict) else None


def _is_area(feature: Any) -> bool:
    return _type(feature) in ("Polygon", "MultiPolygon")


def _check_coordinates(document: Document) -> None:
    """GeoJSON is always WGS84, but older map programs could write something else and said so."""
    crs = document.json().get("crs")
    text = json.dumps(crs) if crs else ""
    if crs and not any(known in text for known in ("CRS84", "4326", "4258")):
        raise AeroError(
            f"{document.name} uses another coordinate system ({text:.100}). Export it with longitude and latitude"
            " (WGS84, EPSG:4326)."
        )


def _best(names: Sequence[str], usual: Sequence[str]) -> str:
    plain = {re.sub(r"[^a-z]", "", name.lower()): name for name in reversed(names)}
    return next((plain[name] for name in usual if name in plain), "")


def _unclear(features: Sequence[Any], options: dict[str, Any]) -> list[str]:
    """What the file leaves open: a limit without its partner, numbers without unit or reference."""
    sides = [side for side in ("lower", "upper") if options.get(side)]
    if not sides:
        return []
    open_ones = [side for side in ("lower", "upper") if side not in sides]
    values = [_properties(feature).get(options[side]) for feature in features for side in sides]
    parsed = [_height(value) for value in values if value is not None]
    if any(limit and limit.value and limit.unit is None for limit in parsed):
        open_ones.append("unit")
    if any(limit and limit.value and limit.unit != "FL" and limit.ref is None for limit in parsed):
        open_ones.append("reference")
    return open_ones


def _record(
    feature: Any, number: int, document: Document, options: Options, unknown_kinds: set[str]
) -> Iterable[Record]:
    from shapely.geometry import shape

    properties = _properties(feature)
    name = str(properties.get(options.name) or "") or f"{_stem(document)} {number}"
    native_id = str(feature.get("id") or "") or _content_id(feature)
    if _type(feature) == "Point":
        longitude, latitude = feature["geometry"]["coordinates"][:2]
        yield Point(native_id, name, "other", "GeoJSON point", longitude, latitude, document)
        return
    if not _is_area(feature):
        what = _type(feature) or "without a shape"
        yield Issue("rejected", "no_area", f"it is {what}, not an area", name, native_id, document)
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
    source_type = str(properties.get(options.kind) or "")
    kind = _KINDS.get(re.sub(r"[ -]+", "_", source_type.strip().lower()))
    if source_type and kind is None:
        unknown_kinds.add(source_type)
    icao_class = str(properties.get(options.icao_class) or "").strip()
    yield Airspace(
        native_id=native_id,
        name=name,
        kind=kind or options.default_kind,
        source_type=source_type or "GeoJSON area",
        volumes=[
            Volume(
                shape(feature["geometry"]),
                *limits,
                icao_class.upper() if icao_class.upper() in CLASSES else icao_class or None,
            )
        ],
        document=document,
    )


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
