from pathlib import PurePosixPath

import pytest

from tuneferry.naming import (
    DEFAULT_TEMPLATE,
    TemplateError,
    build_values,
    render_template,
    sanitize_component,
    validate_template,
)


def values(**tags):
    return build_values(tags, PurePosixPath("dir/sub/file name.flac"), "mp3")


def test_default_template_full_tags():
    v = values(albumartist="Artist", album="Album", title="Song", track=3, year="2001")
    assert render_template(DEFAULT_TEMPLATE, v, ".mp3") == "Artist/2001 - Album/03 Song.mp3"


def test_optional_sections_dropped_when_empty():
    v = values(artist="Artist", album="Album", title="Song")
    assert render_template(DEFAULT_TEMPLATE, v, ".mp3") == "Artist/Album/Song.mp3"


def test_multidisc_prefix():
    v = values(artist="A", album="B", title="C", track=5, disc=2, disctotal=2)
    assert render_template(DEFAULT_TEMPLATE, v, ".flac") == "A/B/2-05 C.flac"
    v = values(artist="A", album="B", title="C", track=5, disc=1, disctotal=1)
    assert render_template(DEFAULT_TEMPLATE, v, ".flac") == "A/B/05 C.flac"


def test_fallbacks_for_missing_tags():
    assert render_template("{albumartist}/{album}/{title}", values(), ".ogg") == (
        "Unknown Artist/Unknown Album/file name.ogg"
    )


def test_keep_source_structure():
    assert render_template("{source_path}", values(), ".mp3") == "dir/sub/file name.mp3"


def test_tag_values_cannot_create_folders_or_illegal_names():
    v = values(artist="AC/DC", album="Who? Me: <Live>", title='Say "Hi" | Bye*')
    assert render_template("{artist}/{album}/{title}", v, ".mp3") == "AC-DC/Who Me - (Live)/Say 'Hi' - Bye_.mp3"


@pytest.mark.parametrize(
    "raw, expected",
    [("CON", "_CON"), ("aux.txt", "_aux.txt"), ("name. . ", "name"), ("  a   b ", "a b"), ("x\x00y", "xy")],
)
def test_sanitize_component(raw, expected):
    assert sanitize_component(raw) == expected


def test_ascii_only():
    assert sanitize_component("Björk – Jóga", ascii_only=True) == "Bjork Joga"


def test_unicode_is_nfc_normalised():
    assert sanitize_component("Björk") == "Björk"


def test_long_names_truncated_to_bytes_keeping_extension():
    v = values(title="é" * 300)
    rel = render_template("{title}", v, ".flac")
    assert rel.endswith(".flac") and len(rel.encode()) <= 255


@pytest.mark.parametrize("tpl", ["{nope}", "[{title}", "{title}]", "{title:zz}", ""])
def test_invalid_templates(tpl):
    assert validate_template(tpl) is not None


def test_escapes():
    assert render_template(r"\[{title}\]", values(title="x"), ".mp3") == "[x].mp3"


def test_unknown_field_raises():
    with pytest.raises(TemplateError):
        render_template("{bogus}", values(), ".mp3")
