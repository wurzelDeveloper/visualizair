"""The bundled list of airports, and the script that makes it."""

import runpy
from pathlib import Path

import duckdb
import pytest

from visualizair.airports import COLUMNS, FILE, view

SCRIPT = Path(__file__).parents[1] / "scripts" / "build_airports.py"
HEADER = (
    "ident,type,name,latitude_deg,longitude_deg,elevation_ft,iso_country,municipality,icao_code,iata_code"
)


@pytest.fixture(scope="module")
def con():
    con = duckdb.connect()
    con.execute(view())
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
