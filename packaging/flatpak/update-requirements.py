#!/usr/bin/env python3
"""Regenerate python3-requirements.json: the pinned Python wheels the Flatpak installs offline.

Flatpak builds have no network access, so every wheel is listed with its URL and sha256.
To update a dependency, change PINS below and run:  python3 packaging/flatpak/update-requirements.py
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

# The GUI only needs QtCore/QtGui/QtWidgets, which PySide6-Essentials provides.
PINS = {
    "mutagen": "1.48.1",
    "PySide6-Essentials": "6.12.0",
    "shiboken6": "6.12.0",  # must match PySide6-Essentials
}
# Python 3.14 in org.freedesktop.Platform 26.08; PySide6 ships abi3 wheels.
WHEEL_TAGS = ("py3-none-any", "abi3-manylinux_2_34_x86_64")


def pick_wheel(name: str, version: str) -> dict:
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json") as resp:
        files = json.load(resp)["urls"]
    for f in files:
        if f["packagetype"] == "bdist_wheel" and f["filename"].endswith(tuple(t + ".whl" for t in WHEEL_TAGS)):
            return {"type": "file", "url": f["url"], "sha256": f["digests"]["sha256"]}
    raise SystemExit(f"no suitable wheel for {name}=={version}")


def main() -> None:
    module = {
        "name": "python3-requirements",
        "buildsystem": "simple",
        "build-commands": [
            "pip3 install --no-index --no-build-isolation --find-links=\"file://${PWD}\" "
            "--prefix=${FLATPAK_DEST} " + " ".join(f"{n}=={v}" for n, v in PINS.items())
        ],
        "sources": [pick_wheel(n, v) for n, v in PINS.items()],
    }
    out = Path(__file__).with_name("python3-requirements.json")
    out.write_text(json.dumps(module, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
