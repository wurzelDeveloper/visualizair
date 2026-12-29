"""openAIP: airspaces, navaids and reporting points of most countries, one GeoJSON file each.

The codes are those of https://api.core.openaip.net/api/schemas/response/. An unknown one never stops the import.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from .countries import NAMES
from .model import (
    DAYS,
    Activation,
    AeroError,
    Airspace,
    Document,
    FetchContext,
    Issue,
    Licence,
    Limit,
    Match,
    Navaid,
    NoOptions,
    Period,
    Point,
    Probe,
    Record,
    SetFields,
    Volume,
)

LICENCE = Licence(
    "CC BY-NC 4.0",
    attribution="Aeronautical data: openAIP (CC BY-NC 4.0)",
    url="https://creativecommons.org/licenses/by-nc/4.0/",
    noncommercial=True,
)
_ADDRESS = "https://s3.openaip.net/openaip-system-exports/"
#: The countries that openAIP has airspaces for: on 28 December 2026 each address <code>_asp.geojson was asked for its
#: head, for all codes of ISO 3166. One that comes later can still be loaded with ``visualizair aero fetch``.
_COUNTRIES = """
    AE AF AL AM AO AR AT AU AZ BA BE BF BG BH BJ BN BR BW BY CA CF CG CH CL CM CN CO CR CW CY CZ DE DJ DK DZ EE ES FI FK FO
    FR GA GB GE GG GL GQ GR GW GY HK HR HU ID IE IL IM IN IR IS IT JE JP KE KM KP KZ LA LK LT LU LV LY MA MD MG MK ML MM MN
    MR MT MU MV MW MX MY MZ NA NC NE NL NO NP NZ OM PF PG PH PK PL PR PT PY QA RE RO RS RU RW SA SC SE SI SK SN SO SS TD TG
    TH TJ TL TM TN TR US UY UZ VE VU ZA
""".split()

#: Code: name in the source, kind, activity, military.
_TYPES: dict[int, tuple[str, str, str | None, bool]] = {
    0: ("OTHER", "other", None, False),
    1: ("RESTRICTED", "restricted", None, False),
    2: ("DANGER", "danger", None, False),
    3: ("PROHIBITED", "prohibited", None, False),
    4: ("CTR", "ctr", None, False),
    5: ("TMZ", "tmz", None, False),
    6: ("RMZ", "rmz", None, False),
    7: ("TMA", "tma", None, False),
    8: ("TRA", "tra", None, False),
    9: ("TSA", "tsa", None, False),
    10: ("FIR", "fir", None, False),
    11: ("UIR", "uir", None, False),
    12: ("ADIZ", "adiz", None, False),
    13: ("ATZ", "atz", None, False),
    14: ("MATZ", "atz", None, True),
    15: ("AIRWAY", "airway", None, False),
    16: ("MTR", "mil_route", None, True),
    17: ("ALERT", "alert", None, False),
    18: ("WARNING", "warning", None, False),
    19: ("PROTECTED", "protected", None, False),
    20: ("HTZ", "other", None, False),  # helicopter traffic zone
    21: ("GLIDING SECTOR", "activity", "gliding", False),
    22: ("TRP", "other", None, False),  # transponder setting
    23: ("TIZ", "info_zone", None, False),
    24: ("TIA", "info_zone", None, False),
    25: ("MTA", "mil_training", None, True),
    26: ("CTA", "cta", None, False),
    27: ("ACC SECTOR", "sector", None, False),
    28: ("SPORT", "activity", "other", False),  # the activity says which
    29: ("LOW OVERFLIGHT RESTRICTION", "protected", None, False),
    30: ("MRT", "mil_route", None, True),
    31: ("TFR", "mil_route", None, True),  # tactical feeding route
    32: ("VFR SECTOR", "vfr_sector", None, False),
    33: ("FIS SECTOR", "fis_sector", None, False),
    34: ("LTA", "cta", None, False),  # lower traffic area
    35: ("UTA", "uta", None, False),
    36: ("MCTR", "ctr", None, True),
}
#: 8: "unclassified or special use".
_CLASSES = {0: "A", 1: "B", 2: "C", 3: "D", 4: "E", 5: "F", 6: "G", 8: None}
_ACTIVITIES = {
    **{0: None, 1: "parachute", 2: "aerobatics", 3: "aeroclub", 4: "ultralight", 5: "hang_gliding"},
    6: "other",  # allowed by openAIP, but not explained
}
_UNITS = {0: "M", 1: "FT", 6: "FL"}
_REFERENCES = {0: "SFC", 1: "MSL", 2: "STD"}
#: How openAIP writes "unlimited" as a flight level. FL 950 or FL 1000 are heights: missiles fly there.
_UNLIMITED = (999, 9999)
_NAVAIDS = {
    0: ("DME", "dme"),
    1: ("TACAN", "tacan"),
    2: ("NDB", "ndb"),
    3: ("VOR", "vor"),
    4: ("VOR-DME", "vor_dme"),
    5: ("VORTAC", "vortac"),
    6: ("DVOR", "vor"),
    7: ("DVOR-DME", "vor_dme"),
    8: ("DVORTAC", "vortac"),
}

_DEFAULT_HOURS = ("00:00", "00:00")


class OpenAipSource:
    id = "openaip"
    title = "openAIP"
    licence = LICENCE
    url = "https://www.openaip.net"
    note = (
        "Collected by volunteers and from official publications. Good for lower airspace; upper sectors are mostly missing."
        " Not for navigation."
    )
    hosts = ("s3.openaip.net",)

    def countries(self) -> Sequence[str]:
        return tuple(_COUNTRIES)

    def fetch(self, ctx: FetchContext, country: str) -> list[Document]:
        code = country.lower()
        # Only the airspaces are there for every country that openAIP has.
        documents = [
            ctx.get(f"{_ADDRESS}{code}_asp.geojson"),
            ctx.get(f"{_ADDRESS}{code}_nav.geojson", optional=True),
            ctx.get(f"{_ADDRESS}{code}_rpp.geojson", optional=True),
        ]
        if documents[-1]:  # only for the airports that the reporting points belong to
            documents.append(ctx.get(f"{_ADDRESS}{code}_apt.geojson", optional=True))
        return [document for document in documents if document]


class OpenAipReader:
    id = "openaip"
    title = "openAIP GeoJSON"
    Options = NoOptions

    def detect(self, probe: Probe) -> Match | None:
        contents: Counter[str] = Counter()
        countries: Counter[str] = Counter()
        mine, airports, notes = [], [], []
        for document in probe.documents:
            features = _features(document)
            what = _content(features)
            if what is None:
                continue
            if what == "airports":
                airports.append(document)
                continue
            if what not in _READ:
                notes.append(f"{document.name} holds {what}, which are not read.")
                continue
            mine.append(document)
            contents[what] += len(features)
            codes = (feature["properties"].get("country") for feature in features if _is_feature(feature))
            countries.update(code for code in codes if isinstance(code, str))
        needed = "reporting points" in contents
        notes += [
            f"{document.name} holds airports. "
            + ("Only the ICAO codes for the reporting points are read. " if needed else "They are not read. ")
            + "The map has its own list of airports."
            for document in airports
        ]
        if needed:
            mine += airports
        if not mine:
            if notes and len(notes) == len(probe.documents):
                raise AeroError(" ".join(notes))
            return None
        country = countries.most_common(1)[0][0] if countries else None
        if country not in NAMES:
            country = None
        return Match(
            0.95,
            f"openAIP {', '.join(contents)}",
            notes=notes,
            contents=list(contents.items()),
            fields=SetFields(
                title=f"openAIP {NAMES[country]}" if country else "openAIP",
                country=country if len(countries) == 1 else None,
                publisher="openAIP",
                licence=LICENCE.name,
                attribution=LICENCE.attribution,
            ),
            documents=mine,
        )

    def read(self, documents: Sequence[Document], options: NoOptions) -> Iterable[Record]:
        airports: dict[str, str] = {}
        for document in documents:
            if _content(_features(document)) == "airports":
                airports |= _airport_codes(_features(document))
        for document in documents:
            document.publisher = document.publisher or "openAIP"
            document.licence = document.licence or LICENCE
            features = _features(document)
            if _content(features) == "airports":
                continue
            read = _READ.get(_content(features) or "")
            if read is None:
                yield Issue("warning", "unknown_content", "this file is not read", document=document)
                continue
            for number, feature in enumerate(features):
                try:
                    for record in read(feature["properties"], feature.get("geometry"), document):
                        if isinstance(record, Point):
                            record.airports = _codes_of(feature["properties"].get("airports"), airports)
                        yield record
                except Exception as error:
                    yield _unreadable(feature, number, document, error)


def _features(document: Document) -> list[Any]:
    content = document.json()
    if not isinstance(content, dict) or content.get("type") != "FeatureCollection":
        return []
    features = content.get("features")
    return features if isinstance(features, list) else []


def _is_feature(feature: Any) -> bool:
    return isinstance(feature, dict) and isinstance(feature.get("properties"), dict)


def _content(features: Sequence[Any]) -> str | None:
    """What a file holds, by the names in its first records; None if it is not from openAIP."""
    for feature in features[:20]:
        names = feature["properties"].keys() if _is_feature(feature) else set()
        if "_id" not in names:
            continue
        if {"icaoClass", "upperLimit"} <= names:
            return "airspaces"
        if {"identifier", "frequency"} <= names:
            return "navaids"
        if "trafficType" in names or "runways" in names:
            return "airports"
        if "osmId" in names or "osmTags" in names:
            return "obstacles"
        if "compulsory" in names:
            return "reporting points"
    return None


def _unreadable(feature: Any, number: int, document: Document, error: Exception) -> Issue:
    properties = feature["properties"] if _is_feature(feature) else {}
    what = f"it has no {error}" if isinstance(error, KeyError) else f"{type(error).__name__}: {error}"
    return Issue(
        "rejected",
        "unreadable",
        f"record {number + 1}: {what}",
        str(properties.get("name", "")),
        str(properties.get("_id", "")) or None,
        document,
    )


# ---------------------------------------------------------------- airspaces


def _airspace(properties: dict[str, Any], geometry: Any, document: Document) -> Iterable[Record]:
    from shapely.geometry import shape

    def issue(code: str, detail: str) -> Issue:
        return Issue("warning", code, detail, properties["name"], properties["_id"], document)

    code, class_code, activity_code = (properties.get(name) for name in ("type", "icaoClass", "activity"))
    if code in _TYPES:
        label, kind, activity, military = _TYPES[code]
    else:
        label, kind, activity, military = "UNKNOWN", "other", None, False
        yield issue("unknown_kind", f'type {code!r} becomes "other"')
    if class_code not in _CLASSES:
        yield issue("unknown_class", f"class {class_code!r} is left out")
    icao_class = _CLASSES.get(class_code)
    if activity_code not in _ACTIVITIES:
        yield issue("unknown_activity", f"activity {activity_code!r} is left out")
    if kind == "other" and code == 0 and icao_class:
        kind = "class_area"  # openAIP has no type for it: the German class E areas and the glider areas of New Zealand
    activation, hints = _activation(properties)
    for hint in hints:
        yield issue("unclear_hours", hint)
    if any(not isinstance(one, dict) or not one.get("value") for one in properties.get("frequencies") or ()):
        yield issue("unreadable_frequency", "a frequency is damaged in the source and left out")
    yield Airspace(
        native_id=properties["_id"],
        name=properties["name"],
        kind=kind,
        source_type=f"{code} {label}",
        volumes=[
            Volume(
                shape(geometry) if geometry else None,
                _limit(properties.get("lowerLimit"), properties.get("lowerLimitMin"), "at least"),
                _limit(properties.get("upperLimit"), properties.get("upperLimitMax"), "at most"),
                icao_class,
            )
        ],
        document=document,
        country=properties.get("country"),
        activity=_ACTIVITIES.get(activity_code) or activity,
        military=military,
        activation=activation,
        remarks=_remarks(properties),
        valid_from=_moment(properties.get("activeFrom")),
        valid_to=_moment(properties.get("activeUntil")),
    )


def _limit(given: Any, other: Any, word: str) -> Limit:
    if not given:
        return Limit(note=f"{word} {_plain(_limit(other, None, ''))}" if other else None)
    unit, reference = given.get("unit"), given.get("referenceDatum")
    limit = Limit(
        given.get("value"),
        _UNITS.get(unit, f"code {unit}"),
        _REFERENCES.get(reference, f"code {reference}"),
    )
    limit.unlimited = limit.unit == "FL" and limit.value in _UNLIMITED
    if other:
        limit.note = f"{word} {_plain(_limit(other, None, ''))}"
    return limit


def _plain(limit: Limit) -> str:
    from .heights import text

    return text(limit)


def _activation(properties: dict[str, Any]) -> tuple[list[Activation], list[str]]:
    """Conditions and hours, and what is unclear about them.

    openAIP fills in 00:00 to 00:00 for every day if nobody entered hours. That is not a timetable.
    """
    found = []
    if properties.get("byNotam"):
        found.append(Activation("notam"))
    if properties.get("onDemand") or properties.get("onRequest"):
        found.append(Activation("on_request"))
    if properties.get("specialAgreement"):
        found.append(Activation(note="only with a special agreement"))
    hours = properties.get("hoursOfOperation") or {}
    note = hours.get("remarks")
    days = [day for day in hours.get("operatingHours") or () if isinstance(day, dict)]
    hints = []
    given = [day for day in days if not _is_default(day)]
    if given:
        periods = _periods(given)
        if len(given) < len(days):
            left = sorted({day.get("dayOfWeek") for day in days if _is_default(day)}, key=str)
            names = ", ".join(_weekday(day).capitalize() for day in left)
            text = f"{names}: 00:00 to 00:00 in the source, which can mean all day or never"
            hints.append(text)
            periods[-1].note = "; ".join(part for part in (periods[-1].note, text) if part)
        found.append(Activation(periods=periods, note=note))
    elif note:
        found.append(Activation(note=note))
    return found, hints


def _is_default(day: dict[str, Any]) -> bool:
    flags = ("sunrise", "sunset", "byNotam", "publicHolidaysExcluded", "remarks")
    return (day.get("startTime"), day.get("endTime")) == _DEFAULT_HOURS and not any(map(day.get, flags))


def _weekday(number: Any) -> str:
    return DAYS[number] if isinstance(number, int) and 0 <= number < 7 else f"day {number}"


def _periods(days: Sequence[dict[str, Any]]) -> list[Period]:
    """One period for each run of days with the same hours."""

    def hours(day: dict[str, Any]) -> tuple[Any, ...]:
        names = ("startTime", "endTime", "sunrise", "sunset", "byNotam", "publicHolidaysExcluded", "remarks")
        return tuple(day.get(name) or None for name in names)

    same_hours: dict[tuple[Any, ...], list[Any]] = {}
    for day in days:
        same_hours.setdefault(hours(day), []).append(day.get("dayOfWeek"))
    periods = [
        (first, _period(_weekday(first), _weekday(last), *key))
        for key, numbers in same_hours.items()
        for first, last in _runs(sorted(set(numbers), key=str))
    ]
    return [period for _, period in sorted(periods, key=lambda item: str(item[0]))]


def _runs(numbers: Sequence[Any]) -> list[tuple[Any, Any]]:
    runs: list[list[Any]] = []
    for number in numbers:
        if runs and isinstance(number, int) and isinstance(runs[-1][1], int) and number == runs[-1][1] + 1:
            runs[-1][1] = number
        else:
            runs.append([number, number])
    return [(first, last) for first, last in runs]


def _period(
    first: str,
    last: str,
    start: str | None,
    end: str | None,
    sunrise: bool | None,
    sunset: bool | None,
    notam: bool | None,
    no_holidays: bool | None,
    remarks: str | None,
) -> Period:
    notes = [
        "by NOTAM" if notam else "",
        "not on public holidays" if no_holidays else "",
        " ".join(str(remarks).split()) if remarks else "",
    ]
    return Period(
        day=first,
        day_til=last if last != first else None,
        start=None if sunrise or not start else start[:5],
        end=None if sunset or not end else end[:5],
        start_event="SR" if sunrise else None,
        end_event="SS" if sunset else None,
        zone=None,  # openAIP does not say which clock it means
        note=", ".join(filter(None, notes)) or None,
    )


def _remarks(properties: dict[str, Any]) -> str | None:
    """What has no column of its own, so that it is not lost."""
    parts = [properties.get("remarks")]
    if properties.get("requestCompliance"):
        parts.append("Not official: an authority asks to respect it")
    for frequency in properties.get("frequencies") or ():
        if isinstance(frequency, dict) and frequency.get("value"):
            parts.append(
                " ".join(str(part) for part in (frequency.get("name"), frequency["value"], "MHz") if part)
            )
    codes = [
        str(setting["code"])
        for setting in properties.get("transponderSettings") or ()
        if isinstance(setting, dict) and setting.get("code")
    ]
    if codes:
        parts.append(f"Transponder {', '.join(codes)}")
    return ". ".join(str(part).strip().rstrip(".") for part in parts if part) or None


def _moment(value: Any) -> dt.datetime | None:
    return dt.datetime.fromisoformat(value) if value else None


# ---------------------------------------------------------------- navaids and points


def _navaid(properties: dict[str, Any], geometry: Any, document: Document) -> Iterable[Record]:
    code, given = properties.get("type"), properties.get("frequency") or {}
    label, kind = _NAVAIDS.get(code, ("UNKNOWN", f"type {code}"))
    longitude, latitude = _position(geometry)
    yield Navaid(
        native_id=properties["_id"],
        name=properties["name"],
        ident=properties.get("identifier"),
        kind=kind,
        source_type=f"{code} {label}",
        longitude=longitude,
        latitude=latitude,
        document=document,
        frequency_khz=float(given["value"]) * {1: 1, 2: 1000}[given["unit"]] if given.get("value") else None,
        channel=properties.get("channel"),
        country=properties.get("country"),
    )


def _point(properties: dict[str, Any], geometry: Any, document: Document) -> Iterable[Record]:
    longitude, latitude = _position(geometry)
    yield Point(
        native_id=properties["_id"],
        name=properties["name"],
        kind="vfr",
        source_type="reporting point",
        longitude=longitude,
        latitude=latitude,
        document=document,
        compulsory=properties.get("compulsory"),
        country=properties.get("country"),
        remarks=properties.get("remarks"),
    )


def _airport_codes(features: Sequence[Any]) -> dict[str, str]:
    """Id of openAIP -> ICAO code. Small aerodromes have none."""
    found = (feature["properties"] for feature in features if _is_feature(feature))
    return {
        str(one["_id"]): one["icaoCode"]
        for one in found
        if "_id" in one and isinstance(one.get("icaoCode"), str)
    }


def _codes_of(ids: Any, airports: dict[str, str]) -> list[str]:
    return [airports[str(id)] for id in ids if str(id) in airports] if isinstance(ids, list) else []


def _position(geometry: Any) -> tuple[Any, Any]:
    if not geometry or geometry.get("type") != "Point":
        return None, None
    return geometry["coordinates"][0], geometry["coordinates"][1]


_READ: dict[str, Callable[[dict[str, Any], Any, Document], Iterable[Record]]] = {
    "airspaces": _airspace,
    "navaids": _navaid,
    "reporting points": _point,
}
