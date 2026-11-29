# -*- coding: utf-8 -*-
"""Applications lancées à l'ouverture de session.

Même mécanisme que le Gestionnaire des tâches (onglet Démarrage) et Paramètres › Applications › Démarrage :
la clé StartupApproved. Rien n'est supprimé : une application désactivée peut être réactivée à tout moment,
ici ou depuis Windows.
"""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import time
from dataclasses import dataclass

from .registry import enum_values, normalize_key, read_value, write_value

APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved"
HKCU, HKLM = "HKEY_CURRENT_USER", "HKEY_LOCAL_MACHINE"


@dataclass(frozen=True)
class ApprovedRef:
    """Valeur StartupApproved d'une application (sauvegardée comme les réglages)."""

    key: str
    name: str
    type: str = "REG_BINARY"

    @property
    def ident(self):
        return (normalize_key(self.key).lower(), self.name.lower())


def _sources():
    appdata = os.environ.get("APPDATA", "")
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


def set_enabled(item, enabled: bool) -> None:
    if enabled:
        data = bytes([2]) + bytes(11)
    else:
        filetime = int((time.time() + 11644473600) * 10_000_000)
        data = bytes([3, 0, 0, 0]) + filetime.to_bytes(8, "little")
    write_value(item["approved_key"], item["approved_name"], "REG_BINARY", data)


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
        version = ctypes.windll.version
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


def list_items():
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
                    "name": name,
                    "display": display,
                    "publisher": info.get("company", ""),
                    "command": command,
                    "scope": scope,
                    "admin": scope == "machine",
                    "approved_key": approved_key,
                    "approved_name": name,
                    "enabled": is_enabled(approved_key, name),
                }
            )
    items.sort(key=lambda i: i["display"].lower())
    return items
