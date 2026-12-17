"""Unidades de disco: uso, estado de salud y análisis de qué ocupa espacio."""

import ctypes
import heapq
import json
import os
import shutil
import subprocess
from dataclasses import dataclass

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QHeaderView, QMessageBox, QProgressBar, QPushButton, QScrollArea, QSplitter,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .base import IS_WIN, NO_WINDOW, fmt_bytes, send2trash
from .widgets import ask, card, label, warn


@dataclass
class Drive:
    root: str
    name: str
    fs: str
    kind: str
    total: int
    free: int


def list_drives() -> list:
    if not IS_WIN:
        u = shutil.disk_usage("/")
        return [Drive("/", "Sistema", "", "Local", u.total, u.free)]
    k32 = ctypes.windll.kernel32
    k32.SetErrorMode(0x0001 | 0x8000)  # sin carteles de "inserte un disco" en lectoras vacías
    mask, out = k32.GetLogicalDrives(), []
    for i in range(26):
        if not mask >> i & 1:
            continue
        root = f"{chr(65 + i)}:\\"
        kind = k32.GetDriveTypeW(root)
        if kind not in (2, 3):  # 2 = extraíble, 3 = disco local
            continue
        try:
            u = shutil.disk_usage(root)
        except OSError:
            continue
        name, fs = ctypes.create_unicode_buffer(261), ctypes.create_unicode_buffer(261)
        k32.GetVolumeInformationW(root, name, 261, None, None, None, fs, 261)
        default = "Disco local" if kind == 3 else "Unidad extraíble"
        out.append(Drive(root, name.value or default, fs.value, "Extraíble" if kind == 2 else "Local",
                         u.total, u.free))
    return out


HEALTH_PS = (
    "$ErrorActionPreference='SilentlyContinue';"
    "Get-Partition | Where-Object { $_.DriveLetter } | ForEach-Object {"
    " $d = Get-Disk -Number $_.DiskNumber;"
    " $p = Get-PhysicalDisk | Where-Object { $_.DeviceId -eq [string]$d.Number };"
    " [pscustomobject]@{ Letter=[string]$_.DriveLetter; Model=[string]$d.FriendlyName;"
    " Health=[string]$d.HealthStatus; Media=[string]$p.MediaType; Bus=[string]$d.BusType } }"
    " | ConvertTo-Json -Compress"
)
HEALTH_ES = {"Healthy": ("Saludable", "#34D399"), "Warning": ("Advertencia", "#FBBF24"),
             "Unhealthy": ("Con fallas", "#F87171")}


class HealthThread(QThread):
    done = Signal(dict)

    def run(self):
        result = {}
        if IS_WIN:
            try:
                out = subprocess.run(["powershell", "-NoProfile", "-Command", HEALTH_PS], capture_output=True,
                                     text=True, errors="ignore", creationflags=NO_WINDOW, timeout=60).stdout
                data = json.loads(out) if out.strip() else []
                for d in data if isinstance(data, list) else [data]:
                    result[str(d.get("Letter", "")).upper()] = d
            except Exception:
                pass
        self.done.emit(result)


def _is_reparse(entry) -> bool:
    try:
        if entry.is_symlink() or (hasattr(entry, "is_junction") and entry.is_junction()):
            return True
        return bool(getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0) & 0x400)
    except OSError:
        return True


class DiskScanThread(QThread):
    progress = Signal(object, object)
    done = Signal(object)

    def __init__(self, root: str):
        super().__init__()
        self.root, self.cancelled = root, False

    def run(self):
        sizes, children, order, top = {}, {}, [], []
        files = total = denied = last = 0
        stack = [self.root]
        while stack and not self.cancelled:
            d = stack.pop()
            order.append(d)
            own, kids = 0, []
            try:
                it = os.scandir(d)
            except OSError:
                denied += 1
                sizes[d], children[d] = 0, []
                continue
            with it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if not _is_reparse(e):
                                kids.append(e.path)
                                stack.append(e.path)
                            continue
                        s = e.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
                    own += s
                    files += 1
                    if len(top) < 200:
                        heapq.heappush(top, (s, e.path))
                    elif s > top[0][0]:
                        heapq.heapreplace(top, (s, e.path))
            sizes[d], children[d] = own, kids
            total += own
            if files - last >= 3000:
                last = files
                self.progress.emit(files, total)
        for d in reversed(order):
            for k in children.get(d, ()):
                sizes[d] += sizes.get(k, 0)
        self.done.emit({"root": self.root, "sizes": sizes, "children": children, "files": files,
                        "total": sizes.get(self.root, 0), "denied": denied, "cancelled": self.cancelled,
                        "top": sorted(top, reverse=True)})


def _num(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def open_location(path: str):
    if IS_WIN:
        subprocess.Popen(f'explorer /select,"{path}"')


# ------------------------------------------------------------------ página
class DrivesPage(QWidget):
    def __init__(self):
        super().__init__()
        self.loaded, self.scan, self.health_thread, self.data = False, None, None, None
        self.drive_cards = {}
        v = QVBoxLayout(self)
        v.setContentsMargins(40, 32, 40, 32)
        v.setSpacing(16)
        v.addWidget(label("Discos", "Title"))
        v.addWidget(label("Elegí una unidad para ver qué carpetas y archivos ocupan más espacio.", "Muted"))

        self.cards_holder = QWidget()
        self.cards_row = QHBoxLayout(self.cards_holder)
        self.cards_row.setContentsMargins(0, 0, 0, 4)
        self.cards_row.setSpacing(16)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setWidget(self.cards_holder)
        scroll.viewport().setAutoFillBackground(False)
        scroll.setFixedHeight(196)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        v.addWidget(scroll)

        status = QHBoxLayout()
        self.status = label("", "Bold")
        status.addWidget(self.status, 1)
        self.cancel_btn = QPushButton("Cancelar", objectName="Secondary", cursor=Qt.PointingHandCursor)
        self.cancel_btn.clicked.connect(self.cancel)
        self.cancel_btn.hide()
        status.addWidget(self.cancel_btn)
        v.addLayout(status)
        self.note = label("", "Small", True)
        v.addWidget(self.note)

        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(14)
        self.folders = QTreeWidget()
        self.folders.setHeaderLabels(["Carpetas más pesadas", "Tamaño", "%"])
        fh = self.folders.header()
        fh.setStretchLastSection(False)
        fh.setSectionResizeMode(0, QHeaderView.Stretch)
        fh.resizeSection(1, 90)
        fh.resizeSection(2, 70)
        self.folders.itemExpanded.connect(self._expand)
        self.files = QTreeWidget()
        self.files.setHeaderLabels(["Archivos más grandes", "Tamaño", "Carpeta"])
        self.files.setRootIsDecorated(False)
        self.files.setColumnWidth(0, 240)
        self.files.setColumnWidth(1, 90)
        for t in (self.folders, self.files):
            t.setAlternatingRowColors(True)
            t.itemSelectionChanged.connect(lambda t=t: self._picked(t))
            t.itemDoubleClicked.connect(lambda *_: self.open_selected())
        split.addWidget(self.folders)
        split.addWidget(self.files)
        split.setSizes([1, 1])
        v.addWidget(split, 1)

        foot = QHBoxLayout()
        self.picked = label("", "Muted")
        foot.addWidget(self.picked, 1)
        self.open_btn = QPushButton("Abrir ubicación", objectName="Secondary", cursor=Qt.PointingHandCursor)
        self.open_btn.clicked.connect(self.open_selected)
        self.trash_btn = QPushButton("Enviar a la Papelera", objectName="Secondary", cursor=Qt.PointingHandCursor)
        self.trash_btn.clicked.connect(self.trash_selected)
        foot.addWidget(self.open_btn)
        foot.addWidget(self.trash_btn)
        v.addLayout(foot)
        self.selected_path, self.selected_item = None, None
        self._update_buttons()

    # ---------- unidades
    def on_show(self):
        if not self.loaded:
            self.loaded = True
            self.refresh_drives()

    def refresh_drives(self):
        while self.cards_row.count():
            w = self.cards_row.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.drive_cards.clear()
        for d in list_drives():
            self.cards_row.addWidget(self._drive_card(d))
        self.cards_row.addStretch(1)
        self.health_thread = HealthThread()
        self.health_thread.done.connect(self._health)
        self.health_thread.start()

    def _drive_card(self, d: Drive) -> QFrame:
        c = card()
        c.setFixedWidth(290)
        lay = QVBoxLayout(c)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(6)
        letter = d.root.rstrip("\\")
        lay.addWidget(label(f"{letter}  {d.name}", "H2"))
        info = label(" · ".join(x for x in (d.kind, d.fs) if x), "Small")
        lay.addWidget(info)
        bar = QProgressBar(maximum=1000, textVisible=False)
        bar.setFixedHeight(6)
        used = (d.total - d.free) / d.total if d.total else 0
        bar.setValue(int(1000 * used))
        if used > 0.9:
            bar.setProperty("warn", True)
        lay.addWidget(bar)
        lay.addWidget(label(f"{fmt_bytes(d.free)} libres de {fmt_bytes(d.total)}", "Bold"))
        health = label("Estado: consultando…", "Small")
        lay.addWidget(health)
        btn = QPushButton("Analizar", objectName="Secondary", cursor=Qt.PointingHandCursor)
        btn.clicked.connect(lambda: self.start_scan(d.root))
        lay.addWidget(btn)
        self.drive_cards[letter[:1].upper()] = (info, health, btn, d)
        return c

    def _health(self, data: dict):
        for letter, (info, health, _, d) in self.drive_cards.items():
            h = data.get(letter)
            if not h:
                health.setText("Estado: no disponible")
                continue
            text, color = HEALTH_ES.get(h.get("Health"), (h.get("Health") or "desconocido", "#9AA3B2"))
            health.setText(f'Estado: <span style="color:{color}; font-weight:600">● {text}</span>')
            media = h.get("Media") if h.get("Media") in ("SSD", "HDD") else ""
            parts = [d.kind, d.fs, media, h.get("Model", "")]
            info.setText(" · ".join(x for x in parts if x))
            info.setToolTip(h.get("Model", ""))

    # ---------- análisis
    def start_scan(self, root: str):
        if self.scan:
            return
        self.folders.clear()
        self.files.clear()
        self.note.setText("")
        self._set_card_buttons(False)
        self.status.setText(f"Analizando {root} …")
        self.cancel_btn.show()
        self.scan = DiskScanThread(root)
        self.scan.progress.connect(
            lambda n, b: self.status.setText(f"Analizando {root} … {_num(n)} archivos · {fmt_bytes(b)}"))
        self.scan.done.connect(self._scan_done)
        self.scan.start()

    def shutdown(self):
        """Espera a que terminen los hilos antes de cerrar la ventana."""
        if self.scan:
            self.scan.cancelled = True
            self.scan.wait()
        if self.health_thread:
            self.health_thread.wait(15000)

    def cancel(self):
        if self.scan:
            self.scan.cancelled = True

    def _set_card_buttons(self, enabled: bool):
        for _, _, btn, _ in self.drive_cards.values():
            btn.setEnabled(enabled)

    def _scan_done(self, data: dict):
        self.scan = None
        self.data = data
        self.cancel_btn.hide()
        self._set_card_buttons(True)
        root = data["root"]
        word = "Análisis cancelado" if data["cancelled"] else "Análisis de"
        self.status.setText(f"{word} {root}: {_num(data['files'])} archivos · {fmt_bytes(data['total'])}")
        notes = []
        if data["denied"]:
            notes.append(f"{data['denied']} carpetas no se pudieron leer (protegidas por Windows o sin permisos); "
                         "su tamaño no se cuenta.")
        try:
            u = shutil.disk_usage(root)
            hidden = (u.total - u.free) - data["total"]
            if hidden > 1024 ** 3 and not data["cancelled"]:
                notes.append(f"{fmt_bytes(hidden)} usados no aparecen en la lista: archivos del sistema "
                             "(paginación, hibernación, puntos de restauración) o carpetas sin acceso.")
        except OSError:
            pass
        self.note.setText(" ".join(notes))
        self._fill_children(None, root)
        for size, path in data["top"]:
            it = QTreeWidgetItem([os.path.basename(path), fmt_bytes(size), os.path.dirname(path)])
            it.setData(0, Qt.UserRole, path)
            it.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
            it.setToolTip(0, path)
            self.files.addTopLevelItem(it)

    def _fill_children(self, parent_item, path: str):
        sizes, children = self.data["sizes"], self.data["children"]
        base = sizes.get(path, 0) or 1
        kids = sorted(children.get(path, []), key=lambda k: -sizes.get(k, 0))[:300]
        for k in kids:
            s = sizes.get(k, 0)
            it = QTreeWidgetItem([os.path.basename(k) or k, fmt_bytes(s), f"{100 * s / base:.1f} %".replace(".", ",")])
            it.setData(0, Qt.UserRole, k)
            it.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
            it.setTextAlignment(2, Qt.AlignRight | Qt.AlignVCenter)
            it.setToolTip(0, k)
            if children.get(k):
                it.addChild(QTreeWidgetItem(["…"]))  # se completa al expandir
            if parent_item is None:
                self.folders.addTopLevelItem(it)
            else:
                parent_item.addChild(it)

    def _expand(self, item):
        if item.childCount() == 1 and item.child(0).data(0, Qt.UserRole) is None:
            item.takeChild(0)
            self._fill_children(item, item.data(0, Qt.UserRole))

    # ---------- acciones
    def _picked(self, tree):
        items = tree.selectedItems()
        if not items or items[0].data(0, Qt.UserRole) is None:
            return
        other = self.files if tree is self.folders else self.folders
        other.blockSignals(True)
        other.clearSelection()
        other.blockSignals(False)
        self.selected_item = items[0]
        self.selected_path = items[0].data(0, Qt.UserRole)
        self.picked.setText(self.selected_path)
        self._update_buttons()

    def _update_buttons(self):
        has = bool(self.selected_path)
        self.open_btn.setEnabled(has)
        self.trash_btn.setEnabled(has and send2trash is not None)

    def open_selected(self):
        if self.selected_path:
            open_location(self.selected_path)

    def trash_selected(self):
        path = self.selected_path
        if not path:
            return
        root = self.data["root"] if self.data else ""
        if os.path.normcase(path) == os.path.normcase(root) or len(path) <= 3:
            return
        windir = os.path.normcase(os.environ.get("WINDIR", r"C:\Windows"))
        if os.path.normcase(path).startswith(windir):
            warn(self, "Discos", "Por seguridad Brisa no toca archivos dentro de la carpeta Windows.")
            return
        kind = "la carpeta" if os.path.isdir(path) else "el archivo"
        if ask(self, "Enviar a la Papelera",
                                f"¿Enviar {kind} a la Papelera?\n\n{path}", yes="Enviar a la Papelera", no="Cancelar",
               default_yes=False) != QMessageBox.Yes:
            return
        try:
            send2trash(path)
        except Exception as ex:
            warn(self, "Enviar a la Papelera", f"No se pudo mover:\n\n{ex}")
            return
        item = self.selected_item
        parent = item.parent()
        (parent.removeChild(item) if parent else
         item.treeWidget().takeTopLevelItem(item.treeWidget().indexOfTopLevelItem(item)))
        self.selected_path = self.selected_item = None
        self.picked.setText("Enviado a la Papelera. Los tamaños se actualizan al volver a analizar.")
        self._update_buttons()

