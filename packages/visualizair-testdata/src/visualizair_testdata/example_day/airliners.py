"""The scheduled traffic: airlines with their aircraft over a day, cargo at night, business jets and overflights."""

from __future__ import annotations

from bisect import insort
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from math import ceil, hypot
from random import Random

from . import procedures
from .aircraft import Aircraft, Registry
from .flights import Event, Flight
from .places import CITIES, FIXES, MARGIN_M, REGION, Airport, Runway
from .plane import Point, great_circle, to_earth, to_plane
from .way import Track, Way, ahead, between, fly
from .weather import height_m

HOUR = 3600.0


@dataclass(frozen=True)
class Operation:
    """What happens at an airport on this day. The wind decides on the runways, for the whole day."""

    landing: tuple[str, ...]
    take_off: tuple[str, ...]
    based: dict[str, int]  # airline -> aircraft that begin and end their day here
    visits: int  # aircraft that come in and leave again
    crossing: bool = False  # the runways cross, so everybody waits for everybody


OPERATIONS = {
    "EDDB": Operation(("24R", "24L"), ("24R", "24L"), {"SPRE": 14, "HOPP": 17}, 118),
    "EDDH": Operation(("23",), ("33", "33", "33", "23"), {"ELBE": 14, "TIDE": 6}, 88, crossing=True),
    "EDDV": Operation(("27R", "27L"), ("27R", "27L"), {"HARZ": 7}, 34),
    "EDDP": Operation(("26R", "26L"), ("26R", "26L"), {"HARZ": 2}, 11),
    "EDDW": Operation(("26",), ("26",), {"TIDE": 3}, 15),
    "EDDC": Operation(("22",), ("22",), {"HOPP": 2}, 12),
    "EDLP": Operation(("23",), ("23",), {"HOPP": 1}, 3),
}
#: Airfields with visits of business aircraft.
BUSINESS = {
    "EDHL": ("25", 4),
    "EDHK": ("26", 4),
    "EDVE": ("26", 5),
    "ETNL": ("27", 3),
    "EDAH": ("28", 2),
    "EDVK": ("27", 3),
    "EDDH": ("23", 5),
    "EDDB": ("24L", 6),
    "EDDV": ("27L", 4),
}

_FLEETS = {
    "SPRE": ("A20N", "A21N", "A319"),
    "HOPP": ("B738", "B738", "B38M"),
    "ELBE": ("A320", "A319", "BCS3"),
    "TIDE": ("E190", "CRJ9"),
    "HARZ": ("A319", "B738"),
    "MAIN": ("A20N", "A21N", "A319", "CRJ9"),
    "ALPS": ("A20N", "BCS3", "E195"),
    "TULP": ("E190", "E195", "B738"),
    "LUTE": ("A319", "BCS3", "A320"),
    "KELT": ("A20N", "A320", "B738"),
    "FJRD": ("A20N", "E190", "AT76", "CRJ9"),
    "BALT": ("E195", "BCS3", "AT76", "B38M"),
    "SOLE": ("A20N", "A21N", "B738"),
    "ADRI": ("A320", "A319", "B738"),
    "LEVA": ("A21N", "B38M", "A333"),
    "ORIA": ("B789", "A359", "B77W"),
    "WEST": ("B789", "A333", "B763"),
    "KRAT": ("B77L", "A306", "B763", "B752", "B734"),
    "PAKK": ("A306", "B752", "B734", "AT76"),
    "": ("C56X", "E55P", "GLF6", "PC12", "BE20", "C56X"),
}
#: Which airlines fly from a country, by the first letters of its airport codes.
_HOMES = {
    "ED": ("MAIN",), "LS": ("ALPS",), "LO": ("ALPS",), "EH": ("TULP",), "EB": ("TULP",), "LF": ("LUTE",), "EG": ("KELT",),
    "EI": ("KELT",), "EK": ("FJRD",), "ES": ("FJRD",), "EN": ("FJRD",), "EF": ("FJRD",), "LE": ("SOLE",), "LP": ("SOLE",),
    "GC": ("SOLE",), "LI": ("ADRI",), "LD": ("ADRI",), "LG": ("ADRI",), "LT": ("LEVA",), "LL": ("LEVA",), "HE": ("LEVA",),
}  # fmt: skip
_LARGE_MODELS = {"A333", "B789", "B77W", "A359", "B77L", "B763", "A306", "B752"}
_FAR_M = 5_200_000.0
_BLOCK_MS = 205.0
#: Runway time that one movement needs after another, in seconds.
_AFTER = {
    ("landing", "landing"): 128,
    ("landing", "take-off"): 62,
    ("take-off", "landing"): 82,
    ("take-off", "take-off"): 92,
}


#: So often a flight that would come too close to another one is moved on.
_PATIENCE = 15


class Tower:
    """Gives every movement a time at which its runway is free."""

    def __init__(self) -> None:
        self._booked: dict[str, list[tuple[float, str, bool]]] = {}

    def free(self, runway: str, kind: str, wish: float, heavy: bool) -> float:
        """The first free time from ``wish`` on."""
        time = wish
        for other, other_kind, other_heavy in self._booked.get(runway, ()):
            if other + self._gap(other_kind, kind, other_heavy) <= time:
                continue
            if time + self._gap(kind, other_kind, heavy) <= other:
                break
            time = other + self._gap(other_kind, kind, other_heavy)
        return time

    def book(self, runway: str, kind: str, time: float, heavy: bool) -> None:
        insort(self._booked.setdefault(runway, []), (time, kind, heavy))

    @staticmethod
    def _gap(first: str, second: str, heavy: bool) -> float:
        return _AFTER[first, second] + (28 if heavy else 0)


class Approach:
    """Keeps the flights of one airport apart, whichever runway they use. Only two on final approaches may be side by side."""

    _STEP_S = 20
    _APART_M, _ABOVE_M = 5500.0, 280.0

    def __init__(self, airport: Airport) -> None:
        self._lowest = airport.elevation + 300.0
        self._used: defaultdict[int, list[tuple[float, float, float, bool]]] = defaultdict(list)

    def is_free(self, track: Track) -> bool:
        return not any(
            not (final and final2) and abs(h - h2) < self._ABOVE_M and hypot(x - x2, y - y2) < self._APART_M
            for step, x, y, h, final in self._places(track)
            for x2, y2, h2, final2 in self._used.get(step, ())
        )

    def use(self, track: Track) -> None:
        for step, *place in self._places(track):
            self._used[step].append(tuple(place))

    def _places(self, track: Track) -> Iterator[tuple[int, float, float, float, bool]]:
        """Where the flight is at every full step of the clock, between two of its points."""
        final = track.marks.get("final", len(track.t))
        for i in range(1, len(track.t)):
            before, after = track.t[i - 1], track.t[i]
            for step in range(ceil(before / self._STEP_S), ceil(after / self._STEP_S)):
                share = (step * self._STEP_S - before) / (after - before)
                x, y, h = (
                    line[i - 1] + share * (line[i] - line[i - 1]) for line in (track.x, track.y, track.h)
                )
                if h > self._lowest:
                    yield step, x, y, h, i > final


class Airspace:
    """Keeps flights in cruise apart: no two within some kilometres on one level at the same minute."""

    _CELL_M = 11_000.0

    def __init__(self) -> None:
        self._used: set[tuple[int, int, int, int]] = set()

    def is_free(self, flight: Flight, level: int) -> bool:
        return not any(cell in self._used for cell in self._cells(flight, level))

    def use(self, flight: Flight, level: int) -> None:
        for minute, column, row, _ in list(self._cells(flight, level)):
            self._used.update((minute, column + i, row + j, level) for i in (-1, 0, 1) for j in (-1, 0, 1))

    def _cells(self, flight: Flight, level: int) -> Iterator[tuple[int, int, int, int]]:
        track, last = flight.track, None
        cruise = height_m(level) - 200
        for t, x, y, h in zip(track.t, track.x, track.y, track.h, strict=True):
            minute = int(t // 60)
            if h > cruise and minute != last:
                last = minute
                yield minute, int(x // self._CELL_M), int(y // self._CELL_M), level


def is_inside(place: Point) -> bool:
    return abs(place[0]) < _HALF_WIDTH and _SOUTH < place[1] < _NORTH


_HALF_WIDTH = to_plane(REGION.south, REGION.east)[0] + MARGIN_M
_SOUTH = to_plane(REGION.south, (REGION.west + REGION.east) / 2)[1] - MARGIN_M
_NORTH = to_plane(REGION.north, REGION.east)[1] + MARGIN_M


class Airliners:
    def __init__(self, airports: dict[str, Airport], registry: Registry, seed: str):
        self.airports = airports
        self.registry = registry
        self.tower = Tower()
        self.airspace = Airspace()
        self.approaches: dict[str, Approach] = {}
        self.random = Random(f"{seed}/airliners")
        self._routes: dict[tuple[str, str], tuple[list[Point], float]] = {}
        self._finals: dict[str, tuple[float, float]] = {}

    def flights(self) -> Iterator[Flight]:
        for plan in (self._passengers, self._cargo, self._business, self._overflights):
            yield from plan()

    # --- Who flies when -----------------------------------------------------------------------------------------

    def _passengers(self) -> Iterator[Flight]:
        # Everything is planned first and flown in the order of time, because the runways are booked in that order.
        plans: list[tuple[float, int, Callable[[], Flight]]] = []

        def add(time: float, make: Callable[..., Flight], *arguments) -> None:
            plans.append((time, len(plans), lambda: make(*arguments, time)))

        for code, operation in OPERATIONS.items():
            for airline, count in operation.based.items():
                for _ in range(count):
                    self._day_of_based(add, code, airline)
            for _ in range(operation.visits):
                self._visit(add, code)
        for _, _, make in sorted(plans):
            yield make()

    def _day_of_based(self, add, code: str, airline: str) -> None:
        random = self.random
        model = random.choice(_FLEETS[airline])
        aircraft = self.registry.aircraft(model, airline)
        time = random.triangular(3.9, 7.2, 4.6) * HOUR
        while True:
            city = self._city(code, model)
            block = self._route(code, city)[1] / _BLOCK_MS + 1300
            back = time + 2 * block + random.uniform(35, 60) * 60
            add(time, self.departure, aircraft, code, city)
            if back > 21.2 * HOUR and random.random() < 0.6:
                return
            add(back, self.arrival, aircraft, code, city)
            time = back + random.uniform(38, 75) * 60 + 600
            if time > 18.6 * HOUR:
                return

    def _visit(self, add, code: str) -> None:
        random = self.random
        city = self._city(code, "")
        far = self._route(code, city)[1] > _FAR_M
        airline = random.choice(_HOMES.get(city[:2], ("BALT",) if city[0] in "ELB" else ("ORIA",)))
        if city[0] in "KC":
            airline = "WEST"
        fleet = [m for m in _FLEETS[airline] if not far or m in _LARGE_MODELS]
        aircraft = self.registry.aircraft(random.choice(fleet), airline)
        # Waves in the morning, at noon and in the evening.
        time = (
            random.gauss(*random.choice(((6.1, 0.9), (9.6, 1.5), (12.8, 1.6), (16.2, 1.3), (18.7, 1.1))))
            * HOUR
        )
        leave = time + (random.uniform(70, 130) if far else random.uniform(38, 70)) * 60 + 600
        if time < 4.3 * HOUR:
            time += 2 * HOUR
            leave += 2 * HOUR
        if time < 21.3 * HOUR:
            add(time, self.arrival, aircraft, code, city)
        if leave < 21.0 * HOUR:
            add(leave, self.departure, aircraft, code, city)

    def _cargo(self) -> Iterator[Flight]:
        """The night of a cargo hub: everybody comes before midnight and leaves before the morning."""
        random = self.random
        cities = ["EGSS", "LFPG", "EBBR", "LEMD", "LIMC", "EPWA", "LHBP", "ESSA", "EKCH", "EFHK", "LOWW", "LTFM", "LSGG",
                  "EDDK", "EDDF", "EDDM", "EIDW", "ENGM", "LROP", "EVRA", "LEBL", "KJFK", "KORD", "OMDB", "ZSPD", "RKSI"]  # fmt: skip
        times = [random.uniform(-0.4, 0.8) for _ in range(9)] + [
            random.triangular(20.2, 24.4, 22.4) for _ in range(44)
        ]
        plans = [(time * HOUR, True) for time in (*times, *(random.uniform(8, 17) for _ in range(6)))]
        leaves = [random.triangular(0.9, 4.6, 2.4) for _ in range(48)] + [
            random.uniform(9, 19) for _ in range(6)
        ]
        plans += [(time * HOUR, False) for time in leaves]
        for time, lands in sorted(plans):
            city = random.choice(cities)
            far = self._route("EDDP", city)[1] > _FAR_M
            airline = "KRAT" if far else random.choice(("KRAT", "PAKK"))
            model = "B77L" if far else random.choice([m for m in _FLEETS[airline] if m != "B77L"])
            aircraft = self.registry.aircraft(model, airline)
            make = self.arrival if lands else self.departure
            yield make(aircraft, "EDDP", city, time, operation="cargo")

    def _business(self) -> Iterator[Flight]:
        random = self.random
        cities = (
            "EDDM",
            "EDDF",
            "LSZH",
            "LSGG",
            "LFMN",
            "EGSS",
            "LFPG",
            "LEPA",
            "LOWW",
            "EKCH",
            "ESSA",
            "EPWA",
            "EHAM",
            "LIMC",
        )
        for code, (runway, visits) in BUSINESS.items():
            for _ in range(visits):
                aircraft = self.registry.aircraft(random.choice(_FLEETS[""]))
                time = random.uniform(5.5, 16.5) * HOUR
                arrival = self.arrival(
                    aircraft, code, random.choice(cities), time, operation="business", runway=runway
                )
                yield arrival
                leave = arrival.end + random.uniform(0.7, 5) * HOUR
                if leave < 20 * HOUR:
                    yield self.departure(
                        aircraft, code, random.choice(cities), leave, operation="business", runway=runway
                    )

    # --- Single flights -----------------------------------------------------------------------------------------

    def departure(
        self,
        aircraft: Aircraft,
        code: str,
        city: str,
        time: float,
        *,
        operation: str = "airline",
        runway: str = "",
    ) -> Flight:
        random, airport, model = self.random, self.airports[code], aircraft.model
        points, distance = self._route(code, city)
        onward = [procedures.scattered(point, 500.0, random) for point in points]
        way_out = self._runway(airport, "take_off", onward[0], operation, runway)
        level = self._level(aircraft, distance, onward[-1][0] - airport.place[0])
        way = Way()
        place = procedures.stand(airport, way_out, random, -1 if operation == "cargo" else 0)
        procedures.taxi_out(way, airport, way_out, place, random)
        procedures.take_off(way, airport, way_out, model, random)
        procedures.depart(way, airport, way_out, onward, height_m(level), random)
        track = fly(way, model, vigor=random.uniform(0.82, 1.2))
        self._fit(track, "roll", airport, way_out, "take-off", time + track.time("roll"), model.heavy)
        event = Event("take-off", code, way_out.name, track.time("lift-off"))
        return self._flight(aircraft, track, operation, code, city, [event])

    def arrival(
        self,
        aircraft: Aircraft,
        code: str,
        city: str,
        time: float,
        *,
        operation: str = "airline",
        runway: str = "",
    ) -> Flight:
        random, airport, model = self.random, self.airports[code], aircraft.model
        points, distance = self._route(code, city)
        inward = [procedures.scattered(point, 500.0, random) for point in reversed(points)]
        way_in = self._runway(airport, "landing", inward[-1], operation, runway)
        strip = self._strip(code, way_in)
        landing = self.tower.free(strip, "landing", time, model.heavy)
        level = self._level(aircraft, distance, airport.place[0] - inward[0][0])
        # Somebody close behind another one turns to the final approach at nearly the same place.
        final_m = random.triangular(12_500, 20_500, 14_500)
        before, before_m = self._finals.get(strip, (-HOUR, 0.0))
        if landing - before < 200:
            final_m = min(max(before_m + random.uniform(-900, 1500), 12_500), 23_000)
        laps = random.choice((1, 1, 2)) if code in ("EDDB", "EDDH") and random.random() < 0.035 else 0
        way = Way().to(inward[0], top=height_m(level))
        for point in inward[1:]:
            way.to(point, radius=14_000.0, top=height_m(level), step=2500.0)
        procedures.arrive(way, airport, way_in, model, height_m(level), final_m, random, laps)
        place = procedures.stand(airport, way_in, random, -1 if operation == "cargo" else 0)
        procedures.roll_out(way, airport, way_in, model, place, random)
        track = fly(way, model)
        landing = self._fit(track, "landing", airport, way_in, "landing", time, model.heavy)
        self._finals[strip] = landing, final_m
        event = Event("landing", code, way_in.name, landing)
        return self._flight(aircraft, track, operation, city, code, [event])

    def _fit(
        self, track: Track, mark: str, airport: Airport, runway: Runway, kind: str, wish: float, heavy: bool
    ) -> float:
        """Move the flight to the first time from ``wish`` on at which its runway and its way are free."""
        strip = self._strip(airport.code, runway)
        approach = self.approaches.setdefault(airport.code, Approach(airport))
        for _ in range(_PATIENCE):
            time = self.tower.free(strip, kind, wish, heavy)
            track.shift(time - track.time(mark))
            if approach.is_free(track):
                break
            wish = time + 40.0
        self.tower.book(strip, kind, time, heavy)
        approach.use(track)
        return time

    def _overflights(self) -> Iterator[Flight]:
        random = self.random
        pairs, weights = _crossings()
        for start, end in random.choices(pairs, weights, k=400):
            circle, distance = great_circle(CITIES[start][:2], CITIES[end][:2], 160)
            points = [to_plane(*point) for point in circle]
            inside = [i for i, point in enumerate(points) if is_inside(point)]
            if not inside:
                continue
            first, last = max(inside[0] - 1, 0), min(inside[-1] + 1, len(points) - 1)
            aside = random.gauss(0, 3500)
            direction, _ = between(points[first], points[last])
            entry, leave = (ahead(points[i], direction, 0.0, aside) for i in (first, last))
            corners = (
                [entry, *self._by_fixes(entry, leave), leave] if random.random() < 0.55 else [entry, leave]
            )
            airline = random.choice(_HOMES.get(random.choice((start, end))[:2], ("BALT", "KELT")))
            far = distance > _FAR_M
            fleet = [m for m in _FLEETS[airline] if m in _LARGE_MODELS] if far else _FLEETS[airline]
            if far and not fleet:
                airline, fleet = "ORIA", list(_FLEETS["ORIA"])
            aircraft = self.registry.aircraft(
                random.choice([m for m in fleet if far or m != "AT76"]), airline
            )
            step = distance / 160
            time = (
                random.triangular(-0.5, 24, 11) * HOUR
                if random.random() < 0.8
                else random.uniform(-0.5, 24) * HOUR
            )
            level = self._level(aircraft, distance, leave[0] - entry[0])
            for change in (0, 20, -20, 40, -40, 0):
                flight = self._cruise(aircraft, corners, level + change, first * step, (160 - last) * step)
                flight.track.shift(time)
                if self.airspace.is_free(flight, level + change):
                    break
                time += 100.0
            self.airspace.use(flight, level + change)
            flight.origin, flight.destination = start, end
            yield flight

    def _cruise(
        self, aircraft: Aircraft, corners: list[Point], level: int, flown: float, left: float
    ) -> Flight:
        top = height_m(level)
        way = Way().to(corners[0], top=top)
        for corner in corners[1:]:
            way.to(corner, radius=16_000.0, top=top, step=5000.0)
        start = _height_after(aircraft, flown)
        track = fly(way, aircraft.model, start_height=start, end_height=left * procedures.GLIDE + 300)
        return self._flight(aircraft, track, "airline", "", "", [])

    @staticmethod
    def _by_fixes(entry: Point, leave: Point) -> list[Point]:
        """One or two points of the route network that lie nearly on the way."""
        direction, length = between(entry, leave)
        near = []
        for fix in FIXES:
            dx, dy = fix[0] - entry[0], fix[1] - entry[1]
            forward = dx * direction[0] + dy * direction[1]
            if 60_000 < forward < length - 60_000 and abs(dy * direction[0] - dx * direction[1]) < 24_000:
                near.append((forward, fix))
        chosen: list[tuple[float, Point]] = []
        for forward, fix in sorted(near):
            if not chosen or forward - chosen[-1][0] > 130_000:
                chosen.append((forward, fix))
        return [fix for _, fix in chosen]

    def _flight(
        self, aircraft: Aircraft, track, operation: str, origin: str, destination: str, events
    ) -> Flight:
        random = self.random
        squawk = (
            "1000" if random.random() < 0.4 else f"{random.randrange(1, 7)}{random.randrange(0o1000):03o}"
        )
        return Flight(
            aircraft,
            self.registry.callsign(aircraft),
            track,
            operation,
            "IFR",
            squawk,
            origin,
            destination,
            events,
        )

    # --- Choices ------------------------------------------------------------------------------------------------

    def _runway(self, airport: Airport, use: str, other: Point, operation: str, name: str) -> Runway:
        if name:
            return airport.runways[name]
        names = getattr(OPERATIONS[airport.code], use)
        if len(set(names)) == 1 or OPERATIONS[airport.code].crossing:
            return airport.runways[self.random.choice(names)]
        right, left = names
        if operation == "cargo":
            return airport.runways[left if self.random.random() < 0.75 else right]
        # Parallel runways: the one on the side from which the flight comes, so that nobody has to cross.
        is_left = airport.runways[left].seen_from(other)[1] > 0
        if self.random.random() < 0.25:  # unless there is less to do on the other one
            is_left = not is_left
        return airport.runways[left if is_left else right]

    @staticmethod
    def _strip(code: str, runway: Runway) -> str:
        operation = OPERATIONS.get(code)
        return code if operation is None or operation.crossing else f"{code} {runway.name}"

    def _city(self, code: str, model: str) -> str:
        """Another airport, by its traffic and the distance."""
        names, weights = [], []
        for name, (_, _, weight) in CITIES.items():
            distance = self._route(code, name)[1]
            if distance < 230_000 or distance > 3_900_000 and (model or code not in ("EDDB", "EDDH")):
                continue
            names.append(name)
            weights.append(weight)
        return self.random.choices(names, weights)[0]

    def _route(self, code: str, city: str) -> tuple[list[Point], float]:
        """The points between the airport and the border of the region, and the whole distance.

        Flights to the same place use the same route.
        """
        if (code, city) not in self._routes:
            airport = self.airports[code]
            circle, distance = great_circle(to_earth(*airport.place), CITIES[city][:2], 160)
            points = [to_plane(*point) for point in circle]
            last = next((i for i, point in enumerate(points) if not is_inside(point)), len(points) - 1)
            leave = procedures.scattered(points[last], 5000.0, Random(f"{code}{city}"))
            fixes = [
                fix
                for fix in self._by_fixes(airport.place, leave)
                if hypot(fix[0] - airport.place[0], fix[1] - airport.place[1]) > 75_000
            ]
            self._routes[code, city] = [*fixes[:1], leave], distance
        return self._routes[code, city]

    def _level(self, aircraft: Aircraft, distance: float, eastward: float) -> int:
        """Odd tens towards the east, even ones towards the west; lower on short flights."""
        low, high = aircraft.model.levels
        if distance < 700_000:
            high = min(high, max(200, int(distance / 2300)))
            low = min(low, high - 40)
        level = self.random.randrange(low // 20, high // 20 + 1) * 20
        return level + 10 if eastward > 0 else level


def _height_after(aircraft: Aircraft, distance: float) -> float:
    """How high the aircraft is so far from its take-off."""
    height, flown = 0.0, 0.0
    gradients = aircraft.model.gradients
    while flown < distance and height < 14_000:
        height += 2000 * gradients[int(height / 250)]
        flown += 2000
    return height


def _crossings() -> tuple[list[tuple[str, str]], list[float]]:
    """Pairs of cities whose shortest way leads through the region, and how often they are flown."""
    pairs, weights = [], []
    names = list(CITIES)
    for i, start in enumerate(names):
        for end in names[i + 1 :]:
            circle, distance = great_circle(CITIES[start][:2], CITIES[end][:2], 48)
            if distance < 350_000:
                continue
            inside = sum(is_inside(to_plane(*point)) for point in circle)
            if inside * distance / 48 < 150_000:
                continue
            weight = CITIES[start][2] * CITIES[end][2] / (1 + distance / 1_500_000) ** 1.6
            pairs += [(start, end), (end, start)]
            weights += [weight, weight]
    return pairs, weights
