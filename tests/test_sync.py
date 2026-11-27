import json
import os
import subprocess

import mutagen
import pytest

from conftest import FFMPEG
from tuneferry.cli import main
from tuneferry.config import Profile
from tuneferry.sync import ActionKind, Manifest, SyncEngine, SyncError, TargetState


def make_profile(src, dst, **kw):
    p = Profile(name="t", source=str(src), target=str(dst))
    p.conversion.supported_formats = ["mp3", "flac"]
    p.conversion.target_format = "mp3"
    p.conversion.bitrate = 128
    p.workers = 2
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def files(root):
    return sorted(
        str(p.relative_to(root)).replace(os.sep, "/")
        for p in root.rglob("*")
        if p.is_file() and p.name != Manifest.FILENAME
    )


def test_full_sync_then_incremental(library, tmp_path):
    dst = tmp_path / "dap"
    dst.mkdir()
    p = make_profile(library, dst)
    p.conversion.max_sample_rate = 48000

    result = SyncEngine(p).run()
    assert result.failed == 0, result.errors
    assert files(dst) == [
        "AC-DC/Live/03 Thunder - Struck.mp3",
        "Hi Res/Big/Loud.flac",
        "Pink Floyd/1971 - Meddle/01 One of These Days.flac",
        "Pink Floyd/1971 - Meddle/02 A Pillow of Winds.flac",
        "Pink Floyd/1971 - Meddle/cover.jpg",
        "Unknown Artist/Unknown Album/untagged.mp3",
    ]
    assert (result.copied, result.converted) == (4, 2)

    hires = mutagen.File(dst / "Hi Res/Big/Loud.flac")
    assert hires.info.sample_rate == 48000
    assert hires["title"] == ["Loud"]

    # second run: nothing to do
    result = SyncEngine(p).run()
    assert (result.copied, result.converted, result.skipped) == (0, 0, 6)

    # a changed source file is re-transferred
    src = library / "rips/floyd/a.flac"
    os.utime(src, ns=(src.stat().st_atime_ns, src.stat().st_mtime_ns + 10**9))
    plan = SyncEngine(p).build_plan()
    changed = [a for a in plan.actions if a.kind is not ActionKind.SKIP]
    assert [a.source_rel for a in changed] == ["rips/floyd/a.flac"]


def test_converted_files_are_tagged(library, tmp_path):
    dst = tmp_path / "dap"
    dst.mkdir()
    p = make_profile(library, dst)
    p.conversion.mode = "all"
    p.conversion.target_format = "opus"
    SyncEngine(p).run()
    audio = mutagen.File(dst / "Pink Floyd/1971 - Meddle/01 One of These Days.opus")
    assert audio["title"] == ["One of These Days"]
    assert audio["tracknumber"] == ["1"] and audio["tracktotal"] == ["6"]
    # mp3 source is lossy and supported -> kept, not re-encoded
    assert (dst / "AC-DC/Live/03 Thunder - Struck.mp3").exists()


def test_dry_run_writes_nothing(library, tmp_path):
    dst = tmp_path / "dap"
    dst.mkdir()
    result = SyncEngine(make_profile(library, dst), dry_run=True).run()
    assert result.converted == 1 and result.copied == 5
    assert list(dst.iterdir()) == []


def test_existing_unmanaged_files_are_left_alone(library, tmp_path):
    dst = tmp_path / "dap"
    target = dst / "AC-DC/Live/03 Thunder - Struck.mp3"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"user's own file")
    p = make_profile(library, dst, delete_orphans=True)
    planned = {a.target_rel: a for a in SyncEngine(p).build_plan().actions}
    foreign = planned["AC-DC/Live/03 Thunder - Struck.mp3"]
    assert foreign.target_state is TargetState.FOREIGN and foreign.explanation == "already on target"
    SyncEngine(p).run()
    assert target.read_bytes() == b"user's own file"


def test_orphans_deleted_after_template_change(library, tmp_path):
    dst = tmp_path / "dap"
    dst.mkdir()
    (dst / "unrelated.txt").write_text("keep me")
    p = make_profile(library, dst, delete_orphans=True)
    SyncEngine(p).run()
    p.template = "{artist} - {title}"
    p.extras = []
    result = SyncEngine(p).run()
    assert result.deleted == 6
    assert files(dst) == [
        "AC-DC - Thunder - Struck.mp3",
        "Hi Res - Loud.flac",
        "Pink Floyd - A Pillow of Winds.flac",
        "Pink Floyd - One of These Days.flac",
        "Unknown Artist - untagged.mp3",
        "unrelated.txt",
    ]
    assert not (dst / "Pink Floyd").exists()  # empty folders cleaned up


def test_refuses_to_wipe_target_when_source_empty(library, tmp_path):
    dst = tmp_path / "dap"
    dst.mkdir()
    SyncEngine(make_profile(library, dst)).run()
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SyncError, match="refusing"):
        SyncEngine(make_profile(empty, dst, delete_orphans=True)).build_plan()


def test_missing_target_is_an_error(library, tmp_path):
    with pytest.raises(SyncError, match="mounted"):
        SyncEngine(make_profile(library, tmp_path / "not-mounted")).build_plan()


def test_cli_profile_roundtrip_and_sync(library, tmp_path, capsys):
    dst = tmp_path / "dap"
    dst.mkdir()
    cfg = ["--config-dir", str(tmp_path / "profiles")]
    assert main([*cfg, "profile", "save", "dap", "-s", str(library), "-t", str(dst),
                 "--supported", "mp3,flac", "-f", "aac", "--max-sample-rate", "48000", "--preset",
                 "Keep source structure"]) == 0
    assert main([*cfg, "profile", "show", "dap"]) == 0
    shown = json.loads(capsys.readouterr().out.split("\n", 1)[1])
    assert shown["conversion"]["target_format"] == "aac"
    assert shown["conversion"]["max_sample_rate"] == 48000

    assert main([*cfg, "profile", "save", "dap", "--max-sample-rate", "none"]) == 0
    capsys.readouterr()
    assert main([*cfg, "profile", "show", "dap"]) == 0
    assert json.loads(capsys.readouterr().out)["conversion"]["max_sample_rate"] is None

    assert main([*cfg, "sync", "-p", "dap", "-q"]) == 0
    assert "misc/untagged.m4a" in files(dst)
    assert "rips/floyd/a.flac" in files(dst)

    export = tmp_path / "dap.json"
    assert main([*cfg, "profile", "export", "dap", str(export)]) == 0
    assert main([*cfg, "sync", "-c", str(export), "-n"]) == 0
    assert "copied 0, converted 0" in capsys.readouterr().out


@pytest.mark.parametrize("fmt", ["mp3", "aac", "ogg", "opus", "flac", "alac", "wav", "aiff"])
def test_every_output_format_at_max_bitrate(library, tmp_path, fmt):
    """Regression: libopus/libvorbis reject 320 kbps on mono input."""
    from mutagen.flac import FLAC, Picture

    from tuneferry.converter import extract_cover

    src = library / "rips/floyd/a.flac"
    flac = FLAC(src)
    pic = Picture()
    jpg = tmp_path / "art.jpg"
    subprocess.run([FFMPEG, "-loglevel", "error", "-f", "lavfi", "-i", "color=red:s=32x32", "-frames:v", "1", str(jpg)],
                   check=True)
    pic.type, pic.mime, pic.data = 3, "image/jpeg", jpg.read_bytes()
    flac.add_picture(pic)
    flac.save()

    dst = tmp_path / "dap"
    dst.mkdir()
    p = make_profile(library, dst, template="{title}", exclude=["misc/*", "rips/floyd/b.flac"])
    p.conversion.mode = "all"
    p.conversion.target_format = fmt
    p.conversion.bitrate = 320
    p.conversion.max_bit_depth = 16  # forces flac -> flac conversion as well
    p.conversion.max_sample_rate = 32000
    result = SyncEngine(p).run()
    assert result.failed == 0, result.errors
    out = next(dst.glob("One of These Days.*"))
    audio = mutagen.File(out)
    if fmt != "opus":  # opus always decodes at 48 kHz
        assert audio.info.sample_rate == 32000
    assert audio.tags is not None
    if fmt not in ("wav", "aiff"):
        assert extract_cover(out) is not None


def _mp3_bitrate(path):
    return mutagen.File(path).info.bitrate // 1000


def test_mp3_cbr_vbr_and_bitrate_change_reconverts(library, tmp_path):
    from mutagen.mp3 import BitrateMode

    dst = tmp_path / "dap"
    dst.mkdir()
    p = make_profile(library, dst, template="{title}", exclude=["misc/*", "rips/floyd/b.flac"])
    p.conversion.supported_formats = ["mp3"]
    p.conversion.bitrate = 192
    assert SyncEngine(p).run().converted == 1
    out = dst / "One of These Days.mp3"
    assert abs(_mp3_bitrate(out) - 192) <= 2
    assert mutagen.File(out).info.bitrate_mode != BitrateMode.VBR

    assert SyncEngine(p).run().skipped == 1  # unchanged settings -> up to date

    p.conversion.bitrate = 128  # bitrate change alone must re-convert
    assert SyncEngine(p).run().converted == 1
    assert abs(_mp3_bitrate(out) - 128) <= 2

    p.conversion.mp3_mode = "vbr"
    assert SyncEngine(p).run().converted == 1
    assert mutagen.File(out).info.bitrate_mode == BitrateMode.VBR


def test_reencode_above_bitrate_shrinks_supported_mp3(library, tmp_path):
    dst = tmp_path / "dap"
    dst.mkdir()
    p = make_profile(library, dst, template="{title}", exclude=["rips/*", "misc/*.flac", "misc/*.ogg"])
    p.conversion.supported_formats = ["mp3"]
    p.conversion.bitrate = 64
    assert SyncEngine(p).run().copied == 1  # off by default: 128 kbps source copied as-is
    out = dst / "Thunder - Struck.mp3"
    assert abs(_mp3_bitrate(out) - 128) <= 2

    p.conversion.reencode_above_bitrate = True
    assert SyncEngine(p).run().converted == 1  # copied file is replaced by the re-encode
    assert abs(_mp3_bitrate(out) - 64) <= 2


def test_skip_singles(library, tmp_path):
    dst = tmp_path / "dap"
    dst.mkdir()
    p = make_profile(library, dst, delete_orphans=True)
    p.conversion.max_sample_rate = 48000
    SyncEngine(p).run()
    assert (dst / "AC-DC/Live/03 Thunder - Struck.mp3").exists()

    p.skip_singles = True
    plan = SyncEngine(p).build_plan()
    singles = sorted(a.source_rel for a in plan.actions if a.reason.startswith("single"))
    assert singles == ["misc/hires.flac", "misc/song.mp3", "misc/untagged.ogg"]

    result = SyncEngine(p).run()
    assert result.failed == 0, result.errors
    # Only the two-track album remains; singles from the first sync were removed as orphans.
    assert [f for f in files(dst) if not f.endswith(".jpg")] == [
        "Pink Floyd/1971 - Meddle/01 One of These Days.flac",
        "Pink Floyd/1971 - Meddle/02 A Pillow of Winds.flac",
    ]


def test_exclude_tags(library, tmp_path):
    from conftest import make_audio

    # A FLAC with two genre values; only the second one says Christmas.
    xmas = make_audio(library / "rips/xmas.flac", codec_args=["-c:a", "flac"], title="Jingle", album="Meddle",
                      album_artist="Pink Floyd")
    audio = mutagen.File(xmas)
    audio["genre"] = ["Rock", "Christmas"]
    audio.save()

    dst = tmp_path / "dap"
    dst.mkdir()
    p = make_profile(library, dst, exclude_tags=["genre=christmas", "title=thunder*"], skip_singles=True)
    plan = SyncEngine(p).build_plan()
    reasons = {a.source_rel: a.reason for a in plan.actions if a.kind is ActionKind.SKIP}
    assert reasons["rips/xmas.flac"] == "excluded by tag filter genre=christmas"
    assert reasons["misc/song.mp3"] == "excluded by tag filter title=thunder*"
    # The excluded track does not count towards its album, so Meddle still has 2 tracks.
    assert not any(r.startswith("single") for s, r in reasons.items() if s.startswith("rips/floyd"))
    targets = [a.target_rel for a in plan.actions if a.kind is not ActionKind.SKIP]
    assert not any("Jingle" in t or "Thunder" in t for t in targets)


def test_space_estimate_and_preflight(library, tmp_path, monkeypatch):
    import tuneferry.space as space
    from tuneferry.sync import InsufficientSpace

    dst = tmp_path / "dap"
    dst.mkdir()
    p = make_profile(library, dst)
    p.conversion.max_sample_rate = 48000
    plan = SyncEngine(p).build_plan()
    est = plan.space
    sources = [a for a in plan.actions if a.target_rel]
    assert est.source_bytes == sum(a.size for a in sources)
    copies = [a for a in plan.actions if a.kind is ActionKind.COPY]
    assert all(a.est_size == a.size for a in copies)  # copies are exact
    assert est.needed_bytes >= est.write_bytes > 0 and est.status == "ok"

    # Estimates are close to what is actually written.
    result = SyncEngine(p).run()
    written = sum(f.stat().st_size for f in dst.rglob("*") if f.is_file() and f.name != Manifest.FILENAME)
    assert written == pytest.approx(est.target_bytes, rel=0.15)
    assert result.failed == 0

    # Up to date: nothing to write; replaced files count as freed space.
    again = SyncEngine(p).build_plan().space
    assert again.write_bytes == 0 and again.target_bytes == pytest.approx(written, rel=0.001)
    forced = SyncEngine(p, force=True).build_plan().space
    assert forced.freed_bytes > 0

    # A full device stops a real sync before anything is written, unless overridden.
    monkeypatch.setattr(space, "disk_info", lambda path: (1000, 4096))
    full = tmp_path / "full"
    full.mkdir()
    p2 = make_profile(library, full)
    with pytest.raises(InsufficientSpace):
        SyncEngine(p2).run()
    assert files(full) == []
    assert SyncEngine(p2, dry_run=True).run().failed == 0  # dry runs only report
    plan = SyncEngine(p2).build_plan()
    assert plan.space.status == "short" and "NOT ENOUGH SPACE" in plan.space.summary()


def test_plan_actions_describe_their_source(library, tmp_path):
    from tuneferry.sync import Action

    plan = SyncEngine(make_profile(library, tmp_path / "dap"), create_target=True).build_plan()
    by_source = {a.source_rel: a for a in plan.actions}
    hires = by_source["misc/hires.flac"]
    assert (hires.source_format, hires.sample_rate, hires.bit_depth) == ("flac", 96000, 24)
    assert hires.describe_source() == "flac 24/96"
    song = by_source["misc/song.mp3"]
    assert song.source_format == "mp3" and song.bit_depth is None and 120 <= song.bitrate <= 136
    assert song.describe_source() == f"mp3 {song.bitrate} kbps"
    # Extras carry no track details.
    assert all(not a.source_format for a in plan.actions if a.source_rel.endswith("cover.jpg"))

    assert Action(ActionKind.COPY, "x", source_format="dsd", sample_rate=2822400).describe_source() == "dsd64"
    assert Action(ActionKind.COPY, "x", source_format="flac", sample_rate=44100).describe_source() == "flac 44.1 kHz"
    assert Action(ActionKind.COPY, "x", source_format="ogg").describe_source() == "ogg"
    assert Action(ActionKind.DELETE, "x").describe_source() == ""


def _bulky_mp3_tags(path, cover):
    """Give an MP3 the kind of tag car stereos choke on: many extra frames and a big cover."""
    from mutagen import id3

    tag = id3.ID3(path)
    for i in range(25):
        tag.add(id3.TXXX(encoding=3, desc=f"extra{i}", text=["x" * 40]))
    tag.add(id3.APIC(encoding=3, mime="image/jpeg", type=0, desc="", data=cover))
    tag.save(path, v2_version=4)


def test_compact_tags_for_converted_and_copied_mp3s(library, tmp_path):
    from mutagen import id3

    cover = tmp_path / "big.jpg"
    subprocess.run([FFMPEG, "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=1000x1000",
                    "-frames:v", "1", str(cover)], check=True)
    _bulky_mp3_tags(library / "misc/song.mp3", cover.read_bytes())

    dst = tmp_path / "dap"
    dst.mkdir()
    p = make_profile(library, dst)
    p.conversion.supported_formats = ["mp3"]
    p.conversion.compact_tags = True
    result = SyncEngine(p).run()
    assert result.failed == 0, result.errors

    copied = dst / "AC-DC/Live/03 Thunder - Struck.mp3"
    converted = dst / "Pink Floyd/1971 - Meddle/01 One of These Days.mp3"
    for path in (copied, converted):
        tag = id3.ID3(path)
        assert tag.version == (2, 3, 0)
        assert not tag.getall("TXXX")
        with open(path, "rb") as f:
            f.seek(-128, os.SEEK_END)
            assert f.read(3) == b"TAG"  # ID3v1 fallback
    assert str(id3.ID3(converted)["TALB"]) == "Meddle"
    assert id3.ID3(converted)["TIT2"].encoding == 0  # Latin-1 when it fits
    tag = id3.ID3(copied)
    assert str(tag["TIT2"]) == "Thunder: Struck?"
    (apic,) = tag.getall("APIC")
    assert apic.type == id3.PictureType.COVER_FRONT
    assert apic.data.startswith(b"\xff\xd8") and len(apic.data) < cover.stat().st_size

    # the source file itself is left alone
    assert id3.ID3(library / "misc/song.mp3").getall("TXXX")
    # a second run has nothing to do
    result = SyncEngine(p).run()
    assert (result.copied, result.converted) == (0, 0)


def test_enabling_compact_tags_resyncs_mp3s(library, tmp_path):
    dst = tmp_path / "dap"
    dst.mkdir()
    p = make_profile(library, dst)
    SyncEngine(p).run()
    p.conversion.compact_tags = True
    plan = SyncEngine(p, dry_run=True).build_plan()
    changed = {a.target_rel for a in plan.actions if a.kind is not ActionKind.SKIP}
    # mp3s (copied and converted) are redone, flac copies are not
    assert "AC-DC/Live/03 Thunder - Struck.mp3" in changed
    assert "Unknown Artist/Unknown Album/untagged.mp3" in changed
    assert not any(rel.endswith(".flac") for rel in changed)


def test_staging_folder_is_cleaned_up(library, tmp_path):
    from tuneferry.paths import user_cache_dir

    dst = tmp_path / "dap"
    dst.mkdir()
    p = make_profile(library, dst)
    p.conversion.supported_formats = ["mp3"]  # forces conversions through the staging folder
    result = SyncEngine(p).run()
    assert result.failed == 0 and result.converted > 0
    assert list((user_cache_dir() / "staging").iterdir()) == []
    assert not list(dst.rglob("*.tuneferry-tmp*"))


def test_target_states_and_explanations(library, tmp_path):
    dst = tmp_path / "dap"
    dst.mkdir()
    p = make_profile(library, dst)
    first = SyncEngine(p).build_plan()
    audio = [a for a in first.actions if a.cause is not None]
    assert audio and all(a.target_state is TargetState.NEW for a in audio)
    assert all(a.explanation == f"new; {a.reason}" for a in audio)

    SyncEngine(p).run()
    again = SyncEngine(p).build_plan()
    states = {a.target_state for a in again.actions if a.cause is not None}
    assert states == {TargetState.UP_TO_DATE}
    assert all(a.kind is ActionKind.SKIP and a.explanation == "up to date" for a in again.actions if a.cause)
