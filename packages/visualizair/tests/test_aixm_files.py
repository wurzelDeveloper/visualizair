"""The AIXM reader with files of real publishers, which must not be in this repository.

``VISUALIZAIR_AERO_SAMPLES`` names a folder with ``dfs/ED_Airspace_StrokedBorders.xml``, ``dfs/ED_Airspace_ReferencedBorders.xml``,
``dfs/ED_Navaids.xml``, ``dfs/ED_Procedure.xml``, ``dfs/ED_Waypoints.xml``, ``enaire/airspace.xml`` and ``nats/nats.zip``, all in
force on 24 December 2026. Without it these tests are skipped, and without one of the files its tests. The numbers were compared with openAIP and with the files themselves when the reader was written.
"""

from __future__ import annotations

import os
import zipfile
from collections import Counter
from pathlib import Path

import pytest
import shapely
from aixm.builder import levels
from pyproj import Geod

from visualizair.aero.aixm import AixmReader
from visualizair.aero.model import (
    AeroError,
    Airspace,
    Document,
    Issue,
    Navaid,
    NoOptions,
    Point,
    Probe,
    Procedure,
)
from visualizair.aero.times import describe

SAMPLES = os.environ.get("VISUALIZAIR_AERO_SAMPLES")
pytestmark = pytest.mark.skipif(not SAMPLES, reason="VISUALIZAIR_AERO_SAMPLES is not set")
WGS84 = Geod(ellps="WGS84")


class Records:
    def __init__(self, *paths: Path):
        reader = AixmReader()
        match = reader.detect(Probe([Document(path, path.name) for path in paths], {}))
        self.fields = match.fields
        records = list(reader.read(match.documents, NoOptions()))
        self.airspaces = [one for one in records if isinstance(one, Airspace)]
        self.navaids = [one for one in records if isinstance(one, Navaid)]
        self.points = [one for one in records if isinstance(one, Point)]
        self.procedures = [one for one in records if isinstance(one, Procedure)]
        self.issues = [one for one in records if isinstance(one, Issue)]

    def one(self, designator: str, source_type: str | None = None) -> Airspace:
        (found,) = [
            one
            for one in self.airspaces
            if one.designator == designator and source_type in (None, one.source_type)
        ]
        return found


def sample(name: str) -> Path:
    return Path(SAMPLES or "") / name


@pytest.fixture(scope="module")
def germany() -> Records:
    return Records(sample("dfs/ED_Airspace_StrokedBorders.xml"), sample("dfs/ED_Navaids.xml"))


@pytest.fixture(scope="module")
def procedures() -> Records:
    files = [sample(f"dfs/ED_{name}.xml") for name in ("Procedure", "Waypoints", "Navaids")]
    if not all(map(Path.exists, files)):
        pytest.skip("the files with procedures are not there")
    return Records(*files)


@pytest.fixture(scope="module")
def spain() -> Records:
    return Records(sample("enaire/airspace.xml"))


@pytest.fixture(scope="module")
def unpacked(tmp_path_factory) -> list[Path]:
    folder = tmp_path_factory.mktemp("nats")
    with zipfile.ZipFile(sample("nats/nats.zip")) as archive:
        names = [name for name in archive.namelist() if name.endswith(".xml") and "EG_AIP" in name]
        return [Path(archive.extract(name, folder)) for name in names]


@pytest.fixture(scope="module")
def britain(unpacked) -> Records:
    return Records(*unpacked)


def rejected(records: Records) -> list[Issue]:
    return [issue for issue in records.issues if issue.severity == "rejected"]


# ---------------------------------------------------------------- Germany


def test_germany_is_complete(germany):
    assert (len(germany.airspaces), len(germany.navaids)) == (1682, 432)
    assert not rejected(germany)
    assert (germany.fields.country, str(germany.fields.effective_from)) == ("DE", "2026-12-24")
    assert {issue.code for issue in germany.issues} == {"not_read_yet", "element_not_read"}


def test_both_german_versions_have_the_same_airspaces(germany):
    """One has every point of the borders, the other one refers to them. They were made by the publisher, not here."""
    others = Records(sample("dfs/ED_Airspace_ReferencedBorders.xml"))
    theirs = {one.native_id: one for one in others.airspaces}
    assert set(theirs) == {one.native_id for one in germany.airspaces}
    for one in germany.airspaces:
        other = theirs[one.native_id]
        assert levels(one) == levels(other)
        for a, b in zip(one.volumes, other.volumes, strict=True):
            apart = a.geometry.symmetric_difference(b.geometry).area / a.geometry.area
            assert apart < 0.0005, one.name


def test_five_german_control_zones_lack_the_part_abroad(germany):
    lacking = {one.designator: one.incomplete for one in germany.airspaces if one.incomplete}
    assert sorted(lacking) == ["EDAH", "EDDR", "EDLV", "EDNY", "EDSB"]
    assert lacking["EDLV"] == "the part EDLV2 NIEDERRHEIN is not in the file"


def test_the_areas_of_the_german_centres_are_no_controlled_airspace(germany):
    centres = {one.name for one in germany.airspaces if one.source_type in ("CTA", "UTA")}
    assert centres == {"BREMEN CTA", "LANGEN CTA", "MUENCHEN CTA", "KARLSRUHE UTA"}
    assert {one.kind for one in germany.airspaces if one.name in centres} == {"sector"}


def test_german_timetables(germany):
    bremen = germany.one("EDDW", "CTR").activation
    days = [(period.day, period.day_til) for activation in bremen for period in activation.periods]
    assert days == [("MON", "SAT"), ("SUN", None)]
    # Both lines have the same hours, so the text joins them.
    assert "Mon to Sun, 04:45 to 23:00 UTC (one hour earlier in summer)" in describe(bremen)
    (luebeck,) = [
        one for one in germany.airspaces if one.source_type == "CTR" and one.name.startswith("LUEB")
    ]
    periods = [period for activation in luebeck.activation for period in activation.periods]
    assert [(one.from_date, one.to_date) for one in periods] == [
        ("03-27", "10-29"),
        ("10-30", "12-31"),
        ("01-01", "03-26"),
    ]


def test_german_navaids(germany):
    (hamburg,) = [one for one in germany.navaids if one.ident == "HAM" and one.kind == "vor_dme"]
    assert (hamburg.frequency_khz, hamburg.channel) == (113_100, "78X")
    assert (hamburg.longitude, hamburg.latitude) == pytest.approx((10.205, 53.6856), abs=0.001)


def test_german_procedures_are_complete_or_say_what_is_missing(procedures):
    found = Counter()
    for one in procedures.procedures:
        drawn = any(leg.path is not None for part in one.parts for leg in part.legs)
        found[one.kind, "partly" if drawn and one.incomplete else "whole" if drawn else "none"] += 1
    assert found == {
        **{("sid", "whole"): 437, ("sid", "partly"): 5, ("sid", "none"): 379},
        **{("star", "whole"): 141, ("star", "partly"): 2, ("star", "none"): 98},
        **{("approach", "whole"): 562, ("approach", "partly"): 9, ("approach", "none"): 285},
    }
    assert not rejected(procedures)
    assert procedures.fields.country == "DE"
    assert sum(point.kind == "vfr" for point in procedures.points) == 189


def test_german_legs_have_the_published_length_and_follow_each_other(procedures):
    """The length was calculated by the publisher from fix to fix, so it proves that the lines are joined rightly."""
    off, gaps, legs = 0, 0, 0
    for part in (part for one in procedures.procedures for part in one.parts):
        before = None
        for leg in part.legs:
            if leg.path is None:
                before = leg.position
                continue
            if leg.type == "TF" and leg.length_m:
                legs += 1
                off += abs(WGS84.geometry_length(leg.path) - leg.length_m) > 100
            if before and leg.type != "HM":
                gaps += WGS84.inv(*before, *leg.path.coords[0])[2] > 100
            before = leg.path.coords[-1]
    assert (legs, off, gaps) == (6063, 4, 14)


# ---------------------------------------------------------------- Spain


def test_spain_is_complete(spain):
    assert len(spain.airspaces) == 599
    assert not rejected(spain)
    assert spain.fields.country == "ES"


def test_tma_sevilla_has_three_classes_above_each_other(spain):
    (sevilla,) = [one for one in spain.airspaces if one.name == "TMA SEVILLA"]
    assert sorted(volume.icao_class for volume in sevilla.volumes) == ["C", "D", "E"]
    upper = {volume.icao_class: (volume.upper.value, volume.upper.unit) for volume in sevilla.volumes}
    assert upper == {"C": (245, "FL"), "D": (145, "FL"), "E": (145, "FL")}


# ---------------------------------------------------------------- the UK


def test_britain_is_complete(britain):
    assert (len(britain.airspaces), len(britain.navaids), len(britain.points)) == (2563, 270, 1470)
    assert not rejected(britain)
    assert britain.fields.country == "GB"
    assert not [one for one in britain.airspaces if one.incomplete]


def test_all_shapes_are_valid(germany, spain, britain):
    for records in (germany, spain, britain):
        shapes = [volume.geometry for one in records.airspaces for volume in one.volumes]
        assert shapely.is_valid(shapes).all()


def test_british_navaids_have_a_place_and_a_frequency(britain):
    without = [one.ident for one in britain.navaids if one.frequency_khz is None]
    assert sorted(without) == ["HON", "LON"]  # DMEs that belong to a VOR
    (mayfield,) = [one for one in britain.navaids if one.ident == "MAY" and one.kind == "vor_dme"]
    assert (mayfield.frequency_khz, mayfield.channel) == (117_900, "126X")
    assert (mayfield.longitude, mayfield.latitude) == pytest.approx((0.1161, 51.0172), abs=0.001)


def test_british_shapes_with_borders_follow_the_coast(britain):
    """The ring must not contain the whole border: these areas were compared with openAIP and looked at."""
    shape = britain.one("EGD031").volumes[0].geometry
    assert shape.geom_type == "Polygon"
    area = abs(WGS84.geometry_area_perimeter(shapely.orient_polygons(shape))[0]) / 1e6
    assert area == pytest.approx(68.9, rel=0.001)
    assert len(shape.exterior.coords) > 20


def test_the_file_with_british_changes_is_refused(unpacked):
    (changes,) = [path for path in unpacked if "DELTA" in path.name]
    with pytest.raises(AeroError, match="only changes to an earlier edition"):
        Records(changes)
