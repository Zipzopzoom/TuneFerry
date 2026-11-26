"""Reading tags and stream properties from audio files (via mutagen)."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import unicodedata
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
    # All values of normalised tags that hold more than one (e.g. two genres);
    # ``tags`` keeps only the first, which is what naming templates use.
    multi_values: dict[str, list[str]] = field(default_factory=dict)
    bitrate: int | None = None  # kbps (average for VBR), as reported by mutagen
    channels: int | None = None
    # Bytes that are not audio (embedded cover art, tags, container index): carried over
    # into converted files, so needed for size estimates. Approximate.
    meta_bytes: int = 0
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


def _all_texts(value) -> list[str]:
    if hasattr(value, "text"):  # ID3 frame
        value = value.text
    values = value if isinstance(value, (list, tuple)) else [value]
    out = []
    for v in values:
        if hasattr(v, "value"):  # ASF attribute
            v = v.value
        if v is not None:
            out += [part.strip() for part in str(v).split("\0") if part.strip()]  # APEv2: NUL separated
    return out


def multi_tag_values(raw_tags) -> dict[str, list[str]]:
    """Normalised tag name -> all its values, for tags that have more than one."""
    try:
        items = list(raw_tags.items()) if raw_tags is not None else []
    except (AttributeError, TypeError):
        items = []
    lowered: dict[str, object] = {}
    for key, value in items:
        lowered.setdefault(str(key).lower(), value)
    result: dict[str, list[str]] = {}
    for name, aliases in TAG_ALIASES.items():
        alias = next((a for a in aliases if a in lowered), None)
        if alias is not None:
            values = _all_texts(lowered[alias])
            if len(values) > 1:
                result[name] = values
    return result


# Fields usable in tag filters: the normalised tags, the derived year, and "any".
TAG_FILTER_FIELDS = (*TAG_ALIASES, "year", "any")


# Look-alike characters taggers often use (e.g. "X\u2010Mas" with U+2010 HYPHEN): folded to
# ASCII so a filter typed on a normal keyboard still matches.
_FOLD_CHARS = str.maketrans(
    {**dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d", "-"),
     **dict.fromkeys("\u2018\u2019\u201a\u201b\u2032\u00b4\u0060", "'"),
     **dict.fromkeys("\u201c\u201d\u201e\u201f\u2033", '"')}
)


def _fold(text: str) -> str:
    """Case-, width- and punctuation-insensitive form used for tag filter matching."""
    return unicodedata.normalize("NFKC", text).translate(_FOLD_CHARS).casefold()


def parse_tag_filter(rule: str) -> tuple[str, str]:
    """'genre=*christmas*' -> ('genre', '*christmas*'). Raises ValueError if malformed."""
    name, sep, pattern = rule.partition("=")
    name, pattern = name.strip().lower(), pattern.strip()
    if not sep or not pattern:
        raise ValueError(f"tag filter {rule!r} must look like field=pattern, e.g. genre=*christmas*")
    if name not in TAG_FILTER_FIELDS:
        raise ValueError(f"tag filter {rule!r}: unknown field {name!r} (use one of {', '.join(TAG_FILTER_FIELDS)})")
    return name, pattern


def matching_tag_filter(info: TrackInfo, rules: list[str]) -> str | None:
    """Return the first rule matching the track's tags (case-insensitive glob), or None."""
    import fnmatch

    for rule in rules:
        name, pattern = parse_tag_filter(rule)
        pattern = _fold(pattern)
        names = [n for n in TAG_FILTER_FIELDS if n != "any"] if name == "any" else [name]
        for n in names:
            values = info.multi_values.get(n) or ([info.tags[n]] if info.tags.get(n) not in (None, "") else [])
            if any(fnmatch.fnmatchcase(_fold(str(v)), pattern) for v in values):
                return rule
    return None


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
    bitrate = (getattr(info, "bitrate", 0) or 0) // 1000 or None
    return TrackInfo(
        format=detect_format(audio, path),
        tags=normalize_tags(audio.tags),
        sample_rate=getattr(info, "sample_rate", None) or None,
        bits_per_sample=bits,
        duration=getattr(info, "length", None),
        multi_values=multi_tag_values(audio.tags),
        bitrate=bitrate,
        channels=getattr(info, "channels", None) or None,
        meta_bytes=_meta_bytes(audio, path),
    )


def _meta_bytes(audio, path: Path) -> int:
    """Size of the embedded cover art plus a nominal allowance for text tags.

    Measured directly: inferring it as "file size minus duration x bitrate" is badly off
    for MP4 files whose header states a nominal bitrate below the real one.
    """
    tags_allowance = 4096
    pictures = getattr(audio, "pictures", None)  # FLAC
    if pictures is not None:
        return sum(len(p.data) for p in pictures) + tags_allowance
    kind = type(audio).__name__
    if kind not in ("MP3", "EasyMP3", "MP4", "EasyMP4"):
        return tags_allowance
    try:
        raw = mutagen.File(path)  # the "easy" interface hides pictures
        tags = raw.tags if raw is not None else None
    except Exception:
        return tags_allowance
    if tags is None:
        return tags_allowance
    if hasattr(tags, "getall"):  # ID3
        return sum(len(p.data) for p in tags.getall("APIC")) + tags_allowance
    return sum(len(bytes(c)) for c in tags.get("covr", [])) + tags_allowance  # MP4


class TagCache:
    """Persistent cache of TrackInfo keyed by path, invalidated by size+mtime."""

    VERSION = 4  # 2: bitrate, 3: multi_values, 4: channels + meta_bytes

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
