"""Table profiles: short TOML files that say which column plays which role, and in which unit.

A role is given as a column name, as ``{column, unit}``, or as a list of these of which the first one present in the
file is used. One unit means that the source documents it. A list of units means that files with this layout occur in
all of them, so only a measurement can tell. No unit means that nothing is known.
"""

from __future__ import annotations

import tomllib
import warnings
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError, model_validator

from visualizair.disk import files_like
from visualizair.model import UNITS
from visualizair.sources.base import Licence, ReaderError

#: Roles whose values have a unit, with the kind of quantity in ``model.UNITS``.
UNIT_ROLES = {"altitude": "length", "geoaltitude": "length", "groundspeed": "speed", "vertical_rate": "speed"}
#: Roles that describe the aircraft and not the moment.
AIRCRAFT_ROLES = ("registration", "typecode", "emitter_category")
#: Roles that describe a flight, in tables joined with a list of flights. They are used together or not at all.
FLIGHT_ROLES = ("flight_start", "flight_end", "origin", "destination")
REQUIRED_ROLES = ("time", "latitude", "longitude")
#: Roles that only our own exports have.
EXPORT_ROLES = ("position_age", "gap_before")
ROLES = (
    *REQUIRED_ROLES,
    "position_time",
    "icao24",
    *UNIT_ROLES,
    "track",
    "on_ground",
    "callsign",
    "squawk",
    "source_flight",
    *FLIGHT_ROLES,
    *AIRCRAFT_ROLES,
    *EXPORT_ROLES,
)


def _as_list(value: Any) -> Any:
    return value if isinstance(value, list) else [value]


def _as_candidates(value: Any) -> Any:
    return [{"column": item} if isinstance(item, str) else item for item in _as_list(value)]


class Candidate(BaseModel):
    """A column that may fill a role, and the units it is known to occur in."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    column: str
    unit: Annotated[tuple[str, ...], BeforeValidator(_as_list)] = ()


class Match(BaseModel):
    """When a profile applies. Names are compared without regard to case."""

    model_config = ConfigDict(extra="forbid")
    columns: list[str] = Field(description="All of these must be present")
    any: list[str] = Field(default_factory=list, description="At least one of these must be present")
    forbidden: list[str] = Field(default_factory=list, description="None of these may be present")


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    title: str
    source_name: str | None = None
    licence: Licence | None = None
    notes: list[str] = Field(default_factory=list)
    ignore: list[str] = Field(default_factory=list, description="Known columns that are not worth keeping")
    exported: bool = Field(
        False,
        description="An export of our own: the names of the columns are certain, so nothing is measured, and track_key"
        " tells the tracks apart",
    )
    match: Match
    columns: dict[str, Annotated[list[Candidate], BeforeValidator(_as_candidates)]]

    @model_validator(mode="after")
    def _known_roles_and_units(self) -> Profile:
        for role, candidates in self.columns.items():
            if role not in ROLES:
                raise ValueError(f"unknown role {role!r}; roles are {', '.join(ROLES)}")
            for unit in (unit for candidate in candidates for unit in candidate.unit):
                if role not in UNIT_ROLES or unit not in UNITS[UNIT_ROLES[role]]:
                    possible = ", ".join(UNITS[UNIT_ROLES[role]]) if role in UNIT_ROLES else "none"
                    raise ValueError(f"{role!r} cannot have the unit {unit!r}; possible are: {possible}")
        return self

    @property
    def specificity(self) -> int:
        """How many columns the profile insists on. The most specific of several fitting profiles is used."""
        return len(self.match.columns) + bool(self.match.any)

    def missing(self, columns: Iterable[str]) -> str:
        """Why the profile does not fit these columns, or an empty string if it does."""
        have = {name.lower() for name in columns}
        absent = [name for name in self.match.columns if name.lower() not in have]
        if absent:
            return f"it needs the columns {', '.join(absent)}"
        if self.match.any and not have & {name.lower() for name in self.match.any}:
            return f"it needs one of the columns {', '.join(self.match.any)}"
        unwanted = [name for name in self.match.forbidden if name.lower() in have]
        return f"it is not for files with the columns {', '.join(unwanted)}" if unwanted else ""


@dataclass(frozen=True)
class Mapped:
    """The column of a file that fills a role, spelled as in the file."""

    column: str
    units: tuple[str, ...] = ()


def map_roles(
    profile: Profile, columns: Iterable[str], overrides: Mapping[str, str] | None = None
) -> dict[str, Mapped]:
    """Role -> column for one file. ``overrides`` are the user's own assignments and win over the profile."""
    spelled = {name.lower(): name for name in columns}
    roles: dict[str, Mapped] = {}
    for role, candidates in profile.columns.items():
        for candidate in candidates:
            if candidate.column.lower() in spelled:
                roles[role] = Mapped(spelled[candidate.column.lower()], candidate.unit)
                break
    for role, column in (overrides or {}).items():
        if column.lower() not in spelled:
            continue
        name = spelled[column.lower()]
        documented = [c.unit for c in profile.columns.get(role, []) if c.column.lower() == column.lower()]
        # A column cannot play the role the profile guessed and the one the user chose.
        roles = {other: mapped for other, mapped in roles.items() if mapped.column != name}
        roles[role] = Mapped(name, documented[0] if documented else ())
    return roles


def load_profile(path: Path) -> Profile:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
        return Profile.model_validate({**data, "name": path.stem})
    except OSError as error:
        raise ReaderError(f"Cannot read the profile {path}: {error.strerror}") from error
    except UnicodeDecodeError as error:
        raise ReaderError(
            f"The profile {path} is not saved as UTF-8. Choose UTF-8 in your editor."
        ) from error
    except tomllib.TOMLDecodeError as error:
        raise ReaderError(f"The profile {path} is not valid TOML: {error}") from error
    except ValidationError as error:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors())
        raise ReaderError(f"The profile {path} is not valid. {problems}") from error


@cache
def bundled_profiles() -> dict[str, Profile]:
    folder = files("visualizair") / "profiles"
    paths = (Path(str(entry)) for entry in folder.iterdir() if entry.name.endswith(".toml"))
    return {path.stem: load_profile(path) for path in sorted(paths)}


def available_profiles() -> dict[str, Profile]:
    """The bundled profiles and those of plugins. The first one with a name keeps it."""
    from visualizair.plugins import profile_folders  # not above: plugins need this module

    found = dict(bundled_profiles())
    for path in (path for folder in profile_folders() for path in files_like(folder, "*.toml")):
        try:
            profile = load_profile(path)
        except ReaderError:
            continue  # reported as a problem of the plugin
        if path.stem in found:
            warnings.warn(f"{path} is not used: there is already a table profile {path.stem!r}", stacklevel=2)
        else:
            found[path.stem] = profile
    return found


def named_profile(name: str) -> Profile:
    """A bundled profile or one of a plugin by name, or any other by path."""
    available = available_profiles()
    if name in available:
        return available[name]
    if Path(name).suffix.lower() == ".toml":
        return load_profile(Path(name).expanduser())
    raise ReaderError(
        f"There is no table profile {name!r}. Available: {', '.join(available)}. "
        "To use your own, give the path of a .toml file."
    )


def fitting_profiles(columns: Iterable[str]) -> list[Profile]:
    """All available profiles that fit, the most specific first. The generic one fits every table and comes last."""
    names = list(columns)
    fitting = [profile for profile in available_profiles().values() if not profile.missing(names)]
    return sorted(fitting, key=lambda profile: (-profile.specificity, profile.name))
