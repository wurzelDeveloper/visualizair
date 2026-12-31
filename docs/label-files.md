# How labels are stored

A label set is a folder with a few text files, and this page explains every file and every field in them. You do not
need it for labelling, which [Label flights](labels.md) shows from the beginning. It is for you if you take over a set
from somebody else, want to read labels with a program of your own, have to back up or repair a set, or want to know in
some years what a gold set really says.

- [An example to look into](#an-example-to-look-into)
- [Where the sets lie](#where-the-sets-lie)
- [The folder of a set](#the-folder-of-a-set)
- [What all lines have in common](#what-all-lines-have-in-common)
- [Lines that make columns and values](#lines-that-make-columns-and-values)
- [Lines that are labels](#lines-that-are-labels)
- [From the lines to the value of a flight](#from-the-lines-to-the-value-of-a-flight)
- [How a line finds its flight](#how-a-line-finds-its-flight)
- [What is in a gold set](#what-is-in-a-gold-set)
- [Read a set without visualizAIR](#read-a-set-without-visualizair)
- [Back up, move and restore](#back-up-move-and-restore)
- [What you may change by hand](#what-you-may-change-by-hand)
- [What the messages mean](#what-the-messages-mean)
- [The version of the format](#the-version-of-the-format)

## An example to look into

This program makes a small set in which every kind of line occurs, with two invented people, `ab` and `cd`, and an older
table of a third one, `ef`. All examples on this page are from it. Run it in the folder with the
[example day](getting-started.md#make-the-example-day) if you want to have the files in front of you:

```python
from pathlib import Path

import visualizair as vz

ds = vz.open("example-day")
s = vz.labels.create("Small example", folder="label-example", by="ab")
s.add_column("Flight rules", "choice", [{"title": "VFR", "color": "#338ced"}, "IFR", "Cannot tell"], by="ab")
s.add_column("Exercises", "choices", ["Stalls", "Steep turns", "Circuits"], ordered=True, by="ab")
s.add_column("Good data", "yesno", by="ab")
s.add_column("Approaches", "number", unit="flown", by="ab")
s.add_column("Remark", "text", by="ab")
s.change_column("flight-rules", by="cd", title="Rules", values=[{"id": "cannot-tell", "retired": True}])

callsigns = "('QZTEP', 'QXWAK', 'QGEBC', 'QGJBB')"
found = ds.sql(f"SELECT flight_id FROM flights WHERE callsign IN {callsigns} ORDER BY start").fetchall()
one, two, three, four, five = [number for (number,) in found]

# Both say the same without knowing of each other.
s.set(ds, one, "flight-rules", "vfr", by="ab", seen=[], note="Never above 2,000 ft")
s.set(ds, one, "flight-rules", "vfr", by="cd", seen=[])
s.set(ds, one, "exercises", ["stalls", "circuits", "stalls"], by="ab", seen=[])
s.set(ds, one, "good-data", True, by="ab", seen=[])
s.set(ds, one, "approaches", 3, by="ab", seen=[])
s.set(ds, one, "remark", "Two pilots on board", by="ab", seen=[])
# They differ, and ab settles it.
s.set(ds, two, "flight-rules", "ifr", by="ab", seen=[])
s.set(ds, two, "flight-rules", "vfr", by="cd", seen=[])
s.decide(ds, two, "flight-rules", "vfr", by="ab", note="Squawk 7000 from start to end")
# ab corrects a mistake, and cd looks at the answer before saying the same.
s.set(ds, three, "flight-rules", "ifr", by="ab", seen=[])
s.set(ds, three, "flight-rules", "vfr", by="ab", seen=[])
s.set(ds, three, "flight-rules", "vfr", by="cd", seen=["others"])
# ab takes a label back.
s.set(ds, five, "flight-rules", "vfr", by="ab", seen=[])
s.set(ds, five, "flight-rules", None, by="ab", seen=[])

# An older table of ef, and the answer of a rule.
head = "icao24,callsign,start,end,rules\n"
Path("survey.csv").write_text(f"{head}d16a0a,QGJBB,2026-06-26T13:56:53Z,2026-06-26T14:27:10Z,VFR\n")
Path("rule.csv").write_text(f"{head}d19531,QXWAK,2026-06-26T15:02:18Z,2026-06-26T15:32:41Z,VFR\n")
s.import_labels("survey.csv", {"rules": "flight-rules"}, by="ef")
s.import_labels("rule.csv", {"rules": "flight-rules"}, by="ab", by_rule="slow and low")
```

In your files, the ids, the times of labelling and the six characters in the file names are different. The program also
writes the two small tables `survey.csv` and `rule.csv`. To run it a second time, delete the folder `label-example`
first. This command shows what visualizAIR makes of the files:

```sh
visualizair labels info label-example/small-example example-day
```

In its answer, `12 labels, of which 9 stand now` means that three of the twelve lines were replaced later or take a
label back. The `version` behind the id is a fingerprint of the files that changes with every label, and not the version
of the format.

## Where the sets lie

Without any option, the program uses the folder `visualizair/labels` in your data folder, with one folder in it for each
set. The tab **Labels** shows the path under **Work together**, and `visualizair labels list` names it for each set.

| System | Folder |
|---|---|
| Linux, macOS | `~/.local/share/visualizair/labels` |
| Windows | `%LOCALAPPDATA%\visualizair\labels` |
| Docker | `/labels` if you [give the container a folder](docker.md#folders) for it, otherwise in the volume, in `/data/.local/share/visualizair/labels` |

If the variable `XDG_DATA_HOME` is set, `visualizair/labels` lies in the folder that it names, on every system.

`--labels-from FOLDER` adds further folders for one command, and the variable `VISUALIZAIR_LABELS` does it for all. Such
a folder can be a set itself, or it can hold sets side by side, but the program does not look deeper than that. Two sets
in folders of the same name cannot be used at once, and a message says which one was left out. A new set goes into the
first added folder that can be written and is no set itself, and without one into your own.

Two files beside the folder `labels` belong to your computer and not to a set. `labels-me.json` holds your short name
and the six characters that mark the files of this computer, such as `{"writer": "419d1a", "name": "ab"}`.
`labels.lock` is empty and keeps two programs from writing at the same moment.

## The folder of a set

```text
label-example/small-example/
  labels.json               what the set is called
  .gitattributes            tells Git to keep the lines of both sides
  people/
    ab.419d1a.jsonl         what ab has done on the computer 419d1a
    cd.419d1a.jsonl         what cd has done there
    ef.419d1a.jsonl         the table of ef that was imported there
```

The set needs no database and no index, because the program calculates everything that it shows from these files. The
name of the folder is made from the title and is the name of the set in commands and filters, such as
`labels.small-example.flight-rules`. If you rename the folder, these names change with it, while the labels stay the
same.

**`labels.json`** is written once, when the set is made:

```json
{
  "format": "visualizair-labels",
  "version": 1,
  "id": "1b522da004541722",
  "title": "Small example",
  "note": ""
}
```

| Field | Type | Meaning |
|---|---|---|
| `format` | text | always `visualizair-labels`, so that no other file is taken for one of these |
| `version` | whole number | [version of the format](#the-version-of-the-format), now 1 |
| `id` | text, 16 characters | made by chance and the same in all copies of the set. `labels merge` refuses a folder with another id, unless you add `--other-set` |
| `title` | text | the name for people |
| `note` | text | free for you. The tab **Labels** and `labels info` show it. No command writes it, but you can [type it in by hand](#what-you-may-change-by-hand) |
| `anonymous` | true | only in an [export without names](#what-is-in-a-gold-set). The set can then be read, but nothing can be added |

**The files in `people`** hold all columns, values and labels. Each is named after the person, then the computer, and
ends with `.jsonl`, which means that every line is a piece of JSON for itself. There is one file per person *and*
computer, so that no two computers ever write into the same file. That is why copies can be put together without a
conflict, whether by the program, by Git or by a cloud drive. The six characters are made by chance when somebody labels
on a computer for the first time. If several people use the page of one server, their files have the same characters,
because it is the server that writes.

The program reads every file in `people` that ends with `.jsonl`, except hidden ones, whose names begin with a point.
The name decides nothing, because each line says itself who has written it, so a file such as `ab.419d1a (1).jsonl`,
which some cloud drives make, does no harm.

## What all lines have in common

The program only ever adds lines at the end and never changes or removes one. The files are text in UTF-8 with one JSON
object in each line, whose fields can stand in any order, and every line has these three:

| Field | Type | Meaning |
|---|---|---|
| `id` | text, 20 characters | names the line. It is made by chance, or, for imported labels, calculated from the content, so that a second import of the same file adds nothing |
| `at` | time | when it was written, such as `2026-12-31T07:34:23.955Z`. For imported labels it can be [another moment](#lines-that-are-labels) |
| `by` | text | short name of the person: 1 to 20 letters from a to z, digits and `-` |

All times are in UTC, with milliseconds and a `Z` at the end. `at` comes from the clock of the computer. If a line of
the set is newer than that clock, the new line gets a time just after it, so that a correction is always later than what
it corrects. Labels that were given to several flights at once have the same time.

A line with a field `type` makes or changes a column or a value. A line without it is a label.

The order of the files and of the lines means nothing. The program puts all lines together and sorts them by `at`, and
by `id` if two have the same time. A line that occurs in several files counts once. If different lines have the same
`id`, the earliest one counts, and a message says so. This happens if the same table was imported on two computers,
where only the time of the import differs, or if somebody has changed a file.

## Lines that make columns and values

This is a new column with one of its values. In the file, each of them is a single line, and here they are broken so
that you can read them:

```json
{"id": "62321d79e3a0c4f760a1", "at": "2026-12-31T07:34:23.859Z", "by": "ab",
 "type": "column", "column": "flight-rules", "title": "Flight rules", "description": "",
 "kind": "choice", "ordered": false, "unit": "", "hidden": false}
{"id": "c418622f706bb3be5ccd", "at": "2026-12-31T07:34:23.860Z", "by": "ab",
 "type": "value", "column": "flight-rules", "value": "vfr", "title": "VFR",
 "color": "#338ced", "key": null, "retired": false}
```

A later change has only the fields that are new. Here `cd` gives the column another title and stops offering a value:

```json
{"id": "4b012168a2e0dbb65271", "at": "2026-12-31T07:34:23.935Z", "by": "cd",
 "type": "column", "column": "flight-rules", "title": "Rules"}
{"id": "81f9b9e555fb8ed90e4c", "at": "2026-12-31T07:34:23.936Z", "by": "cd",
 "type": "value", "column": "flight-rules", "value": "cannot-tell", "retired": true}
```

For each field, the newest line that has it counts. Only `kind` is different: the first one counts for ever.

**`"type": "column"`**

| Field | Type | Meaning |
|---|---|---|
| `column` | text | id of the column, with only a to z, digits and `-`. It never changes, also if the title does |
| `title` | text, up to 80 characters | what people see |
| `description` | text, up to 2,000 characters | when to choose what |
| `kind` | text | `choice`, `choices`, `yesno`, `number` or `text`, see [below](#lines-that-are-labels) |
| `ordered` | true or false | only for `choices`: whether the order of the values counts |
| `unit` | text, up to 20 characters | only for `number` |
| `hidden` | true or false | the page no longer shows the column |

**`"type": "value"`**, only for `choice` and `choices`

| Field | Type | Meaning |
|---|---|---|
| `column` | text | the column to which it belongs |
| `value` | text | id of the value, which stands in the labels |
| `title` | text, up to 80 characters | what people see |
| `color` | text or null | such as `#338ced`, or the name of a colour of the [style file](../packages/visualizair/src/visualizair/style/README.md). With null, the page chooses one |
| `key` | text or null | a short text of your own, up to 20 characters. The page does not use it |
| `retired` | true or false | the value is no longer offered. Labels with it still count |

**Ids are made from the first title.** Capitals become small letters, `ä`, `ö`, `ü` and `ß` become `ae`, `oe`, `ue` and
`ss`, and spaces become `-`, so *Cannot tell* is `cannot-tell`. Two people who add the same title on their own therefore
mean the same column. If the title has other signs, a few characters are added so that two titles do not become one:
*Runway 05/23* is `runway-05-23-9bb484`. A title that would be the name of a column of every recording gets an ending,
such as `callsign-label` for *Callsign*.

## Lines that are labels

In this line, `ab` says that the first flight flew under visual flight rules. It stands here as it does in the file:

```json
{"id":"06a62f8914bfb90d6ef1","at":"2026-12-31T07:34:23.955Z","by":"ab","aircraft":"d15df1","track":"d15df1","callsign":"QZTEP","start":"2026-06-26T09:38:18.922Z","end":"2026-06-26T10:23:05.949Z","column":"flight-rules","value":"vfr","how":"hand","seen":[],"note":"Never above 2,000 ft","from":""}
```

| Field | Type | Meaning |
|---|---|---|
| `aircraft` | text or null | ICAO address in hexadecimal with small letters. With `~` in front it is another kind of address |
| `track` | text or null | `track_key` of the recording, which tells the aircraft apart. It is the address if there is one, and null in most imported labels |
| `callsign` | text or null | callsign of the flight |
| `start`, `end` | time | first and last contact of the flight in the recording in which it was labelled. These are not take-off and landing |
| `column` | text | id of the column |
| `value` | depends on the kind | the answer, see the next table. null takes back what the person has said before |
| `how` | text | how the label came about, see the table after the next |
| `seen` | list or null | `[]`: nothing was on the screen that others had said about it. `["others"]`: something was, or could be known. null: not known |
| `note` | text, up to 2,000 characters | a remark for others |
| `from` | text | where an imported label is from: the name of the file, or the text that was given with `--source`, or the name of the rule. Empty in all others |
| `over` | list of texts | only in decisions: the ids of the labels that it settles |

The number of the flight is missing on purpose, because it changes with [every
import](labels.md#why-a-label-stays-with-its-flight).

**The value** looks like this for each kind of column:

| `kind` | `value` in the file | Example |
|---|---|---|
| `choice` | id of the value | `"vfr"` |
| `choices` | list of ids. If the column is ordered, a value can occur more than once | `["stalls","circuits","stalls"]` |
| `yesno` | true or false | `true` |
| `number` | number in the unit of the column | `3` |
| `text` | text, up to 2,000 characters | `"Two pilots on board"` |

**The field `how`** has one of these values:

| `how` | Who says it |
|---|---|
| `hand` | a person. If `seen` is `[]`, without having seen what others say |
| `check` | a person who had seen what others or a rule said about the flight |
| `decision` | a person who settles a difference between others |
| `import` | a person, in a table that was imported. `by` is the person who has judged |
| `rule` | a rule or a model. `by` is the person who has imported its answers, and `from` names the rule |

The example also has a line for each of the other four. Here `cd` checks the third flight:

```json
{"id": "60340e8b2d9be1296f43", "at": "2026-12-31T07:34:24.038Z", "by": "cd",
 "aircraft": "d17d9b", "track": "d17d9b", "callsign": "QGEBC",
 "start": "2026-06-26T13:42:16.793Z", "end": "2026-06-26T14:31:32.010Z",
 "column": "flight-rules", "value": "vfr", "how": "check", "seen": ["others"], "note": "", "from": ""}
```

`ab` settles the difference about the second one. The two ids are those of the labels of `cd` and `ab`:

```json
{"id": "070da1a1cbe90153d6e6", "at": "2026-12-31T07:34:24.016Z", "by": "ab",
 "aircraft": "d19531", "track": "d19531", "callsign": "QXWAK",
 "start": "2026-06-26T13:10:45.324Z", "end": "2026-06-26T13:35:27.548Z",
 "column": "flight-rules", "value": "vfr", "how": "decision", "seen": ["others"],
 "note": "Squawk 7000 from start to end", "from": "",
 "over": ["2e4239d5f97a7c208e22", "e4f64a286879c4df96e0"]}
```

The label from the table of `ef` has the start and end of the table, here in whole seconds. Its `at` is the time of the
import, or that of the column that was named with `--at`. A label without such a time never replaces what the same
person has said in the program. If that was about this flight, the label is left out, and if it was about a longer or
shorter one, `at` is a moment before it:

```json
{"id": "af8fba1bc11601cf19f6", "at": "2026-12-31T07:34:24.277Z", "by": "ef",
 "aircraft": "d16a0a", "track": null, "callsign": "QGJBB",
 "start": "2026-06-26T13:56:53.000Z", "end": "2026-06-26T14:27:10.000Z",
 "column": "flight-rules", "value": "vfr", "how": "import", "seen": null, "note": "", "from": "survey.csv"}
```

This is the answer of the rule, which `ab` has imported:

```json
{"id": "773b7caa10eb08c0b7a5", "at": "2026-12-31T07:34:24.325Z", "by": "ab",
 "aircraft": "d19531", "track": null, "callsign": "QXWAK",
 "start": "2026-06-26T15:02:18.000Z", "end": "2026-06-26T15:32:41.000Z",
 "column": "flight-rules", "value": "vfr", "how": "rule", "seen": null, "note": "", "from": "slow and low"}
```

**Taking back** is a line with `null`, after which the person has said nothing about this flight and column. The older
line stays above it:

```json
{"id": "e67ff131a3119b3e8af5", "at": "2026-12-31T07:34:24.053Z", "by": "ab",
 "aircraft": "d19531", "track": "d19531", "callsign": "QXWAK",
 "start": "2026-06-26T15:02:18.496Z", "end": "2026-06-26T15:32:41.824Z",
 "column": "flight-rules", "value": null, "how": "hand", "seen": [], "note": "", "from": ""}
```

A decision is taken back in the same way, with `"how": "decision"`, `"value": null` and an empty list in `over`.

## From the lines to the value of a flight

No file says which value a flight has now, or whether people agree. The program calculates both from the lines, for each
flight and column in this order:

1. **Each person has one voice.** It is the newest of the person's lines with `hand`, `check` or `import`. If its value
   is null, the person has said nothing.
2. **A decision goes first.** The newest line with `decision` counts, whoever has written it. It holds as long as each
   person either says the same or has a label that is named in `over`. If somebody says something else afterwards, that
   label is not in the list, so people *differ* again until there is a new decision. With null, the decision is gone.
3. **Without a decision, the voices are compared.** If all say the same, that is the value, and otherwise people
   *differ* and there is none. In an ordered column, the order and the repetitions have to be the same as well.
4. **A rule counts only if no person has said anything**, and there is no decision. Of several rules, the newest line
   counts.

The columns `agreement`, `people` and `blind` of [the table of labels](labels.md#filter-colour-and-list-by-labels) come
from the same lines. `people` counts the persons whose lines count, including the one who has decided. `blind` counts
those of them who had not seen the others in any of these lines, which means that `seen` is `[]`. `how` and
`labelled_at` are those of the newest line that counts. That can also be a label that somebody has given after a
decision, so look for `decided` in `agreement`, and not for `decision` in `how`, to find the decided flights. In the
example:

| Flight | Lines | Value | `agreement` | `people` | `blind` |
|---|---|---|---|---|---|
| QZTEP, 09:38 | `ab` and `cd` say VFR, both without having seen the other | `vfr` | `agreed` | 2 | 2 |
| QXWAK, 13:10 | `ab` says IFR and `cd` VFR, then `ab` decides for VFR | `vfr` | `decided` | 2 | 1 |
| QGEBC, 13:42 | `ab` says IFR, then VFR. `cd` looks at it and says VFR, too | `vfr` | `agreed` | 2 | 1 |
| QGJBB, 13:56 | `ef` says VFR in the old table | `vfr` | `one` | 1 | 0 |
| QXWAK, 15:02 | `ab` says VFR and takes it back. The rule says VFR | `vfr` | `rule` | 0 | 0 |

## How a line finds its flight

A line and a flight belong together if they are about the same aircraft and about the same time.

**The same aircraft** means the same address. The callsign is then not compared. Only if the line or the flight has no
address, the callsign has to be the same, and if there is no callsign either, `track`.

**The same time** means that the span of the line and that of the flight have at least 90 % in common, measured on the
time that the two cover together. It is also enough if both ends are at most 30 seconds apart and at least half of that
time is common, which helps with very short flights. Such a line fits *exactly*.

A line that overlaps the flight without fitting was made for a longer or shorter one, because the recording was cut in
another way. The program then goes through the time of the flight and takes, at each moment, the newest line of the
person:

- If the person's lines with a value cover less than half of the flight, they say nothing about it.
- If one value covers at least half of it, and other values together less than a tenth, the value is *carried*. This
  holds only for `choice` and `yesno`.
- Otherwise the flight is *unclear* and has no value. That is also the case if a line fits exactly, but the same person
  has later said something else about a tenth of the flight or more.

For `agreed`, at least two people must have labelled exactly this flight. If all say the same, but at most one of them
about exactly this flight, the agreement is `one`, although `people` is 2 or more. If the line or the flight has no
address, nothing is carried, and only lines that fit exactly count. [Label
flights](labels.md#why-a-label-stays-with-its-flight) says what that means for your work.

## What is in a gold set

[An export with labels](labels.md#a-gold-set-for-machine-learning) is a folder that explains itself, so that somebody
without the program can use it, too:

```sh
visualizair export example-day --out gold-example --labels label-example/small-example --label-column flight-rules
```

| File | Contents |
|---|---|
| `README.txt` | for people: source and licence, filters, how many flights have which value and why others are missing, and every column of every file |
| `about.json` | the same for programs |
| `flights.parquet`, `points.parquet` | one row per flight, and one per position. With `--format csv` they end with `.csv`. `--flights-only` leaves out the positions. The formats `geojson` and `traffic` have one file instead, `flights.geojson` or `traffic.parquet` |
| `labels/` | a label set with the lines about these flights and columns, also those that were replaced or taken back. The files are called `ab.export.jsonl` and so on, and `note` in `labels.json` begins with a sentence about the licence |
| `SHA256SUMS` | the checksum of each other file |

**The label columns** are the same in `flights` and `points`. In their names, `-` becomes `_`, so for `flight-rules`
they are:

| Column | Type in Parquet | Meaning |
|---|---|---|
| `flight_rules` | text. For `yesno` true or false, for `number` a decimal number, for `choices` a list of texts | the value, as id. Empty only with `--unlabelled` |
| `flight_rules_agreement` | text | `one`, `agreed` or `decided`, as [above](#from-the-lines-to-the-value-of-a-flight). With `--unlabelled` it is also there if the value is missing because it does not count, and can then be `differ`, `unclear` or `rule`, too |
| `flight_rules_people` | whole number | how many people have judged |
| `flight_rules_carried` | true or false | true: only from labels for a longer or shorter flight. Such values are only in it with `--carried` |
| `flight_rules_source` | as in the recording | only if the recording has a column of this name itself. It is no label |

All other columns are explained in `README.txt`, with their units.

**`about.json`** has these fields in every export:

| Field | Meaning |
|---|---|
| `format`, `format_version` | always `visualizair-export`, and the version of this format, now 1 |
| `visualizair_version`, `created` | the version of the program, and when the export was made |
| `redistributable`, `terms`, `sources` | whether the data may be passed on (true, false, or null if nobody has said so), the same in sentences, and name and licence of each source |
| `area` | the area to which the recording was cut, in degrees, or null |
| `content` | what was chosen: `format`, the detail as `level`, and true or false for `points` (with positions), `whole_flights` and `implausible` (also positions that no aircraft can have had) |
| `scope`, `filters`, `filters_in_words` | the filters: those of time, altitude and conditions for programs, with times in seconds since 1970 and altitudes in metres, others as texts, and all of them in one line |
| `flights`, `positions`, `time_range` | how many are in it, and the first and last moment |
| `files` | each table with its columns, their types, units and meanings |
| `notes` | what else one should know, for example which positions were left out |

With labels, there is also a part `labels`:

| Field | Meaning |
|---|---|
| `set`, `title`, `id` | name of the folder, title and id of the set from which the export was made |
| `version` | a fingerprint of the files of the set at that moment, made from their sizes and times on that computer. It changes with every label, but a copy of the same set has another one, so use `SHA256SUMS` to see whether two copies of a gold set are the same |
| `folder` | where the lines are: `labels` |
| `checked`, `carried`, `unlabelled`, `anonymous` | which of the options were chosen, true or false |
| `flights_left_out` | how many flights met the filters, but have no value that counts here |
| `columns` | a list with the counts of each column, see below |
| `matching` | three short texts on how labels find their flights |
| `split_by` | the column by which to split into training and test: `icao24`, or `track_key` if a flight has no address. The table `flights` has a column with the same name `split_by`, which is something else, namely why the track was cut before this flight |
| `not_features` | columns that a model must not see, because they are the answer or name the aircraft or the flight |
| `people_files` | number of files in `labels/people`. If there are more, somebody has added labels |

Each entry of `columns` has these fields:

| Field | Meaning |
|---|---|
| `name`, `id`, `title`, `kind` | name in the tables, and id, title and kind in the set |
| `flights` | flights with a value |
| `agreement` | how many of them are `one`, `agreed` and `decided` |
| `one_but_several_people` | how many of `one` have several people, of whom at most one has labelled exactly this flight |
| `agreed_by_two_without_influence` | how many of `agreed` have at least two people who had not seen the others |
| `from_longer_or_shorter_flights` | how many are carried |
| `values` | flights for each value. Columns with numbers or texts have `different_values` instead, the number of different ones |
| `without_value` | flights without a value that counts, by the reason. `none`: no label. `rule`, `differ`, `unclear`, `carried`: as above. `one`: only one person, with `--checked`. `together`: with `--checked`, several people, of whom at most one has labelled exactly this flight. `other`: there is a value, but not in another chosen column |
| `only_one_person` | with `--checked`: what those say who were alone, so that you see which values are missing. At most the 50 most frequent values |

**Without names** (`--anonymous`), the people are called `p1`, `p2` and so on. Somebody can have another number in the
next export, once labels were added to the set. The ids are numbers like `00000008`, the fields `note` and `from` are
missing, and `labels.json` says `"anonymous": true`. The times of labelling stay.

On Linux, `sha256sum --check SHA256SUMS` in the folder says whether a file was changed. This does the same on every
system:

```python
import hashlib
from pathlib import Path

gold = Path("gold-example")
for line in (gold / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
    checksum, name = line.split("  ", 1)
    is_same = hashlib.sha256((gold / name).read_bytes()).hexdigest() == checksum
    print("the same" if is_same else "CHANGED ", name)
```

## Read a set without visualizAIR

The files are plain text so that they can still be read when nobody can start this program any more. This example needs
only Python and nothing else. It prints the newest answer of each person for each flight, and beside them the newest
decision and the newest answer of a rule:

```python
import json
from pathlib import Path

folder = Path("label-example/small-example")
about = json.loads((folder / "labels.json").read_text(encoding="utf-8"))
if about["format"] != "visualizair-labels" or about["version"] != 1:
    raise SystemExit("This program knows only version 1 of the format")

lines = {}
for file in sorted((folder / "people").glob("[!.]*.jsonl")):
    for text in file.read_bytes().split(b"\n"):
        try:
            line = json.loads(text)
            id, at, by = line["id"], line["at"], line["by"]
        except (ValueError, KeyError, TypeError):  # an empty line, or a damaged one
            continue
        if id not in lines or at < lines[id]["at"]:
            lines[id] = line  # what is there twice counts once, and of different lines the earliest

titles, newest = {}, {}
for line in sorted(lines.values(), key=lambda line: (line["at"], line["id"])):
    if line.get("type") in ("column", "value"):  # it makes or changes a column or a value
        if "title" in line:
            titles[line["column"], line.get("value")] = line["title"]
    elif "type" not in line and line["how"] in ("hand", "check", "import", "decision", "rule"):
        flight = line["start"], line["end"], line["aircraft"] or line["callsign"]
        who = line["how"] if line["how"] in ("decision", "rule") else line["by"]
        newest[line["column"], flight, who] = line

for (column, (start, end, aircraft), who), line in sorted(newest.items(), key=lambda item: item[0]):
    value = line["value"]
    if value is not None:  # null takes back
        print(column, start, aircraft, who, titles.get((column, value), value) if isinstance(value, str) else value)
```

For the example it prints:

```text
approaches 2026-06-26T09:38:18.922Z d15df1 ab 3
exercises 2026-06-26T09:38:18.922Z d15df1 ab ['stalls', 'circuits', 'stalls']
flight-rules 2026-06-26T09:38:18.922Z d15df1 ab VFR
flight-rules 2026-06-26T09:38:18.922Z d15df1 cd VFR
flight-rules 2026-06-26T13:10:45.324Z d19531 ab IFR
flight-rules 2026-06-26T13:10:45.324Z d19531 cd VFR
flight-rules 2026-06-26T13:10:45.324Z d19531 decision VFR
flight-rules 2026-06-26T13:42:16.793Z d17d9b ab VFR
flight-rules 2026-06-26T13:42:16.793Z d17d9b cd VFR
flight-rules 2026-06-26T13:56:53.000Z d16a0a ef VFR
flight-rules 2026-06-26T15:02:18.000Z d19531 rule VFR
good-data 2026-06-26T09:38:18.922Z d15df1 ab True
remark 2026-06-26T09:38:18.922Z d15df1 ab Two pilots on board
```

This is less than what visualizAIR does, and these are the differences:

- It compares no lines with the flights of a recording. Two labels belong to the same flight here only if start and end
  are the same to the millisecond, so labels from two imports of the recording, or from a table with whole seconds,
  stand apart. Nothing is carried or unclear.
- It does not calculate the agreement, and it prints every decision, even if somebody has said something else since
  then.
- It passes over damaged and unknown lines without a word, and it does not notice labels whose column or value nobody
  has made. It expects that each label has all its fields, which is so in every line that visualizAIR has written.

For a finished study, read the tables of the [gold set](#what-is-in-a-gold-set) instead, where all of this is done
already.

With [DuckDB](https://duckdb.org) the same table is one query, which also helps with large sets:

```python
import duckdb

duckdb.sql("""
    WITH lines AS (
        SELECT * FROM read_json(
            'label-example/small-example/people/[!.]*.jsonl', format = 'newline_delimited', ignore_errors = true,
            columns = {
                id: 'VARCHAR', "at": 'TIMESTAMP', "by": 'VARCHAR', type: 'VARCHAR', aircraft: 'VARCHAR',
                callsign: 'VARCHAR', "start": 'TIMESTAMP', "end": 'TIMESTAMP', "column": 'VARCHAR',
                "value": 'JSON', how: 'VARCHAR'
            }
        )
        WHERE id IS NOT NULL AND "at" IS NOT NULL AND "by" IS NOT NULL
        QUALIFY row_number() OVER (PARTITION BY id ORDER BY "at") = 1
    ), newest AS (
        SELECT "column", "start", coalesce(aircraft, callsign) AS flight,
            CASE WHEN how IN ('decision', 'rule') THEN how ELSE "by" END AS who, "value"
        FROM lines
        WHERE type IS NULL AND how IN ('hand', 'check', 'import', 'decision', 'rule')
        QUALIFY row_number() OVER (
            PARTITION BY "column", flight, "start", "end", who ORDER BY "at" DESC, id DESC
        ) = 1
    )
    SELECT * FROM newest WHERE "value" IS NOT NULL ORDER BY ALL
""").show()
```

It gives the same 13 rows, with the ids of the values instead of their titles, and leaves out the same things. It does
not look at `labels.json`, so check the version there yourself.

## Back up, move and restore

**Back up** by copying the folder of the set, whenever you like and also while somebody is labelling, because the files
only grow. In the worst case, the last line of the copy is cut off, which costs this one line in the copy. With Git,
each commit is a backup.

**Restore** in one of two ways. If the whole folder is gone, copy the backup to the same place under the same name. If
the folder is still there, but something in it is missing or damaged, do not replace it, because it may hold labels that
the backup does not have. Merge the backup into it instead, which adds what is missing and changes nothing else:

```text
visualizair labels merge BACKUP small-example
```

`BACKUP` is the folder of the copy. A damaged line stays where it is, and the message about it, too, but the label
counts again if the backup has it.

**Move** a set to another computer by copying its folder into the folder for sets there, and set your short name with
`visualizair labels me ab`. The new computer then writes a file of its own beside the old one, and both count. Do not
copy `labels-me.json` with it as long as you label on the old computer, too, because both would then write files of the
same name. Merging still handles that, but whoever copies one file over the other loses labels.

The recording is not a part of the set. Keep it as well, or at least how it was made, because without it nobody can see
what the labels are about.

## What you may change by hand

| What | Allowed |
|---|---|
| `title` and `note` in `labels.json` | yes, with a text editor that saves UTF-8. The note is a good place for a link to your definitions. Merging does not pass them on, so change them in every copy |
| the name of the folder | yes. Filters, saved views and commands that use the old name have to be changed |
| further files in `people`, for example from a backup | yes, under any name that ends with `.jsonl` |
| `format`, `version` and `id` in `labels.json` | never. With another id, the program takes copies of the set for other sets, and merges them only with `--other-set` |
| lines in `people` | never. Correct a label in the program, which writes a new line |

A line that you remove in one copy comes back with the next merge from another one. If you change a line, both versions
are in the set after such a merge, a message says that one id stands for different lines, and you cannot rely on which
of them counts. If a name has to disappear, for example because somebody no longer wants to be named, pass on [an export
without names](#what-is-in-a-gold-set) instead of the set. Changing the files themselves only works if you do it in all
copies at the same time, and with the program closed.

## What the messages mean

`visualizair labels info SET` lists what is wrong with a set under *Problems*, and the tab **Labels** shows it, too. In
all these cases the program uses whatever it can read, and it never deletes a line that it does not understand.

| Message | What has happened, and what to do |
|---|---|
| *line 14: damaged, so nobody can say what stood there* | The line is no complete JSON, or lacks its id, person or time. Merge a backup into the set |
| *the last line is cut off* | A program ended while it was writing, or a copy is not finished. Copy again. The next label begins on a new line of its own |
| *2 lines that were here before are missing* | A file has become shorter while the program was running, usually because an older copy was put in its place. Look for the newer file and put it into `people` under another name, or merge a backup. The program knows this only until you close it |
| *people/... cannot be read* | You have no right to read the file, or the drive is away. Its labels are still there |
| *labels.json cannot be read, so the set has the name of its folder* | The labels still count, but without the id, copies are merged only with `--other-set`. Take `labels.json` from another copy |
| *is a link to another place, so nothing is written there* | `people` is a link. Replace it with the folder itself |
| *is in the column "...", which nobody has made in this set* or *has a value that nobody has made* | The line that makes the column or the value is missing, often because only some of the files were copied. The labels count as soon as it is there |
| *has a value of another kind*, *does not say which flight*, *is a decision that does not say over what* | Somebody has changed the line, or another program has written it wrongly |
| *an id has signs that no id can have* | The same, in a line that makes a column or a value |
| *of a kind that this version does not know*, *about how it was given, which this version does not know* | Probably a newer version has written the line, so update the program. The line is kept, also when you merge |
| *stands for different lines* | The same table was imported on two computers, which does no harm, or somebody has changed a line by hand. The earliest of them counts |
| *is from the future* | The clock of a computer was wrong. The label counts, and newer ones replace it all the same |

*was written by a newer version of visualizAIR* does not stand under *Problems*, because such a set is not opened at
all, and the next section explains it. *The labels were not saved* means that nothing was written, for example because
the disk is full, and the reason stands behind it.

## The version of the format

`"version": 1` in `labels.json` is the only version so far. A program that meets a higher number does not open the set
at all, because it might misread the lines. The page and `visualizair labels list` then ask you to update, and the files
stay as they are.

Some additions are understood without a new number. A field that the program does not know is ignored. A line with an
unknown `type` or `how` is kept and passed on when sets are merged, but does not count, and a message says so. If you
write a program of your own for these files, do the same: check `format` and `version`, pass over what is unknown, and
never remove it.
