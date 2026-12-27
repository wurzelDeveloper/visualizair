"""Find out units by measuring, because column names do not tell: ``altitude`` is feet in one file and metres in the next.

Two independent measurements, each made per aircraft so that a file that mixes units is noticed:

* **Steps.** Transponders send altitude in steps of 25 ft and vertical rate in steps of 64 ft/min. The steps survive a
  conversion to SI (7.62 m, 0.32512 m/s) but not smoothing or resampling.
* **Ratios.** The reported speed is compared with the speed between positions, and the vertical rate with the climb
  between altitudes. This also works on smoothed data, but needs aircraft that move.

An aircraft votes for a unit or abstains. The votes only check a documented unit or choose between possible ones; when
they contradict each other or the documentation, or when there are none, the user is asked.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from itertools import product

import duckdb

from visualizair.model import UNITS
from visualizair.sources.profiles import UNIT_ROLES

#: Units that occur in practice, per role. Offered as answers, the usual one of aviation first.
CHOICES = {
    "altitude": ("ft", "m"),
    "geoaltitude": ("ft", "m"),
    "groundspeed": ("kt", "m/s", "km/h"),
    "vertical_rate": ("ft/min", "m/s"),
}
#: Size of the transmitted step in each unit.
STEPS = {
    "altitude": {"ft": 25.0, "m": 7.62},
    "geoaltitude": {"ft": 25.0, "m": 7.62},
    "vertical_rate": {"ft/min": 64.0, "m/s": 0.32512},
}
MIN_VALUES = 20  # an aircraft with fewer usable values abstains from the step test
MOVE_S = 15  # speeds are compared over moves of this length, long enough for positions rounded to some metres
MIN_MOVES = 5  # an aircraft with fewer usable moves abstains from the ratio test

Votes = dict[tuple[str, str], Counter]  # (role, "steps" | "ratio") -> unit -> number of aircraft


def factor(role: str, unit: str) -> float:
    """Factor from ``unit`` to SI for the values of ``role``."""
    return UNITS[UNIT_ROLES[role]][unit]


def step_votes(con: duckdb.DuckDBPyConnection, values: str, roles: Collection[str]) -> dict[str, Votes]:
    """Votes per file from the step test. ``values`` is a query with the columns file, key and one per role."""
    tested = [role for role in STEPS if role in roles]
    if not tested:
        return {}
    shares = ", ".join(
        f"""count(*) FILTER ({role} <> 0) AS n_{role}, min({role}) < max({role}) AS varies_{role},
        {", ".join(f"count(*) FILTER ({_on_step(role, step)}) AS hits_{role}_{i}" for i, step in enumerate(STEPS[role].values()))}"""
        for role in tested
    )
    votes = ", ".join(
        f"count(*) FILTER (varies_{role} AND n_{role} >= {MIN_VALUES} AND hits_{role}_{i} >= 0.95 * n_{role} "
        f"AND hits_{role}_{1 - i} < 0.5 * n_{role})"
        for role in tested
        for i in range(2)
    )
    rows = con.execute(
        f"SELECT file, {votes} FROM (SELECT file, key, {shares} FROM ({values}) GROUP BY file, key) GROUP BY file"
    ).fetchall()
    labels = [(role, unit) for role in tested for unit in STEPS[role]]
    return _collect("steps", labels, rows)


def _on_step(role: str, step: float) -> str:
    # The tolerance allows for values rounded to two decimals. Zero is a multiple of everything and says nothing.
    return f"abs({role} / {step} - round({role} / {step})) < 0.01 AND abs({role}) > {step / 2}"


def ratio_votes(con: duckdb.DuckDBPyConnection, sample: str) -> dict[str, Votes]:
    """Votes per file from the ratio test.

    ``sample`` names a table with file, key, time_us, latitude, longitude and all unit roles (null if absent), holding
    complete tracks of some aircraft.
    """
    speeds = {(unit,): 1 / factor("groundspeed", unit) for unit in CHOICES["groundspeed"]}
    climbs = {
        (alt, rate): factor("altitude", alt) / factor("vertical_rate", rate)
        for alt, rate in product(CHOICES["altitude"], CHOICES["vertical_rate"])
    }
    # Pressure and satellite altitude differ by little at height, so their ratio shows whether their units are the same.
    pairs = {
        (alt, geo): factor("altitude", alt) / factor("geoaltitude", geo)
        for alt, geo in (("m", "ft"), ("ft", "m"))
    }
    tests = [("speed", units, ratio, 0.12) for units, ratio in speeds.items()]
    tests += [("climb", units, ratio, 0.25) for units, ratio in climbs.items()]
    tests += [("geo", units, ratio, 0.12) for units, ratio in pairs.items()] + [("geo", ("same",), 1.0, 0.12)]
    counts = ", ".join(
        f"count(*) FILTER (n_{name} >= {MIN_MOVES} AND abs({name} / {ratio} - 1) < {tolerance})"
        for name, _, ratio, tolerance in tests
    )
    rows = con.execute(
        f"""
        WITH slots AS (
            SELECT file, key, time_us // {MOVE_S * 1_000_000} AS slot, min(time_us) AS t,
                arg_min(latitude, time_us) AS lat, arg_min(longitude, time_us) AS lon,
                arg_min(altitude, time_us) AS alt, arg_min(geoaltitude, time_us) AS geo,
                avg(groundspeed) AS gs, avg(vertical_rate) AS vr
            FROM {sample} WHERE latitude IS NOT NULL AND longitude IS NOT NULL AND time_us IS NOT NULL
            GROUP BY ALL
        ), pairs AS (
            SELECT *, (lead(t) OVER track - t) / 1e6 AS dt, lead(alt) OVER track - alt AS climbed,
                lead(lat) OVER track AS lat2, lead(lon) OVER track AS lon2
            FROM slots WINDOW track AS (PARTITION BY file, key ORDER BY slot)
        ), moves AS (
            SELECT *, 12742017.6 * asin(least(1, sqrt(sin(radians(lat2 - lat) / 2) ** 2
                + cos(radians(lat)) * cos(radians(lat2)) * sin(radians(lon2 - lon) / 2) ** 2))) / dt AS moved
            FROM pairs WHERE dt BETWEEN 8 AND 120
        ), aircraft AS (
            SELECT file, key,
                median(gs / moved) FILTER (moved > 25 AND gs > 0) AS speed,
                count(gs) FILTER (moved > 25 AND gs > 0) AS n_speed,
                median(vr * dt / climbed) FILTER (abs(climbed) >= 50 AND vr * climbed > 0) AS climb,
                count(*) FILTER (abs(climbed) >= 50 AND vr * climbed > 0) AS n_climb,
                median(geo / alt) FILTER (alt > 1000 AND geo > 0) AS geo,
                count(*) FILTER (alt > 1000 AND geo > 0) AS n_geo
            FROM moves GROUP BY file, key
        )
        SELECT file, {counts} FROM aircraft GROUP BY file"""
    ).fetchall()
    return _read_ratios([(name, units) for name, units, _, _ in tests], rows)


def _read_ratios(tests: list[tuple[str, tuple[str, ...]]], rows: list[tuple]) -> dict[str, Votes]:
    """Turn counts per test into votes per role. A climb ratio speaks for two roles at once."""
    roles = {
        "speed": ("groundspeed",),
        "climb": ("altitude", "vertical_rate"),
        "geo": ("altitude", "geoaltitude"),
    }
    found: dict[str, Votes] = {}
    for file, *counts in rows:
        votes: Votes = defaultdict(Counter)
        for (name, units), aircraft in zip(tests, counts, strict=True):
            if units == ("same",):
                votes["geoaltitude", "ratio"]["same"] += aircraft
            elif name == "geo":
                votes["geoaltitude", "ratio"][units[1]] += aircraft
            else:
                for role, unit in zip(roles[name], units, strict=True):
                    votes[role, "ratio"][unit] += aircraft
        found[file] = votes
    return found


def _collect(test: str, labels: list[tuple[str, str]], rows: list[tuple]) -> dict[str, Votes]:
    found: dict[str, Votes] = {}
    for file, *counts in rows:
        votes: Votes = defaultdict(Counter)
        for (role, unit), aircraft in zip(labels, counts, strict=True):
            votes[role, test][unit] += aircraft
        found[file] = votes
    return found


@dataclass(frozen=True)
class Measured:
    """What the aircraft of one file say about one role."""

    unit: str | None = None
    how: str = ""
    conflict: str = ""  # why the votes cannot be trusted


def _agree(test: str, counter: Counter) -> bool:
    """Whether the aircraft name one unit.

    Steps are exact: in 1,098 real files not one of 220,000 tracks voted wrongly, so a single other vote counts.
    Ratios suffer from bad positions; one in some 6,000 was wrong. There a single vote or a tenth is not a mixture.
    """
    others = counter.total() - max(counter.values())
    if test == "steps" or counter.total() < 3:
        return others == 0
    return others <= max(1, counter.total() / 10)


def measured_unit(role: str, votes: Votes, altitude_unit: str | None = None) -> Measured:
    """The unit the votes agree on. ``altitude_unit`` settles a satellite altitude that is in "the same unit"."""
    opinions: dict[str, str] = {}
    for test in ("steps", "ratio"):
        counter = Counter({unit: n for unit, n in votes.get((role, test), Counter()).items() if n})
        if "same" in counter:
            same = counter.pop("same")
            if altitude_unit:
                counter[altitude_unit] += same
        if not counter:
            continue
        if not _agree(test, counter):
            seen = ", ".join(f"{n} in {unit}" for unit, n in counter.most_common())
            return Measured(conflict=f"the aircraft disagree ({seen})")
        opinions[test] = counter.most_common(1)[0][0]
    if len(set(opinions.values())) > 1:
        return Measured(
            conflict=f"the steps of the values say {opinions['steps']}, the movement says {opinions['ratio']}"
        )
    if not opinions:
        return Measured()
    how = {"steps": _step_text(role, opinions.get("steps")), "ratio": _RATIO_TEXT[role]}
    return Measured(next(iter(opinions.values())), ", ".join(how[test] for test in opinions))


_RATIO_TEXT = {
    "altitude": "climb fits the vertical rate",
    "geoaltitude": "fits the pressure altitude",
    "groundspeed": "fits the speed between positions",
    "vertical_rate": "fits the climb between altitudes",
}


def _step_text(role: str, unit: str | None) -> str:
    return f"values in steps of {STEPS[role][unit]:g} {unit}" if role in STEPS and unit else ""


@dataclass(frozen=True)
class UnitChoice:
    """The unit of one role in one file. Without a unit, ``problem`` says why the user has to decide."""

    unit: str | None
    evidence: str = ""
    problem: str = ""


def choose_units(
    role: str,
    documented: Mapping[str, tuple[str, ...]],
    votes: Mapping[str, Votes],
    answer: str | None = None,
    altitude_units: Mapping[str, str | None] | None = None,
) -> dict[str, UnitChoice]:
    """The unit of ``role`` in each file of an import.

    ``documented`` gives per file the units the profile allows: one is a documented unit, several are possibilities,
    none means unknown. ``answer`` is the user's own setting. A file that is too small to measure takes the unit all
    other files of the same layout were measured in; it is not guessed on its own.
    """
    measured = {
        file: measured_unit(role, votes.get(file, {}), (altitude_units or {}).get(file))
        for file in documented
    }
    if answer:
        return {file: _answered(answer, seen) for file, seen in measured.items()}
    choices = {}
    for file, units in documented.items():
        siblings = {measured[other].unit for other in documented if documented[other] == units} - {None}
        choices[file] = _choose(units, measured[file], siblings)
    return choices


def _answered(answer: str, seen: Measured) -> UnitChoice:
    if seen.unit and seen.unit != answer:
        return UnitChoice(answer, f"set by you, although the values look like {seen.unit}: {seen.how}")
    return UnitChoice(answer, f"set by you; {seen.how}" if seen.unit else "set by you")


def _choose(units: tuple[str, ...], seen: Measured, siblings: set[str]) -> UnitChoice:
    if seen.conflict:
        return UnitChoice(None, problem=seen.conflict)
    is_documented = len(units) == 1
    if seen.unit is None:
        if is_documented:
            return UnitChoice(units[0], "documented; too few or too even values to check it")
        if len(siblings) == 1:
            return UnitChoice(
                next(iter(siblings)), "as in the other files; too few or too even values to check it"
            )
        return UnitChoice(None, problem="there are too few or too even values to measure it")
    if units and seen.unit not in units:
        return UnitChoice(
            None,
            problem=f"documented is {' or '.join(units)}, but the values look like {seen.unit}: {seen.how}",
        )
    return UnitChoice(seen.unit, f"{'documented and ' if is_documented else ''}measured: {seen.how}")
