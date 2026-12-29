# visualizair-server

Shows datasets of the [engine](../visualizair/README.md) in the browser. It runs on your computer and serves the page,
the tracks, the background map, the style and your saved views.

[Getting started](../../docs/getting-started.md) shows how to install and use it, [the guide](../../docs/guide.md) what the page can
do, and [Docker](../../docs/docker.md) how it runs in a container. This is the reference.

## Start

```sh
visualizair serve my-datasets
```

This prints an address with a token and opens it. Without a path, the current folder is searched. A path can be one
dataset or a folder with several. New imports appear in the page by themselves. The page can also import files: into the
first of these folders that is not a dataset itself.

| Option | Meaning |
|---|---|
| `--port 8765` | without it, the next free port from 8765 on |
| `--no-open` | do not open the browser |
| `--style FILE` | style file; default: `visualizair/style.toml` in your configuration folder (`~/.config`, on Windows `%APPDATA%`) |
| `--basemap URL-or-FILE` | a MapLibre style instead of the bundled map |
| `--plugins FOLDER` | a plugin or a folder with several, in addition to your own plugin folder; can be given more than once |
| `--import-from FOLDER` | only files in this folder can be imported from the page; can be given more than once. Default: your home folder and the served folders, without hidden files |
| `--offline` | never download aeronautical data, whatever the page asks for. Files can still be added |
| `--allow-host HOST` | a further host that this map may load tiles and fonts from, such as `*.example.org` |
| `--host 127.0.0.1` | with `0.0.0.0` other computers can connect as well, without encryption |

Nothing is loaded from the internet unless you use `--basemap` or ask for a download of aeronautical data. If that map
cannot be reached, the page says so and shows the bundled one.

**Saved views** are JSON files in `visualizair/views` in your data folder (`~/.local/share`, on Windows `%LOCALAPPDATA%`), one
folder per dataset and place. They survive a new import, but not a move of the dataset to another folder.

## Plugins and analyses

The server finds plugins in `visualizair/plugins` in your configuration folder and in the folders of `--plugins`. It
looks for changes once a second, so a saved file is in use at once. [The guide](../../docs/plugins.md) shows how to
write one.

Analyses, attributes of flights and imports run in processes of their own: up to two calculations and one import or
download at a time, the others wait. They have a lower priority, get at most 6 threads and 4 GB for DuckDB, less on small computers and in containers with a limit,
and end with the server. A plugin that crashes, hangs or prints without end stops only its own process.

Attributes of flights, such as the runways that were used, are calculated once for the whole recording. The page gets
the complete table and filters by itself.

Results are kept in `~/.cache/visualizair/results`, on Windows in `%LOCALAPPDATA%\visualizair\cache\results`, up to 2 GB,
the longest unused go first. The same analysis with the same filters is then there at once. The folder can be deleted at any time.

## Exports

**Export** in the page writes what the filters leave as one zip file. What is in it says the
[README of the engine](../visualizair/README.md#export-flights-and-positions). One export runs at a time, with two threads, so that the
map stays smooth. A day with 6 million positions takes 4 seconds as Parquet (162 MB) and 18 as CSV (162 MB, 850 MB
unpacked, and both need room for a moment).

Finished files wait for their download in `~/.cache/visualizair/exports`, on Windows in
`%LOCALAPPDATA%\visualizair\cache\exports`, readable by you only: at most 10 GB, at most 24 hours, and not longer than the
server runs.

## Aeronautical data

Airspaces, navaids and reporting points come from a download or from your own files. The page asks for both; in a shell
`visualizair aero` does the same, and open pages notice it. [What the data can tell](../../docs/airspaces.md) is described for
users.

- **Downloads** run only when somebody asks for one. The page names a source and countries; the addresses are written in
  the program, or in a plugin with an `aero_source`. If one country fails, the others are still loaded, and the message
  names it.
- **Files** can be chosen in the same folders as recordings. This also works if the server shows only single datasets.
- **Sets** are kept in `visualizair/aero` in your data folder, one per source, country and
  date. An update adds a new one; the old one stays until you remove it. All servers and notebooks share them. One that is
  damaged is listed with the reason under `damaged` in `GET /api/aero`, and can only be removed.

## The bundled map

[Natural Earth](https://www.naturalearthdata.com) at 1:10 million, worldwide, 6.5 MB: land, lakes, rivers, built-up
areas, main roads, borders, regions and 7,342 places. It gives good orientation up to about zoom 9 and is still useful
at zoom 10, where the area around one airport fills the screen. Beyond that it is only a hint: lines can be off by half
a kilometre and there are no streets, runways or coast details. For closer work use `--basemap`.

Rebuild it with `python scripts/build_basemap.py FOLDER-FOR-DOWNLOADS`. Licences are in
[`basemap/LICENCES.md`](src/visualizair_server/basemap/LICENCES.md).

## Safety

Any website open in the same browser can send requests to this server. Therefore:

- Data needs the token. It is new at every start, moves into a cookie that scripts cannot read, and also works as
  `Authorization: Bearer ...` for your own programs. `VISUALIZAIR_TOKEN` sets a fixed one with at least 16 characters.
- Only requests to `localhost` or an address in numbers are answered, which stops websites that rename themselves to
  your computer.
- Searching, saving and the event channel need the server's own page as origin, or the token itself.
- Addresses contain names from a fixed list, never paths. Bodies are limited to 1 MB.
- Another website can start no download, import or removal. Even the page cannot say from which address something is
  downloaded.
- The page may load programs, styles and data only from this server.
- Files for an import can only be chosen in the folders named above, and never through a link that leads out of them.
- Plugins have your rights and run without a sandbox. Install only those you trust.

On a computer with several users, others can see the address with the token in the list of processes for the moment in
which the browser starts. Use `--no-open` there.

## Interface

`GET /api/openapi.json` describes everything. Bulk data is Arrow in the stream format, one record batch, prepared by
[`visualizair.render`](../visualizair/src/visualizair/render.py), which notebooks can use as well.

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

A download, an import, an export or a calculation answers with a job. `POST /api/datasets/{id}/exports` starts an export, the `result`
of its job is a number, and `GET /api/exports/{number}.zip` is the file. `GET /api/jobs/{id}` says how far it is and `DELETE` cancels
it; `/api/events` sends every change.

## Develop

In this folder:

```sh
uv sync
uv run pytest
uv run ruff check
uv run ruff format --check
uv run python scripts/api_types.py --check
```

The last line says whether `web/sdk/src/api.gen.ts` is current and agrees with the types of the page. After a change of the interface, run it
without `--check`: it writes this file.

The page is built with `npm ci --ignore-scripts` and `npm run build` in the root of the repository. Without it, the server says that the
page is not built, and a package cannot be made. This also writes `THIRD-PARTY-NOTICES.txt`, the
licences of all programs, fonts and map data in the page; it is part of the wheel and linked in the help. For work on
the page, start the server with a fixed token and run `npm run dev`; [`vite.config.ts`](../../web/app/vite.config.ts)
says how.
