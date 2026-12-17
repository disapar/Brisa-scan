"""Análisis y limpieza de archivos basura."""

import ctypes
import glob
import json
import os
import stat
import subprocess
import tempfile
import time
from dataclasses import dataclass, field

from PySide6.QtCore import QThread, Signal

from .base import APPDATA, HISTORY_FILE, IS_WIN, LOCAL, NO_WINDOW, PROGRAMDATA, WINDIR, send2trash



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


def is_link(path: str) -> bool:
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
    if not root or not os.path.isdir(root) or is_link(root):
        return out
    cutoff = time.time() - older_than_days * 86400 if older_than_days else None
    for dirpath, dirnames, filenames in os.walk(root, onerror=lambda e: None):
        dirnames[:] = [d for d in dirnames if not is_link(os.path.join(dirpath, d))]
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
    if not os.path.isdir(root) or is_link(root):
        return
    for dirpath, dirnames, _ in os.walk(root, topdown=False):
        for d in dirnames:
            p = os.path.join(dirpath, d)
            if not is_link(p):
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
    progress = Signal(object, object)
    finished_clean = Signal(object, object)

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
