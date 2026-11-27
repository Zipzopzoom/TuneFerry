#!/usr/bin/env python3
"""Build the packaged TuneFerry app (Windows .exe in a zip, or macOS .app in a zip).

Requirements in the running Python: tuneferry (installed) and packaging/pyinstaller/requirements.txt.

    python packaging/pyinstaller/build.py

The result lands in dist/ as TuneFerry-<version>-<platform>.zip. Before archiving, the built app
runs its self-check (GUI can be created, licenses present, ffmpeg download available).
ffmpeg is not bundled; the app offers to download it from its publisher when it is missing.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import os
import platform
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
WORK = ROOT / "build" / "pyinstaller"


def platform_tag() -> str:
    machine = platform.machine().lower()
    arch = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(machine, machine)
    name = {"win32": "windows", "darwin": "macos"}.get(sys.platform, sys.platform)
    return f"{name}-{arch}"


def python_license() -> Path:
    """Python's LICENSE.txt (PSF license plus its third-party notices), which must ship with it."""
    for candidate in (Path(sys.base_prefix) / "LICENSE.txt", Path(sysconfig.get_paths()["stdlib"]) / "LICENSE.txt"):
        if candidate.is_file():
            return candidate
    raise SystemExit("could not find Python's LICENSE.txt")


def render_icon() -> Path:
    """SVG -> 1024 px PNG; PyInstaller turns it into .ico / .icns (needs pillow)."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    app = QGuiApplication.instance() or QGuiApplication([])  # needed for rendering
    image = QImage(1024, 1024, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    QSvgRenderer(str(ROOT / "data" / "icons" / "tuneferry.svg")).render(painter)
    painter.end()
    app.processEvents()
    out = WORK / "icon.png"
    if not image.save(str(out)):
        raise SystemExit("could not render the icon")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.parse_args()

    version = importlib.metadata.version("tuneferry")
    WORK.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, TUNEFERRY_VERSION=version, TUNEFERRY_PYTHON_LICENSE=str(python_license()),
               TUNEFERRY_ICON=str(render_icon()))

    distpath = WORK / "dist"
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", str(HERE / "tuneferry.spec"), "--noconfirm", "--clean",
         "--distpath", str(distpath), "--workpath", str(WORK / "work")],
        check=True, env=env,
    )

    if sys.platform == "darwin":
        built, binary = distpath / "TuneFerry.app", distpath / "TuneFerry.app/Contents/MacOS/TuneFerry"
        # No Apple Developer ID: sign ad hoc, which Apple Silicon requires to run at all.
        subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(built)], check=True)
        subprocess.run(["codesign", "--verify", "--deep", "--strict", str(built)], check=True)
    else:
        built = distpath / "TuneFerry"
        binary = built / ("TuneFerry.exe" if sys.platform == "win32" else "TuneFerry")

    report = WORK / "smoke-test.txt"
    code = subprocess.run([str(binary), "--smoke-test", str(report)], timeout=300).returncode
    print(report.read_text(encoding="utf-8") if report.exists() else "(no smoke test report)")
    if code != 0:
        crash = report.with_name(report.name + ".crash")
        if crash.exists() and crash.read_text(encoding="utf-8", errors="replace").strip():
            print("crash report:\n" + crash.read_text(encoding="utf-8", errors="replace"))
        raise SystemExit(f"smoke test failed (exit code {code:#x})")

    out = ROOT / "dist" / f"TuneFerry-{version}-{platform_tag()}.zip"
    out.parent.mkdir(exist_ok=True)
    out.unlink(missing_ok=True)
    if sys.platform == "darwin":  # ditto keeps the symlinks and signature of the .app intact
        subprocess.run(["ditto", "-c", "-k", "--keepParent", str(built), str(out)], check=True)
    else:
        shutil.make_archive(str(out.with_suffix("")), "zip", root_dir=distpath, base_dir=built.name)
    print(f"built {out}")


if __name__ == "__main__":
    main()
