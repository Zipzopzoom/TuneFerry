import pytest

from tuneferry.converter import ConversionJob
from tuneferry.metadata import TrackInfo
from tuneferry.space import SpaceEstimate, disk_total, estimate_output_size, format_size, on_disk


def test_lossy_estimate_is_duration_times_bitrate_plus_art():
    info = TrackInfo("aac", duration=200.0, sample_rate=44100, channels=2, meta_bytes=100_000)
    size, unc = estimate_output_size(info, ConversionJob("mp3", 192), 7_000_000)
    assert size == 200 * 192 * 125 + 100_000 + 4096
    assert unc == pytest.approx(0.01)
    vbr, vbr_unc = estimate_output_size(info, ConversionJob("mp3", 192, vbr=True), 7_000_000)
    assert vbr == 200 * 190 * 125 + 100_000 + 4096 and vbr_unc > unc  # V2 averages ~190 kbps
    ogg, _ = estimate_output_size(info, ConversionJob("ogg", 192), 7_000_000)
    assert ogg == 200 * 192 * 125 + 100_000 * 4 // 3 + 4096  # base64 cover art


def test_lossless_estimates():
    hires = TrackInfo("flac", duration=100.0, sample_rate=96000, bits_per_sample=24, channels=2, meta_bytes=0)
    src = int(100 * 96000 * 2 * 15 / 8)  # 15 compressed bits per sample
    size, unc = estimate_output_size(hires, ConversionJob("flac", 320, 48000, 16), src)
    assert size == pytest.approx(100 * 48000 * 2 * 7 / 8 + 4096, rel=0.001)  # 15 - (24 - 16) bits
    assert unc == pytest.approx(0.15)
    wav, _ = estimate_output_size(hires, ConversionJob("wav", 320, 48000, 16), src)
    assert wav == 100 * 48000 * 2 * 2 + 4096


def test_unknown_duration_falls_back_to_source_size():
    size, unc = estimate_output_size(TrackInfo("mp3", bitrate=320), ConversionJob("mp3", 160), 8_000_000)
    assert size == 4_000_000 and unc == pytest.approx(0.5)


def test_space_status_and_helpers():
    est = SpaceEstimate(target_bytes=1000, write_bytes=1000, uncertainty_bytes=100, free_bytes=1200)
    assert est.status == "ok"
    est.free_bytes = 1000
    assert est.status == "tight"
    est.free_bytes = 850
    assert est.status == "short" and "short" in est.summary()
    est.free_bytes = None
    assert est.status == "unknown"
    assert on_disk(1, 131072) == 131072 and on_disk(0, 4096) == 0 and on_disk(4097, 4096) == 8192
    assert format_size(1536) == "1.5 KiB" and format_size(-3 * 1024**3) == "-3.0 GiB"


def test_disk_total(tmp_path):
    assert disk_total(tmp_path) > 0
    assert disk_total(tmp_path / "missing" / "dir") is None


def test_headroom_only_for_replaced_files(library, tmp_path):
    from tuneferry.config import Profile
    from tuneferry.sync import SyncEngine

    dst = tmp_path / "dap"
    dst.mkdir()
    p = Profile(name="t", source=str(library), target=str(dst), workers=2)
    p.conversion.supported_formats = ["mp3", "flac"]
    fresh = SyncEngine(p).build_plan().space
    assert fresh.total_bytes and fresh.total_bytes >= fresh.free_bytes
    assert fresh.headroom_bytes == 0 and fresh.freed_bytes == 0
    SyncEngine(p).run()
    forced = SyncEngine(p, force=True).build_plan().space
    assert 0 < forced.headroom_bytes <= forced.freed_bytes
    assert forced.needed_bytes == forced.write_bytes - forced.freed_bytes + forced.headroom_bytes
