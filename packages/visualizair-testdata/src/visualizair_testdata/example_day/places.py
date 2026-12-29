"""The region, its real airports and runways, and the places outside from which flights come.

Airports and runways are those of the engine (OurAirports, public domain). Everything else here is rough on purpose: the
points in the sky, the taxiways and the receivers are invented.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import duckdb
from visualizair import Area, airports

from .plane import Point, to_plane
from .way import ahead, between

#: Northern Germany.
REGION = Area(west=8.0, south=50.75, east=14.5, north=54.75)
#: Flights are drawn this far beyond it, so that they cross its border like real ones.
MARGIN_M = 25_000.0


@dataclass(frozen=True)
class Runway:
    """One direction of a runway."""

    name: str
    start: Point  # where a take-off begins
    threshold: Point  # over which a landing comes in
    direction: Point
    length: float  # from the start to the far end
    landing_length: float

    def at(self, forward: float, left: float = 0.0) -> Point:
        """So far beyond the threshold, and so far to the left."""
        return ahead(self.threshold, self.direction, forward, left)

    def seen_from(self, place: Point) -> Point:
        """How far a place lies beyond the threshold and to the left."""
        dx, dy = place[0] - self.threshold[0], place[1] - self.threshold[1]
        ux, uy = self.direction
        return dx * ux + dy * uy, dy * ux - dx * uy


@dataclass(frozen=True)
class Airport:
    code: str
    place: Point
    elevation: float
    kind: str
    runways: dict[str, Runway] = field(default_factory=dict)
    aprons: tuple[Point, ...] = ()


#: Where aircraft park (latitude, longitude). The last one of Leipzig is that of the cargo airlines.
_APRONS = {
    "EDDB": [(52.3608, 13.5120)],
    "EDDH": [(53.6328, 10.0036)],
    "EDDV": [(52.4600, 9.6890)],
    "EDDP": [(51.4235, 12.2230), (51.4088, 12.2440)],
    "EDDW": [(53.0508, 8.7900)],
    "EDDC": [(51.1268, 13.7630)],
    "EDLP": [(51.6112, 8.6192)],
}

#: Other airports of the world (latitude, longitude, how much traffic goes there).
CITIES = {
    "EDDM": (48.35, 11.79, 30),
    "EDDF": (50.03, 8.57, 28),
    "EDDS": (48.69, 9.22, 10),
    "EDDK": (50.87, 7.14, 9),
    "EDDL": (51.28, 6.76, 10),
    "EDDN": (49.50, 11.08, 3),
    "LSZH": (47.46, 8.55, 16),
    "LSGG": (46.24, 6.11, 5),
    "LOWW": (48.11, 16.57, 16),
    "LOWS": (47.79, 13.00, 2),
    "EHAM": (52.31, 4.76, 18),
    "EBBR": (50.90, 4.48, 8),
    "LFPG": (49.01, 2.55, 15),
    "LFLL": (45.73, 5.08, 3),
    "LFMN": (43.66, 7.22, 6),
    "EGLL": (51.47, -0.45, 14),
    "EGSS": (51.89, 0.24, 9),
    "EGCC": (53.35, -2.27, 6),
    "EGPH": (55.95, -3.37, 3),
    "EIDW": (53.42, -6.27, 6),
    "LEMD": (40.47, -3.56, 9),
    "LEBL": (41.30, 2.08, 11),
    "LEPA": (39.55, 2.74, 20),
    "LEMG": (36.67, -4.50, 6),
    "GCLP": (27.93, -15.39, 5),
    "GCFV": (28.45, -13.86, 4),
    "LPPT": (38.77, -9.13, 6),
    "LPFR": (37.01, -7.97, 4),
    "LIRF": (41.80, 12.25, 8),
    "LIMC": (45.63, 8.73, 9),
    "LIPZ": (45.51, 12.35, 5),
    "LICC": (37.47, 15.07, 4),
    "LGAV": (37.94, 23.94, 7),
    "LGIR": (35.34, 25.18, 7),
    "LGKO": (36.79, 27.09, 4),
    "LTFM": (41.26, 28.74, 14),
    "LTAI": (36.90, 30.80, 13),
    "LTBJ": (38.29, 27.16, 4),
    "LROP": (44.57, 26.09, 4),
    "LBBG": (42.57, 27.52, 4),
    "LHBP": (47.44, 19.26, 7),
    "LKPR": (50.10, 14.26, 5),
    "LDSP": (43.54, 16.30, 5),
    "EPWA": (52.17, 20.97, 8),
    "EPKK": (50.08, 19.78, 4),
    "EPGD": (54.38, 18.47, 3),
    "EYVI": (54.63, 25.29, 3),
    "EVRA": (56.92, 23.97, 5),
    "EETN": (59.41, 24.83, 3),
    "EFHK": (60.32, 24.96, 9),
    "ESSA": (59.65, 17.92, 12),
    "ESGG": (57.66, 12.28, 4),
    "EKCH": (55.62, 12.65, 15),
    "EKBI": (55.74, 9.15, 4),
    "ENGM": (60.19, 11.10, 9),
    "ENBR": (60.29, 5.22, 3),
    "HEGN": (27.18, 33.80, 4),
    "LLBG": (32.01, 34.89, 4),
    "OMDB": (25.25, 55.36, 5),
    "OTHH": (25.27, 51.61, 4),
    "VIDP": (28.57, 77.10, 3),
    "ZSPD": (31.14, 121.81, 2),
    "RKSI": (37.46, 126.44, 2),
    "WSSS": (1.36, 103.99, 2),
    "KJFK": (40.64, -73.78, 5),
    "KEWR": (40.69, -74.17, 3),
    "KORD": (41.97, -87.91, 3),
    "KATL": (33.64, -84.43, 2),
    "CYYZ": (43.68, -79.62, 2),
}

#: Invented points in the sky where routes cross.
FIXES = [
    to_plane(*place)
    for place in (
        (54.35, 9.25),
        (54.45, 11.35),
        (54.20, 13.30),
        (53.55, 8.35),
        (53.75, 12.35),
        (53.15, 11.15),
        (53.05, 13.95),
        (52.70, 8.90),
        (52.55, 10.35),
        (52.60, 12.45),
        (52.00, 9.25),
        (51.95, 11.20),
        (51.85, 13.95),
        (51.45, 8.55),
        (51.35, 10.30),
        (51.30, 12.95),
        (50.95, 9.35),
        (50.95, 11.65),
        (50.90, 13.60),
    )
]

#: Receivers on the ground, with the height above the ground (m) from which they receive aircraft right above.
#: Airports and flying clubs have good ones; some small airfields are left without one, as in reality.
RECEIVERS = [
    (to_plane(*place), blind)
    for *place, blind in (
        (53.63, 10.00, 0.0),
        (52.36, 13.50, 0.0),
        (52.46, 9.69, 0.0),
        (51.42, 12.23, 0.0),
        (53.05, 8.79, 0.0),
        (51.13, 13.76, 0.0),
        (51.61, 8.62, 0.0),
        (54.36, 10.14, 0.0),
        (53.80, 10.71, 0.0),
        (52.18, 9.95, 0.0),
        (52.32, 10.55, 0.0),
        (52.07, 11.62, 0.0),
        (52.20, 13.15, 0.0),
        (52.58, 13.91, 0.0),
        (51.92, 8.66, 0.0),
        (53.83, 13.67, 0.0),
        (54.22, 9.60, 0.0),
        (54.34, 12.71, 0.0),
        (52.79, 12.76, 0.0),
        (53.31, 12.75, 0.0),
        (52.67, 10.09, 0.0),
        (52.92, 12.43, 0.0),
        (53.88, 14.15, 0.0),
        (51.25, 11.69, 0.0),
        (51.58, 12.49, 0.0),
        (54.10, 12.10, 40.0),
        (53.57, 13.27, 60.0),
        (52.95, 12.40, 60.0),
        (53.25, 10.40, 60.0),
        (54.50, 9.10, 60.0),
        (51.53, 9.93, 90.0),
        (50.98, 11.03, 60.0),
        (51.00, 9.60, 120.0),
        (51.75, 14.30, 60.0),
        (52.65, 11.85, 50.0),
        (52.70, 8.20, 60.0),
        (51.40, 10.90, 90.0),
        (54.40, 13.40, 60.0),
    )
]


def load_airports() -> dict[str, Airport]:
    """All airports of the region that have a use here, with their runways."""
    area = REGION
    with duckdb.connect() as con:
        for view in airports.views():
            con.execute(view)
        rows = con.execute(
            """SELECT airport, latitude, longitude, coalesce(elevation_m, 0), kind FROM airports
               WHERE latitude BETWEEN $south AND $north AND longitude BETWEEN $west AND $east
                   AND kind IN ('large', 'medium', 'small', 'heliport') ORDER BY airport""",
            area.model_dump(),
        ).fetchall()
        directions = con.execute(
            """SELECT r.airport, r.runway, r.latitude, r.longitude, r.end_latitude, r.end_longitude,
                   o.end_latitude, o.end_longitude
               FROM runways r JOIN runways o ON o.airport = r.airport AND o.runway = r.opposite
               ORDER BY r.airport, r.runway"""
        ).fetchall()
    runways: dict[str, dict[str, Runway]] = {}
    for code, name, *numbers in directions:
        threshold, end, start = (to_plane(*numbers[i : i + 2]) for i in (0, 2, 4))
        direction, length = between(start, end)
        landing_length = between(threshold, end)[1]
        runways.setdefault(code, {})[name] = Runway(name, start, threshold, direction, length, landing_length)
    return {
        code: Airport(
            code,
            to_plane(latitude, longitude),
            elevation,
            kind,
            runways.get(code, {}),
            tuple(to_plane(*place) for place in _APRONS.get(code, ())),
        )
        for code, latitude, longitude, elevation, kind in rows
    }
