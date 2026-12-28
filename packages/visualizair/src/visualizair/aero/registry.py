"""All sources and readers: the bundled ones and those of plugins."""

from __future__ import annotations

from typing import Any

from ..plugins import aero_readers, aero_sources
from .countries import NAMES
from .geojson import GeoJsonReader
from .model import AeroError, AeroReader, AeroSource
from .openaip import OpenAipReader, OpenAipSource


def sources() -> dict[str, AeroSource]:
    """By id. A plugin never replaces a bundled source."""
    return {**aero_sources(), OpenAipSource.id: OpenAipSource()}


def readers() -> dict[str, AeroReader]:
    """By id. A plugin never replaces a bundled reader."""
    from .aixm import AixmReader

    bundled = (OpenAipReader(), AixmReader(), GeoJsonReader())
    return {**aero_readers(), **{reader.id: reader for reader in bundled}}


def source(id: str) -> AeroSource:
    known = sources()
    if id not in known:
        raise AeroError(f"There is no source {id!r}. Available: {', '.join(sorted(known))}")
    return known[id]


def source_answer(source: AeroSource) -> dict[str, Any]:
    licence = source.licence
    text = {True: "not for commercial use", False: "", None: "whether commercial use is allowed is not known"}
    terms = text[licence.noncommercial]
    countries = [{"code": code, "name": NAMES.get(code, code)} for code in source.countries()]
    return {
        "id": source.id,
        "title": source.title,
        "licence": f"{licence.name}: {terms}" if terms else licence.name,
        "url": source.url,
        "note": source.note,
        "countries": sorted(countries, key=lambda country: country["name"]),
    }
