import pytest

from tuneferry.config import ConversionSettings
from tuneferry.metadata import TrackInfo, normalize_tags
from tuneferry.converter import capped_sample_rate


def plan(info, **conv):
    from tuneferry.sync import plan_conversion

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


def test_mp3_vbr_only_applies_to_mp3_output():
    info = TrackInfo("ape", sample_rate=44100, bits_per_sample=16)
    job = plan(info, supported_formats=["mp3"], target_format="mp3", mp3_mode="vbr", bitrate=192)
    assert job.vbr and job.signature().endswith(":vbr")
    assert not plan(info, supported_formats=[], target_format="aac", mp3_mode="vbr").vbr


def test_lame_vbr_levels():
    from tuneferry.converter import lame_vbr_quality

    assert [lame_vbr_quality(b) for b in (32, 128, 192, 224, 256, 320)] == [9, 6, 2, 2, 0, 0]


@pytest.mark.parametrize(
    "src_kbps, mode, expect",
    [
        (320, "unsupported", "mp3"),  # above target -> re-encoded, format kept
        (205, "unsupported", None),  # within 10% tolerance -> copied
        (192, "unsupported", None),
        (None, "unsupported", None),  # unknown bitrate -> copied
        (320, "all", "mp3"),  # overrides avoid_lossy_transcode
        (320, "copy", None),
    ],
)
def test_reencode_above_bitrate(src_kbps, mode, expect):
    info = TrackInfo("mp3", sample_rate=44100, bitrate=src_kbps)
    job = plan(info, mode=mode, supported_formats=["mp3"], target_format="mp3", bitrate=192,
               reencode_above_bitrate=True)
    assert (job.out_format if job else None) == expect
    if job:
        assert job.bitrate == 192


def test_reencode_above_bitrate_is_opt_in_and_ignores_lossless():
    assert plan(TrackInfo("mp3", bitrate=320), supported_formats=["mp3"], bitrate=192) is None
    flac = TrackInfo("flac", sample_rate=44100, bits_per_sample=16, bitrate=900)
    assert plan(flac, supported_formats=["flac"], bitrate=192, reencode_above_bitrate=True) is None


def test_reencode_keeps_supported_source_format():
    info = TrackInfo("aac", sample_rate=44100, bitrate=256)
    job = plan(info, supported_formats=["mp3", "aac"], target_format="mp3", bitrate=128, reencode_above_bitrate=True)
    assert job.out_format == "aac"


def test_find_singles():
    from tuneferry.sync import find_singles

    def t(**tags):
        return TrackInfo("mp3", tags=tags)

    tracks = [
        ("Floyd/Meddle/1.mp3", t(album="Meddle", albumartist="Pink Floyd")),
        ("Floyd/Meddle/2.mp3", t(album="meddle", albumartist="pink floyd")),  # case-insensitive
        ("Comp/Hits/1.mp3", t(album="Hits", artist="A")),  # no album artist: grouped by folder
        ("Comp/Hits/2.mp3", t(album="Hits", artist="B")),
        ("Other/Hits/1.mp3", t(album="Hits", artist="C")),  # same album name, other folder
        ("Loose/single.mp3", t(album="Single", albumartist="X")),
        ("Loose/untagged.mp3", t()),
    ]
    assert find_singles(tracks) == {"Other/Hits/1.mp3", "Loose/single.mp3", "Loose/untagged.mp3"}


def test_tag_filters():
    from tuneferry.metadata import matching_tag_filter, parse_tag_filter

    xmas = TrackInfo("mp3", tags={"genre": "Pop", "album": "Hits", "year": "1990"},
                     multi_values={"genre": ["Pop", "Christmas"]})
    rules = ["genre=*christmas*"]
    assert matching_tag_filter(xmas, rules) == "genre=*christmas*"  # second genre value counts
    assert matching_tag_filter(xmas, ["GENRE=pop"]) == "GENRE=pop"  # case-insensitive, whole value
    assert matching_tag_filter(xmas, ["genre=po"]) is None
    assert matching_tag_filter(xmas, ["any=*christ*"])
    assert matching_tag_filter(xmas, ["year=19*"])
    assert matching_tag_filter(TrackInfo("mp3", tags={"album": "Last Christmas"}), rules) is None
    assert matching_tag_filter(TrackInfo("mp3"), ["any=*"]) is None  # no tags, nothing to match
    for bad in ("genre", "genre=", "mood=happy"):
        with pytest.raises(ValueError):
            parse_tag_filter(bad)


def test_invalid_tag_filter_fails_validation():
    from tuneferry.config import Profile

    assert any("mood" in e for e in Profile(exclude_tags=["mood=happy"]).validate(require_paths=False))


def test_tag_filter_folds_lookalike_punctuation():
    from tuneferry.metadata import matching_tag_filter

    info = TrackInfo("aac", tags={"album": "Bravo Hits X‐Mas Party", "title": "Thank God It’s Christmas"})
    assert matching_tag_filter(info, ["genre=*christmas*", "any=*x-mas*"]) == "any=*x-mas*"
    assert matching_tag_filter(info, ["title=*it's*"])
    assert matching_tag_filter(info, ["album=*x–mas*"])  # pattern side is folded too
