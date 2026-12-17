"""Punto de arranque de la aplicación."""

import ctypes
import os
import sys
import traceback

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from .base import HISTORY_FILE, IS_WIN, build_qss
from .ventana import MainWindow

CHECK_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#0B1F17" '
             'stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12l5 5 9-10"/></svg>')


def main() -> int:
    smoke = "--smoke-test" in sys.argv
    errors = []
    if smoke:  # usado por GitHub Actions: abre la ventana, recorre las páginas y cierra
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        sys.excepthook = lambda *exc: errors.append("".join(traceback.format_exception(*exc)))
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
        f.write(CHECK_SVG)
    app.setStyleSheet(build_qss(check_path))
    win = MainWindow()
    win.show()
    if smoke:
        for i in range(win.pages.count()):
            QTimer.singleShot(800 + i * 700, lambda i=i: win._go(i))
        QTimer.singleShot(800 + win.pages.count() * 700 + 3000, win.close)
    code = app.exec()
    if smoke:
        for e in errors:
            print(e, file=sys.stderr)
        print("Prueba de arranque:", "OK" if not errors else f"{len(errors)} error(es)")
        return 1 if errors else 0
    return code
