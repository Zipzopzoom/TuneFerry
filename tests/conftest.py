import shutil
import subprocess
from pathlib import Path

import pytest

FFMPEG = shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not installed")


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path, monkeypatch):
    """Keep profiles and the tag cache out of the real user directories."""
    monkeypatch.setenv("TUNEFERRY_CONFIG_DIR", str(tmp_path / "_config"))
    monkeypatch.setenv("TUNEFERRY_CACHE_DIR", str(tmp_path / "_cache"))
    monkeypatch.setenv("TUNEFERRY_DATA_DIR", str(tmp_path / "_data"))


def make_audio(path: Path, *, codec_args: list[str], rate: int = 44100, sample_fmt: str | None = None, **tags):
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [FFMPEG, "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi",
           "-i", f"sine=frequency=440:duration=0.5:sample_rate={rate}"]
    for key, value in tags.items():
        cmd += ["-metadata", f"{key}={value}"]
    if sample_fmt:
        cmd += ["-sample_fmt", sample_fmt]
    cmd += codec_args + [str(path)]
    subprocess.run(cmd, check=True)
    return path


@pytest.fixture
def library(tmp_path):
    """A small library with mixed formats, tags and folder art."""
    if FFMPEG is None:
        pytest.skip("ffmpeg not installed")
    src = tmp_path / "music"
    album = src / "rips" / "floyd"
    common = dict(artist="Pink Floyd", album_artist="Pink Floyd", album="Meddle", date="1971")
    make_audio(album / "a.flac", codec_args=["-c:a", "flac"], title="One of These Days", track="1/6", **common)
    make_audio(album / "b.flac", codec_args=["-c:a", "flac"], title="A Pillow of Winds", track="2/6", **common)
    (album / "cover.jpg").write_bytes(b"\xff\xd8\xff\xe0fakejpeg")
    (album / "notes.txt").write_text("ignored")
    make_audio(src / "misc" / "song.mp3", codec_args=["-c:a", "libmp3lame", "-b:a", "128k"],
               artist="AC/DC", title="Thunder: Struck?", track="3", album="Live")
    make_audio(src / "misc" / "hires.flac", codec_args=["-c:a", "flac"], rate=96000, sample_fmt="s32",
               artist="Hi Res", title="Loud", album="Big")
    make_audio(src / "misc" / "untagged.ogg", codec_args=["-c:a", "libvorbis"])
    (src / "misc" / "._song.mp3").write_bytes(b"appledouble junk")
    return src
