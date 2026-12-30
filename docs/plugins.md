# Write a plugin

A plugin adds your own analysis to visualizAIR: some Python and SQL that turns flights into tables, charts and layers on
the map. You need to know Python, but nothing about web pages.

The same code works in a notebook, in the shell and in the page. All examples below run as they are, once you have
replaced `my-data` with the folder of your dataset. If you have none yet, [Getting started](getting-started.md) shows
how to get one, either an invented day in one command or your own files. With Docker, your plugins belong in the folder
that you mount at [`/plugins`](docker.md#plugins-and-style).

1. [Your first plugin](#your-first-plugin)
2. [Try it in a notebook](#try-it-in-a-notebook)
3. [The data: views and columns](#the-data-views-and-columns)
4. [Filters](#filters)
5. [Tables](#tables)
6. [Attributes of flights: something new to filter by](#attributes-of-flights-something-new-to-filter-by)
7. [Layers on the map](#layers-on-the-map)
8. [Charts](#charts)
9. [Parameters](#parameters)
10. [Long calculations](#long-calculations)
11. [Colours and settings](#colours-and-settings)
12. [Read other files](#read-other-files)
13. [Download flights from another source](#download-flights-from-another-source)
14. [Mistakes and what they look like](#mistakes-and-what-they-look-like)
15. [Your own layers and panels, in JavaScript or TypeScript](#your-own-layers-and-panels-in-javascript-or-typescript)

## Your first plugin

A plugin is a folder with a file `plugin.py`. For your first one, make a folder `aircraft-types` and put this into it:

```python
# aircraft-types/plugin.py
import visualizair as vz

plugin = vz.Plugin(id="aircraft-types", api=1, title="Aircraft types")


@plugin.analysis(id="count", title="Which aircraft types fly here?")
def count(ctx: vz.Context) -> vz.Result:
    """Flights and hours per aircraft type."""
    types = ctx.table(
        "types",
        """
        SELECT typecode, count(*) AS flights, sum(duration_s) / 3600 AS hours
        FROM scoped_flights
        WHERE typecode IS NOT NULL
        GROUP BY typecode
        ORDER BY flights DESC""",
    )
    return vz.Result(tables=[types])
```

Then check it. This command runs the analysis on a small made-up recording and tells you what is wrong:

```sh
visualizair plugin check aircraft-types
```

Now run it on your data. The name of the analysis consists of the id of the plugin, a point, and the id of the analysis:

```sh
visualizair run aircraft-types.count my-data --plugins aircraft-types
```

You can also see it in the page:

```sh
visualizair serve my-data --plugins aircraft-types
```

Leave the page open while you change `plugin.py`, because it uses the new version as soon as you save the file.

To have the plugin always there without `--plugins`, move the folder to `~/.config/visualizair/plugins/`, or on Windows
to `%APPDATA%\visualizair\plugins\`. The command `visualizair plugin list` shows all plugins and what is wrong with
them, including those whose folder cannot be read.

If you want a larger example to start from, with a layer, a chart and parameters, let the program write one:

```sh
visualizair plugin new slow-traffic --in my-plugins
```

A plugin is a program with all your rights on this computer, so only use plugins of people you trust.

## Try it in a notebook

In a notebook you need no folder, because you can define the plugin in a cell and give the function to `vz.run`:

```python
import visualizair as vz

ds = vz.open("my-data")
plugin = vz.Plugin(id="notebook", api=1, title="From my notebook")


@plugin.analysis(id="longest", title="The longest flights")
def longest(ctx: vz.Context) -> vz.Result:
    flights = ctx.table(
        "flights",
        "SELECT flight_id, callsign, distance_km FROM scoped_flights ORDER BY distance_km DESC LIMIT 10",
    )
    return vz.Result(tables=[flights])


result = vz.run(longest, ds)
result
```

The notebook shows facts, tables and pictures. For the map and the other charts, start `visualizair serve my-data` in a
terminal, open the page, and send the result there:

```python
result.show()
```

The numbers of a result are Arrow tables, so other libraries can go on with them:

```python
frame = result.table("flights").arrow.to_pandas()
```

The analyses that come with visualizAIR run in the same way, except that you give their name instead of a function:

```python
result = vz.run("density.map", ds, width_km=10)
movements = vz.run("airports.movements", ds).table("movements").arrow
```

In the shell, `--set` gives a parameter, and `--out` writes CSV, Parquet and the charts into a folder. The file
`about.json` in this folder names the source of the data, its licence and the filters:

```sh
visualizair run density.map my-data --set width_km=10 --out density
```

## The data: views and columns

You ask for data in SQL, with `ctx.sql(...)` in an analysis and with `ds.sql(...)` in a notebook. Both know these views:

| View | One row per |
|---|---|
| `flights` | flight |
| `points` | position, every one that was received |
| `points_5s` | about 5 seconds, good for most questions and much faster than `points` |
| `points_30s` | about 30 seconds, and where the track turns |
| `coverage` | hour and input folder: `hour`, `input_group`, `rows`. No rows means no data, not no traffic |
| `airports` | airport of the world |
| `runways` | direction of a runway: 07L and 25R are two rows |
| `airspaces`, `airspace_volumes`, `navaids`, `aero_points`, `procedures`, `procedure_legs`, `procedure_turns`, `procedure_holds` | what you have added with `visualizair aero`, empty until then |
| `scoped_flights`, `scoped_points`, `scoped_points_5s`, `scoped_points_30s` | the same with the filters of the page. Only in an analysis |
| `scoped_times` | stretch of time that the filters let through: `start` belongs to it, `"end"` does not. Only in an analysis |

`flights` has these columns:

| Column | Meaning |
|---|---|
| `flight_id` | number of the flight, in this dataset only |
| `track_key`, `icao24`, `registration`, `typecode` | the aircraft |
| `callsign`, `callsigns` | the callsign, and how many different ones there were |
| `start`, `end`, `duration_s` | first and last position, not take-off and landing. Write `"end"` in quotes, because it is a word of SQL |
| `n_points_raw`, `n_points_5s`, `n_points_30s` | rows in the three views with points |
| `west`, `south`, `east`, `north` | the box around the track |
| `altitude_min_m`, `altitude_max_m`, `distance_km` | lowest and highest altitude, length of the track |
| `kind` | `flight`, or `ground` and `vehicle` for what never flew |
| `start_reason`, `end_reason` | `ground`, or why the track begins or ends in the air: `area_edge`, `altitude_limit` and `time_edge` mean that your data ends there; `air` means that reception did |
| `origin`, `destination` | airports if your source knows them, otherwise null |
| `source_flight` | the flight number of the source |
| `split_by` | why the flight begins here: `start` of the track, `gap` or `max_gap` after a pause, `stop` after a stop on the ground, `source_flight` or `source_break` because the source says so |

`points`, `points_5s` and `points_30s` have these columns:

| Column | Meaning |
|---|---|
| `flight_id`, `timestamp` | which flight and when, in UTC |
| `latitude`, `longitude` | degrees |
| `altitude_m`, `altitude_ft` | pressure altitude, for a standard atmosphere, which is not the height above ground or sea |
| `geoaltitude_m`, `geoaltitude_ft` | altitude from GPS, if the aircraft sends it |
| `groundspeed_ms`, `groundspeed_kt`, `vertical_rate_ms`, `vertical_rate_fpm` | speeds |
| `track` | direction of flight in degrees, 0 is north |
| `on_ground` | as the source says, can be null |
| `dt_s` | seconds until the next row: the time that this row stands for |
| `gap_before` | reception was interrupted before this row, so there is no known line to it |

Only `points` also has `plausible`, `altitude_plausible`, `position_age_s`, `callsign` and `squawk`. If you use this
view, leave out rows with `plausible = false`, as the other two views have done already. Further columns of your files
are there too: those with one value per flight are in `flights`, the others in `points`.

`airports` has `airport` (the four letters), `iata`, `name`, `kind` (`large`, `medium`, `small`, `heliport`, `seaplane`,
`balloonport`), `municipality`, `country`, `latitude`, `longitude` and `elevation_m`.

`runways` has `airport`, `runway` (`25R`), `opposite` (`07L`), `latitude` and `longitude` of the threshold for landing,
`end_latitude` and `end_longitude` of the far end, `heading` (true, not magnetic), `length_m`, `width_m`, `surface` and
`elevation_m`. Many small airfields have no runways in the list.

The views with aeronautical data have `set` in common, the name of a set such as `openaip/DE/2026-12-28`. Several
editions can be there, so say which one you mean:

- `airspaces` has `set`, `uid`, `name`, `designator`, `country`, `kind`, `kind_group`, `activity`, `military`,
  `source_type`, `activation`, `times`, `remarks`, `incomplete`, `parts_of`, `covered_by`, `valid_from`, `valid_to`,
  `match_key` and `document`.
- `airspace_volumes` has the shapes, one or several for each `uid`: `set`, `uid`, `volume`, `icao_class`, `lower_m` and
  `upper_m` (null: `lower_basis` and `upper_basis` say why), `lower_text` and `upper_text` as people write them,
  `lower_value`, `lower_unit`, `lower_ref`, `lower_note`, `upper_value`, `upper_unit`, `upper_ref`, `upper_note` as
  published, the box `west`, `south`, `east`, `north`, `label_longitude`, `label_latitude` and `geometry`, the outline
  as WKB.
- `navaids` has `set`, `uid`, `name`, `ident`, `kind`, `frequency_khz`, `channel`, `longitude`, `latitude`, `country`,
  `source_type` and `document`.
- `aero_points` has `set`, `uid`, `name`, `kind`, `compulsory`, `longitude`, `latitude`, `country`, `source_type`,
  `document`, the short name `ident`, the list `airports` and `remarks`.
- `procedures` has one row for each departure, arrival, approach or VFR route: `set`, `uid`, `name`, `designator`,
  `kind`, `airport`, the list `runways`, `rnav`, `country`, `source_type`, `description`, `remarks`, `incomplete` (what
  is missing, in words), `has_path` (false if the file does not give its way), `length_m` of all its parts together, the
  box `west`, `south`, `east`, `north`, `valid_from`, `valid_to` and `document`.
- `procedure_legs` has the steps of each `uid`, in the order of `part` and `leg`: `set`, `uid`, `part`, `part_name`,
  `part_role`, `part_runways`, `leg`, `type`, `start_fix` and `end_fix`, `longitude` and `latitude` of the fix at the
  end, `lower_value`, `lower_unit`, `lower_ref`, `lower_note`, `lower_m`, `lower_basis`, `lower_text`, `upper_value`,
  `upper_unit`, `upper_ref`, `upper_note`, `upper_m`, `upper_basis` and `upper_text` as for volumes, `height_rule`,
  `speed_kt`, `speed_rule`, `course`, `length_m`, `turn`, `fly_over`, `remarks`, `start_height_m` and `end_height_m`,
  which are assumed for drawing where nothing is published, `calculated_m`, the metres of the path that are not from the
  file because it leaves them out, such as a turn, `corner_start_m` and `corner_end_m`, the metres at both ends of the
  path that nobody flies because the estimated turns cut them off, and `geometry`, the whole path as WKB.
- `procedure_turns` has the turns that are [estimated at fly-by points](airspaces.md#turns-that-are-estimated), and
  nothing of them is published: `set`, `uid`, `part` and `leg` of the step before the turn, `next_part` and `next_leg`
  of the step after it, the name of the point `fix`, the `angle` in degrees between both directions, `side` (left or
  right), `speed_kt`, `radius_m`, `lead_m`, the metres from the beginning of the turn to the point and from there to its
  end, and `geometry`, the arc as WKB.
- `procedure_holds` has the racetracks of the [holding patterns](airspaces.md#holding-patterns), whose size is estimated:
  `set`, `uid`, `part` and `leg` of the step, the name of the point `fix`, `side` (left or right), `speed_kt`,
  `speed_from` ("hold" or "leg" if a limit is published for one of them, and "icao" for the highest speed of ICAO),
  `radius_m` of the turns, `straight_m`, the length of the straight sides, `inbound_course` in degrees from true north,
  and `geometry`, the way once around from the point to the point as WKB.

This query lists the departures of an airport step by step. Both views have `length_m` and `remarks`, so give them short
names and write these in front of the columns:

```python
steps = ds.sql(
    """
    SELECT p.name, p.runways, l.part_name, l.end_fix, l.height_rule, l.lower_text, l.upper_text, l.speed_kt
    FROM procedures p JOIN procedure_legs l USING (set, uid)
    WHERE p.kind = 'sid' AND p.airport = $airport AND p.has_path
    ORDER BY p.set, p.name, l.part, l.leg
    """,
    airport="EDDH",
).df()
```

The kinds are `sid`, `star`, `approach`, `vfr_route` and `other`. If `height_rule` is `at`, `at_or_above`, `at_or_below`
or `between`, the height is a restriction, and if it is null, the file does not say so. `start_height_m` and
`end_height_m` are made for a picture and are no published values.

`ds.flights_through(set, uid)` gives the ids of the flights that were inside an airspace, in area and height at the same
time. In a plugin the dataset is `ctx.dataset`, and you have to pass on the limits of the filters yourself. Whoever uses
your plugin may have no airspaces yet, so say what is missing, as in this example:

```python
@plugin.analysis(id="zones", title="Flights per control zone")
def zones(ctx: vz.Context) -> vz.Result:
    """How many flights were inside each control zone."""
    found = ctx.sql("SELECT set, uid, name FROM airspaces WHERE kind = 'ctr' ORDER BY name").fetchall()
    if not found:
        return vz.Result(notes=["There are no control zones on this computer. Get some in the tab Airspace."])
    flights = {id for (id,) in ctx.sql("SELECT flight_id FROM scoped_flights").fetchall()}
    limits = {
        name: getattr(ctx.scope, name)
        for name in ("start", "end", "altitude_min_m", "altitude_max_m", "recurring")
    }
    rows = []
    for number, (set_id, uid, name) in enumerate(found):
        ctx.progress(number / len(found), name)
        inside = flights.intersection(ctx.dataset.flights_through(set_id, uid, **limits))
        rows.append({"zone": name, "flights": len(inside)})
    return vz.Result(tables=[ctx.table("zones", rows)])


result = vz.run(zones, ds)
```

Two rules prevent most wrong numbers:

- **Add up seconds, do not count rows.** Rows are not evenly spaced, but `sum(dt_s)` is the time in every view.
- **Give SQL its values as parameters**, not with an f-string, by writing `$speed` in the text and `speed=...` behind
  it.

```python
slow = ds.sql(
    "SELECT sum(dt_s) / 3600 AS hours FROM points_5s WHERE groundspeed_kt < $speed AND on_ground IS NOT TRUE",
    speed=200,
).fetchall()
```

Beside the [functions of DuckDB](https://duckdb.org/docs/stable/sql/functions/overview) you can use these in SQL:

| Function | Result |
|---|---|
| `distance_m(lat1, lon1, lat2, lon2)` | distance in metres |
| `course_deg(lat1, lon1, lat2, lon2)` | direction from the first place to the second, 0 to 360 degrees |
| `hex_cell(longitude, latitude, level)` | the cell of a grid of hexagons, smaller at a higher level |
| `hex_longitude(cell)`, `hex_latitude(cell)` | the middle of the cell |
| `hex_area_km2(cell)`, `hex_level(cell)` | its true area, and its level |

To choose a level, `vz.hexagons.level_for(5, latitude=50)` gives you the one with cells about 5 km wide at 50 degrees of
latitude, and `vz.hexagons.width_km(level, latitude=50)` tells you how wide they really are: 6.3 km.

## Filters

The page has a time window, an altitude band and other filters, and the views `scoped_*` contain only what passes them.
Use these views unless you have a reason not to, so that your analysis answers for what the user sees.

In a notebook you set the same filters with `vz.Scope`:

```python
morning = vz.Scope(start="2026-05-01T23:00", end="2026-05-02T00:30", altitude_max_m=3000)
result = vz.run(longest, ds, scope=morning)
airbus = vz.run(longest, ds, scope=vz.Scope(where="typecode = 'A320'"))
mornings = vz.Recurring(days="Mon-Fri", start="06:00", end="09:00", zone="Europe/Berlin")
result = vz.run(longest, ds, scope=vz.Scope(recurring=mornings))
landings = vz.run(longest, ds, scope=vz.Scope(attributes={"airports.runways": "movement = 'landing' AND runway = '25L'"}))
```

- `where` is a condition in SQL on the columns of `flights`.
- `recurring` counts only these hours on these days. The hours are those of the clock in `zone`, also in summer, and
  `start` belongs to them while `end` does not. A span over midnight belongs to the day on which it begins, so
  `days="Fri", start="22:00", end="06:00"` goes into Saturday morning.
- `attributes` are conditions on what plugins know about flights, on [labels, and on the columns of the
  points](#labels-and-the-columns-of-the-points), see [below](#attributes-of-flights-something-new-to-filter-by). One
  row of the flight has to meet the whole condition. If the rows are events with a time, such as landings, only those
  within the time limits count: with `start="06:00"` above, the landing itself was after six. With `None` instead of a
  condition, you get the flights without any row that counts.

All other times are in UTC. You can set the same filters in the shell:

```sh
visualizair run airports.movements my-data --days Mon-Fri --time 06:00-09:00 --zone Europe/Berlin
visualizair run density.map my-data --attributes airports.runways "movement = 'landing' AND runway = '25L'"
```

`scoped_flights` has the flights with at least one row in the time window, the recurring hours and the altitude band.
Its columns still describe the whole flight, so `distance_km` is not the distance within the window. For that you have
to add up points.

Note also that **rows beside each other may not follow each other**. If the filter cuts out a piece of a flight, the
rows before and after it become neighbours. Whoever draws a line between neighbours, for example with `lead()`,
therefore has to check the time:

```python
@plugin.analysis(id="distance", title="Distance flown")
def distance(ctx: vz.Context) -> vz.Result:
    """Kilometres flown within the filters."""
    km = ctx.sql("""
        SELECT coalesce(sum(distance_m(latitude, longitude, to_latitude, to_longitude)) / 1000, 0)
        FROM (
            SELECT *, lead(latitude) OVER track AS to_latitude, lead(longitude) OVER track AS to_longitude,
                epoch(lead(timestamp) OVER track - timestamp) AS seconds, lead(gap_before) OVER track AS gap
            FROM scoped_points_5s
            WINDOW track AS (PARTITION BY flight_id ORDER BY timestamp)
        )
        WHERE NOT gap AND seconds <= dt_s + 0.01""").fetchall()[0][0]
    return vz.Result(facts={"Distance flown [km]": round(km)})


low = vz.run(distance, ds, scope=vz.Scope(altitude_max_m=3000))
```

The map does it more exactly, because it cuts the line between two rows where it crosses the limit. This matters for a
narrow band or a short time window, since a climbing aircraft may have no row inside. The bundled `density.map` cuts
like the map.

To count **events**, which have a time of their own, such as landings, take the events of whole flights and keep those
in `scoped_times`. Otherwise a flight that was cut off by the filter would seem to end in the air. For a **rate**,
divide by the hours that were let through, not by those between the first and the last flight:

```python
@plugin.analysis(id="starts", title="Flights that begin")
def starts(ctx: vz.Context) -> vz.Result:
    """How many tracks begin per hour, within the filters."""
    begin = ctx.table(
        "begin",
        """
        SELECT flight_id, f.start FROM flights f JOIN scoped_times t ON f.start >= t.start AND f.start < t."end"
        WHERE flight_id IN (SELECT flight_id FROM scoped_flights)""",
    )
    hours = ctx.sql('SELECT coalesce(sum(epoch("end" - start)), 0) / 3600 FROM scoped_times').fetchall()[0][0]
    return vz.Result(tables=[begin], facts={"Per hour": round(len(begin) / hours, 1) if hours else 0})


rate = vz.run(starts, ds, scope=vz.Scope(recurring=vz.Recurring(start="22:00", end="00:00")))
```

If you need the limits themselves, `ctx.scope` has them as values (`ctx.scope.start`, `ctx.scope.altitude_max_m`, ...;
`None` means no limit), and `ctx.flights` is the number of flights that pass. Filters can leave nothing, which is a case
that `plugin check` tries too.

## Tables

`ctx.table(name, data)` makes a table of the result, where `data` is SQL, a pandas or Polars frame, an Arrow table, or a
list of dictionaries. With `describe` you add titles, units and the number of decimals. SQL can also read what you have
calculated before, by the name of the variable:

```python
@plugin.analysis(id="speeds", title="Speed by aircraft type")
def speeds(ctx: vz.Context) -> vz.Result:
    """The average ground speed in cruise."""
    cruise = ctx.table(
        "cruise",
        """
        SELECT flight_id, sum(groundspeed_kt * dt_s) / sum(dt_s) AS speed
        FROM scoped_points_5s WHERE altitude_ft > 20000 GROUP BY flight_id HAVING sum(dt_s) > 0""",
    )
    # "cruise" is the variable from above.
    by_type = ctx.table(
        "by_type",
        """
        SELECT typecode, avg(speed) AS speed, count(*) AS flights
        FROM cruise JOIN flights USING (flight_id)
        WHERE typecode IS NOT NULL GROUP BY typecode ORDER BY speed DESC""",
    ).describe(
        "Speed by type",
        typecode=vz.Column("Type"),
        speed=vz.Column("Ground speed", unit="kt", decimals=0),
        flights=vz.Column("Flights"),
    )
    members = ctx.table("members", "SELECT typecode, flight_id FROM cruise JOIN flights USING (flight_id)")
    # A click on a type in the table shows only its flights on the map.
    by_type.flights_from(members, on="typecode")
    return vz.Result(
        tables=[by_type],
        facts={"Flights in cruise": len(cruise)},
        notes=["Ground speed is not airspeed: wind counts."],
    )


result = vz.run(speeds, ds)
```

The `facts` are the numbers on top, while the `notes` say what a reader must know in order not to misunderstand the
result. Write them, because in a year you will be that reader. A column with `hidden=True` is in the exports but not on
the screen.

Put the columns that matter first, because beside the map there is room for about four. A click on a row shows its
flights if you have called `flights_from`, or else its place, if a layer draws the table.

With pandas, you calculate with a frame and make the table from it at the end:

```python
@plugin.analysis(id="delays", title="Flights per hour")
def per_hour(ctx: vz.Context) -> vz.Result:
    """How many flights begin in each hour."""
    flights = ctx.sql("SELECT start, flight_id FROM scoped_flights").df()
    counts = flights.groupby(flights["start"].dt.floor("h"))["flight_id"].count().reset_index(name="flights")
    return vz.Result(tables=[ctx.table("hours", counts)])


result = vz.run(per_hour, ds)
```

pandas, Altair and matplotlib do not come with visualizAIR, so install what a plugin imports into the environment in
which visualizAIR runs. If something is missing, the message names the package and the command for exactly this
environment.

Let SQL do the large part and give pandas only the small result. A day over Germany has 4 million rows in `points_5s`,
which SQL adds up in a fraction of a second, while as a frame they fill the memory.

Do not use `ctx` from several threads at once, because DuckDB then answers "connection is busy" or mixes the results.
There is also no need for threads, since DuckDB calculates in parallel by itself.

## Attributes of flights: something new to filter by

An analysis answers a question. With `@plugin.flight_attributes` you teach the program something about each flight,
once, and then everybody can use it: the page offers it as a filter, other analyses can ask for it, and it can be saved
as a table. The bundled `airports.runways` works like this, with one row for each landing and each take-off, in which
you find the airport, the runway and the time. Where the runway is not clear, `runway` is null.

The function returns a table with the column `flight_id` and at least one more, and a flight can have no row, one or
several. This one finds holdings, which are tracks that keep turning to the same side:

```python
# holdings/plugin.py
import visualizair as vz

plugin = vz.Plugin(id="holdings", api=1, title="Holdings")


@plugin.flight_attributes(id="holding", title="Holding")
def holding(ctx: vz.Context) -> vz.Table:
    """Stretches in which the track turns by more than 360 degrees to one side, below FL200. Circling is one, too."""
    ctx.progress(0, "Adding up turns")
    return ctx.table(
        "holding",
        """
        WITH steps AS (
            -- From one row to the next, between -180 and 180 degrees.
            SELECT flight_id, timestamp, altitude_ft,
                (track - lag(track) OVER (PARTITION BY flight_id ORDER BY timestamp) + 540) % 360 - 180 AS turn
            FROM points_30s WHERE altitude_ft < 20000 AND on_ground IS NOT TRUE
        ), turns AS (
            -- A new stretch begins with a turn to the other side, or after two minutes straight ahead.
            SELECT *, sign(turn) IS DISTINCT FROM lag(sign(turn)) OVER way
                OR timestamp - lag(timestamp) OVER way > INTERVAL 2 minutes AS new
            FROM steps WHERE abs(turn) > 3 WINDOW way AS (PARTITION BY flight_id ORDER BY timestamp)
        ), stretches AS (
            SELECT *, count(*) FILTER (new) OVER (PARTITION BY flight_id ORDER BY timestamp) AS stretch FROM turns
        )
        SELECT flight_id, CASE WHEN sum(turn) > 0 THEN 'right' ELSE 'left' END AS side,
            abs(sum(turn)) / 360 AS turns, min(timestamp) AS time, avg(altitude_ft) AS altitude_ft
        FROM stretches GROUP BY flight_id, stretch HAVING abs(sum(turn)) > 360""",
    ).describe(
        "Holdings",
        side=vz.Column("Side"),
        turns=vz.Column("Turns", decimals=1),
        time=vz.Column("Begin", event=True),
        altitude_ft=vz.Column("Altitude", unit="ft", decimals=0),
    )
```

`plugin check` tries the function, and the shell prints the table or, with `--out`, saves it:

```sh
visualizair plugin check holdings
visualizair attributes holdings.holding my-data --plugins holdings
visualizair attributes airports.runways my-data --out runways
```

In a notebook, `vz.attributes` returns the table, also for a function that you have just written:
`vz.attributes(holding, ds)`. A name such as `"holdings.holding"` needs a plugin in a folder, either in the
[usual place](#your-first-plugin) or loaded by hand. In `vz.Scope(attributes=...)` you can only use names, because the
filter is kept with the result.

```python
runways = vz.attributes("airports.runways", ds).arrow
vz.plugins.load("holdings")
result = vz.run(longest, ds, scope=vz.Scope(attributes={"holdings.holding": "side = 'right' AND turns > 2"}))
```

In an analysis, `ctx.attributes` makes a view of the table. This analysis counts landings per runway, within the
filters:

```python
@plugin.analysis(id="landings", title="Landings per runway")
def landings_per_runway(ctx: vz.Context) -> vz.Result:
    """How often each runway was used for landing."""
    ctx.attributes("airports.runways", name="runway_use")
    counts = ctx.table(
        "counts",
        """
        SELECT airport, runway, count(*) AS landings
        FROM runway_use JOIN scoped_times ON time >= start AND time < "end"
        WHERE movement = 'landing' AND flight_id IN (SELECT flight_id FROM scoped_flights)
        GROUP BY airport, runway ORDER BY landings DESC""",
    )
    return vz.Result(tables=[counts])


result = vz.run(landings_per_runway, ds)
```

When you write attributes of your own, you should know the following:

- Attributes are always calculated for the whole recording. There are no filters and no parameters, so use `flights` and
  `points_5s`. What a user may want to change belongs in the [settings](#colours-and-settings), which `ctx.settings` has
  here too.
- The result is stored and used again until the recording, the plugin or its settings change. It can have at most 60
  columns beside `flight_id` and 5 million rows, so give one row per event, not per position.
- The page makes a filter for each column: a list for texts with few values, a range for numbers and times. The titles
  come from `describe`, and an empty text counts as no value.
- **If a row is an event, mark its time** with `vz.Column(..., event=True)`, once per table. Then the time filters of
  the page and of `vz.Scope` look at this moment. Whoever asks for landings between 6 and 9 gets the flights that
  landed then, not all that were in the air then and landed at some time. Rows without a time only count if no time
  is limited.
- **A missing row does not mean "no".** A flight without a landing in `airports.runways` may have landed where nobody
  received it. Leave out what is unsure and say how much that is, by returning `vz.Result(tables=[table], notes=[...])`
  with exactly one table.
- Attributes can use others with `ctx.attributes`, but not in a circle.

### Labels and the columns of the points

Two kinds of attributes exist without any plugin. `points.` with the name of a column says what a flight had in it, for
columns of `points` that no other filter has, such as `points.squawk` and `points.callsign`, and further ones that your
files bring. Texts, yes or no, and whole numbers with at most 500 different values give one row per `value` with its
`share` of the flight in percent. Other numbers and times give `lowest`, `highest`, `first` and `last`.

`labels.SET.COLUMN` is a column of a [label set](labels.md), with one row per flight and with `value`, `agreement`,
`people`, `carried` and more. An analysis that reads labels says so with `labels=True`, so that it is calculated again
after somebody has labelled:

```python
vz.labels.set_me("ab")  # your short name, which is kept
rules = vz.labels.create("My flights")
rules.add_column("Flight rules", "choice", ["VFR", "IFR"])
some = ds.sql("SELECT flight_id FROM flights ORDER BY start LIMIT 3").fetchall()
rules.set(ds, [number for (number,) in some], "flight-rules", "vfr", seen=[])


@plugin.analysis(id="heights", title="How high do VFR flights fly?", labels=True)
def heights(ctx: vz.Context) -> vz.Result:
    """Hours per 1,000 ft, for each value of the label."""
    ctx.attributes("labels.my-flights.flight-rules", name="rules")
    hours = ctx.table(
        "hours",
        """
        SELECT value AS rules, floor(altitude_ft / 1000) * 1000 AS altitude_ft, sum(dt_s) / 3600 AS hours
        FROM scoped_points_5s JOIN rules USING (flight_id)
        WHERE value IS NOT NULL GROUP BY ALL ORDER BY ALL""",
    )
    return vz.Result(tables=[hours])


result = vz.run(heights, ds)
often = vz.run(longest, ds, scope=vz.Scope(attributes={"points.callsign": "share > 50"}))
```

`value` is empty where people differ. Look at `agreement` if you want more than the opinion of one person, and at
`carried`, which says that the label was given for a longer or shorter flight. `plugin check` has no labels on its
made-up recording, so it gives your analysis an empty table and says so. Without `labels=True`, `ctx.attributes` stops
with a message that asks for it. `@plugin.flight_attributes` takes `labels=True` as well.

Because of these names, `labels` and `points` cannot be the id of a plugin. If yours has one of them, the message
proposes another, such as `my-labels`.

## Layers on the map

A layer draws a table, which is always the first argument. What you give as `fill` or `color` is a column or a colour.
This example has one layer of each kind:

```python
@plugin.analysis(id="map", title="Everything on the map")
def everything(ctx: vz.Context) -> vz.Result:
    """One layer of each kind."""
    # Hexagons need a column "cell".
    level = vz.hexagons.level_for(10, latitude=50)
    cells = ctx.table(
        "cells",
        """
        SELECT hex_cell(longitude, latitude, $level) AS cell, sum(dt_s) / 60 / hex_area_km2(cell) AS density
        FROM scoped_points_5s GROUP BY cell""",
        level=level,
    ).describe("Density", density=vz.Column("Time flown", unit="min/km²", decimals=2))

    # Points need "longitude" and "latitude". The area of a circle grows with the column in "radius".
    starts = ctx.table(
        "starts",
        """
        SELECT airport, count(*) AS flights, airports.longitude, airports.latitude
        FROM scoped_flights
            JOIN points_30s ON points_30s.flight_id = scoped_flights.flight_id AND timestamp = start
            JOIN airports ON distance_m(points_30s.latitude, points_30s.longitude, airports.latitude, airports.longitude) < 3000
        WHERE airports.kind = 'large' GROUP BY ALL""",
    )

    # Lines need two pairs of columns. These connect the four busiest airports.
    routes = ctx.table(
        "routes",
        """
        WITH busy AS (FROM starts ORDER BY flights DESC, airport LIMIT 4)
        SELECT a.airport || ' to ' || b.airport AS route, a.longitude AS lon1, a.latitude AS lat1,
            b.longitude AS lon2, b.latitude AS lat2
        FROM busy a JOIN busy b ON a.airport < b.airport""",
    )

    # Polygons need a list of [longitude, latitude] in each row.
    boxes = ctx.table(
        "boxes",
        [{"name": "My area", "ring": [[8.0, 49.0], [9.0, 49.0], [9.0, 50.0], [8.0, 50.0], [8.0, 49.0]]}],
    )

    # Flights gives the tracks themselves a colour. It needs "flight_id".
    lengths = ctx.table("lengths", "SELECT flight_id, distance_km FROM scoped_flights")

    return vz.Result(
        layers=[
            vz.layers.Hexagons(cells, fill=vz.layers.Color("density", type="log")),
            vz.layers.Points(starts, radius="flights", fill="orange", label="airport"),
            vz.layers.Lines(routes, start=("lon1", "lat1"), end=("lon2", "lat2"), color="purple", width=3),
            vz.layers.Polygons(boxes, fill="#a04300", line="orange", opacity=0.3),
            vz.layers.Flights(lengths, color="distance_km", visible=False),
        ],
        hide_tracks=True,
    )


result = vz.run(everything, ds)
```

- A colour is a name of the palette (`blue`, `orange`, `green`, `yellow`, `purple`, `grey`), which fits the dark and the
  light page, or a colour of CSS or `"#a04300"`.
- `vz.layers.Color(column, scale=..., type=..., domain=...)` sets the scale of colours. The scale is `"density"`,
  `"altitude"`, `"speed"`, or a colour map such as `"viridis"`, the type is `"linear"` or `"log"`, and the domain has
  the values of the first and the last colour. Without `type` it is that of the scale (`"density"` is `"log"`), but
  linear if there are values below zero. If you ask for `"log"` all the same, such values get the grey of "no value".
- Without `domain`, a few extreme values do not stretch the scale, and the legend then says `≤` or `≥` at its ends.
- A column with texts gets one colour for each of the five most frequent texts, while all others are grey.
- All layers take `title`, `opacity`, `visible` and `tooltip` (a list of columns).
- Compare cells by value per km², because cells of one level get smaller towards the poles, so that plain sums mislead.
- Use `hide_tracks=True` if your layer would lie below the tracks. It hides them while the result is new.

A sum per `hex_cell` gives each row to the one cell in which it lies. Because an aircraft flies up to 1.3 km in 5
seconds, cells of less than about 5 km get gaps and stripes this way. The bundled analysis `density.map` divides each
line exactly, so start from [its code](../packages/visualizair/src/visualizair/bundled/density/plugin.py) if you need
small cells.

## Charts

A chart is a [Vega-Lite](https://vega.github.io/vega-lite/) chart or a picture of matplotlib. A Vega-Lite chart is a
dictionary that takes its data from a table of the result, by name, while the page gives it its colours. Wrong names of
columns and marks are reported at once, except in charts that calculate columns themselves in a way that cannot be
foreseen (`pivot`, `fold`).

```python
@plugin.analysis(id="charts", title="Altitudes")
def charts(ctx: vz.Context) -> vz.Result:
    """Time flown by altitude."""
    bands = ctx.table(
        "bands",
        """
        SELECT floor(altitude_ft / 5000)::INTEGER * 5000 AS altitude, sum(dt_s) / 3600 AS hours
        FROM scoped_points_5s WHERE altitude_ft IS NOT NULL GROUP BY 1 ORDER BY 1""",
    )
    chart = {
        "data": {"name": "bands"},
        "mark": "bar",
        "encoding": {
            "x": {"field": "hours", "type": "quantitative", "title": "Time [h]"},
            "y": {"field": "altitude", "type": "ordinal", "title": "Altitude from [ft]", "sort": "descending"},
        },
    }
    return vz.Result(tables=[bands], charts=[vz.Chart(chart, "Time by altitude")])


result = vz.run(charts, ds)
```

If you know [Altair](https://altair-viz.github.io/), give the chart as it is. It brings its own data, so it is for small
tables:

```python
import altair as alt


@plugin.analysis(id="altair", title="Distances")
def distances(ctx: vz.Context) -> vz.Result:
    """How far the flights go."""
    flights = ctx.sql("SELECT distance_km, typecode FROM scoped_flights").df()
    chart = alt.Chart(flights).mark_bar().encode(alt.X("distance_km:Q", bin=True), y="count()", color="typecode:N")
    return vz.Result(charts=[vz.Chart(chart, "Distances")])


result = vz.run(distances, ds)
```

For everything else there is matplotlib, for which `ctx.style` has the colours of the map:

```python
import matplotlib.pyplot as plt


@plugin.analysis(id="profile", title="Altitude over time")
def profile(ctx: vz.Context) -> vz.Result:
    """Altitude of the first five flights."""
    figure, axes = plt.subplots()
    for (flight,) in ctx.sql("SELECT flight_id FROM scoped_flights ORDER BY start LIMIT 5").fetchall():
        rows = ctx.sql(
            "SELECT timestamp, altitude_ft FROM scoped_points_30s WHERE flight_id = $flight ORDER BY timestamp",
            flight=flight,
        ).fetchnumpy()
        axes.plot(rows["timestamp"], rows["altitude_ft"], color=ctx.style.color("orange"))
    axes.set_ylabel("Altitude [ft]")
    plt.close(figure)
    return vz.Result(charts=[vz.Chart(figure, "Altitude over time")])


result = vz.run(profile, ds)
```

## Parameters

Parameters are a class with a default for each of them. The page makes a form of this class, and `--set` in the shell
and `vz.run` take the same names:

```python
from typing import Literal

from pydantic import BaseModel, Field


class Params(BaseModel):
    below_kt: float = Field(250, title="Ground speed below [kt]", gt=0, le=700)
    aircraft: str = Field("", title="Only this type", description="Such as A320. Empty: all", max_length=4)
    level: Literal["5 s", "30 s"] = Field("5 s", title="Rows every")
    on_ground: bool = Field(False, title="Also on the ground")


@plugin.analysis(id="slow", title="Slow traffic")
def slow_traffic(ctx: vz.Context, p: Params) -> vz.Result:
    """Time flown below a speed."""
    view = {"5 s": "scoped_points_5s", "30 s": "scoped_points_30s"}[p.level]
    hours = ctx.sql(
        f"""
        SELECT coalesce(sum(dt_s) / 3600, 0) FROM {view} JOIN flights USING (flight_id)
        WHERE groundspeed_kt < $below AND $aircraft IN ('', typecode) AND ($on_ground OR on_ground IS NOT TRUE)""",
        below=p.below_kt,
        aircraft=p.aircraft,
        on_ground=p.on_ground,
    ).fetchall()[0][0]
    return vz.Result(facts={"Slow [h]": round(hours, 1)})


result = vz.run(slow_traffic, ds, below_kt=200, aircraft="A320")
```

The type of a parameter decides what the form shows:

| Type | Field in the page |
|---|---|
| `float`, `int` | a number, with the limits `ge`, `gt`, `le`, `lt` |
| `bool` | a box to tick |
| `Literal["a", "b"]` | a choice |
| `str` | a text |
| `datetime.date` | a day, with the calendar of the browser |

If few people need a parameter, add `json_schema_extra={"advanced": True}` to its `Field`. The page then folds it away
under **More options**, together with others of this kind. A text that can be longer than 60 characters, by its
`max_length`, gets the whole width of the form.

Names of tables and columns cannot be SQL parameters, so take them from a fixed list, as `view` above, and never from a
text that somebody typed.

## Long calculations

If a calculation takes long, say how far you are. The page shows it, and the user can cancel at this point. Queries can
be cancelled too, but a loop of your own only at `ctx.progress`:

```python
@plugin.analysis(id="loop", title="A loop")
def loop(ctx: vz.Context) -> vz.Result:
    """Something for each flight."""
    flights = ctx.sql("SELECT flight_id, distance_km FROM scoped_flights").fetchall()
    total = 0.0
    for number, (_, km) in enumerate(flights):
        ctx.progress(number / len(flights), f"Flight {number + 1} of {len(flights)}")
        total += km
    return vz.Result(facts={"Distance [km]": round(total)})


result = vz.run(loop, ds, progress=lambda share, text: print(f"{share:.0%} {text}"))
```

A query for each flight is slow. One query for all flights, with `GROUP BY flight_id` or a window as in
[Filters](#filters), is often a hundred times as fast.

The page keeps results, so the same analysis with the same parameters and filters is there at once, until you change the
plugin or the data.

## Colours and settings

What a user may want to look different belongs in a file `style.toml` beside `plugin.py`:

```toml
# aircraft-types/style.toml
highlight = "orange"
largest_circle = 40
```

The analysis reads these settings with `ctx.settings`:

```python
# aircraft-types/plugin.py
import visualizair as vz

plugin = vz.Plugin(id="aircraft-types", api=1, title="Aircraft types")


@plugin.analysis(id="airports", title="Airports nearby")
def airports_nearby(ctx: vz.Context) -> vz.Result:
    """Large airports where the flights are."""
    found = ctx.table(
        "found",
        """
        SELECT airport, name, longitude, latitude FROM airports
        WHERE kind = 'large'
            AND longitude BETWEEN (SELECT min(west) - 0.5 FROM flights) AND (SELECT max(east) + 0.5 FROM flights)
            AND latitude BETWEEN (SELECT min(south) - 0.5 FROM flights) AND (SELECT max(north) + 0.5 FROM flights)""",
    )
    look = ctx.settings
    layer = vz.layers.Points(found, fill=look["highlight"], radius=look["largest_circle"] / 4, label="airport")
    return vz.Result(layers=[layer])
```

Users change them in their own [style file](../packages/visualizair/src/visualizair/style/README.md), without touching
your plugin:

```toml
# ~/.config/visualizair/style.toml
[plugins.aircraft-types]
highlight = "green"
```

A colour of the palette comes as its name, `"orange"`, so that the layer fits the dark and the light page. For figures
of your own, `ctx.style.color("orange")` gives `"#rrggbb"`, while `ctx.style.cmap("altitude")` and
`ctx.style.norm("altitude")` together give a scale of the map for matplotlib.

## Read other files

Before you write a plugin for your files, try without one. `visualizair inspect FILE` shows what the program understands
of a table (CSV, Parquet, Feather), and often one flag is enough, such as `--column altitude=FL_FT --unit altitude=ft`.

If you get such tables regularly, describe the columns once, in a file in the folder `profiles` of your plugin:

```toml
# my-lab/profiles/radar.toml
title = "Radar tables of my lab"
source_name = "My lab"

[match]                              # used if a table has all these columns
columns = ["T_UTC", "MODE_S", "LAT_DEG", "LON_DEG"]

[columns]
time      = "T_UTC"
icao24    = "MODE_S"
latitude  = "LAT_DEG"
longitude = "LON_DEG"
altitude  = { column = "FL_FT", unit = "ft" }
callsign  = "CS"
```

Only files that are no tables need code, namely a class that looks at the files (`inspect`) and reads them (`read`).
This one reads lines such as `2026-05-01T10:00:00Z|3c6444|48.35|11.78|1200`:

```python
# my-lab/plugin.py
import visualizair as vz
from visualizair.sources import InputColumn, TrackData

plugin = vz.Plugin(id="my-lab", api=1, title="Files of my lab")


@plugin.trajectory_reader
class PipeReader:
    id = "pipes"
    title = "Lines with | between the values"

    def inspect(self, con, inputs, options):
        """Quick, and without writing anything. None means: these files are not for me."""
        files = [file for path in inputs for file in ([path] if path.is_file() else path.rglob("*.pipes"))]
        files = sorted(file for file in files if file.suffix == ".pipes")
        if not files:
            return None
        return vz.Inspection(
            reader=self.id,
            variant="version 1",
            files=files,
            columns=[InputColumn("altitude", "field 5", "m", "stated by the lab")],
            source_name="My lab",
        )

    def read(self, inspection, options, ctx):
        """A table with one row per position, in SI units and UTC."""
        lines = ctx.con.sql(
            "SELECT string_split(line, '|') AS f FROM read_csv($files, columns = {'line': 'VARCHAR'}, delim = '\t')",
            params={"files": [str(file) for file in inspection.files]},
        )
        return TrackData(
            ctx.con.sql("""
                SELECT f[2] AS track_key, f[2] AS icao24, f[1]::TIMESTAMPTZ AS timestamp,
                    f[3]::DOUBLE AS latitude, f[4]::DOUBLE AS longitude, f[5]::FLOAT AS altitude_m
                FROM lines""")
        )
```

Your table needs `track_key` (what tells the aircraft apart), `timestamp`, `latitude` and `longitude`. It can also have
`icao24`, `callsign`, `altitude_m`, `geoaltitude_m`, `groundspeed_ms`, `vertical_rate_ms`, `track`, `on_ground`,
`squawk`, `position_age_s` and `source_flight`. Do not clean and do not split into flights, because the import does this
for all sources in the same way. If you must leave rows out, say how many: `ctx.count("no_position", 12)`.

To test the reader, `check_reader` tells you what is wrong with units, types and lost rows, so an empty list is good. It
warns if the sample cannot show whether the altitudes are in metres, for which it needs vertical speeds too:

```python
from visualizair.testing import check_reader

mistakes = check_reader(PipeReader, "sample.pipes")
```

Then the import uses your reader by itself:

```sh
visualizair import sample.pipes --out from-pipes --plugins my-lab
```

Aeronautical data can come from plugins, too. `@plugin.aero_reader` adds a reader for files with airspaces or
procedures, and `@plugin.aero_source` adds somebody who offers files for download, country by country.
`visualizair aero` and the page use them by themselves. This reader takes files with one area per line, such as
`Study area;1000;5000;9.5 53.2, 10.4 53.2, 10.4 53.9`:

```python
# study-areas/plugin.py
import visualizair as vz
from shapely import Polygon
from visualizair import aero

plugin = vz.Plugin(id="study-areas", api=1, title="Study areas")


@plugin.aero_reader
class AreaReader:
    id = "areas"
    title = "Lines with name, limits and corners"
    Options = aero.NoOptions  # or a class as for parameters, for what somebody has to choose

    def detect(self, probe):
        """Quick. None means: these files are not for me."""
        mine = [document for document in probe.documents if document.name.endswith(".areas")]
        if not mine:
            return None
        return aero.Match(0.9, self.title, documents=mine, fields=aero.SetFields(title="Study areas"))

    def read(self, documents, options):
        """One Airspace, Navaid, Point or Procedure after the other, and an Issue for what cannot be used."""
        for document in documents:
            for number, line in enumerate(document.path.read_text("utf-8").splitlines(), 1):
                try:
                    name, lower, upper, corners = line.split(";")
                    shape = Polygon([tuple(map(float, corner.split())) for corner in corners.split(",")])
                    low, high = (aero.Limit(float(feet), "FT", "MSL") for feet in (lower, upper))
                except ValueError as error:
                    yield aero.Issue("rejected", "unreadable", f"line {number}: {error}", document=document)
                    continue
                volume = aero.Volume(shape, low, high)
                yield aero.Airspace(f"{document.name}-{number}", name, "other", "area", [volume], document)
```

Try it like the others, without installing anything. The last command, `issues`, shows what was left out:

```sh
visualizair aero inspect sample.areas --plugins study-areas
visualizair aero add sample.areas --title Study --effective-from 2026-05-01 --plugins study-areas
visualizair aero issues files/Study/2026-05-01
```

For a route or a procedure, the reader yields an `aero.Procedure`. It consists of parts, such as the way from one
runway, and each `aero.ProcedurePart` of an `aero.Leg` for every step from one point to the next:

```python
from shapely import LineString
from visualizair import aero

leg = aero.Leg(
    LineString([(11.94, 53.38), (12.16, 53.45)]),  # in the direction of flight
    start="WHISKEY",
    end="NOVEMBER",
    upper=aero.Limit(2000, "FT", "MSL"),
    height_rule="at_or_below",
)
part = aero.ProcedurePart([leg])
route = aero.Procedure("north-1", "Route north", "vfr_route", "route", [part], airport="XXMF")
```

The heights and speeds of a leg hold at its end. A leg without a line has `None` in its place, and what the file leaves
out belongs into the field `incomplete` of the procedure, which the card shows. If your reader calculates a piece of the
line itself, such as a turn, write its metres into `calculated_m` of the leg. The heights for drawing are added by the
program, and so are [estimated turns](airspaces.md#turns-that-are-estimated) wherever a leg has `fly_over=False`. With
`True` aircraft have to pass above the point at its end, and with `None`, the default, nobody knows, so in both cases
the corner stays as it is.

A holding pattern is a leg of the type `HM`, `HF` or `HA`, whose line is the inbound track to the point. Put what else you
know into its field `hold`, and the program adds [the racetrack](airspaces.md#holding-patterns):

```python
inbound = LineString([(11.94, 53.38), (12.07, 53.38)])
wait = aero.Leg(inbound, type="HM", end="NOVEMBER", hold=aero.Hold("right", minutes=1, speed_kt=230))
```

Without a line, it needs the `position` of the point and the `course` of the hold in degrees from true north. The minutes
or `length_m` then say how long its straight sides are.

The program checks every record, repairs shapes, turns limits into metres and writes the texts for people. The kinds of
airspaces are in `aero.KINDS`, those of procedures in `aero.PROCEDURE_KINDS`, and all fields are described in
`visualizair/aero/model.py`. There you also find `AeroSource` with `countries()` and `fetch(ctx, country)`, in which
`ctx.get(address)` downloads a file. The page offers only what `countries()` returns, while the command line takes any
country, in case your list is old.

## Download flights from another source

A source brings recordings from a server into visualizAIR, so that people can choose them in the page or with
`visualizair download` instead of collecting files themselves. [Those for adsb.lol and OpenSky](downloads.md) are
written this way. You write a class that says what there is, what it will cost, and how to get the files. The form, the
keys, the check for free space, the import and the note where a recording is from are the work of the program.

This source gets one CSV file per day from the server of a lab, for people who have a key:

```python
# lab-server/plugin.py
import datetime as dt
from urllib.request import Request, urlopen

import visualizair as vz
from pydantic import BaseModel, Field

plugin = vz.Plugin(id="lab-server", api=1, title="Server of my lab")


class Options(BaseModel):
    date: dt.date = Field(dt.date(2026, 5, 1), title="Day (UTC)", description="From 2020 on")


@plugin.trajectory_source
class LabDays:
    id = "lab-days"
    title = "Radar of my lab, whole days"
    note = "One position every five seconds, up to 100 km around the lab."
    licence = vz.Licence("Only for members of the lab", "Radar of my lab", redistributable=False)
    url = "https://radar.example.org"
    hosts = ("radar.example.org",)  # the servers that are asked; the user sees their names
    area = "optional"  # or "required", or "none" if an area makes no sense
    Options = Options
    keys = (vz.Key("LAB_API_KEY", "API key", "Ends in -lab."),)
    keys_url = "https://radar.example.org/account"

    def estimate(self, options, area):
        """Answers at once, without the network. The page asks after every change of the form."""
        if options.date >= dt.datetime.now(dt.UTC).date():
            raise vz.DownloadError("This day is not over yet. Choose an earlier one.", "date")
        return vz.Estimate("About 5 MB.", size=5_000_000, name=f"lab-{options.date}")

    def fetch(self, ctx, options):
        """Puts files into ctx.folder and says which ones."""
        file = ctx.folder / f"{options.date}.csv"
        if not file.exists():  # an earlier try may have brought it
            request = Request(f"{self.url}/days/{file.name}")
            # Unredirected: if the server sends us on to another one, the key does not go along.
            request.add_unredirected_header("Authorization", f"Bearer {ctx.key('LAB_API_KEY')}")
            part = file.with_suffix(".part")
            with urlopen(request, timeout=60) as answer, part.open("wb") as out:
                size = int(answer.headers["Content-Length"])
                while data := answer.read(1 << 20):
                    out.write(data)
                    ctx.progress(out.tell() / size, f"{out.tell() / 1e6:.0f} of {size / 1e6:.0f} MB")
            if part.stat().st_size < size:
                raise vz.DownloadError("The connection to the lab broke. Start the download again.")
            part.replace(file)
        return vz.Download([file], {"units": {"altitude": "ft"}}, ["The radar does not see below 500 ft."])
```

Try it as a user would. The check downloads nothing and only asks for the estimate, `--help` lists your options, and the
third command asks for the key without showing it:

```sh
visualizair plugin check lab-server
visualizair download lab-days --help --plugins lab-server
visualizair keys --plugins lab-server set LAB_API_KEY
visualizair download lab-days --set date=2026-05-01 --out lab-day --plugins lab-server
```

The options follow the rules of [parameters](#parameters), so each of them needs a default. Keep in mind how the parts
work together:

- **`fetch` should continue what is there.** After a break, the same choices find `ctx.folder` as it was. Give a file
  its final name only when it is complete, as above, and the next try does not download it again.
- **What it returns goes into the normal import**: the files, then the options of the import, such as `units`, `profile`
  or `max_gap_s`, and last the notes. Files that visualizAIR does not know need [a profile or a
  reader](#read-other-files) in the same plugin. The area is cut out in any case, but a source that can ask for
  `ctx.area` alone saves time.
- **The notes** are for whatever the user has to know, such as an hour that is missing at the source. They stay with the
  recording and appear when it is opened for the first time.
- **`ctx.progress`** is also the place where a cancel arrives, so call it often.
- **`vz.DownloadError`** stops the download with a sentence for the user. The name of an option as its second argument,
  or `"area"`, puts the sentence beside this field. The program adds that the same download continues with what has
  arrived. If that would be wrong or harmful, for example because the server refuses this request for good, add
  `continues=False`.

A key belongs into `keys` and never into the options, because options are written into the recording. `ctx.key` finds it
in the environment or in the private file, and the only place for it is the request to its owner. The program replaces
keys with `***` in progress, messages and tracebacks, and does the same with a token that you name with
`ctx.hide(token)`, but it cannot catch everything. If the key comes in a file, a function `keys_from_file(self, text)`
that returns a dict with the variables makes `visualizair keys set lab-days --from-file FILE` work.

If people have to sign in in the browser instead, call `ctx.sign_in(address, "The lab asks you to sign in.")`, which
shows them the address and returns at once. Then ask your server again and again whether it has happened, with
`ctx.progress` in between, and end with `ctx.sign_in(None)`. The address has to begin with `https://` and lie at one of
the `hosts`. If people have to apply for access first, write the address for that into `keys_url` and leave `keys` out.
The page then marks the source with *needs access*.

If the source has terms that somebody has to accept, write them into `terms`, and they are asked for before every
download. Read the terms of a source before you write one, because some do not allow their data to be kept.

## Mistakes and what they look like

Mistakes in your code stop only your analysis. The page shows the message, the file and the line, and below it the whole
traceback. Here are some that everybody makes.

**A parameter without a default** is refused, because the page could not run the analysis at once.

```python
class Limits(BaseModel):
    minimum: float


@plugin.analysis(id="limits")
def limits(ctx: vz.Context, p: Limits) -> vz.Result:
    return vz.Result()


vz.run(limits, ds)
```

```text
Limits.minimum needs a default, so that the analysis can run at once
```

For **a name that does not exist**, the message proposes the nearest one.

```python
@plugin.analysis(id="typo")
def typo(ctx: vz.Context) -> vz.Result:
    kinds = ctx.table("kinds", "SELECT typecode, count(*) AS flights FROM scoped_flights GROUP BY 1")
    return vz.Result(charts=[], tables=[kinds.describe(typcode=vz.Column("Type"))])


vz.run(typo, ds)
```

```text
The table "kinds" has no column "typcode"
```

**A column with the name of a table** leads to strange messages. `flights` is a view, and in an expression SQL can take
the whole row for the number, so choose another name:

```python
@plugin.analysis(id="names")
def names(ctx: vz.Context) -> vz.Result:
    busy = ctx.table(
        "busy",
        "SELECT typecode, count(*) AS flights, CASE WHEN flights > 5 THEN 'many' END AS size FROM flights GROUP BY 1",
    )
    return vz.Result(tables=[busy])


vz.run(names, ds)
```

```text
Table "busy": Binder Error
```

**Cells of several sizes in one layer** are not possible, so calculate the level once, not for each row.

```python
@plugin.analysis(id="levels")
def levels(ctx: vz.Context) -> vz.Result:
    cells = ctx.table(
        "cells",
        "SELECT hex_cell(longitude, latitude, 8 + flight_id % 2) AS cell, count(*) AS n FROM scoped_points_30s GROUP BY 1",
    )
    return vz.Result(layers=[vz.layers.Hexagons(cells, fill="n")])


vz.run(levels, ds)
```

```text
the cells in "cell" are of several levels (8 to 9)
```

**A chart of a table that is not in the result** cannot be drawn. Tables of layers are added by themselves, but those of
charts are not.

```python
@plugin.analysis(id="forgotten")
def forgotten(ctx: vz.Context) -> vz.Result:
    hours = ctx.table("hours", "SELECT hour(start) AS hour, count(*) AS n FROM scoped_flights GROUP BY 1")
    chart = {"data": {"name": "hours"}, "mark": "bar", "encoding": {"x": {"field": "hour"}, "y": {"field": "n"}}}
    return vz.Result(charts=[chart])


vz.run(forgotten, ds)
```

```text
A chart uses the table "hours", which the result does not have
```

Worse are the mistakes that come without a message:

| You see | Reason | Do this |
|---|---|---|
| Too much or too little time | rows were counted | `sum(dt_s)` |
| The numbers do not follow the filters | `flights` or `points_5s` was used | `scoped_flights`, `scoped_points_5s` |
| Rates that are too low with a filter for hours | the hours in between were counted, too | add up `scoped_times` |
| Lines or speeds that cannot be | neighbours with a hole between them | check `gap_before` and the time, see [Filters](#filters) |
| Aircraft below the ground | pressure altitude depends on the weather, by up to 300 m | compare with `geoaltitude_m`, and say so in the notes |
| Fewer flights at low altitude | the receivers do not see them | say so in the notes, because no data is not no traffic |
| Many flights that end in the air | they were cut at the edge of the data | look at `end_reason` |
| A formula where a text should be | in Excel, texts of a CSV file that begin with `=`, `+`, `-` or `@` are formulas, and callsigns come from strangers | open the Parquet file, or import the column as text |
| Other flights than yesterday | `flight_id` is only valid in one import | keep `track_key` and `start` |

An editor or `ruff` may call `cruise` in the example above an unused variable (F841), although it is used in the SQL. If
so, put `# noqa: F841` behind the line.

## Your own layers and panels, in JavaScript or TypeScript

You need this part only for a picture that the layers above cannot draw, or for a panel with its own buttons. Both go
into a file `web/index.js` in the folder of the plugin, which needs no build:

```js
// aircraft-types/web/index.js
import { definePlugin } from '@visualizair/sdk';
import { ScatterplotLayer } from '@deck.gl/layers';

function rings({ id, table, options, opacity, beforeId }) {
  return new ScatterplotLayer({
    id,
    beforeId,
    data: table.binary({ getPosition: ['longitude', 'latitude'] }),
    getRadius: options.radius,
    radiusUnits: 'pixels',
    filled: false,
    stroked: true,
    getLineColor: [230, 120, 20],
    getLineWidth: 2,
    lineWidthUnits: 'pixels',
    opacity,
  });
}

function mount(element, host) {
  const text = document.createElement('p');
  element.append(text);
  async function update() {
    try {
      const result = await host.run('aircraft-types.airports');
      const airports = await result.table('found');
      text.textContent = `${airports.numRows} large airports`;
    } catch (error) {
      if (!host.signal.aborted) text.textContent = String(error);
    }
  }
  update();
  return host.data.onChange(update);
}

export default definePlugin({
  api: 1,
  id: 'aircraft-types',
  layers: { rings },
  panels: { summary: { title: 'Airports', mount } },
});
```

In Python, `vz.layers.Custom` names the layer and gives it a table and options:

```python
@plugin.analysis(id="rings", title="Rings")
def rings(ctx: vz.Context) -> vz.Result:
    """Rings around large airports."""
    found = ctx.table("found", "SELECT airport, longitude, latitude FROM airports WHERE kind = 'large'")
    return vz.Result(layers=[vz.layers.Custom("rings", found, title="Rings", radius=14)])


result = vz.run(rings, ds)
```

- Layers are those of [deck.gl](https://deck.gl). The page offers `@visualizair/sdk`, `@deck.gl/core`,
  `@deck.gl/layers`, `@luma.gl/core`, `@luma.gl/engine` and `apache-arrow`, while everything else has to be in your
  folder.
- `table.binary({...})` hands columns to deck.gl without a loop, and `table.numbers('minutes')` gives one column.
- A panel gets an empty element and `host`, and what `mount` returns is called when the panel closes.
- Put texts into the page with `textContent`, never with `innerHTML`, because callsigns come from strangers.

`host` is everything that a plugin may use of the page:

| Part | For |
|---|---|
| `host.run(analysis, params)` | run an analysis with the filters of the page and get its result |
| `host.show(analysis, params)` | show an analysis as if the user had started it |
| `host.data` | the open dataset, details of a flight, and `onChange` |
| `host.state` | time window, filters, selection, camera: read, change, subscribe. A filter by text is `{ match: 'dlh*' }` in the place of `{ in: [...] }` |
| `host.select(ids)`, `host.filterFlights({ ids, label })` | mark flights, or show only these |
| `host.tracks.style({ colors, hidden })` | give the tracks other colours |
| `host.map` | own layers, move the map, take a picture |
| `host.style` | colours, dark or light, and the settings from `style.toml` |
| `host.notify(text)` | a short message |
| `host.signal` | tells you when the panel closes, or the recording does because somebody chose **Airspace only**. Your panel then begins anew with the next recording |

With TypeScript your editor knows all this and finds mistakes early, because the folder then also holds the types with
explanations (`types/plugin/types.ts`). Building needs Node:

```sh
visualizair plugin new my-layer --typescript --in my-plugins
```

Then type `npm --prefix my-plugins/my-layer install` once. After that, `npm --prefix my-plugins/my-layer run watch`
keeps running and writes `web/index.js` whenever you save. On Windows write `npm.cmd` instead of `npm`.

To pass a plugin on, pass on its folder. A Python package can bring one as well, with an entry point:

```toml
# pyproject.toml
[project.entry-points."visualizair.plugins"]
aircraft-types = "my_package.plugin"
```
