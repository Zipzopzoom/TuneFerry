"""Reading tags and stream properties from audio files (via mutagen)."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path

import mutagen

from .formats import EXTENSION_FORMATS
from .paths import user_cache_dir

log = logging.getLogger(__name__)

# Normalised tag name -> lowercase keys used by the various tag systems
# (EasyID3/EasyMP4 names, Vorbis comments, APEv2, ASF and raw ID3 frame IDs).
TAG_ALIASES: dict[str, tuple[str, ...]] = {
    "artist": ("artist", "author", "tpe1"),
    "albumartist": ("albumartist", "album artist", "album_artist", "wm/albumartist", "tpe2"),
    "album": ("album", "wm/albumtitle", "talb"),
    "title": ("title", "tit2"),
    "track": ("tracknumber", "track", "wm/tracknumber", "trck"),
    "tracktotal": ("tracktotal", "totaltracks"),
    "disc": ("discnumber", "disc", "wm/partofset", "tpos"),
    "disctotal": ("disctotal", "totaldiscs"),
    "date": ("date", "year", "wm/year", "tdrc", "tyer"),
    "genre": ("genre", "wm/genre", "tcon"),
    "composer": ("composer", "wm/composer", "tcom"),
}


@dataclass
class TrackInfo:
    format: str
    tags: dict[str, str | int] = field(default_factory=dict)
    sample_rate: int | None = None
    bits_per_sample: int | None = None
    duration: float | None = None
    bitrate: int | None = None  # kbps (average for VBR), as reported by mutagen
    error: str | None = None

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict) -> TrackInfo:
        return cls(**data)


def _first_text(value) -> str | None:
    if hasattr(value, "text"):  # ID3 frame
        value = value.text
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    if value is None:
        return None
    if hasattr(value, "value"):  # ASF attribute
        value = value.value
    text = str(value).split("\0")[0].strip()  # APEv2 multi-values are NUL separated
    return text or None


def _split_number(text: str | None) -> tuple[int | None, int | None]:
    """Parse "3", "03", "3/12" -> (3, None) / (3, 12)."""
    if not text:
        return None, None
    m = re.match(r"\s*(\d+)\s*(?:/\s*(\d+))?", text)
    if not m:
        return None, None
    return int(m.group(1)), (int(m.group(2)) if m.group(2) else None)


def normalize_tags(raw_tags) -> dict[str, str | int]:
    lowered: dict[str, str] = {}
    if raw_tags is not None:
        try:
            items = list(raw_tags.items())
        except (AttributeError, TypeError):
            items = []
        for key, value in items:
            key = str(key).lower()
            if key not in lowered:
                text = _first_text(value)
                if text is not None:
                    lowered[key] = text

    tags: dict[str, str | int] = {}
    for name, aliases in TAG_ALIASES.items():
        for alias in aliases:
            if alias in lowered:
                tags[name] = lowered[alias]
                break

    for num, total in (("track", "tracktotal"), ("disc", "disctotal")):
        n, t = _split_number(tags.get(num))  # type: ignore[arg-type]
        tags.pop(num, None)
        if n is not None:
            tags[num] = n
        explicit_total, _ = _split_number(tags.get(total))  # type: ignore[arg-type]
        tags.pop(total, None)
        if explicit_total or t:
            tags[total] = explicit_total or t  # type: ignore[assignment]

    date = tags.get("date")
    if isinstance(date, str):
        m = re.search(r"\d{4}", date)
        if m:
            tags["year"] = m.group(0)
    return tags


def detect_format(audio, path: Path) -> str:
    ext_fmt = EXTENSION_FORMATS.get(path.suffix.lower(), path.suffix.lower().lstrip("."))
    if audio is None:
        return ext_fmt
    kind = type(audio).__name__
    if kind in ("MP4", "EasyMP4"):
        codec = str(getattr(audio.info, "codec", "") or "")
        return "alac" if codec.startswith("alac") else "aac"
    return {
        "OggOpus": "opus",
        "OggVorbis": "ogg",
        "OggFLAC": "flac",
        "FLAC": "flac",
        "MP3": "mp3",
        "EasyMP3": "mp3",
        "WavPack": "wavpack",
        "MonkeysAudio": "ape",
        "Musepack": "mpc",
        "ASF": "wma",
        "DSF": "dsd",
        "DSDIFF": "dsd",
        "WAVE": "wav",
        "AIFF": "aiff",
    }.get(kind, ext_fmt)


def read_track_info(path: Path) -> TrackInfo:
    try:
        audio = mutagen.File(path, easy=True)
    except Exception as exc:  # mutagen raises many different error types
        log.debug("cannot read tags of %s: %s", path, exc)
        return TrackInfo(format=detect_format(None, path), error=str(exc))
    if audio is None:
        return TrackInfo(format=detect_format(None, path), error="unrecognised file")
    info = getattr(audio, "info", None)
    bits = getattr(info, "bits_per_sample", None) or None
    return TrackInfo(
        format=detect_format(audio, path),
        tags=normalize_tags(audio.tags),
        sample_rate=getattr(info, "sample_rate", None) or None,
        bits_per_sample=bits,
        duration=getattr(info, "length", None),
        bitrate=(getattr(info, "bitrate", 0) or 0) // 1000 or None,
    )


class TagCache:
    """Persistent cache of TrackInfo keyed by path, invalidated by size+mtime."""

    VERSION = 2  # 2: TrackInfo.bitrate

    def __init__(self, path: Path | None = None):
        self.path = path or (user_cache_dir() / "tagcache.json")
        self._data: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._dirty = False
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if raw.get("version") == self.VERSION:
                self._data = raw.get("entries", {})
        except (OSError, ValueError):
            pass

    def get(self, path: Path, st: os.stat_result) -> TrackInfo:
        key = str(path)
        with self._lock:
            entry = self._data.get(key)
        if entry and entry.get("size") == st.st_size and entry.get("mtime_ns") == st.st_mtime_ns:
            try:
                return TrackInfo.from_json(entry["info"])
            except (KeyError, TypeError):
                pass
        info = read_track_info(path)
        with self._lock:
            self._data[key] = {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "info": info.to_json()}
            self._dirty = True
        return info

    def prune(self, root: Path, keep: set[str]) -> None:
        """Forget entries below ``root`` that were not seen in the latest scan."""
        prefix = os.path.join(str(root), "")
        with self._lock:
            for key in [k for k in self._data if k.startswith(prefix) and k not in keep]:
                del self._data[key]
                self._dirty = True

    def save(self) -> None:
        if not self._dirty:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            with self._lock:
                payload = json.dumps({"version": self.VERSION, "entries": self._data})
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, self.path)
            self._dirty = False
        except OSError as exc:
            log.warning("could not write tag cache %s: %s", self.path, exc)
