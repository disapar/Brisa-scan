"""Widgets reutilizables de la interfaz."""


from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QMessageBox,
    QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel,
    QListWidget, QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from .base import ACCENT, MUTED, TEXT, TRACK, fmt_bytes
from .limpieza import Category, ScanResult



# ------------------------------------------------------------------ widgets
class Gauge(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(230, 230)
        self.fraction, self.big, self.small = 0.0, "…", "analizando"
        self.done = self.busy = False
        self.angle = 0
        self.timer = QTimer(self, interval=16, timeout=self._spin)

    def _spin(self):
        self.angle = (self.angle + 6) % 360
        self.update()

    def set_busy(self, small: str):
        self.busy, self.done, self.big, self.small = True, False, "…", small
        self.timer.start()
        self.update()

    def set_value(self, fraction: float, big: str, small: str, done: bool = False):
        self.timer.stop()
        self.busy, self.fraction, self.big, self.small, self.done = False, fraction, big, small, done
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(12, 12, self.width() - 24, self.height() - 24)
        pen = QPen(QColor(TRACK), 16)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawEllipse(rect)
        pen.setColor(QColor(ACCENT))
        p.setPen(pen)
        if self.busy:
            p.drawArc(rect, int((90 - self.angle) * 16), -90 * 16)
        elif self.done:
            p.drawEllipse(rect)
        elif self.fraction > 0.003:
            p.drawArc(rect, 90 * 16, -int(360 * 16 * min(1.0, self.fraction)))

        c = rect.center()
        big_y, small_y, big_size = c.y() - 30, c.y() + 14, 26
        if self.done:
            path = QPainterPath()
            path.moveTo(c.x() - 18, c.y() - 38)
            path.lineTo(c.x() - 5, c.y() - 25)
            path.lineTo(c.x() + 19, c.y() - 51)
            check = QPen(QColor(ACCENT), 5)
            check.setCapStyle(Qt.RoundCap)
            check.setJoinStyle(Qt.RoundJoin)
            p.setPen(check)
            p.drawPath(path)
            big_y, small_y, big_size = c.y() - 14, c.y() + 22, 18

        f = QFont(self.font())
        f.setPointSize(big_size)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(TEXT))
        p.drawText(QRectF(rect.left(), big_y, rect.width(), 46), Qt.AlignCenter, self.big)
        f.setPointSize(10)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor(MUTED))
        p.drawText(QRectF(rect.left() + 20, small_y, rect.width() - 40, 24), Qt.AlignCenter, self.small)


def card() -> QFrame:
    f = QFrame()
    f.setObjectName("Card")
    return f


def label(text: str, name: str = "", wrap: bool = False) -> QLabel:
    lbl = QLabel(text)
    if name:
        lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    return lbl


class CategoryRow(QWidget):
    changed = Signal()
    preview = Signal(str)

    def __init__(self, cat: Category, admin: bool):
        super().__init__()
        self.cat, self.result = cat, ScanResult()
        self.setObjectName("Row")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setCursor(Qt.PointingHandCursor)
        self.locked = cat.needs_admin and not admin

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 12, 10, 12)
        lay.setSpacing(14)
        self.check = QCheckBox()
        self.check.setChecked(cat.checked and not self.locked)
        self.check.setEnabled(not self.locked)
        self.check.toggled.connect(self._toggled)
        lay.addWidget(self.check, 0, Qt.AlignTop)

        col = QVBoxLayout()
        col.setSpacing(4)
        top = QHBoxLayout()
        top.addWidget(label(cat.name, "Bold"), 1)
        self.size = label("…", "Bold")
        top.addWidget(self.size)
        col.addLayout(top)
        self.detail = label("Requiere ejecutar como administrador" if self.locked else cat.detail, "Small", True)
        col.addWidget(self.detail)
        bottom = QHBoxLayout()
        bottom.setSpacing(12)
        self.bar = QProgressBar(maximum=1000, textVisible=False)
        self.bar.setFixedHeight(4)
        bottom.addWidget(self.bar, 1)
        self.view = QPushButton("Ver archivos", objectName="Link", cursor=Qt.PointingHandCursor)
        self.view.clicked.connect(lambda: self.preview.emit(cat.id))
        self.view.setEnabled(False)
        if cat.method == "recyclebin":
            self.view.hide()
        bottom.addWidget(self.view)
        col.addLayout(bottom)
        lay.addLayout(col, 1)
        self._style_bar()

    def mousePressEvent(self, e):
        if self.check.isEnabled() and e.button() == Qt.LeftButton:
            self.check.toggle()

    def _toggled(self):
        self._style_bar()
        self.changed.emit()

    def _style_bar(self):
        self.bar.setProperty("off", not self.check.isChecked())
        self.bar.style().unpolish(self.bar)
        self.bar.style().polish(self.bar)

    @property
    def selected(self) -> bool:
        return self.check.isChecked() and self.check.isEnabled() and self.result.total > 0

    def set_scanning(self):
        self.result = ScanResult()
        self.size.setText("…")
        self.bar.setValue(0)
        self.view.setEnabled(False)

    def set_result(self, res: ScanResult):
        self.result = res
        self.size.setText(fmt_bytes(res.total) if not self.locked else "—")
        base = "Requiere ejecutar como administrador" if self.locked else self.cat.detail
        if res.note and self.cat.method == "recyclebin":
            base = res.note
        elif res.note:
            base = f"{base}\n{res.note}"
        self.detail.setText(base)
        self.view.setEnabled(bool(res.files))

    def set_bar(self, biggest: int):
        self.bar.setValue(int(1000 * self.result.total / biggest) if biggest else 0)


class PreviewDialog(QDialog):
    def __init__(self, parent, title: str, res: ScanResult):
        super().__init__(parent)
        self.setWindowTitle(f"Vista previa: {title}")
        self.resize(820, 560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)
        files = sorted(res.files, key=lambda x: -x[1])
        shown = files[:2000]
        lay.addWidget(label(f"{len(files):,} archivos · {fmt_bytes(res.total)}".replace(",", "."), "H2"))
        if len(files) > len(shown):
            lay.addWidget(label(f"Se muestran los {len(shown)} más grandes.", "Muted"))
        lst = QListWidget()
        lst.setAlternatingRowColors(True)
        for path, size in shown:
            lst.addItem(f"{fmt_bytes(size):>8}    {path}")
        lay.addWidget(lst, 1)
        close = QPushButton("Cerrar", objectName="Secondary")
        close.clicked.connect(self.accept)
        lay.addWidget(close, 0, Qt.AlignRight)


# ------------------------------------------------------------------ cuadros de diálogo en español
def _box(parent, icon, title: str, text: str) -> QMessageBox:
    box = QMessageBox(parent)
    box.setIcon(icon)
    box.setWindowTitle(title)
    box.setText(text)
    return box


def ask(parent, title: str, text: str, yes: str = "Sí", no: str = "No", default_yes: bool = True):
    """Pregunta con botones en español. Devuelve QMessageBox.Yes o QMessageBox.No."""
    box = _box(parent, QMessageBox.Question, title, text)
    y = box.addButton(yes, QMessageBox.YesRole)
    n = box.addButton(no, QMessageBox.NoRole)
    box.setDefaultButton(y if default_yes else n)
    box.setEscapeButton(n)
    box.exec()
    return QMessageBox.Yes if box.clickedButton() is y else QMessageBox.No


def info(parent, title: str, text: str):
    box = _box(parent, QMessageBox.Information, title, text)
    box.addButton("Aceptar", QMessageBox.AcceptRole)
    box.exec()


def warn(parent, title: str, text: str):
    box = _box(parent, QMessageBox.Warning, title, text)
    box.addButton("Aceptar", QMessageBox.AcceptRole)
    box.exec()

