#!/usr/bin/env bash
# Adds "Personal Data Factory" to the desktop's application menu (this user only).
set -euo pipefail
REPO="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$APPS"
cat > "$APPS/personal-data-factory.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Personal Data Factory
Comment=Browse and question your own messages, calls, voicemails and photos (local only)
Exec=$REPO/scripts/launch-dashboard.sh
Icon=$REPO/assets/icon.svg
Terminal=false
Categories=Utility;
Keywords=messages;calls;photos;warehouse;
StartupNotify=true
Actions=stop;

[Desktop Action stop]
Name=Stop the dashboard
Exec=$REPO/scripts/launch-dashboard.sh --stop
DESKTOP
chmod 644 "$APPS/personal-data-factory.desktop"
command -v update-desktop-database >/dev/null && update-desktop-database "$APPS" 2>/dev/null || true
echo "Installed: $APPS/personal-data-factory.desktop"
