from pathlib import Path

import pytest

pytest.importorskip("PySide6.QtWidgets")

from dapsync.converter import ConversionJob  # noqa: E402
from dapsync.gui import THEMES, library_breakdown  # noqa: E402
from dapsync.sync import Action, ActionKind, Cause, Plan, TargetState  # noqa: E402


def track(kind, fmt, cause, rate=None, bits=None, bitrate=None, job=None, target="t", state=TargetState.NEW):
    return Action(kind, target, source_rel=f"x.{fmt}", reason=cause.value if cause else "", cause=cause, job=job,
                  target_state=state, source_format=fmt, sample_rate=rate, bit_depth=bits, bitrate=bitrate)


def test_library_breakdown_groups_by_source_and_outcome():
    plan = Plan(Path("/src"), Path("/dst"))
    plan.actions += [
        track(ActionKind.COPY, "flac", Cause.SUPPORTED, 44100, 16),
        track(ActionKind.COPY, "flac", Cause.SUPPORTED, 96000, 24),
        track(ActionKind.COPY, "flac", Cause.SUPPORTED, 44100, 16),
        track(ActionKind.COPY, "mp3", Cause.SUPPORTED, bitrate=320),
        track(ActionKind.COPY, "mp3", Cause.SUPPORTED, bitrate=192),
        track(ActionKind.CONVERT, "flac", Cause.TOO_HIRES, 192000, 24,
              job=ConversionJob("flac", sample_rate=96000)),
        track(ActionKind.CONVERT, "dsd", Cause.UNSUPPORTED, 2822400, 1,
              job=ConversionJob("flac", sample_rate=88200, bit_depth=24)),
        track(ActionKind.SKIP, "flac", None, 44100, 16, target="", state=None),
        Action(ActionKind.COPY, "cover.jpg", source_rel="cover.jpg", reason="extra file"),
        Action(ActionKind.DELETE, "old.mp3", reason="no longer in source/plan"),
    ]
    rows = library_breakdown(plan)
    assert rows == [
        ("flac 16/44.1, 24/96; mp3", "copied as-is", ActionKind.COPY, 5),
        ("flac 24/192", "downsampled to flac 96 kHz", ActionKind.CONVERT, 1),
        ("dsd64", "converted to flac 24-bit 88.2 kHz", ActionKind.CONVERT, 1),
        ("flac 16/44.1", "left off the player by your filters", ActionKind.SKIP, 1),
    ]


def test_themes_define_the_same_tokens():
    assert THEMES["light"].keys() == THEMES["dark"].keys()
