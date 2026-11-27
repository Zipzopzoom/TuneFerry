"""Optional download of a ready-made ffmpeg build, only when the user asks for it.

TuneFerry does not ship ffmpeg. Where it is missing, TuneFerry can fetch a pinned static build
directly from the publisher of that build (checked against a known sha256) and keep it in
the user's data folder. The build's license and source code are provided by its publisher.
"""

from __future__ import annotations

import hashlib
import os
import platform
import ssl
import stat
import tempfile
import sys
import threading
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .paths import user_data_dir


class DownloadError(RuntimeError):
    pass


class DownloadCancelled(Exception):
    pass


@dataclass(frozen=True)
class FFmpegSource:
    version: str
    publisher: str
    homepage: str
    url: str
    sha256: str
    member: str  # path of the ffmpeg binary inside the zip
    size_mb: int  # download size
    license: str
    source_code: str  # where the publisher provides the source code

    def describe(self) -> str:
        """What the user agrees to when downloading (shown by the CLI and the GUI)."""
        return (
            f"ffmpeg {self.version} (about {self.size_mb} MB) from {self.publisher}\n"
            f"{self.url}\n"
            f"License: {self.license}. TuneFerry does not include ffmpeg; this build and its "
            f"source code are provided by its publisher: {self.source_code}"
        )


# One pinned build per platform: update URL and sha256 together.
SOURCES: dict[tuple[str, str], FFmpegSource] = {
    ("win32", "x64"): FFmpegSource(
        version="9.1",
        publisher="gyan.dev",
        homepage="https://www.gyan.dev/ffmpeg/builds/",
        url="https://www.gyan.dev/ffmpeg/builds/packages/ffmpeg-9.1-essentials_build.zip",
        sha256="b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd",
        member="ffmpeg-9.1-essentials_build/bin/ffmpeg.exe",
        size_mb=114,
        license="GPL-3.0",
        source_code="https://github.com/FFmpeg/FFmpeg/commit/74e4393595 (see the README.txt of the build)",
    ),
    ("darwin", "arm64"): FFmpegSource(
        version="9.1",
        publisher="Martin Riedl (ffmpeg.martin-riedl.de)",
        homepage="https://ffmpeg.martin-riedl.de/",
        url="https://ffmpeg.martin-riedl.de/download/macos/arm64/1795207104_9.1/ffmpeg.zip",
        sha256="1f66e9a690a7f1c9e60b012379f8869c11818d1797f45b21dbb2f2564ba61ae1",
        member="ffmpeg",
        size_mb=28,
        license="GPL-3.0",
        source_code="https://ffmpeg.martin-riedl.de/",
    ),
}


def _platform_key() -> tuple[str, str]:
    machine = platform.machine().lower()
    return sys.platform, {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(machine, machine)


def download_source() -> FFmpegSource | None:
    """The ffmpeg build TuneFerry can download on this platform (None on Linux: use the package manager)."""
    return SOURCES.get(_platform_key())


def install_dir() -> Path:
    return user_data_dir() / "ffmpeg"


def _binary_path() -> Path:
    return install_dir() / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")


def installed_ffmpeg() -> str | None:
    """Path of an ffmpeg that TuneFerry downloaded earlier, if any."""
    path = _binary_path()
    return str(path) if path.is_file() else None


def _ssl_context() -> ssl.SSLContext:
    try:  # packaged apps carry truststore: use the operating system's certificate store
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        return ssl.create_default_context()


def download_ffmpeg(
    progress: Callable[[int, int], None] | None = None,
    cancel: threading.Event | None = None,
    source: FFmpegSource | None = None,
) -> Path:
    """Download, verify and install ffmpeg; returns the path of the binary.

    ``progress(done_bytes, total_bytes)`` is called while downloading (total may be 0).
    """
    source = source or download_source()
    if source is None:
        raise DownloadError("no ffmpeg download is available for this system; install ffmpeg with its package manager")
    with tempfile.TemporaryFile() as data:
        _fetch(source, data, progress, cancel)
        return _install(source, data)


def _fetch(source: FFmpegSource, data, progress, cancel) -> None:
    digest = hashlib.sha256()
    try:
        from . import __version__

        # Some servers reject Python's default user agent.
        request = urllib.request.Request(source.url, headers={"User-Agent": f"TuneFerry/{__version__}"})
        with urllib.request.urlopen(request, timeout=60, context=_ssl_context()) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            while chunk := resp.read(256 * 1024):
                if cancel is not None and cancel.is_set():
                    raise DownloadCancelled()
                data.write(chunk)
                digest.update(chunk)
                if progress:
                    progress(data.tell(), total)
    except OSError as exc:
        raise DownloadError(f"download failed: {exc}") from exc
    if digest.hexdigest() != source.sha256:
        raise DownloadError("the downloaded file does not match the expected checksum; nothing was installed")
    data.seek(0)


def _install(source: FFmpegSource, data) -> Path:
    target = _binary_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".part")
    try:
        with zipfile.ZipFile(data) as zf:
            tmp.write_bytes(zf.read(source.member))
            license_name = str(Path(source.member).parent.parent / "LICENSE")
            if license_name in zf.namelist():
                (target.parent / "LICENSE.txt").write_bytes(zf.read(license_name))
    except (zipfile.BadZipFile, KeyError) as exc:
        tmp.unlink(missing_ok=True)
        raise DownloadError(f"unexpected download contents: {exc}") from exc
    tmp.chmod(tmp.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    os.replace(tmp, target)
    (target.parent / "SOURCE.txt").write_text(
        f"ffmpeg {source.version}, downloaded by TuneFerry from {source.url}\n"
        f"Publisher: {source.publisher} ({source.homepage})\n"
        f"License: {source.license}\nSource code: {source.source_code}\n",
        encoding="utf-8",
    )
    return target
