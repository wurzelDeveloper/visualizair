# Airspaces, airports and navaids

This page explains what the tab **Airspace** shows, where the data comes from, and how far it can be trusted. All of it
is for looking at recorded traffic, so do not use any of it for flying.

- [Where the data comes from](#where-the-data-comes-from)
- [See what is there](#see-what-is-there), also [without a recording](#without-a-recording)
- [Procedures](#procedures): departures, arrivals, approaches and VFR routes
- [What the heights mean](#what-the-heights-mean)
- [Dates](#dates)
- [Add a file](#add-a-file)
- [Your own objects](#your-own-objects): routes, points and areas that you draw yourself
- [In a notebook](#in-a-notebook)

## Where the data comes from

| Source | What it has | Licence | How you get it |
|---|---|---|---|
| [OurAirports](https://ourairports.com) | airports and runways, worldwide | public domain | it is part of the program |
| [openAIP](https://www.openaip.net) | airspaces, navaids and reporting points of 132 countries | CC BY-NC 4.0: name the source, no commercial use | **Get data**, tick countries |
| AIXM 5.1 files | what the publisher put in, often with control sectors and the upper airspace, some with departures, arrivals and approaches | the terms of the publisher | **Add a file** |
| GeoJSON files | what you have drawn yourself: areas, VFR routes, reporting points | yours, unless you drew it from a chart | **Add a file** |

Several air navigation services offer AIXM files on their websites, for example those of Germany, Spain and the United
Kingdom. The program does not pass on any of this data, but keeps it on your computer. It only uses the internet after
you have pressed **Download** or **Update**, and with `visualizair serve --offline` not even that is possible.

openAIP is made by volunteers and is best in the lower airspace. For flights above about 10,000 ft, or for sectors, look
for the AIXM file of the country. You can switch on both to compare them, and the program does not merge them.

## See what is there

- At first you see the **kinds** of airspace where somebody needs a clearance or must not fly: control zones, controlled
  areas, and prohibited, restricted and danger areas. Everything else is one click away under **Airspaces**.
- The **class** and the **altitude band** of the filters apply to airspaces as well. With a band from 0 to 5,000 ft,
  only those airspaces stay that reach into it.
- **Right-click** the map to see all airspaces at that place, the highest first. Where there is no track, a normal click
  does the same.
- **Only flights through it**, on the card of an airspace, keeps the flights that were inside its area and between its
  limits at the same moment. The time window, weekdays and hours apply, too.
- In **3D**, airspaces stand between their limits, but only the selected one has walls.

Some airspaces consist of parts, and files often contain these parts as airspaces of their own. If the whole is on the
map, its parts are not drawn a second time, but the search still finds them.

### Without a recording

You need no flights to look at airspaces. Click the name of the recording at the top and choose **Airspace only**, or
press **Explore airspaces** if there is no recording yet. The first time, the panel lists the countries: tick yours and
press **Download**. Later you find the same list behind **Get data**. If the country is not in sight, the map goes there
by itself.

Everything on this page works in the same way, except for what needs flights: timeline, filters, analyses and **Only
flights through it** are not there. The **Altitude band** has moved into the panel, and shows the airspaces that reach
into it. The program also cannot warn you that a file is from another time than your flights, so look at the date of the
set yourself. The menu at the top leads back to your recordings, and also imports new ones. If a recording appears in
the served folder in the meantime, the page says so and offers to open it.

### VFR reporting points

The points at which pilots report on their way to an airport by sight come with the download of openAIP, which has 336
of them for Germany. The waypoint file of the German air navigation service has 189, and you can also
[add your own](#your-own-objects). They are switched on under *On the map*: if your data has several kinds of points,
there is one switch each for **VFR reporting points**, **Waypoints** and **Other points**, and otherwise only
**Points**.

A filled triangle is a point where a report is compulsory, and an open one stands for a report on request. If the source
does not say which of the two it is, the open triangle has a dot in it, which is the case for all points of the German
file. The legend on the map explains those that occur. The triangles appear as you zoom in, then their names, and then
the airport to which each belongs. A click on a point opens a card with its kind, its airport and its remarks, and while
points are switched on, the search field at the top of the tab finds them by name. If openAIP points have no airport, an
earlier version of the program has downloaded them, and **Update** gets them again.

## Procedures

A procedure is a published way to fly: a departure (SID), an arrival (STAR), an instrument approach, or a VFR route.
With its line on the map, you can see how recorded tracks lie beside it.

### Where they come from

Departures, arrivals and approaches are read from AIXM files. openAIP does not have them. For Germany, DFS offers them
free of charge among [its datasets](https://aip.dfs.de/datasets/) under the name *ED Procedure*. Download *ED Waypoints*
and *ED Navaids* with the same dates, too, and choose all three together under **Add a file**, or type:

```sh
visualizair aero add ED_Procedure*.xml ED_Waypoints*.xml ED_Navaids*.xml --title "Procedures of Germany"
```

This takes about ten seconds. Keep only one edition in the folder if you use `*` as here. The two other files add hardly
anything to the lines, but they add names: 569 of the 12,265 steps in the German file lead to a point whose name is only
found there. They also bring the navaids, the waypoints and the VFR reporting points.

The files of DFS say that they are "only for participants of aviation domain" and must not be redistributed or
commercialised. This matters for pictures as well, so read the terms, which the details of the set show, before you
publish any.

VFR routes are not in these files. The charts of the AIP show them, and from there you can
[draw them yourself](#your-own-objects). For procedures of other countries, the reader has only been tried with invented
files, because no real one was at hand.

### What the file leaves out

The German file names many procedures without giving their way. These are the numbers for the edition that is in force
from 24 December 2026:

| | In the file | Drawn completely | Drawn with something missing | Not drawn |
|---|---:|---:|---:|---:|
| Departures (SID) | 821 | 437 | 5 | 379 |
| Arrivals (STAR) | 241 | 141 | 2 | 98 |
| Approaches | 856 | 562 | 9 | 285 |
| Together | 1,918 | 1,140 | 16 | 762 |

Two of the 762 are described in words. For the other 760, the file has little more than the name, the airport, the
runways and some remarks, and it mostly refers to the AIP. Whole airports can be missing in this way: of the departures
and arrivals of Munich, Dresden and Bremen not one is drawn, and of Düsseldorf only 6 of 54, while Berlin and Hamburg
are complete. An empty map around an airport therefore does not mean that it has no procedures.

The section **Procedures** says how many are not drawn, and its list has them all, marked *not drawn*, or *text only* if
there is a description. If you need one of them, you can draw it from the chart and give it the kind `SID` or `STAR`.

### Show and filter them

The section **Procedures** appears in the tab **Airspace** as soon as a set with procedures is ticked.

- At first you see departures, arrivals, VFR routes and other lines. **Approaches** have to be ticked, because around an
  airport they would cover everything else.
- **Airport, name or fix** searches the list below it. `EDDH` opens Hamburg, and `KERAX` finds the procedures with this
  name or over this point.
- **Only** beside an airport limits the map to it, and you can press it for several. When you open an airport, you can
  also choose its runways, which leaves other airports as they are. **All airports** takes back both.
- **Click a procedure** in the list to go there. On the map, the pointer shows the names of the lines below it, and a
  click opens the card, which also leads to the airspaces at this place. Where there are tracks, the pointer names both
  the flight and the procedures below it, but a click selects the flight, so use the right mouse button there, or hide
  the tracks with **T**.

The selected procedure is drawn wider, with the names of its points and the heights and speeds there, while the others
become paler. As on charts, a four-pointed star marks a fly-by point and the same star in a circle a fly-over point,
while a small dot means that the file does not say which of the two it is. A navaid on the map keeps its own symbol,
with a circle around it if it is a fly-over point. Arrows show the direction of flight once you are close enough, except
on VFR routes, which are dashed. Around a large airport, the map is crowded with all departures and arrivals, and
choosing the airport and one runway helps most. The names on the lines then also appear from farther away.

The altitude band and the class in the filters do not apply to procedures. Saved views remember your choice, and a saved
picture names it together with the source.

### Read the card

The card lists the way step by step. Each step names the point where it ends, then the height and the speed there, and
below them how to get there: the turn, the direction from true north and the distance. A procedure for several runways
can have a part for each of them, and an approach ends with the final and the missed approach.

- *at or above*, *at or below*, *between* and *at* are restrictions, as published.
- *calculated 5083 ft MSL* is no restriction, and it is no forecast either. The publisher has calculated this height
  from the gradient for which the procedure is designed. For departures and missed approaches that is the slowest climb,
  often 3.3 % or 2.5 %, so aircraft are usually much higher there, also than the line in 3D.
- *Until the height* or *Until the controller says otherwise* stands where a step does not end at a point.
- *In words* is the description of the publisher, and *Remarks* has what else the file says, such as the equipment or
  the categories of aircraft.
- *Missing* says what is not in the file, for example that the line has a gap, that no leg can be drawn, or that the
  publisher may have the legs in another file.

Where the file says so, a step also has the word *fly-over*, if aircraft have to pass above the point before they turn,
or *fly-by*, if they may turn before it. *Turn estimated at 210 kt* belongs to
[a turn that the program has estimated](#turns-that-are-estimated).

The step of a holding pattern gives its side, its time and its highest speed as published, and *drawn at 230 kt* belongs
to [the size that the program has estimated](#holding-patterns). The map does not write this speed beside the point,
because it is no limit for a flight that passes the point without waiting.

### Heights in 3D

In **3D**, a procedure is drawn at its heights, and thin lines go down to the ground from the points of the selected
one. Files give heights only for some places, and often only a lowest one, so the rest is assumed for the picture:

- A step ends at its published height, or at the lower one if there are two. An aircraft that has to be at or above
  5,000 ft is drawn at 5,000 ft, wherever it really flies.
- Between two known heights, the line climbs or descends evenly. Before the first and after the last one it is level.
- *At or below* says how high an aircraft may be, and not how high it is. Between two other known heights, the line
  therefore only stays below this limit, and above the lower height if the step has one, too. Where no other height is
  known before or after it, the line is drawn at the lower height, or else at the limit.
- A height that no aircraft could reach from those before and after it is not used for the picture. This needs a
  difference of more than 1,000 m and a gradient of more than 12 %, or of 30 % if it is the first or the last height. It
  stays on the card as published, with a remark, and the report of the set names it. The German file has two of them, in
  GERGA 3Q of `EDDB` and in LPV RWY 27 of `EDBH`, and both look like typing errors.
- A departure without a height at its beginning begins at the elevation of the airport.
- A holding is level, at the height at which the way comes to it, but not below the lowest height for waiting there.
- Heights above the ground are drawn as if the ground was at sea level, and flight levels as if the air pressure was the
  standard one.
- Without any height, the line lies on the ground.

This is good for a picture, but not for a calculation of heights between the points.

![The southern VFR route of the invented example in 3D, with the lines from its points to the ground](images/procedure-3d.webp)

### Turns that are estimated

At a fly-by point, an aircraft begins to turn before it reaches the point, but files publish only the two straight lines
that meet there. The program therefore estimates the turn and draws it as a solid line, while the published corner that
the turn cuts off stays on the map as a dotted line in a paler colour. The estimate is made in the same way everywhere:

- The turn has 3° per second, the standard rate at which a full circle takes two minutes. Its shape is an arc of one
  circle that touches both lines, and between its two ends the height changes evenly.
- The speed is 250 kt, or the published limit if that is lower. If the step that ends at the point has no limit, a
  departure uses the next one farther on, because it has to be kept until there, while an arrival or an approach uses
  the last one before. A speed that is only a minimum does not count, and neither does the speed of a holding.
- Where the way goes on after a holding pattern, the turn is the one of an aircraft that does not wait there.
- The published speed is an indicated one, but it is taken as the speed over the ground, without wind and without the
  thinner air higher up. At 250 kt the radius is 2,456 m, and at 210 kt it is 2,063 m.

Real turns are mostly wider than this estimate. Higher up the thinner air makes them so, but low down, too, airliners
usually turn a little more slowly than 3° per second, so they begin earlier and cut the corner more. In one month at
Hamburg, departures turned at about 2.3° per second and passed a corner of 81° about 850 m on the inside, where the
estimate has 650 m. Even so, 90 % of the flights that followed such a turn there were nearer to the estimate than to the
published corner.

There is no estimate at fly-over points, at points of which the file does not say how to pass them, for bends below 3°,
and where the file has the turn itself or the program has closed a gap, as described below. The corner also stays solid
if the arc does not fit on the two lines, because a tighter turn would be invented. Where several ways meet at a point,
only the piece that none of them flies is dotted.

In the German file this gives 3,337 turns in 949 procedures, half of them at 250 kt, and 17 turns do not fit. At 217
points between the approach and the final approach the file contradicts itself, since it calls them fly-by at the end of
one part and fly-over at the beginning of the next one. What the step that leads to the point says counts there, so the
turn is estimated, while the card shows the word of each step.

An estimated turn shows roughly where a flight can be expected if it follows the procedure, but it is no limit, so do
not judge from it whether somebody flew a turn correctly. The published line, its length and its heights stay as they are, also in
[the views for a notebook](#in-a-notebook), where the estimated turns have a view of their own.

### Holding patterns

A file publishes the point of a holding pattern, the side of its turns, the track towards the point and mostly a time and
a highest speed, but not the whole racetrack. The program draws the racetrack from these values, in a colour close to
that of the procedure, because its size is an estimate. It begins at the point with the turn to the published side, goes
back beside the inbound track, and turns again onto the track.

- Both turns are half circles with 3° per second, like [the turns at fly-by points](#turns-that-are-estimated), but with a
  bank of 25° at most. This is the rule of ICAO Doc 8168 for holdings, and from about 170 kt on it makes the turns wider.
  At 230 kt the radius is 3,062 m. The speed is taken as the speed over the ground here, too, without wind.
- The speed is the published limit of the holding pattern, or else the limit of its step. If the file has neither, it is
  the highest speed that ICAO Doc 8168 allows for a holding in normal conditions: 230 kt up to 14,000 ft, 240 kt up to
  20,000 ft and 265 kt above that. The card then says so.
- The straight sides are as long as the published inbound track. If the file has no such line, the published length
  counts, or else the published time at this speed. If the holding pattern has neither, the length of its step counts,
  and without one it is 1 minute, or 1.5 minutes above 14,000 ft.
- The racetrack is level, at the height at which the way comes to it. If the step publishes a higher lowest height for
  waiting there, that one counts. How an aircraft enters the holding pattern is not drawn.

If the file has neither an inbound track nor a course from true north, nothing is drawn, because a magnetic course alone
is not enough. If only the side is missing, the inbound track is drawn as before, and so it is in sets that were stored
by an earlier version, until you add the file again.

The German file has 1,029 steps with a holding pattern in 703 procedures. Since many procedures share one, there are
only about 140 different racetracks on the map, and most of them are about 14 km long and 6 km wide. The inbound
tracks of the file are as long as an aircraft flies in one minute without wind, for which the publisher has converted
the highest speed to the thinner and somewhat warmer air at the lowest height that is published for the step. The
straight sides are therefore a little longer than one minute at the speed of the turns. In 125 steps, all in approaches
that are only for aircraft of category A or B, the inbound track is only as long as for 170 kt, although the limit of
the holding pattern is 230 kt. The program draws the turns for the published limit there, so these racetracks are wider
than such an aircraft needs.

How large real holding patterns are depends on the speed that is really flown. In a year of flights around Hamburg, 25
flew at least one full circle at one of the three holding points there and followed the published inbound track for
2.5 km or more, 22 of them turning to the published side. Those with more than 200 kt over the ground flew back mostly 6
to 8 km beside the inbound track, where the drawing has 6.1 km, and turned with about 2° per second and a bank of 24°.
They are wider because an aircraft moves faster over the ground high up than its indicated speed says. The slower ones,
at about 130 kt, turned with 3° per second and stayed inside at mostly 2 to 4 km. The length differs even more, because
pilots correct for the wind and controllers often ask for another one. The drawing therefore shows where a holding
pattern is and to which side it goes, but it is no measure of how much room a flight may take.

### Turns that are calculated

In the German file, a line often ends at a point and the next one begins only after the turn, so the turn itself is
missing. The program closes such a gap if the next line begins straight ahead, or if one arc of a circle touches both
lines. In this edition, 813 turns were calculated in this way. For 697 of them the file gives the side, and for the
other 116 it follows from the two lines. These arcs come from geometry alone, without speed, bank or wind, so do not
measure how exactly somebody flew a turn against them. On the card, such a step has the remark *turn at its beginning
calculated*.

Turns are not all that is added, because the program also draws the straight piece from a point to where the line of the
file begins, and a straight step for which the file has no line. Together, a tenth of the length of all steps is
calculated, spread over 3,901 of the 12,265 steps. If you measure distances from these lines, the column `calculated_m`
in the view [`procedure_legs`](#in-a-notebook) says for each step how many metres are not from the file, and
`WHERE calculated_m = 0` keeps the steps whose line is only what the publisher has given.

Where no arc fits, the gap stays open, and the card says so. This is the case in 14 procedures.

### What procedures do not tell you

- They are **not for navigation**. Use the current charts of the AIP for that.
- They do not say whether a flight followed one. The program draws both but does not compare them, and controllers often
  lead aircraft on other ways.
- They belong to a date. A SID with a new number at its end may have another way, so look for the edition that was in
  force during your recording. The page [warns you](#dates) if the dates are far apart.
- Their heights are mostly above sea level, whereas aircraft send pressure altitudes. The next section says what this
  means.

## What the heights mean

Aircraft send their *pressure altitude*, which is the height at which the standard atmosphere has the pressure outside.
The limits of airspaces, however, come in three kinds:

| Limit | Meaning | Compared with the altitude of aircraft |
|---|---|---|
| `FL 100` | pressure altitude | exact |
| `3500 ft MSL` | above the sea | off by up to about 1,000 ft, with the air pressure of the day |
| `1000 ft AGL` | above the ground | also off by the height of the ground, which the program does not know |

Nothing is corrected, so a flight that passes a little above a control zone can be counted as inside, and the other way
round. In mountains, limits above the ground say very little. `GND` is treated as no lower limit, because many aircraft
send heights below zero on the ground, and `FL 999` means unlimited.

Some files leave a limit out. The card then says *not published*, and **Only flights through it** counts flights at any
height on that side. If only a class has no limit of its own, the limit of the whole airspace is used, and the card says
so.

## Dates

Sources only offer the data of today, while your recording may be from last year. If so, the page warns you below the
name of the set. Airspaces change every four weeks, though mostly only a little. For a study, look for the file that was
in force, or say in your text which one you used. A saved picture names source, licence and date.

The card shows hours of activity if the source has them, but they are not applied, so an area is on the map even if it
was not active.

**Update** in the details of a set (the arrow beside its name) downloads the data of today as a new set. The old one
stays until you remove it, and saved views go on using it. Once it is gone, they take the newest one.

## Add a file

**Add a file** shows what a file contains before anything is stored, and asks for what is missing: title, publisher,
licence and the first day on which it holds. AIXM may be split into several files, for example one for airspaces and one
for navaids, which you then choose together. A zip works, too. For GeoJSON, you say which properties are the name and
the limits. JSON files can have up to 200 MB, others up to 1 GB. After you have added your own file, everything in it is
switched on, and the map goes there if you would hardly see it otherwise. **Go to** in the details of a set takes you
back at any time.

If you add the same file again with the same title and date, it replaces what you added before and is on the map again.
Another file gets a place of its own even if it has the same name, and its title then ends with (2), unless you
[let it replace the old one](#correct-and-replace).

If a file states terms of use but no licence, the details of the set show these terms, and it is treated as not free for
commercial use.

What cannot be read is never left out in silence. The details of a set have a report that says, for example, that a part
of an airspace belongs to the neighbour and is not in the file, and the card of such an airspace says so, too.

Airways, airports and runways are not read from AIXM, and neither are minimum sector altitudes.

If the program runs in a container, the page only sees files in the folder that you mount at `/import`, as
[Docker](docker.md#folders) explains.

You can do the same in a shell. The date at the end of a name, which `list` shows, is the one on which the data was
published or, if a file does not say, added:

```sh
visualizair aero fetch DE AT
visualizair aero inspect airspaces.xml
visualizair aero add airspaces.xml navaids.xml --title "Germany" --licence "see the website of the publisher"
visualizair aero list
visualizair aero issues openaip/DE/2026-12-28
visualizair aero remove openaip/DE/2026-12-28
```

If a set was damaged, for example by a full disk, the list names it and says what is wrong. Remove it and load it again;
the others are not affected.

## Your own objects

What nobody offers as a file, you can draw yourself: the VFR routes and reporting points of a chart, a missing
departure, a traffic circuit, or the area of a study. The program reads such drawings from GeoJSON, a format that QGIS
and most other map programs can write. A line becomes a procedure, a point a reporting point, and an area an airspace,
and one file can have all three.

[`docs/examples/vfr-procedures.geojson`](examples/vfr-procedures.geojson) is a small example with two VFR routes, four
reporting points, a traffic circuit and a zone around the invented aerodrome Musterfeld. Add it to see how such a file
looks on the map, or open it in a text editor and use it as a pattern.

![The example on the map, with the card of its northern route](images/own-objects.webp)

### Draw the routes of a chart in QGIS

[QGIS](https://qgis.org) is free. The names of menus below are those of its manual. The import was tried with files in
the form that QGIS writes, but nobody has clicked through these steps in QGIS itself yet.

1. **Save the chart as a picture**, for example the visual operation chart of the airport from the AIP.
2. **Put the chart in its place.** Choose *Layer*, *Georeferencer* and open the picture. With *Add GCP Point*, click at
   least four places whose coordinates you know, spread over the whole chart, and type their coordinates in decimal
   degrees, the longitude as X. The crossings of the printed degree lines are best. In the *Transformation settings*,
   take *Polynomial 1*, the target system `EPSG:4326` (WGS 84) and *Load in project when done*. Then click *Start
   georeferencing*.
3. **Check it.** The runway and the reporting points have to be where their published coordinates say. How far they are
   off is also how far off your routes will be.
4. **Make a layer for each shape** with *Layer*, *Create Layer*, *New Temporary Scratch Layer*: one with the type
   *Point*, one with *LineString*, and one with *Polygon* if you need areas. Choose `EPSG:4326`, and add the fields of
   the table below as text. Use the same names in all layers. Temporary layers are gone when you close QGIS, so export
   them before.
5. **Draw the points first.** If the AIP lists their coordinates, type these, because they are more exact than a click
   on the chart.
6. **Draw each route as one line in the direction of flight**, with a corner at every reporting point. Switch on *Enable
   snapping*, so that the corner is exactly on the point. In a curve, set more corners.
7. **Save each layer** with a right click, *Export*, *Save Features As*. The format is *GeoJSON*, and the CRS
   `EPSG:4326`.
8. **Add the files** in the page with **Add a file**, all of them at once, so that they become one set and the routes
   find their points.

### The properties

If the fields have the names in this table, the program does not ask you what they mean. Usual other names, such as
`title`, `floor`, `ceiling` or `description`, are understood as well, and so are German ones, such as `Bezeichnung`,
`Art`, `Untergrenze`, `Höhe min` or `Flugplatz`. If yours are different, choose them under **More options for this
file**, or in a shell with `--set`, for which `visualizair aero inspect` lists the possible values.

| Property | For | What to write | If it is empty |
|---|---|---|---|
| `name` | all | `NOVEMBER`, `Route north` | it gets the name of the file and a number |
| `kind` | routes | `VFR route`, `SID`, `STAR`, `approach`, or `other` for any other line. `traffic circuit` and `Platzrunde` count as `other` | VFR route |
| | points | `VRP` or `Meldepunkt`, `waypoint`, `other`. `Pflichtmeldepunkt` also says that the report is compulsory | VFR reporting point |
| | areas | `CTR`, `RMZ`, `TMZ`, `ATZ`, `restricted`, `danger`, `gliding` and the other kinds of airspace | other |
| `airport` | routes, points | the ICAO code, such as `EDDH`. A point can have several, a route only one | a route stands under *Without an airport* |
| `runways` | routes | `23` or `05/23` | for all runways |
| `lower`, `upper` | routes, areas | `1500 ft MSL`, `1000 ft AGL`, `FL 65`, `GND` | not published |
| `compulsory` | points | `true` or `yes`, `false` or `no` | not known |
| `ident` | points | a short name, such as `N` | none |
| `remarks` | all | any text | none |

- **Heights of a route** are read as pilots would: only `lower` means at or above, only `upper` at or below, both mean
  between them, and twice the same means exactly this height. If a height has no unit, or does not say from where it is
  measured, the program asks you. Corners can also have a height of their own as a third coordinate, in metres above the
  sea, and it does no harm if some corners have none.
- **Points on a route** divide it into steps and give these their names. A point counts as part of a route if it is
  within 200 m of a corner, even if the two are in different files that you add together.
- **A word that is no known kind** does not stop the import. The object gets the kind that you choose under *Kind of all
  other lines*, *points* or *areas*, and the card of a route or area keeps the word as its *Source type*.
- **Several shapes in one object** are read, too. Each point of a `MultiPoint` becomes a point of its own, and each line
  of a `MultiLineString` a part of the same route. Only a `GeometryCollection` is not read.
- **What the program did not use** is told before you add the file, and what it had to change afterwards.

The file has to be in longitude and latitude (WGS 84). If it names another coordinate system, or if its numbers are
metres and not degrees, the program says so and does not guess.

### Correct and replace

To change something, edit your drawing, export it again, and open the details of the set with the arrow beside its name.
**Replace with a new file…** puts the new files in the place of the old set. It replaces the whole set, so choose all of
its files again, also those that have not changed. Title, publisher and licence stay unless you change them, and the
form proposes the same properties and units as last time. The date does not stay, so type the new one if the file has
none. If the import fails, the old set stays. A filter by one of its areas goes on with the new version, and ends if
that has no such area any more.

If you use **Add a file** instead and a set with this title exists, the form offers *Replace the stored …*. In a shell,
name the old set, as `visualizair aero list` shows it:

```sh
visualizair aero add vfr-procedures.geojson --title "VFR Musterfeld"
visualizair aero add vfr-procedures.geojson --replace files/VFR-Musterfeld/2026-12-29
```

The command keeps title, publisher and licence as well, but if you had chosen properties or units with `--set`, give
them again. Only your own files can be replaced like this. Downloads have **Update**.

### Whose drawing it is

Charts are protected by copyright, and a drawing made from one is not free only because you drew the lines. Before you
pass on such a file, or publish a picture with it, look at the terms of the publisher, even if you may use the chart for
your own work. Write source and terms into the fields **Publisher** and **Licence** when you add the file, and the page
and saved pictures name them. Without a licence, the page reminds you that it is not known.

### Areas of your own

For a study area, one polygon is enough. You can draw it in QGIS as above, or write the file by hand:

```json
{
  "type": "FeatureCollection",
  "features": [
    {
      "type": "Feature",
      "properties": { "name": "Berlin low", "floor": "GND", "ceiling": "5000 ft MSL" },
      "geometry": {
        "type": "Polygon",
        "coordinates": [[[13.05, 52.2], [14.0, 52.2], [14.0, 52.55], [13.05, 52.55], [13.05, 52.2]]]
      }
    }
  ]
}
```

![On the example day, 438 of 1,742 flights go through this area](images/airspace.webp)

## In a notebook

```python
ds.sql("""
    SELECT name, kind, icao_class, lower_text, upper_text
    FROM airspaces JOIN airspace_volumes USING (set, uid)
    WHERE kind = 'ctr' ORDER BY name
""")

ds.flights_through("openaip/DE/2026-12-28", uid)  # the ids of the flights
```

Procedures are in four views, one for the procedures, one for their steps, `procedure_turns` for the estimated turns and
`procedure_holds` for the racetracks of the holding patterns. This query lists the steps:

```python
ds.sql("""
    SELECT p.name, l.part, l.leg, l.end_fix, l.lower_text, l.height_rule, l.speed_kt
    FROM procedures p JOIN procedure_legs l USING (set, uid)
    WHERE p.kind = 'sid' AND p.airport = 'EDDH' AND p.has_path
    ORDER BY p.name, l.part, l.leg
""")
```

If you add airspaces or procedures, open the dataset afterwards, because one that is already open does not see them.

[The guide for plugins](plugins.md#the-data-views-and-columns) lists all columns, and explains how a plugin can add
[a source or a format](plugins.md#read-other-files). The colours are set in
[the style file](../packages/visualizair/src/visualizair/style/README.md#airspaces), also those of
[procedures](../packages/visualizair/src/visualizair/style/README.md#procedures).
