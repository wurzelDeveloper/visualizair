#!/usr/bin/env bash
# Uses a finished image like a person who has just read the documentation, without any rights it does not need.
#
#   docker/smoke.sh visualizair        with Podman: DOCKER=podman docker/smoke.sh localhost/visualizair
set -euo pipefail
image=$1
docker=${DOCKER:-docker}
port=${PORT:-8765}
name=visualizair-smoke-$$
tight=(--read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges --memory 2g --cpus 2)

tidy() {
    "$docker" rm -f "$name" >/dev/null 2>&1 || true
    "$docker" volume rm "$name" "$name-labels" >/dev/null 2>&1 || true
}
trap tidy EXIT
fail() {
    echo "FAILED: $1" >&2
    "$docker" logs "$name" >&2 || true
    exit 1
}
get() { curl -sS --max-time 20 -H "Authorization: Bearer $token" "$address$1"; }
post() { curl -sS --max-time 20 -H "Authorization: Bearer $token" -H 'content-type: application/json' -d "$2" "$address$1"; }

echo "1. A command: the example day"
"$docker" run --rm "${tight[@]}" -v "$name:/data" "$image" testdata example --out /data/example-day
"$docker" run --rm "${tight[@]}" -v "$name:/data" "$image" info example-day >/dev/null
[[ $("$docker" run --rm "${tight[@]}" "$image" download) == *adsblol-day* ]] || fail "no source for downloads"

echo "2. The server"
# A new volume belongs to root. Whoever mounts a folder of the computer owns it.
"$docker" run --rm --user 0 --entrypoint chmod -v "$name-labels:/labels" "$image" 777 /labels
"$docker" run -d --name "$name" "${tight[@]}" -p "127.0.0.1:$port:$port" -v "$name:/data" -v "$name-labels:/labels" "$image" serve --port "$port" >/dev/null
printed=
for _ in $(seq 60); do
    printed=$("$docker" logs "$name" 2>&1 | grep -o "http://127.0.0.1:$port/?token=[^ ]*" || true)
    [ -n "$printed" ] && break
    sleep 0.5
done
[ -n "$printed" ] || fail "no address was printed"
address=${printed%%/\?*}
token=${printed##*=}

echo "3. The page and its data, from outside"
page=$(curl -sSL --max-time 20 -c /dev/null -b '' "$printed")
[[ $page == *importmap* ]] || fail "the page is not there"
while read -r file; do
    [ "$(curl -s -o /dev/null -w '%{http_code}' "$address$file")" = 200 ] || fail "$file is missing"
done < <(grep -oE '(href|src)="/[^"]+"' <<<"$page" | cut -d'"' -f2)
[[ $(get /api/datasets) == *'"example-day"'* ]] || fail "the example day is not listed"
[ "$(curl -s -o /dev/null -w '%{http_code}' "$address/api/datasets")" = 401 ] || fail "data without the token"
"$docker" exec "$name" python /opt/visualizair/bin/health.py || fail "the health check"
"$docker" exec "$name" sh -c 'test "$(id -u)" != 0 && test -s /THIRD-PARTY-NOTICES.txt && test -s /LICENSE' || fail "user or licences"
"$docker" logs "$name" 2>&1 | grep -iE 'traceback|not encrypted' && fail "something odd was printed"

echo "4. A label, which another container finds"
version=$(get /api/datasets/example-day | grep -o '"version":"[0-9a-f]*"' | head -n 1 | cut -d'"' -f4)
flight=$("$docker" exec "$name" python -c \
    'import visualizair as vz; print(vz.open("/data/example-day").sql("SELECT min(flight_id) FROM flights").fetchall()[0][0])')
set=$(post /api/labels '{"title":"Smoke","by":"me"}')
[[ $set == *'"/labels/smoke"'* ]] || fail "the label set is not in /labels"
set=$(grep -o '"id": "[^"]*"' <<<"$set" | head -n 1 | cut -d'"' -f4)
post /api/labels/smoke/columns '{"by":"me","title":"Good","kind":"yesno"}' >/dev/null
given=$(post /api/datasets/example-day/labels/smoke \
    "{\"version\":\"$version\",\"setId\":\"$set\",\"flights\":[$flight],\"column\":\"good\",\"value\":true,\"by\":\"me\",\"seen\":[]}")
[[ $given == *'"agreement": "one"'* ]] || fail "no label: $given"
found=$("$docker" run --rm "${tight[@]}" -v "$name-labels:/labels" "$image" labels info smoke)
[[ $found == *'People: me 1'* ]] || fail "the label is not in the files"

echo "5. The end"
before=$(date +%s)
"$docker" stop "$name" >/dev/null
[ $(($(date +%s) - before)) -lt 8 ] || fail "it did not stop by itself"
[ "$("$docker" inspect "$name" --format '{{.State.ExitCode}}')" = 0 ] || fail "it did not end well"
echo "The image works."
