import pytest

pytest.importorskip("PySide6.QtWidgets")

from tuneferry.gui.theme import THEMES  # noqa: E402


def test_themes_define_the_same_tokens():
    assert THEMES["light"].keys() == THEMES["dark"].keys()
