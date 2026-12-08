#!/usr/bin/env bash
# Start (or stop) everything the demo needs, in dependency order.
#
#   scripts/dev.sh          start everything and wait until it answers
#   scripts/dev.sh stop     stop what this script started
#   scripts/dev.sh status   show what is up
#
# Logs land in .logs/. Nothing here is a daemon: closing the terminal is fine
# because each process is detached with setsid.

set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOGS="$ROOT/.logs"
mkdir -p "$LOGS"

# ROS 2 puts itself on PYTHONPATH system-wide on this machine, which makes
# pytest and anything else importing `launch` fail. The venv is enough.
unset PYTHONPATH

api_py="$ROOT/apps/api/.venv/bin/python"
api_bin="$ROOT/apps/api/.venv/bin"

up() { curl -s -o /dev/null --max-time 3 "$1"; }

wait_for() { # url, label, tries
  local i
  for ((i = 0; i < ${3:-40}; i++)); do
    if up "$1"; then printf '  %-22s ready\n' "$2"; return 0; fi
    sleep 2
  done
  printf '  %-22s NOT READY -- see %s\n' "$2" "$LOGS"
  return 1
}

running() { pgrep -f "$1" >/dev/null 2>&1; }

start_detached() { # name, logfile, workdir, command...
  local name="$1" log="$2" dir="$3"; shift 3
  if running "$name"; then printf '  %-22s already running\n' "$name"; return; fi
  ( cd "$dir" && setsid nohup "$@" >"$LOGS/$log" 2>&1 </dev/null & )
  printf '  %-22s started\n' "$name"
}

case "${1:-start}" in
stop)
  echo "Stopping:"
  # Bracketed first char so the pattern never matches this script itself.
  for p in 'uvicorn app.main:[a]pp' '[a]rq worker.WorkerSettings' '[s]cheduler.py' 'next [d]ev'; do
    pkill -f "$p" 2>/dev/null && echo "  killed $p" || echo "  not running: $p"
  done
  docker stop careerpilot-demo-n8n-1 >/dev/null 2>&1 && echo "  stopped n8n"
  echo "Left running on purpose: redis, ollama, careerpilot-test-db"
  ;;

status)
  printf '  %-22s %s\n' "api  (8000)"  "$(up http://localhost:8000/health && echo up || echo DOWN)"
  printf '  %-22s %s\n' "web  (3000)"  "$(up http://localhost:3000/login && echo up || echo DOWN)"
  printf '  %-22s %s\n' "n8n  (5678)"  "$(up http://localhost:5678/ && echo up || echo DOWN)"
  printf '  %-22s %s\n' "ollama (11434)" "$(up http://localhost:11434/ && echo up || echo DOWN)"
  for p in '[a]rq worker.WorkerSettings' '[s]cheduler.py'; do
    printf '  %-22s %s\n' "${p//[\[\]]/}" "$(running "$p" && echo up || echo DOWN)"
  done
  docker ps --format '{{.Names}}' | grep -qx careerpilot-redis \
    && echo "  redis                  up" || echo "  redis                  DOWN"
  ;;

start)
  echo "Infrastructure:"
  docker ps --format '{{.Names}}' | grep -qx careerpilot-redis \
    || docker start careerpilot-redis >/dev/null 2>&1
  echo "  redis                  up"
  up http://localhost:11434/ || start_detached "ollama serve" ollama.log "$ROOT" ollama serve
  wait_for http://localhost:11434/ "ollama" 20
  ( cd "$ROOT" && docker compose --profile full up -d n8n >/dev/null 2>&1 )
  wait_for http://localhost:5678/ "n8n" 40

  echo "Application:"
  # --host 0.0.0.0 on purpose: the n8n container cannot reach a server bound
  # only to 127.0.0.1, so the callback endpoints would be unreachable.
  start_detached 'uvicorn app.main:app' api.log "$ROOT/apps/api" \
    "$api_bin/uvicorn" app.main:app --host 0.0.0.0 --port 8000
  wait_for http://localhost:8000/health "api" 40

  start_detached 'arq worker.WorkerSettings' worker.log "$ROOT/apps/api" \
    "$api_bin/arq" worker.WorkerSettings
  start_detached 'scheduler.py' scheduler.log "$ROOT/apps/api" \
    "$api_py" scheduler.py

  start_detached 'next dev' web.log "$ROOT/apps/web" pnpm dev
  wait_for http://localhost:3000/login "web" 60

  echo
  echo "  app        http://localhost:3000"
  echo "  api docs   http://localhost:8000/docs"
  echo "  n8n        http://localhost:5678"
  echo "  mock ATS   http://localhost:3000/demo/mock-ats"
  echo
  echo "  logs in .logs/   health: apps/api/.venv/bin/python scripts/healthcheck.py"
  ;;

*)
  echo "usage: scripts/dev.sh [start|stop|status]" >&2
  exit 2
  ;;
esac
