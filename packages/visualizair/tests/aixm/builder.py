"""Writes small AIXM files for tests. Everything in them is made up; only the structure is that of real ones.

Positions are (longitude, latitude), as in the program. The files have them the other way round.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from visualizair.aero.aixm import AixmReader
from visualizair.aero.model import Airspace, Document, Issue, Match, NoOptions, Point, Probe, Procedure

Position = tuple[float, float]

HEAD = """<?xml version="1.0" encoding="UTF-8"?>
<message:AIXMBasicMessage gml:id="message"
  xmlns:message="http://www.aixm.aero/schema/{version}/message" xmlns:aixm="http://www.aixm.aero/schema/{version}"
  xmlns:gml="http://www.opengis.net/gml/3.2" xmlns:xlink="http://www.w3.org/1999/xlink"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
  xmlns:gmd="http://www.isotc211.org/2005/gmd" xmlns:gco="http://www.isotc211.org/2005/gco">
"""


def message(*features: str, metadata: str = "", version: str = "5.1.1") -> str:
    members = "\n".join(f"<message:hasMember>{feature}</message:hasMember>" for feature in features)
    about = f"<aixm:messageMetadata>{metadata}</aixm:messageMetadata>" if metadata else ""
    return f"{HEAD.format(version=version)}{about}{members}</message:AIXMBasicMessage>"


def tag(name: str, text: object = None, **attributes: str) -> str:
    """An element of AIXM. Nothing without a text."""
    if text is None:
        return ""
    given = "".join(f' {key}="{value}"' for key, value in attributes.items())
    return f"<aixm:{name}{given}>{text}</aixm:{name}>"


def time_slice(
    feature: str, content: str, kind="BASELINE", begin="2026-01-01T00:00:00Z", sequence: int = 1
) -> str:
    return f"""<aixm:timeSlice><aixm:{feature}TimeSlice>
      <gml:validTime><gml:TimePeriod><gml:beginPosition>{begin}</gml:beginPosition>
      <gml:endPosition indeterminatePosition="unknown"/></gml:TimePeriod></gml:validTime>
      <aixm:interpretation>{kind}</aixm:interpretation><aixm:sequenceNumber>{sequence}</aixm:sequenceNumber>
      {content}</aixm:{feature}TimeSlice></aixm:timeSlice>"""


def feature(name: str, id: str, *content: str, slices: str | None = None) -> str:
    return f"""<aixm:{name} gml:id="uuid.{id}"><gml:identifier codeSpace="urn:uuid:">{id}</gml:identifier>
      {slices if slices is not None else time_slice(name, "".join(content))}</aixm:{name}>"""


def airspace(id: str, *content: str, type: str | None = "CTR", name: str | None = None, **more: str) -> str:
    """``more``: other simple elements, such as ``designator="EDXX"``."""
    simple = "".join(tag(key, value) for key, value in more.items())
    return feature("Airspace", id, tag("type", type), tag("name", name or id.upper()), simple, *content)


# ---------------------------------------------------------------- volumes


def limit(side: str, text: str | None) -> str:
    """ "1000 FT SFC", "100 FL STD", "UNL" or "GND"."""
    if text is None:
        return ""
    value, unit, ref = [*text.split(), None, None][:3]
    return (tag(f"{side}Limit", value, uom=unit) if unit else tag(f"{side}Limit", value)) + tag(
        f"{side}LimitReference", ref
    )


def component(
    shape: str = "",
    lower: str | None = "GND",
    upper: str | None = "3000 FT MSL",
    parts: Sequence[str] = (),
    operation: str | None = None,
    sequence: int | None = None,
    notes: str = "",
) -> str:
    return f"""<aixm:geometryComponent><aixm:AirspaceGeometryComponent>
      {tag("operation", operation)}{tag("operationSequence", sequence)}
      <aixm:theAirspaceVolume><aixm:AirspaceVolume>{limit("upper", upper)}{limit("lower", lower)}
      {tag("horizontalProjection", shape or None)}{"".join(parts)}{notes}
      </aixm:AirspaceVolume></aixm:theAirspaceVolume></aixm:AirspaceGeometryComponent></aixm:geometryComponent>"""


def part(id: str, outline: bool = False, title: str = "") -> str:
    """A reference to another airspace, with its limits or only for its outline."""
    return f"""<aixm:contributorAirspace><aixm:AirspaceVolumeDependency>
      <aixm:dependency>{"HORZ_PROJECTION" if outline else "FULL_GEOMETRY"}</aixm:dependency>
      <aixm:theAirspace xlink:href="urn:uuid:{id}" xlink:title="{title}"/>
      </aixm:AirspaceVolumeDependency></aixm:contributorAirspace>"""


def layer(icao_class: str, lower: str | None = None, upper: str | None = None, notes: str = "") -> str:
    levels = ""
    if lower or upper:
        levels = f"""<aixm:associatedLevels><aixm:AirspaceLayer>{limit("upper", upper)}{limit("lower", lower)}{notes}
          </aixm:AirspaceLayer></aixm:associatedLevels>"""
    return f"""<aixm:class><aixm:AirspaceLayerClass><aixm:classification>{icao_class}</aixm:classification>{levels}
      </aixm:AirspaceLayerClass></aixm:class>"""


def note(text: str, about: str | None = None) -> str:
    return f"""<aixm:annotation><aixm:Note>{tag("propertyName", about)}<aixm:purpose>REMARK</aixm:purpose>
      <aixm:translatedNote><aixm:LinguisticNote><aixm:note>{text}</aixm:note></aixm:LinguisticNote></aixm:translatedNote>
      </aixm:Note></aixm:annotation>"""


def activation(*sheets: str, status: str | None = None, activity: str | None = None, notes: str = "") -> str:
    times = "".join(f"<aixm:timeInterval>{sheet}</aixm:timeInterval>" for sheet in sheets)
    return f"""<aixm:activation><aixm:AirspaceActivation>{times}{notes}{tag("activity", activity)}
      {tag("status", status)}</aixm:AirspaceActivation></aixm:activation>"""


def sheet(notes: str = "", **fields: str) -> str:
    return (
        f"<aixm:Timesheet>{''.join(tag(key, value) for key, value in fields.items())}{notes}</aixm:Timesheet>"
    )


# ---------------------------------------------------------------- shapes


def numbers(points: Sequence[Position]) -> str:
    return " ".join(f"{latitude} {longitude}" for longitude, latitude in points)


def curve(segment: str) -> str:
    """A member of a ring."""
    return f"""<gml:curveMember><gml:Curve><gml:segments>{segment}</gml:segments></gml:Curve></gml:curveMember>"""


def geodesics(*points: Position) -> str:
    return curve(f"<gml:GeodesicString><gml:posList>{numbers(points)}</gml:posList></gml:GeodesicString>")


def straight(*points: Position) -> str:
    return curve(
        f"<gml:LineStringSegment><gml:posList>{numbers(points)}</gml:posList></gml:LineStringSegment>"
    )


def arc(center: Position, radius: float, start: float, end: float, unit: str = "[nmi_i]") -> str:
    return curve(
        f"""<gml:ArcByCenterPoint numArc="1"><gml:pointProperty><gml:Point><gml:pos>{numbers([center])}</gml:pos>
        </gml:Point></gml:pointProperty><gml:radius uom="{unit}">{radius}</gml:radius>
        <gml:startAngle uom="deg">{start}</gml:startAngle><gml:endAngle uom="deg">{end}</gml:endAngle></gml:ArcByCenterPoint>"""
    )


def circle(center: Position, radius: float, unit: str = "[nmi_i]") -> str:
    return curve(
        f"""<gml:CircleByCenterPoint numArc="1"><gml:pos>{numbers([center])}</gml:pos>
        <gml:radius uom="{unit}">{radius}</gml:radius></gml:CircleByCenterPoint>"""
    )


def along(border: str) -> str:
    """A reference to a border."""
    return f'<gml:curveMember xlink:href="urn:uuid:{border}"/>'


def surface(*members: str, holes: Sequence[str] = (), system: str = "urn:ogc:def:crs:EPSG::4326") -> str:
    inside = "".join(
        f"<gml:interior><gml:Ring>{hole}</gml:Ring></gml:interior>" for hole in map("".join, holes)
    )
    return f"""<aixm:Surface srsName="{system}"><gml:patches><gml:PolygonPatch>
      <gml:exterior><gml:Ring>{"".join(members)}</gml:Ring></gml:exterior>{inside}
      </gml:PolygonPatch></gml:patches></aixm:Surface>"""


def corners(west: float, south: float, east: float, north: float) -> list[Position]:
    return [(west, south), (east, south), (east, north), (west, north), (west, south)]


def box(west: float, south: float, east: float, north: float) -> str:
    """Straight in longitude and latitude, so that its area in degrees is exact."""
    return surface(straight(*corners(west, south, east, north)))


def border(id: str, *points: Position) -> str:
    return feature("GeoBorder", id, tag("border", f"<aixm:Curve>{_segments(points)}</aixm:Curve>"))


def _segments(points: Sequence[Position]) -> str:
    return f"""<gml:segments><gml:LineStringSegment><gml:posList>{numbers(points)}</gml:posList>
      </gml:LineStringSegment></gml:segments>"""


# ---------------------------------------------------------------- navaids and points


def place(longitude: float, latitude: float) -> str:
    return tag(
        "location", f"<aixm:ElevatedPoint><gml:pos>{latitude} {longitude}</gml:pos></aixm:ElevatedPoint>"
    )


def equipment(id: str, first: bool = False) -> str:
    position = tag("providesNavigableLocation", "YES" if first else "NO")
    return f"""<aixm:navaidEquipment><aixm:NavaidComponent>{position}
      <aixm:theNavaidEquipment xlink:href="#uuid.{id}"/></aixm:NavaidComponent></aixm:navaidEquipment>"""


# ---------------------------------------------------------------- procedures


def link(name: str, id: str, title: str | None = None) -> str:
    beside = f' xlink:title="{title}"' if title else ""
    return f'<aixm:{name} xlink:href="urn:uuid:{id}"{beside}/>'


def fix(side: str, id: str, title: str | None = None, role: str | None = None, over: str = "NO") -> str:
    """``side``: "start" or "end". The id begins with "nav" for a navaid and with "thr" for the end of a runway."""
    choice = {"nav": "navaidSystem", "thr": "runwayPoint"}.get(id[:3], "fixDesignatedPoint")
    return f"""<aixm:{side}Point><aixm:TerminalSegmentPoint>{tag("flyOver", over)}{link(f"pointChoice_{choice}", id, title)}
      {tag("role", role)}</aixm:TerminalSegmentPoint></aixm:{side}Point>"""


def flown(*points: Position) -> str:
    """The line of a leg."""
    return trajectory(
        f"<gml:GeodesicString><gml:posList>{numbers(points)}</gml:posList></gml:GeodesicString>"
    )


def trajectory(segments: str) -> str:
    return tag("trajectory", f"<aixm:Curve><gml:segments>{segments}</gml:segments></aixm:Curve>")


def leg(id: str, type: str | None, *content: str, feature_name: str = "DepartureLeg", of: str = "p") -> str:
    owner = {"D": "departure", "A": "arrival"}.get(feature_name[0], "approach")
    return feature(feature_name, id, tag("legTypeARINC", type), "".join(content), link(owner, of))


def height(rule: str | None, lower: str | None = None, upper: str | None = None) -> str:
    """ "5000 FT MSL"."""
    parts = [tag("altitudeInterpretation", rule)]
    for side, text in (("upper", upper), ("lower", lower)):
        if text:
            value, unit, ref = text.split()
            parts.append(tag(f"{side}LimitAltitude", value, uom=unit) + tag(f"{side}LimitReference", ref))
    return "".join(parts)


def transition(*legs: str, type: str | None = None, name: str | None = None, runways="", text=None) -> str:
    listed = "".join(
        f"""<aixm:transitionLeg><aixm:ProcedureTransitionLeg>{tag("seqNumberARINC", number * 10)}
          {link("theSegmentLeg", id)}</aixm:ProcedureTransitionLeg></aixm:transitionLeg>"""
        for number, id in enumerate(legs, 1)
    )
    return f"""<aixm:flightTransition><aixm:ProcedureTransition>{tag("transitionId", name)}{tag("type", type)}
      {tag("instruction", text)}{area("departureRunwayTransition", runways)}{listed}
      </aixm:ProcedureTransition></aixm:flightTransition>"""


def area(name: str, runways: str) -> str:
    """ "05 23": a place to take off or land."""
    links = "".join(link("runway", f"rwy{runway}", runway) for runway in runways.split())
    return tag(name, f"<aixm:LandingTakeoffAreaCollection>{links}</aixm:LandingTakeoffAreaCollection>")


def departure(id: str, designator: str, *content: str, runways: str = "05", airport: str = "XXAA") -> str:
    place = link("airportHeliport", "airport", airport or None)
    return feature(
        "StandardInstrumentDeparture",
        id,
        place + tag("designator", designator) + area("takeoff", runways),
        *content,
    )


# ---------------------------------------------------------------- reading


def documents(folder: Path, *texts: str) -> list[Document]:
    found = []
    for number, text in enumerate(texts, 1):
        path = folder / f"part{number}.xml"
        path.write_text(text, encoding="utf-8")
        found.append(Document(path, path.name))
    return found


def read(folder: Path, *texts: str) -> tuple[Match, list]:
    """All records of the files with these texts."""
    reader = AixmReader()
    match = reader.detect(Probe(documents(folder, *texts), {}))
    assert match is not None
    return match, list(reader.read(match.documents, NoOptions()))


class Read:
    """The records of one file with these features, by name."""

    def __init__(self, folder: Path, *features: str):
        self.match, self.records = read(folder, message(*features))
        self.airspaces = {record.name: record for record in self.records if isinstance(record, Airspace)}
        self.procedures = {record.name: record for record in self.records if isinstance(record, Procedure)}
        self.points = {record.name: record for record in self.records if isinstance(record, Point)}
        self.issues = [record for record in self.records if isinstance(record, Issue)]

    def __getitem__(self, name: str) -> Airspace:
        return self.airspaces[name]

    def codes(self) -> list[str]:
        return [issue.code for issue in self.issues]


def levels(airspace: Airspace) -> list[tuple[str | None, str, str]]:
    """Class and limits of every volume, as the page shows them."""
    from visualizair.aero.heights import text

    return [(volume.icao_class, text(volume.lower), text(volume.upper)) for volume in airspace.volumes]
