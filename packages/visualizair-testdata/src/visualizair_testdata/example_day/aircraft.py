"""Types of aircraft and how they fly, and names that cannot belong to a real aircraft.

- Addresses begin with ``d``: ICAO keeps the block D00000 to DFFFFF free and has given it to no state.
- Registrations begin with ``Q``: no state has this letter, because codes with Q mean something else in radio.
- Airlines have names of four letters: the designators of real ones have three.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
from random import Random

from visualizair.model import FT, FT_MIN, KT

from .weather import true_airspeed

_STEP_M = 250.0
_LETTERS = "ABCDEFGHIJKLMNOPRSTUVWXYZ"
_FL100_M = 10_000 * FT


@dataclass(frozen=True)
class Model:
    code: str
    category: str
    climb: tuple[tuple[float, float], ...]  # height (ft), rate of climb (ft/min)
    climb_kt: float  # indicated, above 10,000 ft
    cruise_kt: float  # true
    levels: tuple[int, int]  # usual flight levels
    rotate_kt: float
    approach_kt: float
    low_kt: float = 250  # indicated, below 10,000 ft
    descent: float = 0.0524  # 3 degrees; metres down for each metre forward
    takeoff_ms2: float = 1.9
    landing_ms2: float = 1.6

    @property
    def heavy(self) -> bool:
        return self.category == "A5"

    @cached_property
    def speeds(self) -> list[float]:
        """The usual true airspeed (m/s) for every 250 m of height."""
        found = []
        for step in range(60):
            height = step * _STEP_M
            indicated = self.low_kt if height < _FL100_M else self.climb_kt
            found.append(min(true_airspeed(indicated * KT, height), self.cruise_kt * KT))
        return found

    @cached_property
    def gradients(self) -> list[float]:
        """Metres up for each metre forward, for every 250 m of height."""
        return [
            max(0.0, _between(self.climb, step * _STEP_M / FT)) * FT_MIN / speed
            for step, speed in enumerate(self.speeds)
        ]


def _between(table: tuple[tuple[float, float], ...], x: float) -> float:
    for (x0, y0), (x1, y1) in zip(table, table[1:], strict=False):
        if x <= x1:
            return y0 + (y1 - y0) * max(0.0, x - x0) / (x1 - x0)
    return table[-1][1]


def _jet(
    code: str, rate: float, cruise: float, levels: tuple[int, int], rotate: float, approach: float, **more
):
    top = levels[1] * 100 + 1500
    climb = ((0, rate), (10_000, rate * 0.92), (24_000, rate * 0.68), (32_000, rate * 0.45), (top, 300))
    return Model(
        code,
        more.pop("category", "A3"),
        climb,
        more.pop("climb_kt", 295),
        cruise,
        levels,
        rotate,
        approach,
        **more,
    )


def _propeller(
    code: str, rate: float, cruise: float, levels: tuple[int, int], rotate: float, approach: float, **more
):
    climb = ((0, rate), (levels[1] * 100 + 3000, rate * 0.3))
    low = more.pop("low_kt", cruise)
    return Model(code, more.pop("category", "A1"), climb, low, cruise, levels, rotate, approach, low, **more)


MODELS = {
    model.code: model
    for model in (
        _jet("A20N", 2700, 450, (330, 390), 143, 134),
        _jet("A21N", 2400, 452, (310, 370), 149, 139),
        _jet("A320", 2500, 448, (320, 380), 145, 136),
        _jet("A319", 2600, 446, (330, 390), 138, 129),
        _jet("B738", 2550, 453, (330, 390), 147, 141),
        _jet("B38M", 2700, 453, (340, 390), 148, 142),
        _jet("BCS3", 2700, 447, (330, 390), 134, 128),
        _jet("E190", 2650, 446, (310, 370), 136, 127),
        _jet("E195", 2550, 446, (310, 370), 139, 129),
        _jet("CRJ9", 2700, 445, (310, 370), 142, 136),
        _jet("A333", 1950, 470, (330, 390), 152, 137, category="A5"),
        _jet("B789", 2200, 488, (350, 410), 158, 143, category="A5"),
        _jet("B77W", 2000, 490, (310, 370), 166, 147, category="A5"),
        _jet("A359", 2150, 488, (350, 410), 152, 140, category="A5"),
        _jet("B77L", 2100, 488, (300, 370), 160, 142, category="A5"),
        _jet("B763", 2100, 461, (310, 370), 150, 138, category="A5"),
        _jet("A306", 2200, 455, (290, 350), 150, 135, category="A5"),
        _jet("B752", 2600, 458, (320, 380), 143, 131, category="A4"),
        _jet("B734", 2100, 425, (270, 330), 141, 137),
        _jet("C56X", 3000, 420, (330, 410), 111, 108, category="A2", climb_kt=260, takeoff_ms2=2.2),
        _jet("E55P", 3200, 440, (370, 430), 113, 109, category="A2", climb_kt=260, takeoff_ms2=2.3),
        _jet("GLF6", 3400, 485, (400, 470), 128, 119, category="A3", takeoff_ms2=2.5),
        _propeller("AT76", 1450, 272, (170, 230), 113, 112, category="A2", low_kt=175),
        _propeller("SF34", 1500, 265, (150, 210), 108, 110, category="A2", low_kt=175),
        _propeller("BE20", 2100, 270, (190, 270), 98, 103, category="A1", low_kt=170),
        _propeller("PC12", 1500, 262, (180, 260), 82, 85, low_kt=150),
        _propeller("C208", 1500, 165, (60, 130), 72, 78, low_kt=100, descent=0.17),
        _propeller("C172", 650, 104, (15, 45), 55, 65, takeoff_ms2=1.3, landing_ms2=1.4),
        _propeller("P28A", 620, 108, (15, 45), 60, 68, takeoff_ms2=1.3, landing_ms2=1.4),
        _propeller("DA40", 750, 122, (20, 55), 59, 70, takeoff_ms2=1.4, landing_ms2=1.4),
        _propeller("AQUI", 650, 100, (15, 40), 52, 62, takeoff_ms2=1.3, landing_ms2=1.4),
        _propeller("SR22", 1100, 165, (30, 80), 73, 80, takeoff_ms2=1.7, landing_ms2=1.6),
        _propeller("DR40", 750, 112, (15, 45), 56, 65, takeoff_ms2=1.3, landing_ms2=1.4),
        _propeller("P68", 1100, 150, (30, 90), 70, 76, takeoff_ms2=1.6, landing_ms2=1.5),
        _propeller("EC35", 1300, 130, (10, 25), 0, 40, category="A7", descent=0.09),
        _propeller("EC45", 1400, 135, (10, 25), 0, 40, category="A7", descent=0.09),
        _propeller("AS21", 300, 55, (10, 50), 40, 50, category="B1"),
        _propeller("DG1T", 350, 65, (10, 60), 42, 52, category="B1"),
    )
}


@dataclass(frozen=True)
class Aircraft:
    model: Model
    address: str
    registration: str
    airline: str = ""


class Registry:
    """Hands out aircraft. No address, registration or callsign comes twice."""

    def __init__(self, random: Random):
        self._random = random
        self._taken: set[str] = set()

    def aircraft(self, model: str, airline: str = "") -> Aircraft:
        address = self._new(lambda: f"d{self._random.randrange(0x10000, 0x100000):05x}")
        registration = self._new(lambda: "Q-" + "".join(self._random.choices(_LETTERS, k=4)))
        return Aircraft(MODELS[model], address, registration, airline)

    def callsign(self, aircraft: Aircraft) -> str:
        """Airlines use flight numbers, sometimes with letters at the end; all others their registration."""
        if not aircraft.airline:
            return aircraft.registration.replace("-", "")
        random = self._random

        def number() -> str:
            if random.random() < 0.6:
                return f"{aircraft.airline}{random.randrange(100, 9999)}"
            return f"{aircraft.airline}{random.randrange(1, 99)}{''.join(random.choices(_LETTERS, k=random.choice((1, 2))))}"

        return self._new(number)

    def _new(self, make) -> str:
        while (name := make()) in self._taken:
            pass
        self._taken.add(name)
        return name
