"""Where the data of a recording comes from, and whether it may be passed on.

A recording can be put together from several sources. No position says which one it is from, so the strictest terms
count for everything.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..dataset import Dataset

_CC_BY = "Name the source and the licence when you pass it on, and say what you have changed."
#: Well-known open licences, by the names that people and SPDX give them, and what they ask for.
_OPEN = (
    (r"cc-?0(-1\.0)?|pddl(-1\.0)?|public-domain", ""),
    (r"cc-?by(-[1-4]\.0)?|odc-by(-1\.0)?", _CC_BY),
    (r"cc-?by-sa(-[1-4]\.0)?", f"{_CC_BY} What you make from it needs the same licence."),
    (
        r"odbl(-1\.0)?",
        "When you pass it on, or publish something made with it, keep the name of the source and this notice. A database"
        " that you make from it needs the same licence.",
    ),
)
_ODBL = _OPEN[-1][0]
_ODBL_TEXT = "https://opendatacommons.org/licenses/odbl/1-0/"


@dataclass(frozen=True)
class Terms:
    """``redistributable``: whether everything may be passed on; None if nobody has said so, which counts as no.

    ``sources``: name and licence of each source. ``sentences``: all of it in words, the most important one first.
    """

    redistributable: bool | None
    sources: tuple[dict[str, Any], ...]
    sentences: tuple[str, ...]


def terms(dataset: Dataset) -> Terms:
    """Source, licence and attribution, from the manifest of the recording."""
    found = []
    for entry in sources_of(dataset.manifest):
        source = _source(entry.get("name"), entry.get("licence"))
        if source not in found:
            found.append(source)
    allowed = [source["licence"] and source["licence"]["redistributable"] for source in found]
    redistributable = False if False in allowed else None if None in allowed else True
    return Terms(redistributable, tuple(found), (_verdict(redistributable, found), *map(_in_words, found)))


def sources_of(manifest: Mapping[str, Any]) -> Iterator[dict[str, Any]]:
    """Every source, with ``name`` and ``licence``. An export that was imported again can have several."""
    for entry in manifest["sources"]:
        yield from entry.get("origins") or [entry]


def _source(name: str | None, licence: dict[str, Any] | None) -> dict[str, Any]:
    if licence is None:
        return {"name": name, "licence": None}
    licence = {key: licence.get(key) for key in ("name", "attribution", "url", "redistributable")}
    if licence["redistributable"] is None and _conditions(licence["name"]) is not None:
        licence["redistributable"] = True  # somebody who imports a file can only type the name of its licence
    if re.fullmatch(_ODBL, _plain(licence["name"])):
        licence["attribution"] = licence["attribution"] or (
            f"Contains information from {name or 'an unnamed source'}, which is made available here under the Open"
            " Database License (ODbL) 1.0."
        )
        licence["url"] = licence["url"] or _ODBL_TEXT
    return {"name": name, "licence": licence}


def _plain(licence: str) -> str:
    return re.sub(r"[\s_-]+", "-", licence.strip().lower())


def _conditions(licence: str) -> str | None:
    """What a well-known open licence asks for; None if it is another one."""
    return next((text for names, text in _OPEN if re.fullmatch(names, _plain(licence))), None)


def _verdict(redistributable: bool | None, sources: list[dict[str, Any]]) -> str:
    if redistributable:
        return "This data may be passed on under the terms of its licence."
    others = (
        " This holds for the whole recording, because its positions do not say which source they are from."
        if len(sources) > 1
        else ""
    )
    if redistributable is False:
        names = [
            _name(source) for source in sources if (source["licence"] or {}).get("redistributable") is False
        ]
        return f"DO NOT PASS THIS DATA ON. The terms of {' and '.join(names)} do not allow it.{others}"
    return (
        "NOBODY HAS SAID WHETHER THIS DATA MAY BE PASSED ON. Keep it to yourself until you have read the terms of its"
        f" source.{others}"
    )


def _name(source: dict[str, Any]) -> str:
    return source["name"] or "an unknown source"


def _in_words(source: dict[str, Any]) -> str:
    licence = source["licence"]
    parts = [f"Source: {source['name'] or 'unknown'}."]
    if licence is None:
        return f"{parts[0]} Licence: unknown."
    address = f" ({licence['url']})" if licence["url"] else ""
    parts.append(f"Licence: {licence['name']}{address}.")
    if licence["attribution"]:
        parts.append(f"To be named as: {licence['attribution']}")
    if conditions := _conditions(licence["name"]):
        parts.append(conditions)
    return " ".join(parts)
