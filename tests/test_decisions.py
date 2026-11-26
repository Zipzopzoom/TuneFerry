import pytest

from dapsync.config import ConversionSettings
from dapsync.metadata import TrackInfo, normalize_tags
from dapsync.converter import capped_sample_rate


def plan(info, **conv):
    from dapsync.sync import plan_conversion

    return plan_conversion(info, ConversionSettings(**conv))[0]


def test_copy_mode_never_converts():
    assert plan(TrackInfo("ape"), mode="copy") is None


def test_unsupported_mode():
    supported = ["mp3", "flac"]
    assert plan(TrackInfo("flac", sample_rate=44100, bits_per_sample=16), supported_formats=supported) is None
    job = plan(TrackInfo("ape", sample_rate=44100, bits_per_sample=16), supported_formats=supported, target_format="mp3")
    assert job.out_format == "mp3"


def test_all_mode_avoids_lossy_transcode():
    info = TrackInfo("aac", sample_rate=44100)
    assert plan(info, mode="all", target_format="opus", supported_formats=["aac"]) is None
    assert plan(info, mode="all", target_format="opus", supported_formats=["aac"], avoid_lossy_transcode=False)
    # unsupported lossy sources must be converted anyway
    assert plan(TrackInfo("wma"), mode="all", target_format="opus", supported_formats=["aac"]).out_format == "opus"


def test_hires_reduced_keeping_format_in_unsupported_mode():
    info = TrackInfo("flac", sample_rate=96000, bits_per_sample=24)
    job = plan(info, supported_formats=["flac"], target_format="mp3", max_sample_rate=48000, max_bit_depth=16)
    assert (job.out_format, job.sample_rate, job.bit_depth) == ("flac", 48000, 16)


def test_lossy_output_rate_capped():
    job = plan(TrackInfo("flac", sample_rate=88200, bits_per_sample=24), mode="all", target_format="mp3")
    assert job.sample_rate == 44100 and job.bit_depth is None


def test_dsd_to_flac_defaults():
    job = plan(TrackInfo("dsd", sample_rate=2822400, bits_per_sample=1), supported_formats=[], target_format="flac")
    assert (job.sample_rate, job.bit_depth) == (176400, 24)


@pytest.mark.parametrize(
    "src, limit, expected",
    [(96000, 48000, 48000), (88200, 48000, 44100), (192000, 96000, 96000), (44100, 48000, None), (96000, 44100, 44100)],
)
def test_capped_sample_rate(src, limit, expected):
    assert capped_sample_rate(src, limit) == expected


def test_normalize_tags_numbers_and_aliases():
    tags = normalize_tags({"TRACKNUMBER": ["03/12"], "Album Artist": ["X"], "DATE": ["1999-05-01"], "discnumber": "2"})
    assert tags == {"track": 3, "tracktotal": 12, "disc": 2, "albumartist": "X", "date": "1999-05-01", "year": "1999"}
