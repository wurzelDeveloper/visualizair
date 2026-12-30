"""Part of the third step: cut a flight where the aircraft landed, stayed on the ground and departed again.

No airport is asked, because many fields and all places where helicopters land are in no list, and because the lists of two
imports may differ. What counts is only how the aircraft moved: it came down, rested, and climbed again. A landing without a
stay on the ground, a low pass and a go-around stay within their flight. When in doubt nothing is cut, because two flights in
one are easier to see and to correct than a flight that was torn apart.
"""

from __future__ import annotations

from collections.abc import Sequence

import duckdb

from ..sources.base import ImportOptions
from ..sql import METRES_PER_DEGREE, drop_tables

# The numbers were found with a month around one large airport, where hardly anything is received on the ground, and with a day
# over a whole country, where the ground is received at large airports. They start from ``RULES`` in
# ``bundled/airports/movements.py``, which knows the airports. ``stopped_s`` is 240 s there, but counts from the approach to the
# climb. The default of ``stop_s`` is 120 s, because it counts only what is left without the way: there both recordings have
# the fewest cases, between touch-and-goes of less than a minute and stops of mostly four minutes and more. ``near_ground_m``
# cannot be used at all: nobody knows here how high the ground is, so descent, climb and the lowest rows nearby replace it.

#: Faster rows without an on-ground flag are flying. ``stopped_ms`` is 10 m/s there, but here the question is the opposite one:
#: from when on is it no stop. Touch-and-goes stay faster than 15 m/s, and so does nearly everything with wings.
FLYING_MS = 15.0
#: Slower than this for a moment is no reason to expect a long way: approach and climb of a slow aircraft.
SLOWEST_WAY_MS = 20.0
#: Between two rows an aircraft stands if it is slower than this and did not move further than its position is wrong.
STANDING_MS = 3.0
POSITION_ERROR_M = 10.0
#: Seen without an on-ground flag, it only stands on the ground if neither its place nor its height change by more than this.
#: One step of 25 ft is 7.6 m. A helicopter that hovers drifts further, or does not keep its height so well.
STILL_WIDE_M = 60.0
STILL_HIGH_M = 8.0
#: The pressure of the air changes too: in stormy weather by this much per second, which is 25 m in an hour.
DRIFT_MS = 0.007
#: With an on-ground flag it may also taxi all the time, for example back to the beginning of the runway, as long as it is not
#: faster than ``FLYING_MS`` and its height, if there is one, changes by less than this. Gliders and helicopters that send the
#: flag in slow flight climb and sink more.
TAXI_HIGH_M = 15.0
#: How long before and after the stop its descent and its climb may lie. At a large airport the way to the gate takes long, but
#: nobody taxied in a gap in which nobody saw the ground: there the flight itself has to be near.
LOOK_S = 1200.0
LOOK_FROM_GAP_S = 600.0
#: It came down from at least this much higher, and climbed as much. Circuits are flown 200 to 300 m above the ground, and the
#: last row is received up to 150 m above it. With an on-ground flag and a standstill there is no doubt about the landing, only
#: whether it was a flight and not a hop.
RISE_M = 100.0
RISE_FROM_GROUND_M = 50.0
#: Nobody has seen the ground in a gap. The further apart its ends are, the less it proves, so the more height is asked for:
#: this share of the distance, about the slope of an approach. Beyond ``GAP_WIDE_M`` it proves nothing.
GAP_SLOPE = 0.05
GAP_WIDE_M = 6000.0
#: It was still sinking when it was lost, by this much in the last two minutes, and climbing when it was found again.
TREND_M = 20.0
TREND_S = 120.0
#: It was lost and found at about the same height above the same field, and not as fast as a jet that crosses.
GAP_STEP_M = 200.0
GAP_FAST_MS = 90.0
#: Somebody who flew lower than this near the same place, in the same stretch, had probably not landed. This is how a
#: helicopter that hovers above its landing place, or a glider between two climbs, is told from one on the ground.
ABOVE_LOWEST_M = 100.0
NEARBY_M = 5000.0
#: A standstill is cut in its middle, unless there is a hole in it of at least this length.
HOLE_S = 60.0

_TABLES = ("pauses", "around", "rests", "stays", "stops")


def cut_at_stops(con: duckdb.DuckDBPyConnection, options: ImportOptions, settled: Sequence[int] = ()) -> None:
    """Give the rows of ``flown`` after a stop a ``sequence`` of their own, with the ``rule`` 'stop'.

    A stop has to separate two pieces of flight by ``stop_s``. For somebody who was seen on the ground this is the time from the
    last row in flight to the next one. In a gap it is the time that is left when the way between its ends has been flown:
    a touch-and-go without reception takes a minute, too, but needs all of it.

    Stretches with a flight key are left alone, and so are the input groups ``settled``: somebody has already said what a
    flight is. Nothing outside of a stretch counts, or the flights of a day would depend on what else is imported.
    """
    if not options.stop_s:
        return
    _pauses(con, options.stop_s, settled)
    if con.execute("SELECT count(*) FROM pauses").fetchall()[0][0]:
        _rows_around(con)
        _rests(con, options.stop_s)
        _stays(con)
        _apply(con)
    drop_tables(con, _TABLES)


def _height(column: str) -> str:
    """An altitude of 0 on the ground is none: many sources write it wherever the airfield is."""
    return f"CASE WHEN flown.on_ground IS TRUE AND kept.{column} = 0 THEN NULL ELSE kept.{column} END"


def _pauses(con: duckdb.DuckDBPyConnection, stop_s: float, settled: Sequence[int]) -> None:
    """The times between two rows in flight in which nothing flew, if they are long enough.

    So whatever happens before the first and after the last row in flight is never looked at: taxiing, waiting, parking.
    """
    unsettled = f"AND input_group NOT IN ({', '.join(map(str, settled))})" if settled else ""
    con.execute(f"""
        CREATE TEMP TABLE pauses AS
        WITH flying AS (
            SELECT row, track_key, sequence, timestamp,
                coalesce(groundspeed_ms, CASE WHEN dt_s BETWEEN 0.5 AND 60 THEN distance / dt_s END) AS speed
            FROM flown WHERE flight_key IS NULL AND on_ground IS NOT TRUE AND speed > {FLYING_MS} {unsettled}
        ), steps AS (
            SELECT row AS back, timestamp AS back_at, lag(row) OVER so_far AS "left", lag(timestamp) OVER so_far AS left_at,
                least(speed, lag(speed) OVER so_far) AS speed
            FROM flying WINDOW so_far AS (PARTITION BY track_key, sequence ORDER BY timestamp)
        )
        SELECT row_number() OVER (ORDER BY flown.track_key, back_at) AS pause, flown.track_key, sequence, left_at, back_at
        FROM (SELECT * FROM steps WHERE epoch(back_at - left_at) >= {stop_s!r}) steps
            JOIN flown ON flown.row = back JOIN kept ON kept.row = "left"
        WHERE epoch(back_at - left_at) - distance_m(flown.latitude, flown.longitude, kept.latitude, kept.longitude)
            / greatest(speed, {SLOWEST_WAY_MS}) >= {stop_s!r}""")


def _rows_around(con: duckdb.DuckDBPyConnection) -> None:
    """The rows of each pause, and those shortly before and after it. A row can belong to several pauses.

    ``height`` is the pressure altitude, or that of satellites if there is no other one at all: the two differ by up to
    several hundred metres, and going from one to the other must not look like a climb.
    """
    con.execute(f"""
        CREATE TEMP TABLE around AS
        WITH rows AS (
            SELECT pause, left_at, back_at, row, flown.track_key, flown.sequence, flown.timestamp, flown.latitude,
                flown.longitude, flown.groundspeed_ms, flown.on_ground, dt_s, distance,
                CASE WHEN wrong_altitudes.row IS NULL THEN {_height("altitude_m")} END AS pressure_m,
                CASE WHEN wrong_altitudes.row IS NULL THEN {_height("geoaltitude_m")} END AS satellite_m
            FROM pauses JOIN flown USING (track_key, sequence) JOIN kept USING (row)
                LEFT JOIN wrong_altitudes USING (row)
            WHERE flown.timestamp BETWEEN left_at - INTERVAL {LOOK_S} seconds AND back_at + INTERVAL {LOOK_S} seconds
        )
        SELECT * EXCLUDE (pressure_m, satellite_m),
            count(pressure_m) OVER (PARTITION BY pause) = 0 AS by_satellite,
            CASE WHEN by_satellite THEN satellite_m ELSE pressure_m END AS height
        FROM rows""")


def _rests(con: duckdb.DuckDBPyConnection, stop_s: float) -> None:
    """For each pause, what looks like time on the ground: ``from_time`` to ``to_time``, and by which ``evidence``.

    'ground': the source says "on the ground", and the aircraft was seen standing for at least half of ``stop_s``; the flag
    alone proves little, because gliders and helicopters send it in slow flight. 'still': no flag, but it stood for
    ``stop_s``, at one height or without any, and each time without moving. 'taxi': it hardly stood, but for ``stop_s`` it
    was on the ground, slow and level. 'gap': nothing was received for much longer than the way needs.
    The rest itself is the longest standstill, without one the taxiing, or the gap if that is longer.
    """
    con.execute(f"""
        CREATE TEMP TABLE rests AS
        WITH steps AS (
            SELECT *, lag(timestamp) OVER so_far AS since, lag(groundspeed_ms) OVER so_far AS speed_before,
                on_ground AND lag(on_ground) OVER so_far AND dt_s <= {HOLE_S} AND distance <= {FLYING_MS} * dt_s
                    AND coalesce(greatest(groundspeed_ms, speed_before), 0) <= {FLYING_MS} AS taxis,
                lag({{'latitude': latitude, 'longitude': longitude, 'height': height}}) OVER so_far AS origin,
                coalesce(groundspeed_ms, 0) < {STANDING_MS} AND coalesce(speed_before, 0) < {STANDING_MS}
                    AND distance < {STANDING_MS} * dt_s + {POSITION_ERROR_M} AS stands
            FROM around WINDOW so_far AS (PARTITION BY pause ORDER BY timestamp)
        ), inside AS (
            SELECT *, count(*) FILTER (stands IS NOT TRUE) OVER (PARTITION BY pause ORDER BY timestamp) AS run,
                dt_s - distance / greatest(least(groundspeed_ms, speed_before), {SLOWEST_WAY_MS}) AS left_s
            FROM steps WHERE since >= left_at AND timestamp <= back_at
        ), runs AS (
            SELECT pause, sum(dt_s) AS seconds, min(since) AS from_time, max(timestamp) AS to_time,
                -- With the place and height where it begins: one long step is a run of its own.
                least(min(height), min(origin.height)) AS lowest, greatest(max(height), max(origin.height)) AS highest,
                distance_m(least(min(latitude), min(origin.latitude)), least(min(longitude), min(origin.longitude)),
                    greatest(max(latitude), max(origin.latitude)), greatest(max(longitude), max(origin.longitude)))
                    < {STILL_WIDE_M} AS in_place
            FROM inside WHERE stands GROUP BY pause, run
        ), standing AS (
            SELECT pause, arg_max(runs, seconds) AS stand, sum(seconds) AS seconds,
                coalesce(sum(seconds) FILTER (in_place) >= {stop_s!r}
                    AND coalesce(max(highest) FILTER (in_place) - min(lowest) FILTER (in_place), 0)
                        < {STILL_HIGH_M} + {DRIFT_MS} * sum(seconds) FILTER (in_place), false) AS still
            FROM runs GROUP BY pause
        ), gaps AS (
            SELECT pause, bool_or(on_ground) AS on_ground, max(left_s) AS left_s,
                arg_max({{'seconds': dt_s, 'from_time': since, 'to_time': timestamp, 'wide_m': distance,
                          'fast_ms': greatest(groundspeed_ms, speed_before)}}, left_s) AS gap,
                {{'from_time': min(since) FILTER (taxis), 'to_time': max(timestamp) FILTER (taxis)}} AS taxi,
                coalesce(sum(dt_s) FILTER (taxis) >= {stop_s!r}
                    AND coalesce(max(height) FILTER (taxis) - min(height) FILTER (taxis), 0) < {TAXI_HIGH_M}, false) AS taxied
            FROM inside GROUP BY pause
        ), found AS (
            SELECT pauses.*, gap, coalesce(stand, taxi) AS stand, coalesce(still, false) AS still, taxied,
                coalesce(on_ground AND seconds >= {stop_s!r} / 2, false) AS grounded,
                left_s >= {stop_s!r} AND gap.wide_m < {GAP_WIDE_M} AND coalesce(gap.fast_ms, 0) < {GAP_FAST_MS} AS lost
            FROM pauses JOIN gaps USING (pause) LEFT JOIN standing USING (pause)
        )
        SELECT pause, track_key, sequence, left_at, back_at,
            CASE WHEN grounded THEN 'ground' WHEN still THEN 'still' WHEN taxied THEN 'taxi' ELSE 'gap' END AS evidence,
            unnest(CASE WHEN lost AND (evidence = 'gap' OR gap.seconds > stand.seconds)
                THEN {{'from_time': gap.from_time, 'to_time': gap.to_time}}
                ELSE {{'from_time': stand.from_time, 'to_time': stand.to_time}} END),
            CASE evidence WHEN 'still' THEN {RISE_M} WHEN 'gap' THEN greatest({RISE_M}, {GAP_SLOPE} * gap.wide_m)
                ELSE {RISE_FROM_GROUND_M} END AS rise_m
        FROM found WHERE grounded OR still OR taxied OR lost""")


def _stays(con: duckdb.DuckDBPyConnection) -> None:
    """Rests without a flight between them are one stay on the ground: somebody may taxi fast, or hop over to the fuel.

    Two gaps are never joined: an aircraft that is seen flying between them at the same height is only received badly.
    A stay is a stop if the aircraft came down before it and climbed after it. It is cut in its longest rest.
    """
    con.execute(f"""
        CREATE TEMP TABLE stays AS
        WITH neighbours AS (
            SELECT *, lag(to_time) OVER so_far AS to_before, lead(from_time) OVER so_far AS from_after
            FROM rests WINDOW so_far AS (PARTITION BY track_key, sequence ORDER BY from_time)
        ), sides AS (
            -- The height at both ends of the rest, and the greatest one between it and the neighbours.
            SELECT pause,
                arg_max(height, timestamp) FILTER (is_before) AS down_m,
                max(height) FILTER (is_before AND is_near AND timestamp >= coalesce(to_before, timestamp)) AS above_before_m,
                max(height) FILTER (is_before AND timestamp >= left_at - INTERVAL {TREND_S} seconds) AS sinking_from_m,
                arg_min(height, timestamp) FILTER (is_after) AS up_m,
                max(height) FILTER (is_after AND is_near AND timestamp <= coalesce(from_after, timestamp)) AS above_after_m,
                max(height) FILTER (is_after AND timestamp <= back_at + INTERVAL {TREND_S} seconds) AS climbing_to_m,
                bool_or(timestamp >= from_after) AS near_next
            FROM (
                SELECT rests.*, around.timestamp, height, timestamp <= rests.from_time AS is_before,
                    timestamp >= rests.to_time AS is_after,
                    evidence <> 'gap' OR timestamp BETWEEN rests.left_at - INTERVAL {LOOK_FROM_GAP_S} seconds
                        AND rests.back_at + INTERVAL {LOOK_FROM_GAP_S} seconds AS is_near
                FROM neighbours rests JOIN around USING (pause)
            ) GROUP BY pause
        ), chained AS (
            SELECT rests.*, sides.* EXCLUDE (pause, near_next),
                -- Whether a new stay begins here: there is no rest shortly before, or there was a flight since then, or it
                -- cannot be told, because both are gaps.
                coalesce(NOT lag(near_next) OVER so_far OR (evidence = 'gap' AND lag(evidence) OVER so_far = 'gap')
                    OR lag(above_after_m - least(up_m, down_m)) OVER so_far >= {RISE_FROM_GROUND_M}, true) AS is_new
            FROM rests JOIN sides USING (pause)
            WINDOW so_far AS (PARTITION BY track_key, sequence ORDER BY from_time)
        ), numbered AS (
            SELECT *, sum(is_new::INTEGER) OVER (ORDER BY track_key, sequence, from_time) AS stay FROM chained
        ), whole AS (
            SELECT stay, any_value(track_key) AS track_key, any_value(sequence) AS sequence,
                arg_min(down_m, from_time) AS down_m, arg_max(up_m, from_time) AS up_m,
                arg_min(above_before_m - down_m, from_time) AS sank_m,
                arg_max(above_after_m - up_m, from_time) AS climbed_m,
                arg_min(sinking_from_m - down_m, from_time) AS sinking_m,
                arg_max(climbing_to_m - up_m, from_time) AS climbing_m,
                arg_max({{'pause': pause, 'evidence': evidence, 'from_time': from_time, 'to_time': to_time, 'rise_m': rise_m}},
                    to_time - from_time) AS longest
            FROM numbered GROUP BY stay
        )
        SELECT stay, track_key, sequence, least(down_m, up_m) AS height, unnest(longest) FROM whole
        WHERE sank_m >= longest.rise_m AND climbed_m >= longest.rise_m
            AND (longest.evidence <> 'gap' OR sinking_m >= {TREND_M} AND climbing_m >= {TREND_M}
                AND abs(up_m - down_m) <= {GAP_STEP_M})""")


def _apply(con: duckdb.DuckDBPyConnection) -> None:
    """Take away the stays above ground, find the row before which each of the others is cut, and number the rows anew."""
    con.execute(f"""
        CREATE TEMP TABLE stops AS
        WITH places AS (
            SELECT stay, stays.track_key, stays.sequence, evidence, any_value(height) AS height, any_value(by_satellite) AS by_satellite,
                arg_min(around.latitude, around.timestamp) AS latitude,
                arg_min(around.longitude, around.timestamp) AS longitude,
                -- The longest hole, or else the step in the middle.
                arg_max(row, CASE WHEN dt_s >= {HOLE_S} THEN dt_s
                    ELSE -abs(epoch(around.timestamp - from_time) - epoch(to_time - from_time) / 2) END) AS row
            FROM stays JOIN (SELECT * EXCLUDE (height) FROM around) around USING (pause)
            WHERE around.timestamp > from_time AND around.timestamp <= to_time
            GROUP BY ALL
        ), lower AS (
            SELECT DISTINCT stay
            FROM places JOIN flown USING (track_key, sequence) JOIN kept ON kept.row = flown.row
                LEFT JOIN wrong_altitudes ON wrong_altitudes.row = flown.row
            -- Somebody who was seen standing with an on-ground flag has landed, whatever lies below in the valley.
            WHERE evidence <> 'ground' AND wrong_altitudes.row IS NULL
                AND CASE WHEN by_satellite THEN {_height("geoaltitude_m")} ELSE {_height("altitude_m")} END
                    < height - {ABOVE_LOWEST_M}
                -- A square is near enough, and much faster than the distance.
                AND abs(flown.latitude - places.latitude) < {NEARBY_M / METRES_PER_DEGREE}
                AND abs((flown.longitude - places.longitude + 540) % 360 - 180) * cos(radians(places.latitude))
                    < {NEARBY_M / METRES_PER_DEGREE}
        )
        SELECT flown.row, flown.track_key, flown.timestamp AS from_time,
            lead(flown.timestamp) OVER so_far AS until, row_number() OVER so_far AS number
        FROM (SELECT DISTINCT row FROM places ANTI JOIN lower USING (stay)) JOIN flown USING (row)
        WINDOW so_far AS (PARTITION BY flown.track_key ORDER BY flown.timestamp)""")
    con.execute("""
        UPDATE flown SET sequence = sequence + stops.number FROM stops
        WHERE flown.track_key = stops.track_key AND flown.timestamp >= stops.from_time
            AND (stops.until IS NULL OR flown.timestamp < stops.until)""")
    con.execute("UPDATE flown SET rule = 'stop' FROM stops WHERE flown.row = stops.row")
