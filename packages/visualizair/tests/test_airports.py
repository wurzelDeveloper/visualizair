"""The bundled lists of airports and runways, and the script that makes them."""

import runpy
from pathlib import Path

import duckdb
import pytest

from visualizair.airports import COLUMNS, FILE, RUNWAY_COLUMNS, RUNWAYS, views
from visualizair.sql import MACROS

SCRIPT = Path(__file__).parents[1] / "scripts" / "build_airports.py"
HEADER = (
    "ident,type,name,latitude_deg,longitude_deg,elevation_ft,iso_country,municipality,icao_code,iata_code"
)


@pytest.fixture(scope="module")
def con():
    con = duckdb.connect()
    for view in views():
        con.execute(view)
    return con


def build(tmp_path, *rows):
    source, target = tmp_path / "airports.csv", tmp_path / "airports.parquet"
    source.write_text("\n".join([HEADER, *rows]) + "\n", encoding="utf-8")
    runpy.run_path(str(SCRIPT))["build"](source, target)
    return {row[0]: row[1:] for row in duckdb.sql(f"FROM '{target}'").fetchall()}


def test_the_view_has_the_columns_of_the_file(con):
    stored = {row[0]: row[1] for row in con.execute(f"DESCRIBE FROM read_parquet('{FILE}')").fetchall()}
    offered = {row[0]: row[1] for row in con.execute("DESCRIBE airports").fetchall()}
    assert stored == offered == COLUMNS


def test_well_known_airports(con):
    query = (
        "SELECT * EXCLUDE (latitude, longitude, elevation_m), latitude, longitude, elevation_m FROM airports"
    )
    (frankfurt,) = con.execute(f"{query} WHERE airport = 'EDDF'").fetchall()
    assert frankfurt[:6] == ("EDDF", "Frankfurt Main Airport", "large", "Frankfurt am Main", "DE", "FRA")
    assert frankfurt[6:] == (
        pytest.approx(50.03, abs=0.01),
        pytest.approx(8.56, abs=0.02),
        pytest.approx(111, abs=1),
    )
    (low,) = con.execute(f"{query} WHERE airport = 'LLMZ'").fetchall()
    assert low[-1] == pytest.approx(-386, abs=1)  # at the Dead Sea


def test_the_whole_list_is_sound(con):
    total, codes, unusable = con.execute("""
        SELECT count(*), count(DISTINCT airport), count(*) FILTER (airport IS NULL OR name IS NULL OR country IS NULL
            OR latitude NOT BETWEEN -90 AND 90 OR longitude NOT BETWEEN -180 AND 180
            OR latitude IS NULL OR longitude IS NULL OR elevation_m NOT BETWEEN -430 AND 5400)
        FROM airports""").fetchall()[0]
    assert total == codes and unusable == 0
    kinds = dict(con.execute("SELECT kind, count(*) FROM airports GROUP BY 1").fetchall())
    assert kinds.keys() == {"large", "medium", "small", "heliport", "seaplane", "balloonport"}
    assert 1000 < kinds["large"] < 1500
    text = (FILE.parent / "AIRPORTS.md").read_text(encoding="utf-8")
    assert f"{total:,} airports" in text and "public domain" in text


def test_the_script_converts_and_leaves_closed_airports_out(tmp_path):
    found = build(
        tmp_path,
        'EDAA,large_airport,"One, the first",50.5,8.5,1000,DE,Town,EDAA,AAA',
        "XX-1,closed,Gone,50,8,,DE,,,",
        "XX-2,seaplane_base,Lake,-50,-8,,NA,,,",
    )
    assert found == {
        "EDAA": ("One, the first", "large", "Town", "DE", "AAA", 50.5, 8.5, pytest.approx(304.8)),
        "XX-2": ("Lake", "seaplane", None, "NA", None, -50, -8, None),
    }


def test_a_code_means_one_airport(tmp_path):
    found = build(
        tmp_path,
        "EDAA,small_airport,Former,50,8,,DE,,,",
        "DE-0001,small_airport,Present,51,9,,DE,,EDAA,",
    )
    assert {code: row[0] for code, row in found.items()} == {"EDAA": "Present", "EDAA-2": "Former"}


def test_a_new_kind_in_the_source_is_not_guessed(tmp_path):
    with pytest.raises(SystemExit, match="spaceport"):
        build(tmp_path, "XX-1,spaceport,Moon,0,0,,US,,,")


# --- Runways ----------------------------------------------------------------------------------------------------

RUNWAY_HEADER = (
    "airport_ident,length_ft,width_ft,surface,closed,le_ident,le_latitude_deg,le_longitude_deg,le_elevation_ft,"
    "le_displaced_threshold_ft,he_ident,he_latitude_deg,he_longitude_deg,he_elevation_ft,he_displaced_threshold_ft"
)


def build_runways(tmp_path, *rows):
    airports, runways, target = (
        tmp_path / name for name in ("airports.csv", "runways.csv", "runways.parquet")
    )
    airports.write_text(f"{HEADER}\nEDAA,large_airport,One,50,8,1000,DE,Town,EDAA,AAA\n", encoding="utf-8")
    runways.write_text("\n".join([RUNWAY_HEADER, *rows]) + "\n", encoding="utf-8")
    counts = runpy.run_path(str(SCRIPT))["build_runways"](airports, runways, target)
    return counts, duckdb.sql(f"FROM '{target}' ORDER BY runway").to_arrow_table().to_pylist()


def test_the_view_of_the_runways_has_the_columns_of_the_file(con):
    stored = {row[0]: row[1] for row in con.execute(f"DESCRIBE FROM read_parquet('{RUNWAYS}')").fetchall()}
    offered = {row[0]: row[1] for row in con.execute("DESCRIBE runways").fetchall()}
    assert stored == offered == RUNWAY_COLUMNS


def test_the_whole_list_of_runways_is_sound(con):
    for macro in MACROS:
        con.execute(macro)
    total, names, pairs, turned, off, unusable = con.execute("""
        SELECT count(*), count(DISTINCT (r.airport, r.runway)), count(o.runway),
            count(*) FILTER (abs(abs((r.heading - o.heading + 540) % 360 - 180) - 180) > 1.5),
            count(*) FILTER (distance_m(r.latitude, r.longitude, r.end_latitude, r.end_longitude) > 1.6 * r.length_m + 100),
            count(*) FILTER (r.latitude IS NULL OR r.longitude IS NULL OR r.end_latitude IS NULL OR r.heading IS NULL
                OR r.length_m IS NULL OR r.airport NOT IN (SELECT airport FROM airports))
        FROM runways r LEFT JOIN runways o ON o.airport = r.airport AND o.runway = r.opposite AND o.opposite = r.runway
        """).fetchall()[0]
    assert total == names == pairs and turned == 0 and unusable == 0
    assert off < 100  # lengths that do not fit to the ends; the ends are what counts
    text = (FILE.parent / "AIRPORTS.md").read_text(encoding="utf-8")
    assert f"{total:,} directions" in text


def test_well_known_runways(con):
    names = "SELECT string_agg(runway, ' ' ORDER BY runway) FROM runways WHERE airport = $1"
    assert con.execute(names, ["EDDF"]).fetchall() == [("07C 07L 07R 18 25C 25L 25R 36",)]
    assert con.execute(names, ["EDDH"]).fetchall() == [("05 15 23 33",)]
    ((heading, length),) = con.execute(
        "SELECT heading, length_m FROM runways WHERE airport = 'EDDH' AND runway = '23'"
    ).fetchall()
    assert heading == pytest.approx(230, abs=1.5) and length == pytest.approx(3250, abs=10)


def test_the_script_makes_two_directions_with_the_thresholds_for_landing(tmp_path):
    (total, left_out), rows = build_runways(
        tmp_path, "EDAA,6562,148,ASP,0,9,50.0,8.0,900,656,27,50.0,8.028,,"
    )
    assert (total, left_out) == (2, 0)
    east, west = rows
    assert (east["runway"], east["opposite"], west["runway"], west["opposite"]) == ("09", "27", "27", "09")
    # Displaced by 200 m of 2,001 m. The other end is the end of the runway.
    assert east["longitude"] == pytest.approx(8 + 0.028 * 200 / 2001, abs=1e-5)
    assert (east["end_longitude"], west["longitude"], west["end_longitude"]) == (8.028, 8.028, 8.0)
    assert east["heading"] == pytest.approx(90, abs=0.1) and west["heading"] == pytest.approx(270, abs=0.1)
    assert (east["length_m"], east["surface"]) == (pytest.approx(2000, abs=1), "asphalt")
    assert east["elevation_m"] == pytest.approx(274.3, abs=0.1)
    assert west["elevation_m"] == pytest.approx(304.8, abs=0.1)  # that of the airport


@pytest.mark.parametrize(
    "row",
    [
        "EDAA,6562,148,ASP,1,09,50.0,8.0,,,27,50.0,8.028,,",  # closed
        "EDAA,6562,148,ASP,0,09,,,,,27,50.0,8.028,,",  # one end
        "EDAA,6562,148,ASP,0,09,50.0,8.0,,,27,50.0,8.0,,",  # no length
        "EDAA,6562,148,ASP,0,09,53.0,8.0,,,27,53.0,8.028,,",  # far away
        "EDAA,6562,148,ASP,0,18,50.0,8.0,,,36,50.0,8.028,,",  # another direction than its number
        "EDXX,6562,148,ASP,0,09,50.0,8.0,,,27,50.0,8.028,,",  # no such airport
    ],
)
def test_the_script_leaves_out_what_cannot_be_right(tmp_path, row):
    assert build_runways(tmp_path, row)[1] == []
