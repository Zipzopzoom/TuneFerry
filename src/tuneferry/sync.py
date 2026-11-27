"""Planning and executing a sync from a source library to a target device."""

from __future__ import annotations

import errno
import fnmatch
import itertools
import json
import logging
import os
import queue
import shutil
import stat
import tempfile
import threading
import time
import uuid
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path, PurePosixPath
from typing import Callable, NamedTuple

from .config import ConversionSettings, Profile
from .converter import (
    Cancelled,
    ConversionError,
    ConversionJob,
    capped_sample_rate,
    convert,
    extract_cover,
    write_compact_id3,
)
from .formats import EXTENSION_FORMATS, LOSSY_MAX_SAMPLE_RATE, OUTPUT_FORMATS, find_ffmpeg, is_lossless, pick_encoder
from .metadata import TagCache, TrackInfo, matching_tag_filter, read_track_info
from .space import SpaceEstimate, estimate_output_size, estimate_space
from .naming import TemplateError, build_values, render_template, sanitize_component
from .paths import user_cache_dir

log = logging.getLogger(__name__)

DSD_DEFAULT_MAX_RATE = 176400
# Lossy sources up to this much above the target bitrate are not re-encoded: VBR averages
# and container overhead vary a little, and re-encoding to save a few % only loses quality.
BITRATE_TOLERANCE = 1.10
MANIFEST_SAVE_EVERY = 20
WRITE_SLOTS = 2  # parallel writes to the target; slow flash media get slower with more
STAGING_MAX_AGE = 24 * 3600  # seconds; staging folders left behind by a crash are removed after this


class SyncError(RuntimeError):
    """A problem that prevents the sync from starting."""


class InsufficientSpace(SyncError):
    """The target clearly does not have room for the planned transfers."""


class ActionKind(str, Enum):
    COPY = "copy"
    CONVERT = "convert"
    SKIP = "skip"
    DELETE = "delete"


class Cause(str, Enum):
    """Why plan_conversion copies or converts a track."""

    COPY_MODE = "copy mode"
    SUPPORTED = "supported format"
    ALREADY_TARGET_FORMAT = "already target format"
    LOSSY_KEPT = "lossy source, not re-encoded"
    TOO_HIRES = "exceeds player limits"
    OVER_BITRATE = "above the bitrate"
    UNSUPPORTED = "format not supported"
    CONVERT_ALL = "converting everything"


class TargetState(str, Enum):
    """What is at the target path now, and therefore whether the file is written."""

    NEW = "new"
    FORCED = "forced"
    SOURCE_CHANGED = "source changed"
    SETTINGS_CHANGED = "conversion settings changed"
    FOREIGN = "already on target"  # a file tuneferry did not write: never overwritten
    UP_TO_DATE = "up to date"


@dataclass
class Action:
    kind: ActionKind
    target_rel: str
    source: Path | None = None
    source_rel: str = ""
    reason: str = ""  # why the track is copied, converted or left out, in words
    job: ConversionJob | None = None
    tags: dict = field(default_factory=dict)
    size: int = 0
    mtime_ns: int = 0
    est_size: int = 0  # expected size of the written file (exact for copies)
    est_uncertainty: float = 0.0  # relative
    existing_size: int | None = None  # size of the file currently at the target path
    # What the source track is (audio files only; empty for extras and deletions).
    source_format: str = ""
    sample_rate: int | None = None
    bit_depth: int | None = None
    bitrate: int | None = None  # kbps
    cause: Cause | None = None  # audio copies and conversions only
    target_state: TargetState | None = None  # set when the target was checked

    @property
    def explanation(self) -> str:
        """The reason together with the state of the target, e.g. 'new; supported format'."""
        state = self.target_state
        if state in (TargetState.FOREIGN, TargetState.UP_TO_DATE):
            return state.value  # nothing is written, so the reason does not matter
        return f"{state.value}; {self.reason}" if state else self.reason

    def describe_source(self) -> str:
        """E.g. 'flac 24/96', 'dsd64', 'mp3 320 kbps', or just the format when details are unknown."""
        fmt = self.source_format
        if not fmt:
            return ""
        if fmt == "dsd" and self.sample_rate:
            return f"dsd{round(self.sample_rate / 44100)}"
        if is_lossless(fmt):
            if self.bit_depth and self.sample_rate:
                return f"{fmt} {self.bit_depth}/{self.sample_rate / 1000:g}"
            return f"{fmt} {self.sample_rate / 1000:g} kHz" if self.sample_rate else fmt
        return f"{fmt} {self.bitrate} kbps" if self.bitrate else fmt


@dataclass
class Plan:
    source_root: Path
    target_root: Path
    actions: list[Action] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    ffmpeg: str | None = None
    space: SpaceEstimate | None = None

    def count(self, kind: ActionKind) -> int:
        return sum(1 for a in self.actions if a.kind is kind)

    def summary(self) -> str:
        return ", ".join(f"{self.count(k)} {k.value}" for k in ActionKind)


@dataclass
class Event:
    kind: str  # "log" | "phase" | "progress"
    message: str = ""
    level: int = logging.INFO
    current: int = 0
    total: int = 0
    action: Action | None = None


@dataclass
class SyncResult:
    dry_run: bool = False
    copied: int = 0
    converted: int = 0
    skipped: int = 0
    deleted: int = 0
    failed: int = 0
    bytes_written: int = 0
    cancelled: bool = False
    errors: list[tuple[str, str]] = field(default_factory=list)

    def summary(self) -> str:
        prefix = "Dry run: would have " if self.dry_run else ""
        text = (
            f"{prefix}copied {self.copied}, converted {self.converted}, deleted {self.deleted}, "
            f"skipped {self.skipped}, failed {self.failed}"
        )
        if not self.dry_run:
            text += f" ({self.bytes_written / 1_048_576:.1f} MiB written)"
        if self.cancelled:
            text += " - CANCELLED"
        return text


# --------------------------------------------------------------------------- manifest


class Manifest:
    """Records what tuneferry wrote to the target, so later runs can detect changes
    and only ever delete files that tuneferry created itself."""

    FILENAME = ".tuneferry-manifest.json"
    VERSION = 1

    def __init__(self, target_root: Path):
        self.path = target_root / self.FILENAME
        self.entries: dict[str, dict] = {}
        self._lock = threading.Lock()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if raw.get("version") == self.VERSION:
                self.entries = dict(raw.get("entries", {}))
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            log.warning("ignoring unreadable manifest %s: %s", self.path, exc)
        self._folded = {k.casefold(): k for k in self.entries}

    def lookup(self, target_rel: str) -> dict | None:
        """Case-insensitive lookup: most DAP filesystems (FAT32/exFAT) ignore case."""
        key = self._folded.get(target_rel.casefold())
        return self.entries.get(key) if key else None

    def set(self, target_rel: str, entry: dict) -> None:
        with self._lock:
            old = self._folded.get(target_rel.casefold())
            if old and old != target_rel:
                self.entries.pop(old, None)
            self.entries[target_rel] = entry
            self._folded[target_rel.casefold()] = target_rel

    def remove(self, target_rel: str) -> None:
        with self._lock:
            key = self._folded.pop(target_rel.casefold(), None)
            if key:
                self.entries.pop(key, None)

    def save(self) -> None:
        with self._lock:
            payload = json.dumps({"version": self.VERSION, "entries": self.entries}, indent=0, ensure_ascii=False)
        tmp = self.path.with_name(self.FILENAME + ".tmp")
        try:
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            # Some MTP/FUSE mounts cannot rename; fall back to a direct write.
            tmp.unlink(missing_ok=True)
            self.path.write_text(payload, encoding="utf-8")


# --------------------------------------------------------------------------- decisions


def _track_details(info: TrackInfo) -> dict:
    """The source track's format and resolution, as stored on its plan action."""
    return {"source_format": info.format, "sample_rate": info.sample_rate, "bit_depth": info.bit_depth, "bitrate": info.bitrate}


class Decision(NamedTuple):
    job: ConversionJob | None  # None = copy
    cause: Cause
    reason: str  # the cause in words, with details


def plan_conversion(info: TrackInfo, conv: ConversionSettings) -> Decision:
    """Decide whether a track is copied (no job) or converted, and why."""
    src = info.format
    if conv.mode == "copy":
        return Decision(None, Cause.COPY_MODE, Cause.COPY_MODE.value)

    bits = info.bit_depth
    rate_cap = capped_sample_rate(info.sample_rate, conv.max_sample_rate)
    depth_cap = conv.max_bit_depth if (conv.max_bit_depth and bits and bits > conv.max_bit_depth) else None
    too_hires = bool(rate_cap or depth_cap)
    supported = src in conv.supported_formats
    over_bitrate = bool(
        conv.reencode_above_bitrate
        and not is_lossless(src)
        and info.bitrate
        and info.bitrate > int(conv.bitrate) * BITRATE_TOLERANCE
    )

    if not too_hires and not over_bitrate:
        if conv.mode == "unsupported" and supported:
            return Decision(None, Cause.SUPPORTED, Cause.SUPPORTED.value)
        if conv.mode == "all":
            if src == conv.target_format:
                return Decision(None, Cause.ALREADY_TARGET_FORMAT, Cause.ALREADY_TARGET_FORMAT.value)
            if supported and conv.avoid_lossy_transcode and not is_lossless(src):
                return Decision(None, Cause.LOSSY_KEPT, Cause.LOSSY_KEPT.value)

    out = conv.target_format
    if conv.mode == "unsupported" and supported and src in OUTPUT_FORMATS:
        out = src  # only the resolution needs reducing, keep the format

    if too_hires:
        cause, reason = Cause.TOO_HIRES, Cause.TOO_HIRES.value
        if rate_cap:
            reason += f" ({info.sample_rate} Hz)"
        if depth_cap:
            reason += f" ({bits} bit)"
    elif over_bitrate:
        cause, reason = Cause.OVER_BITRATE, f"{info.bitrate} kbps above {conv.bitrate} kbps"
    elif not supported:
        cause, reason = Cause.UNSUPPORTED, f"{src} not supported"
    else:
        cause, reason = Cause.CONVERT_ALL, f"converting {src} to {out}"

    if src == "dsd" and not rate_cap:
        rate_cap = capped_sample_rate(info.sample_rate, DSD_DEFAULT_MAX_RATE)

    if OUTPUT_FORMATS[out].lossless:
        sample_rate = rate_cap
        if depth_cap:
            bit_depth = depth_cap
        elif src == "dsd" or (bits and bits > 16):
            bit_depth = 24
        else:
            bit_depth = 16 if bits else None
    else:
        candidates = [r for r in (rate_cap, capped_sample_rate(info.sample_rate, LOSSY_MAX_SAMPLE_RATE)) if r]
        sample_rate = min(candidates) if candidates else None
        bit_depth = None
    vbr = out == "mp3" and conv.mp3_mode == "vbr"
    return Decision(ConversionJob(out, int(conv.bitrate), sample_rate, bit_depth, vbr, conv.compact_tags), cause, reason)


def _matches(patterns: list[str], rel: str, name: str) -> bool:
    rel_f, name_f = rel.casefold(), name.casefold()
    return any(fnmatch.fnmatchcase(rel_f, p.casefold()) or fnmatch.fnmatchcase(name_f, p.casefold()) for p in patterns)


def _album_key(info: TrackInfo, rel: str) -> tuple[str, str] | None:
    """Identify the album a track belongs to, or None if it has no album tag.

    Albums are told apart by album artist; without one, by source folder, so a
    compilation without an album artist is not split up by its per-track artists.
    """
    album = str(info.tags.get("album") or "").strip()
    if not album:
        return None
    albumartist = str(info.tags.get("albumartist") or "").strip()
    return album.casefold(), albumartist.casefold() if albumartist else "dir:" + str(PurePosixPath(rel).parent)


def find_singles(tracks: list[tuple[str, TrackInfo]]) -> set[str]:
    """Source paths of tracks that are the only one of their album (or have no album tag)."""
    keys = {rel: _album_key(info, rel) for rel, info in tracks}
    counts: dict[tuple[str, str], int] = defaultdict(int)
    for key in keys.values():
        if key is not None:
            counts[key] += 1
    return {rel for rel, key in keys.items() if key is None or counts[key] == 1}


class SourceFile(NamedTuple):
    path: Path
    rel: str  # POSIX path relative to the source root
    st: os.stat_result


def _file_size(path: Path) -> int | None:
    """Size of an existing regular file, None if there is none."""
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_size if stat.S_ISREG(st.st_mode) else None


def _dedupe(target_rel: str, taken: set[str]) -> str:
    if target_rel.casefold() not in taken:
        return target_rel
    p = PurePosixPath(target_rel)
    n = 2
    while True:
        candidate = str(p.with_name(f"{p.stem} ({n}){p.suffix}"))
        if candidate.casefold() not in taken:
            return candidate
        n += 1


# --------------------------------------------------------------------------- engine


def _unlink_quietly(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _staging_dir() -> Path:
    """A fresh local folder for files prepared before they are written to the target."""
    base = user_cache_dir() / "staging"
    base.mkdir(parents=True, exist_ok=True)
    now = time.time()
    for old in base.glob("sync-*"):  # left behind by a crashed run
        try:
            if now - old.stat().st_mtime > STAGING_MAX_AGE:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass
    return Path(tempfile.mkdtemp(prefix="sync-", dir=base))


class SyncEngine:
    def __init__(
        self,
        profile: Profile,
        *,
        dry_run: bool = False,
        force: bool = False,
        create_target: bool = False,
        reporter: Callable[[Event], None] | None = None,
        cancel: threading.Event | None = None,
        tag_cache: TagCache | None = None,
        ignore_space: bool = False,
    ):
        self.profile = profile
        self.dry_run = dry_run
        self.force = force
        self.create_target = create_target
        self.reporter = reporter or (lambda e: None)
        self.cancel = cancel or threading.Event()
        self.tag_cache = tag_cache
        self.ignore_space = ignore_space
        self.manifest: Manifest | None = None

    # ------------------------------------------------------------------ helpers

    def _log(self, message: str, level: int = logging.INFO, action: Action | None = None) -> None:
        self.reporter(Event("log", message, level=level, action=action))

    def _phase(self, message: str) -> None:
        self.reporter(Event("phase", message))

    def _progress(self, current: int, total: int, message: str = "", action: Action | None = None) -> None:
        self.reporter(Event("progress", message, current=current, total=total, action=action))

    def _workers(self) -> int:
        return self.profile.workers if self.profile.workers > 0 else max(1, os.cpu_count() or 1)

    def run(self) -> SyncResult:
        return self.execute(self.build_plan())

    # ------------------------------------------------------------------ planning

    def build_plan(self) -> Plan:
        source_root, target_root = self._check_folders()
        plan = Plan(source_root, target_root, ffmpeg=find_ffmpeg(self.profile.ffmpeg or None))
        self.manifest = Manifest(target_root)

        self._phase("Scanning source")
        audio_files, extras = self._scan(source_root)
        self._log(f"Found {len(audio_files)} audio files in {source_root}")
        if self.cancel.is_set():
            raise SyncError("cancelled")

        self._phase("Reading tags")
        infos = self._read_infos(audio_files)

        self._phase("Planning")
        taken: set[str] = set()  # casefolded target paths already planned
        target_dirs: dict[str, set[str]] = defaultdict(set)  # source folder -> its target folders
        left_out = self._left_out(audio_files, infos)
        for f, info in zip(audio_files, infos):
            if f.rel in left_out:
                # Not part of the plan's targets, so a copy from an earlier sync counts as an orphan.
                plan.actions.append(
                    Action(ActionKind.SKIP, "", source=f.path, source_rel=f.rel, reason=left_out[f.rel],
                           size=f.st.st_size, mtime_ns=f.st.st_mtime_ns, **_track_details(info))
                )
                continue
            action = self._plan_track(plan, f, info, taken)
            if action is not None:
                parent = str(PurePosixPath(action.target_rel).parent)
                if parent != ".":
                    target_dirs[str(PurePosixPath(f.rel).parent)].add(parent)
                plan.actions.append(self._check_target(action, target_root))

        plan.actions += self._plan_extras(extras, target_dirs, taken, target_root)
        if self.profile.delete_orphans:
            plan.actions += self._plan_deletions(bool(audio_files), taken, target_root)
        self._check_encoders(plan)

        plan.space = estimate_space(plan, parallel_writes=WRITE_SLOTS, atomic_writes=self.profile.atomic_writes)
        if plan.space.status == "tight":
            plan.warnings.append(f"the target may run out of space: {plan.space.summary()}")
        for w in plan.warnings:
            self._log(w, logging.WARNING)
        self._log(f"Plan: {plan.summary()}")
        self._log(plan.space.summary())
        return plan

    def _check_folders(self) -> tuple[Path, Path]:
        """Validate the profile; return the resolved source and target folders."""
        p = self.profile
        errors = p.validate()
        if errors:
            raise SyncError("invalid profile: " + "; ".join(errors))
        source_root = Path(p.source).expanduser().resolve()
        target_root = Path(p.target).expanduser().resolve()
        if not source_root.is_dir():
            raise SyncError(f"source folder does not exist: {source_root}")
        if not target_root.is_dir():
            if not self.create_target:
                raise SyncError(
                    f"target folder does not exist: {target_root} - is the device mounted? "
                    "(enable 'create target' to create it)"
                )
            if not self.dry_run:
                target_root.mkdir(parents=True)
        return source_root, target_root

    def _left_out(self, audio_files: list[SourceFile], infos: list[TrackInfo]) -> dict[str, str]:
        """Source paths of tracks the filters leave off the target -> the reason."""
        p = self.profile
        left_out: dict[str, str] = {}
        if p.exclude_tags:
            for f, info in zip(audio_files, infos):
                if rule := matching_tag_filter(info, p.exclude_tags):
                    left_out[f.rel] = f"excluded by tag filter {rule}"
        if p.skip_singles:
            # Albums are judged by the tracks that are actually synced.
            kept = [(f.rel, info) for f, info in zip(audio_files, infos) if f.rel not in left_out]
            by_rel = dict(kept)
            for rel in find_singles(kept):
                has_album = by_rel[rel].tags.get("album")
                left_out[rel] = "single (only track of its album)" if has_album else "single (no album tag)"
        return left_out

    def _plan_track(self, plan: Plan, f: SourceFile, info: TrackInfo, taken: set[str]) -> Action | None:
        """Copy or convert one audio track; None if its target name cannot be built."""
        p = self.profile
        if info.error:
            plan.warnings.append(f"{f.rel}: could not read tags ({info.error}), using file name")
        job, cause, reason = plan_conversion(info, p.conversion)
        out_name = job.out_format if job else info.format
        ext = OUTPUT_FORMATS[job.out_format].extension if job else f.path.suffix.lower()
        values = build_values(info.tags, PurePosixPath(f.rel), out_name)
        try:
            target_rel = render_template(
                p.template, values, ext, ascii_only=p.ascii_only, max_component_bytes=p.max_component_bytes
            )
        except TemplateError as exc:
            plan.warnings.append(f"{f.rel}: {exc}")
            return None
        deduped = _dedupe(target_rel, taken)
        if deduped != target_rel:
            plan.warnings.append(f"{f.rel}: target name collision, using {deduped}")
        taken.add(deduped.casefold())
        action = Action(
            ActionKind.CONVERT if job else ActionKind.COPY, deduped, source=f.path, source_rel=f.rel,
            reason=reason, cause=cause, job=job, tags=info.tags, size=f.st.st_size, mtime_ns=f.st.st_mtime_ns,
            **_track_details(info),
        )
        if job:
            action.est_size, action.est_uncertainty = estimate_output_size(info, job, f.st.st_size)
        else:
            action.est_size = f.st.st_size
        return action

    def _plan_extras(
        self, extras: dict[str, list[SourceFile]], target_dirs: dict[str, set[str]], taken: set[str], target_root: Path
    ) -> list[Action]:
        """Folder artwork and other extra files follow their album to the target folder."""
        actions = []
        for src_dir, files in extras.items():
            for tdir in sorted(target_dirs.get(src_dir, ())):
                for f in files:
                    name = sanitize_component(f.path.name, ascii_only=self.profile.ascii_only)
                    target_rel = str(PurePosixPath(tdir) / name)
                    if target_rel.casefold() in taken:
                        continue
                    taken.add(target_rel.casefold())
                    action = Action(
                        ActionKind.COPY, target_rel, source=f.path, source_rel=f.rel, reason="extra file",
                        size=f.st.st_size, mtime_ns=f.st.st_mtime_ns, est_size=f.st.st_size,
                    )
                    actions.append(self._check_target(action, target_root))
        return actions

    def _plan_deletions(self, source_has_audio: bool, taken: set[str], target_root: Path) -> list[Action]:
        """Files tuneferry wrote earlier that are no longer part of the plan."""
        assert self.manifest is not None
        if not source_has_audio and self.manifest.entries:
            raise SyncError(
                "source contains no audio files - refusing to delete everything on the target. "
                "Is the source drive/share mounted?"
            )
        return [
            Action(ActionKind.DELETE, key, reason="no longer in source/plan", existing_size=_file_size(target_root / key))
            for key in sorted(self.manifest.entries)
            if key.casefold() not in taken
        ]

    def _check_encoders(self, plan: Plan) -> None:
        """Conversions need ffmpeg with an encoder for each output format (only a warning in a dry run)."""
        needed = {a.job.out_format for a in plan.actions if a.kind is ActionKind.CONVERT and a.job}
        if not needed:
            return
        if not plan.ffmpeg:
            problems = ["conversion required but ffmpeg was not found (install it or set its path)"]
        else:
            problems = [
                f"your ffmpeg build lacks an encoder for {OUTPUT_FORMATS[name].description}"
                for name in sorted(needed)
                if pick_encoder(OUTPUT_FORMATS[name], plan.ffmpeg, 24 if name in ("wav", "aiff") else None) is None
            ]
        if problems and not self.dry_run:
            raise SyncError(problems[0])
        plan.warnings += problems

    def _scan(self, root: Path) -> tuple[list[SourceFile], dict[str, list[SourceFile]]]:
        """Audio files, and extra files by source folder ("." for the root)."""
        audio: list[SourceFile] = []
        extras: dict[str, list[SourceFile]] = defaultdict(list)
        exclude, extra_patterns = self.profile.exclude, self.profile.extras
        for dirpath, dirnames, filenames in os.walk(root, onerror=lambda e: self._log(str(e), logging.WARNING)):
            if self.cancel.is_set():
                break
            rel_dir = Path(dirpath).relative_to(root).as_posix()
            rel_dir = "" if rel_dir == "." else rel_dir
            dirnames[:] = sorted(
                (d for d in dirnames if not d.startswith(".") and not _matches(exclude, f"{rel_dir}/{d}".lstrip("/"), d)),
                key=str.casefold,
            )
            for name in sorted(filenames, key=str.casefold):
                if name.startswith("."):  # hidden files, macOS AppleDouble "._" files
                    continue
                rel = f"{rel_dir}/{name}" if rel_dir else name
                if exclude and _matches(exclude, rel, name):
                    continue
                path = Path(dirpath) / name
                is_audio = os.path.splitext(name)[1].lower() in EXTENSION_FORMATS
                is_extra = not is_audio and extra_patterns and _matches(extra_patterns, name, name)
                if not (is_audio or is_extra):
                    continue
                try:
                    st = path.stat()
                except OSError as exc:
                    self._log(f"cannot stat {path}: {exc}", logging.WARNING)
                    continue
                if is_audio:
                    audio.append(SourceFile(path, rel, st))
                else:
                    extras[rel_dir or "."].append(SourceFile(path, rel, st))
        return audio, extras

    def _read_infos(self, audio_files: list[SourceFile]) -> list[TrackInfo]:
        cache = self.tag_cache
        total = len(audio_files)
        infos: list[TrackInfo | None] = [None] * total

        def read(i: int) -> None:
            f = audio_files[i]
            if self.cancel.is_set():
                infos[i] = TrackInfo(format="unknown", error="cancelled")
            elif cache is not None:
                infos[i] = cache.get(f.path, f.st)
            else:
                infos[i] = read_track_info(f.path)

        with ThreadPoolExecutor(max_workers=min(8, max(2, self._workers()))) as pool:
            for done, _ in enumerate(as_completed([pool.submit(read, i) for i in range(total)]), 1):
                if done % 100 == 0 or done == total:
                    self._progress(done, total, "Reading tags")
        if self.cancel.is_set():
            raise SyncError("cancelled")
        if cache is not None:
            cache.prune(Path(self.profile.source).expanduser().resolve(), {str(f.path) for f in audio_files})
            cache.save()
        return infos  # type: ignore[return-value]

    def _check_target(self, action: Action, target_root: Path) -> Action:
        dst = target_root / action.target_rel
        action.existing_size = _file_size(dst)
        action.target_state = self._target_state(action)
        if action.target_state in (TargetState.FOREIGN, TargetState.UP_TO_DATE):
            action.kind = ActionKind.SKIP
        return action

    def _target_state(self, action: Action) -> TargetState:
        assert self.manifest is not None
        if self.force:
            return TargetState.FORCED
        if action.existing_size is None:
            return TargetState.NEW
        entry = self.manifest.lookup(action.target_rel)
        if entry is None:
            return TargetState.FOREIGN
        if (
            entry.get("source") != action.source_rel
            or entry.get("size") != action.size
            or entry.get("mtime_ns") != action.mtime_ns
        ):
            return TargetState.SOURCE_CHANGED
        if "settings" in entry and entry["settings"] != self._settings_signature(action):
            return TargetState.SETTINGS_CHANGED
        return TargetState.UP_TO_DATE

    # ------------------------------------------------------------------ execution

    def execute(self, plan: Plan) -> SyncResult:
        if not self.dry_run and not self.ignore_space and plan.space and plan.space.status == "short":
            raise InsufficientSpace(f"not enough space on the target. {plan.space.summary()}")
        result = SyncResult(dry_run=self.dry_run)
        result.skipped = plan.count(ActionKind.SKIP)
        deletes = [a for a in plan.actions if a.kind is ActionKind.DELETE]
        transfers = [a for a in plan.actions if a.kind in (ActionKind.COPY, ActionKind.CONVERT)]

        if self.dry_run:
            for a in plan.actions:
                if a.kind is not ActionKind.SKIP:
                    self._log(f"{a.kind.value:8} {a.target_rel}  [{a.explanation}]", action=a)
            result.copied = plan.count(ActionKind.COPY)
            result.converted = plan.count(ActionKind.CONVERT)
            result.deleted = len(deletes)
            return result

        manifest = self.manifest or Manifest(plan.target_root)
        try:
            if deletes:
                self._phase("Removing orphaned files")
                for a in deletes:
                    if self.cancel.is_set():
                        break
                    self._delete(plan.target_root, a)
                    manifest.remove(a.target_rel)
                    result.deleted += 1
                    self._log(f"deleted  {a.target_rel}", action=a)

            if transfers and not self.cancel.is_set():
                self._phase("Transferring")
                self._transfer_all(plan, transfers, manifest, result)
        finally:
            try:
                manifest.save()
            except OSError as exc:
                self._log(f"could not save manifest: {exc}", logging.ERROR)
        result.cancelled = self.cancel.is_set()
        return result

    def _transfer_all(self, plan: Plan, transfers: list[Action], manifest: Manifest, result: SyncResult) -> None:
        """Run the transfers as a two-stage pipeline.

        Stage 1 (one thread per CPU): conversions, and copies whose tags get rewritten, are
        prepared in a local staging folder, where ffmpeg output and tag rewrites are cheap.
        Stage 2 (WRITE_SLOTS threads): every file is written to the target in one sequential
        pass. Prepared files go first, so the CPU never waits for slow media; plain copies fill
        the gaps. Only a few prepared files may wait at a time, which keeps staging small.
        """
        total = len(transfers)
        workers = self._workers()
        outcomes: queue.Queue = queue.Queue()  # (action, bytes written | exception)
        writes: queue.PriorityQueue = queue.PriorityQueue()  # (priority, seq, (action, staged) | None)
        waiting = threading.BoundedSemaphore(workers * 2)  # prepared files not yet written
        seq = itertools.count()
        staging = _staging_dir()

        def prepare(a: Action) -> None:
            staged = None
            try:
                while not waiting.acquire(timeout=0.2):
                    if self.cancel.is_set():
                        raise Cancelled()
                staged = staging / f"{uuid.uuid4().hex}{PurePosixPath(a.target_rel).suffix}"
                self._prepare(plan, a, staged)
            except BaseException as exc:
                if staged is not None:
                    _unlink_quietly(staged)
                    waiting.release()
                outcomes.put((a, exc))
                return
            writes.put((0, next(seq), (a, staged)))

        def writer() -> None:
            while True:
                _, _, item = writes.get()
                if item is None:
                    return
                a, staged = item
                try:
                    outcomes.put((a, self._write(plan, a, staged or a.source, manifest)))
                except BaseException as exc:
                    outcomes.put((a, exc))
                finally:
                    if staged is not None:
                        _unlink_quietly(staged)
                        waiting.release()

        writer_threads = [threading.Thread(target=writer, daemon=True) for _ in range(WRITE_SLOTS)]
        for t in writer_threads:
            t.start()
        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for a in transfers:
                    if self._needs_staging(a):
                        pool.submit(prepare, a)
                    else:
                        writes.put((1, next(seq), (a, None)))
                for done in range(1, total + 1):
                    a, outcome = outcomes.get()
                    self._record(a, outcome, done, total, result)
                    if done % MANIFEST_SAVE_EVERY == 0:
                        try:
                            manifest.save()
                        except OSError:
                            pass
        except BaseException:
            self.cancel.set()
            raise
        finally:
            for _ in writer_threads:
                writes.put((2, next(seq), None))
            for t in writer_threads:
                t.join()
            shutil.rmtree(staging, ignore_errors=True)

    def _record(self, a: Action, outcome, done: int, total: int, result: SyncResult) -> None:
        if isinstance(outcome, Cancelled):
            self._progress(done, total, "cancelled", a)
        elif isinstance(outcome, BaseException):
            result.failed += 1
            result.errors.append((a.source_rel, str(outcome)))
            self._log(f"FAILED {a.source_rel}: {outcome}", logging.ERROR, a)
            self._progress(done, total, f"failed {a.target_rel}", a)
            if isinstance(outcome, OSError) and outcome.errno == errno.ENOSPC:
                self._log("Target device is full - stopping.", logging.ERROR)
                self.cancel.set()
        else:
            result.bytes_written += outcome
            if a.kind is ActionKind.CONVERT:
                result.converted += 1
            else:
                result.copied += 1
            self._progress(done, total, f"{a.kind.value:8} {a.target_rel}", a)

    def _needs_staging(self, a: Action) -> bool:
        return a.kind is ActionKind.CONVERT or self._compacts_copy(a)

    def _prepare(self, plan: Plan, a: Action, staged: Path) -> None:
        """Stage 1: produce the finished file locally (conversion or copy with new tags)."""
        if self.cancel.is_set():
            raise Cancelled()
        assert a.source is not None
        if a.kind is ActionKind.CONVERT:
            assert a.job is not None and plan.ffmpeg
            convert(plan.ffmpeg, a.source, staged, a.job, a.tags, self.cancel)
            return
        self._copy(a.source, staged)
        try:
            write_compact_id3(staged, a.tags, extract_cover(a.source), plan.ffmpeg)
        except Exception as exc:  # tagging problems should not fail the transfer
            self._log(f"could not retag {a.target_rel}: {exc}", logging.WARNING, a)

    def _write(self, plan: Plan, a: Action, src: Path, manifest: Manifest) -> int:
        """Stage 2: write a finished file to the target (via a temp file + rename if atomic)."""
        if self.cancel.is_set():
            raise Cancelled()
        dst = plan.target_root / a.target_rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if self.profile.atomic_writes:
            tmp = dst.with_name(f".{uuid.uuid4().hex[:12]}.tuneferry-tmp{dst.suffix}")
        else:
            tmp = dst
        try:
            self._copy(src, tmp)
            if a.kind is ActionKind.COPY:
                try:
                    os.utime(tmp, ns=(a.mtime_ns, a.mtime_ns))
                except OSError:
                    pass
            if tmp != dst:
                os.replace(tmp, dst)
        except BaseException:
            _unlink_quietly(tmp)
            raise
        manifest.set(
            a.target_rel,
            {
                "source": a.source_rel,
                "size": a.size,
                "mtime_ns": a.mtime_ns,
                "settings": self._settings_signature(a),
            },
        )
        return dst.stat().st_size

    def _compacts_copy(self, a: Action) -> bool:
        """Copied MP3s get their tags rewritten when the profile asks for compact tags."""
        return a.job is None and a.source_format == "mp3" and self.profile.conversion.compact_tags

    def _settings_signature(self, a: Action) -> str:
        """Settings that shaped the target file, stored in the manifest to detect changes."""
        if a.job:
            return a.job.signature()
        return "copy:compact" if self._compacts_copy(a) else "copy"

    def _copy(self, src: Path, dst: Path, chunk: int = 1024 * 1024) -> None:
        with open(src, "rb") as fin, open(dst, "wb") as fout:
            while True:
                if self.cancel.is_set():
                    raise Cancelled()
                buf = fin.read(chunk)
                if not buf:
                    break
                fout.write(buf)

    @staticmethod
    def _delete(target_root: Path, a: Action) -> None:
        path = target_root / a.target_rel
        if target_root not in path.resolve().parents:
            raise SyncError(f"refusing to delete outside the target folder: {a.target_rel}")
        try:
            path.unlink(missing_ok=True)
        except IsADirectoryError:
            return
        # Remove now-empty parent folders, never the target root itself.
        parent = path.parent
        while parent != target_root and target_root in parent.parents:
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent


__all__ = [
    "Action",
    "ActionKind",
    "Cause",
    "ConversionError",
    "Decision",
    "Event",
    "Manifest",
    "Plan",
    "SyncEngine",
    "SyncError",
    "SyncResult",
    "TargetState",
    "plan_conversion",
]
