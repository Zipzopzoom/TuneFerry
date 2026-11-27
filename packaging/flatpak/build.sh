#!/usr/bin/env bash
# Build the DapSync Flatpak bundle on this machine (needs flatpak-builder and Python "build").
#
#   packaging/flatpak/build.sh            -> dist/DapSync-<version>-linux-x86_64.flatpak
#   packaging/flatpak/build.sh --install  ... and install it for the current user
#
# The release workflow does the same on GitHub when a version tag is pushed.
set -euo pipefail

APP_ID=io.github.zipzopzoom.DapSync
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PYTHON="${PYTHON:-python3}"
cd "$ROOT"

rm -rf dist
"$PYTHON" -m build --wheel
version="$(basename dist/dapsync-*.whl | cut -d- -f2)"

flatpak-builder --user --force-clean --install-deps-from=flathub \
    --state-dir=build-flatpak/state --repo=build-flatpak/repo \
    build-flatpak/app "packaging/flatpak/$APP_ID.yml"

bundle="dist/DapSync-$version-linux-x86_64.flatpak"
flatpak build-bundle build-flatpak/repo "$bundle" "$APP_ID" \
    --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo
echo "built $bundle"

if [[ "${1:-}" == "--install" ]]; then
    flatpak install --user --reinstall -y "$bundle"
fi
