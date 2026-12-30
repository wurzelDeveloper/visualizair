#!/bin/sh
# First program of the container. `serve` gets the address and the folders that make sense in here; every other command
# of visualizair runs as it is.
set -eu

if ! [ -w /data ]; then
    cat >&2 <<TEXT
Note: user $(id -u):$(id -g) of this container cannot write to /data. Recordings that are there can be shown, but nothing
can be imported or saved. To change that:
  - the simplest is a volume without --user:  -v vz-data:/data
  - with Podman, start a volume always with --userns=keep-id, or always without it
  - for a folder of your computer with Docker, add:  --user "\$(id -u):\$(id -g)"
  - for a folder of your computer with Podman, add:  --userns=keep-id
  - on Fedora, RHEL and others with SELinux, also add:  --security-opt label=disable
    With Compose, change the line security_opt in compose.yaml instead.
TEXT
fi
for folder in /import /plugins /labels; do
    if [ -e $folder ] && ! [ -r $folder ]; then
        cat >&2 <<TEXT
Note: user $(id -u):$(id -g) of this container cannot read $folder. If other users may not read the folder of your
computer, add --user "\$(id -u):\$(id -g)" (Docker) or --userns=keep-id (Podman). On Fedora, RHEL and others with SELinux,
add --security-opt label=disable, or with Compose change the line security_opt in compose.yaml.
TEXT
    fi
done
if [ -r /labels ] && ! [ -w /labels ]; then
    cat >&2 <<TEXT
Note: user $(id -u):$(id -g) of this container cannot write to /labels. Labels that are there can be shown, but not changed,
and new label sets go to /data, where git and cloud drives do not find them. If Docker has made the folder on your computer,
it belongs to root. Make it yours, and start again:  sudo chown "\$(id -u):\$(id -g)" labels
If that is not enough, add --user "\$(id -u):\$(id -g)" (Docker) or --userns=keep-id (Podman).
TEXT
fi

if [ "${1:-serve}" = serve ]; then
    [ $# -eq 0 ] || shift
    # Inside the container every address; who can reach it is decided by `-p`. What the user gives comes last and wins.
    set -- serve --host 0.0.0.0 --port 8765 --no-open --import-from /import "$@"
fi
exec visualizair "$@"
