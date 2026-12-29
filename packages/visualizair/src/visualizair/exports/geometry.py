"""The lines of flights as GeoJSON (RFC 7946), made by the database."""

from __future__ import annotations


def geometry_sql(positions: str) -> str:
    """Flight, type, coordinates and the number of positions that are in no line.

    ``positions`` has flight_id, timestamp, latitude, longitude, altitude_m and gap_before. A line ends before a gap and
    at the 180th meridian, where the next one goes on from the other side. A position between two gaps makes no line, and
    neither does an aircraft that stands still: such places are in the file only if the flight has nothing else. Many
    programs refuse lines in which only some positions have a height, so one without altitude, as on the ground, gets the
    last one before it, or else the first one after it.
    """
    return f"""
        WITH heights AS (
            SELECT flight_id, timestamp, longitude, latitude,
                sum(gap_before::INTEGER) OVER before AS line,
                coalesce(last_value(altitude_m IGNORE NULLS) OVER before,
                         first_value(altitude_m IGNORE NULLS) OVER after)::DOUBLE AS height
            FROM ({positions})
            WINDOW before AS (PARTITION BY flight_id ORDER BY timestamp
                              ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW),
                   after AS (PARTITION BY flight_id ORDER BY timestamp
                             ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING)
        ), steps AS (
            SELECT *, lag(longitude) OVER one AS longitude0, lag(latitude) OVER one AS latitude0,
                lag(height) OVER one AS height0,
                CASE WHEN longitude0 > 0 THEN 180 ELSE -180 END AS side,
                coalesce(abs(longitude - longitude0) > 180, false) AS crosses,
                -- How much of the way to this position lies before the meridian: nothing if both are exactly on it.
                coalesce((side - longitude0) / nullif(longitude + 2 * side - longitude0, 0), 0) AS share
            FROM heights WINDOW one AS (PARTITION BY flight_id, line ORDER BY timestamp)
        ), texts AS (
            SELECT *, {_position("longitude", "latitude", "height")} AS here,
                ',' || round(latitude0 + share * (latitude - latitude0), 6)
                    || coalesce(',' || round(height0 + share * (height - height0), 1), '') || ']' AS edge
            FROM steps
        ), lines AS (
            SELECT flight_id, line, count(*) AS n, 1 + count(*) FILTER (crosses) AS parts, min(here) AS place,
                greatest(max(longitude) - min(longitude), max(latitude) - min(latitude)) >= 1e-6 AS moves,
                string_agg(
                    CASE WHEN longitude0 IS NULL THEN here
                         WHEN crosses THEN ',[' || side || edge || '],[[' || -side || edge || ',' || here
                         ELSE ',' || here END, '' ORDER BY timestamp) AS text
            FROM texts GROUP BY flight_id, line
        ), flights AS (
            SELECT flight_id, coalesce(sum(parts) FILTER (moves), 0) AS parts,
                string_agg('[' || text || ']', ',' ORDER BY line) FILTER (moves) AS lines,
                count(*) FILTER (NOT moves) AS places, sum(n) FILTER (NOT moves) AS standing,
                string_agg(place, ',' ORDER BY line) FILTER (NOT moves) AS points
            FROM lines GROUP BY flight_id
        )
        SELECT flight_id,
            CASE WHEN parts = 0 AND places = 1 THEN 'Point' WHEN parts = 0 THEN 'MultiPoint'
                 WHEN parts = 1 THEN 'LineString' ELSE 'MultiLineString' END,
            CASE WHEN parts = 0 AND places = 1 THEN points WHEN parts = 0 THEN '[' || points || ']'
                 WHEN parts = 1 THEN lines ELSE '[' || lines || ']' END,
            (coalesce(standing, 0) - CASE WHEN parts = 0 THEN places ELSE 0 END)::BIGINT
        FROM flights"""


def _position(longitude: str, latitude: str, height: str) -> str:
    """Six digits are a tenth of a metre."""
    return f"'[' || round({longitude}, 6) || ',' || round({latitude}, 6) || coalesce(',' || round({height}, 1), '') || ']'"
