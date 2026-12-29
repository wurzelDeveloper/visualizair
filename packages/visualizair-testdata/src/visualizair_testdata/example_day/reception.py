"""What receivers on the ground make of a flight: points at uneven times, holes, and now and then a wrong value."""

from __future__ import annotations

from collections import Counter
from math import atan2, cos, degrees, inf
from random import Random

from visualizair.model import FT, FT_MIN, KT

from .flights import DAY_S, Flight
from .places import RECEIVERS, REGION
from .plane import Point, north, to_earth
from .weather import pressure_altitude_ft

_CELL_M = 2500.0
#: Below this height above the ground the distance to the next receiver matters.
_LOW_M = 1500.0
#: Aircraft send values in these steps.
_ALTITUDE_FT, _RATE_FPM = 25, 64

COLUMNS = (
    "timestamp",
    "icao24",
    "callsign",
    "registration",
    "typecode",
    "category",
    "latitude",
    "longitude",
    "altitude",
    "geoaltitude",
    "groundspeed",
    "vertical_rate",
    "track",
    "on_ground",
    "squawk",
    "origin",
    "destination",
    "flight_start",
    "flight_end",
    "flight_rules",
    "operation",
)


class Receivers:
    """The network of receivers. ``rows`` collects what it hears, one list per column."""

    def __init__(self, seed: str):
        self.random = Random(f"{seed}/receivers")
        self.rows: dict[str, list] = {column: [] for column in COLUMNS}
        self.wrong: Counter[str] = Counter()
        self._lowest: dict[tuple[int, int], float] = {}

    def lowest(self, place: Point) -> float:
        """The height above the ground (m) from which an aircraft is received: behind the horizon it has to be higher."""
        cell = int(place[0] // _CELL_M), int(place[1] // _CELL_M)
        if cell not in self._lowest:
            x, y = (cell[0] + 0.5) * _CELL_M, (cell[1] + 0.5) * _CELL_M
            nearest = inf
            for (rx, ry), blind in RECEIVERS:
                distance = ((x - rx) ** 2 + (y - ry) ** 2) ** 0.5
                # The earth curves away; hills, houses and trees make it twice as bad.
                hidden = max(0.0, distance - 9000.0) ** 2 / 1.7e7 * 2.0
                nearest = min(nearest, blind + hidden)
            self._lowest[cell] = nearest
        return self._lowest[cell]

    def hear(self, flight: Flight, ground_m: float) -> None:
        """Add the points of a flight that are received on this day. ``ground_m`` is the elevation below it."""
        track, random = flight.track, self.random
        times, xs, ys, hs, vs, grounds = track.t, track.x, track.y, track.h, track.v, track.ground
        columns = [self.rows[name] for name in COLUMNS]
        before = len(columns[0])
        end = min(times[-1], DAY_S - 0.001)
        time = max(times[0], 0.0) + random.random()
        hole_from, hole_to = self._hole(times[0], times[-1])
        # Some transponders are old and do not send the height of the satellite navigation.
        satellite = random.random() > 0.14
        error = random.gauss(0, 9.0)
        private = flight.rules == "VFR"
        wander = random.uniform(0, 100)
        i, last = 0, len(times) - 1
        noise, uniform = random.gauss, random.random
        west, south, east, north_border = REGION.west, REGION.south, REGION.east, REGION.north
        address, callsign = flight.aircraft.address, flight.callsign
        heard = 0
        course = None
        while time < end:
            while i < last - 1 and times[i + 1] < time:
                i += 1
            span = times[i + 1] - times[i]
            share = (time - times[i]) / span if span > 0 else 0.0
            share = min(max(share, 0.0), 1.0)
            x0, y0 = xs[i], ys[i]
            dx, dy = xs[i + 1] - x0, ys[i + 1] - y0
            height = hs[i] + (hs[i + 1] - hs[i]) * share
            speed = vs[i] + (vs[i + 1] - vs[i]) * share
            grounded = grounds[i + 1]
            above = height - ground_m
            now = time
            # High and straight ahead little changes, so there are fewer points; near the ground there are many.
            if grounded:
                time += 4.0 + 5.0 * uniform() if speed > 1.5 else 14.0 + 12.0 * uniform()
            elif above < 900:
                time += 1.6 + 2.6 * uniform()
            elif above < 3300:
                time += 2.2 + 4.0 * uniform()
            else:
                time += 5.0 + 8.0 * uniform()
            if hole_from < now < hole_to:
                continue
            x, y = x0 + dx * share, y0 + dy * share
            if above < _LOW_M and above < self.lowest((x, y)):
                continue
            latitude, longitude = to_earth(x + noise(error, 4.0), y + noise(-error, 4.0))
            beyond = max(
                (west - longitude) * 68,
                (longitude - east) * 68,
                (south - latitude) * 111,
                (latitude - north_border) * 111,
            )
            if beyond > 0:
                # In kilometres. The import cuts at the border, and needs few points of what is behind it.
                time = now + min(max(3.0, beyond * 3.5), 60.0)
            if abs(dx) + abs(dy) > 0.5:
                course = _course(dx, dy, x, y)
            if private and not grounded:
                height += 9.0 * _wave(now / 47.0 + wander) + 6.0 * _wave(now / 19.0 + wander)
            altitude = geometric = rate = None
            if not grounded:
                altitude = round(pressure_altitude_ft(height) / _ALTITUDE_FT) * _ALTITUDE_FT
                if satellite:
                    geometric = round(height / FT / _ALTITUDE_FT) * _ALTITUDE_FT
                rate = round((hs[i + 1] - hs[i]) / max(span, 0.5) / FT_MIN / _RATE_FPM) * _RATE_FPM
            for column, value in zip(
                columns,
                (
                    round(now * 1000) * 1000,
                    address,
                    callsign,
                    flight.aircraft.registration,
                    flight.aircraft.model.code,
                    flight.aircraft.model.category,
                    round(latitude, 5),
                    round(longitude, 5),
                    altitude,
                    geometric,
                    round(speed / KT, 1),
                    rate,
                    course,
                    grounded,
                    flight.squawk,
                    flight.origin,
                    flight.destination,
                    0,
                    0,
                    flight.rules,
                    flight.operation,
                ),
                strict=True,
            ):
                column.append(value)
            heard += 1
        if not heard:
            return
        first, final = columns[0][before], columns[0][-1]
        starts, ends = self.rows["flight_start"], self.rows["flight_end"]
        for row in range(before, before + heard):
            starts[row], ends[row] = first, final
        if heard > 60 and random.random() < 0.035:
            self._spoil(before, heard)

    def _hole(self, start: float, end: float) -> tuple[float, float]:
        """Some flights are not received for a few minutes, without a reason that anybody knows."""
        random = self.random
        if end - start < 900 or random.random() > 0.06:
            return -1.0, -1.0
        begin = random.uniform(start + 300, end - 300)
        return begin, begin + random.uniform(130, 400)

    def _spoil(self, before: int, count: int) -> None:
        """One to three values that were decoded wrongly."""
        random = self.random
        row = before + random.randrange(10, count - 10)
        if self.rows["on_ground"][row]:
            return
        if random.random() < 0.6:
            for wrong in range(row, row + random.choice((1, 1, 2, 3))):
                if self.rows["on_ground"][wrong]:
                    return
                self.rows["latitude"][wrong] += random.choice((-1, 1)) * random.uniform(0.4, 1.2)
                self.rows["longitude"][wrong] += random.choice((-1, 1)) * random.uniform(0.4, 1.8)
                self.wrong["position"] += 1
        elif self.rows["altitude"][row] is not None:
            self.rows["altitude"][row] = random.choice((-975, 47_350, 51_200, 60_875))
            self.wrong["altitude"] += 1


def _wave(x: float) -> float:
    """A slow swing between -1 and 1."""
    return cos(6.2832 * x)


def _course(dx: float, dy: float, x: float, y: float) -> float:
    return round((degrees(atan2(dx, dy)) + north(x, y)) % 360, 1)
