"""Target path templates and filesystem-safe name sanitising.

Template syntax
---------------
``{field}`` or ``{field:spec}``
    Insert a tag value. ``spec`` is a Python format spec, e.g. ``{track:02}``.
``[ ... ]``
    Optional section: dropped entirely if any field inside it is empty.
    Example: ``[{discmulti}-]{track:02}`` -> ``2-05`` or just ``05``.
``/``
    Directory separator (always forward slash, on every OS).
``\\[ \\] \\{ \\}``
    Literal brackets/braces.

Missing fields outside optional sections fall back to "Unknown Artist" etc.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import PurePosixPath

DEFAULT_TEMPLATE = "{albumartist}/[{year} - ]{album}/[{discmulti}-][{track:02} ]{title}"

TEMPLATE_PRESETS: dict[str, str] = {
    "Artist / Year - Album / 01 Title": DEFAULT_TEMPLATE,
    "Artist / Album / 01 Title": "{albumartist}/{album}/[{discmulti}-][{track:02} ]{title}",
    "Artist - Album / 01 - Title": "{albumartist} - {album}/[{discmulti}-][{track:02} - ]{title}",
    "Genre / Artist / Album / 01 Title": "{genre}/{albumartist}/{album}/[{discmulti}-][{track:02} ]{title}",
    "Artist / 01 Title (no album folder)": "{albumartist}/[{track:02} ]{title}",
    "Flat: Artist - Title": "{artist} - {title}",
    "Keep source structure": "{source_path}",
}

FIELDS: dict[str, str] = {
    "artist": "Track artist",
    "albumartist": "Album artist (falls back to artist)",
    "album": "Album title",
    "title": "Track title (falls back to file name)",
    "track": "Track number (int)",
    "tracktotal": "Number of tracks (int)",
    "disc": "Disc number (int)",
    "disctotal": "Number of discs (int)",
    "discmulti": "Disc number, only for multi-disc releases",
    "year": "Four-digit year",
    "date": "Full date tag",
    "genre": "Genre",
    "composer": "Composer",
    "filename": "Source file name without extension",
    "source_dir": "Source directory relative to the library root",
    "source_path": "Source path relative to the root, without extension",
    "format": "Output format name (mp3, flac, ...)",
}

# Fields whose values legitimately contain "/" separators.
PATH_FIELDS = frozenset({"source_dir", "source_path"})

FALLBACKS: dict[str, str | int] = {
    "artist": "Unknown Artist",
    "albumartist": "Unknown Artist",
    "album": "Unknown Album",
    "genre": "Unknown Genre",
    "composer": "Unknown Composer",
    "year": "Unknown Year",
    "track": 0,
    "disc": 0,
}

SAMPLE_VALUES: dict[str, str | int] = {
    "artist": "Pink Floyd",
    "albumartist": "Pink Floyd",
    "album": "The Dark Side of the Moon",
    "title": "Time",
    "track": 4,
    "tracktotal": 10,
    "disc": 1,
    "disctotal": 1,
    "year": "1973",
    "date": "1973-03-01",
    "genre": "Progressive Rock",
    "composer": "Roger Waters",
    "filename": "04 - Time",
    "source_dir": "Pink Floyd/1973 - The Dark Side of the Moon",
    "source_path": "Pink Floyd/1973 - The Dark Side of the Moon/04 - Time",
    "format": "mp3",
}

# Characters that are illegal on FAT32/exFAT/NTFS (and therefore most DAPs).
_REPLACEMENTS = {
    "/": "-",
    "\\": "-",
    ":": "-",
    "*": "_",
    "?": "",
    '"': "'",
    "<": "(",
    ">": ")",
    "|": "-",
}
_ILLEGAL_RE = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|]')
_WINDOWS_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}
)
_FIELD_RE = re.compile(r"\{(\w+)(?::([^{}]*))?\}")


class TemplateError(ValueError):
    pass


def _replace_illegal(text: str) -> str:
    text = text.replace(": ", " - ")
    return _ILLEGAL_RE.sub(lambda m: _REPLACEMENTS.get(m.group(0), ""), text)


def _truncate_utf8(text: str, max_bytes: int) -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    return encoded[:max_bytes].decode("utf-8", errors="ignore").rstrip()


def sanitize_component(name: str, *, ascii_only: bool = False, max_bytes: int = 255) -> str:
    """Make a single path component safe for FAT32/exFAT/NTFS/HFS+/ext4."""
    name = unicodedata.normalize("NFC", name)
    if ascii_only:
        name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    name = _replace_illegal(name)
    name = re.sub(r"\s+", " ", name).strip()
    name = name.rstrip(". ")  # Windows strips trailing dots/spaces silently
    if name.split(".")[0].upper() in _WINDOWS_RESERVED:
        name = "_" + name
    name = _truncate_utf8(name, max_bytes).rstrip(". ")
    return name


def _format_value(value: str | int, spec: str | None) -> str:
    """Apply a format spec; numeric strings are treated as ints, and a spec that
    does not fit the value (e.g. ``02`` applied to "Unknown Year") is ignored."""
    if not spec:
        return str(value)
    if isinstance(value, str) and value.isdigit():
        try:
            return format(int(value), spec)
        except (ValueError, TypeError):
            pass
    try:
        return format(value, spec)
    except (ValueError, TypeError):
        return str(value)


def _clean_value(name: str, value: str | int) -> str | int:
    if isinstance(value, int) or name in PATH_FIELDS:
        return value
    return _replace_illegal(value)


def _render(template: str, pos: int, values: dict, in_section: bool) -> tuple[str, bool, int]:
    out: list[str] = []
    missing = False
    n = len(template)
    while pos < n:
        ch = template[pos]
        if ch == "\\" and pos + 1 < n:
            out.append(template[pos + 1])
            pos += 2
        elif ch == "[":
            text, sub_missing, pos = _render(template, pos + 1, values, True)
            if not sub_missing:
                out.append(text)
        elif ch == "]":
            if not in_section:
                raise TemplateError(f"unmatched ']' at position {pos}")
            return "".join(out), missing, pos + 1
        elif ch == "{":
            m = _FIELD_RE.match(template, pos)
            if not m:
                raise TemplateError(f"malformed field at position {pos}")
            name, spec = m.group(1), m.group(2)
            if name not in FIELDS:
                raise TemplateError(f"unknown field {{{name}}}; known fields: {', '.join(FIELDS)}")
            value = values.get(name)
            if value is None or value == "":
                missing = True
                value = FALLBACKS.get(name, "")
            if not in_section or not missing:
                out.append(_format_value(_clean_value(name, value), spec))
            pos = m.end()
        elif ch == "}":
            raise TemplateError(f"unmatched '}}' at position {pos}")
        else:
            out.append(ch)
            pos += 1
    if in_section:
        raise TemplateError("unclosed '[' in template")
    return "".join(out), missing, pos


def render_template(
    template: str,
    values: dict,
    extension: str = "",
    *,
    ascii_only: bool = False,
    max_component_bytes: int = 255,
) -> str:
    """Render ``template`` into a sanitised, relative POSIX path (with extension)."""
    if not template.strip():
        raise TemplateError("template is empty")
    rendered, _, _ = _render(template, 0, values, False)
    parts = [
        sanitize_component(p, ascii_only=ascii_only, max_bytes=max_component_bytes)
        for p in rendered.replace("\\", "/").split("/")
    ]
    parts = [p for p in parts if p and p not in (".", "..")]
    if not parts:
        parts = [sanitize_component(str(values.get("filename") or "track"), ascii_only=ascii_only)]
    ext = extension.lower()
    stem = _truncate_utf8(parts[-1], max_component_bytes - len(ext.encode())).rstrip(". ") or "track"
    parts[-1] = stem + ext
    return str(PurePosixPath(*parts))


def build_values(tags: dict, source_rel: PurePosixPath, out_format: str) -> dict:
    """Combine normalised tags with path-derived fields."""
    values = dict(tags)
    values.setdefault("title", source_rel.stem)
    if not values.get("albumartist") and values.get("artist"):
        values["albumartist"] = values["artist"]
    disc, disctotal = values.get("disc"), values.get("disctotal")
    if disc and ((disctotal and disctotal > 1) or disc > 1):
        values["discmulti"] = disc
    values["filename"] = source_rel.stem
    parent = source_rel.parent
    values["source_dir"] = "" if str(parent) == "." else str(parent)
    values["source_path"] = str(source_rel.with_suffix(""))
    values["format"] = out_format
    return values


def validate_template(template: str) -> str | None:
    """Return an error message, or None if the template is valid."""
    try:
        render_template(template, SAMPLE_VALUES, ".mp3")
    except TemplateError as exc:
        return str(exc)
    for m in _FIELD_RE.finditer(template):
        name, spec = m.group(1), m.group(2)
        if spec:
            try:
                format(SAMPLE_VALUES[name], spec)
            except (ValueError, TypeError):
                return f"format spec {spec!r} is not valid for field {{{name}}}"
    return None
