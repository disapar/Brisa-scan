"""Constantes, estilo visual y utilidades compartidas."""

import ctypes
import os
import subprocess
import sys

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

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


def resource_path(rel: str) -> str:
    """Ruta a un archivo del proyecto, también dentro del .exe de PyInstaller."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, rel)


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
    QMessageBox QLabel {{ color: {TEXT}; }}
    QMessageBox QPushButton, QDialogButtonBox QPushButton {{
        background: #1A1E26; color: {TEXT}; border: 1px solid #343A46; border-radius: 8px;
        padding: 8px 18px; min-width: 90px; font-weight: 600; }}
    QMessageBox QPushButton:hover, QDialogButtonBox QPushButton:hover {{ background: #252A34; }}
    QMessageBox QPushButton:default, QDialogButtonBox QPushButton:default {{
        background: {ACCENT}; color: #0B1F17; border: 1px solid {ACCENT}; }}
    QMessageBox QPushButton:default:hover {{ background: #4ADEA8; }}
    QMessageBox QPushButton:focus {{ outline: none; }}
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
    QProgressBar[warn="true"]::chunk {{ background: #FBBF24; }}
    QPushButton#PrimarySm {{ background: {ACCENT}; color: #0B1F17; border: none; border-radius: 8px;
                            padding: 10px 20px; font-weight: 700; min-height: 22px; }}
    QPushButton#PrimarySm:hover {{ background: #4ADEA8; }}
    QPushButton#PrimarySm:disabled {{ background: #23332D; color: #5E6E67; }}
    QLineEdit {{ background: #1A1E26; border: 1px solid #343A46; border-radius: 8px; padding: 9px 12px;
                selection-background-color: #1F3A31; }}
    QLineEdit:focus {{ border-color: {ACCENT}; }}
    QSplitter::handle {{ background: transparent; }}
    QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 0; }}
    QScrollBar::handle:horizontal {{ background: #343A46; border-radius: 4px; min-width: 30px; }}
    QScrollArea {{ background: transparent; border: none; }}
    QScrollArea > QWidget > QWidget {{ background: transparent; }}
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
