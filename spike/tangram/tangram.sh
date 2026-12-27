#!/usr/bin/env bash
# Start/stop the tangram 0.6.0 spike stack (Redis in rootless podman + tangram serve).
# Usage: tangram.sh start [config.toml] | stop | status | restart [config.toml]
#        tangram.sh start-noredis [config.toml]   (tangram only, for the no-Redis test)
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG_DEFAULT="$HERE/tangram.toml"
REDIS_NAME="vz-spike-redis"
REDIS_PORT=46379
REDIS_IMAGE="docker.io/library/redis:8-alpine"
PIDFILE="$HERE/run/tangram.pid"
LOG="$HERE/logs/serve.log"
mkdir -p "$HERE/run" "$HERE/logs"

redis_up() {
  if ! podman container exists "$REDIS_NAME"; then
    podman run -d --rm --name "$REDIS_NAME" -p 127.0.0.1:${REDIS_PORT}:6379 "$REDIS_IMAGE" \
      redis-server --save "" --appendonly no >/dev/null
  fi
  for _ in $(seq 1 50); do
    podman exec "$REDIS_NAME" redis-cli ping 2>/dev/null | grep -q PONG && return 0
    sleep 0.2
  done
  echo "redis did not answer" >&2; return 1
}

tangram_up() {
  local cfg="${1:-$CONFIG_DEFAULT}"
  if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    echo "tangram already running (pid $(cat "$PIDFILE"))"; return 0
  fi
  local port; port=$(awk '/^\[server\]/{s=1} s&&/^port/{print $3; exit}' "$cfg")
  # XDG_CACHE_HOME keeps tangram's cache inside this directory.
  XDG_CACHE_HOME="$HERE/run/cache" setsid nohup "$HERE/env/bin/tangram" serve --config "$cfg" \
    >"$LOG" 2>&1 &
  echo $! >"$PIDFILE"
  for _ in $(seq 1 100); do
    curl -s -o /dev/null -m 1 "http://127.0.0.1:${port}/manifest.json" && { echo "tangram up: http://127.0.0.1:${port}/ (pid $(cat "$PIDFILE"), config $cfg)"; return 0; }
    sleep 0.2
  done
  echo "tangram did not come up, see $LOG" >&2; return 1
}

tangram_down() {
  if [ -f "$PIDFILE" ]; then
    local pid; pid=$(cat "$PIDFILE")
    kill -INT "$pid" 2>/dev/null
    for _ in $(seq 1 30); do kill -0 "$pid" 2>/dev/null || break; sleep 0.2; done
    kill -KILL "$pid" 2>/dev/null
    rm -f "$PIDFILE"
  fi
}

case "${1:-}" in
  start)          redis_up && tangram_up "${2:-}";;
  start-noredis)  tangram_up "${2:-}";;
  stop)           tangram_down; podman rm -f "$REDIS_NAME" >/dev/null 2>&1; echo "stopped";;
  stop-tangram)   tangram_down; echo "tangram stopped";;
  restart)        tangram_down; redis_up && tangram_up "${2:-}";;
  status)
    if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then echo "tangram: running (pid $(cat "$PIDFILE"))"; else echo "tangram: stopped"; fi
    if podman container exists "$REDIS_NAME"; then echo "redis: running ($REDIS_NAME on 127.0.0.1:${REDIS_PORT})"; else echo "redis: stopped"; fi;;
  *) echo "usage: $0 start|start-noredis|stop|stop-tangram|restart|status [config.toml]"; exit 2;;
esac
