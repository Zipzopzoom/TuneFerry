"""Small custom widgets and layout helpers."""

from __future__ import annotations

import re

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..config import split_csv
from ..metadata import TAG_FILTER_FIELDS, parse_tag_filter
from ..space import format_size
from .theme import T, mono_font

def label(text: str = "", role: str | None = None, wrap: bool = False) -> QLabel:
    w = QLabel(text)
    if role:
        w.setProperty("role", role)
    w.setWordWrap(wrap)
    return w


def repolish(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


def clear_layout(layout: QLayout) -> None:
    while (item := layout.takeAt(0)) is not None:
        if item.widget():
            item.widget().hide()  # deleteLater only runs once the event loop is idle
            item.widget().deleteLater()
        elif item.layout():
            clear_layout(item.layout())


# ---------------------------------------------------------------------- small widgets


class FlowLayout(QLayout):
    """Lays out items left to right, wrapping onto new lines (Qt's flow layout example)."""

    def __init__(self, parent: QWidget | None = None, hspacing: int = 6, vspacing: int = 6):
        super().__init__(parent)
        self._items = []
        self._h, self._v = hspacing, vspacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect: QRect, test: bool) -> int:
        m = self.contentsMargins()
        r = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line = r.x(), r.y(), 0
        for item in self._items:
            if item.isEmpty():
                continue
            hint = item.sizeHint()
            if x + hint.width() > r.right() + 1 and line > 0:
                x, y, line = r.x(), y + line + self._v, 0
            if not test:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._h
            line = max(line, hint.height())
        return y + line - rect.y() + m.bottom()


class ElidedLabel(QLabel):
    """A one-line label that elides instead of growing the window."""

    def __init__(self, text: str = "", mode=Qt.ElideRight, role: str | None = None):
        super().__init__()
        self._full = ""
        self._mode = mode
        if role:
            self.setProperty("role", role)
        self.setMinimumWidth(1)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802 (Qt API)
        self._full = text
        self._elide()

    def text(self) -> str:
        return self._full

    def sizeHint(self) -> QSize:  # noqa: N802 (the full text, not the elided one)
        m = self.contentsMargins()
        return QSize(self.fontMetrics().horizontalAdvance(self._full) + m.left() + m.right() + 2,
                     super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(1, super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._elide()

    def changeEvent(self, event) -> None:  # noqa: N802 (font changes from the stylesheet)
        super().changeEvent(event)
        self._elide()

    def _elide(self) -> None:
        self.updateGeometry()
        super().setText(self.fontMetrics().elidedText(self._full, self._mode, max(self.width(), 1)))
        self.setAccessibleName(self._full)


class DeviceGlyph(QWidget):
    """A tiny portable player, the profile's identity in the header."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(28, 36)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(T["INK"]), 1.6))
        p.setBrush(QColor("#2B3038"))
        p.drawRoundedRect(QRectF(4, 1, 20, 34), 4, 4)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(T["AMBER"]))
        p.drawRoundedRect(QRectF(7, 4.5, 14, 13), 1.5, 1.5)
        p.setBrush(QColor("#9AA1A9"))
        p.drawEllipse(QPointF(14, 26), 4.6, 4.6)
        p.setBrush(QColor("#2B3038"))
        p.drawEllipse(QPointF(14, 26), 2.2, 2.2)


class RouteArrow(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(54, 20)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(T["TICK"]), 1.5))
        p.drawLine(QPointF(4, 10), QPointF(46, 10))
        p.setBrush(QColor(T["TICK"]))
        p.drawPolygon(QPolygonF([QPointF(50, 10), QPointF(43, 6), QPointF(43, 14)]))


class Segmented(QFrame):
    """A row of mutually exclusive options (a segmented control)."""

    changed = Signal(object)

    def __init__(self, options: list[tuple[str, object, str]], accessible_name: str = ""):
        super().__init__()
        self.setObjectName("Segmented")
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.setAccessibleName(accessible_name)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._data: list[object] = []
        for i, (label, data, tip) in enumerate(options):
            b = QPushButton(label)
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setAccessibleName(f"{accessible_name}: {label}" if accessible_name else label)
            b.installEventFilter(self)
            self._group.addButton(b, i)
            layout.addWidget(b)
            self._data.append(data)
        self._group.idToggled.connect(lambda i, on: on and self.changed.emit(self._data[i]))

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 (arrow keys move the selection)
        if event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            step = -1 if event.key() in (Qt.Key_Left, Qt.Key_Up) else 1
            i = min(max(self._group.id(obj) + step, 0), len(self._data) - 1)
            target = self._group.button(i)
            target.setChecked(True)
            target.setFocus()
            return True
        return super().eventFilter(obj, event)

    def currentData(self):  # noqa: N802 (mirrors QComboBox)
        i = self._group.checkedId()
        return self._data[i] if i >= 0 else None

    def setCurrentData(self, value) -> None:  # noqa: N802
        i = self._data.index(value) if value in self._data else 0
        self._group.button(i).setChecked(True)


class RuleChips(QWidget):
    """Exclusion rules as removable chips plus a field to add more.

    Path patterns and tag rules (``field=pattern``) share the list; ``split()`` separates them.
    """

    changed = Signal()

    def __init__(self):
        super().__init__()
        self._values: list[str] = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)
        self._flow_host = QWidget()
        self._flow = FlowLayout(self._flow_host)
        outer.addWidget(self._flow_host)
        self.add_edit = QLineEdit()
        self.add_edit.setPlaceholderText("Add a path pattern or tag rule, e.g. genre=*audiobook*")
        self.add_edit.setMinimumWidth(360)
        self.add_edit.setAccessibleName("Add exclusion rule")
        self.add_edit.setToolTip(
            "Press Enter to add. Separate several rules with commas.\n"
            "Path patterns: relative paths or names, e.g. Podcasts/*, *live*\n"
            "Tag rules: field=pattern, case-insensitive wildcards (* and ?) matched against the whole value.\n"
            "Fields: " + ", ".join(TAG_FILTER_FIELDS) + " (any = every field)."
        )
        self.add_edit.returnPressed.connect(self._add_from_edit)
        self.error = label("", "error", wrap=True)
        self.error.hide()
        outer.addWidget(self.error)
        self._rebuild()

    @staticmethod
    def is_tag_rule(rule: str) -> bool:
        name, sep, _ = rule.partition("=")
        return bool(sep) and name.strip().lower() in TAG_FILTER_FIELDS

    def values(self) -> list[str]:
        return list(self._values)

    def set_values(self, values: list[str]) -> None:
        self._values = list(dict.fromkeys(values))
        self.error.hide()
        self._rebuild()

    def split(self) -> tuple[list[str], list[str]]:
        """(path patterns, tag rules)."""
        return [v for v in self._values if not self.is_tag_rule(v)], [v for v in self._values if self.is_tag_rule(v)]

    def _add_from_edit(self) -> None:
        errors = []
        rejected = []
        added = False
        for rule in split_csv(self.add_edit.text()):
            if re.fullmatch(r"\s*\w+\s*=.*", rule):  # looks like a tag rule: check the field name
                try:
                    parse_tag_filter(rule)
                except ValueError as exc:
                    errors.append(str(exc))
                    rejected.append(rule)
                    continue
            if rule not in self._values:
                self._values.append(rule)
                added = True
        self.error.setText("\n".join(errors))
        self.error.setVisible(bool(errors))
        self.add_edit.setText(", ".join(rejected))  # keep only what needs fixing
        if added:
            self._rebuild()
            self.changed.emit()
        self.add_edit.setFocus()

    def _remove(self, rule: str) -> None:
        self._values.remove(rule)
        self._rebuild()
        self.changed.emit()
        self.add_edit.setFocus()

    def _rebuild(self) -> None:
        self._flow.removeWidget(self.add_edit)
        clear_layout(self._flow)
        for rule in self._values:
            text = rule
            if self.is_tag_rule(rule):
                try:
                    name, pattern = parse_tag_filter(rule)
                    text = f"{name} = {pattern}"
                except ValueError:
                    pass
            chip = QFrame()
            chip.setObjectName("RuleChip")
            h = QHBoxLayout(chip)
            h.setContentsMargins(11, 3, 6, 3)
            h.setSpacing(4)
            lbl = QLabel(text)
            lbl.setFont(mono_font(9))
            h.addWidget(lbl)
            rm = QToolButton()
            rm.setObjectName("ChipRemove")
            rm.setText("×")
            rm.setToolTip(f"Remove {rule}")
            rm.setAccessibleName(f"Remove rule {rule}")
            rm.clicked.connect(lambda _=False, r=rule: self._remove(r))
            h.addWidget(rm)
            self._flow.addWidget(chip)
        self._flow.addWidget(self.add_edit)
        self._flow_host.updateGeometry()


class StorageMeter(QWidget):
    """The space check drawn as the player's storage, with a scale like a level meter."""

    def __init__(self):
        super().__init__()
        self.total: int | None = None
        self.free: int | None = None
        self.needed = 0
        self.progress: float | None = None
        self.busy = False
        self.setMinimumHeight(40)
        self.setMinimumWidth(160)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(420, 40)

    def set_state(self, total: int | None, free: int | None, needed: int) -> None:
        self.total, self.free, self.needed = total, free, needed
        self.update()

    def set_progress(self, fraction: float | None, busy: bool = False) -> None:
        self.progress, self.busy = fraction, busy
        self.update()

    @staticmethod
    def _scale_step(total_gib: float) -> float:
        for step in (0.5, 1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000):
            if total_gib / (2 * step) <= 7:
                return step
        return 5000

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width() - 2
        bar = QRectF(1, 4, w, 14)
        clip = QPainterPath()
        clip.addRoundedRect(bar, 4, 4)
        p.setClipPath(clip)
        p.fillRect(bar, QColor(T["METER_TRACK"]))

        if self.free is not None:
            total = self.total or self.free  # without a capacity the bar is just the free space
            used = max(total - self.free, 0) if self.total else 0
            needed = self.needed
            top = max(total, used + max(needed, 0), 1)

            def x(b: float) -> float:
                return 1 + w * b / top

            if needed < 0:  # the sync frees space: show the freed part as lighter, hatched
                freed = min(-needed, used)
                p.fillRect(QRectF(1, 4, x(used - freed) - 1, 14), QColor(T["METER_USED"]))
                part = QRectF(x(used - freed), 4, x(used) - x(used - freed), 14)
                p.fillRect(part, QColor(T["HATCH"]))
                p.fillRect(part, QBrush(QColor(T["METER_USED"]), Qt.BDiagPattern))
            else:
                p.fillRect(QRectF(1, 4, x(used) - 1, 14), QColor(T["METER_USED"]))
            if needed > 0:
                end = used + needed
                fit_end = min(end, total)
                span = QRectF(x(used), 4, x(fit_end) - x(used), 14)
                amber = QColor(T["AMBER"])
                if self.progress is not None or self.busy:
                    faded = QColor(T["AMBER"])
                    faded.setAlpha(90)
                    p.fillRect(span, faded)
                    if self.progress is not None:
                        done = min(x(used + needed * self.progress), x(fit_end))
                        p.fillRect(QRectF(x(used), 4, done - x(used), 14), amber)
                else:
                    p.fillRect(span, amber)
                if end > total:
                    p.fillRect(QRectF(x(total), 4, x(end) - x(total), 14), QColor(T["RED"]))
                # segment gaps, like an LED bar meter, only on this sync's part
                p.setPen(QPen(QColor(255, 255, 255, 110), 1))
                xx = x(used) + 6
                while xx < x(end):
                    p.drawLine(QPointF(xx, 4), QPointF(xx, 18))
                    xx += 6
            p.setClipping(False)
            if top > total:
                p.setPen(QPen(QColor(T["RED"]), 2))
                p.drawLine(QPointF(x(total), 1), QPointF(x(total), 21))

            if self.total:
                gib = 1024**3
                step = self._scale_step(total / gib)
                f = QFont(self.font())
                f.setPointSizeF(7.5)
                p.setFont(f)
                total_label = format_size(total)
                label_w = p.fontMetrics().horizontalAdvance(total_label) + 6
                g = 0.0
                while g * gib <= total:
                    px = x(g * gib)
                    major = round(g / step) % 2 == 0
                    p.setPen(QPen(QColor(T["TICK"]), 1))
                    p.drawLine(QPointF(px, 21), QPointF(px, 25 if major else 23))
                    if major and g > 0 and px < x(total) - label_w - 14:
                        p.setPen(QColor(T["MUTED"]))
                        p.drawText(QRectF(px - 25, 25, 50, 13), Qt.AlignHCenter | Qt.AlignTop, f"{g:g}")
                    g += step
                p.setPen(QColor(T["MUTED"]))
                p.drawText(QRectF(x(total) - label_w, 25, label_w, 13), Qt.AlignRight | Qt.AlignTop, total_label)
        p.setClipping(False)
        p.setPen(QPen(QColor(T["HAIR"]), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(bar, 4, 4)
