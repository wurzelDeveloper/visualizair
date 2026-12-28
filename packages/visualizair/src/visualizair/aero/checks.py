"""Checks each record of a reader and turns it into rows for the store. What does not fit becomes an issue.

One odd value never stops an import, and nothing is changed without saying so.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import math
from collections.abc import Iterable, Sequence
from dataclasses import asdict
from typing import Any

import shapely

from . import covered, geometry, heights, times
from .countries import NAMES
from .model import (
    ACTIVITIES,
    CLASSES,
    KINDS,
    NAVAID_KINDS,
    POINT_KINDS,
    AeroError,
    Airspace,
    Document,
    Issue,
    Limit,
    Navaid,
    Point,
    Severity,
    group_of,
)

_ORDER = {"rejected": 0, "warning": 1, "info": 2}


class Checked:
    """The rows of a set, by table. ``add`` every record, then ``finish``."""

    def __init__(self, documents: Sequence[Document]):
        self.documents = documents
        self.airspaces: list[dict[str, Any]] = []
        self.volumes: list[dict[str, Any]] = []
        self.navaids: list[dict[str, Any]] = []
        self.points: list[dict[str, Any]] = []
        self.issues: list[dict[str, Any]] = []
        #: Table and id to the last number that was given to it.
        self._uids: dict[tuple[str, str], int] = {}
        self._shapes: list[shapely.Geometry] = []

    def add(self, record: Any) -> None:
        if isinstance(record, Issue):
            if record.severity not in _ORDER:
                raise AeroError(f"{record.severity!r} is not a severity of an issue: use {', '.join(_ORDER)}")
            self._issue(record.severity, record.code, record, record.detail)
            return
        if not isinstance(record, Airspace | Navaid | Point):
            raise AeroError(f"A reader must yield Airspace, Navaid, Point or Issue, not {record!r:.200}")
        try:
            document = self._document(record)
            uid = self._uid(record)
            if isinstance(record, Airspace):
                self._airspace(record, uid, document)
            else:
                self._place(record, uid, document)
        except _Rejected as reason:
            self._issue("rejected", reason.args[0], record, reason.args[1])
        except (TypeError, ValueError, AttributeError, OverflowError, shapely.errors.GEOSException) as error:
            # A value that nobody expects here, such as a list as the name or a number with 400 digits.
            self._issue("rejected", "unreadable", record, f"{type(error).__name__}: {error}")

    def finish(self) -> None:
        """What needs all records: positions of labels, and which parts are covered."""
        for row, (longitude, latitude) in zip(
            self.volumes, geometry.label_positions(self._shapes), strict=True
        ):
            row["label_longitude"], row["label_latitude"] = float(longitude), float(latitude)
        self._find_covered()
        self.issues.sort(key=lambda issue: (_ORDER[issue["severity"]], issue["code"]))

    # ---------------------------------------------------------------- records

    def _airspace(self, record: Airspace, uid: str, document: Document) -> None:
        kind = self._known(record, record.kind, KINDS, "unknown_kind", "other")
        activity = self._known(record, record.activity, ACTIVITIES, "unknown_activity", "other")
        volumes, shapes = [], []
        for number, volume in enumerate(record.volumes):
            place = f"volume {number + 1}: " if len(record.volumes) > 1 else ""
            try:
                shape, done = geometry.clean(volume.geometry)
            except geometry.ShapeError as reason:
                if len(record.volumes) > 1:
                    self._issue("warning", reason.args[0], record, place + reason.args[1])
                    continue
                raise _Rejected(*reason.args) from None
            for severity, code, detail in done:
                self._issue(severity, code, record, place + detail)
            icao_class = volume.icao_class or None
            if icao_class not in (None, *CLASSES):
                self._issue("warning", "unknown_class", record, f'{place}class "{icao_class}" is left out')
                icao_class = None
            west, south, east, north = map(float, shape.bounds)
            volumes.append(
                {
                    "uid": uid,
                    "volume": len(volumes),
                    "icao_class": icao_class,
                    **self._limit(record, volume.lower, "lower", place),
                    **self._limit(record, volume.upper, "upper", place),
                    **{"west": west, "south": south, "east": east, "north": north},
                    "geometry": shapely.to_wkb(shape),
                }
            )
            self._check_published(record, volume.lower, volume.upper, place)
            shapes.append(shape)
            self._check_order(record, volumes[-1], place)
        if not volumes:
            raise _Rejected("no_shape", "none of its volumes has a shape")
        for code, detail in times.problems(record.activation):
            self._issue("warning", code, record, detail)
        country = self._country(record, record.country, document)
        name = _text(record.name) or _text(record.designator) or uid
        row = {
            "uid": uid,
            "name": name,
            "designator": _text(record.designator),
            "country": country,
            "kind": kind,
            "kind_group": group_of(kind, [volume["icao_class"] for volume in volumes]),
            "activity": activity,
            "military": bool(record.military),
            "source_type": str(record.source_type),
            "activation": times.describe(record.activation),
            "times": [
                {"condition": activation.condition, **period}
                for activation in record.activation
                for period in map(asdict, activation.periods)
            ],
            "remarks": _text(record.remarks),
            "incomplete": _text(record.incomplete),
            "parts_of": [str(whole) for whole in record.parts_of],
            "valid_from": _utc(record.valid_from),
            "valid_to": _utc(record.valid_to),
            "document": document.name,
        }
        row["match_key"] = _match_key(row, volumes[0], shapes[0])
        if record.incomplete:
            self._issue("warning", "incomplete", record, record.incomplete)
        self.airspaces.append(row)
        self.volumes += volumes
        self._shapes += shapes

    def _place(self, record: Navaid | Point, uid: str, document: Document) -> None:
        try:
            longitude, latitude = float(record.longitude), float(record.latitude)
        except (TypeError, ValueError):
            raise _Rejected("no_position", "it has no position") from None
        if not (abs(longitude) <= 180 and abs(latitude) <= 90):  # also false for NaN
            raise _Rejected("impossible_position", f"{longitude}, {latitude} is not on the earth")
        row = {
            "uid": uid,
            "name": _text(record.name) or uid,
            "source_type": str(record.source_type),
            "longitude": longitude,
            "latitude": latitude,
            "country": self._country(record, record.country, document),
            "document": document.name,
        }
        if isinstance(record, Point):
            row["kind"] = self._known(record, record.kind, POINT_KINDS, "unknown_kind", "other")
            row["compulsory"] = None if record.compulsory is None else bool(record.compulsory)
            self.points.append(row)
            return
        frequency = record.frequency_khz
        if frequency is not None and not (isinstance(frequency, int | float) and 0 < frequency < 1e7):
            self._issue("warning", "unknown_frequency", record, f"frequency {frequency!r} kHz is left out")
            frequency = None
        row["kind"] = self._known(record, record.kind, NAVAID_KINDS, "unknown_kind", "other")
        row |= {"ident": _text(record.ident), "frequency_khz": frequency, "channel": _text(record.channel)}
        self.navaids.append(row)

    # ---------------------------------------------------------------- parts of records

    def _limit(self, record: Airspace, limit: Limit, side: str, place: str) -> dict[str, Any]:
        for code, detail in heights.problems(limit):
            self._issue("warning", code, record, f"{place}{side} limit {detail}")
        return {
            f"{side}_value": limit.value,
            f"{side}_unit": limit.unit,
            f"{side}_ref": limit.ref,
            f"{side}_note": limit.note,
            f"{side}_m": heights.metres(limit),
            f"{side}_basis": heights.basis(limit),
            f"{side}_text": heights.text(limit),
        }

    def _check_published(self, record: Airspace, lower: Limit, upper: Limit, place: str) -> None:
        missing = {
            side: limit
            for side, limit in (("lower", lower), ("upper", upper))
            if limit.value is None and not limit.unlimited
        }
        if len(missing) == 2 and not (lower.note or upper.note):
            return  # an area without any limit, such as the region of a study
        for side, limit in missing.items():
            self._issue("info", "limit_not_published", record, f"{place}{side} limit {heights.text(limit)}")

    def _check_order(self, record: Airspace, row: dict[str, Any], place: str) -> None:
        lower, upper = row["lower_m"], row["upper_m"]
        if lower is None or upper is None:
            return
        # Above ground and above the sea cannot be compared without the terrain, pressure and sea level only roughly.
        if row["lower_basis"] != "surface" and row["lower_basis"] != row["upper_basis"]:
            return
        if upper <= lower:
            detail = (
                f"{place}the upper limit {row['upper_text']} is not above the lower one, {row['lower_text']}"
            )
            self._issue("warning", "upper_not_above_lower", record, detail)

    def _known(
        self, record: Any, value: str | None, known: Iterable[str], code: str, instead: str
    ) -> str | None:
        if value is None or value in known:
            return value
        self._issue("warning", code, record, f'"{value}" becomes "{instead}"')
        return instead

    def _country(self, record: Any, given: str | Sequence[str] | None, document: Document) -> str | None:
        codes = [given] if isinstance(given, str) else list(given or ())
        known = [code.upper() for code in codes if isinstance(code, str) and code.upper() in NAMES]
        if len(known) < len(codes):
            wrong = [code for code in codes if not isinstance(code, str) or code.upper() not in NAMES]
            self._issue("warning", "unknown_country", record, f"country {wrong} is not a code of ISO 3166")
        return ", ".join(dict.fromkeys(known)) or document.country

    def _document(self, record: Any) -> Document:
        if record.document is None and len(self.documents) == 1:
            return self.documents[0]
        if not any(record.document is document for document in self.documents):
            raise _Rejected("no_document", "the reader does not say which file it comes from")
        return record.document

    def _uid(self, record: Any) -> str:
        """The native id, unique within its table. Two records with one id are both kept."""
        table = type(record).__name__
        given = _text(record.native_id)
        if not given:
            raise _Rejected("no_id", "it has no id")
        uid, number = given, self._uids.get((table, given), 0)
        while (table, uid) in self._uids:
            number += 1
            uid = f"{given}-{number}"
        self._uids[table, given] = number or 1
        if uid != given:
            self._uids[table, uid] = 1
            self._issue(
                "warning", "duplicate_id", record, f'the id "{given}" occurs again and becomes "{uid}"'
            )
        return uid

    def _issue(self, severity: Severity, code: str, record: Any, detail: str) -> None:
        document = record.document or (self.documents[0] if len(self.documents) == 1 else None)
        self.issues.append(
            {
                "severity": severity,
                "code": str(code),
                "native_id": None if record.native_id is None else str(record.native_id),
                "name": str(record.name or ""),
                "detail": str(detail),
                "document": document.name if document else "",
            }
        )

    def _find_covered(self) -> None:
        bodies: dict[str, list[covered.Body]] = {}
        for row, shape in zip(self.volumes, self._shapes, strict=True):
            lower, upper = (
                covered.Level(row[f"{side}_m"], row[f"{side}_basis"], row[f"{side}_text"])
                for side in ("lower", "upper")
            )
            bodies.setdefault(row["uid"], []).append(covered.Body(shape, lower, upper, row["icao_class"]))
        found = covered.covered(
            [
                covered.Candidate(
                    row["uid"], row["kind"], row["kind_group"], bodies[row["uid"]], row["parts_of"]
                )
                for row in self.airspaces
            ]
        )
        for row in self.airspaces:
            row["covered_by"] = found.get(row["uid"])


class _Rejected(ValueError):
    """Code and explanation."""


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str | int | float) or isinstance(value, bool):
        raise ValueError(f"{value!r:.100} should be a text")
    return " ".join(str(value).split()) or None


def _utc(value: dt.datetime | None) -> dt.datetime | None:
    return value.replace(tzinfo=dt.UTC) if value is not None and value.tzinfo is None else value


def _match_key(row: dict[str, Any], volume: dict[str, Any], shape: shapely.Geometry) -> str:
    """Finds the same airspace in newer data if the source has given it another id."""
    centre = shape.centroid
    parts = (
        *(row["country"], row["kind"], (row["designator"] or row["name"]).upper()),
        *(volume["icao_class"], volume["lower_text"], volume["upper_text"]),
        *(round(centre.x, 1) if math.isfinite(centre.x) else None, round(centre.y, 1)),
    )
    return hashlib.sha256("|".join(map(str, parts)).encode("utf-8", "replace")).hexdigest()[:16]
