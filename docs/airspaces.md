# Airspaces, airports and navaids

What the tab **Airspace** shows, where the data comes from, and how far it can be trusted. Do not use any of it for
flying: it is for looking at recorded traffic.

## Where the data comes from

| Source | What it has | Licence | How you get it |
|---|---|---|---|
| [OurAirports](https://ourairports.com) | airports and runways, worldwide | public domain | it is part of the program |
| [openAIP](https://www.openaip.net) | airspaces, navaids and reporting points of 132 countries | CC BY-NC 4.0: name the source, no commercial use | **Get data**, tick countries |
| AIXM 5.1 files | what the publisher put in, often with control sectors and the upper airspace | the terms of the publisher | **Add a file** |
| GeoJSON files | any areas, such as those of a study | yours | **Add a file** |

Several air navigation services offer AIXM files on their websites, for example those of Germany, Spain and the United
Kingdom. The program does not pass on any of this data. It keeps it on your computer, and the internet is only used
after you have pressed **Download** or **Update**. With `visualizair serve --offline` not even that is possible.

openAIP is made by volunteers and is best in the lower airspace. For flights above about 10,000 ft, or for sectors, look
for the AIXM file of the country. You can switch on both and compare them; they are not merged.

## See what is there

- **Kinds.** At first you see where somebody needs a clearance or must not fly: control zones, controlled areas,
  prohibited, restricted and danger areas. Everything else is one click away under **Airspaces**.
- **Class** and the **altitude band** of the filters apply as well. With a band from 0 to 5,000 ft only airspaces stay
  that reach into it.
- **Right-click** the map to see all airspaces at that place, the highest first. Where there is no track, a normal click
  does the same.
- **Only flights through it**, on the card of an airspace, keeps the flights that were inside its area and between its
  limits at the same moment. Time window, weekdays and hours apply, too.
- In **3D** airspaces stand between their limits. Only the selected one has walls.

Some airspaces consist of parts, and files often have the parts as airspaces of their own. If the whole is on the map,
its parts are not drawn a second time. The search finds them all the same.

## What the heights mean

Aircraft send their *pressure altitude*: the height at which the standard atmosphere has the pressure outside. Airspaces
have three kinds of limits:

| Limit | Meaning | Compared with the altitude of aircraft |
|---|---|---|
| `FL 100` | pressure altitude | exact |
| `3500 ft MSL` | above the sea | off by up to about 1,000 ft, with the air pressure of the day |
| `1000 ft AGL` | above the ground | also off by the height of the ground, which the program does not know |

Nothing is corrected. So a flight that passes just above a control zone can be counted as inside, and the other way
round. In mountains, limits above the ground say very little. `GND` has no lower limit, because many aircraft send
heights below zero on the ground. `FL 999` means unlimited.

Some files leave a limit out. Then the card says *not published*, and **Only flights through it** counts flights at any
height on that side. If only a class has no limit of its own, the limit of the whole airspace is used and the card says
so.

## Dates

Sources only offer the data of today, while your recording may be from last year. Then the page warns below the name of
the set. Airspaces change every four weeks, mostly a little. For a study, look for the file that was in force, or say in
your text which one you used. A saved picture names source, licence and date.

Hours of activity are shown on the card if the source has them, but they are not applied: an area is on the map even
if it was not active.

**Update** in the details of a set (the arrow beside its name) downloads the data of today as a new set. The old one
stays until you remove it, and saved views go on with it. If it is gone, they take the newest one.

## Add a file

**Add a file** shows what a file has before anything is stored, and asks for what is missing: title, publisher,
licence and the first day on which it holds. AIXM may be split into several files, for example airspaces and navaids;
choose them together. A zip works, too. For GeoJSON you say which properties are the name and the limits. JSON files can
have up to 200 MB, others up to 1 GB.

The same file with the same title and date replaces what you added before, and is on the map again. Another file gets a
place of its own, even if it has the same name: the title then ends with (2).

If a file states terms of use but no licence, the details of the set show these terms, and it is treated as not free for
commercial use.

What cannot be read is never left out in silence. The details of a set have a report, for example that a part of an
airspace belongs to the neighbour and is not in the file. The card of such an airspace says so, too.

Not read from AIXM: routes, procedures, airports and runways.

### Areas of your own

For a study area, write a GeoJSON file or draw one in QGIS. With these names of the properties, nothing is asked:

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

In a container the page only sees files in the folder that you mount at `/import`, see [Docker](docker.md#folders).

The same in a shell. The date at the end of a name is the one on which the data was published or, if a file does not say, added; `list` shows it:

```sh
visualizair aero fetch DE AT
visualizair aero inspect airspaces.xml
visualizair aero add airspaces.xml navaids.xml --title "Germany" --licence "see the website of the publisher"
visualizair aero list
visualizair aero issues openaip/DE/2026-12-28
visualizair aero remove openaip/DE/2026-12-28
```

If a set was damaged, for example by a full disk, the list names it and what is wrong. Remove it and load it again; the
others are not affected.

## In a notebook

```python
ds.sql("""
    SELECT name, kind, icao_class, lower_text, upper_text
    FROM airspaces JOIN airspace_volumes USING (set, uid)
    WHERE kind = 'ctr' ORDER BY name
""")

ds.flights_through("openaip/DE/2026-12-28", uid)  # the ids of the flights
```

Open a dataset after you have added airspaces: one that is already open does not see them.

[The guide for plugins](plugins.md#the-data-views-and-columns) lists all columns. A plugin can also add
[a source or a format](plugins.md#read-other-files). Colours are in
[the style file](../packages/visualizair/src/visualizair/style/README.md#airspaces).
