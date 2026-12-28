"""The real files of openAIP, compared with a plain count of them. Only where somebody has them.

``VISUALIZAIR_AERO_SAMPLES`` names the folder, with the files in ``openaip/``.
"""

import json
import os
from collections import Counter
from pathlib import Path

import pytest
import shapely

from visualizair import aero

FOLDER = Path(os.environ.get("VISUALIZAIR_AERO_SAMPLES", "")) / "openaip"
pytestmark = pytest.mark.skipif(
    not os.environ.get("VISUALIZAIR_AERO_SAMPLES"), reason="VISUALIZAIR_AERO_SAMPLES is not set"
)
CLASSES = {0: "A", 1: "B", 2: "C", 3: "D", 4: "E", 5: "F", 6: "G"}


@pytest.mark.parametrize("country", ["at", "de", "ch", "es", "nz"])
def test_nothing_of_a_country_is_lost(tmp_path, monkeypatch, country):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    files = [
        file for what in ("asp", "nav", "rpp") if (file := FOLDER / f"{country}_{what}.geojson").exists()
    ]
    if not files:
        pytest.skip(f"no files of {country}")
    content = {file.stem[-3:]: json.loads(file.read_bytes())["features"] for file in files}
    found = aero.add(files)
    airspaces = {row["uid"]: row for row in found.table("airspaces").to_pylist()}
    volumes = {row["uid"]: row for row in found.table("volumes").to_pylist()}
    rejected = {issue["nativeId"] for issue in found.issues() if issue["severity"] == "rejected"}
    given = {feature["properties"]["_id"]: feature for feature in content["asp"]}
    assert airspaces.keys() | rejected == given.keys()
    assert found.answer()["counts"]["navaids"] == len(content.get("nav", ()))
    assert found.answer()["counts"]["points"] == len(content.get("rpp", ()))
    codes = Counter(CLASSES.get(given[uid]["properties"]["icaoClass"]) for uid in airspaces)
    assert Counter(volumes[uid]["icao_class"] for uid in airspaces) == codes
    for uid, row in volumes.items():
        before = shapely.make_valid(shapely.geometry.shape(given[uid]["geometry"]))
        after = shapely.from_wkb(row["geometry"])
        assert after.is_valid
        assert after.area == pytest.approx(before.area, rel=1e-6)
        for side in ("lower", "upper"):
            assert row[f"{side}_value"] == given[uid]["properties"][f"{side}Limit"]["value"]
