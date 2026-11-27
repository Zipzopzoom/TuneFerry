# Plan: Package TuneFerry as a Flatpak bundle

Status: **implemented 2026-11-27** (plan written 2026-11-24). Kept for its background notes.
Differences from the plan: app ID `io.github.zipzopzoom.TuneFerry`; `--filesystem=home:ro` instead
of `xdg-music:ro` (libraries often live outside ~/Music); the manifest installs a prebuilt wheel
from `dist/` (built by `build.sh` or the release workflow) instead of building from the source
tree; the app icon is `data/icons/tuneferry.svg`. The base runtime's ffmpeg has all needed codecs
without `codecs-extra` (checked on 26.08).

This document is self-contained: it records what was investigated, the decisions taken,
the open questions, and the exact steps to execute. To resume, open a Claude Code session
in the repo and say e.g. *"Execute packaging/flatpak/PLAN.md"* (answer the open questions
first, see §1).

---

## 1. Open decisions (answer before executing)

| # | Question | Default / recommendation |
|---|----------|--------------------------|
| 1 | **App ID** (reverse DNS, must be a domain/account you control) | `io.github.<github-user>.TuneFerry` |
| 2 | **Local bundle only, or Flathub submission later?** | Local bundle. Flathub would additionally need a git source pinned to a tag, screenshots in metainfo, and probably narrower filesystem permissions. |
| 3 | **Filesystem access for the music library** | `xdg-music:ro` + removable media mounts (see §4). Alternatives: `home:ro`, or a specific path (other disk / NAS). |

Everywhere below, `<APP_ID>` stands for the answer to question 1.

---

## 2. Facts established during investigation (2026-11-24)

### Project
- Python package in `src/tuneferry/`, setuptools build (`pyproject.toml`), version `0.1.0`,
  license CC0-1.0, `requires-python >= 3.10`.
- Runtime dependency: `mutagen>=1.46`. GUI extra: `PySide6>=6.5`.
- Entry points: `tuneferry = tuneferry.cli:main` (console), `tuneferry-gui = tuneferry.gui:main` (GUI).
- GUI only uses **QtCore, QtGui, QtWidgets** → `PySide6-Essentials` (+ `shiboken6`) is enough.
- ffmpeg is invoked as an external binary. `formats.find_ffmpeg()` checks the explicit path,
  then `$TUNEFERRY_FFMPEG`, then `shutil.which("ffmpeg")`.
- Config/cache dirs come from `paths.py`, which respects `XDG_CONFIG_HOME` / `XDG_CACHE_HOME`
  (overrides: `TUNEFERRY_CONFIG_DIR`, `--config-dir`).
- Sync writes temp files and renames them into place (atomic writes), plus a
  `.tuneferry-manifest.json` in the target root, so the target must be a real path that
  supports rename (not a document-portal FUSE path).
- No app icon, `.desktop` file or AppStream metainfo exist yet.
- `.gitignore` already ignores `build/`, `dist/`, etc. (not the flatpak build dirs).

### Host tooling (Fedora, kernel 7.3, x86_64)
- `/usr/bin/flatpak` and `/usr/bin/flatpak-builder` are installed.
- Remote `flathub` is configured (system).
- Installed: `org.freedesktop.Platform` 24.08/25.08/26.08, `org.freedesktop.Sdk` 25.08/26.08,
  `org.freedesktop.Platform.codecs-extra` 25.08-extra/26.08-extra, `org.kde.Platform` 6.11.
- Flathub has **no PySide BaseApp** (`io.qt.PySide.BaseApp` is not listed), so PySide6
  must come from pip wheels.

### Runtime `org.freedesktop.Platform//26.08`
- Python **3.14.9**.
- Ships **`/usr/bin/ffmpeg`**, so no need to build ffmpeg in the manifest.
- Encoders present (everything TuneFerry's output formats need):
  `libmp3lame`, `aac`, `libvorbis`, `libopus`, `flac`, `alac`, `pcm_s16le`, `pcm_s24be`
  (and the other pcm variants).
- Decoders present: `mp3`/`mp3float`, `aac`, `alac`, `vorbis`, `opus`/`libopus`, `flac`,
  `wmav2`, `wmapro`, `wmalossless`, `ape`, `wavpack`, `dsd_lsbf`/`dsd_msbf`, `mpc7`/`mpc8`,
  `pcm_*`.
  - **Caveat:** this was checked with `codecs-extra 26.08-extra` installed. On a machine
    without that extension, some decoders (AAC in particular) may be missing. Verify
    (§7, step 5).

---

## 3. Architecture decisions

1. **Runtime:** `org.freedesktop.Platform//26.08` + `org.freedesktop.Sdk//26.08`.
   - Not KDE: PySide6 wheels bundle their own Qt anyway, so the KDE runtime's Qt would be unused.
   - Not building PySide6 from source: slow and fragile.
2. **Python deps:** pinned wheels for `mutagen`, `PySide6-Essentials` and `shiboken6`,
   generated into `python3-requirements.json` with
   [`flatpak-pip-generator`](https://github.com/flatpak/flatpak-builder-tools/tree/master/pip)
   (URLs + sha256 → offline, reproducible build). Use the PySide6 version that has a
   `cp314`/abi3 manylinux x86_64 wheel compatible with Python 3.14
   (PySide6 wheels are abi3: `cp39-abi3`; check the manylinux glibc tag against the runtime).
3. **ffmpeg:** use the runtime's `/usr/bin/ffmpeg`, found on PATH. **No code changes.**
4. **File access:** static `--filesystem` permissions, **not** the file-chooser portal.
   Reason: portal paths (`/run/user/<uid>/doc/...`) are per-session proxies. They break saved
   profile paths, CLI/cron reuse, and atomic rename/manifest writes. The PySide6 wheel's
   Qt uses its own (non-portal) QFileDialog by default, which is what we want. Do **not**
   set `QT_QPA_PLATFORMTHEME=xdgdesktopportal`.
5. **Default command:** `tuneferry-gui`. The CLI is reached with `--command=tuneferry`.
6. **Profiles/cache** live in `~/.var/app/<APP_ID>/config/tuneferry` and
   `~/.var/app/<APP_ID>/cache/tuneferry` (Flatpak sets the XDG folder variables, which
   `paths.py` already honours). GUI and CLI inside the Flatpak share them. They are
   separate from a host pip install. Accepted, and to be documented.
7. **Architecture:** x86_64 first. aarch64 just means adding its wheels to the
   requirements JSON (`flatpak-pip-generator` can be run per arch or edited with
   `only-arches`).

---

## 4. Files to create

All under `packaging/flatpak/` (keeps the Python package untouched):

| File | Content |
|------|---------|
| `<APP_ID>.yml` | Manifest (template below) |
| `python3-requirements.json` | Generated by flatpak-pip-generator |
| `<APP_ID>.desktop` | `Exec=tuneferry-gui`, `Icon=<APP_ID>`, `Categories=AudioVideo;Audio;Utility;`, `Terminal=false`, keywords: music, sync, DAP, convert, ffmpeg |
| `<APP_ID>.metainfo.xml` | AppStream: `<id>`, name TuneFerry, summary from pyproject description, `metadata_license` CC0-1.0, `project_license` CC0-1.0, `<launchable type="desktop-id">`, description (adapted from README intro), `<releases><release version="0.1.0" date="..."/>`, `<content_rating type="oars-1.1"/>`, developer info |
| `<APP_ID>.svg` | New simple scalable icon (e.g. DAP/player shape + sync arrows) |
| `build.sh` | Wrapper: build → install → export → bundle (commands in §6) |

Also:
- `.gitignore`: add `build-flatpak/`, `.flatpak-builder/`, `repo/`, `*.flatpak`.
- `README.md`: add a "Flatpak" section (build, install bundle, CLI usage via
  `flatpak run --command=tuneferry`, cron example, granting extra folders with
  `flatpak override`, where profiles live).

### Manifest template (`packaging/flatpak/<APP_ID>.yml`)

```yaml
id: <APP_ID>
runtime: org.freedesktop.Platform
runtime-version: '26.08'
sdk: org.freedesktop.Sdk
command: tuneferry-gui
finish-args:
  - --share=ipc
  - --socket=wayland
  - --socket=fallback-x11
  - --device=dri
  - --filesystem=xdg-music:ro        # source library (see decision #3)
  - --filesystem=/run/media           # DAPs / SD cards (udisks, Fedora)
  - --filesystem=/media
  - --filesystem=/mnt
  - --filesystem=xdg-run/gvfs         # MTP devices via gvfs
modules:
  - python3-requirements.json
  - name: tuneferry
    buildsystem: simple
    build-commands:
      - pip3 install --prefix=/app --no-deps --no-build-isolation .
      - install -Dm644 packaging/flatpak/<APP_ID>.desktop -t /app/share/applications
      - install -Dm644 packaging/flatpak/<APP_ID>.metainfo.xml -t /app/share/metainfo
      - install -Dm644 packaging/flatpak/<APP_ID>.svg /app/share/icons/hicolor/scalable/apps/<APP_ID>.svg
    sources:
      - type: dir
        path: ../..
```

Notes:
- `--no-build-isolation` requires `setuptools>=68` to be available in the SDK. If it isn't,
  add `setuptools` (and `wheel`) to the pip-generator requirements.
- The `dir` source copies the whole repo. Consider `skip:` entries for `build/`, `.idea/`,
  `.venv/`, `build-flatpak/`, `repo/`, `.flatpak-builder/`, or else flatpak-builder may
  recurse into its own state dir.

---

## 5. Generating Python requirements

```bash
# get the generator (outside the repo, e.g. in a tools dir)
git clone https://github.com/flatpak/flatpak-builder-tools.git ~/tools/flatpak-builder-tools
pip install --user requirements-parser   # generator dependency

cd packaging/flatpak
python3 ~/tools/flatpak-builder-tools/pip/flatpak-pip-generator \
    --runtime=org.freedesktop.Sdk//26.08 \
    --prefer-wheels=PySide6-Essentials,shiboken6 \
    --output python3-requirements \
    mutagen PySide6-Essentials
```

Check that the resulting JSON references manylinux **x86_64** wheels for PySide6-Essentials
and shiboken6 (not sdists) and a `py3-none-any` wheel or sdist for mutagen. Pin the
versions (`mutagen==X`, `PySide6-Essentials==Y`) so future runs are reproducible.

---

## 6. Build and bundle

```bash
cd /home/jerko/PycharmProjects/TuneFerry

# build + install locally for testing
flatpak-builder --user --install --force-clean --repo=repo \
    build-flatpak packaging/flatpak/<APP_ID>.yml

# single-file bundle for distribution
flatpak build-bundle repo TuneFerry.flatpak <APP_ID> \
    --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo
```

Installing on another machine: `flatpak install --user TuneFerry.flatpak` (pulls
`org.freedesktop.Platform//26.08` from Flathub automatically thanks to `--runtime-repo`).

Usage after install:
```bash
flatpak run <APP_ID>                                      # GUI
flatpak run --command=tuneferry <APP_ID> formats            # CLI
flatpak run --command=tuneferry <APP_ID> sync -p fiio -q    # e.g. in cron
flatpak override --user --filesystem=/data/music:ro <APP_ID>   # extra library location
```

---

## 7. Verification checklist

1. `flatpak run --command=tuneferry <APP_ID> --version` prints `0.1.0`.
2. `flatpak run --command=tuneferry <APP_ID> formats`: ffmpeg found at `/usr/bin/ffmpeg`,
   an encoder listed for every output format (mp3, aac, ogg, opus, flac, alac, wav, aiff).
3. Tests inside the sandbox (pytest isn't in the bundle, so either use the SDK or
   a smoke test):
   ```bash
   flatpak run --devel --command=sh <APP_ID> -c 'python3 -c "import tuneferry.gui, tuneferry.sync, mutagen; print(\"ok\")"'
   ```
   Optionally run the test suite with the SDK: `flatpak run --devel --filesystem=$PWD --command=sh <APP_ID>`,
   then `pip install --user pytest && python3 -m pytest tests`.
4. GUI starts under Wayland (`flatpak run <APP_ID>`) and X11
   (`flatpak run --nosocket=wayland <APP_ID>`). File dialogs show real paths.
5. **codecs-extra caveat:** confirm AAC/m4a sources decode. If unsure, test on a system
   or user installation without `org.freedesktop.Platform.codecs-extra`. If decoding fails,
   document that it's required or add it to the manifest (`add-extensions`), or note it in the README.
6. End-to-end: `sync -s ~/Music -t /run/media/$USER/<stick>/Music --dry-run`, then a real
   sync including one conversion (e.g. FLAC → MP3). Check that atomic rename and
   `.tuneferry-manifest.json` work on the mounted device. Re-run to confirm everything is skipped.
7. Lint:
   ```bash
   flatpak install flathub org.flathub.flatpak-builder-lint
   flatpak run --command=flatpak-builder-lint org.flathub.flatpak-builder-lint manifest packaging/flatpak/<APP_ID>.yml
   flatpak run --command=flatpak-builder-lint org.flathub.flatpak-builder-lint repo repo
   appstreamcli validate packaging/flatpak/<APP_ID>.metainfo.xml
   desktop-file-validate packaging/flatpak/<APP_ID>.desktop
   ```

---

## 8. Known risks

- **Size:** PySide6-Essentials + shiboken6 wheels add about 150 MB installed.
- **Python 3.14 compatibility** of the chosen PySide6 wheel: pick a release with abi3
  wheels that support 3.14 (6.8+ should be fine; verify at build time).
- **glibc/manylinux tag** of the PySide6 wheel must be ≤ the runtime's glibc (26.08 is
  recent, so this should be fine).
- **Sandbox paths:** sources outside `~/Music` need a `flatpak override`. Profiles
  created with a host install are not visible to the Flatpak (different config dir).
- **MTP via gvfs** still can't rename files (same as outside Flatpak): use
  `--no-atomic-writes`, as the README already says.
- **Cron + `flatpak run`** works without a graphical session for the CLI. If it complains
  about the D-Bus session bus, set `DBUS_SESSION_BUS_ADDRESS` or run from a systemd user timer.
