# Guide to the page

This guide explains what you can do in the page, task by task, with pictures that show the example day. If you do not
have the page on your screen yet, begin with [Getting started](getting-started.md).

- [The page at a glance](#the-page-at-a-glance)
- [Open or import a recording](#open-or-import-a-recording)
- [Download flights](#download-flights)
- [Look at a time, and play it](#look-at-a-time-and-play-it)
- [Find a flight](#find-a-flight)
- [Filter](#filter)
- [3D](#3d)
- [Labels](#labels)
- [Colours](#colours)
- [Density, arrivals and departures](#density-arrivals-and-departures)
- [Airspaces, airports and runways](#airspaces-airports-and-runways)
- [Departures, arrivals and VFR routes](#departures-arrivals-and-vfr-routes)
- [Keep what you see: views and pictures](#keep-what-you-see-views-and-pictures)
- [What the program remembers](#what-the-program-remembers)
- [Export](#export)
- [How far to trust the numbers](#how-far-to-trust-the-numbers)

## The page at a glance

![The page with numbers at its parts](images/page-numbered.webp)

| | |
|---|---|
| 1 | Search, and below it how many flights are on the map |
| 2 | Tabs: filters, list of flights, labels, airspaces and procedures, analyses. The picture is from before there were labels |
| 3 | The map. Drag to move, wheel to zoom, click a track to select it |
| 4 | The timeline. Its curve says how many aircraft were in the air |
| 5 | The recording. Click its name to open, import or download another one |
| 6 | 2D or 3D, saved views, the whole area again, a picture, dark or light, help |
| 7 | What the colours mean. **Change** gives the tracks another look |

The key **?** shows all keys and what the mouse can do, and **H** hides all panels, which helps in a presentation. If
you reload the page in the browser, nothing changes.

The page can be used with the keyboard alone. In Safari, Tab only reaches the buttons if *Press Tab to highlight each
item on a webpage* is switched on in its settings, under *Advanced*. Otherwise press Option and Tab.

All times are UTC. Altitudes are in feet, and are [pressure altitudes](#how-far-to-trust-the-numbers).

## Open or import a recording

Click the name of the recording at the top to see all datasets in the folder that the server shows. **Import files…** in
this list adds one, as [Getting started](getting-started.md#5-your-own-opensky-files) describes.

At the start the page opens the recording that was open last, [as you left it](#what-the-program-remembers), and the
very first time the first one by name. To open another one, put its name behind a `#` at the end of the address, such as
`#hamburg`.

**Airspace only** at the end of the list closes the recording and shows
[airspaces and procedures without flights](airspaces.md#without-a-recording).

## Download flights

**Download flights…** in the same list gets a recording from adsb.lol or the OpenSky Network, for a time and an area
that you choose, or with OpenSky's past days for whole days around an airport. The form says beforehand how much it will
load and whether you need a key or have to sign in. Choices that few people need, such as altitudes or transponder
codes, are under **More options**. While the download runs, the button in the top bar shows how far it is, and you can
go on working.

A click on the source at the lower edge of the map shows where a recording is from. For a download, that includes your
choices, what was missing at the source, and whether something cuts the flights, such as a highest altitude. [Download
flights](downloads.md) explains which source suits which question, how to get access, and what each of them allows.

## Look at a time, and play it

- **Drag on the timeline** to choose a time window, and drag its ends or its middle to change it. You can also type both
  times.
- **Day** and **Hour** set a window of that length, and the arrows beside them move it on. A double click on the
  timeline shows the whole recording.
- **The wheel** on the timeline zooms in time, which helps in long recordings.
- **Play** with the space bar, and choose the speed and the length of the trail behind each aircraft. The arrows are the
  aircraft that were received at that moment. The small square beside the play button ends it.

Hatching on the timeline means that the source has no data for this time, which is not the same as no traffic.

![Playback over Berlin in the light look, with the trails of ten minutes](images/playback.webp)

## Find a flight

Type a callsign, address, registration or type into the search. Several words have to match together, and `*` stands for
any text, as in `DLH*` or `A320 DLH*`. The tab **Flights** lists what is left. Click a column title to sort the list,
and the button in its lower right corner to choose columns.

Click a flight in the list or on the map to select it, and hold Shift, Ctrl or on a Mac Cmd to select several. **Go to**
moves the map there, **Its time** sets the time window to it, and **Copy CSV** copies all of its points for a
spreadsheet.

![A selected flight with its altitude and speed](images/flight.webp)

Read the words below the start and end times, because they matter: *Flies out of the recorded area* is no landing.

## Filter

The tab **Filters** has these, from top to bottom:

| Filter | What stays |
|---|---|
| Altitude band | the parts of flights inside it. Flights that never reach it are left out |
| Weekday and time | the parts at these hours, again and again, such as Monday to Friday, 06:00 to 09:00. Choose the time zone; summer time is considered. For a recording of one day it is called *Time of day* |
| Area | flights that cross it. **Draw on the map**, click the corners, and close it with a double click |
| Runways | flights that landed or took off there. The first time it is calculated, which takes some seconds |
| Labels | flights with what [people have said about them](labels.md#filter-colour-and-list-by-labels). Only if you have a label set |
| Type, origin and others | flights with one of the ticked values, or all that match a text. Your own columns appear here, too |
| Numbers | flights between two values, such as duration or distance |

All filters apply together. Each one appears as a chip below the search, with a cross that removes it, and the line
below the chips says how many flights are on the map.

![Landings in Hamburg: 146 of 1,742 flights](images/runways.webp)

**More columns** beside *Columns of the recording* lets you choose which columns are filters, so you can filter by every
column of your data. The browser remembers the choice for all recordings, a column in use is always shown, and if you
untick one, its filter is gone. Columns without any value are named at the end of the list.

**A column with many values** has a search field. Type `dlh` to see all values that contain it, or `dlh*` for those that
begin with it, because with `*` the whole value has to fit. Capitals do not matter. If you tick the line *All 41 values
with “dlh”*, or however many there are, all of them count, although the list below shows only 50 at most. You can tick
single values there instead.

**Squawk** is a filter from the start. Other columns that change during a flight, such as the callsign or columns of
your own, are in the second group under **More columns**. For texts and whole numbers, the program calculates once which
values occurred in each flight, and the share of its positions with each of them in percent. To find flights that
squawked 7000 most of the time, tick *7000* and enter 50 as the lowest share. For other numbers, and for whole ones with
more than 500 different values, you get the lowest, highest, first and last value.

**A landing is a moment.** With a time window from 6 to 9 and *landing* at *EDDF*, you get the flights that landed
between 6 and 9, but not those that were in the air then and landed at noon. All that you tick under **Runways**
has to be true of the same landing or take-off.

Filters of your own, such as "was in a holding", come from
[a plugin](plugins.md#attributes-of-flights-something-new-to-filter-by).

## Labels

In the tab **Labels** you can write down what is in no data, such as the flight rules or what a flight was for. You
define the columns yourself, others can check your labels, and all of them become filters, colours and columns of an
export. **L** goes to the labels of the selected flight and back. [Label flights](labels.md) explains it from the first
label to a data set for machine learning, with [a plan for several
people](labels.md#a-labelling-project-from-start-to-finish), and [How labels are stored](label-files.md) describes the
files.

## 3D

Click **3D**, or press 3. To tilt and turn the map, hold the right mouse button, or Ctrl, and drag. The slider beside it
says how much heights are stretched, and with ×1 a country is as flat as it really is.

![Departures and approaches of Berlin in 3D](images/3d.webp)

## Colours

**Change** in the legend colours the tracks by altitude, ground speed, vertical rate, time, or a column such as the
type. It also sets width and opacity, although the opacity follows the number of flights until you move its slider.
**T** hides the tracks.

These settings stay until you change them, and saved views keep them, too. If you want the same colours everywhere, also
in your Python charts, write [a style file](../packages/visualizair/src/visualizair/style/README.md). There you can also
set a fixed range for the altitude, which you need if you compare pictures of two recordings, because the colours
otherwise fit each recording.

## Density, arrivals and departures

Both are in the tab **Analyses**, where you choose one, set its options, and click **Run**. An analysis answers for what
the filters leave.

**Density map** adds up the time in the air, the distance flown or the number of flights in hexagons, per km².

![A density map of the example day](images/density.webp)

**Arrivals and departures** counts movements per airport and over time. Click an airport on the map to see only its
flights, and once more to see all again.

![Arrivals and departures of the example day](images/movements.webp)

The card of an analysis has these controls:

- **Keep up to date with the filters** calculates again whenever you change a filter. Without it, the card tells you
  when its numbers are old.
- The slider sets how strongly the result covers the map, and the eye hides it.
- The arrows open a table or a chart below the map, and the other button saves it: tables as CSV or Parquet, charts as
  SVG or PNG. Name the source when you use them; it is beside the file, or below the chart.

Your own analyses appear in the same place, and [Write a plugin](plugins.md) shows how to make one.

## Airspaces, airports and runways

These are in the tab **Airspace**. [The page about airspaces](airspaces.md) explains where they come from, how to add
your own areas, and what their limits mean.

![The flights through an area of one's own, up to 5,000 ft](images/airspace.webp)

## Departures, arrivals and VFR routes

The same tab shows procedures, so that you can see how the tracks lie beside a published way. Departures (SID), arrivals
(STAR) and approaches come from an AIXM file, which you get from the air navigation service of the country and add with
**Add a file**. VFR routes are usually found only on charts, but you can draw them in a map program and add them, too.

In the section **Procedures**, tick the kinds that you want, and press **Only** beside an airport to leave out all
others. Click a procedure in the list or on the map to see its points with their heights and speeds. In 3D, it is drawn
at its heights.

![An invented VFR route with its points and heights](images/own-objects.webp)

Many procedures are missing in the files, and some of what you see is calculated, such as turns and the heights between
two points. [The page about airspaces](airspaces.md#procedures) says what you can rely on, and how to
[draw your own routes, points and areas](airspaces.md#your-own-objects).

## Keep what you see: views and pictures

**Views** saves time window, filters, selection, colours, analyses and the position of the map under a name. A view
belongs to one recording. It does not contain the results themselves, which are calculated again, and also not the
labels, which stay in their set. An older version of the program opens a view without its filters by labels and by a
searched text.

**The camera** saves the map as PNG, with twice the pixels of your screen. *With legend, period and source* adds what a
reader needs, and what most licences ask for, so leave it on for papers and slides.

## What the program remembers

When you start the program again, it goes on where you stopped. It opens the recording that was open last, or the
airspaces alone, with the same filters, time window, selected flights, analyses and place on the map. Each recording
keeps these for itself, so you find them again when you switch between two of them. Colours, 2D or 3D, dark or light,
the airspaces that are shown, and the speed of the playback are the same for all recordings.

If filters or times of last time leave something out, the page says *Continued with the filters of last time.* It also
says so if you have left it in the middle of a playback, when only the flights around that moment are on the map, or with
hidden tracks. Press **Start fresh** there to see the whole recording again. The same button is always under **Views**.
It leaves your colours, airspaces and saved views as they are.

All this is on the computer on which the server runs, beside the saved views, and not in the browser. It is therefore
also there in another browser, and on Linux and macOS only your own user account can read it. If two pages are open at
once, the last change counts, whichever page it was made in.

What is kept belongs to the folder of the recording. If you import a recording again under the same name, for example
with more days, your filters stay, and the map moves to show all of it once its times are different. If you have set no
time window, you see the new days as well. A recording that you rename or move to another folder begins without
filters.

Some things are not kept:

- The page does not remember what **Undo** could take back, or which airspace or procedure was selected.
- The width of the side panel and its open tab belong to the browser, so another browser begins with its own.
- The analyses that were on the map come back, but their results may have to be calculated again.
- A list of several hundred thousand chosen flights can be too long to keep. The page says so when it opens, and the
  other filters are still there.
- What you change in the last two seconds before the browser or the computer crashes may be lost.

To begin without all this from the terminal, add `--fresh` to `visualizair serve`. Nothing is deleted by it, and looking
at a recording changes nothing either. Once you change something, it takes the place of what was kept: a filter that of
the filters, times and map position of this recording, and another colour that of the settings for all recordings.

If something that was kept makes the page fail, a message with its own **Start fresh** appears in place of the map.

## Export

**Export** beside the number of flights writes what the filters leave into files for other programs. Without filters,
that is the whole recording.

![The export dialog](images/export.webp)

| Format | For | What you get |
|---|---|---|
| Parquet | Python, R, DuckDB | two tables: `flights` and `points`. Small and exact. The best choice if your program reads it |
| CSV | Excel, and what cannot read Parquet | the same as text, about seven times as large once it is unpacked. Excel shows only the first million rows |
| GeoJSON | QGIS and web maps | one line per flight, without times. The third number is the pressure altitude in metres |
| traffic | the Python library [traffic](https://traffic-viz.github.io) | one table with its column names and units: feet, knots, feet per minute |

- **Positions** can be every one, or one per 5 or 30 seconds for smaller files. For CSV and Parquet you can also take
  only the list of flights.
- **Whole flights** appears if you have limited time or altitude. With it you get the flights from their beginning to
  their end, and without it exactly the positions inside the limits.
- **Labels** appears if you have a label set. It makes [a gold set](labels.md#a-gold-set-for-machine-learning): only
  labelled flights, and the labels as columns.
- **The licence** stands at the bottom. If the data must not be passed on, the dialog says so, and the export does in
  its first line.

**Open CSV with `icao24`, `track_key` and `squawk` as text.** Excel, R and pandas otherwise take an address such as
`4690e4` or `040060` for a number and change it without a word. In Excel do not double-click the file, but use *Data*,
*From Text/CSV*, *Transform Data*, and choose the type *Text* for these columns. The lines for Python and R are in
`README.txt`. Parquet does not have this problem.

You get one ZIP file, which Safari may unpack by itself. In it, `README.txt` explains every column with its unit, the
filters, the source and its licence, and `about.json` says the same for programs. Positions that no aircraft can have
had are left out, and their number is in `README.txt`.

### Import an export again

This works with Parquet and CSV. Unpack the ZIP file, and import the **folder**, not a single file from it. Keep each
export in a folder of its own, because otherwise they become one dataset.

Flights, sources and licences are the same as before. If you give the import another name for the source, the original
one stays behind it in brackets, and a licence that the export states cannot be replaced.

**Tick *Whole flights* if you want to analyse the export again.** Aircraft on the ground often send no altitude, so an
altitude band cuts them away. On the example day, 146 landings in Hamburg become 144 if the export has only the
positions below 3,000 ft.

### In a terminal or in Python

```sh
visualizair export example-day --out landings --attributes airports.runways "movement = 'landing' AND airport = 'EDDH'"
visualizair export example-day --out morning --format csv --start 2026-06-26T06:00 --end 2026-06-26T09:00 --whole-flights
visualizair import morning --out morning-again
```

```python
import visualizair as vz

vz.export("example-day", "low", scope=vz.Scope(altitude_max_m=1000), format="geojson")
```

These write a folder instead of a ZIP file. `visualizair export --help` lists all options, including `--implausible`,
which keeps impossible positions, with a mark. If you work with Docker, see [Commands](docker.md#commands).

## How far to trust the numbers

visualizAIR shows what was received, not what was flown. This has consequences for what you count:

- **A place without tracks** may have no traffic, or no receiver. Reception is worst near the ground, so compare regions
  and years with care.
- **An arrival** is *observed* if the aircraft was seen on the ground, or below 150 m (500 ft), at the airport. It is
  *inferred* if the track ends low and in line with an airport. Of the inferred ones, about 1 in 100 is wrong at large
  airports, and 1 to 2 in 10 at others, so give the two numbers separately.
- **The runway of a movement** is not always clear. The row then says so, and nothing is guessed. On a real day over
  Germany the runway was unclear for about one movement in four, mostly at small airfields and for take-offs that are
  first received in the air. In a year around Hamburg it was one in a hundred. Give the number of unclear movements with
  any share per runway.
- **The end of a flight** is something that few sources state, so the program splits a track at long pauses in which the
  aircraft was slow, and where it stood on the ground for two minutes or more between a descent and a climb. An aircraft
  that lands and departs again with the same callsign is therefore two flights, while a touch-and-go and a shorter stop
  stay one. This needs altitudes, and if they leave a doubt, nothing is cut. No source tells how often that is wrong.
  Recordings from before this rule keep their flights until you import them again.
- **Altitudes** are pressure altitudes, which means the height in a standard atmosphere, not above the sea or the
  ground. Because the difference can be 1,000 ft, flights just above or below an airspace with a limit above sea level
  can be counted wrongly.
- **Times** in the list are the first and last contact, not take-off and landing. The table of runways has the time at
  the threshold or at lift-off, as far as it was seen.

For a study, check a sample against another source. Each analysis has notes below its result that say how much was left
out.
