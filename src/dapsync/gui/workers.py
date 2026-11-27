"""Background work for the window: the sync itself and the ffmpeg download."""

from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QObject, Signal

from ..config import Profile
from ..metadata import TagCache
from ..sync import InsufficientSpace, SyncEngine, SyncError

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


class _DownloadSignals(QObject):
    progress = Signal(object, object)  # bytes done, bytes total
    done = Signal(object, str)  # installed path or None, error message
