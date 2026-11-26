"""Qt (PySide6) graphical interface."""

from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path

try:
    from PySide6.QtCore import QObject, QSettings, Qt, QThread, QTimer, Signal
    from PySide6.QtGui import QAction, QFont
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QComboBox,
        QFileDialog,
        QFormLayout,
        QGridLayout,
        QGroupBox,
        QHBoxLayout,
        QHeaderView,
        QInputDialog,
        QLabel,
        QLineEdit,
        QMainWindow,
        QMessageBox,
        QPlainTextEdit,
        QProgressBar,
        QPushButton,
        QSpinBox,
        QSplitter,
        QTabWidget,
        QTreeWidget,
        QTreeWidgetItem,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("PySide6 is required for the GUI: pip install 'dapsync[gui]'") from exc

from . import __version__
from .config import CONVERSION_MODES, MP3_MODES, Profile, ProfileStore, load_profile_file, save_profile_file
from .formats import OUTPUT_FORMATS, SOURCE_FORMATS, find_ffmpeg
from .metadata import TAG_FILTER_FIELDS, TagCache
from .naming import FIELDS, SAMPLE_VALUES, TEMPLATE_PRESETS, TemplateError, render_template
from .space import format_size
from .sync import ActionKind, Event, InsufficientSpace, Plan, SyncEngine, SyncError, SyncResult

SAMPLE_RATES = [None, 44100, 48000, 88200, 96000, 176400, 192000]
BIT_DEPTHS = [None, 16, 24]
CUSTOM_PRESET = "(custom)"


def _csv(text: str) -> list[str]:
    return [t.strip() for t in text.split(",") if t.strip()]


class SyncWorker(QObject):
    event = Signal(object)
    planned = Signal(object)
    finished = Signal(object, str)  # SyncResult | None, error message
    out_of_space = Signal(str)  # the plan does not fit; the user may retry with ignore_space

    def __init__(self, profile: Profile, dry_run: bool, force: bool, create_target: bool, ignore_space: bool = False):
        super().__init__()
        self.cancel = threading.Event()
        self.engine = SyncEngine(
            profile,
            dry_run=dry_run,
            force=force,
            create_target=create_target,
            reporter=self.event.emit,
            cancel=self.cancel,
            tag_cache=TagCache(),
            ignore_space=ignore_space,
        )

    def run(self) -> None:
        try:
            plan = self.engine.build_plan()
            self.planned.emit(plan)
            result = self.engine.execute(plan)
            self.finished.emit(result, "")
        except InsufficientSpace as exc:
            self.out_of_space.emit(str(exc))
            self.finished.emit(None, "")
        except SyncError as exc:
            self.finished.emit(None, str(exc))
        except Exception as exc:  # never let the worker thread die silently
            logging.exception("sync failed")
            self.finished.emit(None, f"unexpected error: {exc}")


class MainWindow(QMainWindow):
    def __init__(self, store: ProfileStore, initial_profile: str | None = None):
        super().__init__()
        self.store = store
        self.settings = QSettings("dapsync", "dapsync")
        self.thread: QThread | None = None
        self.worker: SyncWorker | None = None
        self.setWindowTitle(f"DapSync {__version__}")
        self.resize(980, 760)
        self._build_ui()
        self._refresh_profiles()
        name = initial_profile or self.settings.value("last_profile", "", str)
        if name and name in self.store.names():
            self.profile_combo.setCurrentText(name)
            self._load_profile(name)
        else:
            self._apply_profile(Profile())

    # ------------------------------------------------------------------ UI construction

    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)

        bar = QHBoxLayout()
        bar.addWidget(QLabel("Profile:"))
        self.profile_combo = QComboBox()
        self.profile_combo.setMinimumWidth(220)
        self.profile_combo.activated.connect(lambda _: self._load_profile(self.profile_combo.currentText()))
        bar.addWidget(self.profile_combo)
        for text, slot in (
            ("New", self._new_profile),
            ("Save", self._save_profile),
            ("Save as…", self._save_profile_as),
            ("Delete", self._delete_profile),
        ):
            btn = QPushButton(text)
            btn.clicked.connect(slot)
            bar.addWidget(btn)
        bar.addStretch(1)
        root.addLayout(bar)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_folders_tab(), "Folders && Layout")
        self.tabs.addTab(self._build_conversion_tab(), "Conversion")
        self.tabs.addTab(self._build_options_tab(), "Options")
        self.tabs.addTab(self._build_results_tab(), "Plan && Log")
        root.addWidget(self.tabs, 1)

        actions = QHBoxLayout()
        self.preview_btn = QPushButton("Preview (dry run)")
        self.preview_btn.clicked.connect(lambda: self._start(dry_run=True))
        self.sync_btn = QPushButton("Sync")
        self.sync_btn.setDefault(True)
        self.sync_btn.clicked.connect(lambda: self._start(dry_run=False))
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel)
        self.force_cb = QCheckBox("Force re-transfer")
        self.force_cb.setToolTip("Copy/convert every file again, even if it is up to date on the target")
        actions.addWidget(self.preview_btn)
        actions.addWidget(self.sync_btn)
        actions.addWidget(self.cancel_btn)
        actions.addWidget(self.force_cb)
        actions.addStretch(1)
        root.addLayout(actions)

        self.progress = QProgressBar()
        self.status = QLabel("Ready")
        root.addWidget(self.progress)
        root.addWidget(self.status)
        self.setCentralWidget(central)

        menu = self.menuBar().addMenu("&File")
        for text, slot in (("Import profile…", self._import_profile), ("Export profile…", self._export_profile)):
            act = QAction(text, self)
            act.triggered.connect(slot)
            menu.addAction(act)
        menu.addSeparator()
        quit_act = QAction("Quit", self)
        quit_act.triggered.connect(self.close)
        menu.addAction(quit_act)

    def _path_row(self, edit: QLineEdit, caption: str) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(edit, 1)
        btn = QPushButton("Browse…")

        def browse() -> None:
            start = edit.text() or str(Path.home())
            chosen = QFileDialog.getExistingDirectory(self, caption, start)
            if chosen:
                edit.setText(chosen)

        btn.clicked.connect(browse)
        row.addWidget(btn)
        return row

    def _build_folders_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        box = QGroupBox("Folders")
        form = QFormLayout(box)
        self.source_edit = QLineEdit()
        self.target_edit = QLineEdit()
        self.target_edit.setPlaceholderText("e.g. the mount point / drive letter of your DAP or its SD card")
        form.addRow("Source library:", self._path_row(self.source_edit, "Select music source folder"))
        form.addRow("Target (DAP):", self._path_row(self.target_edit, "Select target folder"))
        self.mkdir_cb = QCheckBox("Create target folder if it does not exist")
        form.addRow("", self.mkdir_cb)
        layout.addWidget(box)

        box = QGroupBox("Organisation on the target")
        form = QFormLayout(box)
        self.preset_combo = QComboBox()
        self.preset_combo.addItems([*TEMPLATE_PRESETS, CUSTOM_PRESET])
        self.preset_combo.activated.connect(self._preset_chosen)
        form.addRow("Preset:", self.preset_combo)
        self.template_edit = QLineEdit()
        self.template_edit.setFont(QFont("monospace"))
        self.template_edit.textChanged.connect(self._template_changed)
        self.template_edit.setToolTip(self._fields_help())
        form.addRow("Template:", self.template_edit)
        self.template_preview = QLabel()
        self.template_preview.setTextInteractionFlags(Qt.TextSelectableByMouse)
        form.addRow("Example:", self.template_preview)
        help_lbl = QLabel(
            "<small>{field} inserts a tag, {track:02} pads numbers, [ … ] is dropped when a field inside "
            "is empty, / creates folders. Hover the template for all fields.</small>"
        )
        help_lbl.setWordWrap(True)
        form.addRow("", help_lbl)
        self.ascii_cb = QCheckBox("ASCII-only file names (for players with poor Unicode support)")
        form.addRow("", self.ascii_cb)
        self.extras_edit = QLineEdit()
        self.extras_edit.setToolTip("Comma separated file name patterns copied along with each album")
        form.addRow("Extra files:", self.extras_edit)
        self.exclude_edit = QLineEdit()
        self.exclude_edit.setToolTip("Comma separated patterns (relative paths or names), e.g. Podcasts/*, *live*")
        form.addRow("Exclude:", self.exclude_edit)
        self.exclude_tags_edit = QLineEdit()
        self.exclude_tags_edit.setPlaceholderText("e.g. genre=*christmas*, album=*xmas*")
        self.exclude_tags_edit.setToolTip(
            "Comma separated field=pattern rules; tracks matching any rule are not synced.\n"
            "Patterns are case-insensitive wildcards (* and ?) matched against the whole value.\n"
            "Fields: " + ", ".join(TAG_FILTER_FIELDS) + " (any = every field)."
        )
        form.addRow("Exclude by tag:", self.exclude_tags_edit)
        self.skip_singles_cb = QCheckBox("Skip singles (tracks that are the only track of their album)")
        self.skip_singles_cb.setToolTip(
            "Albums are matched by album + album artist tags (or album + folder without an album artist). "
            "Tracks without an album tag count as singles."
        )
        form.addRow("", self.skip_singles_cb)
        layout.addWidget(box)
        layout.addStretch(1)
        return w

    def _build_conversion_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        box = QGroupBox("Conversion")
        form = QFormLayout(box)
        self.mode_combo = QComboBox()
        for key, desc in CONVERSION_MODES.items():
            self.mode_combo.addItem(desc, key)
        form.addRow("Mode:", self.mode_combo)
        self.format_combo = QComboBox()
        for fmt in OUTPUT_FORMATS.values():
            self.format_combo.addItem(f"{fmt.description} ({fmt.extension})", fmt.name)
        self.format_combo.currentIndexChanged.connect(lambda _: self._template_changed(self.template_edit.text()))
        form.addRow("Target format:", self.format_combo)
        self.bitrate_spin = QSpinBox()
        self.bitrate_spin.setRange(8, 512)
        self.bitrate_spin.setSingleStep(32)
        self.bitrate_spin.setSuffix(" kbps")
        form.addRow("Bitrate (lossy):", self.bitrate_spin)
        self.mp3_mode_combo = QComboBox()
        for key, desc in MP3_MODES.items():
            self.mp3_mode_combo.addItem(desc, key)
        form.addRow("MP3 encoding:", self.mp3_mode_combo)
        self.avoid_lossy_cb = QCheckBox("Never re-encode lossy files the player supports (avoids quality loss)")
        form.addRow("", self.avoid_lossy_cb)
        self.reencode_cb = QCheckBox("Re-encode lossy files above this bitrate, even if supported (smaller, some quality loss)")
        form.addRow("", self.reencode_cb)
        self.rate_combo = QComboBox()
        for r in SAMPLE_RATES:
            self.rate_combo.addItem("No limit" if r is None else f"{r / 1000:g} kHz", r)
        form.addRow("Max sample rate:", self.rate_combo)
        self.depth_combo = QComboBox()
        for d in BIT_DEPTHS:
            self.depth_combo.addItem("No limit" if d is None else f"{d} bit", d)
        form.addRow("Max bit depth:", self.depth_combo)
        layout.addWidget(box)

        box = QGroupBox("Formats the player supports natively")
        grid = QGridLayout(box)
        self.format_checks: dict[str, QCheckBox] = {}
        for i, name in enumerate(SOURCE_FORMATS):
            cb = QCheckBox(name)
            self.format_checks[name] = cb
            grid.addWidget(cb, i // 5, i % 5)
        layout.addWidget(box)

        box = QGroupBox("ffmpeg")
        form = QFormLayout(box)
        self.ffmpeg_edit = QLineEdit()
        self.ffmpeg_edit.setPlaceholderText("auto-detect from PATH")
        self.ffmpeg_edit.textChanged.connect(self._update_ffmpeg_status)
        row = QHBoxLayout()
        row.addWidget(self.ffmpeg_edit, 1)
        btn = QPushButton("Browse…")
        btn.clicked.connect(self._browse_ffmpeg)
        row.addWidget(btn)
        form.addRow("Executable:", row)
        self.ffmpeg_status = QLabel()
        form.addRow("Status:", self.ffmpeg_status)
        layout.addWidget(box)
        layout.addStretch(1)
        return w

    def _build_options_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        self.orphans_cb = QCheckBox("Delete files on the target that dapsync created but are no longer in the source")
        form.addRow(self.orphans_cb)
        self.atomic_cb = QCheckBox("Atomic writes (temp file + rename; disable for MTP/gvfs mounts)")
        form.addRow(self.atomic_cb)
        self.workers_spin = QSpinBox()
        self.workers_spin.setRange(0, 64)
        self.workers_spin.setSpecialValueText("Auto (CPU count)")
        form.addRow("Parallel conversions:", self.workers_spin)
        note = QLabel(
            "<small>Files already present on the target are never overwritten unless dapsync created them "
            "and the source has changed (or 'Force re-transfer' is ticked).</small>"
        )
        note.setWordWrap(True)
        form.addRow(note)
        return w

    def _build_results_tab(self) -> QWidget:
        splitter = QSplitter(Qt.Vertical)
        self.plan_tree = QTreeWidget()
        self.plan_tree.setHeaderLabels(["Action", "Target", "Size", "Reason", "Source"])
        self.plan_tree.setRootIsDecorated(False)
        self.plan_tree.setUniformRowHeights(True)
        self.plan_tree.header().setSectionResizeMode(QHeaderView.Interactive)
        self.plan_tree.setColumnWidth(0, 80)
        self.plan_tree.setColumnWidth(1, 380)
        self.plan_tree.setColumnWidth(2, 90)
        self.plan_tree.setColumnWidth(3, 220)
        self.plan_tree.headerItem().setTextAlignment(2, Qt.AlignRight | Qt.AlignVCenter)
        self.plan_tree.headerItem().setToolTip(
            2, "Size on the target: exact for copies, estimated (~) for conversions, negative for deletions"
        )
        self._last_plan: Plan | None = None

        # Filter bar: one toggle per action kind (with counts) plus a free-text filter.
        filters = QHBoxLayout()
        filters.addWidget(QLabel("Show:"))
        self.kind_filters: dict[ActionKind, QCheckBox] = {}
        for kind in ActionKind:
            cb = QCheckBox(kind.value)
            cb.setChecked(kind is not ActionKind.SKIP)
            cb.toggled.connect(lambda _: self._apply_plan_filter())
            self.kind_filters[kind] = cb
            filters.addWidget(cb)
        self.plan_filter_edit = QLineEdit()
        self.plan_filter_edit.setPlaceholderText("Filter by target, source or reason…")
        self.plan_filter_edit.setClearButtonEnabled(True)
        self._filter_timer = QTimer(self, singleShot=True, interval=150)  # debounce typing
        self._filter_timer.timeout.connect(self._apply_plan_filter)
        self.plan_filter_edit.textChanged.connect(lambda _: self._filter_timer.start())
        filters.addWidget(self.plan_filter_edit, 1)
        self.plan_count_label = QLabel()
        filters.addWidget(self.plan_count_label)

        top = QWidget()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addLayout(filters)
        self.space_label = QLabel()
        self.space_label.setWordWrap(True)
        self.space_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        tl.addWidget(self.space_label)
        tl.addWidget(self.plan_tree)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(20000)
        splitter.addWidget(top)
        splitter.addWidget(self.log_view)
        splitter.setSizes([400, 200])
        return splitter

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _fields_help() -> str:
        return "Fields:\n" + "\n".join(f"{{{k}}}  {v}" for k, v in FIELDS.items())

    def _preset_chosen(self, _index: int) -> None:
        name = self.preset_combo.currentText()
        if name in TEMPLATE_PRESETS:
            self.template_edit.setText(TEMPLATE_PRESETS[name])

    def _template_changed(self, text: str) -> None:
        match = next((n for n, t in TEMPLATE_PRESETS.items() if t == text), CUSTOM_PRESET)
        self.preset_combo.setCurrentText(match)
        fmt = self.format_combo.currentData() or "mp3"
        try:
            self.template_preview.setText(render_template(text, SAMPLE_VALUES, OUTPUT_FORMATS[fmt].extension))
            self.template_preview.setStyleSheet("")
        except TemplateError as exc:
            self.template_preview.setText(f"⚠ {exc}")
            self.template_preview.setStyleSheet("color: #c0392b;")

    def _browse_ffmpeg(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Locate ffmpeg")
        if path:
            self.ffmpeg_edit.setText(path)

    def _update_ffmpeg_status(self) -> None:
        found = find_ffmpeg(self.ffmpeg_edit.text().strip() or None)
        self.ffmpeg_status.setText(found or "not found – conversion unavailable (copy mode still works)")

    @staticmethod
    def _select_data(combo: QComboBox, value) -> None:
        idx = combo.findData(value)
        combo.setCurrentIndex(idx if idx >= 0 else 0)

    # ------------------------------------------------------------------ profile <-> form

    def _apply_profile(self, p: Profile) -> None:
        self.current_name = p.name
        self.source_edit.setText(p.source)
        self.target_edit.setText(p.target)
        self.template_edit.setText(p.template)
        self.ascii_cb.setChecked(p.ascii_only)
        self.extras_edit.setText(", ".join(p.extras))
        self.exclude_edit.setText(", ".join(p.exclude))
        self.exclude_tags_edit.setText(", ".join(p.exclude_tags))
        self.skip_singles_cb.setChecked(p.skip_singles)
        c = p.conversion
        self._select_data(self.mode_combo, c.mode)
        self._select_data(self.format_combo, c.target_format)
        self.bitrate_spin.setValue(int(c.bitrate))
        self._select_data(self.mp3_mode_combo, c.mp3_mode)
        self.avoid_lossy_cb.setChecked(c.avoid_lossy_transcode)
        self.reencode_cb.setChecked(c.reencode_above_bitrate)
        self._select_data(self.rate_combo, c.max_sample_rate)
        self._select_data(self.depth_combo, c.max_bit_depth)
        for name, cb in self.format_checks.items():
            cb.setChecked(name in c.supported_formats)
        self.ffmpeg_edit.setText(p.ffmpeg)
        self._update_ffmpeg_status()
        self.orphans_cb.setChecked(p.delete_orphans)
        self.atomic_cb.setChecked(p.atomic_writes)
        self.workers_spin.setValue(p.workers)
        self._template_changed(p.template)

    def _collect_profile(self) -> Profile:
        p = Profile(name=getattr(self, "current_name", "default"))
        p.source = self.source_edit.text().strip()
        p.target = self.target_edit.text().strip()
        p.template = self.template_edit.text()
        p.ascii_only = self.ascii_cb.isChecked()
        p.extras = _csv(self.extras_edit.text())
        p.exclude = _csv(self.exclude_edit.text())
        p.exclude_tags = _csv(self.exclude_tags_edit.text())
        p.skip_singles = self.skip_singles_cb.isChecked()
        c = p.conversion
        c.mode = self.mode_combo.currentData()
        c.target_format = self.format_combo.currentData()
        c.bitrate = self.bitrate_spin.value()
        c.mp3_mode = self.mp3_mode_combo.currentData()
        c.avoid_lossy_transcode = self.avoid_lossy_cb.isChecked()
        c.reencode_above_bitrate = self.reencode_cb.isChecked()
        c.max_sample_rate = self.rate_combo.currentData()
        c.max_bit_depth = self.depth_combo.currentData()
        c.supported_formats = [n for n, cb in self.format_checks.items() if cb.isChecked()]
        p.ffmpeg = self.ffmpeg_edit.text().strip()
        p.delete_orphans = self.orphans_cb.isChecked()
        p.atomic_writes = self.atomic_cb.isChecked()
        p.workers = self.workers_spin.value()
        return p

    # ------------------------------------------------------------------ profile management

    def _refresh_profiles(self, select: str | None = None) -> None:
        self.profile_combo.clear()
        self.profile_combo.addItems(self.store.names())
        if select:
            self.profile_combo.setCurrentText(select)

    def _load_profile(self, name: str) -> None:
        if not name:
            return
        try:
            self._apply_profile(self.store.load(name))
            self.settings.setValue("last_profile", name)
            self.status.setText(f"Loaded profile '{name}'")
        except Exception as exc:
            QMessageBox.critical(self, "Load failed", str(exc))

    def _new_profile(self) -> None:
        name, ok = QInputDialog.getText(self, "New profile", "Profile name:")
        if ok and name.strip():
            self._apply_profile(Profile(name=name.strip()))
            self._save_profile()

    def _save_profile(self) -> None:
        if not self.store.exists(getattr(self, "current_name", "")):
            return self._save_profile_as()
        self._store_profile(self._collect_profile())

    def _save_profile_as(self) -> None:
        name, ok = QInputDialog.getText(self, "Save profile as", "Profile name:", text=getattr(self, "current_name", ""))
        if ok and name.strip():
            p = self._collect_profile()
            p.name = name.strip()
            self._store_profile(p)

    def _store_profile(self, p: Profile) -> None:
        errors = p.validate(require_paths=False)
        if errors:
            QMessageBox.warning(self, "Invalid settings", "\n".join(errors))
            return
        try:
            path = self.store.save(p)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Save failed", str(exc))
            return
        self.current_name = p.name
        self._refresh_profiles(select=p.name)
        self.settings.setValue("last_profile", p.name)
        self.status.setText(f"Saved profile '{p.name}' to {path}")

    def _delete_profile(self) -> None:
        name = self.profile_combo.currentText()
        if not name:
            return
        if QMessageBox.question(self, "Delete profile", f"Delete profile '{name}'?") == QMessageBox.Yes:
            self.store.delete(name)
            self._refresh_profiles()
            self.status.setText(f"Deleted profile '{name}'")

    def _import_profile(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import profile", "", "Profiles (*.json)")
        if path:
            try:
                p = load_profile_file(path)
                self._apply_profile(p)
                self._store_profile(p)
            except Exception as exc:
                QMessageBox.critical(self, "Import failed", str(exc))

    def _export_profile(self) -> None:
        p = self._collect_profile()
        path, _ = QFileDialog.getSaveFileName(self, "Export profile", f"{p.name}.json", "Profiles (*.json)")
        if path:
            save_profile_file(p, path)
            self.status.setText(f"Exported to {path}")

    # ------------------------------------------------------------------ running

    def _start(self, dry_run: bool, ignore_space: bool = False) -> None:
        profile = self._collect_profile()
        errors = profile.validate()
        if errors:
            QMessageBox.warning(self, "Cannot start", "\n".join(errors))
            return
        self.plan_tree.clear()
        self.space_label.clear()
        self.log_view.clear()
        self.progress.setRange(0, 0)
        self.tabs.setCurrentIndex(self.tabs.count() - 1)
        self._set_running(True)

        self.thread = QThread(self)
        self.worker = SyncWorker(profile, dry_run, self.force_cb.isChecked(), self.mkdir_cb.isChecked(), ignore_space)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.event.connect(self._on_event)
        self.worker.planned.connect(self._on_planned)
        self.worker.finished.connect(self._on_finished)
        self.worker.out_of_space.connect(self._on_out_of_space)
        self.worker.finished.connect(self.thread.quit)
        self.thread.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.thread.deleteLater)
        self.thread.start()

    def _cancel(self) -> None:
        if self.worker:
            self.worker.cancel.set()
            self.status.setText("Cancelling…")
            self.cancel_btn.setEnabled(False)

    def _set_running(self, running: bool) -> None:
        for w in (self.preview_btn, self.sync_btn, self.profile_combo, self.force_cb):
            w.setEnabled(not running)
        self.cancel_btn.setEnabled(running)

    def _on_event(self, ev: Event) -> None:
        if ev.kind == "phase":
            self.status.setText(ev.message + "…")
            self.progress.setRange(0, 0)
        elif ev.kind == "progress":
            self.progress.setRange(0, max(ev.total, 1))
            self.progress.setValue(ev.current)
            label = ev.message.split(None, 1)[-1] if ev.action else ev.message
            self.status.setText(f"{ev.current}/{ev.total}  {label}")
            if ev.action is not None:
                self.log_view.appendPlainText(f"[{ev.current}/{ev.total}] {ev.message}")
        elif ev.kind == "log":
            prefix = {logging.WARNING: "WARNING: ", logging.ERROR: "ERROR: "}.get(ev.level, "")
            self.log_view.appendPlainText(prefix + ev.message)

    def _on_planned(self, plan: Plan) -> None:
        self._last_plan = plan
        self._populate_plan(plan)

    def _populate_plan(self, plan: Plan | None) -> None:
        """Add every action once; filtering then only hides/shows rows."""
        self.plan_tree.clear()
        actions = plan.actions if plan else []
        for kind, cb in self.kind_filters.items():
            cb.setText(f"{kind.value} ({sum(1 for a in actions if a.kind is kind)})")
        items = []
        for a in actions:
            item = QTreeWidgetItem([a.kind.value, a.target_rel, self._size_text(a), a.reason, a.source_rel])
            item.setData(0, Qt.UserRole, a.kind.value)
            item.setTextAlignment(2, Qt.AlignRight | Qt.AlignVCenter)
            items.append(item)
        self.plan_tree.addTopLevelItems(items)
        self._show_space(plan)
        self._apply_plan_filter()

    @staticmethod
    def _size_text(a) -> str:
        if a.kind is ActionKind.DELETE:
            return format_size(-a.existing_size) if a.existing_size else ""
        if not a.target_rel:  # filtered out, nothing written
            return ""
        if a.kind is ActionKind.SKIP:
            return format_size(a.existing_size) if a.existing_size is not None else ""
        return ("~" if a.kind is ActionKind.CONVERT else "") + format_size(a.est_size)

    def _show_space(self, plan: Plan | None) -> None:
        space = plan.space if plan else None
        if space is None:
            self.space_label.clear()
            return
        color = {"short": "#c0392b", "tight": "#d35400"}.get(space.status)
        text = space.summary()
        self.space_label.setText(f'<b style="color:{color}">{text}</b>' if color else text)
        self.space_label.setToolTip(
            f"Data to write: {format_size(space.write_bytes)} (in whole {format_size(space.cluster)} "
            f"allocation units)\nFreed by replaced/deleted files: {format_size(space.freed_bytes)}\n"
            f"Temporary files during the sync: {format_size(space.headroom_bytes)}\n"
            f"Estimate uncertainty: ±{format_size(space.uncertainty_bytes)}"
        )

    def _apply_plan_filter(self) -> None:
        kinds = {k.value for k, cb in self.kind_filters.items() if cb.isChecked()}
        needle = self.plan_filter_edit.text().strip().casefold()
        total = self.plan_tree.topLevelItemCount()
        shown = 0
        self.plan_tree.setUpdatesEnabled(False)
        for i in range(total):
            item = self.plan_tree.topLevelItem(i)
            visible = item.data(0, Qt.UserRole) in kinds and (
                not needle or any(needle in item.text(col).casefold() for col in (1, 3, 4))
            )
            item.setHidden(not visible)
            shown += visible
        self.plan_tree.setUpdatesEnabled(True)
        self.plan_count_label.setText(f"{shown} of {total}" if total else "")

    def _on_out_of_space(self, message: str) -> None:
        self.status.setText("Not enough space on the target")
        self.log_view.appendPlainText(f"ERROR: {message}")
        # Run after the worker has finished and the UI is idle again.
        QTimer.singleShot(0, lambda: self._ask_sync_anyway(message))

    def _ask_sync_anyway(self, message: str) -> None:
        answer = QMessageBox.warning(
            self,
            "Not enough space",
            message.replace(" · ", "\n") + "\n\nThe size is an estimate. Sync anyway? "
            "Files that do not fit will fail once the device is full.",
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        if answer == QMessageBox.Yes:
            self._start(dry_run=False, ignore_space=True)

    def _on_finished(self, result: SyncResult | None, error: str) -> None:
        self._set_running(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(1 if result and not result.cancelled else 0)
        if error:
            self.status.setText(f"Error: {error}")
            self.log_view.appendPlainText(f"ERROR: {error}")
            QMessageBox.critical(self, "Sync failed", error)
        elif result:
            self.status.setText(result.summary())
            self.log_view.appendPlainText(result.summary())
            for src, err in result.errors:
                self.log_view.appendPlainText(f"failed: {src}: {err}")
        self.worker = None
        self.thread = None

    def closeEvent(self, event) -> None:
        if self.worker is not None:
            if QMessageBox.question(self, "Sync running", "A sync is running. Cancel it and quit?") != QMessageBox.Yes:
                event.ignore()
                return
            self.worker.cancel.set()
            if self.thread:
                self.thread.quit()
                self.thread.wait(10000)
        super().closeEvent(event)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    logging.basicConfig(level=logging.WARNING)
    app = QApplication.instance() or QApplication([sys.argv[0]])
    app.setApplicationName("DapSync")
    window = MainWindow(ProfileStore(), argv[0] if argv else None)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
