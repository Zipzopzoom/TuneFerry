#!/usr/bin/env bash
# Run DapSync straight from this source tree (no install needed).
#
#   ./dapsync.sh                    start the GUI
#   ./dapsync.sh gui [PROFILE]      start the GUI (optionally with a profile)
#   ./dapsync.sh <cli args>         run the CLI, e.g. ./dapsync.sh sync -p fiio --dry-run
#   ./dapsync.sh --install-desktop  add DapSync to the application menu
#   ./dapsync.sh --remove-desktop   remove it again
set -euo pipefail

HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
DESKTOP_FILE="$DATA_HOME/applications/dapsync.desktop"
ICON_FILE="$DATA_HOME/icons/hicolor/scalable/apps/dapsync.svg"

case "${1:-}" in
    --install-desktop)
        mkdir -p "$(dirname "$DESKTOP_FILE")"
        sed "s|@LAUNCHER@|$HERE/dapsync.sh|" "$HERE/dapsync.desktop" > "$DESKTOP_FILE"
        install -Dm644 "$HERE/data/icons/dapsync.svg" "$ICON_FILE"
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
    msg="DapSync: no Python found with: $modules
Install them, e.g.:  sudo dnf install python3-mutagen python3-pyside6
                 or:  $HERE/.venv/bin/pip install -e '$HERE[gui]'"
    echo "$msg" >&2
    if [[ $want_gui -eq 1 ]] && command -v notify-send >/dev/null 2>&1; then
        notify-send -i dialog-error "DapSync cannot start" "$msg"
    fi
    exit 1
fi

if [[ $want_gui -eq 1 ]]; then
    [[ $# -gt 0 ]] && shift   # drop "gui"
    # Set the desktop file name so Wayland docks/taskbars match the window to dapsync.desktop.
    DAPSYNC_ICON="$HERE/data/icons/dapsync.svg" exec "$PY" -c '
import os, sys
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication
app = QApplication(["dapsync"])
app.setDesktopFileName("dapsync")
app.setWindowIcon(QIcon(os.environ["DAPSYNC_ICON"]))
from dapsync.gui import main
raise SystemExit(main(sys.argv[1:]))
' "$@"
else
    exec "$PY" -m dapsync "$@"
fi
