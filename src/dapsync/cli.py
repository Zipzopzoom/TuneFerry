"""Command line interface."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import threading
from pathlib import Path

from . import __version__
from .config import CONVERSION_MODES, MP3_MODES, Profile, ProfileStore, load_profile_file, save_profile_file
from .formats import OUTPUT_FORMATS, SOURCE_FORMATS, available_encoders, find_ffmpeg, pick_encoder
from .metadata import TagCache
from .naming import FIELDS, SAMPLE_VALUES, TEMPLATE_PRESETS, TemplateError, render_template
from .sync import ActionKind, Event, InsufficientSpace, SyncEngine, SyncError

EXIT_OK, EXIT_FAILURES, EXIT_USAGE, EXIT_CANCELLED = 0, 1, 2, 130


def _csv(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


def _optional_int(value: str) -> int | None:
    return None if value.lower() in ("", "none", "0", "off") else int(value)


def add_profile_options(p: argparse.ArgumentParser) -> None:
    """Options that override (or define) profile settings."""
    g = p.add_argument_group("profile settings (override the loaded profile)")
    g.add_argument("-s", "--source", help="source music folder")
    g.add_argument("-t", "--target", help="target folder, e.g. the mounted DAP")
    g.add_argument("--template", help="target naming template (see 'dapsync template --help')")
    g.add_argument("--preset", choices=list(TEMPLATE_PRESETS), metavar="NAME", help="use a named template preset")
    g.add_argument("--mode", choices=list(CONVERSION_MODES), help="conversion mode")
    g.add_argument("-f", "--format", dest="target_format", choices=list(OUTPUT_FORMATS), help="conversion target format")
    g.add_argument("-b", "--bitrate", type=int, help="bitrate in kbps for lossy formats")
    g.add_argument("--mp3-mode", choices=list(MP3_MODES), help="MP3 encoding: constant or variable bitrate")
    g.add_argument("--supported", type=_csv, metavar="FMT,...", help="formats the player plays natively")
    # SUPPRESS: the attribute only exists if the flag was given, since "none" is a valid value.
    g.add_argument("--max-sample-rate", type=_optional_int, default=argparse.SUPPRESS, metavar="HZ|none",
                   help="down-convert audio above this sample rate")
    g.add_argument("--max-bit-depth", type=_optional_int, choices=[None, 16, 24], default=argparse.SUPPRESS,
                   metavar="16|24|none", help="down-convert audio above this bit depth")
    g.add_argument("--avoid-lossy-transcode", action=argparse.BooleanOptionalAction, default=None)
    g.add_argument("--reencode-above-bitrate", action=argparse.BooleanOptionalAction, default=None,
                   help="re-encode lossy files above the bitrate even if the player supports them")
    g.add_argument("--compact-tags", action=argparse.BooleanOptionalAction, default=None,
                   help="minimal MP3 tags (core fields, small cover, ID3v1) for car stereos")
    g.add_argument("--extras", type=_csv, metavar="GLOB,...", help="extra files to copy with albums, e.g. cover.jpg")
    g.add_argument("--exclude", type=_csv, metavar="GLOB,...", help="source paths to ignore")
    g.add_argument("--delete-orphans", action=argparse.BooleanOptionalAction, default=None,
                   help="delete files dapsync previously wrote that are no longer in the source")
    g.add_argument("--exclude-tags", type=_csv, metavar="FIELD=GLOB,...",
                   help="skip tracks whose tags match, e.g. genre=*christmas*,album=*xmas*")
    g.add_argument("--skip-singles", action=argparse.BooleanOptionalAction, default=None,
                   help="leave out tracks that are the only track of their album")
    g.add_argument("--ascii-only", action=argparse.BooleanOptionalAction, default=None, help="ASCII-only file names")
    g.add_argument("--atomic-writes", action=argparse.BooleanOptionalAction, default=None,
                   help="write via temp file + rename (disable for MTP mounts)")
    g.add_argument("-j", "--workers", type=int, help="parallel conversions (0 = CPU count)")
    g.add_argument("--ffmpeg", help="path to the ffmpeg executable")


def apply_overrides(profile: Profile, args: argparse.Namespace) -> Profile:
    for attr in ("source", "target", "template", "extras", "exclude", "exclude_tags", "delete_orphans", "skip_singles",
                 "ascii_only", "atomic_writes", "workers", "ffmpeg"):
        value = getattr(args, attr, None)
        if value is not None:
            setattr(profile, attr, value)
    if getattr(args, "preset", None):
        profile.template = TEMPLATE_PRESETS[args.preset]
    c = profile.conversion
    for attr in ("mode", "target_format", "bitrate", "mp3_mode", "avoid_lossy_transcode",
                 "reencode_above_bitrate", "compact_tags"):
        value = getattr(args, attr, None)
        if value is not None:
            setattr(c, attr, value)
    if getattr(args, "supported", None) is not None:
        c.supported_formats = args.supported
    for attr in ("max_sample_rate", "max_bit_depth"):
        if hasattr(args, attr):
            setattr(c, attr, getattr(args, attr))
    return profile


def load_base_profile(args: argparse.Namespace, store: ProfileStore) -> Profile:
    if getattr(args, "config", None):
        return load_profile_file(args.config)
    if getattr(args, "profile", None):
        return store.load(args.profile)
    return Profile(name="adhoc")


# --------------------------------------------------------------------------- commands


class ConsoleReporter:
    def __init__(self, verbosity: int):
        self.verbosity = verbosity
        self.lock = threading.Lock()
        self.tty = sys.stderr.isatty()

    def __call__(self, ev: Event) -> None:
        with self.lock:
            if ev.kind == "log":
                if ev.level >= logging.WARNING or self.verbosity >= 1:
                    tag = {logging.WARNING: "warning: ", logging.ERROR: "error: "}.get(ev.level, "")
                    self._line(f"{tag}{ev.message}", sys.stderr if ev.level >= logging.WARNING else sys.stdout)
            elif ev.kind == "phase":
                if self.verbosity >= 1:
                    self._line(f"== {ev.message}")
            elif ev.kind == "progress":
                if ev.action is None:  # tag reading
                    if self.tty and self.verbosity >= 0:
                        sys.stderr.write(f"\r{ev.message}: {ev.current}/{ev.total}")
                        sys.stderr.flush()
                        if ev.current == ev.total:
                            sys.stderr.write("\n")
                elif self.verbosity >= 0:
                    width = len(str(ev.total))
                    self._line(f"[{ev.current:>{width}}/{ev.total}] {ev.message}")

    @staticmethod
    def _line(text: str, stream=None) -> None:
        stream = stream or sys.stdout
        try:
            stream.write(text + "\n")
        except UnicodeEncodeError:  # legacy Windows consoles
            stream.write(text.encode(stream.encoding or "ascii", "replace").decode(stream.encoding or "ascii") + "\n")
        stream.flush()


def cmd_sync(args: argparse.Namespace, store: ProfileStore) -> int:
    profile = apply_overrides(load_base_profile(args, store), args)
    if args.save_as:
        profile.name = args.save_as
        path = store.save(profile)
        print(f"Saved profile '{profile.name}' to {path}")

    verbosity = -1 if args.quiet else args.verbose
    reporter = ConsoleReporter(verbosity)
    cancel = threading.Event()

    def on_sigint(signum, frame):
        if cancel.is_set():
            raise KeyboardInterrupt
        print("\nCancelling after running jobs stop... (Ctrl+C again to abort)", file=sys.stderr)
        cancel.set()

    previous = signal.signal(signal.SIGINT, on_sigint)
    try:
        engine = SyncEngine(
            profile,
            dry_run=args.dry_run,
            force=args.force,
            create_target=args.mkdir,
            reporter=reporter,
            cancel=cancel,
            tag_cache=None if args.no_cache else TagCache(),
            ignore_space=args.ignore_space_check,
        )
        plan = engine.build_plan()
        if verbosity == 0 and plan.space:  # at -v and above it was already logged
            print(plan.space.summary())
        if args.dry_run and args.verbose >= 2:
            for a in plan.actions:
                if a.kind is ActionKind.SKIP:
                    print(f"skip     {a.target_rel}  [{a.reason}]")
        if args.dry_run and verbosity >= 0 and args.verbose < 1:
            reporter.verbosity = 1  # show the planned actions in a dry run
        result = engine.execute(plan)
    except SyncError as exc:
        print(f"error: {exc}", file=sys.stderr)
        if isinstance(exc, InsufficientSpace):
            print("Free up space, sync less (filters, lower bitrate), or use --ignore-space-check.", file=sys.stderr)
        return EXIT_CANCELLED if cancel.is_set() else EXIT_USAGE
    finally:
        signal.signal(signal.SIGINT, previous)

    for src, err in result.errors[:50]:
        print(f"failed: {src}: {err}", file=sys.stderr)
    print(result.summary())
    if result.cancelled:
        return EXIT_CANCELLED
    return EXIT_FAILURES if result.failed else EXIT_OK


def cmd_profile(args: argparse.Namespace, store: ProfileStore) -> int:
    action = args.profile_cmd
    if action == "list":
        names = store.names()
        if not names:
            print(f"No profiles yet (stored in {store.directory}).")
        for name in names:
            try:
                p = store.load(name)
                print(f"{name:20} {p.source} -> {p.target}  [{p.conversion.mode}/{p.conversion.target_format}]")
            except Exception as exc:
                print(f"{name:20} <unreadable: {exc}>")
        return EXIT_OK
    if action == "path":
        print(store.directory)
        return EXIT_OK
    if action == "show":
        import json

        print(json.dumps(store.load(args.name).to_dict(), indent=2, ensure_ascii=False))
        return EXIT_OK
    if action == "delete":
        store.delete(args.name)
        print(f"Deleted profile '{args.name}'")
        return EXIT_OK
    if action == "save":
        if args.copy_from:
            profile = store.load(args.copy_from)
        elif store.exists(args.name):
            profile = store.load(args.name)
        else:
            profile = Profile()
        profile.name = args.name
        apply_overrides(profile, args)
        errors = profile.validate(require_paths=False)
        if errors:
            for e in errors:
                print(f"error: {e}", file=sys.stderr)
            return EXIT_USAGE
        print(f"Saved profile '{profile.name}' to {store.save(profile)}")
        return EXIT_OK
    if action == "export":
        save_profile_file(store.load(args.name), args.file)
        print(f"Exported '{args.name}' to {args.file}")
        return EXIT_OK
    if action == "import":
        profile = load_profile_file(args.file)
        if args.name:
            profile.name = args.name
        print(f"Imported '{profile.name}' to {store.save(profile)}")
        return EXIT_OK
    raise AssertionError(action)


def cmd_template(args: argparse.Namespace, store: ProfileStore) -> int:
    if args.template is None:
        print("Presets:")
        for name, tpl in TEMPLATE_PRESETS.items():
            print(f"  {name:38} {tpl}")
        print("\nFields:")
        for name, desc in FIELDS.items():
            print(f"  {{{name}}}".ljust(16) + desc)
        print("\nSyntax: {field} or {field:spec} (Python format spec, e.g. {track:02});")
        print("        [ ... ] drops the bracketed part if a field inside is empty; '/' separates folders.")
        return EXIT_OK
    try:
        print(render_template(args.template, SAMPLE_VALUES, ".mp3"))
    except TemplateError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    return EXIT_OK


def cmd_formats(args: argparse.Namespace, store: ProfileStore) -> int:
    ffmpeg = find_ffmpeg(args.ffmpeg)
    print(f"ffmpeg: {ffmpeg or 'NOT FOUND - conversion unavailable'}")
    print("\nOutput formats:")
    for fmt in OUTPUT_FORMATS.values():
        enc = pick_encoder(fmt, ffmpeg) if ffmpeg and available_encoders(ffmpeg) else None
        status = f"encoder {enc}" if enc else "unavailable"
        print(f"  {fmt.name:6} {fmt.extension:6} {fmt.description:24} {status}")
    print("\nRecognised source formats:", ", ".join(SOURCE_FORMATS))
    return EXIT_OK


def cmd_get_ffmpeg(args: argparse.Namespace, store: ProfileStore) -> int:
    from .ffmpeg_download import DownloadError, download_ffmpeg, download_source, install_dir

    existing = find_ffmpeg()
    if existing and not args.force:
        print(f"ffmpeg is already available: {existing}")
        return EXIT_OK
    source = download_source()
    if source is None:
        print("No ffmpeg download is available for this system. Install ffmpeg with your package manager,\n"
              "e.g. 'sudo dnf install ffmpeg' or 'sudo apt install ffmpeg'.", file=sys.stderr)
        return EXIT_USAGE
    print("DapSync can download:\n" + source.describe())
    print(f"It will be stored in {install_dir()}")
    if not args.yes and input("Download now? [y/N] ").strip().lower() not in ("y", "yes"):
        print("Cancelled.")
        return EXIT_OK
    try:
        path = download_ffmpeg()
    except DownloadError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAILURES
    print(f"Installed {path}")
    return EXIT_OK


def cmd_gui(args: argparse.Namespace, store: ProfileStore) -> int:
    try:
        from .gui import main as gui_main
    except ImportError as exc:
        print(f"error: the GUI needs PySide6 (pip install 'dapsync[gui]'): {exc}", file=sys.stderr)
        return EXIT_USAGE
    return gui_main([args.profile] if args.profile else [])


# --------------------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dapsync", description="Sync and convert music to a digital audio player.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--config-dir", type=Path, help="profile directory (default: per-user config dir)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("sync", help="synchronize source to target")
    src = p.add_mutually_exclusive_group()
    src.add_argument("-p", "--profile", help="name of a saved profile")
    src.add_argument("-c", "--config", type=Path, help="path to a profile JSON file")
    add_profile_options(p)
    p.add_argument("-n", "--dry-run", action="store_true", help="show what would happen, change nothing")
    p.add_argument("--force", action="store_true", help="re-transfer files even if up to date")
    p.add_argument("--ignore-space-check", action="store_true",
                   help="sync even if the estimated size does not fit on the target")
    p.add_argument("--mkdir", action="store_true", help="create the target folder if missing")
    p.add_argument("--no-cache", action="store_true", help="do not use the tag cache")
    p.add_argument("--save-as", metavar="NAME", help="save the effective settings as a profile")
    p.add_argument("-v", "--verbose", action="count", default=0, help="more output (-vv lists skipped files)")
    p.add_argument("-q", "--quiet", action="store_true", help="only print warnings, errors and the summary")
    p.set_defaults(func=cmd_sync)

    p = sub.add_parser("profile", help="manage saved profiles")
    psub = p.add_subparsers(dest="profile_cmd", required=True)
    psub.add_parser("list", help="list profiles")
    psub.add_parser("path", help="print the profile directory")
    psub.add_parser("show", help="print a profile as JSON").add_argument("name")
    psub.add_parser("delete", help="delete a profile").add_argument("name")
    ps = psub.add_parser("save", help="create or update a profile")
    ps.add_argument("name")
    ps.add_argument("--from", dest="copy_from", metavar="PROFILE", help="start from a copy of another profile")
    add_profile_options(ps)
    pe = psub.add_parser("export", help="write a profile to a JSON file")
    pe.add_argument("name")
    pe.add_argument("file", type=Path)
    pi = psub.add_parser("import", help="import a profile JSON file")
    pi.add_argument("file", type=Path)
    pi.add_argument("--name", help="store under a different name")
    p.set_defaults(func=cmd_profile)

    p = sub.add_parser("template", help="list template fields/presets or preview a template")
    p.add_argument("template", nargs="?", help="template to render with sample tags")
    p.set_defaults(func=cmd_template)

    p = sub.add_parser("formats", help="show supported formats and ffmpeg encoders")
    p.add_argument("--ffmpeg", help="path to the ffmpeg executable")
    p.set_defaults(func=cmd_formats)

    p = sub.add_parser("get-ffmpeg", help="download ffmpeg from its publisher (Windows and macOS)")
    p.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    p.add_argument("--force", action="store_true", help="download even if ffmpeg is already available")
    p.set_defaults(func=cmd_get_ffmpeg)

    p = sub.add_parser("gui", help="start the graphical interface")
    p.add_argument("profile", nargs="?", help="profile to open")
    p.set_defaults(func=cmd_gui)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
    store = ProfileStore(args.config_dir) if args.config_dir else ProfileStore()
    try:
        return args.func(args, store)
    except (KeyError, ValueError, OSError) as exc:
        msg = exc.args[0] if isinstance(exc, KeyError) and exc.args else exc
        print(f"error: {msg}", file=sys.stderr)
        return EXIT_USAGE
    except KeyboardInterrupt:
        return EXIT_CANCELLED


if __name__ == "__main__":
    raise SystemExit(main())
