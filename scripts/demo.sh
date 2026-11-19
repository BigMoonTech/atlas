#!/usr/bin/env bash
# Try Atlas on an invented life: no phone, no exports, no personal data.
#
#   scripts/demo.sh            build the demo database (first run, ~10 s) and open Atlas
#   scripts/demo.sh --rebuild  throw the demo away and build it again
#   scripts/demo.sh --build    build only, do not start the app
#
# The demo is eighteen months of two phones belonging to Morgan Avery, a
# fictional IT contractor in a fictional Colorado town: about 20,000 messages,
# 1,300 calls, 90 voicemails, 1,300 photos and 60,000 location points, written
# in the formats real exports use and loaded through the same parsers.
#
# Settings (environment, all optional):
#   ATLAS_DEMO_HOME   where the demo factory lives   default ~/.local/share/atlas-demo
#   ATLAS_PORT        port for the app               default 8799
set -euo pipefail
REPO="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
HOME_DIR="${ATLAS_DEMO_HOME:-${XDG_DATA_HOME:-$HOME/.local/share}/atlas-demo}"
PORT="${ATLAS_PORT:-8799}"

PY="$REPO/.venv/bin/python"
FACTORY="$REPO/.venv/bin/factory"
if [ ! -x "$FACTORY" ]; then
  echo "Setting up a virtual environment in .venv (one time)..."
  python3 -m venv "$REPO/.venv"
  "$REPO/.venv/bin/pip" install -q -e "$REPO[dashboard]"
fi

if [ "${1:-}" = "--rebuild" ]; then
  rm -rf "$HOME_DIR" "$HOME_DIR-exports"
fi
if [ ! -f "$HOME_DIR/warehouse.duckdb" ]; then
  rm -rf "$HOME_DIR" "$HOME_DIR-exports"
  echo "Building the demo database at $HOME_DIR ..."
  "$PY" "$REPO/scripts/demo_world.py" "$HOME_DIR"
fi
[ "${1:-}" = "--build" ] && exit 0

exec "$FACTORY" --home "$HOME_DIR" dashboard --port "$PORT" --open
