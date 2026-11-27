# PyInstaller spec for the TuneFerry Windows and macOS apps. Run it through build.py, which
# provides the icon, the version and Python's license file via environment variables.
# ffmpeg is not bundled: the app offers to download it from its publisher when missing.
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

HERE = Path(SPECPATH)  # noqa: F821 (defined by PyInstaller)
ROOT = HERE.parent.parent
VERSION = os.environ["TUNEFERRY_VERSION"]
PYTHON_LICENSE = os.environ["TUNEFERRY_PYTHON_LICENSE"]
ICON = os.environ.get("TUNEFERRY_ICON") or None
APP_ID = "io.github.zipzopzoom.TuneFerry"

licenses = [(str(ROOT / "LICENSE"), "licenses")]
licenses += [(str(p), "licenses") for p in sorted((ROOT / "packaging" / "licenses").glob("*.txt"))]
licenses += [(PYTHON_LICENSE, "licenses/Python")]

a = Analysis(  # noqa: F821
    [str(HERE / "tuneferry_gui.py")],
    datas=collect_data_files("tuneferry") + licenses,
    hiddenimports=["truststore"],  # system certificate store for the ffmpeg download
    # The GUI only uses QtCore, QtGui and QtWidgets; keep the rest of Qt out of the bundle.
    excludes=["tkinter"] + [f"PySide6.{m}" for m in (
        "QtNetwork", "QtQml", "QtQuick", "QtQuickWidgets", "QtSql", "QtTest", "QtDBus", "QtOpenGL",
        "QtOpenGLWidgets", "QtPrintSupport", "QtConcurrent", "QtXml", "QtHelp", "QtDesigner", "QtUiTools",
        "QtMultimedia", "QtNetworkAuth", "QtSvg", "QtSvgWidgets",
    )],
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="TuneFerry",
    console=False,
    icon=ICON,
)
coll = COLLECT(exe, a.binaries, a.datas, name="TuneFerry")  # noqa: F821

if sys.platform == "darwin":
    app = BUNDLE(  # noqa: F821
        coll,
        name="TuneFerry.app",
        icon=ICON,
        bundle_identifier=APP_ID,
        version=VERSION,
        info_plist={
            "CFBundleDisplayName": "TuneFerry",
            "CFBundleShortVersionString": VERSION,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "14.0",  # PySide6 6.12 wheels need macOS 14
        },
    )
