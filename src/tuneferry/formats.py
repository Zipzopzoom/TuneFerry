"""Audio format definitions and ffmpeg discovery."""

from __future__ import annotations

import functools
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass

from .ffmpeg_download import installed_ffmpeg

# File extension -> source format name. Ambiguous containers (.m4a, .ogg) are
# refined after inspecting the file (see metadata.detect_format).
EXTENSION_FORMATS: dict[str, str] = {
    ".mp3": "mp3",
    ".flac": "flac",
    ".m4a": "aac",
    ".m4b": "aac",
    ".mp4": "aac",
    ".aac": "aac",
    ".ogg": "ogg",
    ".oga": "ogg",
    ".opus": "opus",
    ".wav": "wav",
    ".aif": "aiff",
    ".aiff": "aiff",
    ".aifc": "aiff",
    ".wma": "wma",
    ".ape": "ape",
    ".wv": "wavpack",
    ".dsf": "dsd",
    ".dff": "dsd",
    ".mpc": "mpc",
}

# Every format name we may encounter in a library, and whether it is lossless.
SOURCE_FORMATS: dict[str, bool] = {
    "mp3": False,
    "aac": False,
    "ogg": False,
    "opus": False,
    "wma": False,
    "mpc": False,
    "flac": True,
    "alac": True,
    "wav": True,
    "aiff": True,
    "ape": True,
    "wavpack": True,
    "dsd": True,
}


def is_lossless(fmt: str) -> bool:
    return SOURCE_FORMATS.get(fmt, False)


@dataclass(frozen=True)
class OutputFormat:
    name: str
    extension: str
    lossless: bool
    encoders: tuple[str, ...]  # ffmpeg encoders in order of preference
    muxer: str  # ffmpeg -f value
    ffmpeg_cover: bool  # ffmpeg can embed attached pictures in this container
    description: str
    max_bitrate: int = 0  # kbps ceiling accepted by the encoder (0 = lossless/not applicable)


OUTPUT_FORMATS: dict[str, OutputFormat] = {
    f.name: f
    for f in (
        OutputFormat("mp3", ".mp3", False, ("libmp3lame",), "mp3", True, "MP3 (LAME)", 320),
        OutputFormat("aac", ".m4a", False, ("libfdk_aac", "aac"), "ipod", True, "AAC in M4A", 320),
        OutputFormat("ogg", ".ogg", False, ("libvorbis",), "ogg", False, "Ogg Vorbis", 256),
        OutputFormat("opus", ".opus", False, ("libopus",), "ogg", False, "Opus", 256),
        OutputFormat("flac", ".flac", True, ("flac",), "flac", True, "FLAC"),
        OutputFormat("alac", ".m4a", True, ("alac",), "ipod", True, "Apple Lossless in M4A"),
        OutputFormat("wav", ".wav", True, ("pcm_s16le", "pcm_s24le"), "wav", False, "WAV (PCM)"),
        OutputFormat("aiff", ".aiff", True, ("pcm_s16be", "pcm_s24be"), "aiff", False, "AIFF (PCM)"),
    )
}

LOSSY_MAX_SAMPLE_RATE = 48000


class FFmpegNotFound(RuntimeError):
    pass


def find_ffmpeg(explicit: str | None = None) -> str | None:
    """Locate ffmpeg: explicit path, $TUNEFERRY_FFMPEG, $PATH, then a copy TuneFerry downloaded."""
    for candidate in (explicit, os.environ.get("TUNEFERRY_FFMPEG")):
        if candidate:
            resolved = shutil.which(candidate)
            if resolved:
                return resolved
            if os.path.isfile(candidate):
                return candidate
    return shutil.which("ffmpeg") or installed_ffmpeg()


def subprocess_flags() -> dict:
    """Keep ffmpeg from flashing a console window when run from the Windows GUI."""
    if sys.platform == "win32":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


@functools.lru_cache(maxsize=8)
def available_encoders(ffmpeg: str) -> frozenset[str]:
    try:
        out = subprocess.run(
            [ffmpeg, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=30,
            **subprocess_flags(),
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return frozenset()
    return frozenset(m.group(1) for m in re.finditer(r"^\s*A\S*\s+(\S+)", out, re.MULTILINE))


def pick_encoder(fmt: OutputFormat, ffmpeg: str, bit_depth: int | None = None) -> str | None:
    """Return the best available ffmpeg encoder for ``fmt``."""
    encoders = available_encoders(ffmpeg)
    if fmt.name in ("wav", "aiff"):
        name = fmt.encoders[1] if (bit_depth or 16) > 16 else fmt.encoders[0]
        return name if name in encoders else None
    for name in fmt.encoders:
        if name in encoders:
            return name
    return None
