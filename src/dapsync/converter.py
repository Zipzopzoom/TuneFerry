"""Audio conversion via ffmpeg plus post-conversion tagging via mutagen."""

from __future__ import annotations

import base64
import functools
import logging
import re
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path

import mutagen
from mutagen.flac import Picture

from .formats import LOSSY_MAX_SAMPLE_RATE, OUTPUT_FORMATS, pick_encoder, subprocess_flags

log = logging.getLogger(__name__)


class ConversionError(RuntimeError):
    pass


class Cancelled(Exception):
    pass


@dataclass(frozen=True)
class ConversionJob:
    out_format: str
    bitrate: int = 320
    sample_rate: int | None = None  # resample to this rate
    bit_depth: int | None = None  # 16 or 24, lossless outputs only
    vbr: bool = False  # MP3 only: LAME VBR (-q:a) targeting ``bitrate`` instead of CBR
    compact_tags: bool = False  # MP3 only: minimal ID3 tag for car stereos (see write_compact_id3)

    def signature(self) -> str:
        """Settings that affect the output file; stored in the manifest to detect changes."""
        bitrate = "" if OUTPUT_FORMATS[self.out_format].lossless else self.bitrate
        sig = f"{self.out_format}:{bitrate}:{self.sample_rate or ''}:{self.bit_depth or ''}"
        if self.vbr:
            sig += ":vbr"
        if self.compact_tags and self.out_format == "mp3":
            sig += ":compact"
        return sig


def capped_sample_rate(source_rate: int | None, limit: int | None) -> int | None:
    """Return a lower, family-preserving sample rate if ``source_rate`` exceeds ``limit``.

    96 kHz with a 48 kHz limit -> 48000; 88.2 kHz -> 44100; DSD64 with 96 kHz -> 88200.
    """
    if not source_rate or not limit or source_rate <= limit:
        return None
    family = 44100 if source_rate % 44100 == 0 else 48000
    for mult in (8, 4, 2, 1):
        if family * mult <= limit:
            return family * mult
    return limit


_VORBIS_QUALITY = ((64, 0), (80, 1), (96, 2), (112, 3), (128, 4), (160, 5), (192, 6), (224, 7), (256, 8), (320, 9))


def _vorbis_quality(bitrate: int) -> int:
    """Nominal stereo bitrate -> libvorbis quality level (0-10)."""
    for kbps, q in _VORBIS_QUALITY:
        if bitrate <= kbps:
            return q
    return 10


# LAME VBR presets: (approximate average stereo kbps, -V level), ascending.
_LAME_VBR = ((65, 9), (85, 8), (100, 7), (115, 6), (130, 5), (165, 4), (175, 3), (190, 2), (225, 1), (245, 0))


def _lame_vbr_quality(bitrate: int) -> int:
    """Target kbps -> the highest-quality LAME -V level whose typical average fits within it."""
    level = 9
    for kbps, v in _LAME_VBR:
        if kbps <= bitrate:
            level = v
    return level


def build_command(ffmpeg: str, src: Path, dst: Path, job: ConversionJob, *, with_cover: bool = True) -> list[str]:
    fmt = OUTPUT_FORMATS[job.out_format]
    encoder = pick_encoder(fmt, ffmpeg, job.bit_depth)
    if encoder is None:
        raise ConversionError(f"ffmpeg has no encoder for {fmt.description}")
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src)]
    compact = job.compact_tags and job.out_format == "mp3"
    # Compact tags are written from scratch afterwards, so copy nothing from the source.
    cmd += ["-map", "0:a:0", "-map_metadata", "-1" if compact else "0"]
    if with_cover and fmt.ffmpeg_cover and not compact:
        cmd += ["-map", "0:v:0?", "-c:v", "copy", "-disposition:v:0", "attached_pic"]
    cmd += ["-c:a", encoder]
    if job.out_format == "ogg":
        # libvorbis is best (and most robust) in VBR quality mode; map kbps -> -q:a.
        cmd += ["-q:a", str(_vorbis_quality(job.bitrate))]
    elif job.out_format == "mp3" and job.vbr:
        cmd += ["-q:a", str(_lame_vbr_quality(job.bitrate))]
    elif not fmt.lossless:
        cmd += ["-b:a", f"{min(int(job.bitrate), fmt.max_bitrate or 10**6)}k"]
    if job.sample_rate and job.out_format != "opus":  # libopus always runs at 48 kHz
        cmd += ["-ar", str(job.sample_rate)]
    if job.bit_depth and job.out_format in ("flac", "alac"):
        planar = "p" if job.out_format == "alac" else ""
        if job.bit_depth <= 16:
            cmd += ["-sample_fmt", f"s16{planar}"]
        else:
            cmd += ["-sample_fmt", f"s32{planar}", "-bits_per_raw_sample", "24"]
    if job.out_format == "mp3":
        cmd += ["-id3v2_version", "3"]  # widest DAP compatibility
    cmd += ["-f", fmt.muxer, str(dst)]
    return cmd


def _run(cmd: list[str], cancel: threading.Event | None) -> tuple[int, str]:
    proc = subprocess.Popen(
        cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **subprocess_flags()
    )
    stderr_chunks: list[bytes] = []
    reader = threading.Thread(target=lambda: stderr_chunks.append(proc.stderr.read()), daemon=True)
    reader.start()
    while True:
        try:
            proc.wait(timeout=0.25)
            break
        except subprocess.TimeoutExpired:
            if cancel is not None and cancel.is_set():
                proc.kill()
                proc.wait()
                reader.join(timeout=2)
                raise Cancelled()
    reader.join(timeout=5)
    return proc.returncode, b"".join(stderr_chunks).decode("utf-8", errors="replace").strip()


def convert(
    ffmpeg: str,
    src: Path,
    dst: Path,
    job: ConversionJob,
    tags: dict,
    cancel: threading.Event | None = None,
) -> None:
    """Convert ``src`` into ``dst`` (overwritten) and write normalised tags."""
    code, err = _run(build_command(ffmpeg, src, dst, job), cancel)
    if code != 0:
        # Retry without cover art: odd embedded images are the most common failure.
        log.debug("ffmpeg failed with cover art (%s), retrying without", err)
        code, err = _run(build_command(ffmpeg, src, dst, job, with_cover=False), cancel)
        if code != 0:
            raise ConversionError(_first_error(err) or f"ffmpeg exited with code {code}")
    try:
        if job.compact_tags and job.out_format == "mp3":
            write_compact_id3(dst, tags, extract_cover(src), ffmpeg)
            return
        write_tags(dst, job.out_format, tags)
        if not OUTPUT_FORMATS[job.out_format].ffmpeg_cover:
            cover = extract_cover(src)
            if cover:
                embed_cover(dst, job.out_format, *cover)
    except Exception as exc:  # tagging problems should not fail the transfer
        log.warning("could not tag %s: %s", dst, exc)


def _first_error(stderr: str) -> str:
    """ffmpeg prints the root cause first, followed by generic follow-up errors."""
    for line in stderr.splitlines():
        line = re.sub(r"^\[[^\]]*@ 0x[0-9a-f]+\]\s*", "", line.strip())
        if line:
            return line
    return ""


def lossy_rate_cap(source_rate: int | None) -> int | None:
    """Lossy encoders top out at 48 kHz; pick the matching rate family."""
    if source_rate and source_rate > LOSSY_MAX_SAMPLE_RATE:
        return 44100 if source_rate % 44100 == 0 else 48000
    return None


# ---------------------------------------------------------------- tagging


_ID3_FRAMES = {
    "artist": "TPE1",
    "albumartist": "TPE2",
    "album": "TALB",
    "title": "TIT2",
    "date": "TDRC",
    "genre": "TCON",
    "composer": "TCOM",
}


def _number(n, total) -> str | None:
    if not n:
        return None
    return f"{n}/{total}" if total else str(n)


def write_tags(path: Path, out_format: str, tags: dict) -> None:
    """Write the core tags so they survive any container change."""
    track = _number(tags.get("track"), tags.get("tracktotal"))
    disc = _number(tags.get("disc"), tags.get("disctotal"))
    simple = {k: str(tags[k]) for k in _ID3_FRAMES if tags.get(k)}

    if out_format in ("mp3", "wav", "aiff"):
        from mutagen import id3

        audio = mutagen.File(path)
        if audio is None:
            return
        if audio.tags is None:
            audio.add_tags()
        for key, frame_id in _ID3_FRAMES.items():
            if key in simple:
                audio.tags.setall(frame_id, [getattr(id3, frame_id)(encoding=3, text=[simple[key]])])
        if track:
            audio.tags.setall("TRCK", [id3.TRCK(encoding=3, text=[track])])
        if disc:
            audio.tags.setall("TPOS", [id3.TPOS(encoding=3, text=[disc])])
        if out_format == "mp3":
            audio.save(v2_version=3)
        else:
            audio.save()
        return

    if out_format in ("aac", "alac"):
        from mutagen.easymp4 import EasyMP4

        audio = EasyMP4(path)
        for key, value in simple.items():
            audio[key] = [value]
        if track:
            audio["tracknumber"] = [track]
        if disc:
            audio["discnumber"] = [disc]
        audio.save()
        return

    # Vorbis comments: flac, ogg, opus
    audio = mutagen.File(path)
    if audio is None:
        return
    if audio.tags is None:
        audio.add_tags()
    for key, value in simple.items():
        audio.tags[key] = [value]
    for key in ("track", "tracktotal", "disc", "disctotal"):
        if tags.get(key):
            name = {"track": "tracknumber", "disc": "discnumber"}.get(key, key)
            audio.tags[name] = [str(tags[key])]
    audio.save()


# Car stereos (e.g. Audi MMI) show no metadata at all for MP3s whose ID3 tag carries
# many extra frames and a large cover, while a lean tag with a small cover works.
COMPACT_COVER_SIZE = 300  # px, longest side


def _id3_text(frame_cls, value: str):
    """Latin-1 when the text fits (most compatible), UTF-16 otherwise."""
    try:
        value.encode("latin-1")
        encoding = 0
    except UnicodeEncodeError:
        encoding = 1
    return frame_cls(encoding=encoding, text=[value])


def shrink_cover(ffmpeg: str | None, data: bytes, size: int = COMPACT_COVER_SIZE) -> bytes | None:
    """Re-encode cover art as a small baseline JPEG; None if that is not possible."""
    if not ffmpeg:
        return None
    return _shrink_cover_cached(ffmpeg, data, size)


@functools.lru_cache(maxsize=64)  # tracks of an album share their cover: resize it once
def _shrink_cover_cached(ffmpeg: str, data: bytes, size: int) -> bytes | None:
    scale = f"scale={size}:{size}:force_original_aspect_ratio=decrease"
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-i", "pipe:0", "-frames:v", "1",
           "-vf", scale, "-pix_fmt", "yuvj420p", "-q:v", "3", "-c:v", "mjpeg", "-f", "image2pipe", "pipe:1"]
    try:
        proc = subprocess.run(cmd, input=data, capture_output=True, timeout=30, **subprocess_flags())
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout if proc.returncode == 0 and proc.stdout.startswith(b"\xff\xd8") else None


def write_compact_id3(path: Path, tags: dict, cover: tuple[bytes, str] | None, ffmpeg: str | None) -> None:
    """Replace the MP3's tags with a minimal ID3v2.3 tag (core fields, small front cover) plus ID3v1."""
    from mutagen import id3

    tag = id3.ID3()
    for key, frame_id in _ID3_FRAMES.items():
        if tags.get(key):
            tag.add(_id3_text(getattr(id3, frame_id), str(tags[key])))
    if track := _number(tags.get("track"), tags.get("tracktotal")):
        tag.add(_id3_text(id3.TRCK, track))
    if disc := _number(tags.get("disc"), tags.get("disctotal")):
        tag.add(_id3_text(id3.TPOS, disc))
    if cover and (small := shrink_cover(ffmpeg, cover[0])):
        tag.add(id3.APIC(encoding=0, mime="image/jpeg", type=id3.PictureType.COVER_FRONT, desc="", data=small))
    id3.delete(path)  # drop the existing ID3v2 and ID3v1 tags
    tag.save(path, v2_version=3, v1=2)


def extract_cover(path: Path) -> tuple[bytes, str] | None:
    """Return (image bytes, mime type) of the embedded front cover, if any."""
    try:
        audio = mutagen.File(path)
    except Exception:
        return None
    if audio is None:
        return None
    pictures = getattr(audio, "pictures", None)  # FLAC
    if pictures:
        pic = next((p for p in pictures if p.type == 3), pictures[0])
        return pic.data, pic.mime
    tags = audio.tags
    if tags is None:
        return None
    if hasattr(tags, "getall"):  # ID3
        apics = tags.getall("APIC")
        if apics:
            pic = next((p for p in apics if p.type == 3), apics[0])
            return pic.data, pic.mime
    covr = tags.get("covr") if hasattr(tags, "get") else None  # MP4
    if covr:
        from mutagen.mp4 import MP4Cover

        img = covr[0]
        mime = "image/png" if getattr(img, "imageformat", None) == MP4Cover.FORMAT_PNG else "image/jpeg"
        return bytes(img), mime
    try:
        blocks = tags.get("metadata_block_picture") if hasattr(tags, "get") else None  # Ogg
    except Exception:
        blocks = None
    if blocks:
        try:
            pic = Picture(base64.b64decode(blocks[0]))
            return pic.data, pic.mime
        except Exception:
            return None
    return None


def embed_cover(path: Path, out_format: str, data: bytes, mime: str) -> None:
    if out_format not in ("ogg", "opus"):
        return  # wav/aiff: most players ignore embedded art; folder images are copied instead
    audio = mutagen.File(path)
    if audio is None:
        return
    pic = Picture()
    pic.type = 3
    pic.mime = mime
    pic.desc = "Cover"
    pic.data = data
    audio["metadata_block_picture"] = [base64.b64encode(pic.write()).decode("ascii")]
    audio.save()
