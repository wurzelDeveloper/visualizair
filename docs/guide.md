# Guide to the page

What you can do in the page, by task. If you do not have it on your screen yet, begin with [Getting started](getting-started.md). The
pictures show the example day.

- [The page at a glance](#the-page-at-a-glance)
- [Open or import a recording](#open-or-import-a-recording)
- [Look at a time, and play it](#look-at-a-time-and-play-it)
- [Find a flight](#find-a-flight)
- [Filter](#filter)
- [3D](#3d)
- [Colours](#colours)
- [Density, arrivals and departures](#density-arrivals-and-departures)
- [Airspaces, airports and runways](#airspaces-airports-and-runways)
- [Keep what you see: views and pictures](#keep-what-you-see-views-and-pictures)
- [Export](#export)
- [How far to trust the numbers](#how-far-to-trust-the-numbers)

## The page at a glance

![The page with numbers at its parts](images/page-numbered.webp)

| | |
|---|---|
| 1 | Search, and below it how many flights are on the map |
| 2 | Tabs: filters, list of flights, airspaces, analyses |
| 3 | The map. Drag to move, wheel to zoom, click a track to select it |
| 4 | The timeline. Its curve says how many aircraft were in the air |
| 5 | The recording. Click its name to open or import another one |
| 6 | 2D or 3D, saved views, the whole area again, a picture, dark or light, help |
| 7 | What the colours mean. **Change** gives the tracks another look |

**?** shows all keys and what the mouse can do. **H** hides all panels, for a presentation. A reload of the browser changes nothing.

The page can be used with the keyboard alone. In Safari, Tab only reaches the buttons if *Press Tab to highlight each item on a webpage* is
switched on in its settings, under *Advanced*. Otherwise press Option and Tab.

All times are UTC. Altitudes are in feet, and are [pressure altitudes](#how-far-to-trust-the-numbers).

## Open or import a recording

Click the name of the recording at the top. The list has all datasets in the folder that the server shows. **Import files…** adds one, see
[Getting started](getting-started.md#5-your-own-opensky-files).

At the start the page opens the first one by name. To open another one, put its name behind a `#` at the end of the address, such as `#hamburg`.

## Look at a time, and play it

- **Drag on the timeline** to choose a time window. Drag its ends or its middle to change it. You can also type both times.
- **Day** and **Hour** set a window of that length, and the arrows beside them move it on. A double click on the timeline shows the whole recording.
- **The wheel** on the timeline zooms in time, which helps in long recordings.
- **Play** with the space bar. You choose the speed and the length of the trail behind each aircraft. The arrows are the aircraft that were received at
  that moment. The small square beside the play button ends it.

Hatching on the timeline means that the source has no data for this time. That is not the same as no traffic.

![Playback over Berlin in the light look, with the trails of ten minutes](images/playback.webp)

## Find a flight

Type a callsign, address, registration or type into the search. Several words have to match together, and `*` stands for any text: `DLH*` or
`A320 DLH*`. The tab **Flights** lists what is left. Click a column title to sort, and the button in its lower right corner to choose columns.

Click a flight in the list or on the map to select it. With Shift, Ctrl or on a Mac Cmd you select several. **Go to** moves the map there, **Its time** sets the time
window to it, and **Copy CSV** copies all of its points for a spreadsheet.

![A selected flight with its altitude and speed](images/flight.webp)

The words below the start and end times matter: *Flies out of the recorded area* is no landing.

## Filter

The tab **Filters** has these, from top to bottom:

| Filter | What stays |
|---|---|
| Altitude band | the parts of flights inside it. Flights that never reach it are left out |
| Weekday and time | the parts at these hours, again and again, such as Monday to Friday, 06:00 to 09:00. Choose the time zone; summer time is considered. For a recording of one day it is called *Time of day* |
| Area | flights that cross it. **Draw on the map**, click the corners, and close it with a double click |
| Runways | flights that landed or took off there. The first time it is calculated, which takes some seconds |
| Type, origin and others | flights with one of the ticked values. Your own columns appear here, too |
| Numbers | flights between two values, such as duration or distance |

All filters apply together. Each one is a chip below the search; click its cross to remove it. The line below the chips says how many flights are on
the map.

![Landings in Hamburg: 146 of 1,742 flights](images/runways.webp)

**Landings are moments.** With a time window from 6 to 9 and *landing* at *EDDF*, you get the flights that landed between 6 and 9. Flights that were in
the air then and landed at noon are not among them. All that you tick under **Runways** has to be true of the same landing or take-off.

Filters of your own, such as "was in a holding", come from [a plugin](plugins.md#attributes-of-flights-something-new-to-filter-by).

## 3D

Click **3D**, or press 3. Hold the right mouse button, or Ctrl, and drag to tilt and turn. The slider beside it says how much heights are stretched: with ×1
a country is as flat as it really is.

![Departures and approaches of Berlin in 3D](images/3d.webp)

## Colours

**Change** in the legend colours the tracks by altitude, ground speed, vertical rate, time, or a column such as the type, and sets width and opacity.
The opacity follows the number of flights unless you move its slider. **T** hides the tracks.

The browser tab and saved views keep this. For the same colours everywhere, also in your Python charts, write [a style file](../packages/visualizair/src/visualizair/style/README.md).

If you compare pictures of two recordings, set a fixed range for the altitude in the style file. Otherwise the colours fit each recording.

## Density, arrivals and departures

The tab **Analyses** has them. Choose one, set its options, and click **Run**. An analysis answers for what the filters leave.

**Density map** adds up the time in the air, the distance flown or the number of flights in hexagons, per km².

![A density map of the example day](images/density.webp)

**Arrivals and departures** counts movements per airport and over time. Click an airport on the map to see only its flights, and once more to see
all again.

![Arrivals and departures of the example day](images/movements.webp)

- **Keep up to date with the filters** calculates again whenever you change a filter. Without it, the card tells you when its numbers are old.
- The slider sets how strongly the result covers the map, and the eye hides it.
- The arrows open a table or a chart below the map. The other button saves it: tables as CSV or Parquet, charts as SVG or PNG. Name the
  source when you use them; it is beside the file, or below the chart.

Your own analyses appear in the same place, see [Write a plugin](plugins.md).

## Airspaces, airports and runways

In the tab **Airspace**. [The page about airspaces](airspaces.md) explains where they come from, how to add your own areas, and what their limits mean.

![The flights through an area of one's own, up to 5,000 ft](images/airspace.webp)

## Keep what you see: views and pictures

**Views** saves time window, filters, selection, colours, analyses and the position of the map under a name. A view belongs to one recording. The
results themselves are not in it; they are calculated again.

**The camera** saves the map as PNG, with twice the pixels of your screen. *With legend, period and source* adds what a reader needs, and what most licences
ask for. Leave it on for papers and slides.

## Export

**Export** beside the number of flights writes what the filters leave into files for other programs. Without filters it is the whole recording.

![The export dialog](images/export.webp)

| Format | For | What you get |
|---|---|---|
| Parquet | Python, R, DuckDB | two tables: `flights` and `points`. Small and exact. The best choice if your program reads it |
| CSV | Excel, and what cannot read Parquet | the same as text, about seven times as large once it is unpacked. Excel shows only the first million rows |
| GeoJSON | QGIS and web maps | one line per flight, without times. The third number is the pressure altitude in metres |
| traffic | the Python library [traffic](https://traffic-viz.github.io) | one table with its column names and units: feet, knots, feet per minute |

- **Positions** can be every one, or one per 5 or 30 seconds for smaller files. For CSV and Parquet you can also take only the list of flights.
- **Whole flights** appears if you have limited time or altitude. With it you get the flights from their beginning to their end. Without it you
  get exactly the positions inside the limits.
- **The licence** stands at the bottom. If the data must not be passed on, the dialog says so, and the export does in its first line.

**Open CSV with `icao24`, `track_key` and `squawk` as text.** Excel, R and pandas otherwise take an address such as `4690e4` or `040060` for a number and change it
without a word. In Excel do not double-click the file, but use *Data*, *From Text/CSV*, *Transform Data*, and choose the type *Text* for these columns.
`README.txt` has the lines for Python and R. Parquet does not have this problem.

You get one ZIP file, which Safari may unpack by itself. `README.txt` in it explains every column with its unit, the filters, the source and its licence. `about.json` says the
same for programs. Positions that no aircraft can have had are left out, and their number is in `README.txt`.

### Import an export again

This works with Parquet and CSV. Unpack the ZIP file, and import the **folder**, not a single file from it. Flights, sources and licences are the
same as before. If you give the import another name for the source, the original one stays behind it in brackets, and a licence that the export states cannot be
replaced. Keep each export in a folder of its own, otherwise they become one dataset.

**Tick *Whole flights* if you want to analyse the export again.** Aircraft on the ground often send no altitude, so an altitude band cuts them away. On
the example day, 146 landings in Hamburg become 144 if the export has only the positions below 3,000 ft.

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

These write a folder instead of a ZIP file. `visualizair export --help` lists all options. They include `--implausible`, which keeps impossible positions, with a
mark. With Docker see [Commands](docker.md#commands).

## How far to trust the numbers

visualizAIR shows what was received, not what was flown.

- **Reception.** A place without tracks may have no traffic, or no receiver. It is worst near the ground. Compare regions and years with care.
- **Movements.** An arrival is *observed* if the aircraft was seen on the ground, or below 150 m (500 ft), at the airport. It is *inferred* if the track ends low
  and in line with an airport. Of the inferred ones, about 1 in 100 is wrong at large airports, and 1 to 2 in 10 at others. Give the two numbers separately.
- **Movements without a runway.** If it is not clear which runway was used, the row says so and nothing is guessed. On a real day over Germany this
  was about one in four, mostly at small airfields and for take-offs that are first received in the air. In a year around Hamburg it was one in a
  hundred. Give that number with any share per runway.
- **Flights.** Few sources say where a flight ends. The program splits a track at long pauses in which the aircraft was slow. No source tells how often
  that is wrong.
- **Altitudes** are pressure altitudes: the height in a standard atmosphere, not above the sea or the ground. The difference can be 1,000 ft. So flights just
  above or below an airspace with a limit above sea level can be counted wrongly.
- **Times** in the list are the first and last contact, not take-off and landing. The table of runways has the time at the threshold or at lift-off,
  as far as it was seen.

For a study, check a sample against another source. Each analysis has notes below its result that say how much was left out.
