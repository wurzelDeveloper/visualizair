# visualizAIR in Docker

What you need beyond [Getting started](getting-started.md#2-with-docker): folders, ports, safety, plugins, Compose and Podman. All commands are one line, so
that they work in PowerShell, too. We have run them on Linux with Podman, and GitHub builds and starts the image with Docker after every change, on x86 and arm64. Docker Desktop, Windows and macOS are untested.

- [Folders](#folders)
- [Commands](#commands)
- [Another port](#another-port)
- [Who can reach the page](#who-can-reach-the-page)
- [Plugins and style](#plugins-and-style)
- [Compose](#compose)
- [Memory and processors](#memory-and-processors)
- [Run it with as few rights as possible](#run-it-with-as-few-rights-as-possible)
- [Your own folder instead of a volume](#your-own-folder-instead-of-a-volume)
- [Podman](#podman)
- [SELinux](#selinux)
- [A new version](#a-new-version)

## Folders

| In the container | What it is | How you give it |
|---|---|---|
| `/data` | everything that is kept: datasets, saved views, airspaces, results of analyses | `-v vz-data:/data` |
| `/import` | your recordings. The page offers this folder for imports | `-v "${HOME}/recordings:/import:ro"` |
| `/plugins` | your plugins | `-v "${HOME}/visualizair-plugins:/plugins"` |

`vz-data` is a *volume*, a place that Docker manages. **Without `-v vz-data:/data` everything is gone when the container ends.**

All together:

```sh
docker run --rm --name visualizair -p 127.0.0.1:8765:8765 -v vz-data:/data -v "${HOME}/recordings:/import:ro" -v "${HOME}/visualizair-plugins:/plugins" visualizair
```

Create the folders before you start. Docker on Linux would otherwise create them itself, and they would belong to the administrator.

To take a dataset out of the volume, copy it while the page runs:

```sh
docker cp visualizair:/data/example-day example-day
```

## Commands

Every command of `visualizair` works. It starts in `/data`, so names without a folder are datasets there:

```sh
docker run --rm -v vz-data:/data visualizair info example-day
docker run --rm -v vz-data:/data visualizair run airports.movements example-day
docker run --rm -v vz-data:/data visualizair export example-day --out landings --attributes airports.runways "movement = 'landing' AND airport = 'EDDH'"
docker run --rm -v vz-data:/data -v "${HOME}/recordings:/import:ro" visualizair import /import/hamburg --out hamburg
docker run --rm visualizair --help
```

If the page runs already, this is shorter: `docker exec visualizair visualizair info example-day`. The first word is the name of the container, the second the command.

The export above is in the volume. `docker cp visualizair:/data/landings landings` brings it out.

## Another port

Use the same number three times:

```sh
docker run --rm --name visualizair -p 127.0.0.1:9000:9000 -v vz-data:/data visualizair serve --port 9000
```

`-p 127.0.0.1:9000:8765` works as well, but then the address that is printed has the wrong number.

## Who can reach the page

**Keep the `127.0.0.1:` in front of the port.** With `-p 8765:8765` everybody in your network can connect. The connection is not encrypted, so others can read the
address with its token, and with it your data. On Linux, Docker opens such a port even if the firewall `ufw` forbids it.

To see the page of another computer, leave everything as it is and let SSH carry it. On your own computer:

```text
ssh -L 8765:127.0.0.1:8765 you@the-other-computer
```

Then open the address that the server printed.

The token is new at every start. For an address that stays the same, choose one yourself with at least 16 characters, and treat it like a password:

```sh
docker run --rm --name visualizair -p 127.0.0.1:8765:8765 -v vz-data:/data -e VISUALIZAIR_TOKEN=change-this-to-your-own visualizair
```

## Plugins and style

All commands find plugins in `/plugins`. This writes an example into a new volume, and lists what is there:

```sh
docker run --rm -v vz-data:/data -v vz-plugins:/plugins visualizair plugin new my-plugin
docker run --rm -v vz-data:/data -v vz-plugins:/plugins visualizair plugin list
```

To edit plugins you want a folder of your computer in that place, as in [Folders](#folders). The container only has to read it. If `plugin new`
says that it cannot write there, see [below](#your-own-folder-instead-of-a-volume). [Write a plugin](plugins.md) explains the rest.

A [style file](../packages/visualizair/src/visualizair/style/README.md) has to be at `/data/style.toml`. While the page runs:

```sh
docker cp style.toml visualizair:/data/style.toml
```

If your plugin needs another Python package, build an image of your own. Put this into a file `Dockerfile` in a new folder:

```dockerfile
FROM visualizair
USER root
RUN pip --python /opt/visualizair install altair
USER visualizair
```

There, `docker build -t my-visualizair .` builds it. Use `my-visualizair` instead of `visualizair` as the last name in the commands.

## Compose

[`compose.yaml`](../compose.yaml) does the same with fewer words, and with [as few rights as possible](#run-it-with-as-few-rights-as-possible). In the folder of the repository:

```sh
mkdir recordings
mkdir plugins
docker compose run --rm visualizair testdata example
docker compose up
```

**You see** the address in the lines that it prints. Ctrl+C ends it. It takes the image `visualizair`, and builds it if there is none. It uses the same volume `vz-data` as the commands above, and the folders `recordings` and `plugins` in the
repository, which Git ignores. Other folders, another port or a fixed token go into a file `.env` beside it, on Windows with folders such as `C:/Users/me/recordings`:

```text
VISUALIZAIR_RECORDINGS=/home/me/recordings
VISUALIZAIR_PLUGINS=/home/me/visualizair-plugins
VISUALIZAIR_PORT=9000
VISUALIZAIR_TOKEN=change-this-to-your-own
```

**On Fedora, RHEL and others with [SELinux](#selinux)**, the container cannot read the two folders until you change one line in `compose.yaml`:

```yaml
security_opt: ["no-new-privileges:true", "label=disable"]
```

## Memory and processors

The program uses at most half of the memory that the container has for an import, a third for an analysis. Docker Desktop has a limit for all containers in its settings. You
can also set one yourself:

```sh
docker run --rm --name visualizair -p 127.0.0.1:8765:8765 -v vz-data:/data --memory 2g --cpus 2 visualizair
```

A day over Germany with 6 million positions was imported in 65 seconds with 2 GB and two processors, and in 98 seconds with 512 MB. If the container ends with the code
137, it had too little memory.

The volume also holds what can be calculated again: up to 2 GB of results, and up to 10 GB of exports that wait for their download. The exports are deleted after 24
hours or when the server ends.

## Run it with as few rights as possible

The program does not run as administrator in the container. It also needs none of the other rights that Docker gives by default:

```sh
docker run --rm --name visualizair -p 127.0.0.1:8765:8765 -v vz-data:/data --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges visualizair
```

It contacts the internet only if you download airspaces or a day of adsb.lol. `serve --offline` forbids the page even the first.

## Your own folder instead of a volume

`-v "${HOME}/air-traffic:/data"` keeps the datasets in a folder of your computer, so that a notebook can open them, too. This is for Linux. On Windows and macOS it is
slow.

In the container, the program is user 1000. That is also the first user of most Linux computers. If you are another one, or the start says that
it cannot write to `/data`, add yourself. Create the folder first:

```sh
mkdir -p ~/air-traffic
docker run --rm --user "$(id -u):$(id -g)" -v "${HOME}/air-traffic:/data" visualizair testdata example
```

Use `--user` only with a folder of your own. A volume always belongs to user 1000 of the container, so `--user` could not write there. Leave it
out, whoever you are.

## Podman

Everything above works with `podman` instead of `docker`. Three things differ:

- **Build** with `podman build --format docker -f docker/Dockerfile -t visualizair .` Without `--format docker` the image works, but has no health check.
- **A folder as `/data`**, or `plugin new` into a folder as `/plugins`, needs `--userns=keep-id` instead of `--user`:

  ```sh
  podman run --rm --userns=keep-id -v "${HOME}/air-traffic:/data" visualizair testdata example
  ```

  Use a volume always with it or always without it.
- **Folders behind `-v` have to exist.** Podman does not create them.

## SELinux

Fedora, RHEL and their relatives protect your folders from containers. Then `/import` looks empty, or the start says that it cannot be read. Add
`--security-opt label=disable` to the command:

```sh
docker run --rm --name visualizair -p 127.0.0.1:8765:8765 -v vz-data:/data --security-opt label=disable -v "${HOME}/recordings:/import:ro" visualizair
```

You will also find the advice to write `:Z` behind the folder. That works, but it changes the marks on your own files for good. Do not do it with your
recordings.

With Compose, it is [one line in `compose.yaml`](#compose).

## A new version

Get the new files of the repository, and build again with the same command. The volume stays, with everything in it.

```sh
docker build -f docker/Dockerfile -t visualizair .
docker image prune
```

The second line removes the old image. It asks before it does so. [Getting started](getting-started.md#next-time-a-new-version-and-away-with-it) says how to remove
everything.

The image holds the licences of everything in it, in `/LICENSE` and `/THIRD-PARTY-NOTICES.txt`:

```sh
docker run --rm --entrypoint cat visualizair /THIRD-PARTY-NOTICES.txt
```
