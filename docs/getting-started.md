# Getting started

From nothing to a map with an example day, and then to your own recordings. Every step says what you should see, and what
to do if you do not.

1. [Choose a way](#1-choose-a-way)
2. [With Docker](#2-with-docker) or [with Python](#3-with-python)
3. [Look around](#4-look-around)
4. [Your own OpenSky files](#5-your-own-opensky-files)
5. [A real day from adsb.lol](#6-a-real-day-from-adsblol)
6. [Airspaces](#7-airspaces)
7. [In a notebook](#8-in-a-notebook)
8. [If something goes wrong](#if-something-goes-wrong)

## 1. Choose a way

| | With Docker | With Python |
|---|---|---|
| You install | Docker Desktop (Windows, macOS), or Docker or Podman (Linux) | Python 3.11 to 3.14 and Node 22.12 or newer |
| Good for | looking at recordings, trying it out | notebooks, your own plugins, large archives |
| Room on the disk | about 2 GB | about 1 GB |

You can do both. If you are not sure, take Docker. For the page you need Chrome or Edge 116, Firefox 125, Safari 17.4, or a newer version of them.

**You also need this repository as a folder on your computer.** Clone it with [Git](https://git-scm.com/downloads):

```sh
git clone https://github.com/wurzelDeveloper/visualizair.git
cd visualizair
```

Or [download it as a ZIP file](https://github.com/wurzelDeveloper/visualizair/archive/refs/heads/main.zip) and unpack that. It is not on PyPI or Docker Hub. A package or image of this name that you find there is not this one.

**A terminal** is where you type the commands below. On Windows open *PowerShell*, on macOS and Linux *Terminal*. Go into the
folder of the repository with `cd` and the path of the folder. `ls` then lists `docker`, `docs`, `packages` and more. If it
lists only one folder, go into that one.

## 2. With Docker

You need no Python, and you type the same commands on Windows, macOS and Linux. We have run them on Linux, with Docker and Podman.

### Install Docker

[Docker's page](https://docs.docker.com/get-docker/) has the program for your system. Start Docker Desktop and wait until it says that
the engine is running. Then type:

```sh
docker version
```

**You see** two parts, *Client* and *Server*. If the second one is missing, or the answer is `Cannot connect to the Docker daemon`,
Docker is not running yet.

<details>
<summary>With Podman instead of Docker</summary>

Write `podman` instead of `docker` in every command, and build with one more option:

```sh
podman build --format docker -f docker/Dockerfile -t visualizair .
```

[The page about Docker](docker.md#podman) has the few other differences.
</details>

### Build it

In the folder of the repository. Mind the point at the end:

```sh
docker build -f docker/Dockerfile -t visualizair .
```

This downloads what is needed and takes a few minutes, but only once. **You see** many lines and then your prompt again,
without an error. If it says `docker/Dockerfile` cannot be found, you are in another folder.

### Make the example day

```sh
docker run --rm -v vz-data:/data visualizair testdata example
```

**You see**, after about 15 seconds:

```text
Dataset: /data/example-day
1,742 flights, 579,409 points, 20 MB
Source: Made-up example day, CC0-1.0
```

It is a summer day over northern Germany that a program has invented. Only the airports and runways are real, and nobody keeps the flights apart, so
do not study separation with it. It is now
in `vz-data`, a place that Docker keeps for you. It stays there when you close everything.

### Open the page

```sh
docker run --rm --name visualizair -p 127.0.0.1:8765:8765 -v vz-data:/data visualizair
```

**You see**:

```text
Datasets: example-day
Open http://127.0.0.1:8765/?token=...
Ctrl+C ends the server.
```

Open the whole address in your browser, with everything behind `token=`. In many terminals a click with Ctrl held down is enough, on a Mac with Cmd. Leave the
terminal open as long as you use the page. The address is a new one at every start.

Go on with [Look around](#4-look-around).

## 3. With Python

### Install

[Python](https://www.python.org/downloads/) 3.11 to 3.14 and [Node](https://nodejs.org) 22.12 or newer. Node is only needed to build the page.
Check both:

```sh
python3 --version
node --version
```

On Windows write `py` instead of `python3`, here and below, or `py -3.14` if it finds a newer Python than that. Windows also refuses `npm` and the
environment below until you allow them. This holds for one window, so type it again in every new one:

```powershell
Set-ExecutionPolicy -Scope Process RemoteSigned -Force
```

In the folder of the repository, build the page:

```sh
npm ci --ignore-scripts
npm run build
```

**You see** `built in` and a time at the end. On Debian and Ubuntu, one more package is needed for the next step:

```sh
sudo apt install python3-venv
```

Now make a separate place for the Python packages, and switch it on:

```sh
python3 -m venv "${HOME}/visualizair-env"
. ~/visualizair-env/bin/activate
```

On Windows the second line is `& "$HOME\visualizair-env\Scripts\Activate.ps1"`. Your prompt now begins with `(visualizair-env)`. Install the three
packages:

```sh
pip install ./packages/visualizair ./packages/visualizair-server ./packages/visualizair-testdata
visualizair --version
```

**You see** the version, such as `0.1.0`. If the message is `The page is not built`, the two commands with `npm` did not run through. If it is
`command not found`, the environment is not switched on. You have to do that in every new terminal, with the line that ends with `activate`, on
Windows with the ones that begin with `Set-ExecutionPolicy` and `&`.

### Make the example day

Work in a folder of your own, not in the repository:

```sh
mkdir ~/air-traffic
cd ~/air-traffic
visualizair testdata example
```

**You see**, after about 15 seconds, `1,742 flights, 579,409 points, 20 MB`. The folder `example-day` is a *dataset*: a recording that is
cleaned, split into flights and stored in a way that is fast to read.

### Open the page

```sh
visualizair serve .
```

Your browser opens the page. If it does not, open the address that the terminal shows, with everything behind `token=`.
Ctrl+C in the terminal ends the server.

## 4. Look around

**You see** northern Germany with 1,742 tracks, and in the lower left corner *579k points, every position*.

![The page with the example day](images/page.webp)

Five things to try. [The guide](guide.md) explains all others.

1. **Move and zoom** with the mouse. Click a track to see the flight with its altitude and speed.
2. **Play.** Press the space bar, and the day runs 60 times as fast as it was. Click into the timeline below to jump to another time. The small
   square beside the play button ends it.
3. **Filter.** Open **Runways** on the left. Tick *landing*, then *EDDH*. 146 flights stay: those that landed in Hamburg.
4. **3D.** Click **3D** in the upper right. Hold the right mouse button, or Ctrl, and drag to turn the map.
5. **Analyse.** Remove the filter with the small cross on it. Choose **Analyses**, **Density map**, **Run**.

If the map stays empty, dark or slow, see [below](#if-something-goes-wrong).

## 5. Your own OpenSky files

visualizAIR reads tables of positions straight from the OpenSky database, and those that `traffic` and `pyopensky` save. CSV (also
`.csv.gz`), Parquet and Feather work. Your files are only read, never changed.

### Put them in order

One folder for each area, in one folder for all:

```text
recordings
├── hamburg
│   ├── 2025-07-01.parquet
│   └── 2025-07-02.parquet
└── berlin
    └── ...
```

All files of a folder become **one** dataset. So keep different areas apart, and start with a few days or one month.

If you have no files yet but an account with access to the history of OpenSky, the library
[traffic](https://traffic-viz.github.io) downloads them. It needs its own environment, with an older pandas:

```sh
python3 -m venv "${HOME}/traffic-env"
~/traffic-env/bin/pip install traffic "pandas<3"
```

On Windows the second line is `& "$HOME\traffic-env\Scripts\pip" install traffic "pandas<3"`. Then, in the Python of this environment:

```python
from traffic.data import opensky

day = opensky.history("2025-07-01 06:00", "2025-07-01 12:00", bounds=(9.3, 53.2, 10.7, 54.0))  # west, south, east, north
day.to_parquet("2025-07-01.parquet")
```

### Import them in the page

With Docker, the program sees only the folders that you give it. Stop the server with Ctrl+C and start it with your folder:

```sh
docker run --rm --name visualizair -p 127.0.0.1:8765:8765 -v vz-data:/data -v "${HOME}/recordings:/import:ro" visualizair
```

`${HOME}/recordings` is the folder `recordings` in your home folder, on Windows `C:\Users\your-name\recordings`. The folder has to exist. In the page it is
called `/import`. On Fedora and RHEL also write `--security-opt label=disable` before `-v`. `:ro` means that nothing can be changed there.

With Python, nothing needs to be prepared.

Then, in the page:

1. Click the name of the dataset at the top, and **Import files…**
2. Open the folder of one area, and click **Use whole folder**.
3. **You see** what was found: which column is what, in which unit, and why. Answer if something is asked.
4. Give it a name and click **Import**.

![The import says for each column what it was taken for, and why the unit is right](images/import.webp)

The new dataset opens when it is ready. You can close the window meanwhile; the import goes on.

### Or import them in a terminal

This suits many files. First look, which writes nothing. Then import:

```sh
visualizair inspect ~/recordings/hamburg
visualizair import ~/recordings/hamburg --out hamburg
```

The same with Docker:

```sh
docker run --rm -v vz-data:/data -v "${HOME}/recordings:/import:ro" visualizair inspect /import/hamburg
docker run --rm -v vz-data:/data -v "${HOME}/recordings:/import:ro" visualizair import /import/hamburg --out hamburg
```

**You see** the number of flights, how they begin and end, and what was left out. A page that is open shows the new
dataset at once, in the menu with the names.

### What to know with a lot of data

- **Time and room.** A year around Hamburg, 93 million rows in 366 Parquet files, took 4 minutes on a fast computer and became 1.7 GB. While it runs, the disk
  needs three to six times as much as the result.
- **A whole year at once is slow on the map**, about 20 pictures per second for the year around Hamburg. Choose a month on the timeline, or some
  weekdays in the filter **Weekday and time**, and it gets faster. Or look at **Analyses**, **Density map** first: it shows the whole year in one picture.
- **On Windows and macOS** Docker reads folders of your computer slowly. For large archives take the way with Python.
- **Nothing can be added to a dataset.** For more days, import the folder again with `--overwrite`.
- **Feet or metres?** Both occur in files with the same column names. The import measures it, and asks if it is not clear.
- **Tracks end at the edge of your data.** If you downloaded 25 miles around an airport, a track that ends there is no landing. The import finds
  such edges for each folder. That is the other reason to keep areas apart.
- **OpenSky does not allow you to pass its data on.** Exports say so in their first line. Name OpenSky in your work: the
  [terms](https://opensky-network.org/about/terms-of-use) say how.

If a table is not recognised, [describe it in a small text file](../packages/visualizair/README.md#write-a-profile-for-your-own-tables). All options of the import are in the
[README of the engine](../packages/visualizair/README.md#options-that-matter).

## 6. A real day from adsb.lol

[adsb.lol](https://www.adsb.lol) publishes each day of the world. This command finds one, downloads it and cuts out an area (west, south, east, north):

```sh
visualizair testdata adsblol 2023-07-23 --area 5.5,47,15.5,55.5 --out germany
```

With Docker:

```sh
docker run --rm -v vz-data:/data visualizair testdata adsblol 2023-07-23 --area 5.5,47,15.5,55.5 --out germany
```

**You see** the size first, here 1.2 GB. Newer days have up to 5 GB. Then it downloads, and the import takes about a minute. At the end:
`12,755 flights, 1,903,922 points, 92 MB`. If the download breaks, or you stop it, the same command goes on where it stopped.

![A real day over Germany](images/germany.webp)

*Contains information from the [adsb.lol](https://github.com/adsblol) globe_history database, available under the
[Open Database License](https://opendatacommons.org/licenses/odbl/1-0/) (ODbL) 1.0.*

## 7. Airspaces

Airports and runways are there already: tab **Airspace**, *On the map*. For control zones, restricted areas and more:

1. Tab **Airspace**. Tick your country and click **Download**. The data comes from [openAIP](https://www.openaip.net) and is for non-commercial use.
2. Right-click the map to see which airspaces are there, one above the other.
3. Click one, and then **Only flights through it**.

In a terminal: `visualizair aero fetch DE`. [The page about airspaces](airspaces.md) says how to add official files or your own areas, and what
their heights mean.

## 8. In a notebook

This needs [the way with Python](#3-with-python). In the same environment, and in the folder with your datasets:

```sh
pip install jupyterlab pandas
jupyter lab
```

```python
import visualizair as vz

ds = vz.open("example-day")

ds.sql("""
    SELECT typecode, count(*) AS flights, avg(duration_s) / 60 AS minutes
    FROM flights GROUP BY typecode ORDER BY flights DESC LIMIT 10
""").df()
```

**You see** a table with ten types of aircraft, *A20N* with 231 flights at the top. The analyses of the page are there, too, with the same filters:

```python
morning = vz.Scope(start="2026-06-26T06:00", end="2026-06-26T09:00")
vz.run("airports.movements", ds, scope=morning)
```

The [README of the engine](../packages/visualizair/README.md#ask-questions) goes on from here. It also names six things to know before you count something.
[The guide for plugins](plugins.md) shows how your own analysis gets into the page.

**Your datasets are in Docker?** While the page runs, copy one out, and open the copy:

```sh
docker cp visualizair:/data/example-day example-day
```

## If something goes wrong

| What you see | What to do |
|---|---|
| `Cannot connect to the Docker daemon` | Start Docker Desktop and wait a moment |
| `port is already allocated`, `address already in use` | Another program, or an older visualizAIR, uses port 8765. End it, or take [another port](docker.md#another-port) |
| `The container name "/visualizair" is already in use` | It runs already, maybe in another terminal. `docker stop visualizair` ends it |
| *This page needs its key* | The address is from an earlier start, or without the part behind `token=`. Take the one that the terminal shows now. If the terminal is gone: `docker logs visualizair` |
| `The virtual environment was not created successfully` | `sudo apt install python3-venv`, and then the same command again |
| `running scripts is disabled on this system` (Windows) | Type `Set-ExecutionPolicy -Scope Process RemoteSigned -Force`, and then the same command again. It is needed in every new window |
| The browser cannot reach the page | The server has ended, or you opened another address. Use `http`, not `https` |
| *No recording here yet* | The dataset is somewhere else. With Docker, `-v vz-data:/data` has to be in both commands. With Python, start `visualizair serve` in the folder that contains `example-day` |
| `/import` is empty, or cannot be read | The folder behind `-v` does not exist, or has another name. On Fedora and RHEL add `--security-opt label=disable`, see [SELinux](docker.md#selinux) |
| The map is dark or very slow, the rest works | The browser draws without the graphics card. Look for *hardware acceleration* in its settings and switch it on. Try Chrome or Edge |
| The import ends without a message, or `Killed` | Not enough memory. Give Docker Desktop more in its settings, or add `--memory-limit 1GB` to the import |
| `No reader recognises` | The files are no tables of positions, or have other column names. [Write a profile](../packages/visualizair/README.md#write-a-profile-for-your-own-tables) |

### Next time, a new version, and away with it

- **Next time** you only need the command that opens the page.
- **After a change of the repository**, build again. With Python: `npm ci --ignore-scripts`, `npm run build` and `pip install` as above. Your datasets stay.
- **Remove everything** with Docker: `docker volume rm vz-data` deletes all datasets, views and airspaces in it, `docker image rm visualizair` the program. The build
  has left more than a gigabyte behind: `docker builder prune --all` deletes that, for all your projects. With Podman it is `podman image prune` and then
  `podman image rm` with the names of *node*, *python* and *uv* that `podman images` lists.
- **Remove everything** with Python: delete the folder of the repository, `visualizair-env`, your datasets, and the folders `visualizair` in `~/.local/share`,
  `~/.cache` and `~/.config`, on Windows in `%LOCALAPPDATA%` and `%APPDATA%`.
