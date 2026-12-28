"""Arrivals and departures per airport."""

from collections import Counter
from typing import Literal

import pyarrow as pa
from pydantic import BaseModel, Field

import visualizair as vz

plugin = vz.Plugin(
    id="airports", api=1, title="Airport movements", description="Arrivals and departures per airport."
)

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


class Params(BaseModel):
    airport: str = Field(
        "",
        title="Only this airport",
        description="Four letters, such as EDDF. Empty: all airports",
        max_length=10,
    )
    per: Literal["automatic", "hour", "day", "hour of the day"] = Field(
        "automatic", title="Chart per", description="Automatic: per hour up to three days, else per day"
    )


# Everything about the flights is found in one query, because all of it comes from the same pass over the points.
# Whole flights are read, not scoped_points: a track cut off by the filters would look like a landing.
FOUND = """
    WITH fields AS (
        SELECT airport, kind, latitude, longitude, elevation_m,
            CASE kind WHEN 'large' THEN $large_m WHEN 'medium' THEN $medium_m WHEN 'small' THEN $small_m
                ELSE $heliport_m END AS reach_m,
            CASE kind WHEN 'large' THEN $large_factor WHEN 'medium' THEN $medium_factor ELSE 1 END AS factor
        FROM airports WHERE kind IN ('large', 'medium', 'small', 'heliport')
    ), tracks AS (
        SELECT flight_id, timestamp, latitude, longitude, altitude_m, geoaltitude_m, groundspeed_ms,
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
        FROM tracks WHERE altitude_m < 3000 AND geoaltitude_m IS NOT NULL AND NOT grounded
        GROUP BY GROUPING SETS ((hour, row, place), (hour))
    ), rows AS MATERIALIZED (
        SELECT tracks.* EXCLUDE (altitude_m, geoaltitude_m),
            coalesce(geoaltitude_m, altitude_m + coalesce(square.near_m, area.correction_m, 0)) AS altitude_m
        FROM tracks
        LEFT JOIN pressure square ON square.hour = time_bucket(INTERVAL 1 hour, timestamp) AND square.enough
            AND square.row = floor(latitude / 2) AND square.place = floor(longitude / 2)
        LEFT JOIN pressure area ON area.hour = time_bucket(INTERVAL 1 hour, timestamp) AND area.row IS NULL
    ), near_ground AS (
        -- Airports are looked up in squares of 0.1 by 0.2 degrees, in that of the aircraft and those around it.
        SELECT flight_id, timestamp, arg_min(airport, distance) AS airport, arg_min(kind, distance) = 'heliport' AS heliport
        FROM (
            SELECT flight_id, timestamp, airport, kind,
                distance_m(rows.latitude, rows.longitude, squares.latitude, squares.longitude) / reach_m AS distance
            FROM rows JOIN (
                SELECT *, floor(latitude * 10)::INT + unnest([-1, -1, -1, 0, 0, 0, 1, 1, 1]) AS row,
                    floor(longitude * 5)::INT + unnest([-1, 0, 1, -1, 0, 1, -1, 0, 1]) AS place
                FROM fields
            ) squares ON floor(rows.latitude * 10)::INT = row AND floor(rows.longitude * 5)::INT = place
                AND (grounded OR altitude_m - elevation_m < $near_ground_m)
                AND (kind <> 'heliport' OR NOT grounded AND groundspeed_ms < $stopped_ms)
        )
        -- Not WHERE: DuckDB would then calculate the distances first, for all aircraft at every altitude.
        GROUP BY flight_id, timestamp HAVING min(distance) < 1
    ), steps AS MATERIALIZED (
        -- flown: how many points away from the ground were before. It stays the same as long as the aircraft is near it.
        SELECT rows.*, airport, heliport, airport IS NULL AND NOT grounded AS away,
            count(*) FILTER (away) OVER (PARTITION BY flight_id ORDER BY timestamp) AS flown,
            count(*) FILTER (away) OVER (PARTITION BY flight_id) AS all_flown,
            min(timestamp) OVER (PARTITION BY flight_id) AS first, max(timestamp) OVER (PARTITION BY flight_id) AS last
        FROM rows LEFT JOIN near_ground USING (flight_id, timestamp)
    ), pieces AS (
        -- Who was at a heliport came for it, however long the way to it led through the reach of an airport.
        SELECT flight_id, flown, any_value(all_flown) AS all_flown, bool_or(heliport) AS heliport, count(*) AS points,
            coalesce(mode(airport) FILTER (heliport), mode(airport)) AS airport,
            min(timestamp) AS from_time, max(timestamp) AS to_time, min(groundspeed_ms) AS slowest_ms
        FROM steps WHERE airport IS NOT NULL GROUP BY flight_id, flown
    ), numbered AS (
        SELECT *, count(*) FILTER (pause IS NULL OR pause > $same_contact_s) OVER flight AS contact
        FROM (SELECT *, epoch(from_time - lag(to_time) OVER flight) AS pause FROM pieces WINDOW flight AS (PARTITION BY flight_id ORDER BY flown))
        WINDOW flight AS (PARTITION BY flight_id ORDER BY flown)
    ), contacts AS (
        SELECT flight_id, min(flown) > 0 AS came, max(flown) < any_value(all_flown) AS left_again,
            arg_max(airport, (heliport, points)) AS airport, min(from_time) AS from_time, max(to_time) AS to_time,
            coalesce(min(slowest_ms) < $stopped_ms, false)
                OR epoch(max(to_time) - min(from_time)) >= $stopped_s AS stopped
        FROM numbered GROUP BY flight_id, contact
    ), tails AS (
        -- The first and the last minute of flights that were not seen at an airport there. "tip" is the very first or
        -- last point, "inside" the other end of that minute: at both ends the way to the airport leads from inside to tip.
        -- A single point has no inside, and says nothing about where the way leads.
        SELECT flight_id, 'departure' AS movement, arg_min(steps, timestamp) AS tip,
            coalesce(arg_max(steps, timestamp) FILTER (after BETWEEN 1 AND $tail_s * 1000000),
                arg_min(steps, timestamp) FILTER (after > 0)) AS inside
        FROM (SELECT steps, flight_id, timestamp, epoch_us(timestamp) - epoch_us(first) AS after FROM steps)
        WHERE after <= $long_tail_s * 1000000
            AND flight_id NOT IN (SELECT flight_id FROM contacts WHERE NOT came) GROUP BY flight_id
        UNION ALL
        SELECT flight_id, 'arrival', arg_max(steps, timestamp),
            coalesce(arg_min(steps, timestamp) FILTER (before BETWEEN 1 AND $tail_s * 1000000),
                arg_max(steps, timestamp) FILTER (before > 0))
        FROM (SELECT steps, flight_id, timestamp, epoch_us(last) - epoch_us(timestamp) AS before FROM steps)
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
    )
    FROM found WHERE ($start::TIMESTAMPTZ IS NULL OR time >= $start) AND ($end::TIMESTAMPTZ IS NULL OR time <= $end)"""

MOVEMENTS = """
    SELECT time, airport, movement, evidence, callsign, typecode, flight_id
    FROM found JOIN flights USING (flight_id) JOIN airports USING (airport)
    WHERE $wanted IN ('', airport, iata)
    ORDER BY time, flight_id, movement"""

AIRPORTS = """
    SELECT *, CASE WHEN total > 0 AND rank() OVER (ORDER BY total DESC) <= 30 THEN airport END AS label
    FROM (
        SELECT airport, count(*) FILTER (movement = 'arrival') AS arrivals,
            count(*) FILTER (movement = 'departure') AS departures, arrivals + departures AS total, name,
            count(*) FILTER (movement = 'arrival' AND evidence = 'observed') AS arrivals_observed,
            count(*) FILTER (movement = 'arrival' AND evidence = 'inferred') AS arrivals_inferred,
            count(*) FILTER (movement = 'departure' AND evidence = 'observed') AS departures_observed,
            count(*) FILTER (movement = 'departure' AND evidence = 'inferred') AS departures_inferred,
            count(*) FILTER (movement NOT IN ('arrival', 'departure')) AS touches,
            country, kind, longitude, latitude
        FROM movements JOIN airports USING (airport) GROUP BY ALL
    )
    ORDER BY total DESC, touches DESC, airport"""

COUNTS = """
    SELECT date_trunc($per, time) AS begin, count(*) AS number, movement, evidence, extract(hour FROM time) AS hour,
        sum(CASE movement WHEN 'arrival' THEN 1 ELSE -1 END) AS bar
    FROM movements WHERE movement IN ('arrival', 'departure') GROUP BY ALL
    ORDER BY begin, movement, evidence, hour"""


@plugin.analysis(id="movements", title="Arrivals and departures")
def count_movements(ctx: vz.Context, p: Params) -> vz.Result:
    """Counts arrivals and departures per airport and hour. Those seen near the ground are listed separately from those
    that only follow from where a track ends."""
    ctx.progress(0, "Looking for aircraft near the ground")
    found = ctx.sql(FOUND, start=ctx.scope.start, end=ctx.scope.end, **RULES).to_arrow_table()

    ctx.progress(0.9, "Counting")
    movements = ctx.table("movements", MOVEMENTS, wanted=p.airport.strip().upper()).describe(
        "Movements",
        time=vz.Column("First or last contact"),
        airport=vz.Column("Airport"),
        movement=vz.Column("Movement"),
        evidence=vz.Column("Evidence"),
        callsign=vz.Column("Callsign"),
        typecode=vz.Column("Aircraft"),
        flight_id=vz.Column("Flight"),
    )
    airports = ctx.table("airports", AIRPORTS).describe(
        "Airports",
        airport=vz.Column("Airport"),
        arrivals=vz.Column("Arrivals"),
        departures=vz.Column("Departures"),
        total=vz.Column("Movements"),
        name=vz.Column("Name"),
        country=vz.Column("Country"),
        kind=vz.Column("Kind"),
        arrivals_observed=vz.Column("Arrivals observed"),
        arrivals_inferred=vz.Column("Arrivals inferred"),
        departures_observed=vz.Column("Departures observed"),
        departures_inferred=vz.Column("Departures inferred"),
        touches=vz.Column("Touch-and-go or low pass"),
        label=vz.Column("Label", hidden=True),
        longitude=vz.Column("Longitude", "°", hidden=True),
        latitude=vz.Column("Latitude", "°", hidden=True),
    )
    airports.flights_from(movements, on="airport")
    per = p.per
    if per == "automatic":
        (long,) = ctx.sql("SELECT max(time) - min(time) > INTERVAL 3 days FROM movements").fetchall()[0]
        per = "day" if long else "hour"
    counts = ctx.table("counts", COUNTS, per="day" if per == "day" else "hour").describe(
        f"By {per}",
        begin=vz.Column("From"),
        number=vz.Column("Movements"),
        movement=vz.Column("Movement"),
        evidence=vz.Column("Evidence"),
        hour=vz.Column("Hour of the day"),
        bar=vz.Column("Bar", hidden=True),
    )
    return vz.Result(
        tables=[airports, movements, counts],
        layers=[vz.layers.Points(airports, radius="total", fill="orange", label="label", opacity=0.7)],
        charts=[vz.Chart(chart(per), f"Arrivals and departures per {per} (UTC)")],
        facts=facts(ctx, movements),
        notes=(
            ["There is no movement at an airport with this code."] if p.airport and not len(movements) else []
        )
        + notes(ctx, found),
    )


def facts(ctx: vz.Context, movements: vz.Table) -> dict[str, int]:
    rows = ctx.sql("SELECT movement, evidence, count(*) FROM movements GROUP BY ALL").fetchall()
    count = {(movement, evidence): number for movement, evidence, number in rows}
    return {
        "Arrivals observed": count.get(("arrival", "observed"), 0),
        "Arrivals inferred": count.get(("arrival", "inferred"), 0),
        "Departures observed": count.get(("departure", "observed"), 0),
        "Departures inferred": count.get(("departure", "inferred"), 0),
        "Touch-and-go or low pass": count.get(("touch-and-go or low pass", "observed"), 0),
    }


def notes(ctx: vz.Context, found: pa.Table) -> list[str]:
    ends = Counter(found["evidence"].to_pylist())
    texts = [
        "Observed: seen on the ground or below 150 m (500 ft) at the airport. Inferred: the track begins or ends low in"
        " the air, in line with the airport. About 1 in 100 of the inferred ones is wrong at large airports, 1 to 2 in 10"
        " at others.",
        f"Not counted: {ends['cut']:,} ends of tracks at the edge of the data, {ends['lost']:,} in the air near no fitting"
        f" airport, {ends['elsewhere']:,} on the ground elsewhere. Small airfields can have more movements than shown.",
        "Heliports count where a helicopter was slower than 36 km/h (20 kt) at most 500 m from one, or its track ended low"
        " within 2 km. A landing elsewhere, such as at an accident, can count for the airport around it.",
        "Times are the first or last contact near the ground, not landing or take-off.",
    ]
    if ctx.scope.altitude_min_m is not None or ctx.scope.altitude_max_m is not None:
        texts.append(
            "The altitude filter only selects flights. Each of them is counted with all its movements."
        )
    return texts


def chart(per: str) -> dict:
    """Arrivals upwards, departures downwards, inferred ones paler."""
    if per == "hour of the day":
        time = {"field": "hour", "type": "ordinal", "title": "Hour of the day", "axis": {"labelAngle": 0}}
    else:
        unit = "yearmonthdate" if per == "day" else "yearmonthdatehours"
        time = {"field": "begin", "type": "temporal", "timeUnit": unit, "title": None}
    return {
        "data": {"name": "counts"},
        "mark": "bar",
        "encoding": {
            "x": time,
            "y": {
                "field": "bar",
                "type": "quantitative",
                "aggregate": "sum",
                "title": "Departures | Arrivals",
                "axis": {"labelExpr": "format(abs(datum.value), ',')"},
            },
            "color": {"field": "movement", "type": "nominal", "title": None},
            "opacity": {
                "field": "evidence",
                "type": "ordinal",
                "sort": ["observed", "inferred"],
                "title": None,
                "scale": {"range": [1, 0.45]},
            },
            "tooltip": [
                time | {"title": "Time"},
                {"field": "movement", "type": "nominal", "title": "Movement"},
                {"field": "evidence", "type": "nominal", "title": "Evidence"},
                {"field": "number", "type": "quantitative", "aggregate": "sum", "title": "Number"},
            ],
        },
    }
