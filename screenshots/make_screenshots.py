"""Regenerate the README screenshots in this folder.

    cd screenshots && QT_QPA_PLATFORM=offscreen ../.venv/bin/python make_screenshots.py

Runs the real GUI offscreen against a small generated library (needs ffmpeg). Nothing touches
your own profiles or settings: HOME, XDG_CONFIG_HOME and the TuneFerry config/cache/data folders all
point into a temporary directory. The player is a folder whose free space is reported as that of
a 2 GiB card, so the storage meter has something to show.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections import namedtuple
from pathlib import Path

OUT = Path(__file__).resolve().parent
ROOT = OUT.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_SCALE_FACTOR", "1.5")

tmp = Path(tempfile.mkdtemp(prefix="tuneferry-shots-"))
home = tmp / "home"
os.environ.update(
    HOME=str(home),
    XDG_CONFIG_HOME=str(tmp / "xdg"),
    TUNEFERRY_CONFIG_DIR=str(tmp / "config"),
    TUNEFERRY_CACHE_DIR=str(tmp / "cache"),
    TUNEFERRY_DATA_DIR=str(tmp / "data"),
)
library = home / "Music"
player = home / "FiiO M11" / "Music"
player.mkdir(parents=True)

# A 2 GiB card with 500 MiB free (plus whatever this run writes to it).
GIB, MIB = 1024**3, 1024**2
_real_disk_usage = shutil.disk_usage
Usage = namedtuple("Usage", "total used free")


def _fake_disk_usage(path):
    if str(Path(path).resolve()).startswith(str(player.parent)):
        written = sum(f.stat().st_size for f in player.rglob("*") if f.is_file())
        free = 500 * MIB - written
        return Usage(2 * GIB, 2 * GIB - free, free)
    return _real_disk_usage(path)


shutil.disk_usage = _fake_disk_usage


def track(rel, codec, seconds=120, rate=44100, fmt="s16", **tags):
    path = library / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi",
           "-i", f"anoisesrc=d={seconds}:c=pink:r={rate}:a=0.2", "-ac", "2"]
    for key, value in tags.items():
        cmd += ["-metadata", f"{key}={value}"]
    if codec[1] == "alac":
        fmt = fmt + "p"  # the ALAC encoder wants planar samples
    if codec[1] != "libmp3lame":
        cmd += ["-sample_fmt", fmt]
    subprocess.run(cmd + codec + [str(path)], check=True)


def album(folder, artist, name, year, titles, codec, **kw):
    for i, title in enumerate(titles, 1):
        ext = {"alac": "m4a", "libmp3lame": "mp3"}.get(codec[1], "flac")
        track(f"{folder}/{i:02} {title}.{ext}", codec, artist=artist, album_artist=artist, album=name,
              date=year, title=title, track=str(i), **kw)


FLAC, ALAC, MP3 = ["-c:a", "flac"], ["-c:a", "alac"], ["-c:a", "libmp3lame", "-b:a", "320k"]
album("Bill Evans Trio/Sunday at the Village Vanguard", "Bill Evans Trio", "Sunday at the Village Vanguard",
      "1961", ["Gloria's Step", "My Man's Gone Now", "Jade Visions"], ALAC)
album("Nils Frahm/All Melody", "Nils Frahm", "All Melody", "2018", ["Sunson", "A Place", "All Melody"], FLAC,
      rate=192000, fmt="s32")
album("Radiohead/In Rainbows", "Radiohead", "In Rainbows", "2007",
      ["15 Step", "Bodysnatchers", "Nude", "Weird Fishes"], FLAC)
album("Portishead/Dummy", "Portishead", "Dummy", "1994", ["Mysterons", "Sour Times"], MP3)
album("Khruangbin/Con Todo El Mundo", "Khruangbin", "Con Todo El Mundo", "2018",
      ["Como Me Quieres", "Lady and Man"], FLAC, rate=96000, fmt="s32")
track("Singles/Lonely.flac", FLAC, artist="Someone", title="Lonely", album="Alone")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tuneferry.config import Profile, ProfileStore  # noqa: E402
from tuneferry.gui import MainWindow  # noqa: E402

app = QApplication([])
store = ProfileStore()
for name in ("Car", "iPod"):
    store.save(Profile(name=name))
p = Profile(name="FiiO M11 Plus", source="~/Music", target="~/FiiO M11/Music")
c = p.conversion
c.target_format, c.max_sample_rate, c.max_bit_depth = "flac", 96000, 24
c.supported_formats = ["flac", "wav", "mp3", "aac", "ogg", "opus"]
p.exclude, p.exclude_tags, p.skip_singles = ["Podcasts/*", "*live*"], ["genre=*christmas*"], True
store.save(p)


def pump(seconds=0.4):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


for theme in ("light", "dark"):
    QSettings("tuneferry", "tuneferry").setValue("theme", theme)
    w = MainWindow(store, "FiiO M11 Plus")
    w.resize(1180, 780)
    w.show()
    pump()
    w._start(dry_run=True)
    while w.worker is not None:
        pump(0.1)
    for index, page in ((3, "plan"), (1, "conversion"), (0, "library"), (2, "options")):
        w._show_page(index)
        pump()
        w.grab().save(str(OUT / f"{page}-{theme}.png"))
    w.close()
    pump()

print(f"Screenshots written to {OUT}")
shutil.rmtree(tmp, ignore_errors=True)
