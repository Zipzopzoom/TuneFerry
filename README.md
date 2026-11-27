# TuneFerry

Synchronize a music library to a digital audio player (DAP), SD card or any folder:
converting formats the player can't handle, reorganising files with a naming template,
and only transferring what isn't on the target yet. Includes a GUI and a CLI that share
the same saved profiles, so you can set something up in the GUI and then automate it.

Runs on Linux, macOS and Windows (pure Python + ffmpeg).

## About this project: written by AI

TuneFerry is a hobby project. I use it to find out what is possible when an application is
developed entirely by AI. **I did not write this code.** All of it was written by an AI coding
assistant (Claude, using Claude Code): the code, the tests, the GUI design, the screenshots and
this README. My part was deciding what the application should do, describing features and
problems in plain language, trying the results, and choosing what to keep.

Please judge the code with that in mind. I don't claim authorship of it, and it hasn't had the
line-by-line review that hand-written, professionally maintained software would get.

## License

TuneFerry is dedicated to the public domain under
[CC0 1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/) (see [LICENSE](LICENSE)).
I claim no copyright or other rights in any part of this project. To the extent I hold any,
I waive them: you may copy, modify, distribute and use it, also commercially, without asking
and without crediting anyone. It comes without any warranty.

## Screenshots

The plan of a preview: what will be converted, copied or deleted and why. The bar at the bottom
shows how much of the player's storage the sync will use.

![Plan of a preview, with the storage meter](screenshots/plan-light.png)

| Library & layout | Conversion |
|---|---|
| ![Library folders, naming template and exclusion rules](screenshots/library-light.png) | ![Player formats, conversion settings and what happens to each kind of file](screenshots/conversion-light.png) |

<details>
<summary>Dark theme (Options › Appearance, or follows the desktop)</summary>

![Plan in the dark theme](screenshots/plan-dark.png)

| Library & layout | Conversion | Options |
|---|---|---|
| ![Library page, dark](screenshots/library-dark.png) | ![Conversion page, dark](screenshots/conversion-dark.png) | ![Options page, dark](screenshots/options-dark.png) |

</details>

## Installation

### Ready-made downloads

Each [release](https://github.com/Zipzopzoom/TuneFerry/releases) has apps that need no Python.
The Flatpak uses the ffmpeg of its runtime. The Windows and macOS apps do not include ffmpeg:
if none is installed, they offer to download a ready-made build directly from its publisher
(gyan.dev for Windows, Martin Riedl for macOS; GPL-3.0). The download is checked against a known
checksum and stored in your user data folder. You can also install ffmpeg yourself, see below.

| System | File | How to install |
|--------|------|----------------|
| Linux | `TuneFerry-<version>-linux-x86_64.flatpak` | `flatpak install --user TuneFerry-<version>-linux-x86_64.flatpak` (fetches the runtime from Flathub), then start TuneFerry from the app menu |
| Windows 10/11 (64-bit) | `TuneFerry-<version>-windows-x64.zip` | Unpack the zip anywhere and start `TuneFerry.exe` in the `TuneFerry` folder |
| macOS 14+ (Apple Silicon) | `TuneFerry-<version>-macos-arm64.zip` | Unpack the zip and move `TuneFerry.app` to *Applications* |

The apps are not signed with a paid developer certificate, so the systems warn on first start:

- **Windows:** SmartScreen shows "Windows protected your PC". Choose **More info › Run anyway**.
- **macOS:** the first start is blocked. Open **System Settings › Privacy & Security** and choose
  **Open Anyway** for TuneFerry (or run `xattr -dr com.apple.quarantine /Applications/TuneFerry.app`).

**Flatpak notes:** the app can read your home folder and write to removable media
(`/run/media`, `/media`, `/mnt`, MTP devices). For a library elsewhere, grant access with
`flatpak override --user --filesystem=/path/to/music:ro io.github.zipzopzoom.TuneFerry`.
The command line works too: `flatpak run --command=tuneferry io.github.zipzopzoom.TuneFerry --help`.
Profiles of the Flatpak are stored in `~/.var/app/io.github.zipzopzoom.TuneFerry/config/tuneferry`,
separately from a pip installation.

The packaged apps include third-party software (Qt/PySide6, mutagen, Python) under their own
licenses; see `packaging/licenses/THIRD-PARTY-NOTICES.txt`. The license texts are inside each
download, and each release has the source code of the bundled (L)GPL components attached as
`TuneFerry-<version>-third-party-sources.tar`.

### With pip

TuneFerry is **not published on PyPI**, so `pip install tuneferry` will not work. Download the
source code first, then install it with pip from the downloaded folder.

1. Get the source, either with git:

   ```bash
   git clone https://github.com/Zipzopzoom/TuneFerry.git
   cd TuneFerry
   ```

   or without git: on the [GitHub page](https://github.com/Zipzopzoom/TuneFerry) choose
   **Code › Download ZIP**, unpack it and open a terminal in the unpacked folder
   (e.g. `TuneFerry-main`).

2. Create a virtual environment (recommended; many Linux distributions refuse system-wide
   `pip install`):

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate        # Windows: .venv\Scripts\activate
   ```

3. Install from the folder. The `.` means "this folder":

   ```bash
   pip install ".[gui]"             # CLI + Qt GUI (PySide6)
   pip install .                    # CLI only (depends on mutagen)
   pip install -e ".[gui,dev]"      # development: editable install + pytest
   ```

   The `tuneferry` and `tuneferry-gui` commands are then available while the virtual environment
   is active.

pip can also download and install in one step, straight from GitHub (needs git):

```bash
pip install "tuneferry[gui] @ git+https://github.com/Zipzopzoom/TuneFerry.git"
```

To update later, run `git pull` in the folder (or download the ZIP again) and repeat step 3.

You need **ffmpeg** on your `PATH` for conversion (copying works without it):

| OS      | Command                                               |
|---------|-------------------------------------------------------|
| Fedora  | `sudo dnf install ffmpeg` (RPM Fusion) or `ffmpeg-free` |
| Debian/Ubuntu | `sudo apt install ffmpeg`                       |
| macOS   | `brew install ffmpeg`                                 |
| Windows | `winget install Gyan.FFmpeg`                          |

Alternatively, set the ffmpeg path in the profile (`--ffmpeg`) or via `TUNEFERRY_FFMPEG`. On Windows
(x64) and macOS (Apple Silicon), `tuneferry get-ffmpeg` (or the button in the GUI) downloads a
ready-made ffmpeg from its publisher after asking you.
Check what is available with `tuneferry formats`.

## Quick start

```bash
# GUI
tuneferry-gui            # or: tuneferry gui [PROFILE]

# See what would happen (nothing is written)
tuneferry sync -s ~/Music -t /run/media/$USER/DAP/Music --dry-run

# Save a profile and run it
tuneferry profile save fiio -s ~/Music -t /run/media/$USER/DAP/Music \
    --supported mp3,aac,flac --format mp3 --bitrate 320 --max-sample-rate 48000
tuneferry sync -p fiio
```

## How syncing works

1. The source is scanned for audio files (hidden files and macOS `._*` files are ignored,
   plus anything matching the profile's `exclude` patterns).
   Tag filters in `exclude_tags` (`--exclude-tags`) leave out tracks by their tags, e.g.
   `genre=*christmas*,album=*xmas*`. Each rule is `field=pattern`, a case-insensitive
   wildcard matched against the whole value (every value, for multi-value tags such as
   several genres). Fields: artist, albumartist, album, title, genre, composer, date,
   year, track, disc, or `any` for all of them. A track matching any rule is skipped.
   With `skip_singles` (`--skip-singles`), tracks that are the only track of their album
   are left out too. Albums are matched by album + album artist tags (album + folder when
   there is no album artist, so compilations stay together). Tracks without an album tag
   count as singles. With `delete_orphans`, singles copied by an earlier sync are removed.
2. Tags are read (cached between runs, so rescans of large libraries are fast).
3. For each track, the conversion rules decide **copy** or **convert**, and the template
   produces the target path.
4. The target is compared against a manifest (`.tuneferry-manifest.json` in the target root):
   - target file missing → transfer
   - target file present and created by tuneferry, source unchanged → skip
   - target file present and created by tuneferry, source changed → transfer again
   - target file present but **not** created by tuneferry → skip (never overwritten)
5. Optional: files tuneferry created earlier that are no longer part of the plan (source
   deleted, template or format changed) are deleted, and empty folders removed.
   Files you put on the device yourself are never deleted. If the source looks empty
   (e.g. an unmounted network share) deletion is refused.

Writes go to a temporary file which is then renamed, so an interrupted sync (unplugged
device, Ctrl+C) never leaves half-written tracks. Folder artwork (`cover.jpg`,
`folder.jpg`, … configurable) follows its album to the new location.

Changing conversion settings (bitrate, MP3 CBR/VBR, sample rate, bit depth) re-converts
the affected files on the next sync. Use `--force` to re-transfer everything.

## Space check

Every plan (dry run or real sync) ends with a size summary, also shown above the plan in
the GUI, where a "Size" column lists each file's size on the target:

```
Source: 36.7 GiB · On target after sync: ~27.1 GiB (±1%) · Needs 27.6 GiB, 31.2 GiB free
```

* Copied files are exact. Converted files are estimated from duration × bitrate plus the
  embedded cover art: CBR MP3 within about 1% per file. VBR MP3, Vorbis, Opus and AAC vary
  per file with the music, but the total is within a few percent. Lossless conversions are
  estimated from the source's compression ratio (within about 15%).
* "Needs" is the additional space at the peak of the sync. It counts files rounded up to
  the device's allocation unit (often 128 KiB on exFAT cards), new folders, space freed by
  replaced or deleted files, and old files that stay until their replacement is renamed
  over them (atomic writes).
* If the plan clearly does not fit, a real sync stops before writing anything. Use
  `--ignore-space-check` (the GUI asks) to sync anyway; files that no longer fit then fail.
  When it only might not fit, a warning is shown.

## Conversion

| Mode          | Behaviour |
|---------------|-----------|
| `copy`        | Never convert. |
| `unsupported` | (default) Convert only formats not listed in `supported_formats`. |
| `all`         | Convert everything to the target format. With `avoid_lossy_transcode` (default on), lossy files the player supports are copied instead of being re-encoded. |

**MP3 encoding:** `mp3_mode` (`--mp3-mode cbr|vbr`) picks constant bitrate (default) or
LAME VBR. In VBR mode the bitrate selects the highest-quality `-V` preset whose typical
average fits within it (192 → V2 ≈ 190 kbps, 320 → V0 ≈ 245 kbps).
Supported lossy files (e.g. MP3s when the player plays MP3) are copied unchanged, so they
keep their original bitrate. Enable `reencode_above_bitrate` (`--reencode-above-bitrate`)
to re-encode those whose bitrate is more than 10% above the configured bitrate. They keep
their format in `unsupported` mode (a 320 kbps MP3 becomes a 192 kbps MP3). Re-encoding
lossy audio costs some quality, so this is off by default.

Output formats: `mp3`, `aac` (.m4a), `ogg` (Vorbis), `opus`, `flac`, `alac` (.m4a), `wav`, `aiff`.
Source formats recognised: mp3, aac/m4a, alac, ogg, opus, flac, wav, aiff, wma, ape, wavpack, dsd (dsf/dff), mpc.

**Hi-res limits:** `max_sample_rate` / `max_bit_depth` down-convert files the player
can't play (e.g. 24/192 FLAC → 16/48 FLAC). Resampling stays within the rate family
(88.2 kHz → 44.1 kHz, 96 kHz → 48 kHz). In `unsupported` mode the format is kept when
only the resolution needs reducing. DSD is converted to 24-bit PCM at ≤176.4 kHz.

Tags (artist, album artist, album, title, track/disc numbers, date, genre, composer)
and embedded cover art are preserved across all conversions.

## Naming templates

```
{albumartist}/[{year} - ]{album}/[{discmulti}-][{track:02} ]{title}
→ Pink Floyd/1973 - The Dark Side of the Moon/04 Time.mp3
```

* `{field}` inserts a tag; `{field:spec}` applies a Python format spec (`{track:02}` → `04`,
  `{artist:.1}` → first letter).
* `[ … ]` is an optional section, dropped if any field inside it is empty.
* `/` creates folders. `\[ \] \{ \}` are literal characters.
* `{source_path}` reproduces the source layout (preset "Keep source structure").

Run `tuneferry template` to list all fields and presets, or `tuneferry template '<tpl>'`
to preview. Missing tags fall back to "Unknown Artist" etc.; the title falls back to the
file name.

All names are made safe for FAT32/exFAT (what most DAPs and SD cards use) regardless of
the OS you sync from: illegal characters (`: ? * " < > |`, and `/` inside tags like
"AC/DC") are replaced, trailing dots/spaces and Windows reserved names (`CON`, `AUX`, …)
are handled, Unicode is NFC-normalised, components are limited to 255 bytes, and name
collisions are detected case-insensitively. `ascii_only` transliterates for players with
poor Unicode support.

## Profiles and automation

Profiles are JSON files in the per-user config directory (`tuneferry profile path`):

* Linux: `~/.config/tuneferry/profiles/` (respects `XDG_CONFIG_HOME`)
* macOS: `~/Library/Application Support/tuneferry/profiles/`
* Windows: `%APPDATA%\tuneferry\profiles\`

Override with `TUNEFERRY_CONFIG_DIR` or `--config-dir`.

```bash
tuneferry profile list
tuneferry profile show fiio
tuneferry profile save fiio --bitrate 256                # update one setting
tuneferry profile save fiio-opus --from fiio -f opus     # derive a new profile
tuneferry profile export fiio fiio.json                  # share / version-control
tuneferry profile import fiio.json --name fiio2
tuneferry sync -c fiio.json                              # run straight from a file
tuneferry sync -p fiio --bitrate 192 --save-as fiio-small  # override + save
```

Any profile setting can be overridden on the command line for one run.

Exit codes for scripts: `0` success, `1` some files failed, `2` configuration error
(e.g. target not mounted), `130` cancelled. Use `-q` for quiet output.

Example automation:

```bash
# cron (Linux/macOS): every hour, if the player is mounted
0 * * * *  [ -d /run/media/me/DAP ] && tuneferry sync -p fiio -q
```

```powershell
# Windows Task Scheduler action
tuneferry.exe sync -p fiio -q
```

## Notes for specific devices

* **Target must exist.** If the DAP isn't mounted, the sync aborts instead of filling the
  empty mount point on your system disk. Use `--mkdir` / "Create target folder" for
  intentionally new folders.
* **MTP devices** (many Android-based DAPs) have no drive letter on Windows; on Linux they
  appear under gvfs, which can't rename files. Disable atomic writes there
  (`--no-atomic-writes`), or better, sync to the SD card through a card reader or USB
  mass-storage mode.
* Conversions use all CPU cores (`--workers`) and are prepared in a local staging folder
  (in the cache directory), including all tag rewriting. Every file is then written to the
  player in one sequential pass, by at most 2 writers at a time, because slow flash media get
  slower with more parallel writes. Converted files go first, so the CPU never waits for the
  player.

## Development

```bash
pip install -e ".[gui,dev]"
pytest
```

### Releasing

Versions follow `YEAR.MONTH.PATCH` (e.g. `2026.11.0`, then `2026.11.1`, `2026.12.0`; no zero
padding) and come from the git tag, so there is no version number to edit in the code. To release:

```bash
git tag v2026.11.0
git push origin v2026.11.0
```

GitHub Actions then runs the tests and builds the wheel and source archive, the Linux Flatpak
(`packaging/flatpak/`), the Windows and macOS apps (`packaging/pyinstaller/`; each app runs a
self-check before it is archived) and an archive with the source code of the bundled (L)GPL
components (`packaging/licenses/fetch_sources.py`). Everything is published as a GitHub release
with generated release notes.

When changing the PySide6 version, update it in `packaging/pyinstaller/requirements.txt`,
`packaging/flatpak/update-requirements.py`, `packaging/licenses/fetch_sources.py` and
`packaging/licenses/make_qt_notices.py`, then run the two generator scripts.

The packages can also be built locally: `packaging/flatpak/build.sh` (needs `flatpak-builder`),
and on Windows/macOS `pip install -r packaging/pyinstaller/requirements.txt .` followed by
`python packaging/pyinstaller/build.py`. Between releases, `tuneferry --version` shows a
development version such as `2026.11.1.dev3+g1a2b3c4`.

Layout (`src/tuneferry/`):

| Module         | Purpose |
|----------------|---------|
| `cli.py`       | argparse CLI |
| `gui/`         | PySide6 GUI: `window.py` (main window), `widgets.py`, `theme.py` (colours, stylesheet), `workers.py` (background threads) |
| `breakdown.py` | per-format summary of a plan, shown in the GUI |
| `sync.py`      | planning, manifest, execution |
| `converter.py` | ffmpeg invocation, tag/cover writing |
| `metadata.py`  | tag reading (mutagen) and tag cache |
| `naming.py`    | templates and filename sanitising |
| `config.py`    | profile model and storage |
| `formats.py`   | format table, ffmpeg discovery |
| `ffmpeg_download.py` | optional ffmpeg download (Windows/macOS), on request |
| `paths.py`     | per-OS config/cache/data directories |

The README screenshots are generated from the real GUI with a small demo library (needs ffmpeg;
your own profiles and settings are not touched):

```bash
cd screenshots && QT_QPA_PLATFORM=offscreen ../.venv/bin/python make_screenshots.py
```
