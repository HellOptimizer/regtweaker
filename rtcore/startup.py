# -*- coding: utf-8 -*-
"""Ce qui se lance à l'ouverture de session : applications classiques, applications du Microsoft Store et tâches planifiées.

Même mécanisme que le Gestionnaire des tâches (onglet Démarrage) et Paramètres › Applications › Démarrage : la clé
StartupApproved pour les applications classiques, la valeur State de la tâche de démarrage pour celles du Store. Les
tâches planifiées, que ces deux écrans ne montrent pas, passent par la commande schtasks. Rien n'est supprimé : tout
peut être réactivé à tout moment, ici ou depuis Windows.
"""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import time
import winreg
from xml.etree import ElementTree

from . import externe
from .ecriture import Op
from .registry import WOW64, enum_values, read_data, read_value, split_key

APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved"
HKCU, HKLM = "HKEY_CURRENT_USER", "HKEY_LOCAL_MACHINE"


PACKAGES = HKCU + r"\Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel"
STORE_ON, STORE_OFF = 2, 1  # états de Microsoft : 0 et 1 désactivée, 2 activée, 3 et 4 imposée par une stratégie
TASKS_ROOT = os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32", "Tasks")
TASK_NS = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"


# Dossiers de l'utilisateur de la session, quand RegTweaker tourne sous un autre compte
_profile = ""


def use_profile(path: str) -> None:
    global _profile
    _profile = path or ""


def user_folder(name: str) -> str:
    """APPDATA, LOCALAPPDATA ou TEMP de l'utilisateur à l'écran."""
    if _profile:
        return os.path.join(_profile, {"APPDATA": r"AppData\Roaming", "LOCALAPPDATA": r"AppData\Local",
                                       "TEMP": r"AppData\Local\Temp"}[name])
    return os.environ.get(name) or ""


def _sources():
    appdata = user_folder("APPDATA")
    programdata = os.environ.get("ProgramData", r"C:\ProgramData")
    return [
        ("user", "run", HKCU + r"\Software\Microsoft\Windows\CurrentVersion\Run", "Run"),
        ("machine", "run", HKLM + r"\SOFTWARE\Microsoft\Windows\CurrentVersion\Run", "Run"),
        ("machine", "run", HKLM + r"\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run", "Run32"),
        ("user", "folder", os.path.join(appdata, r"Microsoft\Windows\Start Menu\Programs\Startup"), "StartupFolder"),
        (
            "machine",
            "folder",
            os.path.join(programdata, r"Microsoft\Windows\Start Menu\Programs\StartUp"),
            "StartupFolder",
        ),
    ]


def _approved_key(scope, subkey):
    return (HKCU if scope == "user" else HKLM) + "\\" + APPROVED + "\\" + subkey


def is_enabled(approved_key, name) -> bool:
    try:
        value = read_value(approved_key, name)
    except OSError:
        return True
    if not value["exists"] or not isinstance(value["data"], (bytes, bytearray)) or not value["data"]:
        return True
    return value["data"][0] % 2 == 0  # 02 = activée, 03 = désactivée (Gestionnaire des tâches)


def toggle(item, enabled: bool) -> tuple[list, list]:
    """(écritures du registre, changements par commande) qui activent ou désactivent cet élément."""
    if item["kind"] == "task":
        return [], [("task:" + item["name"], "on" if enabled else "off")]
    if item["kind"] == "store":
        return [Op(item["approved_key"], "State", True, "REG_DWORD", STORE_ON if enabled else STORE_OFF)], []
    if enabled:
        data = bytes([2]) + bytes(11)
    else:
        filetime = int((time.time() + 11644473600) * 10_000_000)
        data = bytes([3, 0, 0, 0]) + filetime.to_bytes(8, "little")
    return [Op(item["approved_key"], item["approved_name"], True, "REG_BINARY", data)], []


def item_enabled(item) -> bool:
    """État relu dans Windows."""
    if item["kind"] == "task":
        return externe.read("task:" + item["name"]) == "on"
    if item["kind"] == "store":
        return read_data(item["approved_key"], "State", 0) in (STORE_ON, 4)
    return is_enabled(item["approved_key"], item["approved_name"])


def _exe_from_command(command: str) -> str:
    cmd = os.path.expandvars(command or "").strip()
    if not cmd:
        return ""
    if cmd.startswith('"'):
        path = cmd[1:].split('"', 1)[0]
    else:
        match = re.match(r"^(.*?\.(?:exe|com|bat|cmd))(?:\s|$)", cmd, re.I)
        path = match.group(1) if match else cmd.split()[0]
    if path and not os.path.isabs(path):
        path = shutil.which(path) or os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", path)
    return path


def _version_info(path: str) -> dict:
    """Description et éditeur d'un exécutable (ressource VERSIONINFO)."""
    try:
        version = externe.dll("version")
        size = version.GetFileVersionInfoSizeW(path, None)
        if not size:
            return {}
        buffer = ctypes.create_string_buffer(size)
        if not version.GetFileVersionInfoW(path, 0, size, buffer):
            return {}
        pointer, length = ctypes.c_void_p(), ctypes.c_uint()
        languages = []
        if version.VerQueryValueW(buffer, "\\VarFileInfo\\Translation", ctypes.byref(pointer), ctypes.byref(length)):
            words = (ctypes.c_ushort * (length.value // 2)).from_address(pointer.value)
            languages = [(words[i], words[i + 1]) for i in range(0, len(words) - 1, 2)]
        languages += [(0x040C, 0x04B0), (0x0409, 0x04B0), (0x0409, 0x04E4)]
        info = {}
        for field, label in (("FileDescription", "description"), ("CompanyName", "company")):
            for lang, codepage in languages:
                query = f"\\StringFileInfo\\{lang:04x}{codepage:04x}\\{field}"
                if version.VerQueryValueW(buffer, query, ctypes.byref(pointer), ctypes.byref(length)) and length.value:
                    value = ctypes.wstring_at(pointer.value, length.value).rstrip("\0").strip()
                    if value:
                        info[label] = value
                        break
        return info
    except Exception:
        return {}


def _clean_name(name: str) -> str:
    base = os.path.splitext(name)[0] if name.lower().endswith((".lnk", ".url", ".exe", ".bat", ".cmd")) else name
    return base.replace("_", " ").strip() or name


# ---------------------------------------------------------------- applications du Microsoft Store
def _subkeys(path: str) -> list:
    try:
        hive, sub = split_key(path)
        with winreg.OpenKey(hive, sub, 0, winreg.KEY_READ | WOW64) as key:
            return [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
    except OSError:
        return []


def _resolve(text: str, full_name: str, package: str) -> str:
    """Nom affiché d'une application du Store : souvent un renvoi vers ses fichiers de langue."""
    if text.startswith("ms-resource:"):
        rest = text[len("ms-resource:"):]
        path = rest if rest.startswith("//") else f"//{package}/{'' if '/' in rest else 'Resources/'}{rest.lstrip('/')}"
        text = f"@{{{full_name}?ms-resource:{path}}}"
    if not text.startswith("@"):
        return text.strip()
    buffer = ctypes.create_unicode_buffer(512)
    try:
        if ctypes.windll.shlwapi.SHLoadIndirectString(text, buffer, len(buffer), None) == 0:
            return buffer.value.strip()
    except (OSError, AttributeError):
        pass
    return ""


def _plain_package(name: str) -> str:
    """« 5319275A.WhatsAppDesktop » : « WhatsApp Desktop »."""
    tail = name.split(".", 1)[1] if "." in name else name
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", tail.replace(".", " ")).strip()


def _store_items() -> list:
    installed = {}
    for full in _subkeys(PACKAGES + r"\Repository\Packages"):
        parts = full.split("_")
        if len(parts) >= 5:
            installed[f"{parts[0]}_{parts[-1]}".lower()] = full
    items = []
    for family in _subkeys(PACKAGES + r"\SystemAppData"):
        full = installed.get(family.lower())
        if not full:  # application désinstallée, dont Windows garde le réglage
            continue
        package = family.rsplit("_", 1)[0]
        for task in _subkeys(f"{PACKAGES}\\SystemAppData\\{family}"):
            key = f"{PACKAGES}\\SystemAppData\\{family}\\{task}"
            state = read_data(key, "State", None)
            if state not in (0, 1, 2, 3, 4):  # autre chose qu'une tâche de démarrage
                continue
            base = f"{PACKAGES}\\Repository\\Packages\\{full}"
            display = _resolve(str(read_data(base, "DisplayName", "") or ""), full, package) or _plain_package(package)
            items.append({
                "id": f"store|{family}|{task}", "kind": "store", "name": task, "display": display, "publisher": "Microsoft Store",
                "command": family, "scope": "user", "admin": False, "approved_key": key, "approved_name": "State",
                "enabled": state in (STORE_ON, 4), "locked": state in (3, 4), "missing": False,
            })
    return items


# ---------------------------------------------------------------- tâches planifiées à l'ouverture de session
def parse_task(data: bytes) -> dict | None:
    """Tâche lancée à l'ouverture de session et qui ouvre un programme : {"command", "enabled", "author"}, sinon None."""
    try:
        root = ElementTree.fromstring(data)
    except (ElementTree.ParseError, ValueError, LookupError):
        return None
    triggers = [t for t in root.iter(TASK_NS + "LogonTrigger")
                if (t.findtext(TASK_NS + "Enabled") or "true").strip().lower() != "false"]
    command = root.findtext(f".//{TASK_NS}Exec/{TASK_NS}Command")
    if not triggers or not command:
        return None
    settings = root.find(TASK_NS + "Settings")
    state = (settings.findtext(TASK_NS + "Enabled") if settings is not None else None) or "true"
    return {"command": command.strip().strip('"'), "enabled": state.strip().lower() != "false",
            "author": (root.findtext(f".//{TASK_NS}RegistrationInfo/{TASK_NS}Author") or "").strip()}


def _task_items() -> list:
    """Les tâches de Windows (dossier Microsoft) ne sont jamais proposées. Droits administrateur nécessaires."""
    items, stack = [], [TASKS_ROOT]
    while stack:
        folder = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            name = entry.path[len(TASKS_ROOT):]
            if entry.is_dir(follow_symlinks=False):
                if name.lower() != "\\microsoft":
                    stack.append(entry.path)
                continue
            try:
                with open(entry.path, "rb") as handle:
                    task = parse_task(handle.read(1 << 20))
            except OSError:
                continue
            if task is None:
                continue
            exe = os.path.expandvars(task["command"])
            info = _version_info(exe) if exe.lower().endswith(".exe") and os.path.isfile(exe) else {}
            items.append({
                "id": "task|" + name, "kind": "task", "name": name, "display": info.get("description") or entry.name,
                "publisher": info.get("company", ""), "command": task["command"], "scope": "machine", "admin": True,
                "approved_key": "", "approved_name": "", "enabled": task["enabled"], "locked": False,
                "missing": os.path.isabs(exe) and not os.path.isfile(exe),
            })
    return items


def list_items(admin=True):
    items = _classic_items() + _store_items()
    names = [i["display"] for i in items if i["kind"] == "store"]
    for item in items:  # une application du Store peut lancer deux tâches : leur nom les distingue
        if item["kind"] == "store" and names.count(item["display"]) > 1:
            item["publisher"] = f"Microsoft Store, {item['name']}"
    if admin:
        items += _task_items()
    items.sort(key=lambda i: i["display"].lower())
    return items


def _classic_items():
    items = []
    for scope, kind, location, subkey in _sources():
        approved_key = _approved_key(scope, subkey)
        if kind == "run":
            entries = [(name, str(data)) for name, data, code in enum_values(location) if name and code in (1, 2)]
        else:
            try:
                entries = [
                    (f, os.path.join(location, f))
                    for f in os.listdir(location)
                    if f.lower() != "desktop.ini" and os.path.isfile(os.path.join(location, f))
                ]
            except OSError:
                entries = []
        for name, command in entries:
            exe = _exe_from_command(command) if kind == "run" else ""
            info = _version_info(exe) if exe.lower().endswith(".exe") and os.path.isfile(exe) else {}
            display = info.get("description") or _clean_name(name)
            if len(display) > 60 or display.lower() in ("", "application"):
                display = _clean_name(name)
            items.append(
                {
                    "id": f"{subkey}|{scope}|{name}",
                    "kind": "classic",
                    "name": name,
                    "display": display,
                    "publisher": info.get("company", ""),
                    "command": command,
                    "scope": scope,
                    "admin": scope == "machine",
                    "approved_key": approved_key,
                    "approved_name": name,
                    "enabled": is_enabled(approved_key, name),
                    "locked": False,
                    "missing": bool(exe) and os.path.isabs(exe) and not os.path.isfile(exe),
                }
            )
    return items
