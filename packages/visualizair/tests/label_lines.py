"""Lines of invented label sets, for the tests of labels. Times are minutes after ``T0``."""

from __future__ import annotations

import json
import random

from conftest import track, write_points

import visualizair as vz
from visualizair.labels.model import Label, LabelColumn, LabelValue, read_line, same_of, subject_of, time_text

T0_MS = 1_780_000_000_000
RULES = LabelColumn("rules", "Rules", "choice", values=[LabelValue("vfr", "VFR"), LabelValue("ifr", "IFR")])


def ms(minutes: float) -> int:
    return T0_MS + round(minutes * 60_000)


def label_line(
    value, start=0.0, end=60.0, by="lt", how="hand", *, id, at=0, column="rules", aircraft="3c0001", **more
) -> dict:
    line = {
        **{"id": id, "at": time_text(T0_MS + at), "by": by, "aircraft": aircraft, "track": aircraft},
        **{"callsign": "TEST1", "start": time_text(ms(start)), "end": time_text(ms(end)), "column": column},
        **{"value": value, "how": how, "seen": [], "note": "", "from": ""},
    }
    return line | more


def column_line(column="rules", kind="choice", *, id, at=0, by="lt", **more) -> dict:
    return {
        "id": id,
        "at": time_text(T0_MS + at),
        "by": by,
        "type": "column",
        "column": column,
        "kind": kind,
    } | more


def value_line(value, column="rules", *, id, at=0, by="lt", **more) -> dict:
    line = {
        "id": id,
        "at": time_text(T0_MS + at),
        "by": by,
        "type": "value",
        "column": column,
        "value": value,
    }
    return {**line, "title": value.upper()} | more


def label(line: dict, column: LabelColumn = RULES) -> Label:
    """As the rules want it."""
    read = read_line(json.dumps(line))
    same = same_of(column, line["value"], {value.id for value in column.values})
    return Label(read, line, subject_of(line), line["value"], same, line["how"])


def write(folder, files: dict[str, list[dict | str]], id="1234567890abcdef", title="Set") -> None:
    """A set as a folder. A text is written as it is."""
    (folder / "people").mkdir(parents=True, exist_ok=True)
    about = {"format": "visualizair-labels", "version": 1, "id": id, "title": title, "note": ""}
    (folder / "labels.json").write_text(json.dumps(about))
    for name, lines in files.items():
        texts = [line if isinstance(line, str) else json.dumps(line, ensure_ascii=False) for line in lines]
        (folder / "people" / name).write_bytes("".join(f"{text}\n" for text in texts).encode())


def random_set(r: random.Random, size: int = 30, clean: bool = False) -> list[dict]:
    """Lines that contradict and replace each other. If not ``clean``, some of them do not count, or have an id twice."""
    lines = [
        column_line(id="c1", at=0, title="Rules"),
        column_line("route", "choices", id="c2", at=1, ordered=True),
    ]
    lines += [value_line(value, id=f"v{value}", at=2 + n) for n, value in enumerate(("vfr", "ifr", "odd"))]
    lines += [value_line(value, "route", id=f"r{value}", at=9 + n) for n, value in enumerate("ne")]
    for number in range(size):
        how = r.choice(["hand", "hand", "check", "import", "rule", "decision", "hand" if clean else "guess"])
        start = r.choice([0, 0.2, 30, 60, 61, r.uniform(0, 120)])
        more = {"over": r.sample([f"l{i}" for i in range(size)], 3)} if how == "decision" else {}
        column = r.choice(["rules", "rules", "route", "rules" if clean else "unknown"])
        value = r.choice(["vfr", "ifr", "odd", None, None if clean else "strange"])
        if column == "route":
            value = r.choice([["n"], ["n", "e"], ["e", "n"], None, None if clean else "n"])
        lines.append(
            label_line(
                *(value, start, start + r.choice([0, 1, 30, 60, 120])),
                **{
                    "by": r.choice(["lt", "ab", "cd"]),
                    "how": how,
                    "id": f"l{number}",
                    "at": r.randrange(100, 160),
                },
                **{"column": column, "aircraft": r.choice(["3c0001", "3c0002", None])},
                **more,
            )
        )
    lines += [column_line(id=f"t{n}", at=r.randrange(200), by="ab", title=f"Title {n}") for n in range(3)]
    lines += [value_line("vfr", id=f"w{n}", at=r.randrange(200), by="cd", title=f"V{n}") for n in range(3)]
    if clean:
        return lines
    lines += [{**r.choice(lines[7:]), "at": time_text(T0_MS + r.randrange(100, 200))} for _ in range(2)]
    lines.append({"id": "cut1", "at": time_text(T0_MS), "by": "lt", "type": "cut", "start": "later"})
    return lines


def recording(folder, flights: list[tuple], **options) -> vz.Dataset:
    """``flights``: aircraft, start and length in minutes after ``conftest.T0``, callsign, and more columns if wanted. The
    next flight of an aircraft begins where the last one has ended, so that a pause of more than 10 minutes cuts."""
    rows, at = [], {}
    for key, start, minutes, callsign, *more in flights:
        more = more[0] if more else {}
        rows += track(
            key, start * 60, round(minutes * 60), step=10, lat=at.get(key, 50.0), callsign=callsign, **more
        )
        at[key] = rows[-1]["latitude"]
    file = write_points(folder / "input" / "day.synthetic", rows)
    return vz.import_tracks(file, folder / "recording", **options)


def ids(ds) -> dict[tuple[str, int], int]:
    """The number of each flight by its track and how many came before it."""
    found: dict[tuple[str, int], int] = {}
    for id, key in ds.sql("SELECT flight_id, track_key FROM flights ORDER BY track_key, start").fetchall():
        found[key, sum(known == key for known, _ in found)] = id
    return found
