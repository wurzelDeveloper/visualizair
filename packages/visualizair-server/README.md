# visualizair-server

Shows datasets of the [engine](../visualizair/README.md) in the browser. It runs on your computer and serves the page,
the tracks, the background map, the style and your saved views.

## Start

```sh
cd packages/visualizair-server
uv venv && uv pip install -e ../visualizair -e .
.venv/bin/visualizair serve my-datasets
```

This prints an address with a token and opens it. Without a path, the current folder is searched. A path can be one
dataset or a folder with several. New imports appear in the page by themselves. The page can also import files: into the
first of these folders that is not a dataset itself.

| Option | Meaning |
|---|---|
| `--port 8765` | without it, the next free port from 8765 on |
| `--no-open` | do not open the browser |
| `--style FILE` | style file; default: `visualizair/style.toml` in your configuration folder (`~/.config` on Linux) |
| `--basemap URL-or-FILE` | a MapLibre style instead of the bundled map |
| `--plugins FOLDER` | a plugin or a folder with several, in addition to your own plugin folder; can be given more than once |
| `--import-from FOLDER` | only files in this folder can be imported from the page; can be given more than once. Default: your home folder and the served folders, without hidden files |
| `--allow-host HOST` | a further host that this map may load tiles and fonts from, such as `*.example.org` |
| `--host 127.0.0.1` | with `0.0.0.0` other computers can connect as well, without encryption |

Nothing is loaded from the internet unless you use `--basemap`. If that map cannot be reached, the page says so and
shows the bundled one.

**Saved views** are JSON files in `visualizair/views` in your data folder (`~/.local/share` on Linux), one folder per
dataset and place. They survive a new import, but not a move of the dataset to another folder.

## Plugins and analyses

The server finds plugins in `visualizair/plugins` in your configuration folder and in the folders of `--plugins`. It
looks for changes once a second, so a saved file is in use at once. [The guide](../../docs/plugins.md) shows how to
write one.

Analyses and imports run in processes of their own: up to two analyses and one import at a time, the others wait. They
have a lower priority, get at most 6 threads and 4 GB for DuckDB, and end with the server. A plugin that crashes,
hangs or prints without end stops only its own process.

Results are kept in `visualizair/results` in your cache folder (`~/.cache` on Linux), up to 2 GB, the longest unused
go first. The same analysis with the same filters is then there at once. The folder can be deleted at any time.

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
  `Authorization: Bearer ...` for your own programs. `VISUALIZAIR_TOKEN` sets a fixed one, for development and containers.
- Only requests to `localhost` or an address in numbers are answered, which stops websites that rename themselves to
  your computer.
- Searching, saving and the event channel need the server's own page as origin, or the token itself.
- Addresses contain names from a fixed list, never paths. Bodies are limited to 1 MB.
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
```

## Develop

```sh
uv pip install pytest ruff httpx
.venv/bin/python -m pytest
.venv/bin/ruff check && .venv/bin/ruff format --check
.venv/bin/python scripts/api_types.py            # after a change of the interface: web/sdk/src/api.gen.ts
.venv/bin/python scripts/api_types.py --check    # is it current, and does it agree with the types of the page?
```

The page is built with `npm run build` in the root of the repository. This also writes `THIRD-PARTY-NOTICES.txt`, the
licences of all programs, fonts and map data in the page; it is part of the wheel and linked in the help. For work on
the page, start the server with a fixed token and run `npm run dev`; [`vite.config.ts`](../../web/app/vite.config.ts)
says how.
