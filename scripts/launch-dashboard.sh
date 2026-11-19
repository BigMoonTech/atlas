#!/usr/bin/env bash
# One-click launcher: start the dashboard container if it is not running, then open it.
# Everything stays on this machine (127.0.0.1); nothing is sent anywhere.
#
#   launch-dashboard.sh            start (if needed) and open in the browser
#   launch-dashboard.sh --rebuild  rebuild the image from the current code first
#   launch-dashboard.sh --stop     stop the container
set -euo pipefail
REPO="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
cd "$REPO"
[ -f .env ] && set -a && . ./.env && set +a
PORT="${FACTORY_PORT:-8765}"
DATA="${FACTORY_HOME:-$HOME/.local/share/personal-data-factory}"
URL="http://127.0.0.1:${PORT}/"

# Works whether or not this login session has picked up the docker group yet.
compose() {
  if docker info >/dev/null 2>&1; then docker compose "$@"; else sg docker -c "docker compose $*"; fi
}
fail() {
  command -v notify-send >/dev/null && notify-send "Personal Data Factory" "$1" || true
  echo "$1" >&2
  exit 1
}

case "${1:-}" in
  --stop) compose stop && echo "Dashboard stopped."; exit 0 ;;
  --rebuild) compose build || fail "The dashboard image failed to build." ;;
esac

[ -f "$DATA/config.json" ] || fail "No data found at $DATA. Run 'factory init' and ingest something first."
mkdir -p "$DATA/cache" "$DATA/settings" && chmod 700 "$DATA/cache" "$DATA/settings"

if [ "${1:-}" = "--rebuild" ] || ! curl -sf -o /dev/null "$URL"; then
  compose up -d || fail "The dashboard container did not start. Try: docker compose logs dashboard"
  for _ in $(seq 1 120); do
    curl -sf -o /dev/null "$URL" && break
    sleep 0.5
  done
fi
curl -sf -o /dev/null "$URL" || fail "The dashboard is not answering. Try: docker compose logs dashboard"
xdg-open "$URL" >/dev/null 2>&1 || echo "Open $URL in your browser."
