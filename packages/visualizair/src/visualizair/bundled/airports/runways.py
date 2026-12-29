"""The runway of each landing and take-off.

Every movement that ``movements`` finds is compared with all runways of its airport, each in both directions. Two kinds of
evidence count: points on the runway itself, and points in the air in line with it. If two runways fit nearly as well, the
movement gets none: a missing runway can be counted, a wrong one cannot.
"""

import pyarrow as pa

import visualizair as vz

from .movements import FOUND, RULES

# Each threshold was chosen by looking at real days: landings and take-offs with points on the runway, of which those near
# the airport were taken away again.
RUNWAY_RULES = {
    # Points this long before a landing and after it, and the other way round for a take-off. The time of a movement is the
    # first or last contact near the ground.
    "way_s": 200,
    # Only points in the direction of the runway count, and not those of aircraft that taxi.
    "aligned_deg": 15,
    "taxi_ms": 15,
    # On the runway: half its width and this much beside it, for positions are only good to about 30 m.
    "beside_m": 30,
    "narrowest_m": 30,
    # Somebody can taxi along a runway to its other end. The direction in which he was fastest is the right one.
    "fast_share": 0.8,
    # Slower than this he may also have taxied along a runway that he crossed or turned onto. Then being on it is no proof
    # if he came down, or climbed, in line with another one and not with this.
    "no_taxi_ms": 30,
    # In line with it: up to this far from the runway, and so near to the line through its middle, on average. After a
    # take-off many turn early, and then can fly along the line of another runway, so there it must be nearer.
    "reach_m": 7000,
    "line_m": 50,
    "line_landing": 0.03,
    "line_take_off_m": 40,
    "line_take_off": 0.01,
    # What another runway may be off and still be possible.
    "loose_m": 60,
    "loose": 0.2,
    # And so high at most: 150 m and this share of the way. An approach has 5 %, a climb seldom more than 20 %.
    "steep_landing": 0.1,
    "steep_take_off": 0.25,
    # So many points in line are needed, the last one this near to the end of what was seen in the air.
    "points": 3,
    "until_end_s": 20,
    # Where no other runway points into a similar direction, one point this near to it is enough. Many turn right after
    # their take-off, and were not seen before.
    "similar_deg": 45,
    "one_point_m": 1500,
    # Another runway must be this many times as far off, and this much further.
    "clear_share": 0.5,
    "clear_m": 20,
}

RUNWAYS = """
    moves AS MATERIALIZED (
        SELECT row_number() OVER () AS move, * FROM found WHERE evidence IN ('observed', 'inferred') AND movement <> $touch
    ), directions AS (
        -- One list for each airport: a join with single runways would be slow at an airport with very many movements,
        -- because DuckDB cannot know how many there are.
        SELECT airport, list(direction) AS list FROM (
            SELECT airport, struct_pack(runway, heading, latitude, longitude, elevation_m, length_m,
                alone := NOT EXISTS (
                    FROM runways other WHERE other.airport = runways.airport AND other.runway <> runways.runway
                        AND abs((other.heading - runways.heading + 540) % 360 - 180) < $similar_deg
                ),
                to_east := sin(radians(heading)), to_north := cos(radians(heading)),
                half_m := greatest(coalesce(width_m, 0), $narrowest_m) / 2 + $beside_m) AS direction
            FROM runways WHERE heading IS NOT NULL
        ) GROUP BY airport
    ), passes AS (
        -- "nearer" grows towards the runway: a landing is looked at forwards in time, a take-off backwards.
        SELECT move, airport, movement = 'arrival' AS lands, epoch(timestamp) AS second,
            CASE WHEN lands THEN second ELSE -second END AS nearer,
            latitude, longitude, altitude_m, grounded, groundspeed_ms, track
        FROM moves JOIN rows ON rows.flight_id = moves.flight_id
            AND epoch_us(timestamp) - epoch_us(time) BETWEEN -$way_s * 1000000 AND $way_s * 1000000
    ), frame AS (
        -- Seen along the runway: how far beyond its beginning, how far beside its middle, and how far outside of it in the
        -- direction from which a landing comes or to which a take-off goes.
        SELECT * EXCLUDE direction, direction.runway AS runway, direction.heading AS heading, direction.alone AS alone,
            direction.half_m AS half_m, direction.length_m AS length_m,
            (longitude - direction.longitude) * cos(radians(direction.latitude)) * 111195 AS east,
            (latitude - direction.latitude) * 111195 AS north,
            east * direction.to_east + north * direction.to_north AS along,
            abs(east * direction.to_north - north * direction.to_east) AS off_m,
            CASE WHEN lands THEN -along ELSE along - length_m END AS out_m,
            altitude_m - direction.elevation_m AS height_m
        FROM (SELECT passes.*, unnest(list) AS direction FROM passes JOIN directions USING (airport))
        WHERE out_m BETWEEN -length_m AND $reach_m AND off_m <= $loose_m + $loose * greatest(out_m, 0)
            AND (grounded OR height_m IS NULL OR height_m < $near_ground_m
                + CASE WHEN lands THEN $steep_landing * greatest(out_m, 0) ELSE $steep_take_off * (out_m + length_m) END)
    ), fitting AS (
        -- Where strips lie side by side, a point over several of them is on the one whose middle is nearest.
        SELECT *, out_m <= 0 AND off_m <= half_m AND (grounded OR height_m < $near_ground_m) AS over_runway,
            over_runway AND off_m = min(off_m) OVER (PARTITION BY move, second) AS on_runway
        FROM (
            -- Some sources send neither speed nor course.
            SELECT *, lag(latitude) OVER way AS latitude0, lag(longitude) OVER way AS longitude0,
                coalesce(groundspeed_ms, distance_m(latitude0, longitude0, latitude, longitude)
                    / (second - lag(second) OVER way)) AS speed_ms,
                coalesce(track, course_deg(latitude0, longitude0, latitude, longitude)) AS course
            FROM frame WINDOW way AS (PARTITION BY move, runway ORDER BY second)
        )
        WHERE speed_ms >= $taxi_ms AND abs((course - heading + 540) % 360 - 180) <= $aligned_deg
    ), fits AS (
        SELECT move, any_value(lands) AS lands, runway,
            count(*) FILTER (on_runway) >= 2 AS seen_on,
            max(speed_ms) FILTER (on_runway) AS fast_ms,
            avg(off_m) FILTER (on_runway) AS on_off_m,
            -- The points in the air that are nearest to the runway: of a landing the last 8, of a take-off the first 4.
            count(*) FILTER (NOT over_runway) >= $points AS seen_in_line,
            coalesce(any_value(alone) AND min(out_m) < $one_point_m, false) AS only_one,
            avg(off_m) FILTER (NOT over_runway AND place <= CASE WHEN lands THEN 8 ELSE 4 END) AS line_off_m,
            avg(out_m) FILTER (NOT over_runway AND place <= CASE WHEN lands THEN 8 ELSE 4 END) AS line_out_m,
            max(nearer) AS nearest
        FROM (SELECT *, row_number() OVER (PARTITION BY move, runway, over_runway ORDER BY nearer DESC) AS place FROM fitting)
        GROUP BY move, runway
    ), last_in_air AS (
        SELECT move, max(nearer) AS nearest FROM passes WHERE NOT grounded GROUP BY move
    ), scores AS (
        SELECT fits.*, coalesce(CASE WHEN seen_on THEN on_off_m END, line_off_m, on_off_m) AS score,
            coalesce(fits.nearest >= last_in_air.nearest - $until_end_s
                AND (only_one OR seen_in_line AND line_off_m <= CASE WHEN lands
                    THEN $line_m + $line_landing * greatest(line_out_m, 0)
                    ELSE $line_take_off_m + $line_take_off * greatest(line_out_m, 0) END), false) AS in_line,
            in_line AND line_off_m IS NOT NULL AS flown,
            coalesce(seen_on AND fast_ms >= $fast_share * max(fast_ms) FILTER (seen_on) OVER (PARTITION BY move)
                AND (fast_ms >= $no_taxi_ms OR flown OR NOT bool_or(flown) OVER (PARTITION BY move)), false) AS sure,
            sure OR in_line AS fits_well
        FROM fits LEFT JOIN last_in_air USING (move)
        WHERE seen_on OR seen_in_line OR only_one
    ), chosen AS (
        SELECT move, runway, sure FROM (
            SELECT *, row_number() OVER ranked AS rank, lead(score) OVER ranked AS next_score, lead(sure) OVER ranked AS next_sure
            FROM scores WINDOW ranked AS (PARTITION BY move ORDER BY sure DESC, score)
        )
        WHERE rank = 1 AND fits_well AND (next_score IS NULL OR sure AND NOT next_sure
            OR score <= $clear_share * next_score AND next_score - score >= $clear_m)
    ), clocks AS (
        -- Over the threshold: between two points, or as far from the nearest one as the speed says.
        -- Lift-off: where the height begins to rise, reckoned back from the first point above that at 10 m/s. "On the
        -- ground" is no help, because many transponders end it at a certain speed, long before.
        -- In a circuit the laps before and after are near too: behind is the first point after ahead, and the end of the
        -- roll that before the climb, or a little later because heights can be wrong.
        SELECT move, arg_max((second, along, speed_ms), second) FILTER (along < 0) AS ahead,
            arg_min((second, along, speed_ms), second)
                FILTER (along >= 0 AND (last_ahead IS NULL OR second > last_ahead)) AS behind,
            max(second) FILTER (is_low AND (first_high IS NULL OR second < first_high + $same_contact_s)) AS rolling,
            arg_min((second, height_m - level_m), second) FILTER (is_high) AS climbing
        FROM (
            SELECT *, on_runway AND (grounded OR height_m <= level_m + 10) AS is_low,
                NOT grounded AND height_m > level_m + 10 AS is_high,
                max(second) FILTER (along < 0) OVER (PARTITION BY move) AS last_ahead,
                min(second) FILTER (is_high) OVER (PARTITION BY move) AS first_high
            FROM (
                SELECT *, coalesce(
                    min(height_m) FILTER (on_runway AND NOT grounded AND height_m < 60) OVER (PARTITION BY move), 0) AS level_m
                FROM fitting JOIN chosen USING (move, runway)
            )
        ) GROUP BY move
    )
    SELECT flight_id, CASE movement WHEN 'arrival' THEN 'landing' ELSE 'take-off' END AS movement, airport, runway, sure,
        CASE WHEN runway IS NULL THEN epoch(time) WHEN movement = 'departure' THEN
            coalesce(greatest(climbing[1] - least(climbing[2] / 10, 60), rolling), epoch(time))
            WHEN ahead IS NULL THEN behind[1] - behind[2] / behind[3]
            WHEN behind IS NULL THEN ahead[1] - ahead[2] / ahead[3]
            ELSE ahead[1] - (behind[1] - ahead[1]) * ahead[2] / (behind[2] - ahead[2]) END AS second
    FROM moves LEFT JOIN chosen USING (move) LEFT JOIN clocks USING (move)"""


def find_runways(ctx: vz.Context) -> pa.Table:
    """Every arrival and departure, with ``runway`` null where none is clear.

    ``second`` since 1970: over the threshold, or lift-off; without a runway the first or last contact near the ground.
    """
    parameters = {**RULES, **RUNWAY_RULES, "touch": "touch-and-go or low pass"}
    return ctx.sql(f"WITH {FOUND}, {RUNWAYS}", **parameters).to_arrow_table()
