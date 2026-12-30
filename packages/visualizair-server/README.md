# visualizair-server

This package shows datasets of the [engine](../visualizair/README.md) in the browser. It runs on your computer and
serves the page, the tracks, the background map, the style and your saved views.

[Getting started](../../docs/getting-started.md) shows how to install and use it, [the guide](../../docs/guide.md)
what the page can do, and [Docker](../../docs/docker.md) how it runs in a container. The page you are reading is the
reference.

## Start

```sh
visualizair serve my-datasets
```

This prints an address with a token and opens it. A path can be one dataset or a folder with several. Without a path,
the server looks for recordings in the current folder. If there is none, it shows the folders from which a recording was
opened last, and the terminal says so. `visualizair serve .` always means the current folder. New imports appear in the
page by themselves. The page can also import files, which then go into the first folder named here that is not a dataset
itself.

| Option | Meaning |
|---|---|
| `--port 8765` | without it, the next free port from 8765 on |
| `--no-open` | do not open the browser |
| `--style FILE` | style file; default: `visualizair/style.toml` in your configuration folder (`~/.config`, on Windows `%APPDATA%`) |
| `--basemap URL-or-FILE` | a MapLibre style instead of the bundled map |
| `--plugins FOLDER` | a plugin or a folder with several, in addition to your own plugin folder; can be given more than once |
| `--labels-from FOLDER` | a label set or a folder with several, in addition to those in your data folder; can be given more than once. New sets go into the first one that is no set itself |
| `--import-from FOLDER` | only files in this folder can be imported from the page; can be given more than once. Default: your home folder and the served folders, without hidden files |
| `--offline` | never download flights or airspaces, whatever the page asks for. Files can still be added |
| `--fresh` | begin without the recording, filters and map position of last time, and without a path in the current folder |
| `--allow-host HOST` | a further host that this map may load tiles and fonts from, such as `*.example.org` |
| `--host 127.0.0.1` | with `0.0.0.0` other computers can connect as well, without encryption |

Nothing is loaded from the internet unless you use `--basemap` or ask for a download of flights or airspaces. If the map
that you name with `--basemap` cannot be reached, the page says so and shows the bundled one.

**Saved views** are JSON files in `visualizair/views` in your data folder (`~/.local/share`, on Windows
`%LOCALAPPDATA%`), with one folder per dataset and place. They survive a new import, but not a move of the dataset to
another folder.

An older version of the server opens a view without the filters that it does not know, which are those by labels and by
a searched text.

**What was open last** is in `visualizair/last` in the same data folder: `start.json` with the place, the served folders
and the settings that all recordings share, and one file for each recording and for the airspaces alone. Nothing is
locked, so with two pages or two servers the last one to write wins. A file that is damaged or comes from another
version counts as none. `--fresh` deletes nothing. It only ignores what was kept before, until somebody changes
something in the page, which then takes its place. A folder of last time that is gone, such as a disk that is not
plugged in, stays in the list until you name folders yourself. You can delete `last` at any time.

If the airspaces alone were open last, but the server now shows recordings from a folder that it has not shown before,
the page opens a recording, because that is what you have asked for. On Linux and macOS, only your own user account can
read saved views and what was open last.

## Plugins and analyses

The server finds plugins in `visualizair/plugins` in your configuration folder and in the folders of `--plugins`. It
looks for changes once a second, so a saved file is in use at once. [The guide](../../docs/plugins.md) shows how to
write one.

Analyses, attributes of flights and imports run in processes of their own. Up to two calculations and one import or
download run at a time, while the others wait. These processes have a lower priority and end with the server. They get
at most 6 threads and 4 GB for DuckDB, and less on small computers and in containers with a limit. A plugin that
crashes, hangs or prints without end stops only its own process.

Attributes of flights, such as the runways that were used, are calculated once for the whole recording, and the page
gets the complete table and filters by itself.

Results are kept in `~/.cache/visualizair/results`, on Windows in `%LOCALAPPDATA%\visualizair\cache\results`, so that
the same analysis with the same filters is there at once the next time. They take up to 2 GB, and beyond that the
longest unused go first. You can delete the folder at any time.

## Labels

Label sets are folders in `visualizair/labels` in your data folder, in the folders of `--labels-from` and in those of
the variable `VISUALIZAIR_LABELS`. [Label flights](../../docs/labels.md) is the guide, and [the
architecture](../../docs/architecture.md#labels) explains the files. A label is answered only after it is on the disk.
Every two seconds the server looks for changes from outside, such as those that a merge or a shared drive brings, and
tells the open pages. A set that cannot be read is listed with the reason, and all others go on.

The short name comes from the page and is not checked. If you open the server to others, everybody with the token can
add labels under any name.

## Recordings from sources

Plugins can offer sources from which the page downloads recordings, such as those of the package
`visualizair-downloads`. The server itself knows no source. A download is one job with two halves: first the files,
then a normal import. Downloads take turns with each other, but not with the imports of files, so one that waits for the
network holds up nobody. If a download fails or is cancelled, its files stay for seven days in a hidden folder beside
the recordings, and the same download continues with them. What the source printed when it was cancelled is the `text` of
the job, for example that a query still runs there. A cancel comes too late once the finished recording takes its place,
and then the job ends as `done`. A download needs a folder for new recordings, but not `--import-from`.

Some sources need a key of yours. The page can save one if the server runs directly on your computer and no other
computer can reach it. Otherwise the page shows the command to type, `visualizair keys set VARIABLE`, which in a
container begins with `docker exec -it`. The page only learns whether a key is set and where it comes from. The process
that downloads finds the key by itself, ends after the download, and replaces the key with `***` in everything it says.
This is a safety net against careless plugins, not a protection from malicious ones, because plugins run with your
rights.

If a source asks you to sign in in the browser, the job has the address in `signIn` until that is done. It is for you
alone, so it is neither printed nor stored. The sign-in holds for one download.

## Exports

**Export** in the page writes what the filters leave as one zip file, and the
[README of the engine](../visualizair/README.md#export-flights-and-positions) says what is in it. One export runs at a
time, with two threads, so that the map stays smooth. A day with 6 million positions takes 4 seconds as Parquet (160
MB) and 18 as CSV (162 MB, 850 MB unpacked, and both need room for a moment).

Finished files wait for their download in `~/.cache/visualizair/exports`, on Windows in
`%LOCALAPPDATA%\visualizair\cache\exports`, where only you can read them. They take at most 10 GB and stay for at most
24 hours, but not longer than the server runs.

## Aeronautical data

Airspaces, navaids, reporting points and procedures come from a download or from your own files. The page asks for both,
and in a shell `visualizair aero` does the same, which open pages notice. Users find an explanation in
[What the data can tell](../../docs/airspaces.md).

- **Downloads** run only when somebody asks for one. The page names a source and countries, while the addresses are
  written in the program, or in a plugin with an `aero_source`. If one country fails, the others are still loaded, and
  the message names the one that failed.
- **Files** can be chosen in the same folders as recordings, even if the server shows only single datasets. With
  `replace` in `POST /api/aero/import`, they take the place of a set of own files, which is removed only after the new
  one is stored.
- **Sets** are kept in `visualizair/aero` in your data folder, one per source, country and date, and all servers and
  notebooks share them. An update adds a new set, and the old one stays until you remove it. A damaged set is listed
  with the reason under `damaged` in `GET /api/aero`, and can only be removed.

## The bundled map

The map is [Natural Earth](https://www.naturalearthdata.com) at 1:10 million. It covers the whole world in 6.5 MB,
with land, lakes, rivers, built-up areas, main roads, borders, regions and 7,342 places. It gives good orientation up
to about zoom 9 and is still useful at zoom 10, where the area around one airport fills the screen. Beyond that it is
only a hint, because lines can be off by half a kilometre and there are no streets, runways or coast details. For
closer work use `--basemap`.

You can rebuild the map with `python scripts/build_basemap.py FOLDER-FOR-DOWNLOADS`. The licences are in
[`basemap/LICENCES.md`](src/visualizair_server/basemap/LICENCES.md).

## Safety

Any website open in the same browser can send requests to this server. The server therefore keeps to these rules:

- Data needs the token. It is new at every start, moves into a cookie that scripts cannot read, and also works as
  `Authorization: Bearer ...` for your own programs. `VISUALIZAIR_TOKEN` sets a fixed one with at least 16 characters.
- Only requests to `localhost` or an address in numbers are answered, which stops websites that rename themselves to
  your computer.
- Searching, saving and the event channel need the server's own page as origin, or the token itself.
- Addresses contain names from a fixed list, never paths, and bodies are limited to 1 MB.
- Another website can start no download, import or removal, and even the page cannot say from which address something
  is downloaded.
- The page may load programs and styles only from this server, and data also from the hosts that you name with
  `--basemap` or `--allow-host`.
- Files for an import can only be chosen in the folders named above, and never through a link that leads out of them.

Plugins have your rights and run without a sandbox, so install only those you trust.

On a computer with several users, others can see the address with the token in the list of processes for the moment in
which the browser starts, so use `--no-open` there.

## Interface

`GET /api/openapi.json` describes everything. Bulk data is Arrow in the stream format, as one record batch. It is
prepared by [`visualizair.render`](../visualizair/src/visualizair/render.py), which notebooks can use as well.

```python
import httpx, pyarrow as pa

api = httpx.Client(base_url="http://127.0.0.1:8765/api", headers={"Authorization": f"Bearer {token}"})
flights = pa.ipc.open_stream(api.get("/datasets/germany/flights.arrow").content).read_all()

# Flights through an airspace, in area and height, on weekday mornings
newest = api.get("/aero").json()["sets"][0]["id"]
mornings = {"days": [0, 1, 2, 3, 4], "from": 6 * 3600, "to": 9 * 3600, "zone": "Europe/Berlin"}
search = {"airspace": {"set": newest, "uid": "..."}, "recurring": mornings}
api.post("/datasets/germany/flights/search", json=search).json()["flights"]
```

A label is given with the `version` of the recording, the `setId` of the label set and the short name of the person. If
the recording or the set was replaced in the meantime, the answer is 409 and nothing is written. This gives a label to
the first of the flights above, in a set `flight-rules` with a column `rules`:

```python
detail = api.get("/datasets/germany").json()
rules = next(entry for entry in api.get("/labels").json()["sets"] if entry["name"] == "flight-rules")
first = int(flights["flight_id"][0].as_py())
label = {"version": detail["version"], "setId": rules["id"], "flights": [first]}
label |= {"column": "rules", "value": "vfr", "by": "ab", "seen": []}
api.post("/datasets/germany/labels/flight-rules", json=label).raise_for_status()
```

A download, an import, an export or a calculation answers with a job. `GET /api/jobs/{id}` says how far it is,
`DELETE` cancels it, and `/api/events` sends every change. A download is started with
`POST /api/sources/{id}/download` and an export with `POST /api/datasets/{id}/exports`. The `result` of the job of an
export is a number, with which you get the file from `GET /api/exports/{number}.zip`.

## Develop

In this folder:

```sh
uv sync
uv run pytest
uv run ruff check
uv run ruff format --check
uv run python scripts/api_types.py --check
```

The last line says whether `web/sdk/src/api.gen.ts` is current and agrees with the types of the page. After a change
of the interface, run it without `--check`, and it writes this file.

The page is built with `npm ci --ignore-scripts` and `npm run build` in the root of the repository. Without this step,
the server says that the page is not built, and a package cannot be made. The build also writes
`THIRD-PARTY-NOTICES.txt` with the licences of all programs, fonts and map data in the page, which is part of the
wheel and linked in the help. For work on the page, start the server with a fixed token and run `npm run dev`, as
[`vite.config.ts`](../../web/app/vite.config.ts) describes.
