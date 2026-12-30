"""Put the result of an inspection into words: columns, questions and notes."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from pathlib import Path

from visualizair.exports.about import ABOUT, LABELS, about_of, area_of, origins_of
from visualizair.sources.base import Area, ImportOptions, InputColumn, Inspection, Licence, Origin, Question
from visualizair.sources.profiles import (
    EXPORT_ROLES,
    FLIGHT_ROLES,
    REQUIRED_ROLES,
    ROLES,
    UNIT_ROLES,
    Profile,
    bundled_profiles,
    fitting_profiles,
    named_profile,
)
from visualizair.sources.units import CHOICES, UnitChoice

from .parts import Part
from .sql import EPOCH_UNITS

UNKNOWN = "unknown source"

Choices = dict[str, dict[str, UnitChoice]]  # role -> file -> unit


def files_text(n: int) -> str:
    return "1 file" if n == 1 else f"{n:,} files"


def names_text(files: Sequence[str | Path], limit: int = 3) -> str:
    names = ", ".join(Path(file).name for file in files[:limit])
    return names if len(files) <= limit else f"{names} and {len(files) - limit:,} more"


def left_out_note(left_out: list[tuple[Path, str]]) -> str:
    """Files that are not imported, by reason."""
    by_reason: dict[str, list[Path]] = defaultdict(list)
    for file, reason in left_out:
        by_reason[reason].append(file)
    listed = "; ".join(f"{names_text(files, limit=20)}: {reason}" for reason, files in by_reason.items())
    return f"Left out: {files_text(len(left_out))}. {listed}."


def layout_notes(parts: list[Part], options: ImportOptions) -> list[str]:
    notes = []
    for name in dict.fromkeys(part.profile for part in parts):
        profile = named_profile(options.profile or name)
        example = next(part for part in parts if part.profile == name)
        fitting = [p.name for p in fitting_profiles(example.kinds) if p.specificity]
        text = f"Layout: {profile.title} ({name})."
        if not options.profile and len(fitting) > 1:
            text += f" {', '.join(fitting[1:])} would fit too, but {name} asks for more of the columns."
        notes += [text, *profile.notes]
        used = {mapped.column for mapped in example.roles.values()} | example.extras.keys() | {example.key}
        if unused := [column for column in example.kinds if column not in used]:
            notes.append(f"Not imported, because they only number or repeat things: {', '.join(unused)}.")
        if profile.name not in bundled_profiles():
            notes += _missing_columns(profile, parts)
        if profile.source_name and not options.source_name:
            notes.append(
                f"The column names suggest data from {profile.source_name}, but do not prove it. State source and licence "
                "if it comes from elsewhere."
            )
    return notes


def _missing_columns(profile: Profile, parts: list[Part]) -> list[str]:
    """A column misspelt in the user's own profile would otherwise be missing without a word."""
    absent = [
        f"{role} ({' or '.join(candidate.column for candidate in candidates)})"
        for role, candidates in profile.columns.items()
        if not any(role in part.roles for part in parts)
    ]
    return [f"Columns of the profile that no file has: {', '.join(absent)}."] if absent else []


def set_origin(inspection: Inspection, parts: list[Part], options: ImportOptions) -> None:
    """Source and licence: the user's word, else those of the detected layout. What an export says about its own is no
    guess, so there the user's word only fills what is missing."""
    stated = Licence(options.licence) if options.licence else None
    origins: list[Origin] = []
    known: set[str] = set()
    missing: set[str] = set()
    exported = labelled = False
    areas: set[Area | None] = set()
    for part in parts:
        profile = named_profile(options.profile or part.profile)
        for folder in sorted({file.parent for file in part.files}):
            about = about_of(folder)
            areas.add(area_of(about) if about else None)
            if about is not None:
                exported = True
                labelled = labelled or bool(about.get("labels"))
                for origin in origins_of(about) or [Origin()]:
                    origins.append(Origin(_named(options.source_name, origin.name), origin.licence or stated))
                    if stated and origin.licence:
                        known.add(origin.licence.name)
                continue
            # If the user names another source, the licence the profile knows is not the right one.
            is_other = options.source_name not in (None, profile.source_name)
            licence = stated or (None if is_other else profile.licence)
            origins.append(Origin(options.source_name or profile.source_name, licence))
            if options.licence:
                continue
            if part.exported:
                missing.add(
                    f"This is an export of visualizAIR, but the file {ABOUT} with its source and licence is not next to it. Put "
                    "it there, or state source and licence."
                )
            elif not (profile.source_name or options.source_name):
                missing.add(
                    "The file does not say where the data comes from. State source and licence if you know them."
                )
    inspection.notes += sorted(missing)
    if labelled:
        inspection.notes.append(
            f"The labels were not imported as positions. The label set is the folder {LABELS} of the export. Their values are"
            " columns of the flights here."
        )
    if known:
        inspection.notes.append(
            f"The licence that the export itself states is kept, not the one that you have given: {'; '.join(sorted(known))}."
        )
    origins = list(dict.fromkeys(origins))
    names = dict.fromkeys(origin.name or UNKNOWN for origin in origins)
    inspection.source_name = options.source_name or (" and ".join(names) if set(names) != {UNKNOWN} else None)
    inspection.licence = _strictest(origins)
    inspection.origins = origins if exported else []
    inspection.area = areas.pop() if len(areas) == 1 else None


def _named(name: str | None, source: str | None) -> str | None:
    """The user's name for an export does not hide who has recorded the data."""
    return f"{name} ({source})" if name and source and name != source else name or source


def _strictest(origins: Sequence[Origin]) -> Licence | None:
    """All licences as one. None if one is missing, unless another one forbids to pass the data on anyway."""
    licences = [origin.licence for origin in origins]
    allowed = [licence and licence.redistributable for licence in licences]
    if len(set(licences)) == 1 or (None in licences and False not in allowed):
        return licences[0] if None not in licences else None
    return Licence(
        "; ".join(f"{o.name or UNKNOWN}: {o.licence.name if o.licence else 'unknown'}" for o in origins),
        " ".join(dict.fromkeys(licence.attribution for licence in licences if licence)).strip(),
        " ".join(dict.fromkeys(licence.url for licence in licences if licence)).strip(),
        False if False in allowed else True if all(allowed) else None,
    )


def missing_role_questions(parts: list[Part]) -> list[Question]:
    questions = []
    for role in REQUIRED_ROLES:
        without = [part for part in parts if role not in part.roles]
        if without:
            files = [file for part in without for file in part.files]
            questions.append(
                Question(
                    "columns",
                    role,
                    f"Which column holds the {role}? None with a usual name was found in {names_text(files)}.",
                    tuple(without[0].extras),
                )
            )
    return questions


def free_roles(parts: list[Part], questions: list[Question]) -> dict[str, tuple[str, ...]]:
    """What a further column could be. Columns about flights mean something only all together, so they are not offered,
    and neither is what only our exports have."""
    taken = {role for part in parts for role in part.roles}
    asked = {question.key for question in questions if question.option == "columns"}
    return {
        role: CHOICES.get(role, ())
        for role in ROLES
        if role not in {*taken, *asked, *FLIGHT_ROLES, *EXPORT_ROLES}
    }


def altitude_notes(roles: dict[str, tuple[str, ...]], columns: list[str]) -> list[str]:
    """An altitude that is overlooked is noticed only much later, when the 3D view stays flat."""
    if "altitude" not in roles:
        return []
    advice = " If one of the further columns holds it, say which one and its unit." if columns else ""
    return [
        "No altitude (barometric) was found. Without it the tracks are flat in 3D, and nothing can be filtered or counted by altitude."
        + advice
    ]


def key_question(settled: list[tuple[Part, list[str] | None]]) -> Question | None:
    unclear = [(part, candidates) for part, candidates in settled if candidates is not None]
    if not unclear:
        return None
    files = [file for part, _ in unclear for file in part.files]
    choices = tuple(dict.fromkeys(name for _, candidates in unclear for name in candidates))
    advice = (
        "These columns follow single aircraft without jumps."
        if choices
        else "No column was found whose values follow single aircraft."
    )
    return Question(
        "key",
        None,
        f"There is no aircraft address (icao24) in {names_text(files)}. Which column tells the tracks apart? {advice}",
        choices,
    )


def unit_questions(parts: list[Part], choices: Choices, usual: dict[str, list[float]]) -> list[Question]:
    questions = []
    for role, by_file in choices.items():
        problems: dict[str, list[str]] = defaultdict(list)
        for file, choice in by_file.items():
            if choice.problem:
                problems[choice.problem].append(file)
        if not problems:
            continue
        column = next(part.roles[role].column for part in parts if role in part.roles)
        why = "; ".join(f"in {names_text(files)} {problem}" for problem, files in problems.items())
        values = ""
        if role in usual:
            values = f" The median of the values is {usual[role][0]:,.0f}, and 99 % are below {usual[role][1]:,.0f}."
        advice = ""
        if len(by_file) > 1:
            advice = (
                " The answer is used for all files of this import; import files in another unit separately."
            )
        questions.append(
            Question(
                "units", role, f"Which unit has {column!r}? Not clear: {why}.{values}{advice}", CHOICES[role]
            )
        )
    return questions


def unit_notes(choices: Choices) -> list[str]:
    notes = []
    for role, by_file in choices.items():
        files: dict[str, list[str]] = defaultdict(list)
        for file, choice in by_file.items():
            if choice.unit:
                files[choice.unit].append(file)
        if len(files) > 1:
            listed = "; ".join(
                f"{unit} in {files_text(len(names))} ({names_text(names)})" for unit, names in files.items()
            )
            notes.append(
                f"The unit of {role} differs between files: {listed}. Every file is converted on its own."
            )
        doubtful = {
            choice.evidence: file for file, choice in by_file.items() if "although" in choice.evidence
        }
        notes += [
            f"The unit of {role} was {evidence} (for example {Path(file).name})."
            for evidence, file in doubtful.items()
        ]
    return notes


def describe_columns(parts: list[Part], choices: Choices) -> list[InputColumn]:
    """One entry per role, or several if files differ in the column or its unit."""
    evidence: dict[tuple[str, str, str | None], Counter] = defaultdict(Counter)
    for role in ROLES:
        for part in parts:
            if role not in part.roles:
                continue
            for file in map(str, part.files):
                unit, why = None, part.time_formats.get(role, "")
                if why in EPOCH_UNITS:
                    unit, why = why, "counted from 1970"
                if role in UNIT_ROLES:
                    unit, why = choices[role][file].unit, choices[role][file].evidence
                evidence[role, part.roles[role].column, unit][why] += 1
    columns = []
    for (role, name, unit), reasons in evidence.items():
        text = next(iter(reasons))
        if len(reasons) > 1:
            text = "; ".join(f"{files_text(n)}: {why}" for why, n in reasons.most_common())
        columns.append(InputColumn(role, name, unit, text))
    return columns


def extra_names(parts: list[Part]) -> list[str]:
    return list(dict.fromkeys(name for part in parts for name in part.extras.values()))
