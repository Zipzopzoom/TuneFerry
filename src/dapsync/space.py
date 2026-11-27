"""Output size estimates and free-space checks for a sync plan."""

from __future__ import annotations

import math
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from .converter import ConversionJob, _lame_vbr_quality, _vorbis_quality
from .formats import OUTPUT_FORMATS
from .metadata import TrackInfo

if TYPE_CHECKING:
    from .sync import Plan

# Relative uncertainty of a size estimate, per kind of output. These are library-level
# figures (per-file errors partly cancel out), measured by converting a sample of a real
# library: CBR -0.1..+0.6% per file; Opus -3% and LAME V2 +3% in total (per file -13..+65%);
# ALAC -> FLAC 16/44.1 -0.3% in total (per file -7..+5%).
UNCERTAINTY_EXACT = 0.0
UNCERTAINTY_CBR = 0.01
UNCERTAINTY_ABR = 0.05  # AAC, Opus: nominally VBR but held close to the target bitrate
UNCERTAINTY_VBR = 0.08  # LAME -V, Vorbis -q: depends on how dense the music is
UNCERTAINTY_LOSSLESS = 0.15
UNCERTAINTY_UNKNOWN = 0.50

# Typical average stereo bitrate (kbps) of each LAME -V level / Vorbis -q level.
_LAME_VBR_AVG = {0: 245, 1: 225, 2: 190, 3: 175, 4: 165, 5: 130, 6: 115, 7: 100, 8: 85, 9: 65}
_VORBIS_AVG = {0: 64, 1: 80, 2: 96, 3: 112, 4: 128, 5: 160, 6: 192, 7: 224, 8: 256, 9: 320, 10: 500}

_TAG_BYTES = 4096  # text tags and container headers of a converted file
_COMPRESSED_LOSSLESS = ("flac", "alac", "ape", "wavpack")
_FLAC_RATIO = 0.6  # typical FLAC/ALAC size relative to PCM when nothing better is known


def estimate_output_size(info: TrackInfo, job: ConversionJob, src_size: int) -> tuple[int, float]:
    """Return (estimated bytes, relative uncertainty) of converting a track with ``job``."""
    fmt = OUTPUT_FORMATS[job.out_format]
    duration = info.duration or 0
    if duration <= 0:
        # No duration: scale by bitrate if possible, otherwise assume the size stays the same.
        if info.bitrate and not fmt.lossless:
            return int(src_size * min(1.0, job.bitrate / info.bitrate)), UNCERTAINTY_UNKNOWN
        return src_size, UNCERTAINTY_UNKNOWN

    meta = info.meta_bytes
    if job.out_format in ("ogg", "opus"):
        meta = meta * 4 // 3  # cover art is stored base64-encoded in Vorbis comments
    elif job.out_format in ("wav", "aiff"):
        meta = 0  # cover art is not embedded

    if not fmt.lossless:
        bitrate = min(job.bitrate, fmt.max_bitrate or job.bitrate)
        if job.out_format == "mp3" and job.vbr:
            kbps, unc = _LAME_VBR_AVG[_lame_vbr_quality(job.bitrate)], UNCERTAINTY_VBR
        elif job.out_format == "ogg":
            kbps, unc = _VORBIS_AVG[_vorbis_quality(job.bitrate)], UNCERTAINTY_VBR
        elif job.out_format in ("aac", "opus"):
            kbps, unc = bitrate, UNCERTAINTY_ABR
        else:
            kbps, unc = bitrate, UNCERTAINTY_CBR
        return int(duration * kbps * 125) + meta + _TAG_BYTES, unc

    rate = job.sample_rate or info.sample_rate or 44100
    channels = info.channels or 2
    bits = job.bit_depth or (info.bits_per_sample if info.bits_per_sample and info.bits_per_sample >= 8 else 16)
    pcm = duration * rate * channels * bits / 8
    if job.out_format in ("wav", "aiff"):
        return int(pcm) + _TAG_BYTES, UNCERTAINTY_CBR

    src_bits = info.bits_per_sample if info.bits_per_sample and info.bits_per_sample >= 8 else None
    if info.format in _COMPRESSED_LOSSLESS and info.sample_rate and src_bits:
        # Keep the source's compressed bits per sample; dropping bit depth removes mostly
        # incompressible low-order bits, so subtract them (but never below a sane minimum).
        samples = duration * info.sample_rate * channels
        src_bps = max(0, src_size - info.meta_bytes) * 8 / samples
        new_bps = max(src_bps - max(0, src_bits - bits), bits * 0.2)
        audio = duration * rate * channels * new_bps / 8
    else:
        audio = pcm * _FLAC_RATIO
    return int(audio) + meta + _TAG_BYTES, UNCERTAINTY_LOSSLESS


# --------------------------------------------------------------------------- the device


def disk_info(path: Path) -> tuple[int | None, int]:
    """Return (free bytes, allocation unit size) of the filesystem holding ``path``."""
    try:
        free = shutil.disk_usage(path).free
    except OSError:
        return None, 4096
    cluster = 4096
    if hasattr(os, "statvfs"):
        try:
            st = os.statvfs(path)
            cluster = st.f_frsize or st.f_bsize or cluster
        except OSError:
            pass
    elif sys.platform == "win32":  # pragma: no cover - Windows only
        import ctypes

        sectors, sector_bytes, free_clusters, total = (ctypes.c_ulong() for _ in range(4))
        root = os.path.splitdrive(str(Path(path).resolve()))[0] + "\\"
        if ctypes.windll.kernel32.GetDiskFreeSpaceW(
            root, ctypes.byref(sectors), ctypes.byref(sector_bytes), ctypes.byref(free_clusters), ctypes.byref(total)
        ):
            cluster = sectors.value * sector_bytes.value or cluster
    return free, cluster


def disk_total(path: Path) -> int | None:
    """Total capacity in bytes of the filesystem holding ``path`` (None if unavailable)."""
    try:
        return shutil.disk_usage(path).total
    except OSError:
        return None


def on_disk(size: int, cluster: int) -> int:
    """Space a file of ``size`` bytes occupies: whole allocation units."""
    return math.ceil(size / cluster) * cluster if size else 0


def format_size(n: float) -> str:
    sign = "-" if n < 0 else ""
    n = abs(n)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return f"{sign}{n:.0f} {unit}" if unit == "B" else f"{sign}{n:.1f} {unit}"
        n /= 1024
    return f"{sign}{n:.1f} TiB"  # pragma: no cover


# --------------------------------------------------------------------------- the plan


@dataclass
class SpaceEstimate:
    source_bytes: int = 0  # source files that are part of the sync
    target_bytes: int = 0  # files dapsync keeps on the target after the sync
    write_bytes: int = 0  # data to write, in whole allocation units
    freed_bytes: int = 0  # replaced and deleted files
    headroom_bytes: int = 0  # temporary files that exist alongside the old ones
    uncertainty_bytes: int = 0
    free_bytes: int | None = None
    total_bytes: int | None = None  # capacity of the target filesystem
    cluster: int = 4096

    @property
    def needed_bytes(self) -> int:
        """Additional space the sync needs at its peak."""
        return self.write_bytes - self.freed_bytes + self.headroom_bytes

    @property
    def status(self) -> str:
        """'ok', 'tight' (fits only if the estimate is not too low), 'short' or 'unknown'."""
        if self.free_bytes is None:
            return "unknown"
        if self.needed_bytes + self.uncertainty_bytes <= self.free_bytes:
            return "ok"
        if self.needed_bytes - self.uncertainty_bytes > self.free_bytes:
            return "short"
        return "tight"

    @property
    def relative_uncertainty(self) -> float:
        return self.uncertainty_bytes / self.target_bytes if self.target_bytes else 0.0

    def summary(self) -> str:
        unc = self.relative_uncertainty
        text = (
            f"Source: {format_size(self.source_bytes)} · On target after sync: "
            f"{'~' if unc else ''}{format_size(self.target_bytes)}"
            + (f" (±{max(unc * 100, 1):.0f}%)" if unc else "")
        )
        needed = self.needed_bytes
        if self.free_bytes is None:
            return text + f" · Needs {format_size(needed)} (free space unknown)"
        verb = "Needs" if needed >= 0 else "Frees"
        text += f" · {verb} {format_size(abs(needed))}, {format_size(self.free_bytes)} free"
        status = self.status
        if status == "short":
            text += f" · NOT ENOUGH SPACE, about {format_size(needed - self.free_bytes)} short"
        elif status == "tight":
            text += " · may not fit"
        return text


def estimate_space(plan: Plan, *, workers: int, atomic_writes: bool) -> SpaceEstimate:
    from .sync import ActionKind

    free, cluster = disk_info(plan.target_root) if plan.target_root.is_dir() else (None, 4096)
    total = disk_total(plan.target_root) if free is not None else None
    est = SpaceEstimate(free_bytes=free, total_bytes=total, cluster=cluster)
    replaced_sizes: list[int] = []
    new_dirs: set[str] = set()
    for a in plan.actions:
        if a.kind is ActionKind.DELETE:
            est.freed_bytes += on_disk(a.existing_size or 0, cluster)
            continue
        if not a.target_rel:  # filtered out (singles, tag filters)
            continue
        est.source_bytes += a.size
        if a.kind is ActionKind.SKIP:
            est.target_bytes += a.existing_size or 0
            continue
        est.target_bytes += a.est_size
        est.uncertainty_bytes += int(a.est_size * a.est_uncertainty)
        est.write_bytes += on_disk(a.est_size, cluster)
        if a.existing_size is not None:
            est.freed_bytes += on_disk(a.existing_size, cluster)
            replaced_sizes.append(on_disk(a.existing_size, cluster))
        parent = PurePosixPath(a.target_rel).parent
        while str(parent) not in (".", "") and str(parent) not in new_dirs:
            if (plan.target_root / parent).is_dir():
                break
            new_dirs.add(str(parent))
            parent = parent.parent
    est.write_bytes += len(new_dirs) * cluster  # each new folder takes at least one unit
    if atomic_writes and replaced_sizes:
        # A replaced file stays until its new version, written to a temporary file next to
        # it, is renamed over it: up to one old file per parallel worker is still there.
        est.headroom_bytes = sum(sorted(replaced_sizes, reverse=True)[: max(1, workers)])
    return est
