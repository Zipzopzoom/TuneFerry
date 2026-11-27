#!/usr/bin/env python3
"""Collect the source code of the (L)GPL components bundled in the TuneFerry apps into one archive.

GPL-2.0 (mutagen) and LGPL-3.0 (Qt, PySide6) require the source code to be offered alongside the
binaries, so the release workflow attaches this archive to every GitHub release.

    python3 packaging/licenses/fetch_sources.py dist/TuneFerry-<version>-third-party-sources.tar

Keep the versions in step with packaging/pyinstaller/requirements.txt and
packaging/flatpak/update-requirements.py.
"""

from __future__ import annotations

import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

QT = "6.12.0"
QT_MODULES = ["qtbase", "qtdeclarative", "qtsvg", "qtimageformats", "qttools", "qtwayland", "qtlottie",
              "qtquicktimeline"]  # same list as make_qt_notices.py
SOURCES = [
    "https://files.pythonhosted.org/packages/df/70/1675da133ea92227da41bf5b24e1c66be597ff736a1533ade41da986852f/"
    "mutagen-1.48.1.tar.gz",
    f"https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-{QT}-src/"
    f"pyside-setup-everywhere-src-{QT}.tar.xz",
    *[f"https://download.qt.io/official_releases/qt/{QT.rsplit('.', 1)[0]}/{QT}/submodules/"
      f"{m}-everywhere-src-{QT}.tar.xz" for m in QT_MODULES],
]
README = f"""Source code of third-party components bundled with TuneFerry
=========================================================

  mutagen-1.48.1.tar.gz                      mutagen (GPL-2.0-or-later)
  pyside-setup-everywhere-src-{QT}.tar.xz  PySide6 and Shiboken6 (LGPL-3.0)
  qt*-everywhere-src-{QT}.tar.xz           the Qt {QT} modules shipped with PySide6 (LGPL-3.0)

The files are unmodified copies of the upstream releases. TuneFerry itself is CC0; its source code
is attached to the release as tuneferry-<version>.tar.gz. ffmpeg is not bundled with TuneFerry.
"""


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    out = Path(sys.argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, tarfile.open(out, "w") as tar:
        readme = Path(tmp) / "README.txt"
        readme.write_text(README, encoding="utf-8")
        tar.add(readme, "third-party-sources/README.txt")
        for url in SOURCES:
            name = url.rsplit("/", 1)[1]
            print(f"downloading {url}")
            path = Path(tmp) / name
            with urllib.request.urlopen(url) as resp, open(path, "wb") as f:
                while chunk := resp.read(1 << 20):
                    f.write(chunk)
            tar.add(path, f"third-party-sources/{name}")
            path.unlink()
    print(f"wrote {out} ({out.stat().st_size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
