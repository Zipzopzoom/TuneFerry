#!/usr/bin/env bash
# Run TuneFerry straight from this source tree (no install needed).
#
#   ./tuneferry.sh                    start the GUI
#   ./tuneferry.sh gui [PROFILE]      start the GUI (optionally with a profile)
#   ./tuneferry.sh <cli args>         run the CLI, e.g. ./tuneferry.sh sync -p fiio --dry-run
#   ./tuneferry.sh --install-desktop  add TuneFerry to the application menu
#   ./tuneferry.sh --remove-desktop   remove it again
set -euo pipefail

HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
DESKTOP_FILE="$DATA_HOME/applications/tuneferry.desktop"
ICON_FILE="$DATA_HOME/icons/hicolor/scalable/apps/tuneferry.svg"

case "${1:-}" in
    --install-desktop)
        mkdir -p "$(dirname "$DESKTOP_FILE")"
        sed "s|@LAUNCHER@|$HERE/tuneferry.sh|" "$HERE/tuneferry.desktop" > "$DESKTOP_FILE"
        install -Dm644 "$HERE/data/icons/tuneferry.svg" "$ICON_FILE"
        gtk-update-icon-cache -q -t "$DATA_HOME/icons/hicolor" 2>/dev/null || true
        update-desktop-database "$(dirname "$DESKTOP_FILE")" 2>/dev/null || true
        echo "Installed $DESKTOP_FILE"
        exit 0 ;;
    --remove-desktop)
        rm -f "$DESKTOP_FILE" "$ICON_FILE"
        gtk-update-icon-cache -q -t "$DATA_HOME/icons/hicolor" 2>/dev/null || true
        update-desktop-database "$(dirname "$DESKTOP_FILE")" 2>/dev/null || true
        echo "Removed $DESKTOP_FILE"
        exit 0 ;;
esac

export PYTHONPATH="$HERE/src${PYTHONPATH:+:$PYTHONPATH}"

# Pick the first interpreter that has the required modules.
want_gui=0
if [[ $# -eq 0 || "$1" == "gui" ]]; then
    want_gui=1
    modules="mutagen, PySide6.QtWidgets"
else
    modules="mutagen"
fi

PY=""
for candidate in "$HERE/.venv/bin/python" python3; do
    if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c "import $modules" 2>/dev/null; then
        PY="$candidate"
        break
    fi
done

if [[ -z "$PY" ]]; then
    msg="TuneFerry: no Python found with: $modules
Install them, e.g.:  sudo dnf install python3-mutagen python3-pyside6
                 or:  $HERE/.venv/bin/pip install -e '$HERE[gui]'"
    echo "$msg" >&2
    if [[ $want_gui -eq 1 ]] && command -v notify-send >/dev/null 2>&1; then
        notify-send -i dialog-error "TuneFerry cannot start" "$msg"
    fi
    exit 1
fi

if [[ $want_gui -eq 1 ]]; then
    [[ $# -gt 0 ]] && shift   # drop "gui"
    # Set the desktop file name so Wayland docks/taskbars match the window to tuneferry.desktop.
    TUNEFERRY_ICON="$HERE/data/icons/tuneferry.svg" exec "$PY" -c '
import os, sys
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication
app = QApplication(["tuneferry"])
app.setDesktopFileName("tuneferry")
app.setWindowIcon(QIcon(os.environ["TUNEFERRY_ICON"]))
from tuneferry.gui import main
raise SystemExit(main(sys.argv[1:]))
' "$@"
else
    exec "$PY" -m tuneferry "$@"
fi
