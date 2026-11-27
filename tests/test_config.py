import json

import pytest

from tuneferry.config import Profile, ProfileStore, load_profile_file


def test_roundtrip_and_store(tmp_path):
    store = ProfileStore(tmp_path / "profiles")
    p = Profile(name="My DAP", source="/music", target="/media/dap")
    p.conversion.target_format = "opus"
    store.save(p)
    assert store.names() == ["My DAP"]
    loaded = store.load("My DAP")
    assert loaded == p
    store.delete("My DAP")
    assert store.names() == []


def test_unknown_keys_are_ignored(tmp_path):
    f = tmp_path / "x.json"
    f.write_text(json.dumps({"source": "/a", "future_option": 1, "conversion": {"mode": "all", "bogus": 2}}))
    p = load_profile_file(f)
    assert p.name == "x" and p.conversion.mode == "all"


@pytest.mark.parametrize("name", ["../evil", "", "a/b"])
def test_bad_profile_names(tmp_path, name):
    with pytest.raises(ValueError):
        ProfileStore(tmp_path).save(Profile(name=name))


def test_validation(tmp_path):
    p = Profile(source=str(tmp_path), target=str(tmp_path / "sub"), template="{nope}")
    p.conversion.mode = "weird"
    errors = " ".join(p.validate())
    assert "nested" in errors and "template" in errors and "mode" in errors
