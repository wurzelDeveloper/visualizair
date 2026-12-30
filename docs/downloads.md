# Download flights

If you have no recordings of your own, or want another day, visualizAIR can get flights for you from adsb.lol and from
the OpenSky Network. You choose a day, some hours and an area, and what comes back is a normal recording that you open
like any other. All of this is optional: nothing is downloaded unless you start it, and without the package
`visualizair-downloads` the program does not even know where flights could come from.

**The three sources of OpenSky have only been tested against an imitation so far.** We built it from OpenSky's
documentation, and the real service has never been asked, so the first real downloads may still show something that we
did not expect. If one fails, please [tell us](https://github.com/wurzelDeveloper/visualizair/issues) what the message
says. The hours of adsb.lol were tried with real files and compared with the complete data, while the present download
of whole days has only been tried with pieces of real files and with one real day that adsb.lol had published
incomplete.

If you have access to OpenSky's historical database, go straight to [days around an airport](#days-around-an-airport),
[what one download may hold](#what-fits-into-one-download), [how to ask for less](#ask-for-less) or
[what happens when a query is ended](#when-a-query-is-ended). The whole page has these sections:

1. [Which source for what](#which-source-for-what)
2. [In the page](#in-the-page)
3. [In a terminal or a notebook](#in-a-terminal-or-a-notebook)
4. [OpenSky, past days](#opensky-past-days)
5. [OpenSky with an API client](#opensky-with-an-api-client)
6. [adsb.lol](#adsblol)
7. [Your keys](#your-keys)
8. [When a download stops](#when-a-download-stops)
9. [Licences and terms](#licences-and-terms)
10. [Other sources, and files that you have already](#other-sources-and-files-that-you-have-already)

## Which source for what

| You want | Take | You need |
|---|---|---|
| past days in detail: around an airport, in an area, the flights of an airport or single aircraft | `opensky-history`: OpenSky, past days | access to OpenSky's historical database, which researchers can apply for |
| real traffic at once, without signing up anywhere | `adsblol-hours`: adsb.lol, a few hours | nothing |
| a whole day with exact times and types of aircraft | `adsblol-day`: adsb.lol, a whole day | nothing but time, as it is 1 to 5 GB |
| what is happening around you right now | `opensky-area`: OpenSky, an area in the last hour | an account at OpenSky, and a key |
| who flew to and from an airport in the last weeks | `opensky-airport`: OpenSky, flights at an airport | an account at OpenSky, and a key |

They differ most in how dense the positions are, and that decides which questions you can ask:

| | Positions | Not in the data | How far back | What it costs |
|---|---|---|---|---|
| `opensky-history` | up to one per second | types and registrations | 2016 | one query for a day around an airport, more for larger areas; area and time are limited |
| `adsblol-hours` | one every 10 to 20 seconds, 30 in 2023, with times that are up to one step too early | course, vertical rate, GPS altitude, types, origin and destination | 16 February 2023 | about 20 to 60 MB per hour in 2026 |
| `adsblol-day` | all that were received, half of them within 5 seconds of the one before | origin and destination | 16 February 2023 | 1 to 5 GB per day |
| `opensky-area` | one every 5 to 60 seconds, as you choose | types and registrations | 55 minutes | 1 to 4 credits per moment |
| `opensky-airport` | only where direction or height change, and at the latest after 15 minutes | speed, vertical rate, types | 29 days | up to 30 credits per flight |

For holding patterns, turns or the distance between aircraft, take `opensky-history` or `adsblol-day`. The other three
are good for an overview, for density maps and for counting flights. If you want to count landings and take-offs, do not
use `adsblol-hours`, which shows [too many of them](#adsblol).

## In the page

1. Click the name of the recording at the top, and then **Download flights…** If there is no recording yet, the button
   is on the welcome page.
2. Choose a source. The words behind its name say whether you need a key or access, and below the list you read what it
   has.
3. Fill in day, time and area. The area is given in degrees, and **Use the map's view** takes the part of the map that
   you see. All times are UTC. Choices that few people need, such as altitudes, are folded away under **More options**.
4. Read the line above the button **Download**, which says how much will be downloaded, or how many credits or queries
   it takes. It follows your choices.
5. If the source has terms, read them and tick **I agree to these terms**. Then click **Download**.

![The form for past days of OpenSky, with a week around Hamburg. The text above the button says how many queries it takes](images/download.webp)

You can close the window meanwhile, because the button in the top bar shows how far the download is and leads back to
it. A second download waits until the first one is done, whereas your own files can be imported at any time. At the end
the new recording opens, or the page offers to open it if you have gone on with something else. If there is something
that you should know about it, such as an hour that was missing at the source, a note says so. The note goes when you
open another recording, but you find it again, together with the source, the time and your choices, when you click on
the source at the lower edge of the map.

If **Download flights…** is missing, the package is not installed, and [Getting started](getting-started.md#install)
shows how to add it. If the form is grey, the line at its top says why: either the server was started with `--offline`,
or it has no folder for new recordings because it shows only single ones.

## In a terminal or a notebook

The first command lists the sources, and the second one explains the options of one of them with their defaults. With
`--dry-run`, the third one says what a download would cost and downloads nothing:

```sh
visualizair download
visualizair download adsblol-hours --help
visualizair download adsblol-hours --set date=2026-12-29 --set start=09:00 --area 5.5,47,15.5,55.5 --dry-run
visualizair download adsblol-hours --set date=2026-12-29 --set start=09:00 --area 5.5,47,15.5,55.5 --out germany-hour
visualizair serve germany-hour
```

The last download is an hour over Germany. When we tried it on 30 December 2026, it took 25 MB and about half a minute
and became a recording with 1,363 flights and 136,264 positions.

| Option | Meaning |
|---|---|
| `--set NAME=VALUE` | one of the choices that `--help` lists. Can be given more than once |
| `--area W,S,E,N` | west, south, east, north in degrees |
| `--out FOLDER` | the new recording. Without it, the name follows from your choices |
| `--overwrite` | replace a recording of this name |
| `--keep` | keep the downloaded files beside the recording, in `FOLDER-download`, so that you can [import them again](#import-kept-files-again) |
| `--accept-terms` | agree to the terms of the source without being asked, once you have read them |
| `--dry-run` | only say what would be downloaded |

With Docker, type `docker run --rm -it -v vz-data:/data visualizair` in front, and leave out the first `visualizair`.
The `-it` lets the program ask you something, such as whether you agree to the terms:

```sh
docker run --rm -it -v vz-data:/data visualizair download adsblol-hours --set date=2026-12-29 --set start=09:00 --area 5.5,47,15.5,55.5 --out germany-hour
```

In Python, the options are arguments:

```python
import visualizair as vz

ds = vz.download("adsblol-hours", "germany-hour", date="2026-12-29", start="09:00", area=(5.5, 47, 15.5, 55.5))
```

A source with terms also needs `accept_terms=True`, which means that you have read them. A key is never an argument,
because it would stay in the notebook, so [save it first](#your-keys).

### Import kept files again

With `--keep`, or `keep=True` in Python, the folder `FOLDER-download` stays beside the recording, and with it a file
`import-options.json`, which holds the units, the source, the licence and the notes of the download. If you import this
folder, in the page or in the terminal, the program reads that file and does not ask you for what the source has said
already:

```sh
visualizair import germany-download --out austria --area 9.5,46.3,17.2,49.1
```

What you state yourself, such as another area here, goes before the file, and the new recording also remembers the
download. Choose the folder alone, because the file is not used if you import several folders at once or add files that
it does not name, and a note then says so. An area outside of the first one only makes sense for the kept files of
`adsblol-day`, which hold the whole world. Those of the other sources have only what you asked for.

## OpenSky, past days

This is the best source for research, because it has up to one position per second since 2016, with speed, direction and
both altitudes. It is OpenSky's historical database, which is called Trino, and it is not open to everybody. Researchers
of universities, public bodies and aviation authorities can apply for access at
[OpenSky](https://opensky-network.org/my-opensky/request-data) with an ordinary account. An
[API client](#opensky-with-an-api-client) does not open this database.

| You want | In the terminal | In the page |
|---|---|---|
| everything around an airport | `--set airport=EDDH` | **Airport** |
| the same, further out | `--set airport=EDDH --set radius=40` | **Airport** and **Radius around the airport** |
| only the flights to and from the airport | `--set airport=EDDH --set traffic=flights` | **Airport**, and **Traffic of the airport** set to *flights* |
| everything in an area | `--area 5.5,47,15.5,55.5` | **Area**, with no airport |
| certain aircraft | `--set aircraft=3c6444,4b1815` | **More options**, **Aircraft** |
| whole days | `--set date=2025-07-10 --set days=7` | **Day** and **Or whole days** |
| some hours | `--set date=2025-07-10 --set start=08:00 --set hours=3` | **Day**, **From** and **Hours** |

`days` counts from 00:00 UTC, and as soon as you set it, `start` and `hours` no longer matter. If you give an airport
and an area together, you get only what lies in both. Add `--dry-run` to any of the commands below, and you see how many
queries it takes without asking OpenSky for anything.

### Days around an airport

This is a day within 25 nautical miles of Hamburg, and a week there up to 10,000 ft:

```sh
visualizair download opensky-history --set airport=EDDH --set date=2025-07-10 --set days=1 --out eddh-day
visualizair download opensky-history --set airport=EDDH --set date=2025-07-10 --set days=7 --set max_altitude=10000 --out eddh-week
```

In Python, the second one is:

```python
ds = vz.download(
    "opensky-history", "eddh-week", airport="EDDH", date="2025-07-10", days=7,
    max_altitude=10000, accept_terms=True,
)
```

The program asks for each day with one query, as long as OpenSky answers quickly enough. It is known from practice that
a day within 25 NM and up to 10,000 ft works in this way. The radius can be 5 to 100 NM and is half the side of a square
around the airport, so the corners reach further out. An aircraft that leaves this square for some moments and comes
back is joined by a straight line there. Without `--out`, the name of the recording follows from your choices, such as
`opensky-EDDH-below-10000ft-2025-07-10-7d`.

### Areas, flights of an airport and single aircraft

```sh
visualizair download opensky-history --set date=2025-07-10 --set start=08:00 --set hours=3 --area 5.5,47,15.5,55.5 --out germany-morning
visualizair download opensky-history --set airport=EDDH --set traffic=flights --set date=2025-07-10 --set days=1 --out eddh-flights
visualizair download opensky-history --set aircraft=3c6444,4b1815 --set date=2025-07-10 --set days=1 --out two-aircraft
```

**In an area** you get all traffic, and the airports of origin and destination are estimated by visualizAIR from the
tracks. Give every recording a name with `--out`, because the proposed name is the same for two different areas.

**The flights of an airport** come with origin and destination as OpenSky has estimated them, and with their whole way
as far as it falls into the chosen time, also far away from the airport. The program first fetches OpenSky's list of
flights and then the positions of these aircraft. In this list, the beginning or the end of some flights is unknown, or
two flights of one aircraft overlap. They are kept and divided by their callsigns, by the time on the ground or by a
pause between the positions, and notes in the recording say how many flights this concerns and what was assumed. Such a
download needs about twice as much space on the disk while it runs, because the positions are sorted into flights only
at the end.

**Aircraft** are given by their ICAO 24-bit addresses, up to 50 of them, separated by commas or spaces.

### Sign in

Soon after the start, the page shows a button **Sign in at trino.opensky-network.org**, and the terminal prints an
address. Both lead to OpenSky's own page, where you sign in as usual, and the download goes on by itself. You have ten
minutes for this. The address is for you alone, so do not pass it on.

visualizAIR never sees your password. What it gets is a pass that it keeps in memory only and never writes down. The
next download from the page or the terminal therefore asks you again, and in a long one you may be asked twice. In a
notebook, the pass serves for further downloads until it runs out or you restart the notebook.

### What fits into one download

Many researchers share this database, and OpenSky does not want large regions to be copied out of it. It suspends
accounts that go on doing so. visualizAIR therefore refuses a download if its area in square degrees times its hours is
more than 6,500. This limit is ours, not a number of OpenSky. The form and `--dry-run` say what fits:

| You choose | At most in one download |
|---|---|
| 25 NM around an airport | 31 days, which is the most for any download |
| 100 NM around an airport | about 14 days at Hamburg, and more nearer to the equator |
| Germany, as `5.5,47,15.5,55.5` | 70 hours, so two whole days |
| Europe with its seas | 2 or 3 hours, depending on the box |
| the flights of an airport, or a list of aircraft | 7 days, or longer if you also give a small area |

If your research needs more, ask OpenSky for another way (contact@opensky-network.org) instead of downloading piece by
piece.

### Ask for less

The less you ask for, the sooner you have it, and the fewer resources you take from others. Most of these choices are
under **More options** in the page:

| Choice | Effect |
|---|---|
| `radius`, or a smaller `--area` | fewer aircraft, and longer pieces of time per query |
| `max_altitude`, in ft | nothing above it. Positions on the ground and those without an altitude stay |
| `min_altitude`, in ft | nothing below it. Positions without an altitude are left out |
| `squawk` | only these transponder codes, up to 20 of them, such as `7000` for VFR flights in Germany |
| `aircraft` | only these aircraft, up to 50 |
| `every` | one position every 2, 5, 10 or 30 seconds instead of every second. For a density map, 5 or 10 are enough |

Altitudes are barometric, as aircraft send them. All of these choices go into the query, so OpenSky sends less. Whether
it also has to read less for them is not known.

**A limit for the altitude and a transponder code cut flights.** A flight is in the recording only while the condition
holds: with `max_altitude=10000` a departure ends where it climbs through 10,000 ft, and a flight that gets another code
from the controller disappears at this moment and may come back later. It then has a gap, or it becomes two flights. Its
first or last position is therefore not where it began or ended, and its length and duration are those of the part that
is left. With a lowest altitude, landings and take-offs are missing altogether. A note in the recording names the
condition, so that you still know this in a year. The area and the radius cut flights in the same way at their edge.

This gets the VFR traffic around Hamburg on one day, as far as it uses this code:

```sh
visualizair download opensky-history --set airport=EDDH --set date=2025-07-10 --set days=1 --set squawk=7000 --out eddh-vfr
```

### How the program spares the database

A query that runs for more than about five minutes is ended by OpenSky, and what it has read until then was in vain. The
program is therefore careful with the size of its queries:

- There is only one query at a time, with a pause of 1 to 10 seconds between two of them, so that others get their turn.
- The first query suits the size of the area. It asks for a whole day around an airport up to about 40 NM, for ten
  minutes of an area like Germany, and for five minutes of Europe. Before it, the program asks OpenSky how much this
  query would read, which itself reads nothing.
- What a query takes decides about the next one. The aim is about a minute for each, and the next one usually asks for
  at most twice as much time. A small area stays at one query per day if it takes up to two and a half minutes, because
  few queries are better than many. If shorter pieces turn out to read as much as longer ones, the program goes back to
  longer ones.
- The program itself ends a query after four minutes, before OpenSky does it. The time in which it waits for its turn
  does not count.
- If the first three queries, for at least three hours in all, find no position, the download stops, because the choices
  are probably wrong. If they are right, start it again, and it goes on with the next hours. The flights of an airport,
  a list of aircraft, transponder codes and a lowest altitude are exceptions, because empty hours are usual there.

While a query runs, you see its hours, how long it has been running, how many positions have arrived, and how much
OpenSky has read for you so far. How long a download takes depends on how busy OpenSky is, and we have not measured it.

### When a query is ended

This is nothing to worry about, and usually you do not have to do anything. If a query was too much, because of our four
minutes or a limit of OpenSky, the program waits a moment and asks for a shorter time: six hours instead of a day, then
one hour, then half of it. What has arrived before is kept. If OpenSky becomes quicker, the pieces grow again. A query
that somebody at OpenSky ends early, long before it was too much, counts as chance the first time. Its time is asked for
again in two halves after half a minute, and then all goes on as before.

After four ended queries in a row the program gives up, so that it does not burden the database in vain:

- **If a part is finished, it becomes a recording.** Its note says up to when it reaches, what was tried, what to choose
  instead, and how to get the rest, for example with `date=2025-07-10 start=06:00 hours=6`. Download the rest as a
  recording of its own at another time of day. Do not start the same download again, because it would ask for everything
  from the beginning.
- **If nothing is finished**, a message gives the same advice, such as a smaller radius, fewer hours or one position
  every 10 seconds. The same download can work at another time of day, unless the message says that it never will.

If OpenSky would have to read more than its 100 GB per query for an hour alone, a smaller area hardly helps, and the
message says that you should not repeat this download.

**If you cancel**, visualizAIR also ends the query at OpenSky, which can take up to 13 seconds. Should that fail, the
page or the terminal says so. Then look at [OpenSky's list of your queries](https://trino.opensky-network.org/ui/)
before you start again, because one that still runs counts against your account. If the program itself cannot end a
query, it sends no other one and tells you the same.

Choose days that are at least two days old, because younger ones may not be complete yet.

## OpenSky with an API client

The two other sources of OpenSky work with every normal account. They need a key that OpenSky calls an *API client* and
that consists of two parts:

1. Sign in at OpenSky and open [your account](https://opensky-network.org/my-opensky/account).
2. Create an API client there. You get a file `credentials.json`, which holds a client ID and a client secret. The ID
   ends in `-api-client`, so it is not the name of your account.
3. In the page, choose one of the two sources, enter both parts and click **Save keys**. In a terminal, the program
   reads the file:

```sh
visualizair keys set opensky-area --from-file credentials.json
```

Both sources use the same key, so you save it once. OpenSky counts what you load in *credits*, of which a normal account
has 4,000 per day for positions, 4,000 for tracks and 4,000 for lists of flights. The form says before the start how
many a download costs at most.

**An area in the last hour** brings all aircraft in an area, at most 55 minutes back, with speed and both altitudes. The
area costs 1 credit per moment up to 25 square degrees, 2 up to 100, 3 up to 400, and 4 beyond that, up to the whole
world. So 30 minutes around Hamburg with a position every 10 seconds cost 180 credits, and since the program asks at
most once per second, they take at least 3 minutes. Because OpenSky does not go back further than an hour, a download
that stopped can only be continued soon after. Start it again with the same choices and the same name.

```sh
visualizair download opensky-area --area 9.3,53.2,10.7,54.0 --set minutes=30 --out hamburg-now
```

**The flights at an airport** are the arrivals and departures of one day, from yesterday back to 29 days ago, with
origin and destination. The list for yesterday is ready only in the course of today. Each track costs up to 30 credits,
so a normal account gets about 130 flights a day. If there are more, choose arrivals or departures alone, or let the
download stop when the credits are used up: the same download goes on when there are new ones, and pays for nothing
twice.

```sh
visualizair download opensky-airport --set airport=EDDH --set direction=arrivals --out eddh-arrivals
```

These tracks are simplified and have no speed, and turns are coarse. They show where flights come from and which way
they take, but they are no basis for studying holding patterns or separation.

## adsb.lol

[adsb.lol](https://www.adsb.lol) publishes every day since 16 February 2023 for the whole world, free of charge and
without a key. A day is there early on the next morning (UTC). The files lie at GitHub, and visualizAIR gets them from
there.

**A few hours** are quick, because the program finds the half hours that you want in the archive of the day and
downloads only these, which are 11 to 29 MB each in 2026 and less in earlier years. Finding them takes 15 to 30 seconds.
The files always hold the whole world, so a smaller area makes the recording smaller, not the download. Times can begin
on the full or half hour, last up to 12 hours, and run over midnight.

What you give up for this is exact time. The positions are true, but each gets the beginning of its step of 10 seconds
as its time, or of 30 seconds on the two days of 2023 that we looked at. We compared an hour of 18 September 2026 over
Germany with the complete data of that day, and there the times were too early by 3.3 seconds in the median. Of 380
arrivals, 374 were found at the same airport, and of 295 landings with a clear runway in both, 294 had the same one. The
speed from one position to the next, however, was only between 0.6 and 1.6 times the reported one in nine cases out of
ten. So use this source for maps and for an overview, but do not study separation, climb rates or exact times with it.

**Do not count landings and take-offs with these hours either.** In the hour that we compared, they had 429 observed
arrivals instead of 380 and 388 observed departures instead of 324, which is 13 % and 20 % more than in the complete
data. The reason is that the GPS altitude is missing. Without it, the heights near the ground cannot be corrected for
the air pressure of the day. When we took the GPS altitude out of the complete data of the same hour, 431 arrivals were
counted there as well. For movements at airports, take a whole day or OpenSky's past days.

If adsb.lol has no file for a half hour, which happens now and then, the notes of the recording say so.

**A whole day** has everything that was received, with exact times and with the type and registration of most aircraft.
The complete archive has to be downloaded, also for a small area: about 1.3 GB for a usual day of 2023, 2.1 GB in 2024,
3.3 GB in 2025 and 3.6 GB in 2026. Give an area, because the whole world takes long to import and is slow on the map:

```sh
visualizair download adsblol-day --set date=2023-07-23 --area 5.5,47,15.5,55.5 --out germany
```

If you want several areas of the same day, add `--keep`, and [import the others](#import-kept-files-again) from the
folder `germany-download`, which needs no second download. On a few days adsb.lol has published only a small part of the
traffic under the name of a whole day, such as on 5 May 2026. The program notices this and says so.

## Your keys

A key is asked for once. In a terminal, `visualizair keys set opensky-area` asks for each part without showing the
secret one, and never takes it as a part of the command, because it would stay in the history of the terminal. These
commands show which keys there are, without their values, and delete them again:

```sh
visualizair keys
visualizair keys forget opensky-area
```

In the page, the same is behind **Change…** and **Forget**. The page takes keys only if the server runs on your own
computer, outside a container, and cannot be reached by others. Otherwise it shows the command to type.

**Where a key lies.** It is in the file `visualizair/keys/keys.json` in your data folder, which is `~/.local/share`, on
Windows `%LOCALAPPDATA%`. The file is not encrypted. On Linux and macOS only your own user account can read it, and on
Windows it is as protected as the rest of your user folder. If you would rather not have it in a file, set the
environment variables `OPENSKY_CLIENT_ID` and `OPENSKY_CLIENT_SECRET`, which go before the file.

**In a container** the file lies in the volume `vz-data`, so it survives an update, and whoever can read the volume can
read the key. Type this while the page runs:

```sh
docker exec -it visualizair visualizair keys set opensky-area
```

**What is promised, and what is not.** A key is sent to its owner and to nobody else. It is not written into recordings,
exports, saved views or messages, and the page is only told whether there is one. If a source is careless and a key gets
into a message all the same, the program replaces it with `***`. That is a safety net, not a wall: keys shorter than six
characters are not replaced, and a plugin runs with all your rights, so only install plugins of people you trust. If you
think that somebody has seen your key, delete the API client in your account at OpenSky and create a new one.

In the terminal and in notebooks, there is one more limit: what another program prints that a source has started is not
searched for keys. On the page it is.

If other computers can reach your server, note that whoever has its address with the token can start downloads with your
key and at the cost of your credits.

## When a download stops

Whether the connection breaks, you press **Cancel the download** or Ctrl+C, or the computer goes off: what has arrived
stays for seven days, in a hidden folder beside the recordings. Start the same download again, with the same choices and
the same name, and it goes on from there. The name matters, because the folder belongs to it. If you had given none in
the terminal, the message shows the complete command to go on with. After a success this folder is deleted, unless you
have added `--keep`.

A cancel in the last moment can come too late. If the finished recording is already being put in its place, the download
ends as usual and the recording is there.

| What you see | What to do |
|---|---|
| *needs your own key*, or that your API client is not accepted | Check that the client ID ends in `-api-client`, and save both parts again |
| *Nobody has signed in* | Ten minutes have passed. Start the same download again |
| *does not let this account use its historical database* | Your account has no access to Trino yet. [Apply for it](https://opensky-network.org/my-opensky/request-data), or sign in with the account that has it |
| *Your credits … are used up* | Wait until the time in the message, usually until the next day, and start the same download again |
| *Needs an airport, a list of aircraft or an area* | Give one of them, or the download would be the traffic of the whole world |
| *too much for one download* | Take fewer hours, a smaller radius or a smaller area, as the message says |
| *has not answered a query* | The query was [ended](#when-a-query-is-ended). Choose what the message proposes, or try at another time of day |
| *could not be ended*, or *may still run there* | Look at [OpenSky's list of your queries](https://trino.opensky-network.org/ui/), and end it there before you start again |
| *has no positions for these choices* | Check what the message names, such as the day, the area or the transponder codes |
| *is not over yet* | Days end at midnight UTC. Take an earlier day |
| *There was no aircraft in this area* | Check the order west, south, east, north. If it is right, there may be no receiver near |
| *takes no more queries of your account* | OpenSky has slowed you down. Wait until the time in the message |
| *The disk … is full*, or has too little room | Make room, or give `--out` with a folder on another disk |

## Licences and terms

The data belongs to those who have collected it, and each recording keeps the name of its source, its licence and how it
has to be cited. They also appear in pictures and exports.

**OpenSky** allows its data for non-profit research and education only and does not allow you to pass it on. Any other
use needs its written permission. If you publish something, cite OpenSky, and leave out what identifies people. You are
asked to agree before every download, and [the complete terms](https://opensky-network.org/about/terms-of-use) are what
counts, so read them once. visualizAIR starts no download by itself or on a schedule. If you want to script regular
downloads, ask OpenSky first whether its terms allow that.

**adsb.lol** is under the [Open Database License](https://opendatacommons.org/licenses/odbl/1-0/) (ODbL) 1.0. You may
use the data for any purpose and pass it on, as long as you name the source and keep the licence. A figure in a paper
needs the note, too, which **With legend, period and source** writes into a picture.

## Other sources, and files that you have already

**Flightradar24 is not among the sources**, although it sells access with a key. Its [storage
rules](https://fr24api.flightradar24.com/docs/storage-rules) say that data must be deleted for good 30 days after you
have received it, which does not go together with recordings that you keep and come back to.

**If you already work with `traffic` or `pyopensky`**, nothing changes. Go on downloading with them, and [import the
files](getting-started.md#5-your-own-opensky-files), which visualizAIR knows without any settings. This is also the way
for queries that are more special than those here.

**If your institute has a server of its own**, a plugin can add it to the list, and
[Write a plugin](plugins.md#download-flights-from-another-source) has a complete example.
