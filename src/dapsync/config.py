"""Sync profiles: dataclasses plus JSON persistence."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .formats import OUTPUT_FORMATS, SOURCE_FORMATS
from .metadata import parse_tag_filter
from .naming import DEFAULT_TEMPLATE, validate_template
from .paths import user_config_dir

CONVERSION_MODES = {
    "copy": "Never convert, copy every file as-is",
    "unsupported": "Convert only formats the player does not support",
    "all": "Convert everything to the target format",
}

MP3_MODES = {
    "cbr": "CBR (constant bitrate)",
    "vbr": "VBR (variable bitrate, LAME -V preset nearest the bitrate)",
}

DEFAULT_SUPPORTED = ["mp3", "aac", "flac", "ogg", "opus", "wav"]
DEFAULT_EXTRAS = ["cover.jpg", "cover.png", "folder.jpg", "folder.png", "front.jpg", "front.png"]


def split_csv(text: str) -> list[str]:
    """'a, b,,c' -> ['a', 'b', 'c']: how list settings are typed on the command line and in the GUI."""
    return [v.strip() for v in text.split(",") if v.strip()]


@dataclass
class ConversionSettings:
    mode: str = "unsupported"
    target_format: str = "mp3"
    bitrate: int = 320  # kbps, lossy formats only
    mp3_mode: str = "cbr"  # "cbr" or "vbr" (see MP3_MODES)
    supported_formats: list[str] = field(default_factory=lambda: list(DEFAULT_SUPPORTED))
    # Never re-encode a lossy source (mp3 -> opus etc.) if the player can play it.
    avoid_lossy_transcode: bool = True
    # Re-encode lossy files the player supports if their bitrate is above ``bitrate``
    # (overrides avoid_lossy_transcode for those files; costs some quality, saves space).
    reencode_above_bitrate: bool = False
    # Down-convert hi-res audio the player cannot handle (None = no limit).
    max_sample_rate: int | None = None
    max_bit_depth: int | None = None
    # MP3 only: write a minimal ID3 tag (core fields, small cover, ID3v1) that car stereos
    # can read; also rewrites the tags of MP3s that are copied unchanged.
    compact_tags: bool = False

    @classmethod
    def from_dict(cls, data: dict) -> ConversionSettings:
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class Profile:
    name: str = "default"
    source: str = ""
    target: str = ""
    template: str = DEFAULT_TEMPLATE
    conversion: ConversionSettings = field(default_factory=ConversionSettings)
    extras: list[str] = field(default_factory=lambda: list(DEFAULT_EXTRAS))
    exclude: list[str] = field(default_factory=list)
    # Tag filters like "genre=*christmas*": matching tracks are not synced.
    exclude_tags: list[str] = field(default_factory=list)
    delete_orphans: bool = False
    # Leave out tracks that are the only track of their album in the source library.
    skip_singles: bool = False
    ascii_only: bool = False
    max_component_bytes: int = 255
    # Write to a temp file and rename. Disable for MTP/gvfs mounts that cannot rename.
    atomic_writes: bool = True
    workers: int = 0  # 0 = number of CPUs
    ffmpeg: str = ""  # explicit ffmpeg path; empty = search PATH

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> Profile:
        known = {f.name for f in fields(cls)}
        kwargs = {k: v for k, v in data.items() if k in known and k != "conversion"}
        kwargs["conversion"] = ConversionSettings.from_dict(data.get("conversion") or {})
        return cls(**kwargs)

    def validate(self, *, require_paths: bool = True) -> list[str]:
        errors: list[str] = []
        if require_paths:
            if not self.source:
                errors.append("source folder is not set")
            if not self.target:
                errors.append("target folder is not set")
        if self.source and self.target:
            src = Path(self.source).expanduser().resolve()
            dst = Path(self.target).expanduser().resolve()
            if src == dst or src in dst.parents or dst in src.parents:
                errors.append("source and target must not be the same or nested in each other")
        for rule in self.exclude_tags:
            try:
                parse_tag_filter(rule)
            except ValueError as exc:
                errors.append(str(exc))
        if err := validate_template(self.template):
            errors.append(f"template: {err}")
        c = self.conversion
        if c.mode not in CONVERSION_MODES:
            errors.append(f"conversion mode must be one of {', '.join(CONVERSION_MODES)}")
        if c.target_format not in OUTPUT_FORMATS:
            errors.append(f"target format must be one of {', '.join(OUTPUT_FORMATS)}")
        unknown = [f for f in c.supported_formats if f not in SOURCE_FORMATS]
        if unknown:
            errors.append(f"unknown supported formats: {', '.join(unknown)}")
        if not 8 <= int(c.bitrate) <= 512:
            errors.append("bitrate must be between 8 and 512 kbps")
        if c.mp3_mode not in MP3_MODES:
            errors.append(f"mp3 mode must be one of {', '.join(MP3_MODES)}")
        if c.max_bit_depth not in (None, 16, 24):
            errors.append("max bit depth must be 16 or 24")
        if c.max_sample_rate is not None and int(c.max_sample_rate) < 8000:
            errors.append("max sample rate is too low")
        return errors


_NAME_RE = re.compile(r"^[\w][\w .\-]{0,63}$")


class ProfileStore:
    """Profiles saved as individual JSON files in the user config directory."""

    def __init__(self, directory: Path | None = None):
        self.directory = directory or (user_config_dir() / "profiles")

    def _path(self, name: str) -> Path:
        if not _NAME_RE.match(name):
            raise ValueError(f"invalid profile name {name!r} (letters, digits, space, '.', '-', '_')")
        return self.directory / f"{name}.json"

    def names(self) -> list[str]:
        if not self.directory.is_dir():
            return []
        return sorted((p.stem for p in self.directory.glob("*.json")), key=str.casefold)

    def exists(self, name: str) -> bool:
        return self._path(name).is_file()

    def load(self, name: str) -> Profile:
        path = self._path(name)
        if not path.is_file():
            raise KeyError(f"profile {name!r} not found in {self.directory}")
        profile = load_profile_file(path)
        profile.name = name
        return profile

    def save(self, profile: Profile) -> Path:
        path = self._path(profile.name)
        save_profile_file(profile, path)
        return path

    def delete(self, name: str) -> None:
        self._path(name).unlink()


def load_profile_file(path: str | os.PathLike) -> Profile:
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a JSON object")
    data.setdefault("name", path.stem)
    return Profile.from_dict(data)


def save_profile_file(profile: Profile, path: str | os.PathLike) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(profile.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
