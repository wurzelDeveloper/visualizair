"""The measurements ``inspect`` makes in the files."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path

import duckdb

from visualizair.sources.base import ReaderError
from visualizair.sources.profiles import UNIT_ROLES
from visualizair.sources.units import Votes, ratio_votes, step_votes
from visualizair.sql import METRES_PER_DEGREE, ident, literal

from .describe import files_text
from .files import check_rejects, unreadable_csv
from .parts import TIME_ROLES, Part, split
from .sql import (
    FILE,
    TIME_ZONE_PATTERN,
    arrow_source,
    csv_source,
    key_sql,
    number_sql,
    parquet_source,
    text_sql,
    time_sql,
    unique_name,
    values_sql,
)

#: Rows looked at per CSV file by ``inspect``: a share of the total for many files, but enough to measure units.
CSV_SAMPLE_TOTAL = 4_000_000

CSV_SAMPLE_PER_FILE = (20_000, 1_000_000)

#: Rows looked at to judge whether a column can identify a track or a flight.
IDENTITY_SAMPLE = 500_000

DECIMAL_COMMA = r"-?\d{1,2},\d+"
#: A column with a larger share of steps that no aircraft can fly does not tell aircraft apart.
MAX_JUMP_SHARE = 0.02


class Survey:
    """Reads what ``inspect`` needs, on a connection of its own so that nothing is left behind.

    Parquet and Arrow files are scanned completely where few columns are enough. Of CSV files only the beginning is
    read, once, into memory.
    """

    def __init__(self, con: duckdb.DuckDBPyConnection, n_csv_files: int):
        self.con = con.cursor()
        low, high = CSV_SAMPLE_PER_FILE
        self.csv_rows = max(low, min(high, CSV_SAMPLE_TOTAL // max(1, n_csv_files)))
        self._heads: dict[Path, str] = {}  # CSV file -> table with its first rows
        self._views: dict[Path, str] = {}  # Arrow file -> source

    def close(self) -> None:
        self.con.close()

    def load_heads(self, part: Part) -> Part:
        """Load the beginning of the CSV files of a part."""
        table = unique_name("head")
        sampled = False
        for i, file in enumerate(part.files):
            rejects = f"{table}_rejects"
            query = f"SELECT * FROM {csv_source(part, [file], rejects)} LIMIT {self.csv_rows}"
            start = f"INSERT INTO {table} BY NAME" if i else f"CREATE TEMP TABLE {table} AS"
            try:
                rows = self.con.execute(f"{start} {query}").fetchall()[0][0]
            except duckdb.Error as error:
                raise unreadable_csv(str(file), error) from error
            check_rejects(self.con, rejects)
            self.con.execute(f"DROP TABLE {rejects}; DROP TABLE {rejects}_scan")
            sampled = sampled or rows == self.csv_rows
            self._heads[file] = table
        return replace(part, sampled=sampled)

    def source(self, part: Part) -> str:
        if part.format == "parquet":
            return parquet_source(part.files)
        if part.format == "arrow":
            for file in part.files:
                self._views.setdefault(file, arrow_source(self.con, [file]))
            return "(" + " UNION ALL BY NAME ".join(self._views[file] for file in part.files) + ")"
        names = ", ".join(literal(str(file)) for file in part.files)
        return f"(SELECT * FROM {self._heads[part.files[0]]} WHERE {FILE} IN ({names}))"

    def fix_time_formats(self, part: Part, notes: list[str]) -> list[Part]:
        """Divide a part so that every time column has one format. Optional time columns without use are dropped."""
        self._refuse_decimal_commas(part)
        roles = [role for role in TIME_ROLES if role in part.roles]
        formats = {role: self._time_formats(part, role) for role in roles}
        for role in roles[1:]:
            unusable = sum(1 for format_ in formats[role].values() if not format_)
            if unusable:
                notes.append(
                    f"The column {part.roles[role].column!r} holds no usable times in {files_text(unusable)} and is not "
                    f"used as {role} there."
                )
        parts = []
        for chosen, group in split(part, lambda file: tuple(formats[role][file] for role in roles)):
            usable = {role: format_ for role, format_ in zip(roles, chosen, strict=True) if format_}
            for role in set(roles) - set(usable):
                group = group.without(role)
            parts.append(replace(group, time_formats=usable))
        return parts

    def _refuse_decimal_commas(self, part: Part) -> None:
        if part.kind("latitude") != "text":
            return
        column = part.column("latitude")
        found = self.con.execute(
            f"SELECT {FILE}, {column} FROM {self.source(part)} "
            f"WHERE regexp_full_match(trim({column}), {literal(DECIMAL_COMMA)}) LIMIT 1"
        ).fetchall()
        if found:
            file, value = found[0]
            raise ReaderError(
                f"{file}: numbers are written with a decimal comma, such as {value}. Write the file again with points, for "
                "example with pandas.read_csv('old.csv', sep=';', decimal=',').to_csv('new.csv', index=False)"
            )

    def _time_formats(self, part: Part, role: str) -> dict[str, str]:
        """Format of a time column per file; empty if it cannot be used, which is an error for the main column."""
        column, kind = part.column(role), part.kind(role)
        if kind.startswith("timestamp"):
            return dict.fromkeys(map(str, part.files), kind)
        number = f"try_cast({column} AS DOUBLE)"
        parsed = f"try_cast({column} AS TIMESTAMPTZ)" if kind == "text" else "NULL"
        zoned = f"regexp_matches({column}, {literal(TIME_ZONE_PATTERN)})" if kind == "text" else "false"
        rows = self.con.execute(
            f"""SELECT {FILE}, max(abs({number})) FILTER (isfinite({number})), count({number}), count({parsed}),
                count(*) FILTER ({zoned}), count({column}), any_value({column})::VARCHAR
            FROM {self.source(part)} GROUP BY {FILE}"""
        ).fetchall()
        if role == "time" and len(rows) < len(part.files):
            empty = {str(file) for file in part.files} - {row[0] for row in rows}
            raise ReaderError(f"{min(empty)}: not a single line fits the column names in the first line.")
        formats = {}
        for file, largest, numbers, dates, zones, values, example in rows:
            format_ = _epoch_unit(largest) if numbers else ""
            if not numbers and dates:
                format_ = "text" if zones * 2 > values else "text without zone"
            if not format_ and role == "time":
                raise ReaderError(
                    f"{file}: the column {part.roles[role].column!r} holds no usable times, for example {example!r}. Needed "
                    "are dates such as 2026-07-01T12:00:00Z, or seconds, milli-, micro- or nanoseconds since 1970."
                )
            formats[file] = format_
        return formats

    def without_empty_columns(self, part: Part, notes: list[str]) -> list[Part]:
        """Divide a part so that columns whose unit is open have values; asking for the unit of nothing is no use.

        Of a large CSV file only the beginning is known, so there an empty column stays.
        """
        roles = [role for role in UNIT_ROLES if role in part.roles and len(part.roles[role].units) != 1]
        if not roles or part.sampled:
            return [part]
        counts = ", ".join(f"count({number_sql(part, role)})" for role in roles)
        rows = self.con.execute(
            f"SELECT {FILE}, {counts} FROM {self.source(part)} GROUP BY {FILE}"
        ).fetchall()
        empty = {file: tuple(r for r, n in zip(roles, found, strict=True) if not n) for file, *found in rows}
        parts = []
        for unused, group in split(part, lambda file: empty[file]):
            for role in unused:
                notes.append(
                    f"The column {part.roles[role].column!r} has no number in {files_text(len(group.files))} and is "
                    "left out there."
                )
            kept = {role: mapped for role, mapped in group.roles.items() if role not in unused}
            parts.append(replace(group, roles=kept))
        return parts

    def settle_identity(self, part: Part, notes: list[str]) -> tuple[Part, list[str] | None]:
        """Make sure that rows can be told apart by aircraft.

        If the user has to name a key, the possible columns are returned too, and the first of them serves as key for
        measuring units in the meantime.
        """
        if part.exported and part.key:
            return part, None
        if "icao24" in part.roles:
            problem = self._address_problem(part)
            if not problem:
                return part, None
            notes.append(
                f"The column {part.roles['icao24'].column!r} is not used as aircraft address: {problem}"
            )
            part = part.without("icao24")
        if part.key:
            notes += self._key_problem(part)
            return part, None
        candidates = self.key_candidates(part)
        return replace(part, key=candidates[0] if candidates else None), candidates

    def _address_problem(self, part: Part) -> str:
        if part.kind("icao24") != "text":
            return (
                "it was saved as a number, which destroys addresses with leading zeros and those such as 3e1234. "
                "Save the column as text."
            )
        address = f"lower(trim({part.column('icao24')}))"
        valid, filled = self.con.execute(
            f"""SELECT count(*) FILTER (regexp_full_match(a, '~?[0-9a-f]{{6}}')), count(a)
            FROM (SELECT {address} AS a FROM {self.source(part)} LIMIT {IDENTITY_SAMPLE})"""
        ).fetchall()[0]
        return "" if valid * 2 > filled else "its values are not six hexadecimal digits."

    def key_candidates(self, part: Part) -> list[str]:
        """Columns whose values follow one aircraft: many rows per value, and no jumps between them."""
        names = [name for name in part.extras if part.kinds[name] in ("text", "integer")]
        names += [
            part.roles[role].column
            for role in ("source_flight", "registration", "callsign")
            if role in part.roles
        ]
        rated = [(self._jump_share(part, name), name) for name in dict.fromkeys(names)]
        return [name for share, name in rated if share is not None and share < MAX_JUMP_SHARE]

    def _key_problem(self, part: Part) -> list[str]:
        """A note if the values of the user's key do not follow single aircraft."""
        share = self._jump_share(part, part.key)
        if share is None or share < MAX_JUMP_SHARE:
            return []
        better = [name for name in self.key_candidates(part) if name != part.key]
        advice = f" Columns that do: {', '.join(better)}." if better else ""
        return [
            f"The column {part.key!r} does not follow single aircraft: no aircraft could fly {share:.0%} of the steps "
            f"between its positions. Tracks of several aircraft will be mixed.{advice}"
        ]

    def _jump_share(self, part: Part, column: str) -> float | None:
        """Share of steps along a value of ``column`` that no aircraft can fly; None if it does not form tracks."""
        sample = replace(part, files=part.files[:1])
        rows, values, steps, jumps = self.con.execute(
            f"""WITH points AS (
                SELECT {text_sql(ident(column))} AS key, {time_sql(part, "time")} AS t,
                    {number_sql(part, "latitude")} AS lat, {number_sql(part, "longitude")} AS lon
                FROM {self.source(sample)} LIMIT {IDENTITY_SAMPLE}
            ), steps AS (
                SELECT key, (t - lag(t) OVER track) / 1e6 AS dt, lat - lag(lat) OVER track AS dlat,
                    (lon - lag(lon) OVER track) * cos(radians(lat)) AS dlon
                FROM points WHERE key IS NOT NULL AND lat IS NOT NULL AND lon IS NOT NULL
                WINDOW track AS (PARTITION BY key ORDER BY t)
            )
            SELECT count(*), count(DISTINCT key), count(*) FILTER (dt <= 60),
                count(*) FILTER (dt <= 60 AND {METRES_PER_DEGREE} * sqrt(dlat ** 2 + dlon ** 2) > 500 * greatest(dt, 1) + 1000)
            FROM steps"""
        ).fetchall()[0]
        return jumps / steps if steps and rows >= 5 * values else None

    def flight_key_problem(self, part: Part) -> str:
        """Why a flight key given by the source should not be used, or an empty string.

        A real one changes rarely while an aircraft is received without a pause, and does not change back.
        """
        rows, seconds, changes, returns = self.con.execute(
            f"""WITH points AS (
                SELECT {key_sql(part)} AS key, {time_sql(part, "time")} AS t,
                    {text_sql(part.column("source_flight"))} AS flight
                FROM {self.source(part)} LIMIT {IDENTITY_SAMPLE}
            ), steps AS (
                SELECT key, flight, t, (t - lag(t) OVER track) / 1e6 AS dt, lag(flight) OVER track AS previous,
                    min(t) OVER (PARTITION BY key, flight) AS first_seen
                FROM points WHERE flight IS NOT NULL WINDOW track AS (PARTITION BY key ORDER BY t, flight)
            )
            SELECT count(*), coalesce(sum(dt) FILTER (dt <= 60), 0), count(*) FILTER (dt <= 60 AND flight <> previous),
                count(*) FILTER (flight <> previous AND t > first_seen) FROM steps"""
        ).fetchall()[0]
        if not rows:
            return "it is empty"
        if changes > 2 and changes * 600 > seconds:
            return "it changes again and again while an aircraft is received without a pause"
        if returns > 2 and returns * 100 > rows / 60:
            return "aircraft go back to earlier values"
        return ""

    def measure(self, parts: Iterable[Part], n_files: int) -> tuple[dict[str, Votes], dict[str, list[float]]]:
        """Votes on the units per file, and the median and largest usual value per role for questions."""
        votes: dict[str, Votes] = defaultdict(dict)
        self.con.execute(
            f"CREATE TEMP TABLE __vz_sample (file VARCHAR, key VARCHAR, time_us BIGINT, latitude DOUBLE, "
            f"longitude DOUBLE, {', '.join(f'{role} DOUBLE' for role in UNIT_ROLES)})"
        )
        for part in parts:
            roles = [role for role in UNIT_ROLES if role in part.roles]
            if not roles:
                continue
            for file, found in step_votes(
                self.con, values_sql(part, self.source(part), roles), roles
            ).items():
                votes[file].update(found)
            if part.key or "icao24" in part.roles:
                self._sample_tracks(part, n_files)
        for file, found in ratio_votes(self.con, "__vz_sample").items():
            votes[file].update(found)
        quantiles = ", ".join(f"quantile_cont({role}, [0.5, 0.99])" for role in UNIT_ROLES)
        values = self.con.execute(f"SELECT {quantiles} FROM __vz_sample").fetchall()[0]
        return votes, {role: usual for role, usual in zip(UNIT_ROLES, values, strict=True) if usual}

    def _sample_tracks(self, part: Part, n_files: int) -> None:
        """Add complete tracks of a few aircraft per file, preferring those with about a quarter of an hour of data."""
        per_file = max(6, min(60, 3000 // n_files))
        source, key = self.source(part), key_sql(part)
        roles = ["latitude", "longitude", *(role for role in UNIT_ROLES if role in part.roles)]
        moment = "coalesce(position_us, time_us)" if "position_time" in part.roles else "time_us"
        self.con.execute(
            f"""INSERT INTO __vz_sample BY NAME
            WITH tracks AS (
                SELECT {FILE} AS file, {key} AS key FROM {source} GROUP BY 1, 2 HAVING key IS NOT NULL AND count(*) >= 10
                QUALIFY row_number() OVER (PARTITION BY file ORDER BY abs(ln(count(*) / 900)), key) <= {per_file}
            )
            SELECT file, key, {moment} AS time_us, {", ".join(roles)}
            FROM ({values_sql(part, source, roles, times=True)}) SEMI JOIN tracks USING (file, key)"""
        )


def _epoch_unit(largest: float | None) -> str:
    """Unit of a number counting from 1970, from its size: valid for the years 1980 to 2286."""
    if largest is not None:
        for unit, per_second in (("s", 1), ("ms", 1e3), ("us", 1e6), ("ns", 1e9)):
            if 3.1e8 <= largest / per_second < 1e10:
                return unit
    return ""
