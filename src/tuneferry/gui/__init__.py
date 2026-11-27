"""Qt (PySide6) graphical interface."""

from importlib.util import find_spec

if find_spec("PySide6") is None:  # pragma: no cover
    raise ImportError("PySide6 is required for the GUI: pip install 'tuneferry[gui]'")

from .window import MainWindow, main  # noqa: E402

__all__ = ["MainWindow", "main"]
