# Label flights

Some things about a flight are in no data, such as whether it flew under visual or instrument flight rules, or what the
pilot was training. A person who looks at the track can often say it, and this page shows how to write that down as
*labels*, check the labels of others, and make a data set from them with which you can teach and test a program. The
examples use the invented day of [Getting started](getting-started.md#make-the-example-day).

- [What a label set is](#what-a-label-set-is)
- [Your first labels](#your-first-labels)
- [Columns](#columns)
- [Label many flights](#label-many-flights)
- [Check the labels of others](#check-the-labels-of-others)
- [Filter, colour and list by labels](#filter-colour-and-list-by-labels)
- [Work together](#work-together)
- [Labels that you have already](#labels-that-you-have-already)
- [Why a label stays with its flight](#why-a-label-stays-with-its-flight)
- [A gold set for machine learning](#a-gold-set-for-machine-learning)
- [What to tell a model, and what not](#what-to-tell-a-model-and-what-not)
- [In Python](#in-python)
- [Limits](#limits)

## What a label set is

A label set is a folder that belongs to no recording. It has *columns*, each of which asks one question, such as "Flight
rules" with the answers VFR and IFR. A *label* is the answer of one person for one flight. It names the flight by
aircraft, start and end, so it is still right when you import the recording again or show the same flight in another
one.

Nothing in a label set is ever overwritten. If you change your mind, the new answer is written below the old one, and
the same holds for a column that you rename and for a label that you take back. That is why several people can work on
copies of a set and [put them together](#work-together) without losing anything. It also means that a name or a note
stays in the files once it was written, even if the page no longer shows it.

New sets are made in `visualizair/labels` in your data folder (`~/.local/share`, on Windows `%LOCALAPPDATA%`), or in a
folder that you [choose yourself](#work-together). With Docker they lie in the volume, unless you [give the container a
folder](docker.md#folders) for them.

## Your first labels

Open the tab **Labels**, which lies between **Flights** and **Airspace**.

1. Type **Your short name**, for which initials are enough, and click **That is me**. It stands beside each of your
   labels, so that others know whom to ask. Nobody checks it, because it is not a password.
2. Give the set a name and click **Create the set**.
3. Now the first column. Under *Begin with*, **Flight rules** fills in the values VFR, IFR and *Cannot tell*, and you
   can change all of them before you click **Add the column**.
4. Click a flight on the map or in the list. The lower part of its card now has a section *Labels* with a button for
   each value.
5. Click one. As soon as **Saved** appears beside the title, the label is on the disk.

Another click on another value replaces your answer, and **Clear** takes it back. If a label could not be saved, the
card says **Not saved** and offers **Try again**, and a notice above the map asks you to keep the page open. As soon as
the server answers again, the page sends the label by itself.

A value for flights that nobody can judge, such as *Cannot tell*, is worth having. Without it, the flights that were
looked at in vain cannot be told apart from those that nobody has seen, and people begin to guess.

In a terminal, these commands make the same set. The next sections go on with it, so you can also begin here:

```sh
visualizair labels me ab
visualizair labels new "North Germany"
visualizair labels column north-germany "Flight rules" --value VFR --value IFR --value "Cannot tell"
visualizair labels info north-germany example-day
```

`north-germany` is the name of the folder of the set, and it is made from the title. `visualizair labels list` names all
sets that you have, with their folders.

## Columns

A set can have several columns, and you can add one at any time with **Add a column**, also when others have labelled
already. The flights then have no label in it yet, and nothing else changes. These kinds exist:

| Kind | For | In a terminal |
|---|---|---|
| One of several values | flight rules, kind of operation. The one to take if in doubt | `choice` |
| Several values at once | the exercises that were flown, or, with an order, the areas that were crossed one after the other | `choices`, `--ordered` |
| Yes or no | whether the track is good enough to be used | `yesno` |
| A number | how many approaches, with a unit if there is one | `number`, `--unit` |
| A text | what fits nowhere else. Texts are hard to compare, so use values where you can | `text` |

```sh
visualizair labels column north-germany "Good data" --kind yesno --description "No: holes, or jumps that hide what it did"
```

Write into **When to choose what, for those who label with you** where the border between two values lies, for example
what you call a flight that changes from VFR to IFR on its way. The text is shown beside the buttons, and it does more
for agreement than any later discussion.

**Change** beside a column gives it another title, further values or other colours. The kind stays as it is, because the
labels would otherwise lose their meaning. A value is never deleted either, but you can stop offering it with the eye
beside it, and *Hide this column* does the same for a whole column. The labels that exist stay in the files.

## Label many flights

The keyboard is the fast way. Set the filter **Without a label** in the column that you work on, open the tab
**Flights**, and then repeat these keys: arrow down and Enter select the next flight, **L** goes to its labels, the
arrows and the space bar choose a value, and **L** goes back to the list.

If one answer holds for several flights, select them with Shift, Ctrl or on a Mac Cmd. The card then offers **This
flight** and **All 12 selected**, or however many there are. With the second one, the page asks once more before it
labels them, up to 1,000 flights at a time.

The tab **Labels** counts for each column how many flights are labelled, without a label, checked by a second person,
and where people differ. Each of these numbers is a filter, so a click on it shows the flights.

Values from a list and several values at once are saved with **Save**, with Enter, or when you leave the field, and
Escape takes back what you have not saved. In numbers, both the point and the comma separate the decimals. An entry such
as `1,234` could mean two things, so it is refused.

## Check the labels of others

A gold set needs more than one opinion. If somebody else has labelled the flight, the card does not say what, but only
offers **Show what others said**. Say first what you think yourself. Your label then notes that you had not seen the
others, which makes an agreement worth more. If you look first, the label notes that, too, and still counts as a check.

The page also notes that you may know the answers of others once you have used the values of a column as a filter, as
colours, in the list or in an export. This holds for the recording as long as it is open. The filter **Without a label**
gives nothing away.

For each flight and column, the newest label of each person counts. From these follows how sure the value is:

| In the page | In files and SQL | Meaning |
|---|---|---|
| Not checked by a second person | `one` | one person has said something |
| Checked by two or more | `agreed` | at least two people say exactly the same |
| Decided | `decided` | people differed, and somebody has settled it |
| People differ | `differ` | there is no value until somebody decides |
| Unclear | `unclear` | the labels belong to other pieces of the track, see [below](#why-a-label-stays-with-its-flight) |
| From a rule | `rule` | no person has judged the flight, only a [rule or a model](#labels-that-you-have-already) |

Where people differ, talk about the flight, and then click the right value behind **Decide:** in the card. The first
opinions stay in the files. A decision settles exactly the labels that were known when it was made, so if a further
label that says something else comes in later, the question is open again. **Take it back** opens it, too.

To see all of them, tick **People differ** under *How sure* in the filter of the column. If two people often differ
about the same kind of flight, the description of the values is usually what needs work.

## Filter, colour and list by labels

The columns of the set are at the top of the tab **Filters**, under *Labels*, with their values, **Without a label** and
*How sure*. As with all filters, analyses and exports then answer for the flights that are left.

**Change** in the legend colours the tracks by a label column, if it is a choice, a yes or no, or a number. In the tab
**Flights**, the button in the lower right corner adds label columns to the list, and pictures of the map show the
colours with their legend.

The same works in a terminal, where a column is called `labels.`, the name of the set, a point and the name of the
column. The names of columns are written with `-`, such as `flight-rules`:

```sh
visualizair attributes labels.north-germany.flight-rules example-day
visualizair run airports.movements example-day --attributes labels.north-germany.flight-rules "value = 'vfr'"
```

The table has the columns `value`, `place` (of the value in an order), `agreement`, `people` (how many have judged),
`blind` (how many of them had not seen the others), `carried`, `how` and `labelled_at`. All of them can stand in the
condition, for example `value = 'vfr' AND agreement IN ('agreed', 'decided')`. An analysis of your own can use them,
too, as [the guide for plugins](plugins.md#labels-and-the-columns-of-the-points) shows.

## Work together

Everybody writes into a file of their own, which only ever grows. Therefore copies of a set can be put together in any
order, as often as you like, and nothing is lost or counted twice.

**With copies.** Give the folder of the set to somebody, for example on a memory stick or by mail. Who does not have it
yet copies it into the own folder for label sets, whose path is in the tab **Labels** under **Work together**. When the
copy comes back, take in what is new in it:

```text
visualizair labels merge COPY north-germany
```

`COPY` is the folder that you got, and it is not changed. **Never put a copy in the place of your own folder**, because
labels that only you have would be lost. If both of you have made a column of the same name but of different kinds, the
command stops and asks for another name for one of them, with `--rename`.

**With Git.** Make the set in a folder of the repository of your study:

```sh
visualizair labels new "Hamburg study" --folder my-study/labels
visualizair serve . --labels-from my-study/labels
```

Commit the folder like everything else. The set has a file `.gitattributes`, with which Git keeps the lines of both
sides when two people have labelled, so there are no conflicts to solve. `--labels-from` works with all commands that
use labels and can be repeated. The variable `VISUALIZAIR_LABELS` does the same for good, with several folders separated
as in `PATH`. New sets of the page then go into the first of these folders.

**On a shared drive.** Because each computer writes its own file, several people can use one folder on a cloud or
network drive at the same time. Pages that are open notice new labels within two seconds after the drive has brought
them. A second copy of a file, which some cloud services make after a conflict, does no harm, because lines that are
there twice count once. This follows from how the files are made, but nobody has tried it on a real drive yet.

**On one server.** If several people open the page of the same server, each of them gives the own short name in the own
browser.

**Before you give a set away**, look at what it says. It holds the addresses, callsigns and times of the flights, the
short names of the people with the time of each label, all notes and texts, and the names of files that were imported.
Whether you may pass that on depends on the [licence of the recording](../README.md#licences) and on the people who
labelled.

## Labels that you have already

Labels from a table, such as a spreadsheet of an earlier study, can be taken over. Save it as CSV or Parquet, with one
row per flight. It needs the aircraft address or the callsign, and the first and last moment of the flight, because one
aircraft flies several times a day. This is such a file:

```csv
icao24,callsign,start,end,rules,annotator
d15df1,QZTEP,2026-06-26T09:38:18Z,2026-06-26T10:23:05Z,VFR,Anna
d16a0a,QGJBB,2026-06-26T13:56:53Z,2026-06-26T14:27:10Z,VFR,Anna
d17d9b,QGEBC,2026-06-26T13:42:16Z,2026-06-26T14:31:32Z,?,Ben Miller
d1e682,QCVMW,2026-06-26T13:51:58Z,2026-06-26T18:30:54Z,VFR,Ben Miller
d99999,QNONE,2026-06-26T12:00:00Z,2026-06-26T13:00:00Z,IFR,Ben Miller
```

If you save it as `old-labels.csv`, this command brings it into the set:

```sh
visualizair labels import north-germany old-labels.csv example-day --column "rules=Flight rules" --person annotator --person-name "Ben Miller=bm" --value "?=Cannot tell"
```

- `--column` says which column of the file belongs to which of the set. If the set does not have it, it is made.
- `--person` names the column with the people. If one person has labelled everything, write `--by ab` instead. Names
  have to become short names, for which `--person-name` helps.
- `--value` gives a value another name, here for the question mark of the old table.
- Usual names of the other columns, such as `icao24`, `callsign`, `first_seen` or `end_time`, are recognised, and
  `--aircraft`, `--callsign`, `--start` and `--end` name unusual ones. Times without a zone count as UTC, which the
  report says.

With the recording at the end, the report also says how the labels meet its flights. In this example, two of them belong
to a longer or shorter flight, and one to a flight that the recording does not have. If you run the same import again,
nothing is added, and it never replaces what the same person has said in the program.

**The answers of a rule or a model** come in the same way, from a file with the same columns, with `--by-rule` and a
name instead of a person:

```sh
visualizair labels import north-germany speed-rule.csv example-day --column "rules=Flight rules" --by-rule "slow and low"
```

They are shown as *From a rule*, never count as a person, and are not in a gold set as long as nobody has judged the
flight. The card does not show them before you have given your own label, because a proposal on the screen is easily
confirmed without a look.

## Why a label stays with its flight

The number of a flight changes with every import, so a label remembers the aircraft, the callsign and the time from the
first to the last contact. A flight of a recording has the label if at least 90 % of the time that the two cover
together is common to both, or if both ends are at most 30 seconds apart. A few more seconds of reception therefore
change nothing.

Bigger changes happen when the recording has another area or altitude limit, or when flights are split in another way.
For example, a track with a landing and a later take-off is now [cut into two
flights](guide.md#how-far-to-trust-the-numbers), while a recording from before this change still has one until you
import it again. The program then does the following:

- A **choice** or a **yes or no** is *carried*: a flight that is only a piece of the labelled one, or longer than it,
  takes over the value, if labels with it cover at least half of the flight and labels with others less than a tenth.
- **Numbers, texts and several values** are not carried, because the number of approaches of the whole flight is not
  that of its first half. They become *unclear*.
- What was labelled exactly goes before what is carried. The card says *You said this about a longer or shorter flight.
  Say it again if it holds for this one.*

What is carried is a guess, although a good one for something like the flight rules. For a question about the operation
or a runway it is often wrong, because the first half is now an arrival and the second one a departure. That is why
carried labels are marked everywhere, and why [a gold set](#a-gold-set-for-machine-learning) leaves them out unless you
ask for them. Filter by **From a longer or shorter flight**, and say it again where it holds.

It is best to settle on the recording and its options before you label a lot. In the tab **Labels** and with
`visualizair labels info north-germany example-day` you see how many labels belong to flights that the recording does
not have, or only in part. They are not lost, and count again in a recording in which they fit.

## A gold set for machine learning

A gold set has flights with labels on which you can rely, so that a program can learn from some of them and be tested on
the others. **Export** in the page makes one: tick **Only flights with a label, and what the labels say as columns**,
and choose the columns. The dialog says how many flights are left out, and why. In a terminal it is:

```sh
visualizair export example-day --out gold --labels north-germany --label-column flight-rules
```

By default, a flight has to have a value in each chosen column. Flights are left out if they have no label, if people
differ, if a label is unclear or carried, or if only a rule has judged them. **Labels of one person are in**, because at
the beginning there are no others.

| In the page | Option | Meaning |
|---|---|---|
| These columns | `--label-column COLUMN` | only this column. Can be repeated; without it, all columns of the set |
| Only what two people or a decision agree on | `--checked` | leaves out what only one person has said |
| Also labels that were given for a longer or shorter flight | `--carried` | takes carried labels, with a mark |
| Without the names of the people | `--anonymous` | `p1`, `p2` instead of short names, and no notes |
| | `--unlabelled` | also flights without a value, for example to let a model judge them |

The other filters hold as well, so you can limit the gold set to a month or an area. Remove **Without a label** first if
you have used it for labelling, because otherwise nothing is left. You get the positions of the whole flights, because
half a flight is seldom what was judged; `--no-whole-flights` gives only those inside the filters.

The folder contains the tables [of every export](guide.md#export) and more:

- `flights` and `points` have the label in a column such as `flight_rules`, and beside it `flight_rules_agreement`,
  `flight_rules_people` and `flight_rules_carried`. If the recording has a column with the same name itself, like the
  example day, that one becomes `flight_rules_source`.
- `labels` is a label set with everything that was said about these flights. You can open it, and
  `visualizair labels merge gold/labels north-germany` brings changes back into your own set.
- `README.txt` and `about.json` say how many flights have which value, how many were left out and why, and which version
  of the set this is.
- `SHA256SUMS` has a checksum of each file, so that others can see that they have the same set. In the folder,
  `sha256sum --check SHA256SUMS` compares them on Linux.

For a publication, keep the folder as it is and give its checksums. If you label on, make a new export under another
name, because a paper needs the set with which its numbers were made.

`--anonymous` removes the names of the people, not those of the aircraft: addresses and callsigns stay, and so do labels
that are texts. The licence of the recording holds for the gold set, too, so what is made from OpenSky data may not be
passed on.

## What to tell a model, and what not

A model that is tested in the wrong way looks better than it is. These points are the usual reasons:

- **The same aircraft must not be on both sides.** A glider tug flies the same pattern every day, and a model that has
  seen it before only recognises it. Split by aircraft, not by flight. `about.json` names the column in `split_by`.
- **Split by time as well** if the model shall later judge new days. Teach it with earlier flights and test it with
  later ones.
- **Do not give it the answer.** `not_features` in `about.json` lists the labels, their companions, and what identifies
  an aircraft or a flight. The program cannot know what your own columns mean. In the example day, `operation` nearly
  says what the flight rules are, and in real data the transponder code 7000 does the same in much of Europe. Whether a
  model may see that is part of your question, so decide it yourself.
- **Flights on which people agree are the easy ones.** With `--checked`, the difficult flights are missing, and the
  result says nothing about them. Write down how many were left out, which is in `README.txt`.
- **A label from a rule is no truth.** If a model is tested with the labels of the rule that has taught it, it only
  shows that it has understood the rule.

This example needs pandas. It reads the gold set, takes out the columns of that list, and splits by aircraft and by
time:

```python
import hashlib
import json
from pathlib import Path

import pandas as pd

labels = json.loads(Path("gold/about.json").read_text(encoding="utf-8"))["labels"]
flights = pd.read_parquet("gold/flights.parquet")

answer = flights["flight_rules"]
features = flights.drop(columns=labels["not_features"], errors="ignore")

# About a fifth of all aircraft. The same aircraft is always on the same side, in every export.
for_test = flights[labels["split_by"]].map(lambda key: hashlib.sha256(key.encode()).digest()[0] < 51)
later = flights["start"] >= "2026-06-26T14:00Z"

train = features[~for_test & ~later]
test = features[for_test & later]
```

The flights that are neither in `train` nor in `test` belong to an aircraft or a time of the other side, so they are
left out. With a small set that can be many, and with the few labels of this page nothing remains for the test.

## In Python

Everything can be done in a notebook, too. `vz.labels.create("North Germany")` makes a set, and this uses the one from
above:

```python
import visualizair as vz

vz.labels.set_me("ab")
ds = vz.open("example-day")
rules = vz.labels.open("north-germany")

rules.add_column("Operation", "choice", ["Arrival", "Departure", "Pattern", "Transit"])
flights = [number for (number,) in ds.sql("SELECT flight_id FROM flights WHERE callsign = 'QXWAK'").fetchall()]
rules.set(ds, flights, "flight-rules", "vfr", seen=[], note="Flies around a field")

rules.table("flight-rules", ds)  # one row per flight with a label
rules.wide(ds)  # one row per flight, one column for each column of the set
rules.history(ds, flights[0])  # everything that was ever said about it, with the time
```

`seen=[]` states that nobody had seen the labels of others. Without it, this counts as not known. `rules.decide` settles
a difference like the card in the page, and `vz.export` takes the options of the export as arguments:

```python
vz.export(ds, "gold-checked", labels="north-germany", label_columns=["flight-rules"], checked=True)
```

This one is still empty here, because nobody has checked the labels. If you only want a table,
`visualizair labels export` writes one row per flight, with the number that it has in this recording. You can join it
with your own queries:

```sh
visualizair labels export north-germany example-day --out labels.csv
```

```python
ds.sql("""
    SELECT given.flight_rules, count(*) AS flights, avg(distance_km) AS km
    FROM flights JOIN 'labels.csv' AS given USING (flight_id) GROUP BY ALL
""")
```

## Limits

- A label belongs to a whole flight, not to a part of it.
- Nobody is asked for a password, so a short name is a matter of trust, and everybody who can write into the folder can
  add labels under any name.
- There is no list of tasks that shares out the flights among people, no proposal which flight to label next, and no
  statistics of agreement such as Cohen's kappa. `history` in Python gives you the labels of each person for that.
- A set of a newer version of the program is not opened, so that an older one does not misread it. The page and
  `visualizair labels list` then say that you need an update.
- With 160,000 flights and 100,000 invented labels, reading the set took up to two seconds and a further label 22 to 33
  milliseconds. In the page we have tried up to 51,000 labels.

**Labelling is new, and much of it was only tried on one computer with Linux, in Chromium.** Differences and decisions
between people were tried with invented labels, not by a team over weeks. In Firefox only the automatic tests have run.
Nobody has tried it yet on Windows or macOS, in Safari, on a touch screen, with a screen reader, or on a cloud or
network drive, nor what happens when a real disk is full or the power fails. Copy the folder of your set now and then,
and please [tell us](https://github.com/wurzelDeveloper/visualizair/issues) what goes wrong.
