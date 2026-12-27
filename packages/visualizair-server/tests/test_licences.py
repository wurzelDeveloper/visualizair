"""Whoever passes on the wheel passes on programs of others, and their licences ask to go along."""

from pathlib import Path

import pytest

from visualizair_server.pages import STATIC

PACKAGES = Path(__file__).parents[2]


@pytest.mark.parametrize("package", ["visualizair", "visualizair-server"])
def test_the_package_brings_the_licence_that_it_declares(package):
    folder = PACKAGES / package
    assert 'license = "Apache-2.0"' in (folder / "pyproject.toml").read_text(encoding="utf-8")
    assert "Version 2.0, January 2004" in (folder / "LICENSE").read_text(encoding="utf-8")


def test_the_built_page_names_everything_in_it():
    file = STATIC / "THIRD-PARTY-NOTICES.txt"
    if not (STATIC / "index.html").exists():
        pytest.skip("The page is not built")
    text = file.read_text(encoding="utf-8")
    for name in ("maplibre-gl ", "@deck.gl/core ", "@luma.gl/core ", "react ", "apache-arrow ", "kdbush "):
        assert f"\n{name}" in text, name
    assert "Natural Earth" in text and "SIL OPEN FONT LICENSE" in text.upper()
