# Contributing

Thank you for your interest. This page says how to set up the repository, what the tests need and which rules hold,
while [the architecture](docs/architecture.md) explains how the parts work together and why.

If you want an analysis, a filter, a layer or a file format of your own, nothing has to change here, because you can
[write a plugin](docs/plugins.md).

## Set up

You need [uv](https://docs.astral.sh/uv/), [Node](https://nodejs.org) 22.12 or newer, and Git. If you do not have Python
3.11 to 3.14, uv gets it for you. The commands are the same on Linux, macOS and Windows, but if PowerShell refuses to
run `npm` or `npx`, write `npm.cmd` and `npx.cmd` instead.

```sh
npm ci --ignore-scripts
npm run build
uv sync --project packages/visualizair
uv sync --project packages/visualizair-server
uv sync --project packages/visualizair-testdata
uv sync --project packages/visualizair-downloads
```

Every Python package has an environment of its own in its folder, and the packages are installed so that your changes
count at once. These commands show the example day with them:

```sh
uv run --project packages/visualizair-testdata visualizair testdata example --out ~/air-traffic/example-day
uv run --project packages/visualizair-server visualizair serve ~/air-traffic
```

If you want to work on the page without building it each time, [`web/README.md`](web/README.md) says how.

## Where things are

| Folder | What |
|---|---|
| [`packages/visualizair`](packages/visualizair/README.md) | the engine: import, queries, plugins, export, command line |
| [`packages/visualizair-server`](packages/visualizair-server/README.md) | the server, with the built page |
| [`packages/visualizair-testdata`](packages/visualizair-testdata/README.md) | the example day |
| [`packages/visualizair-downloads`](packages/visualizair-downloads/README.md) | sources from which recordings can be downloaded, as a plugin |
| [`web`](web/README.md) | the page: track layer, SDK, user interface |
| `docker`, `scripts`, `.github` | the image, the packages, the checks on GitHub |
| `spike` | the measurements that led to deck.gl, not part of the program |

## Test

| Command | Where | What |
|---|---|---|
| `uv run pytest` | in each of the four packages | everything in Python; the engine takes some minutes |
| `uv run ruff check`, `uv run ruff format --check` | the same | style |
| `npm test` | root | logic of the page |
| `npm run typecheck`, `npm run format:check` | root | types and format |
| `npm run test:e2e` | root | the page, used like a person. Run `npx playwright install chromium` once before. [Other browsers](web/README.md#test) |
| `npm run test:gpu` | root | pixels of the layers; needs a graphics card |
| `uv run --no-project scripts/check_versions.py` | root | one version everywhere |
| `uv run --project packages/visualizair pytest scripts/tests` | root | the checks of packages and licences |
| `docker/smoke.sh visualizair` | root | a finished image, used like a person; needs a Unix shell, on Windows WSL |

GitHub runs them for every pull request, except the tests with a graphics card. The Python tests run on Linux, Windows
and macOS, and the page is tested in Chromium on Linux and Windows, in Firefox on Linux, and on macOS in WebKit, the
engine of Safari. GitHub sometimes has no computer with macOS free and then cancels the job, which you can start again.

Fast 2D comes before everything else, so if you change how the map draws, measure it before and after with
[`web/bench/page.mjs`](web/README.md#measure).

## Rules

- **No recordings and no aeronautical files belong in the repository**, not even small ones, because most may not be
  passed on and they name aircraft. Tests make their own data, and for pictures you use the example day.
- **Tests do not use the internet**, and every test fails if what it tests breaks.
- **The core knows no source of traffic and has no address of one.** Sources are plugins in packages of their own, such as
  `visualizair-downloads`, and nothing is downloaded unless the user starts it. A test checks that none is bundled.
- **Readers only read.** Cleaning and splitting happen in the engine, the same way for every source.
- **The bundled analyses use only the public interface of plugins**, which a test checks. If they need more, plugins do
  as well.
- **Nothing is left out in silence**: what an import, an analysis or an export drops is counted and named.
- **Texts for users** are short and plain, and say what to do.
- **Documentation belongs to the change.** A test runs the examples in [`docs/plugins.md`](docs/plugins.md).
- **Think twice about new dependencies**, and if your change needs one, say why in the pull request.

With your contribution you agree that it is under the licence of the project, [Apache-2.0](LICENSE).

## Make a release

1. Set the version in `__version__` of the four `__init__.py`, and in `web/tracks`, `web/sdk`, `web/app` and
   `package-lock.json`. If you have missed one, `uv run --no-project scripts/check_versions.py` says which.
2. Say in [`CHANGELOG.md`](CHANGELOG.md) what is new.
3. Run `uv run --no-project scripts/build_wheels.py`, which builds the page and all packages into `dist` and checks what
   is in them. So that no recording gets out, it refuses files that it does not know, and a new data file that belongs
   in a package therefore has to be named in `scripts/check_wheels.py`.
4. A tag such as `v0.1.0` starts all tests on GitHub and makes a *draft* of a release with the packages, which you
   publish there by hand. Nothing goes to PyPI or to a registry for images by itself.
