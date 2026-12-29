"""How flights with instruments leave and reach a runway: taxiways, departure routes, arrival routes, final approach."""

from __future__ import annotations

from collections.abc import Sequence
from math import acos, cos, degrees, radians, sin
from random import Random

from visualizair.model import KT

from .aircraft import Model
from .places import Airport, Runway
from .plane import Point
from .way import Way, ahead, between

GLIDE = 0.0524
TOUCHDOWN_M = 350.0
_TAXI_MS = 9.0
_TAXIWAY_M = 190.0


def stand(airport: Airport, runway: Runway, random: Random, apron: int = 0) -> Point:
    """One of the places on an apron, in rows of 60 m."""
    if airport.aprons:
        forward, left = 60.0 * random.randint(-5, 5), 70.0 * random.randint(-1, 1)
        return ahead(airport.aprons[apron], runway.direction, forward, left)
    side = 1.0 if runway.seen_from(airport.place)[1] >= 0 else -1.0
    return runway.at(runway.landing_length * 0.5 + 40.0 * random.randint(-2, 2), side * 230.0)


def _taxiway(runway: Runway, place: Point) -> tuple[float, float, float]:
    """The place seen from the runway, and how far to the left its taxiway lies."""
    forward, left = runway.seen_from(place)
    side = 1.0 if left >= 0 else -1.0
    return forward, side, side * min(_TAXIWAY_M, abs(left) * 0.7)


def taxi_out(way: Way, airport: Airport, runway: Runway, place: Point, random: Random) -> None:
    forward, side, left = _taxiway(runway, place)
    start = runway.seen_from(runway.start)[0]
    ground = dict(top=airport.elevation, cap=_TAXI_MS * random.uniform(0.8, 1.15), ground=True, step=80.0)
    way.to(place, wait=random.uniform(90, 260), **ground)
    way.to(runway.at(forward - 40.0, left), radius=40.0, **ground)
    way.to(runway.at(start + 20.0, left), radius=40.0, **ground)
    way.to(runway.at(start + 30.0, side * 80.0), wait=random.uniform(10, 90), **ground)


def take_off(way: Way, airport: Airport, runway: Runway, model: Model, random: Random) -> None:
    """From the beginning of the runway into the air. The marks are ``roll`` and ``lift-off``."""
    start = runway.seen_from(runway.start)[0] + 70.0
    speed = model.rotate_kt * KT
    roll = speed * speed / (2 * model.takeoff_ms2) * random.uniform(1.02, 1.15)
    ground = dict(top=airport.elevation, ground=True)
    way.to(runway.at(start), cap=6.0, wait=random.uniform(3, 20), mark="roll", **ground)
    way.to(runway.at(start + roll), cap=speed, step=150.0, mark="lift-off", **ground)


def _angle(a: Point, b: Point) -> float:
    """Between two directions, in degrees."""
    return degrees(acos(max(-1.0, min(1.0, a[0] * b[0] + a[1] * b[1]))))


def sector(airport: Airport, toward: Point, distance: float, turned: float, count: int = 8) -> Point:
    """The fixed point around the airport that is nearest to the direction of a place."""
    (dx, dy), _ = between(airport.place, toward)
    points = [radians(turned + 360 / count * i) for i in range(count)]
    angle = max(points, key=lambda a: cos(a) * dx + sin(a) * dy)
    return ahead(airport.place, (cos(angle), sin(angle)), distance)


def scattered(place: Point, spread: float, random: Random) -> Point:
    return place[0] + random.gauss(0, spread), place[1] + random.gauss(0, spread)


def depart(
    way: Way, airport: Airport, runway: Runway, onward: Sequence[Point], cruise: float, random: Random
) -> None:
    """The departure route, then on to the points ``onward``. Above a few thousand feet many get a direct way."""
    direction = runway.direction
    gate = sector(airport, onward[0], 42_000.0, 15.0)
    side = 1.0 if runway.seen_from(gate)[1] > 0 else -1.0
    lift_off = runway.seen_from(way.end)[0]
    # The first turn is at a point of the route, but everybody rolls into it a little differently.
    first = ahead(
        way.end, direction, max(runway.landing_length - lift_off, 0) + 4200.0 + random.gauss(0, 130.0)
    )
    way.to(first, radius=random.uniform(2500, 3300), top=cruise, step=300.0)
    if _angle(direction, between(first, gate)[0]) > 105:
        beside = ahead(first, direction, random.gauss(600, 200), side * random.gauss(8200, 250))
        way.to(beside, radius=random.uniform(3000, 3700), top=cruise, step=600.0)
    straight_on = random.random() < 0.45
    held = airport.elevation + random.choice((1550.0, 2150.0, 3050.0)) if random.random() < 0.25 else cruise
    if not straight_on:
        way.to(scattered(gate, 350.0, random), radius=6000.0, top=held, step=1200.0)
    elif held < cruise:
        near = ahead(way.end, between(way.end, onward[0])[0], random.uniform(12_000, 20_000))
        way.to(near, radius=6000.0, top=held, step=1200.0)
    for point in onward:
        way.to(point, radius=14_000.0, top=cruise, step=2500.0)


def arrive(
    way: Way,
    airport: Airport,
    runway: Runway,
    model: Model,
    cruise: float,
    final_m: float,
    random: Random,
    laps: int = 0,
) -> None:
    """From the last point of the way to the final approach, first along an arrival route, then as a controller would
    lead it. ``laps`` are flown in a holding. The mark of the threshold is ``landing``."""
    ground = airport.elevation
    entry = sector(airport, way.end, 58_000.0, 38.0, 6)
    way.to(scattered(entry, 300.0, random), radius=8000.0, top=cruise, step=1500.0)
    if laps:
        _hold(way, entry, between(way.end, airport.place)[0], laps, ground + random.choice((2450.0, 2750.0)))
    join = runway.at(-final_m)
    side = 1.0 if runway.seen_from(entry)[1] > 0 else -1.0
    angle = _angle(runway.direction, between(entry, join)[0])
    intercept = min(final_m * GLIDE, 920.0)
    downwind = random.gauss(8800, 450)
    if angle > 105:
        abeam = runway.at(random.uniform(-3000, 2500), side * downwind)
        way.to(abeam, radius=4500.0, top=ground + 2700.0, cap=235 * KT, step=1000.0)
    if angle > 50:
        out = downwind if angle > 105 else random.uniform(6500, 9500)
        corner = runway.at(-final_m - random.uniform(4600, 5600), side * out)
        way.to(corner, radius=2700.0, top=ground + 1520.0, cap=212 * KT, step=700.0)
        base = runway.at(-final_m - random.uniform(4300, 5200), side * random.uniform(3300, 3900))
        way.to(base, radius=2300.0, top=ground + 1220.0, cap=190 * KT, step=400.0)
    else:
        far = runway.at(-final_m - 9000.0, side * random.uniform(3500, 5000))
        way.to(far, radius=3500.0, top=ground + 1400.0, cap=215 * KT, step=700.0)
    way.to(join, radius=2300.0, top=ground + intercept, cap=182 * KT, step=400.0, mark="final")
    final(way, airport, runway, model, ground + intercept)


def final(way: Way, airport: Airport, runway: Runway, model: Model, top: float) -> None:
    approach = model.approach_kt * KT
    way.to(runway.at(-9000.0), top=top, cap=max(approach, 176 * KT), step=400.0)
    way.to(runway.at(-6200.0), top=top, cap=max(approach, 160 * KT), step=300.0)
    way.to(runway.at(0.0), top=top, cap=approach, step=250.0, mark="landing")
    way.to(runway.at(TOUCHDOWN_M), top=airport.elevation, cap=approach, step=120.0, mark="touchdown")


def _hold(way: Way, fix: Point, inbound: Point, laps: int, height: float) -> None:
    """Racetracks of about four minutes with right turns, flown towards the fix."""
    for _ in range(laps):
        for forward, left in ((2600, 0), (2600, -5200), (-9500, -5200), (-9500, 0), (0, 0)):
            way.to(ahead(fix, inbound, forward, left), radius=2590.0, top=height, cap=215 * KT, step=700.0)


def roll_out(way: Way, airport: Airport, runway: Runway, model: Model, place: Point, random: Random) -> None:
    """Brake, leave the runway, taxi to the stand and be received there for a minute or two."""
    speed = (model.approach_kt - 12) * KT
    slow = 16.0
    needed = TOUCHDOWN_M + (speed * speed - slow * slow) / (2 * model.landing_ms2)
    leave = min(needed + random.uniform(20, 420), runway.landing_length - 120.0)
    forward, _, left = _taxiway(runway, place)
    ground = dict(top=airport.elevation, ground=True)
    way.to(runway.at(leave), radius=90.0, cap=speed, step=150.0, **ground)
    taxi = dict(ground, cap=_TAXI_MS * random.uniform(0.85, 1.2), step=80.0)
    way.to(runway.at(leave + 170.0, left), radius=60.0, **taxi)
    way.to(runway.at(forward + 40.0, left), radius=40.0, **taxi)
    way.to(place, wait=random.uniform(40, 150), **taxi)
