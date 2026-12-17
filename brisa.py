"""
Brisa — limpiador de archivos basura para Windows.

Requisitos:  pip install -r requirements.txt
Ejecutar:    python brisa.py
Compilar:    compilar.bat  (genera dist\\Brisa.exe)
"""

import ctypes
import glob
import json
import os
import stat
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime

from PySide6.QtCore import QByteArray, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel,
    QListWidget, QMainWindow, QMessageBox, QProgressBar, QPushButton, QScrollArea,
    QStackedWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

try:
    from send2trash import send2trash
except ImportError:  # sin send2trash, las descargas viejas no se tocan
    send2trash = None

# ------------------------------------------------------------------ estilo
BG, SIDEBAR, CARD, BORDER = "#0F1115", "#14171D", "#171A21", "#262B35"
TEXT, MUTED, ACCENT, TRACK = "#E8EAF0", "#9AA3B2", "#34D399", "#252A34"

IS_WIN = sys.platform == "win32"
NO_WINDOW = 0x08000000 if IS_WIN else 0

LOCAL = os.environ.get("LOCALAPPDATA", "")
APPDATA = os.environ.get("APPDATA", os.path.expanduser("~"))
PROGRAMDATA = os.environ.get("PROGRAMDATA", r"C:\ProgramData")
WINDIR = os.environ.get("WINDIR", r"C:\Windows")
HISTORY_FILE = os.path.join(APPDATA, "Brisa", "historial.json")


def is_admin() -> bool:
    if not IS_WIN:
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin() -> bool:
    script = [] if getattr(sys, "frozen", False) else [os.path.abspath(sys.argv[0])]
    params = subprocess.list2cmdline(script + sys.argv[1:])
    return ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, None, 1) > 32


def fmt_bytes(n: int) -> str:
    if n >= 1024 ** 3:
        return f"{n / 1024 ** 3:.1f} GB".replace(".", ",")
    if n >= 1024 ** 2:
        return f"{n / 1024 ** 2:.0f} MB"
    if n > 0:
        return f"{max(1, n // 1024)} KB"
    return "0 MB"


def svg_pixmap(inner: str, color: str, size: int = 18) -> QPixmap:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{inner}</svg>')
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    renderer.render(p)
    p.end()
    pm.setDevicePixelRatio(2)
    return pm


def nav_icon(inner: str) -> QIcon:
    icon = QIcon()
    icon.addPixmap(svg_pixmap(inner, MUTED), QIcon.Normal, QIcon.Off)
    icon.addPixmap(svg_pixmap(inner, TEXT), QIcon.Normal, QIcon.On)
    return icon


ICONS = {
    "logo": '<path d="M3 8h11a3 3 0 1 0-3-3"/><path d="M3 12h15a3 3 0 1 1-3 3"/><path d="M3 16h7"/>',
    "clean": '<path d="M4 20l7-7"/><path d="M14 4l6 6-6 6-6-6z"/>',
    "startup": '<path d="M12 3v9"/><path d="M6.3 7a8 8 0 1 0 11.4 0"/>',
    "uninstall": '<path d="M4 7h16"/><path d="M9 7V4h6v3"/><path d="M6 7l1 13h10l1-13"/>',
    "disk": '<circle cx="12" cy="12" r="9"/><path d="M12 3v9h9"/>',
    "history": '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l3 2"/>',
}


def build_qss(check_svg_path: str) -> str:
    check = check_svg_path.replace("\\", "/")
    return f"""
    QWidget {{ color: {TEXT}; font-family: "Segoe UI Variable Text", "Segoe UI", "Inter", sans-serif; font-size: 10pt; }}
    QMainWindow, #Root, QDialog, QMessageBox {{ background: {BG}; }}
    #Sidebar {{ background: {SIDEBAR}; border-right: 1px solid {BORDER}; }}
    QPushButton#Nav {{ text-align: left; padding: 10px 12px; border: none; border-radius: 8px;
                      color: {MUTED}; background: transparent; }}
    QPushButton#Nav:hover {{ color: {TEXT}; background: #1A1E26; }}
    QPushButton#Nav:checked {{ color: {TEXT}; background: #1F242D; font-weight: 600; }}
    QFrame#Card {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 14px; }}
    QFrame#Banner {{ background: #2A2416; border: 1px solid #5C4A1F; border-radius: 10px; }}
    QWidget#Row {{ border-top: 1px solid #222731; background: transparent; }}
    QWidget#Row:hover {{ background: #1B1F27; }}
    QLabel {{ background: transparent; }}
    QLabel#Title {{ font-size: 20pt; font-weight: 700; }}
    QLabel#H2 {{ font-size: 11pt; font-weight: 600; }}
    QLabel#Muted {{ color: {MUTED}; }}
    QLabel#Small {{ color: {MUTED}; font-size: 9pt; }}
    QLabel#Bold {{ font-weight: 600; }}
    QLabel#Logo {{ font-size: 16pt; font-weight: 700; }}
    QPushButton#Primary {{ background: {ACCENT}; color: #0B1F17; border: none; border-radius: 10px;
                          font-weight: 700; font-size: 12pt; min-height: 50px; }}
    QPushButton#Primary:hover {{ background: #4ADEA8; }}
    QPushButton#Primary:disabled {{ background: #23332D; color: #5E6E67; }}
    QPushButton#Secondary {{ background: #1A1E26; border: 1px solid #343A46; border-radius: 8px;
                            padding: 10px 18px; font-weight: 600; min-height: 22px; }}
    QPushButton#Secondary:hover {{ background: #222731; }}
    QPushButton#Secondary:disabled {{ color: #5E6573; }}
    QPushButton#Link {{ background: transparent; border: none; color: {ACCENT}; padding: 2px 0; font-size: 9pt; }}
    QPushButton#Link:hover {{ color: #6EE7B7; }}
    QPushButton#Link:disabled {{ color: #4A5160; }}
    QCheckBox {{ spacing: 10px; background: transparent; }}
    QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 4px; border: 1px solid #4A5160; background: #1A1E26; }}
    QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url({check}); }}
    QCheckBox::indicator:disabled {{ background: #20242C; border-color: #343A46; }}
    QCheckBox:disabled {{ color: #6B7280; }}
    QProgressBar {{ background: {TRACK}; border: none; border-radius: 2px; }}
    QProgressBar::chunk {{ background: {ACCENT}; border-radius: 2px; }}
    QProgressBar[off="true"]::chunk {{ background: #3A404C; }}
    QScrollArea {{ background: transparent; border: none; }}
    QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0; }}
    QScrollBar::handle:vertical {{ background: #343A46; border-radius: 4px; min-height: 30px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    QTreeWidget, QListWidget {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 12px;
                                padding: 6px; alternate-background-color: #1A1E26; }}
    QTreeWidget::item, QListWidget::item {{ padding: 6px 4px; }}
    QTreeWidget::item:selected, QListWidget::item:selected {{ background: #1F3A31; color: {TEXT}; }}
    QHeaderView::section {{ background: {CARD}; color: {MUTED}; border: none; padding: 8px 6px; font-weight: 600; }}
    QToolTip {{ background: #1F242D; color: {TEXT}; border: 1px solid {BORDER}; padding: 6px; }}
    """


# ------------------------------------------------------------------ análisis de archivos
@dataclass
class ScanResult:
    files: list = field(default_factory=list)   # [(ruta, bytes)]
    total: int = 0
    roots: list = field(default_factory=list)   # carpetas a vaciar de subcarpetas vacías
    note: str = ""
    count: int = 0


@dataclass
class Category:
    id: str
    name: str
    detail: str
    scan: object
    method: str = "delete"        # delete | trash | recyclebin
    checked: bool = True
    needs_admin: bool = False


def _is_link(path: str) -> bool:
    """True para accesos simbólicos y uniones (junctions): nunca se recorren."""
    try:
        st = os.lstat(path)
    except OSError:
        return True
    if stat.S_ISLNK(st.st_mode):
        return True
    return bool(getattr(st, "st_file_attributes", 0) & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT


def walk_files(root: str, older_than_days: float = 0) -> list:
    out = []
    if not root or not os.path.isdir(root) or _is_link(root):
        return out
    cutoff = time.time() - older_than_days * 86400 if older_than_days else None
    for dirpath, dirnames, filenames in os.walk(root, onerror=lambda e: None):
        dirnames[:] = [d for d in dirnames if not _is_link(os.path.join(dirpath, d))]
        for name in filenames:
            path = os.path.join(dirpath, name)
            try:
                st = os.lstat(path)
            except OSError:
                continue
            if cutoff and st.st_mtime > cutoff:
                continue
            out.append((path, st.st_size))
    return out


def _result(files, roots=(), note="") -> ScanResult:
    return ScanResult(files=files, total=sum(s for _, s in files), roots=list(roots), note=note, count=len(files))


def running_processes() -> set:
    if not IS_WIN:
        return set()
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                             errors="ignore", creationflags=NO_WINDOW, timeout=20).stdout
        return {line.split('","')[0].strip('"').lower() for line in out.splitlines() if line.strip()}
    except Exception:
        return set()


def scan_temp(admin: bool) -> ScanResult:
    roots = [tempfile.gettempdir()]
    if admin:
        roots.append(os.path.join(WINDIR, "Temp"))
    roots = list(dict.fromkeys(os.path.normcase(os.path.abspath(r)) for r in roots))
    home = os.path.normcase(os.path.expanduser("~"))
    roots = [r for r in roots if len(r) > 3 and r != home]  # nunca la raíz de un disco ni la carpeta personal
    files = []
    for r in roots:
        files += walk_files(r, older_than_days=1)
    return _result(files, roots)


BROWSERS = [
    ("Chrome", "chrome.exe", os.path.join(LOCAL, "Google", "Chrome", "User Data"), "chromium"),
    ("Edge", "msedge.exe", os.path.join(LOCAL, "Microsoft", "Edge", "User Data"), "chromium"),
    ("Brave", "brave.exe", os.path.join(LOCAL, "BraveSoftware", "Brave-Browser", "User Data"), "chromium"),
    ("Opera", "opera.exe", os.path.join(LOCAL, "Opera Software", "Opera Stable"), "opera"),
    ("Firefox", "firefox.exe", os.path.join(LOCAL, "Mozilla", "Firefox", "Profiles"), "firefox"),
]
CHROMIUM_CACHES = [("Cache", "Cache_Data"), ("Code Cache",), ("GPUCache",)]


def scan_browsers() -> ScanResult:
    running = running_processes()
    roots, skipped = [], []
    for name, exe, base, kind in BROWSERS:
        if not LOCAL or not os.path.isdir(base):
            continue
        if exe in running:
            skipped.append(name)
            continue
        if kind == "chromium":
            for prof in os.listdir(base):
                if prof == "Default" or prof.startswith("Profile ") or prof == "Guest Profile":
                    roots += [os.path.join(base, prof, *sub) for sub in CHROMIUM_CACHES]
        elif kind == "opera":
            roots += [os.path.join(base, *sub) for sub in CHROMIUM_CACHES]
        else:
            roots += glob.glob(os.path.join(base, "*", "cache2"))
    roots = [r for r in roots if os.path.isdir(r)]
    files = []
    for r in roots:
        files += walk_files(r)
    note = f"Omitido porque está abierto: {', '.join(skipped)}. Cerralo y volvé a analizar." if skipped else ""
    return _result(files, roots, note)


class SHQUERYRBINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint32), ("i64Size", ctypes.c_int64), ("i64NumItems", ctypes.c_int64)]


def scan_recycle_bin() -> ScanResult:
    if not IS_WIN:
        return ScanResult()
    info = SHQUERYRBINFO()
    info.cbSize = ctypes.sizeof(SHQUERYRBINFO)
    if ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info)) != 0:
        return ScanResult(note="No se pudo leer la Papelera.")
    n = int(info.i64NumItems)
    return ScanResult(total=int(info.i64Size), count=n, note=f"{n} elemento{'s' if n != 1 else ''}")


def empty_recycle_bin() -> bool:
    # SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND
    return ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x7) in (0, -2147418113)


def scan_windows_update() -> ScanResult:
    root = os.path.join(WINDIR, "SoftwareDistribution", "Download")
    return _result(walk_files(root, older_than_days=10), [root])


def scan_thumbs_and_reports() -> ScanResult:
    files = []
    explorer = os.path.join(LOCAL, "Microsoft", "Windows", "Explorer")
    for path in glob.glob(os.path.join(explorer, "thumbcache_*.db")):
        try:
            files.append((path, os.path.getsize(path)))
        except OSError:
            pass
    roots = [os.path.join(base, "Microsoft", "Windows", "WER", sub)
             for base in (LOCAL, PROGRAMDATA) for sub in ("ReportArchive", "ReportQueue")]
    for r in roots:
        files += walk_files(r)
    return _result(files, [r for r in roots if os.path.isdir(r)])


def downloads_folder() -> str:
    if IS_WIN:
        try:
            import winreg
            key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                val, _ = winreg.QueryValueEx(k, "{374DE290-123F-4565-9164-39C4925E467B}")
                return os.path.expandvars(val)
        except OSError:
            pass
    return os.path.join(os.path.expanduser("~"), "Downloads")


def scan_old_downloads() -> ScanResult:
    if send2trash is None:
        return ScanResult(note="Falta instalar send2trash.")
    return _result(walk_files(downloads_folder(), older_than_days=90))


def build_categories(admin: bool) -> list:
    cats = [
        Category("temp", "Archivos temporales",
                 "Carpeta TEMP" + (" y C:\\Windows\\Temp" if admin else "") + " · solo archivos de más de 24 h",
                 lambda: scan_temp(admin)),
        Category("web", "Caché de navegadores", "Chrome, Edge, Brave, Opera y Firefox (cerrados)", scan_browsers),
        Category("bin", "Papelera de reciclaje", "Se vacía por completo", scan_recycle_bin, method="recyclebin"),
        Category("upd", "Restos de Windows Update", "Paquetes descargados hace más de 10 días",
                 scan_windows_update, needs_admin=True),
        Category("thumb", "Miniaturas e informes de errores", "Windows las vuelve a generar sola",
                 scan_thumbs_and_reports),
        Category("old", "Descargas de más de 90 días", "Van a la Papelera, no se borran. Revisalas antes.",
                 scan_old_downloads, method="trash", checked=False),
    ]
    for c in cats:
        if c.needs_admin and not admin:
            c.scan = ScanResult  # sin permisos: no se analiza
    return cats


def delete_file(path: str) -> bool:
    try:
        os.remove(path)
        return True
    except PermissionError:
        try:
            os.chmod(path, stat.S_IWRITE)
            os.remove(path)
            return True
        except OSError:
            return False
    except FileNotFoundError:
        return True
    except OSError:
        return False


def remove_empty_dirs(root: str):
    if not os.path.isdir(root) or _is_link(root):
        return
    for dirpath, dirnames, _ in os.walk(root, topdown=False):
        for d in dirnames:
            p = os.path.join(dirpath, d)
            if not _is_link(p):
                try:
                    os.rmdir(p)
                except OSError:
                    pass


def startup_entries() -> list:
    items = []
    if not IS_WIN:
        return items
    import winreg
    run_key = r"Software\Microsoft\Windows\CurrentVersion\Run"
    for hive, label in ((winreg.HKEY_CURRENT_USER, "Registro (usuario)"),
                        (winreg.HKEY_LOCAL_MACHINE, "Registro (equipo)")):
        try:
            with winreg.OpenKey(hive, run_key) as k:
                i = 0
                while True:
                    try:
                        name, value, _ = winreg.EnumValue(k, i)
                    except OSError:
                        break
                    items.append((name, str(value), label))
                    i += 1
        except OSError:
            pass
    folders = [os.path.join(APPDATA, r"Microsoft\Windows\Start Menu\Programs\Startup"),
               os.path.join(PROGRAMDATA, r"Microsoft\Windows\Start Menu\Programs\StartUp")]
    for folder in folders:
        if os.path.isdir(folder):
            for f in os.listdir(folder):
                if f.lower() != "desktop.ini":
                    items.append((os.path.splitext(f)[0], os.path.join(folder, f), "Carpeta Inicio"))
    return items


def load_history() -> list:
    try:
        with open(HISTORY_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def save_history(entry: dict):
    hist = load_history()
    hist.insert(0, entry)
    os.makedirs(os.path.dirname(HISTORY_FILE), exist_ok=True)
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(hist[:200], f, ensure_ascii=False, indent=1)


# ------------------------------------------------------------------ hilos de trabajo
class ScanThread(QThread):
    result = Signal(str, object)

    def __init__(self, categories):
        super().__init__()
        self.categories = categories

    def run(self):
        for cat in self.categories:
            try:
                res = cat.scan()
            except Exception as ex:  # nunca dejar la app colgada por una carpeta rara
                res = ScanResult(note=f"Error al analizar: {ex}")
            self.result.emit(cat.id, res)


class RestorePointThread(QThread):
    done = Signal(bool, str)

    def run(self):
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
               "Checkpoint-Computer -Description 'Brisa - antes de limpiar' -RestorePointType MODIFY_SETTINGS"]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, errors="ignore",
                               creationflags=NO_WINDOW, timeout=300)
            self.done.emit(r.returncode == 0, (r.stderr or r.stdout).strip())
        except Exception as ex:
            self.done.emit(False, str(ex))


class CleanThread(QThread):
    progress = Signal(int, int)
    finished_clean = Signal(int, int)

    def __init__(self, jobs):
        super().__init__()
        self.jobs = jobs  # [(Category, ScanResult)]

    def run(self):
        total = sum(max(1, len(res.files)) for _, res in self.jobs)
        done = freed = errors = 0
        for cat, res in self.jobs:
            if cat.method == "recyclebin":
                if res.count and empty_recycle_bin():
                    freed += res.total
                done += 1
                self.progress.emit(done, total)
                continue
            for path, size in res.files:
                if cat.method == "trash":
                    try:
                        send2trash(path)
                        ok = True
                    except Exception:
                        ok = False
                else:
                    ok = delete_file(path)
                if ok:
                    freed += size
                else:
                    errors += 1
                done += 1
                if done % 200 == 0:
                    self.progress.emit(done, total)
            for root in res.roots:
                remove_empty_dirs(root)
        self.progress.emit(total, total)
        self.finished_clean.emit(freed, errors)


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


# ------------------------------------------------------------------ ventana principal
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.admin = is_admin()
        self.setWindowTitle("Brisa — Limpiador de Windows" + (" (administrador)" if self.admin else ""))
        self.setWindowIcon(QIcon(svg_pixmap(ICONS["logo"], ACCENT, 32)))
        self.resize(1280, 840)
        self.setMinimumSize(1060, 720)
        self.categories = build_categories(self.admin)
        self.rows: dict[str, CategoryRow] = {}
        self.state = "idle"
        self.last_scan = None
        self.threads = []

        root = QWidget(objectName="Root")
        self.setCentralWidget(root)
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(self._sidebar())
        self.pages = QStackedWidget()
        self.pages.addWidget(self._clean_page())
        self.pages.addWidget(self._startup_page())
        self.pages.addWidget(self._soon_page("Desinstalar programas",
                                             "Lista de programas instalados con desinstalación limpia."))
        self.pages.addWidget(self._soon_page("Analizar disco", "Mapa de carpetas y archivos más pesados."))
        self.pages.addWidget(self._history_page())
        h.addWidget(self.pages, 1)
        self._dark_title_bar()
        QTimer.singleShot(300, self.start_scan)

    # ---------- barra lateral
    def _sidebar(self) -> QWidget:
        side = QWidget(objectName="Sidebar")
        side.setAttribute(Qt.WA_StyledBackground)
        side.setFixedWidth(240)
        v = QVBoxLayout(side)
        v.setContentsMargins(16, 24, 16, 24)
        v.setSpacing(4)
        logo = QHBoxLayout()
        logo.setContentsMargins(8, 0, 0, 20)
        logo.setSpacing(10)
        icon = QLabel()
        icon.setPixmap(svg_pixmap(ICONS["logo"], ACCENT, 28))
        logo.addWidget(icon)
        logo.addWidget(label("Brisa", "Logo"), 1)
        v.addLayout(logo)

        self.nav = QButtonGroup(self)
        entries = [("clean", "Limpieza"), ("startup", "Inicio de Windows"), ("uninstall", "Desinstalar programas"),
                   ("disk", "Analizar disco"), ("history", "Historial")]
        for i, (key, text) in enumerate(entries):
            b = QPushButton("  " + text, objectName="Nav", checkable=True, cursor=Qt.PointingHandCursor)
            b.setIcon(nav_icon(ICONS[key]))
            b.setMinimumHeight(42)
            self.nav.addButton(b, i)
            v.addWidget(b)
        self.nav.button(0).setChecked(True)
        self.nav.idClicked.connect(self._go)
        v.addStretch(1)

        disk = card()
        dv = QVBoxLayout(disk)
        dv.setContentsMargins(14, 12, 14, 14)
        dv.setSpacing(6)
        drive = (os.environ.get("SystemDrive", "C:") + "\\") if IS_WIN else "/"
        u = shutil.disk_usage(drive)
        dv.addWidget(label(f"Disco {drive.rstrip(chr(92))}", "Small"))
        self.disk_label = label(f"{fmt_bytes(u.free)} libres de {fmt_bytes(u.total)}", "Bold")
        dv.addWidget(self.disk_label)
        self.disk_bar = QProgressBar(maximum=1000, textVisible=False)
        self.disk_bar.setFixedHeight(6)
        self.disk_bar.setValue(int(1000 * u.used / u.total))
        dv.addWidget(self.disk_bar)
        v.addWidget(disk)
        return side

    def _go(self, idx: int):
        if idx == 4:
            self._fill_history()
        self.pages.setCurrentIndex(idx)

    # ---------- página de limpieza
    def _clean_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(40, 32, 40, 32)
        v.setSpacing(22)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(4)
        titles.addWidget(label("Limpieza del sistema", "Title"))
        self.subtitle = label("", "Muted")
        titles.addWidget(self.subtitle)
        header.addLayout(titles, 1)
        self.rescan_btn = QPushButton("Volver a analizar", objectName="Secondary", cursor=Qt.PointingHandCursor)
        self.rescan_btn.clicked.connect(self.start_scan)
        header.addWidget(self.rescan_btn, 0, Qt.AlignBottom)
        v.addLayout(header)

        if IS_WIN and not self.admin:
            banner = QFrame(objectName="Banner")
            bh = QHBoxLayout(banner)
            bh.setContentsMargins(16, 10, 10, 10)
            bh.addWidget(label("Sin permisos de administrador: se omiten C:\\Windows\\Temp, Windows Update "
                               "y el punto de restauración.", wrap=True), 1)
            elevate = QPushButton("Reiniciar como administrador", objectName="Secondary",
                                  cursor=Qt.PointingHandCursor)
            elevate.clicked.connect(self._elevate)
            bh.addWidget(elevate)
            v.addWidget(banner)

        mid = QHBoxLayout()
        mid.setSpacing(22)
        left = card()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(28, 28, 28, 24)
        lv.setSpacing(18)
        lv.addStretch(1)
        self.gauge = Gauge()
        lv.addWidget(self.gauge, 0, Qt.AlignHCenter)
        self.clean_btn = QPushButton("Limpiar ahora", objectName="Primary", cursor=Qt.PointingHandCursor)
        self.clean_btn.clicked.connect(self.on_primary)
        lv.addWidget(self.clean_btn)
        self.restore = QCheckBox("Crear punto de restauración antes")
        self.restore.setChecked(self.admin)
        self.restore.setEnabled(self.admin)
        if not self.admin:
            self.restore.setToolTip("Requiere ejecutar como administrador")
        lv.addWidget(self.restore, 0, Qt.AlignHCenter)
        self.status = label("", "Small", True)
        self.status.setAlignment(Qt.AlignHCenter)
        lv.addWidget(self.status)
        lv.addStretch(1)
        left.setMinimumWidth(320)
        mid.addWidget(left, 1)

        right = card()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(20, 20, 20, 12)
        rv.setSpacing(8)
        rh = QHBoxLayout()
        rh.setContentsMargins(6, 0, 6, 4)
        rh.addWidget(label("Qué se va a limpiar", "H2"), 1)
        rh.addWidget(label("Vista previa antes de borrar", "Small"))
        rv.addLayout(rh)
        holder = QWidget()
        hv = QVBoxLayout(holder)
        hv.setContentsMargins(0, 0, 6, 0)
        hv.setSpacing(0)
        for cat in self.categories:
            row = CategoryRow(cat, self.admin)
            row.changed.connect(self.refresh_total)
            row.preview.connect(self.show_preview)
            self.rows[cat.id] = row
            hv.addWidget(row)
        hv.addStretch(1)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setWidget(holder)
        scroll.viewport().setAutoFillBackground(False)
        holder.setAutoFillBackground(False)
        rv.addWidget(scroll, 1)
        mid.addWidget(right, 2)
        v.addLayout(mid, 1)

        bottom = QHBoxLayout()
        bottom.setSpacing(16)
        n_start = len(startup_entries())
        self.start_card_text = f"{n_start} programa{'s' if n_start != 1 else ''} se abren con Windows"
        bottom.addWidget(self._mini_card("Inicio de Windows", self.start_card_text, "Revisar →", 1))
        bottom.addWidget(self._mini_card("Historial", "Cada limpieza queda registrada", "Ver historial →", 4))
        bottom.addWidget(self._mini_card("Privacidad", "Sin publicidad ni telemetría", None, None,
                                         "Todo se procesa en tu PC"))
        v.addLayout(bottom)
        self._update_subtitle()
        return page

    def _mini_card(self, small, bold, link, page_idx, extra=None) -> QFrame:
        c = card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(18, 14, 18, 14)
        cv.setSpacing(4)
        cv.addWidget(label(small, "Small"))
        cv.addWidget(label(bold, "Bold"))
        if link:
            b = QPushButton(link, objectName="Link", cursor=Qt.PointingHandCursor)
            b.clicked.connect(lambda: (self.nav.button(page_idx).setChecked(True), self._go(page_idx)))
            cv.addWidget(b, 0, Qt.AlignLeft)
        if extra:
            cv.addWidget(label(extra, "Small"))
        return c

    def _update_subtitle(self):
        hist = load_history()
        if hist:
            days = (datetime.now().date() - datetime.fromisoformat(hist[0]["fecha"]).date()).days
            last = "hoy" if days == 0 else "ayer" if days == 1 else f"hace {days} días"
        else:
            last = "nunca"
        scan = f"hoy, {self.last_scan:%H:%M}" if self.last_scan else "—"
        self.subtitle.setText(f"Último análisis: {scan} · Última limpieza: {last}")

    # ---------- análisis
    def start_scan(self):
        if self.state in ("scanning", "cleaning"):
            return
        self.state = "scanning"
        self.clean_btn.setEnabled(False)
        self.rescan_btn.setEnabled(False)
        self.status.setText("")
        self.gauge.set_busy("analizando…")
        for row in self.rows.values():
            row.setEnabled(True)
            row.set_scanning()
        t = ScanThread(self.categories)
        t.result.connect(self._on_scan_result)
        t.finished.connect(self._scan_finished)
        self._keep(t)
        t.start()

    def _on_scan_result(self, cat_id, res):
        self.rows[cat_id].set_result(res)

    def _scan_finished(self):
        self.state = "ready"
        self.last_scan = datetime.now()
        biggest = max((r.result.total for r in self.rows.values()), default=0)
        for row in self.rows.values():
            row.set_bar(biggest)
        self.rescan_btn.setEnabled(True)
        self.clean_btn.setText("Limpiar ahora")
        self._update_subtitle()
        self.refresh_total()

    def refresh_total(self):
        if self.state != "ready":
            return
        selected = sum(r.result.total for r in self.rows.values() if r.selected)
        everything = sum(r.result.total for r in self.rows.values()) or 1
        self.gauge.set_value(selected / everything, fmt_bytes(selected), "para liberar")
        self.clean_btn.setEnabled(selected > 0)

    def show_preview(self, cat_id):
        row = self.rows[cat_id]
        PreviewDialog(self, row.cat.name, row.result).exec()

    # ---------- limpieza
    def on_primary(self):
        if self.state == "done":
            self.start_scan()
            return
        jobs = [(r.cat, r.result) for r in self.rows.values() if r.selected]
        if not jobs:
            return
        total = sum(res.total for _, res in jobs)
        lines = "\n".join(f"•  {c.name}: {fmt_bytes(res.total)}" for c, res in jobs)
        msg = (f"Se van a liberar {fmt_bytes(total)}:\n\n{lines}\n\n"
               "Los temporales y cachés se borran de forma permanente."
               + ("\nLas descargas viejas van a la Papelera." if any(c.method == "trash" for c, _ in jobs) else "")
               + "\n\n¿Continuar?")
        if QMessageBox.question(self, "Confirmar limpieza", msg) != QMessageBox.Yes:
            return
        self.jobs = jobs
        self.state = "cleaning"
        self.clean_btn.setEnabled(False)
        self.rescan_btn.setEnabled(False)
        for row in self.rows.values():
            row.setEnabled(False)
        if self.restore.isChecked() and self.restore.isEnabled():
            self.gauge.set_busy("creando punto de restauración…")
            t = RestorePointThread()
            t.done.connect(self._restore_done)
            self._keep(t)
            t.start()
        else:
            self._run_clean()

    def _restore_done(self, ok, detail):
        if not ok:
            ask = QMessageBox.question(
                self, "Punto de restauración",
                "No se pudo crear el punto de restauración (puede que la Protección del sistema esté "
                f"desactivada).\n\n{detail[:400]}\n\n¿Limpiar igual?")
            if ask != QMessageBox.Yes:
                self.state = "ready"
                for row in self.rows.values():
                    row.setEnabled(True)
                self.rescan_btn.setEnabled(True)
                self.refresh_total()
                return
        self._run_clean()

    def _run_clean(self):
        self.gauge.set_busy("limpiando…")
        t = CleanThread(self.jobs)
        t.progress.connect(lambda d, n: self.status.setText(f"Procesando {d:,} de {n:,}".replace(",", ".")))
        t.finished_clean.connect(self._clean_done)
        self._keep(t)
        t.start()

    def _clean_done(self, freed, errors):
        self.state = "done"
        self.gauge.set_value(1, "¡Listo!", f"{fmt_bytes(freed)} liberados", done=True)
        self.status.setText(f"{errors} archivos en uso se saltearon." if errors else "")
        self.clean_btn.setText("Analizar de nuevo")
        self.clean_btn.setEnabled(True)
        self.rescan_btn.setEnabled(True)
        save_history({"fecha": datetime.now().isoformat(timespec="seconds"), "liberado": freed,
                      "categorias": [c.name for c, _ in self.jobs], "omitidos": errors})
        self._update_subtitle()
        drive = (os.environ.get("SystemDrive", "C:") + "\\") if IS_WIN else "/"
        u = shutil.disk_usage(drive)
        self.disk_label.setText(f"{fmt_bytes(u.free)} libres de {fmt_bytes(u.total)}")
        self.disk_bar.setValue(int(1000 * u.used / u.total))

    # ---------- otras páginas
    def _page_shell(self, title, subtitle):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(40, 32, 40, 32)
        v.setSpacing(18)
        v.addWidget(label(title, "Title"))
        v.addWidget(label(subtitle, "Muted", True))
        return page, v

    def _startup_page(self):
        page, v = self._page_shell("Inicio de Windows",
                                   "Programas que se abren al encender la PC. Para desactivarlos por ahora usá "
                                   "el Administrador de tareas › Aplicaciones de arranque.")
        tree = QTreeWidget()
        tree.setHeaderLabels(["Programa", "Origen", "Comando"])
        tree.setRootIsDecorated(False)
        tree.setAlternatingRowColors(True)
        for name, cmd, origin in startup_entries():
            tree.addTopLevelItem(QTreeWidgetItem([name, origin, cmd]))
        tree.setColumnWidth(0, 220)
        tree.setColumnWidth(1, 170)
        v.addWidget(tree, 1)
        return page

    def _soon_page(self, title, desc):
        page, v = self._page_shell(title, desc)
        c = card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(24, 24, 24, 24)
        cv.addWidget(label("Esta sección está en desarrollo.", "H2"))
        v.addWidget(c)
        v.addStretch(1)
        return page

    def _history_page(self):
        page, v = self._page_shell("Historial", "Registro de cada limpieza que hiciste con Brisa.")
        self.history_tree = QTreeWidget()
        self.history_tree.setHeaderLabels(["Fecha", "Liberado", "Categorías"])
        self.history_tree.setRootIsDecorated(False)
        self.history_tree.setAlternatingRowColors(True)
        self.history_tree.setColumnWidth(0, 180)
        self.history_tree.setColumnWidth(1, 110)
        v.addWidget(self.history_tree, 1)
        return page

    def _fill_history(self):
        self.history_tree.clear()
        for e in load_history():
            fecha = datetime.fromisoformat(e["fecha"]).strftime("%d/%m/%Y %H:%M")
            self.history_tree.addTopLevelItem(
                QTreeWidgetItem([fecha, fmt_bytes(e.get("liberado", 0)), ", ".join(e.get("categorias", []))]))

    # ---------- utilidades
    def _keep(self, t: QThread):
        self.threads.append(t)
        t.finished.connect(lambda: self.threads.remove(t) if t in self.threads else None)

    def _elevate(self):
        if relaunch_as_admin():
            QApplication.quit()

    def _dark_title_bar(self):
        if not IS_WIN:
            return
        try:
            val = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(int(self.winId()), 20, ctypes.byref(val), 4)
        except Exception:
            pass

    def closeEvent(self, e):
        if self.state == "cleaning":
            QMessageBox.information(self, "Brisa", "Esperá a que termine la limpieza.")
            e.ignore()
            return
        for t in list(self.threads):
            t.wait(3000)
        e.accept()


def main():
    if IS_WIN:
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Brisa.Limpiador")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    os.makedirs(os.path.dirname(HISTORY_FILE), exist_ok=True)
    check_path = os.path.join(os.path.dirname(HISTORY_FILE), "check.svg")
    with open(check_path, "w", encoding="utf-8") as f:
        f.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#0B1F17" '
                'stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12l5 5 9-10"/></svg>')
    app.setStyleSheet(build_qss(check_path))
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
