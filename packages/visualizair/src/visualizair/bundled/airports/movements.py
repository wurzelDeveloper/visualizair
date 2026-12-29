"""Which flights land and take off where: for the analysis of the movements, and for the runways of each flight."""

import pyarrow as pa

import visualizair as vz

# The rules. Each threshold was chosen by looking at a real day over Germany and a real month around Hamburg.
RULES = {
    # Near the ground: the source says "on the ground", or the height above the airport is below this. Heights are only
    # good to about 50 m, because the altitude of GPS refers to an ellipsoid and not to the sea. For the few airfields
    # without a known elevation only the first counts.
    "near_ground_m": 150,
    # At the airport: this near to its reference point. The aprons of Frankfurt are 3.4 km away from it, and at 150 m an
    # approach is still 3 km from the runway. For an airfield within the reach of a larger airport, the nearer one in
    # proportion to its reach is taken.
    "large_m": 5000,
    "medium_m": 3500,
    "small_m": 2500,
    # A heliport is only where a helicopter is slower than "stopped_ms" and still in the air, this near to it. Then it is
    # no movement of the airport around it: hospitals lie within the reach of many airports.
    "heliport_m": 500,
    # Some aircraft say "on the ground" while they cruise.
    "fastest_on_ground_ms": 100,
    # Height is not exact, so an aircraft can seem to rise above the limit for a moment. A circuit takes longer than this.
    "same_contact_s": 60,
    # Somebody who flies on after being near the ground has stopped there if he got as slow as this, or was not seen to
    # leave for this long. Touch-and-goes and low passes take 30 s to 2 minutes and are not slower than 15 m/s.
    "stopped_ms": 10,
    "stopped_s": 240,
    # Barometric altitude depends on the weather, by up to 300 m. Where some aircraft also send the altitude of GPS, the
    # difference corrects the others: per hour and square of 2 degrees, from points below this height, because with the
    # height the temperature matters too. With fewer points than this in a square, the whole area counts, below 3,000 m.
    "pressure_below_m": 900,
    "pressure_points": 30,
    # A track that ends in the air is an inferred arrival if it sank in its last minute at least this fast, and if its
    # end is lower than this above the airport. Checked by cutting off tracks whose end is known: at large airports 99 of
    # 100 inferred movements were right, at the others 80 to 90. From 450 m down to small airfields it would only be 50,
    # and most aircraft in level flight fly on.
    # If nothing was received in the last minute, the point before counts, up to this long before the end.
    "tail_s": 60,
    "long_tail_s": 180,
    "sinking_ms": 1,
    "low_large_m": 600,
    "low_other_m": 300,
    # So far from the end of the track the airport can be: 25 times the height, and 3 km for the runway and a turn.
    "glide": 25,
    "glide_from_m": 3000,
    # A heliport must be this near, and the aircraft this slow. Compared with where the same helicopters start again, 95 of
    # 100 are right.
    "heliport_glide_m": 2000,
    "heliport_ms": 45,
    # Which airport? The nearest one is often wrong: from 600 m, only 40 of 100 approaches to a large airport end at the
    # nearest airfield. So the distance counts three times as much in the direction of flight as (almost) backwards, and
    # a large airport may be this many times as far away. Then it is right in 99 of 100 cases.
    "large_factor": 2.2,
    "medium_factor": 1.6,
}

# Everything about the flights is found in one query, because all of it comes from the same pass over the points.
# Whole flights are read, not scoped_points: a track cut off by the filters would look like a landing.
#
# These are the parts of a WITH clause. "found" has one row per movement and per end of a track without one, and "rows"
# the points with corrected altitudes.
FOUND = """
    fields AS (
        SELECT airport, kind, latitude, longitude, elevation_m,
            CASE kind WHEN 'large' THEN $large_m WHEN 'medium' THEN $medium_m WHEN 'small' THEN $small_m
                ELSE $heliport_m END AS reach_m,
            CASE kind WHEN 'large' THEN $large_factor WHEN 'medium' THEN $medium_factor ELSE 1 END AS factor
        FROM airports WHERE kind IN ('large', 'medium', 'small', 'heliport')
    ), tracks AS (
        SELECT flight_id, timestamp, latitude, longitude, altitude_m, geoaltitude_m, groundspeed_ms, track,
            coalesce(on_ground, false) AND coalesce(groundspeed_ms, 0) < $fastest_on_ground_ms AS grounded
        FROM points_5s WHERE flight_id IN (SELECT flight_id FROM scoped_flights WHERE kind = 'flight')
            -- In "rows", this condition would make DuckDB expect few rows and take twice the time.
            AND (grounded OR altitude_m IS NOT NULL OR geoaltitude_m IS NOT NULL)
    ), pressure AS (
        -- One row for each square, and one without row and place for the whole area.
        SELECT time_bucket(INTERVAL 1 hour, timestamp) AS hour, floor(latitude / 2) AS row, floor(longitude / 2) AS place,
            median(geoaltitude_m - altitude_m) AS correction_m,
            median(geoaltitude_m - altitude_m) FILTER (altitude_m < $pressure_below_m) AS near_m,
            count(*) FILTER (altitude_m < $pressure_below_m) >= $pressure_points AS enough
        FROM points_5s WHERE altitude_m < 3000 AND geoaltitude_m IS NOT NULL AND on_ground IS NOT TRUE
        GROUP BY GROUPING SETS ((hour, row, place), (hour))
    ), rows AS MATERIALIZED (
        SELECT tracks.* EXCLUDE (altitude_m, geoaltitude_m),
            coalesce(geoaltitude_m, altitude_m + coalesce(square.near_m, area.correction_m, 0)) AS altitude_m
        FROM tracks
        LEFT JOIN pressure square ON square.hour = time_bucket(INTERVAL 1 hour, timestamp) AND square.enough
            AND square.row = floor(latitude / 2) AND square.place = floor(longitude / 2)
        LEFT JOIN pressure area ON area.hour = time_bucket(INTERVAL 1 hour, timestamp) AND area.row IS NULL
    ), squares AS (
        -- To find them quickly: every square of 0.02 by 0.04 degrees that the reach of an airport touches.
        SELECT *, unnest(range(floor(place_low * 25)::INT, floor(place_high * 25)::INT + 1)) AS place FROM (
            SELECT *, reach_m / 111000 AS degrees, longitude - degrees / cos(radians(latitude)) AS place_low,
                longitude + degrees / cos(radians(latitude)) AS place_high,
                unnest(range(floor((latitude - degrees) * 50)::INT, floor((latitude + degrees) * 50)::INT + 1)) AS row
            FROM fields WHERE abs(latitude) < 89
        )
    ), near_ground AS MATERIALIZED (
        SELECT flight_id, timestamp, any_value(groundspeed_ms) AS groundspeed_ms, min(distance) AS nearest,
            arg_min(airport, distance) AS airport, arg_min(kind, distance) = 'heliport' AS heliport
        FROM (
            SELECT flight_id, timestamp, groundspeed_ms, airport, kind,
                distance_m(rows.latitude, rows.longitude, squares.latitude, squares.longitude) / reach_m AS distance
            FROM rows JOIN squares
            ON floor(rows.latitude * 50)::INT = row AND floor(rows.longitude * 25)::INT = place
                AND (grounded OR altitude_m - elevation_m < $near_ground_m)
                AND (kind <> 'heliport' OR NOT grounded AND groundspeed_ms < $stopped_ms)
        )
        GROUP BY flight_id, timestamp HAVING min(distance) < 1
    ), ends AS MATERIALIZED (
        SELECT flight_id, min(timestamp) AS first, max(timestamp) AS last,
            min(timestamp) FILTER (away) AS first_away, max(timestamp) FILTER (away) AS last_away
        FROM (
            SELECT flight_id, timestamp, airport IS NULL AND NOT grounded AS away
            FROM rows LEFT JOIN near_ground USING (flight_id, timestamp)
        ) GROUP BY flight_id
    ), returns AS (
        -- Where a new contact begins: after a longer pause with points away from the ground.
        SELECT DISTINCT flight_id, nearby.timestamp
        FROM rows JOIN (
            SELECT flight_id, timestamp, lag(timestamp) OVER (PARTITION BY flight_id ORDER BY timestamp) AS before
            FROM near_ground
        ) nearby USING (flight_id)
        WHERE epoch(nearby.timestamp - before) > $same_contact_s
            AND NOT grounded AND rows.timestamp > before AND rows.timestamp < nearby.timestamp
    ), contacts AS (
        -- Who was at a heliport came for it, however long the way to it led through the reach of an airport. Of two
        -- airports with as many points, mode takes the first one in the order.
        SELECT flight_id, coalesce(any_value(first_away) < min(timestamp), false) AS came,
            coalesce(any_value(last_away) > max(timestamp), false) AS left_again,
            coalesce(mode(airport ORDER BY nearest, airport) FILTER (heliport), mode(airport ORDER BY nearest, airport))
                AS airport,
            min(timestamp) AS from_time, max(timestamp) AS to_time,
            coalesce(min(groundspeed_ms) < $stopped_ms, false)
                OR epoch(max(timestamp) - min(timestamp)) >= $stopped_s AS stopped
        FROM (
            SELECT near_ground.*, count(returns.timestamp) OVER (PARTITION BY flight_id ORDER BY timestamp) AS contact
            FROM near_ground LEFT JOIN returns USING (flight_id, timestamp)
        ) JOIN ends USING (flight_id) GROUP BY flight_id, contact
    ), tails AS (
        -- The first and the last minute of flights that were not seen at an airport there. "tip" is the very first or
        -- last point, "inside" the other end of that minute: at both ends the way to the airport leads from inside to tip.
        -- A single point has no inside, and says nothing about where the way leads.
        SELECT flight_id, 'departure' AS movement, arg_min(rows, timestamp) AS tip,
            coalesce(arg_max(rows, timestamp) FILTER (after BETWEEN 1 AND $tail_s * 1000000),
                arg_min(rows, timestamp) FILTER (after > 0)) AS inside
        FROM (SELECT rows, flight_id, timestamp, epoch_us(timestamp) - epoch_us(first) AS after FROM rows JOIN ends USING (flight_id))
        WHERE after <= $long_tail_s * 1000000
            AND flight_id NOT IN (SELECT flight_id FROM contacts WHERE NOT came) GROUP BY flight_id
        UNION ALL
        SELECT flight_id, 'arrival', arg_max(rows, timestamp),
            coalesce(arg_min(rows, timestamp) FILTER (before BETWEEN 1 AND $tail_s * 1000000),
                arg_max(rows, timestamp) FILTER (before > 0))
        FROM (SELECT rows, flight_id, timestamp, epoch_us(last) - epoch_us(timestamp) AS before FROM rows JOIN ends USING (flight_id))
        WHERE before <= $long_tail_s * 1000000
            AND flight_id NOT IN (SELECT flight_id FROM contacts WHERE NOT left_again) GROUP BY flight_id
    ), reasons AS (
        SELECT tails.*, CASE movement WHEN 'arrival' THEN end_reason ELSE start_reason END AS reason,
            (inside.altitude_m - tip.altitude_m) / abs(epoch(inside.timestamp - tip.timestamp)) AS sinking_ms
        FROM tails JOIN flights USING (flight_id)
    ), choices AS (
        SELECT flight_id, movement, airport, kind, tip.altitude_m - elevation_m AS height_m,
            distance_m(tip.latitude, tip.longitude, squares.latitude, squares.longitude) AS distance,
            cos(radians(tip.latitude)) AS narrow,
            (tip.longitude - inside.longitude) * narrow AS x, tip.latitude - inside.latitude AS y,
            (squares.longitude - tip.longitude) * narrow AS to_x, squares.latitude - tip.latitude AS to_y,
            coalesce((x * to_x + y * to_y) / nullif(sqrt((x * x + y * y) * (to_x * to_x + to_y * to_y)), 0), 0) AS ahead,
            distance * (1.5 - ahead) / factor AS score
        FROM reasons JOIN (
            SELECT *, floor(latitude * 5)::INT + unnest([-1, -1, -1, 0, 0, 0, 1, 1, 1]) AS row,
                floor(longitude * 2)::INT + unnest([-1, 0, 1, -1, 0, 1, -1, 0, 1]) AS place
            FROM fields
        ) squares ON floor(tip.latitude * 5)::INT = row AND floor(tip.longitude * 2)::INT = place
        WHERE reason = 'air' AND NOT tip.grounded AND sinking_ms >= $sinking_ms
            AND height_m BETWEEN -$near_ground_m AND $low_large_m
            AND distance <= $glide_from_m + $glide * greatest(height_m, 0)
            AND (kind <> 'heliport' OR tip.groundspeed_ms < $heliport_ms AND distance < $heliport_glide_m)
    ), inferred AS (
        SELECT flight_id, movement, arg_min(airport, score) AS airport
        FROM choices GROUP BY ALL
        HAVING arg_min(height_m, score) <= CASE arg_min(kind, score) WHEN 'large' THEN $low_large_m ELSE $low_other_m END
    ), found AS (
        SELECT flight_id, airport, 'arrival' AS movement, 'observed' AS evidence, from_time AS time
        FROM contacts WHERE came AND (stopped OR NOT left_again)
        UNION ALL
        SELECT flight_id, airport, 'departure', 'observed', to_time
        FROM contacts WHERE left_again AND (stopped OR NOT came)
        UNION ALL
        SELECT flight_id, airport, 'touch-and-go or low pass', 'observed', from_time
        FROM contacts WHERE came AND left_again AND NOT stopped
        UNION ALL
        SELECT flight_id, airport, movement,
            CASE WHEN airport IS NOT NULL THEN 'inferred' WHEN tip.grounded OR reason = 'ground' THEN 'elsewhere'
                WHEN reason = 'air' THEN 'lost' ELSE 'cut' END,
            tip.timestamp
        FROM reasons LEFT JOIN inferred USING (flight_id, movement)
    )"""


def find_movements(ctx: vz.Context) -> pa.Table:
    """The movements within the filters, and the ends of tracks without one: flight_id, airport, movement, evidence, time."""
    query = f"""
        WITH {FOUND}
        FROM found WHERE EXISTS (FROM scoped_times t WHERE found.time >= t.start AND found.time < t."end")"""
    return ctx.sql(query, **RULES).to_arrow_table()
