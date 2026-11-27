"""Entry point of the packaged (PyInstaller) TuneFerry app for Windows and macOS."""

import os
import sys


def smoke_test(report: str) -> int:
    """Check the built app: the GUI can be created, the licenses are bundled, and the ffmpeg
    download is set up (pinned build for this platform, system certificate store).

    The release workflow runs the app with ``--smoke-test REPORT``. A windowed app has no
    console, so the result is written to the REPORT file as well as given as exit code.
    """
    import faulthandler
    import tempfile
    import traceback
    from pathlib import Path

    # A crash (e.g. an access violation on Windows) leaves its stack trace here.
    crash_log = open(report + ".crash", "w", encoding="utf-8")  # noqa: SIM115 (open until exit)
    faulthandler.enable(crash_log, all_threads=True)

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    for var in ("TUNEFERRY_CONFIG_DIR", "TUNEFERRY_CACHE_DIR", "TUNEFERRY_DATA_DIR"):
        os.environ[var] = tempfile.mkdtemp()
    lines, ok = [], False
    try:
        from PySide6.QtWidgets import QApplication

        from tuneferry import __version__, ffmpeg_download
        from tuneferry.config import ProfileStore
        from tuneferry.gui import MainWindow

        lines.append(f"version: {__version__}")
        licenses = sorted(p.name for p in (Path(sys._MEIPASS) / "licenses").rglob("*") if p.is_file())
        lines.append(f"licenses: {', '.join(licenses)}")
        source = ffmpeg_download.download_source()
        lines.append(f"ffmpeg download: {source.url if source else None}")
        context = ffmpeg_download._ssl_context()
        lines.append(f"TLS context: {type(context).__module__}.{type(context).__name__}")
        from PySide6.QtCore import QEvent

        app = QApplication([sys.argv[0]])
        window = MainWindow(ProfileStore())
        app.processEvents()
        lines.append("GUI created")
        # Shut Qt down in order: exiting with live windows can crash while the DLLs unload.
        window.close()
        window.deleteLater()
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
        del window
        lines.append("GUI closed")
        needed = {"LICENSE", "THIRD-PARTY-NOTICES.txt", "LGPL-3.0.txt", "GPL-2.0.txt", "LICENSE.txt"}
        missing = needed - set(licenses)
        if missing:
            lines.append(f"missing license files: {', '.join(sorted(missing))}")
        download_ready = source is not None or sys.platform not in ("win32", "darwin")
        ok = not missing and download_ready and "truststore" in type(context).__module__
    except Exception:
        lines.append(traceback.format_exc())
    with open(report, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + ("\nOK\n" if ok else "\nFAILED\n"))
    return 0 if ok else 1

if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--smoke-test":
        os._exit(smoke_test(sys.argv[2]))  # skip Qt teardown of background threads
    from tuneferry.gui import main

    sys.exit(main())
