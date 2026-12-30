# visualizAIR in Docker

This page has what you need beyond [Getting started](getting-started.md#2-with-docker): folders, ports, safety, plugins,
Compose and Podman. All commands are one line, so that they work in PowerShell, too. We have run them on Linux with
Podman, and GitHub builds and starts the image with Docker after every change, on x86 and arm64. Nobody has tried
Docker Desktop yet, which is what you use on Windows and macOS.

- [Folders](#folders)
- [Commands](#commands)
- [Another port](#another-port)
- [Who can reach the page](#who-can-reach-the-page)
- [Keys for downloads](#keys-for-downloads)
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
| `/data` | everything that is kept: datasets, saved views, airspaces, results of analyses, keys for downloads, what was open last with its filters, and labels unless there is a folder `/labels` | `-v vz-data:/data` |
| `/import` | your recordings. The page offers this folder for imports | `-v "${HOME}/recordings:/import:ro"` |
| `/plugins` | your plugins | `-v "${HOME}/visualizair-plugins:/plugins"` |
| `/labels` | your [label sets](labels.md), if you want them outside the volume to copy, share or put into Git | `-v "${HOME}/labels:/labels"` |

`vz-data` is a *volume*, a place that Docker manages. **Without `-v vz-data:/data` everything is gone when the container
ends.**

With all four folders, the command is:

```sh
docker run --rm --name visualizair -p 127.0.0.1:8765:8765 -v vz-data:/data -v "${HOME}/recordings:/import:ro" -v "${HOME}/visualizair-plugins:/plugins" -v "${HOME}/labels:/labels" visualizair
```

Create the folders on your computer before you start, because Docker on Linux would otherwise create them itself, and
they would belong to the administrator. If the container cannot write into `/labels`, the start says so, new sets go to
`/data`, and the sets in the folder can be seen but not changed.

To take a dataset out of the volume, copy it while the page runs:

```sh
docker cp visualizair:/data/example-day example-day
```

## Commands

Every command of `visualizair` works in the container. It starts in `/data`, so names without a folder are datasets
there:

```sh
docker run --rm -v vz-data:/data visualizair info example-day
docker run --rm -v vz-data:/data visualizair run airports.movements example-day
docker run --rm -v vz-data:/data visualizair export example-day --out landings --attributes airports.runways "movement = 'landing' AND airport = 'EDDH'"
docker run --rm -v vz-data:/data -v "${HOME}/recordings:/import:ro" visualizair import /import/hamburg --out hamburg
docker run --rm visualizair --help
```

The export in the third line is written into the volume, and `docker cp visualizair:/data/landings landings` brings it
out.

If the page runs already, there is a shorter form, `docker exec visualizair visualizair info example-day`, in which the
first `visualizair` is the name of the container and the second one the command.

## Another port

Use the same number three times:

```sh
docker run --rm --name visualizair -p 127.0.0.1:9000:9000 -v vz-data:/data visualizair serve --port 9000
```

`-p 127.0.0.1:9000:8765` works as well, but then the address that is printed has the wrong number.

## Who can reach the page

**Keep the `127.0.0.1:` in front of the port.** With `-p 8765:8765` everybody in your network can connect. Because the
connection is not encrypted, others can then read the address with its token, and with it your data. On Linux, Docker
opens such a port even if the firewall `ufw` forbids it.

To see the page of another computer, leave everything as it is and let SSH carry it. Type this on your own computer, and
then open the address that the server printed:

```text
ssh -L 8765:127.0.0.1:8765 you@the-other-computer
```

The token is new at every start. If you want an address that stays the same, choose a token yourself, with at least 16
characters, and treat it like a password:

```sh
docker run --rm --name visualizair -p 127.0.0.1:8765:8765 -v vz-data:/data -e VISUALIZAIR_TOKEN=change-this-to-your-own visualizair
```

## Keys for downloads

The image can [download flights](downloads.md) from adsb.lol and OpenSky. Two of the sources of OpenSky need a key of
yours. In a container, the page does not take keys, so type this while it runs, and the program asks you for the two
parts of the key:

```sh
docker exec -it visualizair visualizair keys set opensky-area
```

The key lies in the volume, so it survives a new version of the image. It is not encrypted, and whoever can read the
volume can read it. If you would rather pass it at every start, add `-e OPENSKY_CLIENT_ID -e OPENSKY_CLIENT_SECRET` to
the command, which takes the values from the variables of your terminal, or write them into the file `.env` for
[Compose](#compose). Both can be seen with `docker inspect` as long as the container exists.

For downloads in the terminal, use `docker run --rm -it`, because without `-it` the program cannot ask you whether you
agree to the terms of a source. If it asks you to sign in, as for [OpenSky's past days](downloads.md#sign-in), open the
address that it prints in the browser of your computer.

## Plugins and style

All commands find plugins in `/plugins`. The first of these two writes an example into a new volume, and the second
lists what is there:

```sh
docker run --rm -v vz-data:/data -v vz-plugins:/plugins visualizair plugin new my-plugin
docker run --rm -v vz-data:/data -v vz-plugins:/plugins visualizair plugin list
```

To edit plugins you want a folder of your computer in that place, as in [Folders](#folders), and the container only has
to read it. If `plugin new` says that it cannot write there, see [below](#your-own-folder-instead-of-a-volume).
[Write a plugin](plugins.md) explains the rest.

A [style file](../packages/visualizair/src/visualizair/style/README.md) has to be at `/data/style.toml`. You can copy it
there while the page runs:

```sh
docker cp style.toml visualizair:/data/style.toml
```

If your plugin needs another Python package, build an image of your own. Put this into a file `Dockerfile` in a new
folder:

```dockerfile
FROM visualizair
USER root
RUN pip --python /opt/visualizair install altair
USER visualizair
```

In that folder, `docker build -t my-visualizair .` builds the image. In the commands, use `my-visualizair` instead of
`visualizair` as the last name.

## Compose

[`compose.yaml`](../compose.yaml) does the same with fewer words, and with
[as few rights as possible](#run-it-with-as-few-rights-as-possible). Type this in the folder of the repository:

```sh
mkdir recordings
mkdir plugins
mkdir labels
docker compose run --rm visualizair testdata example
docker compose up
```

**You see** the address in the lines that it prints, and Ctrl+C ends it. Compose takes the image `visualizair`, and
builds it if there is none. It uses the same volume `vz-data` as the commands above, and the folders `recordings`,
`plugins` and `labels` in the repository, which Git ignores.

If you want other folders, another port or a fixed token, write them into a file `.env` beside `compose.yaml`, on
Windows with folders such as `C:/Users/me/recordings`:

```text
VISUALIZAIR_RECORDINGS=/home/me/recordings
VISUALIZAIR_PLUGINS=/home/me/visualizair-plugins
VISUALIZAIR_LABEL_SETS=/home/me/labels
VISUALIZAIR_PORT=9000
VISUALIZAIR_TOKEN=change-this-to-your-own
```

[Keys for downloads](#keys-for-downloads) from OpenSky can be in this file, too, as `OPENSKY_CLIENT_ID` and
`OPENSKY_CLIENT_SECRET`. Git ignores it, but do not pass it on.

**On Fedora, RHEL and others with [SELinux](#selinux)**, the container cannot use these folders until you change one
line in `compose.yaml`:

```yaml
security_opt: ["no-new-privileges:true", "label=disable"]
```

## Memory and processors

Of the memory that the container has, the program uses at most half for an import and a third for an analysis. Docker
Desktop has a limit for all containers in its settings, and you can also set one yourself:

```sh
docker run --rm --name visualizair -p 127.0.0.1:8765:8765 -v vz-data:/data --memory 2g --cpus 2 visualizair
```

A day over Germany with 6 million positions was imported in 65 seconds with 2 GB and two processors, and in 98 seconds
with 512 MB. If the container ends with the code 137, it had too little memory.

The volume also holds up to 2 GB of results and up to 10 GB of exports that wait for their download, all of which can be
calculated again. The exports are deleted after 24 hours or when the server ends.

## Run it with as few rights as possible

The program does not run as administrator in the container, and it also needs none of the other rights that Docker gives
by default. This command takes them away:

```sh
docker run --rm --name visualizair -p 127.0.0.1:8765:8765 -v vz-data:/data --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges visualizair
```

The program contacts the internet only if you download airspaces or flights. With `serve --offline`, the page cannot
download either of them.

## Your own folder instead of a volume

`-v "${HOME}/air-traffic:/data"` keeps the datasets in a folder of your computer, so that a notebook can open them, too.
This is for Linux, while on Windows and macOS it is slow.

In the container, the program is user 1000, which is also the first user of most Linux computers. If you are another
one, or the start says that it cannot write to `/data`, create the folder first and then add yourself to the command:

```sh
mkdir -p ~/air-traffic
docker run --rm --user "$(id -u):$(id -g)" -v "${HOME}/air-traffic:/data" visualizair testdata example
```

Use `--user` only with a folder of your own. A volume always belongs to user 1000 of the container, so `--user` could
not write there, and you have to leave it out, whoever you are.

## Podman

Everything above works with `podman` instead of `docker`, with three differences:

- **Build** with `podman build --format docker -f docker/Dockerfile -t visualizair .` because without `--format docker`
  the image works, but has no health check.
- **A folder as `/data`**, or `plugin new` into a folder as `/plugins`, needs `--userns=keep-id` instead of `--user`:

  ```sh
  podman run --rm --userns=keep-id -v "${HOME}/air-traffic:/data" visualizair testdata example
  ```

  If you use a volume, use it always with this option or always without it.
- **Folders behind `-v` have to exist**, because Podman does not create them.

## SELinux

Fedora, RHEL and their relatives protect your folders from containers. Then `/import` looks empty, or the start says
that it cannot be read, until you add `--security-opt label=disable` to the command:

```sh
docker run --rm --name visualizair -p 127.0.0.1:8765:8765 -v vz-data:/data --security-opt label=disable -v "${HOME}/recordings:/import:ro" visualizair
```

You will also find the advice to write `:Z` behind the folder. That works, but it changes the marks on your own files
for good, so do not do it with your recordings.

With Compose, it is [one line in `compose.yaml`](#compose).

## A new version

Get the new files of the repository, and build again with the same command. The volume stays, with everything in it.

```sh
docker build -f docker/Dockerfile -t visualizair .
docker image prune
```

The second line removes the old image, but asks before it does so. If you want to remove everything,
[Getting started](getting-started.md#next-time-a-new-version-and-away-with-it) says how.

The image holds the licences of everything in it, in `/LICENSE` and `/THIRD-PARTY-NOTICES.txt`. This command shows the
second file:

```sh
docker run --rm --entrypoint cat visualizair /THIRD-PARTY-NOTICES.txt
```
