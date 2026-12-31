# Label flights

Some things about a flight are in no data, such as whether it flew under visual or instrument flight rules, or what the
pilot was training. A person who looks at the track can often say it, and this page shows how to write that down as
*labels*, check the labels of others, and make a data set from them with which you can teach and test a program. The
examples use the invented day of [Getting started](getting-started.md#make-the-example-day). A second page, [How labels
are stored](label-files.md), explains every file and field for those who take over a set, read it with programs of their
own, or have to repair it.

- [What a label set is](#what-a-label-set-is)
- [Your first labels](#your-first-labels)
- [A labelling project from start to finish](#a-labelling-project-from-start-to-finish)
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

The folder of the set is therefore the original. Back it up, and send a copy of it to those who label with you. Two
other things can be made from it. A [gold set](#a-gold-set-for-machine-learning) is a new folder with flights, their
positions, the labels on which one can rely and a `README.txt`, and it is what you send to somebody who wants to use or
judge the result. A [table](#in-python) with one row for each labelled flight is for a spreadsheet or queries of your
own.

New sets are made in `visualizair/labels` in your data folder (`~/.local/share`, on Windows `%LOCALAPPDATA%`), or in a
folder that you [choose yourself](#work-together). With Docker they lie in the volume, unless you [give the container a
folder](docker.md#folders) for them. [How labels are stored](label-files.md) shows what is in such a folder.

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

In a terminal, these commands make the same set, which the sections from [Columns](#columns) on use in their examples:

```sh
visualizair labels me ab
visualizair labels new "North Germany"
visualizair labels column north-germany "Flight rules" --value VFR --value IFR --value "Cannot tell"
visualizair labels info north-germany example-day
```

`north-germany` is the name of the folder of the set, and it is made from the title. `visualizair labels list` names all
sets in your data folder. No command gives a single label, because that is done in the page or [in Python](#in-python),
but a whole table of labels can be [imported](#labels-that-you-have-already).

## A labelling project from start to finish

If several people label and others are to rely on the result, a few things have to be settled before the first real
label. This section is a plan for such a project. It says in which order to do what, and the sections below explain each
step in detail. One person, here called the lead, makes the set, collects the copies and exports the result.

The commands use the example day and sets of their own in a folder `study`, so you can rehearse the whole way before
anybody begins. Type all of them in the folder that contains `example-day`, because the paths begin there, and set your
short name first with `visualizair labels me ab` if you have not done so yet.

### 1. Settle on the recording

Labels belong to flights, and which flights there are depends on the recording: on its area and its highest altitude,
and on the options with which the import splits tracks. Therefore choose the recording first, and keep it until the
project is over. If you import it again with other options, the labels are not lost, but some of them [no longer fit
exactly](#why-a-label-stays-with-its-flight).

- **Write down how the recording was made**: the source, the complete command of the import or the settings of the
  download, and the version from `visualizair --version`. The file `manifest.json` in the folder of the recording has
  most of it, with the import options under `options`.
- **Give everybody the same recording.** Copy its folder if the [licence](../README.md#licences) allows that. OpenSky
  data may not be passed on, so there everybody who has access gets the files from the source and imports them with the
  same command. Then compare what `visualizair info example-day` says, because the numbers of flights and points have to
  be the same.

### 2. Make the set, and write down what the values mean

The lead makes the set in a folder for the project, and keeps the two commands, because they are needed again. The first
set is for a trial:

```sh
visualizair labels new "Flight rules trial" --folder study/labels
visualizair labels column study/labels/flight-rules-trial "Flight rules" --value VFR --value IFR --value "Cannot tell" --description "The rules for most of the flight. Cannot tell: neither the track nor the squawk shows it"
```

Give the path of the set in all commands, as shown here. The program prints a proposal for the next command that has
only the name of the set, but for a set in a folder of your own this works only together with
[`--labels-from`](#work-together).

The others get a copy of the folder `flight-rules-trial` and do not make a set of their own, because two sets are
different ones even if they have the same title. The description stands beside the buttons, so it should say where the
border between two values lies. It can have 2,000 characters, and longer definitions with pictures of typical flights
belong in a file beside the set, such as `study/README.md`. [Columns](#columns) shows which kinds of columns there are.

Everybody puts the copy into the same place, `study/labels`, and opens the page with it:

```sh
visualizair serve . --labels-from study/labels
```

The page then asks for a short name, and proposes the one that you have set in the terminal. **Take different ones**,
because what two people say under one name counts as the opinion of one person.

### 3. Try it on the same flights

Let everybody label the same 20 to 50 flights in the trial set, without talking about them. Since the program has no
list of tasks, agree on a time window that holds about as many, and let each of you type it in at the timeline. On the
example day, for instance, 29 flights were received between 04:00 and 04:30 UTC, but 80 between 13:00 and 13:10. Then
the lead [merges the copies](#work-together) and compares.

For the comparison, Cohen's kappa is the usual number. It says how much more often two people agree than they would by
chance, so 1 is complete agreement and 0 is no more than chance. The program does not calculate it, but a few lines of
Python do. To see how that works before anybody has labelled, make a set only for the rehearsal, and invent the labels
of two people in it. Do not take the trial set for this, because invented labels cannot be deleted from it, and a set
that you delete and make again is a different one, into which the copies of the others can no longer be merged:

```sh
visualizair labels new "Rehearsal" --folder study
visualizair labels column study/rehearsal "Flight rules" --value VFR --value IFR --value "Cannot tell"
```

```python
import random

import visualizair as vz

ds = vz.open("example-day")
rehearsal = vz.labels.open("study/rehearsal")
flights = ds.sql("""
    SELECT flight_id, lower(flight_rules) FROM flights
    WHERE start BETWEEN '2026-06-26 13:00Z' AND '2026-06-26 13:30Z' ORDER BY flight_id
""").fetchall()

chance = random.Random(1)
for person in ("ab", "cd"):
    for flight, rules in flights:  # each of them cannot tell about one flight in ten
        answer = rules if chance.random() < 0.9 else "cannot-tell"
        rehearsal.set(ds, flight, "flight-rules", answer, by=person, seen=[])
```

This compares each pair of people. It takes only answers that were given without having seen the others, because all
others say little about whether the values are clear. For the real trial, open `study/labels/flight-rules-trial` in it
instead:

```python
from collections import Counter
from itertools import combinations

import visualizair as vz


def first_answers(labels, ds, column):
    """What each person said last without having seen the others: {person: {flight: value}}"""
    found = {}
    for flight in labels.wide(ds, [column])["flight_id"].to_pylist():
        for label in reversed(labels.history(ds, flight)):  # the oldest first
            if label["column"] == column and label["fit"] == "exact" and label["seen"] == []:
                found.setdefault(label["by"], {})[flight] = label["value"]
    return found


def kappa(pairs):
    """Cohen's kappa for the answers of two people, with one pair for each flight."""
    one, two = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    same = sum(a == b for a, b in pairs) / len(pairs)
    by_chance = sum(one[value] * two[value] for value in one) / len(pairs) ** 2
    return (same - by_chance) / (1 - by_chance)


ds = vz.open("example-day")
answers = first_answers(vz.labels.open("study/rehearsal"), ds, "flight-rules")
for one, two in combinations(sorted(answers), 2):
    both = sorted(answers[one].keys() & answers[two].keys())
    pairs = [(answers[one][flight], answers[two][flight]) for flight in both]
    pairs = [pair for pair in pairs if None not in pair]  # None: taken back
    if not pairs:
        continue  # these two have no flight in common
    print(f"{one} and {two}: {len(pairs)} flights, kappa {kappa(pairs):.2f}")
    for (a, b), number in Counter(pair for pair in pairs if pair[0] != pair[1]).most_common():
        print(f"  {number} times {one} says {a} and {two} says {b}")
```

With the invented labels, it prints:

```text
ab and cd: 64 flights, kappa 0.66
  3 times ab says ifr and cd says cannot-tell
  3 times ab says cannot-tell and cd says vfr
  2 times ab says cannot-tell and cd says ifr
  1 times ab says vfr and cd says cannot-tell
```

It works for columns with one of several values, and for yes or no. If both people have given the same single value to
all flights, kappa is not defined, and the last line of the function divides by zero. If one value is rare, a few
flights change the number a lot, so always give the number of flights with it. Labels that were
[imported](#labels-that-you-have-already) are not in it, because nobody knows whether those people had seen each other's
answers. Which kappa is good enough depends on your question, so agree on a value before the trial.

Now talk about the flights on which you differ. If the reason is the meaning of a value, make the description clearer,
and try again with other flights:

```sh
visualizair labels column study/labels/flight-rules-trial "Flight rules" --description "The rules for most of the flight, also if it changed on its way. Cannot tell: neither the track nor the squawk shows it"
```

### 4. Label, each for yourself

When the description is settled, the lead makes the real set with the same two commands, another title and the final
description. The trial stays apart, so that labels from before the rules were clear do not get into the gold set:

```sh
visualizair labels new "Flight rules study" --folder study/labels
visualizair labels column study/labels/flight-rules-study "Flight rules" --value VFR --value IFR --value "Cannot tell" --description "The rules for most of the flight, also if it changed on its way. Cannot tell: neither the track nor the squawk shows it"
visualizair labels info study/labels/flight-rules-study
```

Everybody gets a copy of the folder `flight-rules-study`, puts it beside that of the trial, opens the page as before and
chooses this set in the tab **Labels**. [Label many flights](#label-many-flights) shows the fast way with the keyboard.
Some rules help:

- **Work on copies of your own** until all of you are done. You then see no labels of others, the filter **Without a
  label** shows what *you* still have to do, and each label counts as given without influence.
- **Write down who labels what.** The program does not share out the flights, but days and hours are easy to agree on,
  such as odd days for one and even days for the other. A flight that crosses midnight is then in both parts, which does
  no harm.
- **Let everybody label a common part as well**, for example one day in ten, to show how well you agree in the main
  round. For a gold set in which every value is checked by a second person, two people have to label every flight.
- **Copy your folder now and then**, and send it to the lead, who sees early if something goes wrong.

### 5. Compare, and decide

The lead takes in the copies, one after the other. A copy that comes a second time with more labels is no problem:

```text
visualizair labels merge COPY study/labels/flight-rules-study
```

Then calculate kappa for the common part as above, with the path of this set, and note it with the number of flights.
After that, look at each flight under **People differ** together and [decide](#check-the-labels-of-others). The first
answers stay in the files, so kappa can still be calculated later.

Look also at the flights that are *Unclear*, and at those with *Cannot tell*. If there are many of one kind, that is a
result, too, and it belongs in the description of the data set.

### 6. Export the gold set, and freeze it

```sh
visualizair export example-day --out study/gold-1 --labels study/labels/flight-rules-study --label-column flight-rules --checked
```

`--checked` takes only what two people or a decision agree on, and [A gold set for machine
learning](#a-gold-set-for-machine-learning) explains the other options. Read `README.txt` in the new folder, which says
how many flights were left out and why.

From then on, nobody changes this folder. Keep a copy in another place, and give the checksums in `SHA256SUMS` where you
write about the data. If you correct labels later, export again as `gold-2`, so that it stays clear with which set a
result was made.

In a rehearsal the real set is still empty, so take `study/rehearsal` in this command. When you have seen enough, delete
that folder and its export.

### 7. Hand it over

Somebody who continues your work, such as the next student, needs these things:

- [ ] this program in the version that you have used, and [how to install it](getting-started.md)
- [ ] the recording, or, if it may not be passed on, the source and the complete command with which you made it
- [ ] the folder of the set, for example `study/labels/flight-rules-study`, with the labels of everybody merged into it.
      This is the original with which one can go on labelling
- [ ] the gold sets that were exported, unchanged, and for which paper or model each one was used
- [ ] what the values mean, if that is more than the description of the column says, and who the short names are, as far
      as they agree to that
- [ ] who has labelled which part, kappa with the number of flights, and what is still to do
- [ ] this page, and [How labels are stored](label-files.md)

Before you give it away, check [what a set says about people and flights](#work-together). Whoever goes on labelling
first takes a new short name with `visualizair labels me NAME`, because under the name of somebody else, the new labels
would replace the old opinions instead of standing beside them.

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
`blind` (how many of them had not seen the others), `carried` (whether the label was given for a [longer or shorter
flight](#why-a-label-stays-with-its-flight)), `how` and `labelled_at`. All of them can stand in the condition, for
example `value = 'vfr' AND agreement IN ('agreed', 'decided')`. An analysis of your own can use them, too, as [the guide
for plugins](plugins.md#labels-and-the-columns-of-the-points) shows. [From the lines to the value of a
flight](label-files.md#from-the-lines-to-the-value-of-a-flight) says exactly how these columns are calculated, and what
`how` can be.

## Work together

Everybody writes into a file of their own, which only ever grows. Therefore copies of a set can be put together in any
order, as often as you like, and nothing is lost or counted twice.

**With copies.** Give the folder of the set to somebody, for example on a memory stick or by mail. Anyone who does not
have the set yet copies it into their own folder for label sets, whose path is in the tab **Labels** under **Work
together**. When the copy comes back, take in what is new in it:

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
there twice count once. This follows from [how the files are made](label-files.md#the-folder-of-a-set), but nobody has
tried it on a real drive yet.

**On one server.** If several people open the page of the same server, each of them types a short name of their own in
their own browser.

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
- `--value` gives a value another name, here for the question mark of the old table. A value that the set does not have
  is added as a new one, also if it is only a typing mistake. `visualizair labels info north-germany` lists all values
  with their numbers. If you find a mistake there, correct the table and import it again, which replaces the wrong
  label, and stop offering the wrong value with `visualizair labels column` and `--retire`.
- Usual names of the other columns, such as `icao24`, `callsign`, `first_seen` or `end_time`, are recognised, and
  `--aircraft`, `--callsign`, `--start` and `--end` name unusual ones. Times without a zone count as UTC, which the
  report says.
- `--at` names the column with the time of labelling, if the table has one. A label without it never replaces what the
  same person has said in the program.

With the recording at the end, the report also says how the labels meet its flights. In this example, the label of QCVMW
covers two flights of the recording, so both have their value only from a label for a longer flight, and the label of
QNONE finds no flight at all. If you run the same import again, nothing is added.

**The answers of a rule or a model** come in the same way, from a file with the same columns except that for the person,
such as this one:

```csv
icao24,callsign,start,end,rules
d19531,QXWAK,2026-06-26T13:10:45Z,2026-06-26T13:35:27Z,VFR
d19531,QXWAK,2026-06-26T15:02:18Z,2026-06-26T15:32:41Z,VFR
```

If you save it as `speed-rule.csv`, this command brings it in, with `--by-rule` and a name instead of a person:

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
the beginning there are no others. *Cannot tell* is a value like all others, so the flights that have it are in the gold
set as well. Take them out before you teach a model, and write down how many there were.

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
  `visualizair labels merge gold/labels north-germany` brings changes back into your own set, except from an export
  without names.
- `README.txt` and `about.json` say how many flights have which value, how many were left out and why, and from which
  set they are, with a fingerprint of its files at that moment.
- `SHA256SUMS` has a checksum of each file, so that others can see that they have the same set. In the folder,
  `sha256sum --check SHA256SUMS` compares them on Linux.

[What is in a gold set](label-files.md#what-is-in-a-gold-set) explains each label column and each field of `about.json`.

For a publication, keep the folder as it is and give its checksums. If you label on, make a new export under another
name, because a paper needs the set with which its numbers were made.

`--anonymous` removes the names of the people, not those of the aircraft: addresses and callsigns stay, and so do labels
that are texts. The licence of the recording holds for the gold set, too, so what is made from OpenSky data may not be
passed on.

## What to tell a model, and what not

A model that is tested in the wrong way looks better than it is. These points are the usual reasons:

- **The same aircraft must not be on both sides.** A glider tug flies the same pattern every day, and a model that has
  seen it before only recognises it. Split by aircraft, not by flight. `about.json` names the column in `split_by`.
- **Split by time as well** if the model is meant to judge new days later. Teach it with earlier flights and test it
  with later ones.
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

`seen=[]` states that the person had not seen what others say about these flights. Without it, this counts as not known.
`wide` returns a table of pyarrow, and `table` one of visualizAIR, which has it as `.arrow`. Each entry of `history` has
the fields of the [line in the file](label-files.md#lines-that-are-labels), except those that name the flight, and two
more: `fit` is `exact` if the label was given for exactly this flight and `part` if for a longer or shorter one, and
`counts` says whether the value of the flight comes from it.

This finds the flights on which people differ, with what each of them says, and settles one of them like **Decide:** in
the page. So that there is one, `cd` says something else first:

```python
rules.set(ds, flights[0], "flight-rules", "ifr", by="cd", seen=[])

for row in rules.wide(ds, ["flight-rules"]).to_pylist():
    if row["flight_rules_agreement"] == "differ":
        said = [label for label in rules.history(ds, row["flight_id"]) if label["column"] == "flight-rules"]
        print(row["flight_id"], [(label["by"], label["value"]) for label in said if label["counts"]])

rules.decide(ds, flights[0], "flight-rules", "vfr", note="Squawk 7000 from start to end")
```

`vz.export` takes the options of the export as arguments:

```python
vz.export(ds, "gold-checked", labels="north-germany", label_columns=["flight-rules"], checked=True)
```

Here it has only the flight that was decided, because nobody has checked the other labels. If you only want a table,
`visualizair labels export` writes one row per labelled flight, with the number that it has in this recording. Unlike a
gold set, it also has the flights on which people differ, without a value, and those that only a rule has judged. The
column `flight_rules_agreement` tells them apart. You can join the table with your own queries:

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
  statistics of agreement such as Cohen's kappa. [The plan for a project](#a-labelling-project-from-start-to-finish)
  says how to manage without them, and has a few lines of Python for kappa.
- A set of a newer version of the program is not opened, so that an older one does not misread it. The page and
  `visualizair labels list` then say that you need an update. Other messages about a set are explained in [What the
  messages mean](label-files.md#what-the-messages-mean).
- With 160,000 flights and 100,000 invented labels, reading the set took up to two seconds and a further label 22 to 33
  milliseconds. In the page we have tried up to 51,000 labels.

**Labelling is new, and much of it was only tried on one computer with Linux, in Chromium.** Differences and decisions
between people were tried with invented labels, not by a team over weeks. On Windows and macOS and in Firefox, no person
has worked with labels yet, and only automatic tests have run. GitHub runs them after every change: those of the engine
and the server on Linux, Windows and macOS, and those of the page in Chromium on Linux and Windows and in Firefox on
Linux. The page with its labels is therefore not tested in any browser on macOS. Nobody has tried labels yet in Safari,
on a touch screen, with a screen reader, or on a cloud or network drive, nor what happens when a real disk is full or
the power fails. [Copy the folder of your set](label-files.md#back-up-move-and-restore) now and then, and please [tell
us](https://github.com/wurzelDeveloper/visualizair/issues) what goes wrong.
