#!/usr/bin/env python3
"""Generate QT-THIRD-PARTY-NOTICES.txt and ICU-LICENSE.txt for the Qt version PySide6 bundles.

Qt contains third-party code (FreeType, HarfBuzz, libpng, PCRE2, ...) whose licenses require
their notices to be shipped. Qt documents each of them in qt_attribution.json files inside its
sources; this script collects them from the source archives of the Qt modules that
PySide6-Essentials ships. Run it again after changing the PySide6 version:

    python3 packaging/licenses/make_qt_notices.py
"""

from __future__ import annotations

import hashlib
import json
import posixpath
import tarfile
import tempfile
import urllib.request
from pathlib import Path

QT_VERSION = "6.12.0"  # = PySide6-Essentials version
ICU_TAG = "release-73-2"  # ICU 73 ships in the Linux PySide6 wheels (libicu*.so.73)
# Qt modules whose libraries or plugins are part of PySide6-Essentials.
MODULES = ["qtbase", "qtdeclarative", "qtsvg", "qtimageformats", "qttools", "qtwayland", "qtlottie", "qtquicktimeline"]
SKIP_DIRS = ("/tests/", "/examples/", "/doc/", "/benchmarks/", "/manual/")
OUT = Path(__file__).resolve().parent


def source_url(module: str) -> str:
    major_minor = ".".join(QT_VERSION.split(".")[:2])
    return (f"https://download.qt.io/official_releases/qt/{major_minor}/{QT_VERSION}/submodules/"
            f"{module}-everywhere-src-{QT_VERSION}.tar.xz")


def _as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def collect(module: str, workdir: Path) -> list[dict]:
    archive = workdir / f"{module}.tar.xz"
    print(f"downloading {source_url(module)}")
    with urllib.request.urlopen(source_url(module)) as resp, open(archive, "wb") as out:
        while chunk := resp.read(1 << 20):
            out.write(chunk)
    entries = []
    with tarfile.open(archive) as tf:
        members = {m.name: m for m in tf.getmembers() if m.isfile()}
        for name, member in members.items():
            if not name.endswith("qt_attribution.json") or any(d in name for d in SKIP_DIRS):
                continue
            data = json.loads(tf.extractfile(member).read().decode("utf-8"), strict=False)
            for entry in _as_list(data):
                texts = []
                for lf in _as_list(entry.get("LicenseFile")) + _as_list(entry.get("LicenseFiles")):
                    path = posixpath.normpath(posixpath.join(posixpath.dirname(name), lf))
                    if path in members:
                        texts.append(tf.extractfile(members[path]).read().decode("utf-8", errors="replace"))
                entries.append({**entry, "_module": module, "_texts": texts})
    archive.unlink()
    return entries


def render(entries: list[dict]) -> str:
    lines = [
        f"Third-party components in Qt {QT_VERSION}",
        "=" * 40,
        "",
        "Qt itself is used under the GNU LGPL v3 (see LGPL-3.0.txt and GPL-3.0.txt). Qt includes the",
        "following third-party components, listed here as Qt documents them in its sources",
        "(qt_attribution.json). Source code of these Qt modules:",
        "",
        *[f"  {source_url(m)}" for m in MODULES],
        "",
    ]
    seen_texts: dict[str, str] = {}
    entries.sort(key=lambda e: (str(e.get("Name", "")).casefold(), e["_module"]))
    for e in entries:
        lines += ["-" * 78, f"{e.get('Name', e.get('Id', '?'))}  (Qt module: {e['_module']})"]
        for key in ("Version", "Homepage", "License"):
            if e.get(key):
                lines.append(f"{key}: {e[key]}")
        for c in _as_list(e.get("Copyright")):
            lines.append(f"Copyright: {c}" if not str(c).lower().startswith("copyright") else str(c))
        for text in e["_texts"]:
            digest = hashlib.sha256(text.encode()).hexdigest()
            if digest in seen_texts:
                lines.append(f"[License text identical to the one given for {seen_texts[digest]}]")
            else:
                seen_texts[digest] = str(e.get("Name", "?"))
                lines += ["", text.rstrip()]
        lines.append("")
    return "\n".join(lines) + "\n"


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        entries = [e for m in MODULES for e in collect(m, Path(tmp))]
    (OUT / "QT-THIRD-PARTY-NOTICES.txt").write_text(render(entries), encoding="utf-8")
    print(f"wrote {len(entries)} entries to QT-THIRD-PARTY-NOTICES.txt")
    icu = f"https://raw.githubusercontent.com/unicode-org/icu/{ICU_TAG}/icu4c/LICENSE"
    with urllib.request.urlopen(icu) as resp:
        (OUT / "ICU-LICENSE.txt").write_bytes(resp.read())
    print("wrote ICU-LICENSE.txt")


if __name__ == "__main__":
    main()
