"""What happens to each kind of track in a plan, summarised for the GUI's conversion page."""

from __future__ import annotations

import re

from .formats import is_lossless
from .sync import Action, ActionKind, Cause, Plan, TargetState

def _outcome(action: Action) -> tuple[str, ActionKind]:
    """Describe what happens to a track, in words, for the conversion page's breakdown."""
    kind = action.kind
    if kind is ActionKind.SKIP:
        if not action.target_rel:
            return "left off the player by your filters", kind
        if action.target_state is TargetState.FOREIGN:
            return "already on the player, not overwritten", kind
        return "already on the player, up to date", kind
    if kind is ActionKind.COPY:
        return ("copied as-is, never re-encoded" if action.cause is Cause.LOSSY_KEPT else "copied as-is"), kind
    job = action.job
    out = job.out_format if job else "?"
    detail = ""
    if job and job.bit_depth:
        detail += f" {job.bit_depth}-bit"
    if job and job.sample_rate:
        detail += f" {job.sample_rate / 1000:g} kHz"
    if action.cause is Cause.TOO_HIRES:
        return f"downsampled to {out}{detail}", kind
    if action.cause is Cause.OVER_BITRATE and job:
        return f"re-encoded to {out} at {job.bitrate} kbps", kind
    return f"converted to {out}{detail}", kind


def _spec_key(spec: str) -> tuple:
    return tuple(float(n) for n in re.findall(r"\d+(?:\.\d+)?", spec)) or (0.0,)


def library_breakdown(plan: Plan, max_specs: int = 4) -> list[tuple[str, str, ActionKind, int]]:
    """Rows of (source description, outcome, kind, track count) for the audio tracks in a plan.

    Lossless sources are listed with their resolution ("flac 16/44.1, 24/96"); lossy ones by
    format only, since their bitrates vary from file to file.
    """
    groups: dict[tuple[str, ActionKind], dict[str, dict[str, int]]] = {}
    for a in plan.actions:
        if a.kind is ActionKind.DELETE or not a.source_format:
            continue  # deletions, artwork and other extras
        fmt, _, spec = a.describe_source().partition(" ")
        if not is_lossless(a.source_format):
            spec = ""  # lossy bitrates vary from file to file
        specs = groups.setdefault(_outcome(a), {}).setdefault(fmt, {})
        specs[spec] = specs.get(spec, 0) + 1
    rows = []
    for (outcome, kind), formats in groups.items():
        parts = []
        for fmt in sorted(formats, key=lambda f: -sum(formats[f].values())):
            listed = sorted((sp for sp in formats[fmt] if sp), key=_spec_key)
            if len(listed) > max_specs:
                listed = listed[:max_specs] + ["…"]
            parts.append(f"{fmt} {', '.join(listed)}" if listed else fmt)
        sep = "; " if any(" " in part for part in parts) else ", "
        rows.append((sep.join(parts), outcome, kind, sum(sum(v.values()) for v in formats.values())))
    order = {ActionKind.COPY: 0, ActionKind.CONVERT: 1, ActionKind.SKIP: 2}
    rows.sort(key=lambda r: (order.get(r[2], 3), -r[3]))
    return rows
