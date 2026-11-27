"""Platform-specific locations for configuration and cache data."""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "tuneferry"


def user_config_dir() -> Path:
    """Directory holding saved profiles.

    Override with the ``TUNEFERRY_CONFIG_DIR`` environment variable.
    """
    override = os.environ.get("TUNEFERRY_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / APP_NAME


def user_cache_dir() -> Path:
    """Directory holding the tag cache. Override with ``TUNEFERRY_CACHE_DIR``."""
    override = os.environ.get("TUNEFERRY_CACHE_DIR")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / APP_NAME / "Cache"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / APP_NAME
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / APP_NAME


def user_data_dir() -> Path:
    """Directory for downloaded helper programs (ffmpeg). Override with ``TUNEFERRY_DATA_DIR``."""
    override = os.environ.get("TUNEFERRY_DATA_DIR")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / APP_NAME
