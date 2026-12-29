"""The traffic that flies by sight: circuits, round trips, gliders, helicopters, a survey and parachutists."""

from __future__ import annotations

from collections.abc import Iterator
from math import cos, hypot, pi, sin
from random import Random

from visualizair.model import FT, KT

from .aircraft import Aircraft, Model, Registry
from .airliners import OPERATIONS, Tower, is_inside
from .flights import Event, Flight
from .places import Airport, Runway
from .plane import Point, to_plane
from .way import Track, Way, ahead, between, fly
from .weather import wind

HOUR = 3600.0
#: Airfields with the direction in use on this day.
FIELDS = {
    "EDAZ": "25", "EDAY": "23", "EDAV": "28", "EDVM": "25", "EDBM": "27", "EDOV": "26", "EDBK": "32", "EDBH": "27",
    "EDXJ": "21", "EDBC": "25", "EDCO": "29", "EDBT": "25", "EDLO": "22", "EDBF": "28", "EDAX": "25",
    "EDCA": "27", "EDHL": "25", "EDHK": "26", "EDVE": "26", "EDCG": "27", "EDCM": "21", "EDFQ": "29", "EDXR": "20",
}  # fmt: skip
#: Those with a flying school.
SCHOOLS = ("EDAZ", "EDAY", "EDVM", "EDBM", "EDHL", "EDHK", "EDVE", "EDXJ", "EDBC", "EDLO")
GLIDING = {"EDLO": "22G", "EDBL": "27", "EDAW": "27L", "DE-0118": "26L"}
PARACHUTES = {"EDBF": "28", "EDBH": "27"}
#: Stations of rescue helicopters, and hospitals.
RESCUE = {
    "DE-0911": ("DE-0496", "DE-0495", "DE-0434"),
    "DE-0601": ("DE-0602", "DE-0508", "DE-0736"),
    "DE-0459": ("DE-0461", "DE-0464", "DE-0423"),
    "DE-0606": ("DE-0753", "DE-0764", "DE-0774"),
    "DE-0604": ("DE-0496", "DE-0601", "DE-0709"),
    "DE-0014": ("DE-0420", "DE-0421", "DE-0434"),
}
_SCHOOL_FLEET = ("C172", "C172", "P28A", "DA40", "AQUI")
_FLEET = (*_SCHOOL_FLEET, "DR40", "SR22", "P68", "C172")
_CIRCUIT_M = 270.0
#: So far private flights stay away from the large airports.
_AWAY_M = 21_000.0
_TOUCHDOWN_M = 170.0


class PrivateFlights:
    def __init__(self, airports: dict[str, Airport], registry: Registry, seed: str):
        self.airports = airports
        self.registry = registry
        self.random = Random(f"{seed}/private")
        self.tower = Tower()
        self._busy = [airports[code].place for code in OPERATIONS]

    def flights(self) -> Iterator[Flight]:
        for plan in (
            self._training,
            self._trips,
            self._gliders,
            self._rescue,
            self._survey,
            self._parachutists,
        ):
            yield from plan()

    # --- Aeroplanes ---------------------------------------------------------------------------------------------

    def _training(self) -> Iterator[Flight]:
        random = self.random
        for _ in range(26):
            code = random.choice(SCHOOLS)
            airport, runway = self._field(code)
            aircraft = self.registry.aircraft(random.choice(_SCHOOL_FLEET))
            way = Way()
            self._start(way, airport, runway, aircraft.model)
            rounds = random.randint(2, 6)
            for number in range(1, rounds + 1):
                self._circuit(way, airport, runway, aircraft.model, f"landing {number}", number == rounds)
            time = random.triangular(6.5, 17.5, 12) * HOUR
            yield self._fly(aircraft, way, time, airport, runway, airport, runway, "training", rounds)

    def _trips(self) -> Iterator[Flight]:
        random = self.random
        for number in range(88):
            start = random.choice(list(FIELDS))
            aircraft = self.registry.aircraft(random.choice(_FLEET))
            time = random.triangular(6.2, 17.3, 12.5) * HOUR
            if number % 5 < 3:
                yield self._trip(aircraft, start, start, time)
                continue
            goal = self._goal(start)
            there = self._trip(aircraft, start, goal, time)
            yield there
            leave = there.end + random.uniform(0.6, 3.0) * HOUR
            if leave < 17.8 * HOUR:
                yield self._trip(aircraft, goal, start, leave)

    def _goal(self, start: str) -> str:
        place = self.airports[start].place
        near = [
            code
            for code in FIELDS
            if 70_000 < between(place, self.airports[code].place)[1] < 230_000
            and self._is_clear(place, self.airports[code].place)
        ]
        return self.random.choice(near or [start])

    def _trip(self, aircraft: Aircraft, start: str, goal: str, time: float) -> Flight:
        """From one airfield to another, or to a few places worth seeing and back."""
        random, model = self.random, aircraft.model
        origin, way_out = self._field(start)
        target, way_in = self._field(goal)
        top = random.uniform(1700, model.levels[1] * 90) * FT
        way = Way()
        self._start(way, origin, way_out, model)
        way.to(
            way_out.at(way_out.landing_length + random.uniform(700, 1300)),
            radius=500,
            top=top,
            cap=_kt(model.low_kt * 0.8),
        )
        turns = self._sights(origin.place, model) if start == goal else []
        side = random.choice((-1.0, 1.0)) if start != goal else 1.0
        length = way_in.landing_length
        circuit = target.elevation + _CIRCUIT_M
        join = way_in.at(length + 2500.0, side * 4200.0)
        cap = _kt(model.low_kt * random.uniform(0.92, 1.0))
        for corner in (*turns, join):
            for place in self._by_eye(way.end, corner):
                way.to(place, radius=1100.0, top=top + random.uniform(-25, 25), cap=cap, step=900.0)
        way.corners[-1].top = min(top, circuit + 160.0)
        self._land(way, target, way_in, model, "landing 1", side)
        return self._fly(aircraft, way, time, origin, way_out, target, way_in, "private", 1)

    def _sights(self, home: Point, model: Model) -> list[Point]:
        """Two or three places around home, away from the large airports."""
        random = self.random
        reach = 22_000 + 230.0 * model.cruise_kt * random.random()
        angle, turn = random.uniform(0, 2 * pi), random.choice((-1, 1))
        found: list[Point] = []
        last = home
        for _ in range(40):
            place = ahead(home, (cos(angle), sin(angle)), reach * random.uniform(0.7, 1.2))
            if is_inside(place) and self._is_clear(last, place):
                found.append(place)
                last = place
            angle += turn * random.uniform(0.9, 1.6)
            if len(found) == 3 or len(found) == 2 and random.random() < 0.4:
                break
        return found

    def _is_clear(self, start: Point, end: Point) -> bool:
        """The way does not lead past a large airport, unless it begins near one."""
        direction, length = between(start, end)
        for place in self._busy:
            dx, dy = place[0] - start[0], place[1] - start[1]
            along = min(max(dx * direction[0] + dy * direction[1], 0.0), length)
            nearest = hypot(dx - along * direction[0], dy - along * direction[1])
            if nearest < min(_AWAY_M, hypot(dx, dy) * 0.95):
                return False
        return True

    def _by_eye(self, start: Point, end: Point) -> list[Point]:
        """Nobody steers exactly straight by hand: points a little beside the line."""
        random = self.random
        direction, length = between(start, end)
        count = int(length // random.uniform(6500, 10_500))
        return [
            ahead(start, direction, length * i / (count + 1), random.gauss(0, 380))
            for i in range(1, count + 1)
        ] + [end]

    # --- At the airfield ----------------------------------------------------------------------------------------

    def _field(self, code: str) -> tuple[Airport, Runway]:
        airport = self.airports[code]
        return airport, airport.runways[FIELDS[code]]

    def _start(self, way: Way, airport: Airport, runway: Runway, model: Model) -> None:
        random = self.random
        beginning = runway.seen_from(runway.start)[0]
        ground = dict(top=airport.elevation, ground=True, step=60.0)
        beside = runway.at(beginning + random.uniform(150, 350), -random.uniform(110, 170))
        way.to(beside, cap=5.0, wait=random.uniform(30, 150), **ground)
        way.to(runway.at(beginning + 25.0, -60.0), cap=5.0, wait=random.uniform(20, 120), **ground)
        way.to(runway.at(beginning + 40.0), cap=5.0, wait=4.0, mark="roll", **ground)
        speed = _kt(model.rotate_kt)
        roll = speed * speed / (2 * model.takeoff_ms2) * random.uniform(1.05, 1.25)
        way.to(runway.at(beginning + 40.0 + roll), cap=speed, mark="lift-off", **ground)

    def _circuit(
        self, way: Way, airport: Airport, runway: Runway, model: Model, mark: str, last: bool
    ) -> None:
        """Once around, with left turns, to a landing or a touch-and-go."""
        random = self.random
        forward = runway.seen_from(way.end)[0]
        top = airport.elevation + _CIRCUIT_M + random.uniform(-15, 20)
        out = max(forward + 1500.0, runway.landing_length + 250.0) + random.uniform(-150, 250)
        beside = random.gauss(1550, 120)
        climb = _kt(model.low_kt * 0.76)
        way.to(runway.at(out), radius=330.0, top=top, cap=climb, step=250.0)
        way.to(runway.at(out + 60.0, beside), radius=330.0, top=top, cap=climb, step=250.0)
        self._final(way, airport, runway, model, mark, beside, top)
        if last:
            self._leave(way, airport, runway, model)
        else:
            speed = _kt(model.approach_kt * 0.86)
            ground = dict(top=airport.elevation, ground=True, step=60.0)
            way.to(runway.at(_TOUCHDOWN_M + random.uniform(210, 330)), cap=speed, **ground)

    def _land(self, way: Way, airport: Airport, runway: Runway, model: Model, mark: str, side: float) -> None:
        """Join the downwind leg from outside and land."""
        top = airport.elevation + _CIRCUIT_M
        beside = side * self.random.gauss(1650, 130)
        way.to(
            runway.at(runway.landing_length * 0.6, beside), radius=600.0, top=top, cap=_kt(model.low_kt * 0.9)
        )
        self._final(way, airport, runway, model, mark, beside, top)
        self._leave(way, airport, runway, model)

    def _final(
        self, way: Way, airport: Airport, runway: Runway, model: Model, mark: str, beside: float, top: float
    ) -> None:
        random = self.random
        turn = -random.uniform(1300, 2100)
        way.to(runway.at(turn, beside), radius=330.0, top=top, cap=_kt(model.low_kt * 0.88), step=300.0)
        way.to(runway.at(turn - 40.0), radius=330.0, top=top, cap=_kt(model.approach_kt * 1.2), step=250.0)
        approach = _kt(model.approach_kt)
        way.to(runway.at(0.0), top=top, cap=approach, step=200.0, mark=mark)
        way.to(runway.at(_TOUCHDOWN_M), top=airport.elevation, cap=approach * 0.93, step=90.0)

    def _leave(self, way: Way, airport: Airport, runway: Runway, model: Model) -> None:
        random = self.random
        speed = _kt(model.approach_kt * 0.8)
        needed = _TOUCHDOWN_M + speed * speed / (2 * model.landing_ms2)
        end = min(needed + random.uniform(40, 220), runway.landing_length - 30.0)
        ground = dict(top=airport.elevation, ground=True, step=60.0)
        way.to(runway.at(end), cap=speed, radius=20.0, **ground)
        way.to(runway.at(end + 20.0, -130.0), cap=5.0, radius=20.0, **ground)
        way.to(
            runway.at(end - random.uniform(60, 200), -150.0), cap=5.0, wait=random.uniform(20, 80), **ground
        )

    def _fly(
        self,
        aircraft: Aircraft,
        way: Way,
        time: float,
        origin: Airport,
        way_out: Runway,
        target: Airport,
        way_in: Runway,
        operation: str,
        landings: int,
    ) -> Flight:
        track = fly(way, aircraft.model, vigor=self.random.uniform(1.05, 1.35))
        roll = self.tower.free(origin.code, "take-off", time + track.time("roll"), False)
        self.tower.book(origin.code, "take-off", roll, False)
        track.shift(roll - track.time("roll"))
        events = [Event("take-off", origin.code, way_out.name, track.time("lift-off"))]
        for number in range(1, landings + 1):
            kind = "landing" if number == landings else "touch-and-go"
            events.append(Event(kind, target.code, way_in.name, track.time(f"landing {number}")))
        return self._flight(aircraft, track, operation, origin.code, target.code, events)

    def _flight(
        self,
        aircraft: Aircraft,
        track: Track,
        operation: str,
        origin: str | None,
        destination: str | None,
        events: list[Event],
        squawk: str | None = "7000",
        callsign: str = "",
    ) -> Flight:
        name = callsign or self.registry.callsign(aircraft)
        return Flight(aircraft, name, track, operation, "VFR", squawk, origin, destination, events)

    # --- Gliders ------------------------------------------------------------------------------------------------

    def _gliders(self) -> Iterator[Flight]:
        random = self.random
        for code, name in GLIDING.items():
            airport = self.airports[code]
            for number in range(random.randint(3, 5)):
                aircraft = self.registry.aircraft(random.choice(("AS21", "DG1T")))
                time = (random.uniform(8.6, 10.5) + 0.13 * number) * HOUR
                flight = _soar(airport, airport.runways[name], time, random)
                yield self._flight(
                    aircraft,
                    flight[0],
                    "glider",
                    code,
                    code,
                    flight[1],
                    None,
                    aircraft.registration.replace("-", ""),
                )

    # --- Helicopters --------------------------------------------------------------------------------------------

    def _rescue(self) -> Iterator[Flight]:
        """To an accident, on to a hospital, and home again."""
        random = self.random
        for number, (station, hospitals) in enumerate(RESCUE.items(), 1):
            aircraft = self.registry.aircraft(random.choice(("EC35", "EC45")))
            time = random.uniform(4.8, 7.0) * HOUR
            while time < 18.5 * HOUR:
                home, hospital = self.airports[station], self.airports[random.choice(hospitals)]
                angle = random.uniform(0, 2 * pi)
                accident = ahead(home.place, (cos(angle), sin(angle)), random.uniform(9000, 42_000))
                if not is_inside(accident) or not self._is_clear(home.place, accident):
                    time += 300
                    continue
                height = (home.elevation + hospital.elevation) / 2
                stops = [
                    (home.place, home.elevation, station),
                    (accident, height, None),
                    (hospital.place, hospital.elevation, hospital.code),
                    (home.place, home.elevation, station),
                ]
                for (start, low, origin), (end, high, goal) in zip(stops, stops[1:], strict=False):
                    way = Way()
                    self._hop(way, start, low, end, high, aircraft.model)
                    track = fly(way, aircraft.model).shift(time)
                    events = [
                        Event(kind, place, "", moment)
                        for kind, place, moment in (
                            ("take-off", origin, track.t[1]),
                            ("landing", goal, track.t[-2]),
                        )
                        if place
                    ]
                    yield self._flight(
                        aircraft, track, "rescue", origin, goal, events, "0020", f"HELP{number}"
                    )
                    time = track.t[-1] + random.uniform(14, 30) * 60
                time += random.uniform(0.6, 3.2) * HOUR

    def _hop(self, way: Way, start: Point, low: float, end: Point, high: float, model: Model) -> None:
        random = self.random
        top = max(low, high) + random.uniform(800, 1400) * FT
        direction, length = between(start, end)
        way.to(start, top=low, cap=1.0, wait=random.uniform(30, 90))
        way.to(ahead(start, direction, 60.0), top=low + 12.0, cap=8.0, step=20.0)
        way.to(ahead(start, direction, 700.0), radius=400.0, top=top, cap=_kt(70), step=150.0)
        near = ahead(end, direction, -1600.0, random.uniform(-500, 500))
        for place in self._by_eye(way.end, near):
            way.to(
                place, radius=900.0, top=top, cap=_kt(model.cruise_kt * random.uniform(0.9, 1.0)), step=700.0
            )
        way.to(ahead(end, direction, -300.0), radius=200.0, top=high + 45.0, cap=_kt(45), step=150.0)
        way.to(ahead(end, direction, -40.0), top=high + 12.0, cap=9.0, step=40.0)
        way.to(end, top=high, cap=2.0, step=15.0, wait=random.uniform(40, 80))

    # --- Work ---------------------------------------------------------------------------------------------------

    def _survey(self) -> Iterator[Flight]:
        """Photographs of a landscape: line beside line."""
        airport, runway = self._field("EDVE")
        aircraft = self.registry.aircraft("P68")
        way = Way()
        self._start(way, airport, runway, aircraft.model)
        way.to(runway.at(runway.landing_length + 1500.0), radius=800, top=2300.0, cap=_kt(110))
        corner, lines = to_plane(52.62, 10.95), 11
        for line in range(lines):
            ends = [(corner[0] + x, corner[1] + 2100.0 * line) for x in (0.0, 38_000.0)]
            for place in ends if line % 2 == 0 else reversed(ends):
                way.to(place, radius=1040.0, top=2300.0, cap=_kt(128), step=2500.0)
        way.to(runway.at(9000.0, 6000.0), radius=1500.0, top=1000.0, cap=_kt(135), step=1500.0)
        self._land(way, airport, runway, aircraft.model, "landing 1", 1.0)
        yield self._fly(aircraft, way, 8.4 * HOUR, airport, runway, airport, runway, "survey", 1)

    def _parachutists(self) -> Iterator[Flight]:
        """Up to 13,000 feet in wide turns, down again quickly, and that all day."""
        random = self.random
        for code, name in PARACHUTES.items():
            airport = self.airports[code]
            runway = airport.runways[name]
            aircraft = self.registry.aircraft("C208")
            time = random.uniform(8.0, 9.5) * HOUR
            for _ in range(random.randint(5, 7)):
                way = Way()
                self._start(way, airport, runway, aircraft.model)
                top = airport.elevation + 13_000 * FT
                # Up in wide turns, against the wind over the field, and down in narrow ones.
                angle, wide = random.uniform(-0.6, 0.6), random.uniform(3300, 4800)
                middle = random.uniform(-2500, 1500), random.uniform(2500, 5500)
                for _ in range(random.randint(8, 10)):
                    reach = wide * random.uniform(0.85, 1.15)
                    place = runway.at(middle[0] + reach * cos(angle), middle[1] + reach * sin(angle))
                    way.to(place, radius=1400.0, top=top, cap=_kt(92), step=700.0)
                    angle += random.uniform(0.95, 1.25)
                way.to(
                    runway.at(-3500.0, random.uniform(-400, 400)),
                    radius=1200.0,
                    top=top,
                    cap=_kt(95),
                    step=700.0,
                )
                way.to(runway.at(1800.0, 0.0), radius=900.0, top=top, cap=_kt(85), step=500.0)
                angle, wide = random.uniform(0, 1), random.uniform(2100, 2900)
                for _ in range(random.randint(7, 9)):
                    place = runway.at(wide * cos(angle), 4300 + wide * sin(angle))
                    way.to(place, radius=1200.0, top=top, cap=_kt(135), step=500.0)
                    angle += random.uniform(0.95, 1.15)
                self._land(way, airport, runway, aircraft.model, "landing 1", 1.0)
                flight = self._fly(aircraft, way, time, airport, runway, airport, runway, "parachuting", 1)
                yield flight
                time = flight.end + random.uniform(13, 45) * 60


def _kt(knots: float) -> float:
    return knots * KT


def _soar(airport: Airport, runway: Runway, time: float, random: Random) -> tuple[Track, list[Event]]:
    """A glider: up on a winch, from one thermal to the next around a triangle, and home."""
    track = Track()
    ground = airport.elevation
    x, y = runway.start
    height = ground

    def go(place: Point, to_height: float, speed: float, step_s: float = 6.0) -> None:
        """In a straight line; ``speed`` is that through the air."""
        nonlocal x, y, height, time
        direction, length = between((x, y), place)
        u, v = wind(height)
        over_ground = max(6.0, speed + u * direction[0] + v * direction[1])
        steps = max(1, int(length / over_ground / step_s))
        start, low = (x, y), height
        for step in range(1, steps + 1):
            time += length / over_ground / steps
            x, y = ahead(start, direction, length * step / steps)
            height = low + (to_height - low) * step / steps
            add(over_ground)

    def add(speed: float, on_ground: bool = False) -> None:
        track.t.append(time)
        track.x.append(x)
        track.y.append(y)
        track.h.append(height)
        track.v.append(speed)
        track.ground.append(on_ground)

    def circle(top: float) -> None:
        """Up in a thermal, which the wind carries along."""
        nonlocal x, y, height, time
        radius, climb, speed = random.uniform(95, 145), random.uniform(1.3, 3.3), 25.5
        turn = random.choice((-1.0, 1.0))
        angle = random.uniform(0, 2 * pi)
        middle_x, middle_y = x - radius * cos(angle), y - radius * sin(angle)
        while height < top:
            time += 3.2
            angle += turn * speed * 3.2 / radius
            u, v = wind(height)
            middle_x, middle_y = middle_x + u * 3.2, middle_y + v * 3.2
            x, y = middle_x + radius * cos(angle), middle_y + radius * sin(angle)
            height += climb * 3.2 * random.uniform(0.5, 1.4)
            add(hypot(u - turn * speed * sin(angle), v + turn * speed * cos(angle)))

    add(0.0, True)
    time += 30.0
    add(0.0, True)
    take_off = time
    go(ahead(runway.start, runway.direction, 760.0), ground + random.uniform(330, 430), 31.0, 4.0)
    home = airport.place
    angle, size = random.uniform(0, 2 * pi), random.uniform(16_000, 34_000)
    goals = [ahead(home, (cos(angle + a), sin(angle + a)), size) for a in (0.0, random.choice((-1.2, 1.2)))]
    base = ground + random.uniform(1250, 1650)
    for goal in (*goals, home):
        while True:
            direction, distance = between((x, y), goal)
            above = height - ground
            if goal is home and above - 260 > distance / 24:
                break
            if goal is not home and distance < 3000:
                break
            aside = random.uniform(-0.45, 0.45)
            course = (
                direction[0] * cos(aside) - direction[1] * sin(aside),
                direction[0] * sin(aside) + direction[1] * cos(aside),
            )
            reach = min(random.uniform(2500, 7000), distance, max(700.0, (above - 330) * 26))
            go(ahead((x, y), course, reach), max(height - reach / 29, ground + 280), 32.0)
            if height < base - 250:
                circle(base - random.uniform(0, 260))
    side = 1.0 if runway.seen_from((x, y))[1] > 0 else -1.0
    downwind = runway.at(runway.landing_length * 0.5, side * 520.0)
    go(downwind, max(ground + 215, min(height, ground + 260)), 33.0)
    go(runway.at(-560.0, side * 520.0), ground + 135, 28.0, 4.0)
    go(runway.at(-600.0, side * 60.0), ground + 85, 27.0, 4.0)
    go(runway.at(0.0), ground + 24, 26.0, 3.0)
    landing = time
    go(runway.at(190.0), ground, 24.0, 3.0)
    for forward, speed in ((260.0, 14.0), (320.0, 7.0), (345.0, 0.0)):
        time += 5.0
        (x, y), height = runway.at(forward), ground
        add(speed, True)
    time += 60.0
    add(0.0, True)
    events = [
        Event("take-off", airport.code, runway.name, take_off),
        Event("landing", airport.code, runway.name, landing),
    ]
    return track, events
