# -*- coding: utf-8 -*-
"""Nettoyage de disque : les mêmes catégories que le nettoyage intégré à Windows, rien de plus.

Garde-fous : aucun lien ni jonction n'est suivi, rien n'est supprimé hors des dossiers prévus,
les fichiers temporaires récents (moins de 24 h) sont conservés, un fichier verrouillé est ignoré.
"""
from __future__ import annotations

import ctypes
import os
import stat
import subprocess
import sys
import time
from ctypes import wintypes

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DAY = 86400

ITEMS = [
    {
        "id": "user_temp",
        "name": "Fichiers temporaires",
        "description": "Fichiers laissés par les applications et les installations (plus de 24 heures).",
        "default": True,
        "admin": False,
    },
    {
        "id": "windows_temp",
        "name": "Fichiers temporaires de Windows",
        "description": "Fichiers temporaires du système (plus de 24 heures).",
        "default": True,
        "admin": True,
    },
    {
        "id": "error_reports",
        "name": "Rapports d'erreurs",
        "description": "Rapports de plantage déjà traités ou en attente d'envoi à Microsoft.",
        "default": True,
        "admin": True,
    },
    {
        "id": "delivery_cache",
        "name": "Cache des mises à jour",
        "description": "Copies de mises à jour gardées pour être partagées ; Windows les retélécharge si besoin.",
        "default": True,
        "admin": True,
    },
    {
        "id": "recycle_bin",
        "name": "Corbeille",
        "description": "Supprime définitivement les fichiers de la corbeille.",
        "default": False,
        "admin": False,
    },
]


def _env(name, default=""):
    return os.environ.get(name) or default


def _roots(item_id):
    """[(dossier, âge minimal en secondes, contrôle de sécurité du chemin)]."""
    windir = _env("SystemRoot", r"C:\Windows")
    programdata = _env("ProgramData", r"C:\ProgramData")
    local = _env("LOCALAPPDATA")
    if item_id == "user_temp":
        return [(_env("TEMP") or os.path.join(local, "Temp"), DAY)]
    if item_id == "windows_temp":
        return [(os.path.join(windir, "Temp"), DAY)]
    if item_id == "error_reports":
        roots = [os.path.join(programdata, r"Microsoft\Windows\WER", d) for d in ("ReportArchive", "ReportQueue")]
        if local:
            roots += [os.path.join(local, r"Microsoft\Windows\WER", d) for d in ("ReportArchive", "ReportQueue")]
        return [(r, 0) for r in roots]
    if item_id == "delivery_cache":
        return [
            (
                os.path.join(
                    windir,
                    r"ServiceProfiles\NetworkService\AppData\Local\Microsoft\Windows" r"\DeliveryOptimization\Cache",
                ),
                0,
            )
        ]
    return []


def _safe_root(path: str) -> bool:
    """Refuse tout dossier inattendu (variable TEMP mal configurée, racine de disque…)."""
    if not path or not os.path.isabs(path) or not os.path.isdir(path):
        return False
    norm = os.path.normcase(os.path.abspath(path))
    drive_root = os.path.splitdrive(norm)[0] + os.sep
    if norm == os.path.normcase(drive_root) or len(norm) < 10:
        return False
    tail = os.path.basename(norm.rstrip(os.sep))
    return (
        tail in ("temp", "tmp")
        or os.sep + "wer" + os.sep in norm
        or norm.endswith(os.path.normcase(r"DeliveryOptimization\Cache"))
    )


def _is_reparse(entry) -> bool:
    try:
        attributes = entry.stat(follow_symlinks=False).st_file_attributes
    except OSError:
        return True
    return bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT) or entry.is_symlink()


def _walk(root, min_age, deadline=None):
    """Fichiers supprimables : [(chemin, taille)], et dossiers parcourus (profondeur décroissante)."""
    now = time.time()
    files, folders, stack = [], [], [root]
    while stack:
        if deadline and time.time() > deadline:
            break
        folder = stack.pop()
        try:
            with os.scandir(folder) as iterator:
                for entry in iterator:
                    if _is_reparse(entry):
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                            folders.append((entry.path, entry.stat(follow_symlinks=False).st_mtime))
                        elif entry.is_file(follow_symlinks=False):
                            info = entry.stat(follow_symlinks=False)
                            if now - info.st_mtime >= min_age:
                                files.append((entry.path, info.st_size))
                    except OSError:
                        continue
        except OSError:
            continue
    folders.sort(key=lambda item: item[0].count(os.sep), reverse=True)  # les plus profonds d'abord
    return files, folders


# ---------------------------------------------------------------- corbeille
class SHQUERYRBINFO(ctypes.Structure):
    _pack_ = 8 if sys.maxsize > 2**32 else 1
    _fields_ = [("cbSize", wintypes.DWORD), ("i64Size", ctypes.c_longlong), ("i64NumItems", ctypes.c_longlong)]


def _recycle_bin_size():
    info = SHQUERYRBINFO()
    info.cbSize = ctypes.sizeof(SHQUERYRBINFO)
    if ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info)) != 0:
        return None
    return int(info.i64Size)


# ---------------------------------------------------------------- API
def scan(item_id, time_budget=8.0):
    """Taille récupérable en octets, ou None si inaccessible."""
    if item_id == "recycle_bin":
        return _recycle_bin_size()
    total, reachable = 0, False
    deadline = time.time() + time_budget
    for root, min_age in _roots(item_id):
        if not _safe_root(root):
            continue
        reachable = True
        files, _ = _walk(root, min_age, deadline)
        total += sum(size for _, size in files)
    return total if reachable else None


def clean(item_id):
    """Supprime et retourne (octets libérés, fichiers ignorés)."""
    if item_id == "recycle_bin":
        before = _recycle_bin_size() or 0
        ctypes.windll.shell32.SHEmptyRecycleBinW(
            None, None, 0x1 | 0x2 | 0x4
        )  # sans confirmation, ni progression, ni son
        after = _recycle_bin_size() or 0
        return max(0, before - after), 0
    if item_id == "delivery_cache":
        before = scan(item_id) or 0
        subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Delete-DeliveryOptimizationCache -Force -ErrorAction SilentlyContinue",
            ],
            capture_output=True,
            timeout=180,
            creationflags=NO_WINDOW,
        )
        after = scan(item_id) or 0
        if after >= before and before:
            freed, skipped = _delete_files(item_id)  # repli si la commande n'existe pas (anciennes versions)
            return freed, skipped
        return max(0, before - after), 0
    return _delete_files(item_id)


def _delete_files(item_id):
    freed = skipped = 0
    now = time.time()
    for root, min_age in _roots(item_id):
        if not _safe_root(root):
            continue
        files, folders = _walk(root, min_age)
        for path, size in files:
            try:
                os.remove(path)
                freed += size
            except PermissionError:
                try:
                    os.chmod(path, stat.S_IWRITE)
                    os.remove(path)
                    freed += size
                except OSError:
                    skipped += 1
            except OSError:
                skipped += 1
        for folder, mtime in folders:  # date relevée avant suppression des fichiers
            try:
                if now - mtime >= min_age:
                    os.rmdir(folder)  # échoue s'il reste des fichiers : c'est voulu
            except OSError:
                pass
    return freed, skipped
