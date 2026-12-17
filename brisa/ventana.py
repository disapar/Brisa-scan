"""Ventana principal de Brisa."""

import ctypes
import os
import shutil
from datetime import datetime

from PySide6.QtCore import Qt, QThread, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QFrame, QHBoxLayout, QLabel,
    QMainWindow, QMessageBox, QProgressBar, QPushButton, QScrollArea,
    QStackedWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .base import (ACCENT, ICONS, IS_WIN, fmt_bytes, is_admin, nav_icon, relaunch_as_admin,
                   resource_path, svg_pixmap)
from .limpieza import (CleanThread, RestorePointThread, ScanThread, build_categories, load_history,
                       save_history, startup_entries)
from .discos import DrivesPage
from .programas import ProgramsPage
from . import __version__
from .widgets import CategoryRow, Gauge, PreviewDialog, ask, card, info, label


# ------------------------------------------------------------------ ventana principal
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.admin = is_admin()
        self.setWindowTitle("Brisa — Limpiador de Windows" + (" (administrador)" if self.admin else ""))
        ico = resource_path(os.path.join("assets", "brisa.ico"))
        self.setWindowIcon(QIcon(ico) if os.path.exists(ico) else QIcon(svg_pixmap(ICONS["logo"], ACCENT, 32)))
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
        self.pages.addWidget(ProgramsPage())
        self.pages.addWidget(DrivesPage())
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
                   ("disk", "Discos"), ("history", "Historial")]
        for i, (key, text) in enumerate(entries):
            b = QPushButton("  " + text, objectName="Nav", checkable=True, cursor=Qt.PointingHandCursor)
            b.setIcon(nav_icon(ICONS[key]))
            b.setMinimumHeight(42)
            self.nav.addButton(b, i)
            v.addWidget(b)
        self.nav.button(0).setChecked(True)
        self.nav.idClicked.connect(self._go)
        v.addStretch(1)
        v.addWidget(label(f"Versión {__version__}", "Small"))
        v.addSpacing(8)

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
        page = self.pages.widget(idx)
        if hasattr(page, "on_show"):
            QTimer.singleShot(0, page.on_show)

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
        if ask(self, "Confirmar limpieza", msg, yes="Limpiar", no="Cancelar") != QMessageBox.Yes:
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
            answer = ask(
                self, "Punto de restauración",
                "No se pudo crear el punto de restauración (puede que la Protección del sistema esté "
                f"desactivada).\n\n{detail[:400]}\n\n¿Limpiar igual?",
                yes="Limpiar igual", no="Cancelar")
            if answer != QMessageBox.Yes:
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
            info(self, "Brisa", "Esperá a que termine la limpieza.")
            e.ignore()
            return
        for t in list(self.threads):
            t.wait()
        for i in range(self.pages.count()):
            page = self.pages.widget(i)
            if hasattr(page, "shutdown"):
                page.shutdown()
        e.accept()
