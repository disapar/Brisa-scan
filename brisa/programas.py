"""Programas instalados: lista, desinstalación y búsqueda de restos."""

import ctypes
import os
import re
import subprocess
from dataclasses import dataclass

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QHeaderView, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .base import IS_WIN, APPDATA, LOCAL, PROGRAMDATA, WINDIR, fmt_bytes, send2trash
from .limpieza import walk_files
from .widgets import label


@dataclass
class Program:
    name: str
    publisher: str
    version: str
    size: int          # bytes (0 = desconocido)
    date: str          # AAAAMMDD
    uninstall: str
    location: str


# ------------------------------------------------------------------ registro
def _values(key) -> dict:
    import winreg
    out, i = {}, 0
    while True:
        try:
            name, value, _ = winreg.EnumValue(key, i)
        except OSError:
            return out
        out[name] = value
        i += 1


def installed_programs() -> list:
    if not IS_WIN:
        return []
    import winreg
    path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    sources = [(winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY),
               (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY),
               (winreg.HKEY_CURRENT_USER, 0)]
    seen, out = set(), []
    for hive, view in sources:
        try:
            root = winreg.OpenKey(hive, path, 0, winreg.KEY_READ | view)
        except OSError:
            continue
        with root:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(root, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(root, sub, 0, winreg.KEY_READ | view) as k:
                        v = _values(k)
                except OSError:
                    continue
                name = str(v.get("DisplayName", "")).strip()
                cmd = str(v.get("UninstallString", "")).strip()
                if not name or not cmd:
                    continue
                if v.get("SystemComponent") == 1 or v.get("ParentKeyName"):
                    continue
                if str(v.get("ReleaseType", "")) in ("Update", "Hotfix", "Security Update"):
                    continue
                ident = (name.lower(), str(v.get("DisplayVersion", "")))
                if ident in seen:
                    continue
                seen.add(ident)
                size = v.get("EstimatedSize", 0)
                out.append(Program(
                    name=name, publisher=str(v.get("Publisher", "")).strip(),
                    version=str(v.get("DisplayVersion", "")).strip(),
                    size=int(size) * 1024 if isinstance(size, int) else 0,
                    date=str(v.get("InstallDate", "")).strip(), uninstall=cmd,
                    location=str(v.get("InstallLocation", "")).strip().strip('"'),
                ))
    out.sort(key=lambda p: p.name.lower())
    return out


# ------------------------------------------------------------------ desinstalar
def split_command(cmd: str):
    cmd = cmd.strip()
    if cmd.startswith('"'):
        end = cmd.find('"', 1)
        return cmd[1:end], cmd[end + 1:].strip()
    idx = cmd.lower().find(".exe")
    if idx != -1:
        return cmd[:idx + 4], cmd[idx + 4:].strip()
    exe, _, args = cmd.partition(" ")
    return exe, args


def uninstall_command(p: Program) -> str:
    cmd = p.uninstall
    if "msiexec" in cmd.lower():  # algunos instaladores MSI apuntan a "reparar" (/I) en vez de quitar (/X)
        cmd = re.sub(r"(?i)/I\s*\{", "/X{", cmd)
    return cmd


def runas_and_wait(exe: str, args: str):
    """Ejecuta con permisos de administrador (pide UAC) y espera a que termine."""
    from ctypes import wintypes

    class SEI(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
                    ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR),
                    ("lpParameters", wintypes.LPCWSTR), ("lpDirectory", wintypes.LPCWSTR),
                    ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE), ("lpIDList", ctypes.c_void_p),
                    ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY), ("dwHotKey", wintypes.DWORD),
                    ("hIconOrMonitor", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]

    sei = SEI(cbSize=ctypes.sizeof(SEI), fMask=0x40, lpVerb="runas", lpFile=exe, lpParameters=args, nShow=1)
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(sei)):
        raise ctypes.WinError()
    if sei.hProcess:
        k32 = ctypes.windll.kernel32
        k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.WaitForSingleObject(sei.hProcess, 0xFFFFFFFF)
        k32.CloseHandle(sei.hProcess)


class UninstallThread(QThread):
    done = Signal(bool, str)

    def __init__(self, cmd: str):
        super().__init__()
        self.cmd = cmd

    def run(self):
        try:
            try:
                subprocess.Popen(self.cmd).wait()
            except OSError as ex:
                if getattr(ex, "winerror", None) != 740:  # 740 = necesita elevación
                    raise
                runas_and_wait(*split_command(self.cmd))
            self.done.emit(True, "")
        except Exception as ex:
            self.done.emit(False, str(ex))


# ------------------------------------------------------------------ restos
def _env(name: str) -> str:
    return os.environ.get(name, "")


def _clean_name(name: str) -> str:
    name = re.sub(r"\s*\(.*?\)", "", name)
    name = re.sub(r"\s+v?\d+([.,]\d+)+.*$", "", name)
    return name.strip(" -_")


def protected_paths() -> set:
    paths = [WINDIR, _env("ProgramFiles"), _env("ProgramFiles(x86)"), _env("ProgramW6432"), APPDATA, LOCAL,
             PROGRAMDATA, os.path.join(LOCAL, "Programs"), os.path.expanduser("~"),
             os.path.join(_env("ProgramFiles"), "Common Files"), os.path.join(_env("ProgramFiles(x86)"), "Common Files")]
    return {os.path.normcase(os.path.abspath(p)) for p in paths if p}


def find_leftovers(p: Program) -> list:
    """Carpetas que suelen quedar después de desinstalar: [(ruta, bytes, segura)].

    "segura" es True para la carpeta de instalación y las que coinciden con el nombre completo;
    las coincidencias aproximadas (nombre sin versión) se muestran desmarcadas.
    """
    bases = [_env("ProgramFiles"), _env("ProgramFiles(x86)"), APPDATA, LOCAL, PROGRAMDATA,
             os.path.join(LOCAL, "Programs")]
    names = [(p.name, True)]
    short = _clean_name(p.name)
    if short and short != p.name:
        names.append((short, False))
    candidates = [(p.location, True)] if p.location else []
    for base in filter(None, bases):
        for n, exact in names:
            if len(n) < 3:
                continue
            candidates.append((os.path.join(base, n), exact))
            if p.publisher and len(p.publisher) >= 3:
                candidates.append((os.path.join(base, p.publisher, n), exact))
    blocked = protected_paths()
    windir = os.path.normcase(WINDIR) + os.sep
    found, seen = [], set()
    for c, exact in candidates:
        full = os.path.normcase(os.path.abspath(c))
        if full in seen or full in blocked or len(full) <= 3 or full.startswith(windir) or not os.path.isdir(full):
            continue
        seen.add(full)
        found.append((c, sum(s for _, s in walk_files(c)), exact))
    return found


class LeftoversDialog(QDialog):
    def __init__(self, parent, program: Program, items: list):
        super().__init__(parent)
        self.setWindowTitle(f"Restos de {program.name}")
        self.resize(760, 440)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)
        lay.addWidget(label(f"Se encontraron {len(items)} carpeta(s) que dejó {program.name}", "H2"))
        lay.addWidget(label("Revisá la lista: lo que marques va a la Papelera, así que se puede recuperar.",
                            "Muted", True))
        self.list = QListWidget()
        for path, size, exact in items:
            extra = "" if exact else "    (coincidencia aproximada: revisala)"
            it = QListWidgetItem(f"{fmt_bytes(size):>8}    {path}{extra}")
            it.setData(Qt.UserRole, path)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if exact else Qt.Unchecked)
            self.list.addItem(it)
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("Cancelar", objectName="Secondary")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("Enviar a la Papelera", objectName="PrimarySm", cursor=Qt.PointingHandCursor)
        ok.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)

    def selected(self) -> list:
        return [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.Checked]


# ------------------------------------------------------------------ página
class SortItem(QTreeWidgetItem):
    def __lt__(self, other):
        col = self.treeWidget().sortColumn() if self.treeWidget() else 0
        a, b = self.data(col, Qt.UserRole), other.data(col, Qt.UserRole)
        if a is not None and b is not None:
            return a < b
        return self.text(col).lower() < other.text(col).lower()


class ProgramsPage(QWidget):
    def __init__(self):
        super().__init__()
        self.programs, self.loaded, self.thread = [], False, None
        self.last_uninstalled = None
        v = QVBoxLayout(self)
        v.setContentsMargins(40, 32, 40, 32)
        v.setSpacing(16)
        v.addWidget(label("Desinstalar programas", "Title"))
        self.subtitle = label("", "Muted")
        v.addWidget(self.subtitle)

        bar = QHBoxLayout()
        self.search = QLineEdit(placeholderText="Buscar por nombre o editor…")
        self.search.textChanged.connect(self.apply_filter)
        bar.addWidget(self.search, 1)
        refresh = QPushButton("Actualizar lista", objectName="Secondary", cursor=Qt.PointingHandCursor)
        refresh.clicked.connect(self.reload)
        bar.addWidget(refresh)
        v.addLayout(bar)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Programa", "Editor", "Tamaño", "Instalado", "Versión"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(0, Qt.AscendingOrder)
        h = self.tree.header()
        h.setStretchLastSection(False)
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        for col, w in ((1, 240), (2, 90), (3, 100), (4, 130)):
            h.resizeSection(col, w)
        self.tree.itemSelectionChanged.connect(self._selection)
        self.tree.itemDoubleClicked.connect(lambda *_: self.uninstall())
        v.addWidget(self.tree, 1)

        foot = QHBoxLayout()
        self.selected_label = label("Elegí un programa de la lista", "Muted")
        foot.addWidget(self.selected_label, 1)
        self.leftovers_btn = QPushButton("Buscar restos", objectName="Secondary", cursor=Qt.PointingHandCursor)
        self.leftovers_btn.clicked.connect(self.leftovers)
        self.uninstall_btn = QPushButton("Desinstalar", objectName="PrimarySm", cursor=Qt.PointingHandCursor)
        self.uninstall_btn.clicked.connect(self.uninstall)
        foot.addWidget(self.leftovers_btn)
        foot.addWidget(self.uninstall_btn)
        v.addLayout(foot)
        self._selection()

    def on_show(self):
        if not self.loaded:
            self.reload()

    def reload(self):
        self.loaded = True
        self.programs = installed_programs()
        self.tree.setSortingEnabled(False)
        self.tree.clear()
        for p in self.programs:
            date = f"{p.date[6:8]}/{p.date[4:6]}/{p.date[:4]}" if re.fullmatch(r"\d{8}", p.date) else ""
            it = SortItem([p.name, p.publisher, fmt_bytes(p.size) if p.size else "—", date, p.version])
            it.setData(2, Qt.UserRole, p.size)
            it.setData(3, Qt.UserRole, p.date if date else "")
            it.setData(0, Qt.UserRole + 1, p)
            it.setTextAlignment(2, Qt.AlignRight | Qt.AlignVCenter)
            self.tree.addTopLevelItem(it)
        self.tree.setSortingEnabled(True)
        total = sum(p.size for p in self.programs)
        self.subtitle.setText(f"{len(self.programs)} programas instalados · {fmt_bytes(total)} en total")
        self.apply_filter(self.search.text())
        self._selection()

    def apply_filter(self, text: str):
        t = text.lower().strip()
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            it.setHidden(bool(t) and t not in it.text(0).lower() and t not in it.text(1).lower())

    def current(self):
        items = self.tree.selectedItems()
        return items[0].data(0, Qt.UserRole + 1) if items else None

    def _selection(self):
        p = self.current()
        self.uninstall_btn.setEnabled(p is not None and self.thread is None)
        self.leftovers_btn.setEnabled(p is not None or self.last_uninstalled is not None)
        if p:
            self.selected_label.setText(f"{p.name}" + (f" · {p.publisher}" if p.publisher else ""))

    def uninstall(self):
        p = self.current()
        if not p or self.thread:
            return
        if QMessageBox.question(self, "Desinstalar",
                                f"¿Desinstalar {p.name}?\n\nSe va a abrir el desinstalador del propio programa.") \
                != QMessageBox.Yes:
            return
        self.last_uninstalled = p
        self.selected_label.setText(f"Desinstalando {p.name}… seguí los pasos del desinstalador.")
        self.thread = UninstallThread(uninstall_command(p))
        self.thread.done.connect(self._uninstall_done)
        self.thread.start()
        self._selection()

    def _uninstall_done(self, ok: bool, error: str):
        self.thread = None
        p = self.last_uninstalled
        self.reload()
        if not ok:
            QMessageBox.warning(self, "Desinstalar", f"No se pudo abrir el desinstalador:\n\n{error}")
            return
        still = any(x.name == p.name and x.version == p.version for x in self.programs)
        if still:
            self.selected_label.setText(f"{p.name} sigue instalado. Si el desinstalador sigue abierto, "
                                        "terminalo y tocá «Actualizar lista».")
        else:
            self.selected_label.setText(f"{p.name} se desinstaló. Podés buscar los restos que dejó.")
            self.leftovers(p)

    def leftovers(self, program=None):
        p = program or self.current() or self.last_uninstalled
        if not p:
            return
        if any(x.name == p.name and x.version == p.version for x in self.programs):
            QMessageBox.information(self, "Buscar restos",
                                    f"{p.name} todavía está instalado. Desinstalalo primero; si no, "
                                    "sus carpetas no son restos sino el programa en sí.")
            return
        items = find_leftovers(p)
        if not items:
            QMessageBox.information(self, "Buscar restos", f"No quedaron carpetas de {p.name}.")
            return
        if send2trash is None:
            QMessageBox.warning(self, "Buscar restos", "Falta instalar send2trash.")
            return
        dlg = LeftoversDialog(self, p, items)
        if dlg.exec() != QDialog.Accepted:
            return
        failed = []
        for path in dlg.selected():
            try:
                send2trash(path)
            except Exception:
                failed.append(path)
        msg = "Las carpetas se enviaron a la Papelera."
        if failed:
            msg += "\n\nNo se pudieron mover (¿en uso o sin permisos?):\n" + "\n".join(failed)
        QMessageBox.information(self, "Buscar restos", msg)
