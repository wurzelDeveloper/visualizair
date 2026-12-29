"""Checks each record of a reader and turns it into rows for the store. What does not fit becomes an issue.

One odd value never stops an import, and nothing is changed without saying so.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import math
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import asdict
from typing import Any

import numpy as np
import shapely

from . import covered, geometry, heights, holds, profile, times, turns
from .countries import NAMES
from .model import (
    ACTIVITIES,
    CLASSES,
    HOLDS,
    KINDS,
    NAVAID_KINDS,
    PART_ROLES,
    POINT_KINDS,
    PROCEDURE_KINDS,
    RULES,
    AeroError,
    Airspace,
    Document,
    Hold,
    Issue,
    Leg,
    Limit,
    Navaid,
    Point,
    Procedure,
    ProcedurePart,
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
        self.procedures: list[dict[str, Any]] = []
        self.procedure_legs: list[dict[str, Any]] = []
        self.procedure_turns: list[dict[str, Any]] = []
        self.procedure_holds: list[dict[str, Any]] = []
        self.issues: list[dict[str, Any]] = []
        #: Table and id to the last number that was given to it.
        self._uids: dict[tuple[str, str], int] = {}
        #: What is odd about the procedure that is being read: code and text -> the legs with it.
        self._odd_legs: dict[tuple[str, str], list[str]] = {}
        self._shapes: list[shapely.Geometry] = []

    def add(self, record: Any) -> None:
        if isinstance(record, Issue):
            if record.severity not in _ORDER:
                raise AeroError(f"{record.severity!r} is not a severity of an issue: use {', '.join(_ORDER)}")
            self._issue(record.severity, record.code, record, record.detail)
            return
        if not isinstance(record, Airspace | Navaid | Point | Procedure):
            raise AeroError(
                f"A reader must yield Airspace, Navaid, Point, Procedure or Issue, not {record!r:.200}"
            )
        try:
            document = self._document(record)
            uid = self._uid(record)
            if isinstance(record, Airspace):
                self._airspace(record, uid, document)
            elif isinstance(record, Procedure):
                self._procedure(record, uid, document)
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
        self._count_undrawn()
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
            row |= {
                "compulsory": _truth(record.compulsory),
                "ident": _text(record.ident),
                "airports": _codes(record.airports),
                "remarks": _text(record.remarks),
            }
            self.points.append(row)
            return
        frequency = record.frequency_khz
        if frequency is not None and not (isinstance(frequency, int | float) and 0 < frequency < 1e7):
            self._issue("warning", "unknown_frequency", record, f"frequency {frequency!r} kHz is left out")
            frequency = None
        row["kind"] = self._known(record, record.kind, NAVAID_KINDS, "unknown_kind", "other")
        row |= {"ident": _text(record.ident), "frequency_khz": frequency, "channel": _text(record.channel)}
        self.navaids.append(row)

    def _procedure(self, record: Procedure, uid: str, document: Document) -> None:
        airport = _text(record.airport)
        row = {
            "uid": uid,
            "name": _text(record.name) or _text(record.designator) or uid,
            "designator": _text(record.designator),
            "kind": self._known(record, record.kind, PROCEDURE_KINDS, "unknown_kind", "other"),
            "airport": airport and airport.upper(),
            "runways": _codes(record.runways),
            "rnav": _truth(record.rnav),
            "country": self._country(record, record.country, document),
            "source_type": str(record.source_type),
            "description": _text(record.description),
            "remarks": _text(record.remarks),
            "incomplete": _text(record.incomplete),
            "valid_from": _utc(record.valid_from),
            "valid_to": _utc(record.valid_to),
            "document": document.name,
        }
        self._odd_legs.clear()
        legs: list[dict[str, Any]] = []
        ways: list[list[profile.Way]] = []
        paths: list[list[np.ndarray]] = []
        waits: list[Hold | None] = []
        for number, part in enumerate(record.parts):
            shared = {
                "uid": uid,
                "part": number,
                "part_name": _text(part.name),
                "part_role": self._known(record, part.role, PART_ROLES, "unknown_role", "common"),
                "part_runways": _codes(part.runways),
            }
            places = [f"{part.name or f'part {number + 1}'}, leg {n + 1}" for n in range(len(part.legs))]
            own = [self._path(leg, place) for leg, place in zip(part.legs, places, strict=True)]
            waits += [self._hold(leg, place) for leg, place in zip(part.legs, places, strict=True)]
            rows = [{**shared, "leg": n, **self._leg(leg, places[n])} for n, leg in enumerate(part.legs)]
            _place_ends(rows, own)
            ways.append([_way(row, path) for row, path in zip(rows, own, strict=True)])
            legs += rows
            paths += own
        profile.draw(ways, _grounds(row, record.parts, ways))
        self._mark_doubtful(record, legs, [way for part in ways for way in part])
        for (code, detail), places in self._odd_legs.items():
            # A line of a file can become many legs, which then all have the same mistake.
            more = f" and {len(places) - 1} more" if len(places) > 1 else ""
            self._issue("warning", code, record, f"{places[0]}{more}: {detail}")
        shapes = []
        for leg, way, path in zip(legs, (way for part in ways for way in part), paths, strict=True):
            leg |= {"start_height_m": way.start, "end_height_m": way.end, "geometry": None}
            if not path:
                continue
            if way.heights is not None:
                for piece, along in zip(path, _shared_out(way.heights, path), strict=True):
                    piece[:, 2] = along
            shape = geometry.drawn(path, way.heights is not None)
            shapes.append(shape)
            leg["geometry"] = shapely.to_wkb(shape)
            leg["path_m"] = geometry.length(path)
            if leg["length_m"] is None:
                leg["length_m"] = round(leg["path_m"], 1)
        row["length_m"] = round(sum(leg.pop("path_m", 0.0) for leg in legs), 1) if shapes else None
        shapes += self._racetracks(legs, waits, paths)
        row["has_path"] = bool(shapes)
        bounds = map(float, shapely.total_bounds(shapes)) if shapes else (None,) * 4
        row |= dict(zip(("west", "south", "east", "north"), bounds, strict=True))
        self._turns(row, legs, paths)
        self.procedures.append(row)
        self.procedure_legs += legs

    def _turns(
        self, row: dict[str, Any], legs: Sequence[dict[str, Any]], paths: Sequence[list[np.ndarray]]
    ) -> None:
        """Estimated turns. The published legs stay as they are, and only say how much of them nobody flies."""
        parts: list[turns.Part] = []
        for leg, path in zip(legs, paths, strict=True):
            while len(parts) <= leg["part"]:  # more than one if a part has no legs
                parts.append(turns.Part([], leg["part_role"], leg["part_runways"]))
            limit = leg["speed_kt"] if leg["speed_rule"] in ("at", "at_or_below") else None
            parts[-1].steps.append(turns.Step(path, leg["fly_over"], limit, leg["type"] in HOLDS))
        found = turns.estimate(row["kind"], parts)
        by_number = {(leg["part"], leg["leg"]): leg for leg in legs}
        for leg, step in zip(legs, (step for part in parts for step in part.steps), strict=True):
            leg |= {"corner_start_m": step.corner_start_m, "corner_end_m": step.corner_end_m}
        for turn in found:
            if turn.unfit:
                continue
            has_heights = bool(np.isfinite(turn.corners[:, 2]).all())
            self.procedure_turns.append(
                {
                    "uid": row["uid"],
                    **dict(zip(("part", "leg"), turn.leg, strict=True)),
                    **dict(zip(("next_part", "next_leg"), turn.next_leg, strict=True)),
                    "fix": by_number[turn.leg]["end_fix"] or by_number[turn.next_leg]["start_fix"],
                    **{
                        name: getattr(turn, name)
                        for name in ("angle", "side", "speed_kt", "radius_m", "lead_m")
                    },
                    "geometry": shapely.to_wkb(geometry.drawn([turn.corners], has_heights)),
                }
            )

    def _racetracks(
        self,
        legs: Sequence[dict[str, Any]],
        waits: Sequence[Hold | None],
        paths: Sequence[list[np.ndarray]],
    ) -> list[shapely.Geometry]:
        """Those of all holds of a procedure for which enough is known. The published legs stay as they are."""
        shapes = []
        for leg, hold, path in zip(legs, waits, paths, strict=True):
            side = hold and (hold.side or leg["turn"])
            if not hold or not side or (path and not holds.is_inbound(path)):
                continue
            height = leg["end_height_m"]
            if (
                height is not None
                and leg["lower_m"] is not None
                and leg["height_rule"] in ("at", "at_or_above", "between")
            ):
                height = max(height, leg["lower_m"])  # the way may come to it lower, but nobody waits there
            lowest = next(
                (one for one in (height, leg["lower_m"], heights.metres(hold.lower)) if one is not None), None
            )
            speed, source = hold.speed_kt, "hold"
            if speed is None and leg["speed_rule"] in ("at", "at_or_below"):
                least, most = holds.SPEEDS_KT
                speed, source = leg["speed_kt"], "leg"
                speed = speed if speed is not None and least <= speed <= most else None
            if speed is None:
                speed, source = holds.most_kt(lowest), "icao"
            length = hold.length_m
            if length is None and hold.minutes is None:
                least, most = holds.STRAIGHT_M
                length = leg["length_m"] if leg["length_m"] and least <= leg["length_m"] <= most else None
            minutes = hold.minutes or holds.usual_minutes(lowest)
            found = holds.around(
                path[0] if path else None,
                None if leg["longitude"] is None else (leg["longitude"], leg["latitude"]),
                leg["course"] if hold.course is None else hold.course,
                length or minutes * 60 * speed * turns.KNOT,
                side,
                speed,
                height,
            )
            if not found:
                continue
            shapes.append(geometry.drawn([found.corners], height is not None))
            self.procedure_holds.append(
                {
                    **{name: leg[name] for name in ("uid", "part", "leg")},
                    "fix": leg["end_fix"],
                    "speed_from": source,
                    "inbound_course": found.course,
                    **{name: getattr(found, name) for name in ("side", "speed_kt", "radius_m", "straight_m")},
                    "geometry": shapely.to_wkb(shapes[-1]),
                }
            )
        return shapes

    def _mark_doubtful(
        self, record: Procedure, legs: Sequence[dict[str, Any]], ways: Sequence[profile.Way]
    ) -> None:
        for leg in (leg for leg, way in zip(legs, ways, strict=True) if way.doubtful):
            lower, upper = (
                leg[f"{side}_text"] if leg[f"{side}_m"] is not None else None for side in ("lower", "upper")
            )
            height = heights.with_rule(lower, upper, leg["height_rule"])
            fix = f" at {leg['end_fix']}" if leg["end_fix"] else ""
            why = "does not fit the heights before and after it, so it is not used for drawing"
            self._issue("warning", "doubtful_height", record, f"the height{fix} ({height}) {why}")
            note = "the height does not fit those before and after it and is not used for drawing"
            leg["remarks"] = "; ".join(filter(None, (leg["remarks"], note)))

    def _path(self, leg: Leg, where: str) -> list[np.ndarray]:
        if leg.path is None:
            return []
        try:
            return geometry.line(leg.path)
        except geometry.ShapeError as reason:
            self._odd(where, *reason.args)
            return []

    def _leg(self, leg: Leg, where: str) -> dict[str, Any]:
        longitude, latitude = self._position(leg, where)
        limits = {}
        for side, limit in (("lower", leg.lower), ("upper", leg.upper)):
            for code, detail in heights.problems(limit):
                self._odd(where, code, f"{side} limit {detail}")
            limits |= _limit(limit, side)
        return {
            "type": _text(leg.type),
            "start_fix": _text(leg.start),
            "end_fix": _text(leg.end),
            "longitude": longitude,
            "latitude": latitude,
            **limits,
            "height_rule": self._one_of(leg.height_rule, RULES, "height rule", where),
            "speed_kt": self._number(leg.speed_kt, "speed", where, 0, 2000),
            "speed_rule": self._one_of(leg.speed_rule, RULES[:-1], "speed rule", where),
            "course": self._number(leg.course, "course", where, 0, 360),
            "length_m": self._number(leg.length_m, "length", where, 0, 5e7),
            "turn": self._one_of(leg.turn, ("left", "right"), "turn", where),
            "fly_over": _truth(leg.fly_over),
            "remarks": _text(leg.remarks),
            "calculated_m": self._number(leg.calculated_m, "calculated length", where, 0, 5e7),
        }

    def _hold(self, leg: Leg, where: str) -> Hold | None:
        """What is published of a hold, without values that cannot be right. None if the leg is none."""
        if _text(leg.type) not in HOLDS:
            return None
        given = leg.hold or Hold()
        for code, detail in heights.problems(given.lower):
            if (
                code == "unreadable_limit"
            ):  # what it is measured from does not matter for what it is needed for
                self._odd(where, code, f"lower limit of the hold: {detail}")
        return Hold(
            self._one_of(given.side, ("left", "right"), "side of the hold", where),
            self._number(given.minutes, "time of the hold", where, *holds.MINUTES),
            self._number(given.length_m, "length of the hold", where, *holds.STRAIGHT_M),
            self._number(given.speed_kt, "speed of the hold", where, *holds.SPEEDS_KT),
            self._number(given.course, "course of the hold", where, 0, 360),
            given.lower,
        )

    def _position(self, leg: Leg, where: str) -> tuple[float | None, float | None]:
        if leg.position is None:
            return None, None
        longitude, latitude = map(float, leg.position)
        if abs(longitude) <= 180 and abs(latitude) <= 90:  # false for NaN
            return longitude, latitude
        self._odd(where, "impossible_position", f"its fix at {longitude}, {latitude} is not on the earth")
        return None, None

    def _odd(self, where: str, code: str, detail: str) -> None:
        self._odd_legs.setdefault((code, detail), []).append(where)

    def _one_of(self, value: str | None, known: Sequence[str], what: str, where: str) -> str | None:
        if value is None or value in known:
            return value
        self._odd(where, "unknown_rule", f'the {what} "{value}" is left out')
        return None

    def _number(self, value: float | None, what: str, where: str, least: float, most: float) -> float | None:
        if value is None:
            return None
        if isinstance(value, int | float) and least <= value <= most:  # false for NaN
            return float(value)
        self._odd(where, "impossible_number", f"the {what} {value!r:.50} is left out")
        return None

    # ---------------------------------------------------------------- parts of records

    def _limit(self, record: Any, limit: Limit, side: str, place: str) -> dict[str, Any]:
        for code, detail in heights.problems(limit):
            self._issue("warning", code, record, f"{place}{side} limit {detail}")
        return _limit(limit, side)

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

    def _count_undrawn(self) -> None:
        """One note for each file: a country has hundreds of such procedures, and each of them says it itself."""
        in_words = Counter(row["document"] for row in self.procedures if not row["has_path"])
        in_part = Counter(row["document"] for row in self.procedures if row["has_path"] and row["incomplete"])
        for counts, code, text in (
            (in_words, "no_path", "published without a path, so they are not on the map but in the lists"),
            (in_part, "incomplete", "on the map only in part. Each of them says what is missing"),
        ):
            for name, count in counts.items():
                document = next(document for document in self.documents if document.name == name)
                noun = "procedure is" if count == 1 else "procedures are"
                self.add(Issue("info", code, f"{count} {noun} {text}", document=document))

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


def _limit(limit: Limit, side: str) -> dict[str, Any]:
    return {
        f"{side}_value": limit.value,
        f"{side}_unit": limit.unit,
        f"{side}_ref": limit.ref,
        f"{side}_note": limit.note,
        f"{side}_m": heights.metres(limit),
        f"{side}_basis": heights.basis(limit),
        f"{side}_text": heights.text(limit),
    }


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str | int | float) or isinstance(value, bool):
        raise ValueError(f"{value!r:.100} should be a text")
    return " ".join(str(value).split()) or None


def _truth(value: Any) -> bool | None:
    return None if value is None else bool(value)


def _codes(values: Any) -> list[str]:
    """Runways or airports, each once: "25C". One text with several ("05/23") is taken apart."""
    texts = [values] if isinstance(values, str) else list(values or ())
    codes = (code for text in texts for code in str(_text(text) or "").upper().split("/"))
    return list(dict.fromkeys(code.strip() for code in codes if code.strip()))


def _place_ends(rows: Sequence[dict[str, Any]], paths: Sequence[Sequence[np.ndarray]]) -> None:
    """The position of the fix at the end of a leg, if the reader does not give it: where its path ends or, without one,
    where that of the next leg begins."""
    for number, row in enumerate(rows):
        if row["longitude"] is not None:
            continue
        following = paths[number + 1] if number + 1 < len(paths) else ()
        corner = paths[number][-1][-1] if paths[number] else following[0][0] if following else None
        if corner is not None:
            row["longitude"] = (
                float((corner[0] + 180) % 360 - 180) if abs(corner[0]) > 180 else float(corner[0])
            )
            row["latitude"] = float(corner[1])


def _way(row: dict[str, Any], path: Sequence[np.ndarray]) -> profile.Way:
    lower, upper = row["lower_m"], row["upper_m"]
    loose = row["height_rule"] == "at_or_below" and upper is not None
    return profile.Way(
        np.concatenate(path) if path else np.empty((0, 3)),
        lower if lower is not None else upper,
        None if row["longitude"] is None else (row["longitude"], row["latitude"]),
        hold=row["type"] in HOLDS,
        between=(-math.inf if lower is None else lower, upper) if loose else None,
    )


def _grounds(
    row: dict[str, Any], parts: Sequence[ProcedurePart], ways: Sequence[Sequence[profile.Way]]
) -> dict[int, float]:
    """The elevation of the airport for those parts of a departure that begin there."""
    if row["kind"] != "sid":
        return {}
    grounds = {}
    for number, (part, own) in enumerate(zip(parts, ways, strict=True)):
        start = next((way.corners[0] for way in own if len(way.corners)), None)
        if start is not None and (number == 0 or part.role == "runway"):
            elevation = profile.elevation(row["airport"], start)
            if elevation is not None:
                grounds[number] = elevation
    return grounds


def _shared_out(values: np.ndarray, pieces: Sequence[np.ndarray]) -> list[np.ndarray]:
    return np.split(values, np.cumsum([len(piece) for piece in pieces])[:-1])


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
