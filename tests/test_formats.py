import hashlib
import sys
import zipfile
from dataclasses import replace

import pytest

from tuneferry import ffmpeg_download, formats
from tuneferry.ffmpeg_download import DownloadError, FFmpegSource, download_ffmpeg, installed_ffmpeg


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("TUNEFERRY_DATA_DIR", str(tmp_path / "data"))
    return tmp_path / "data"


@pytest.fixture
def fake_source(tmp_path):
    archive = tmp_path / "ffmpeg-build.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("build/bin/ffmpeg", b"#!/bin/sh\necho fake\n")
        zf.writestr("build/LICENSE", "GPL text")
    return FFmpegSource(
        version="9.9", publisher="test", homepage="https://example.invalid/", url=archive.as_uri(),
        sha256=hashlib.sha256(archive.read_bytes()).hexdigest(), member="build/bin/ffmpeg",
        size_mb=1, license="GPL-3.0", source_code="https://example.invalid/src",
    )


def test_download_installs_verified_binary(data_dir, fake_source):
    seen = []
    path = download_ffmpeg(progress=lambda done, total: seen.append(done), source=fake_source)
    assert path.read_bytes().startswith(b"#!/bin/sh")
    assert installed_ffmpeg() == str(path)
    assert (path.parent / "LICENSE.txt").read_text() == "GPL text"
    assert "Source code: https://example.invalid/src" in (path.parent / "SOURCE.txt").read_text()
    assert seen and seen[-1] > 0


def test_checksum_mismatch_installs_nothing(data_dir, fake_source):
    with pytest.raises(DownloadError, match="checksum"):
        download_ffmpeg(source=replace(fake_source, sha256="0" * 64))
    assert installed_ffmpeg() is None


def test_downloaded_ffmpeg_is_used_when_path_has_none(data_dir, fake_source, tmp_path, monkeypatch):
    monkeypatch.delenv("TUNEFERRY_FFMPEG", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert formats.find_ffmpeg() is None
    path = download_ffmpeg(source=fake_source)
    assert formats.find_ffmpeg() == str(path)


def test_download_offered_only_where_a_build_is_pinned(monkeypatch):
    monkeypatch.setattr(ffmpeg_download, "_platform_key", lambda: ("win32", "x64"))
    assert ffmpeg_download.download_source().url.endswith(".zip")
    monkeypatch.setattr(ffmpeg_download, "_platform_key", lambda: ("linux", "x64"))
    assert ffmpeg_download.download_source() is None


@pytest.mark.skipif(sys.platform == "win32", reason="unix file modes")
def test_downloaded_binary_is_executable(data_dir, fake_source):
    import os

    assert os.access(download_ffmpeg(source=fake_source), os.X_OK)
