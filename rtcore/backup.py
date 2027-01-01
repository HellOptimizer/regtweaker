# -*- coding: utf-8 -*-
"""Sauvegarde des valeurs d'origine, capturées avant toute écriture.

Format v3 (JSON) : chaque entrée garde la clé, le nom, le type et la donnée exacts, ou l'absence de valeur.
Pour une valeur absente, la clé existante la plus proche (`ancestor`) est notée : la restauration supprime
alors aussi les clés vides que RegTweaker avait créées. Les sauvegardes v1 (reg.exe) et v2 sont converties.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
from datetime import datetime

import winreg

from . import APP_NAME, APP_VERSION
from .registry import (
    data_from_json,
    data_to_json,
    delete_value,
    describe_os_error,
    nearest_existing_ancestor,
    normalize_key,
    prune_empty_keys,
    read_value,
    type_code,
    write_value,
)

V1_NOT_FOUND_MARKERS = (
    "unable to find",
    "cannot find",
    "non trouve",
    "n'a pas trouv",
    "pas trouve la cle",
    "cle ou la valeur de registre",
    "introuvable",
    "impossible de trouver",
)


class BackupStore:
    VERSION = 3

    def __init__(self, path: str, username: str):
        self.path = path
        self.username = username
        self.lock = threading.RLock()
        self.data = None
        self.index = {}
        self.migrated_from = None
        self.recovered = False  # sauvegarde relue dans sa copie

    # ---------------------------------------------------------------- état
    @property
    def entries(self):
        return self.data["entries"] if self.data else []

    @staticmethod
    def ident_of(key, name):
        return (normalize_key(key).lower(), name.lower())

    def _reindex(self):
        self.index = {self.ident_of(e["key"], e["value_name"]): e for e in self.entries}

    def new(self):
        now = datetime.now().isoformat(timespec="seconds")
        self.data = {
            "version": self.VERSION,
            "app": f"{APP_NAME} {APP_VERSION}",
            "created_at": now,
            "updated_at": now,
            "username": self.username,
            "computer": os.getenv("COMPUTERNAME", ""),
            "entries": [],
        }
        self.index = {}

    def stats(self):
        total = len(self.entries)
        captured = sum(1 for e in self.entries if e.get("captured"))
        return {
            "total": total,
            "captured": captured,
            "blocked": total - captured,
            "created_at": (self.data or {}).get("created_at", ""),
        }

    # ---------------------------------------------------------------- fichier
    def load(self) -> bool:
        with self.lock:
            if not os.path.exists(self.path) and not os.path.exists(self.copy_path):
                return False
            try:
                payload = self._read(self.path)
            except (OSError, ValueError):
                payload = self._read(self.copy_path) if os.path.exists(self.copy_path) else None
                if payload is None:
                    raise
                self.recovered = True
            version = int(payload.get("version", 1))
            if version < self.VERSION:
                shutil.copy2(self.copy_path if self.recovered else self.path, self.path.replace(".json", f"_v{version}.json"))
                self.migrated_from = version
            if version < 2:
                self._migrate_v1(payload)
            for entry in payload["entries"]:
                entry.setdefault("group", "tweak")
                entry["key"] = normalize_key(entry["key"])
            payload["version"] = self.VERSION
            self.data = payload
            self._reindex()
            return True

    @staticmethod
    def _read(path):
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if not isinstance(payload, dict) or not isinstance(payload.get("entries"), list):
            raise ValueError("format de sauvegarde invalide")
        if not isinstance(payload.get("version", 1), int) or not all(
                isinstance(e, dict) and isinstance(e.get("key"), str) and isinstance(e.get("value_name"), str) for e in payload["entries"]):
            raise ValueError("contenu de sauvegarde invalide")
        return payload

    @staticmethod
    def _migrate_v1(payload):
        """Convertit les données texte de reg.exe (v1) en valeurs typées."""
        for entry in payload["entries"]:
            error = entry.get("error", "")
            if error and any(m in error.lower() for m in V1_NOT_FOUND_MARKERS):
                entry.update(captured=True, exists=False)
                entry.pop("error", None)
            if not entry.get("exists"):
                entry.pop("type", None)
                entry.pop("data", None)
                continue
            reg_type, raw = entry.get("type", "REG_SZ"), str(entry.get("data", ""))
            try:
                if reg_type in ("REG_DWORD", "REG_QWORD"):
                    entry["data"] = int(raw, 0)
                elif reg_type == "REG_MULTI_SZ":
                    entry["data"] = [part for part in raw.split("\\0") if part]
                elif reg_type in ("REG_SZ", "REG_EXPAND_SZ"):
                    entry["data"] = raw
                else:
                    bytes.fromhex(raw)
                    entry["data"] = raw.lower()
            except ValueError:
                entry.update(captured=False, error=f"donnée v1 illisible : {raw!r}")

    def save(self):
        with self.lock:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            self.data["updated_at"] = datetime.now().isoformat(timespec="seconds")
            temp = f"{self.path}.tmp"
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(self.data, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())  # écrite sur le disque avant toute modification de Windows
            if os.path.exists(self.path) and not self.recovered:  # jamais une copie du fichier abîmé
                shutil.copy2(self.path, self.copy_path)
            self.recovered = False
            os.replace(temp, self.path)

    @property
    def copy_path(self):
        """Copie de la sauvegarde précédente, reprise si le fichier principal est abîmé (coupure de courant)."""
        return self.path + ".copie"

    def archive(self):
        if not os.path.exists(self.path):
            return None
        target = self.path.replace(".json", f"_{datetime.now():%Y%m%d-%H%M%S}.json")
        shutil.copy2(self.path, target)
        return target

    # ---------------------------------------------------------------- capture
    @staticmethod
    def capture(key, name) -> dict:
        try:
            current = read_value(key, name)
        except OSError as error:
            return {"captured": False, "exists": False, "error": describe_os_error(error)}
        snapshot = {"captured": True, "exists": current["exists"]}
        if current["exists"]:
            snapshot["type"] = current["type"]
            snapshot["data"] = data_to_json(current["type"], current["data"])
        else:
            snapshot["ancestor"] = nearest_existing_ancestor(key)
        return snapshot

    def ensure(self, changes, sources=None, group="tweak"):
        """Capture les valeurs d'origine manquantes. Retourne (nouvelles captures, idents non capturés)."""
        with self.lock:
            if self.data is None:
                self.new()
            added, failed = 0, set()
            for change in changes:
                ident = change.ident
                entry = self.index.get(ident)
                if entry and entry.get("captured"):
                    continue
                snapshot = self.capture(change.key, change.name)
                if entry is None:
                    entry = {
                        "key": normalize_key(change.key),
                        "value_name": change.name,
                        "group": group,
                        "source": (sources or {}).get(ident, ""),
                    }
                    self.data["entries"].append(entry)
                    self.index[ident] = entry
                for stale in ("type", "data", "error", "ancestor"):
                    entry.pop(stale, None)
                entry.update(snapshot)
                if snapshot["captured"]:
                    added += 1
                else:
                    failed.add(ident)
            return added, failed

    def entry_for(self, change):
        return self.index.get(change.ident)

    def entries_for(self, changes):
        wanted = {c.ident for c in changes}
        return [e for e in self.entries if self.ident_of(e["key"], e["value_name"]) in wanted]

    def legacy_entries(self, catalog_idents):
        """Valeurs écrites par d'anciens réglages qui ne figurent plus au catalogue."""
        return [
            e
            for e in self.entries
            if e.get("group", "tweak") == "tweak" and self.ident_of(e["key"], e["value_name"]) not in catalog_idents
        ]

    # ---------------------------------------------------------------- restauration
    @staticmethod
    def original_value(entry):
        if not entry or not entry.get("captured") or not entry.get("exists"):
            return None
        return data_from_json(entry["type"], entry.get("data"))

    @staticmethod
    def restore_entry(entry):
        if not entry.get("captured"):
            return None, "non sauvegardée"
        try:
            if entry.get("exists"):
                write_value(
                    entry["key"], entry["value_name"], entry["type"], data_from_json(entry["type"], entry.get("data"))
                )
            else:
                delete_value(entry["key"], entry["value_name"])
                if entry.get("ancestor"):
                    prune_empty_keys(entry["key"], entry["ancestor"])
            return True, ""
        except (OSError, ValueError, TypeError) as error:
            return False, describe_os_error(error)

    # ---------------------------------------------------------------- export .reg
    def export_reg(self, path, entries=None):
        """Fichier .reg rejouable dans l'Éditeur du Registre, indépendant de l'application."""
        entries = [e for e in (entries if entries is not None else self.entries) if e.get("captured")]
        lines = [
            "Windows Registry Editor Version 5.00",
            "",
            f"; {APP_NAME} {APP_VERSION} - valeurs d'origine sauvegardées le "
            f"{(self.data or {}).get('created_at', '?')} ({self.username})",
            "",
        ]
        grouped = {}
        for entry in entries:
            grouped.setdefault(entry["key"], []).append(entry)
        for key, items in grouped.items():
            lines.append(f"[{key}]")
            for entry in items:
                name = "@" if entry["value_name"] == "" else f'"{_reg_escape(entry["value_name"])}"'
                lines.append(f"{name}={_reg_data(entry)}")
            lines.append("")
        with open(path, "w", encoding="utf-16", newline="\r\n") as handle:
            handle.write("\n".join(lines) + "\n")
        return len(entries)


def _reg_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _reg_hex(code: int, data: bytes) -> str:
    prefix = "hex" if code == 3 else f"hex({code:x})"
    return f"{prefix}:" + ",".join(f"{b:02x}" for b in data)


def _reg_data(entry) -> str:
    if not entry.get("exists"):
        return "-"
    code = type_code(entry["type"])
    data = data_from_json(entry["type"], entry.get("data"))
    if code == winreg.REG_DWORD:
        return f"dword:{int(data) & 0xFFFFFFFF:08x}"
    if code == winreg.REG_SZ and "\n" not in str(data):
        return f'"{_reg_escape(str(data))}"'
    if code in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
        return _reg_hex(code, (str(data) + "\0").encode("utf-16-le"))
    if code == winreg.REG_MULTI_SZ:
        return _reg_hex(code, ("\0".join(data) + "\0\0").encode("utf-16-le"))
    if code == winreg.REG_QWORD:
        return _reg_hex(code, int(data).to_bytes(8, "little"))
    return _reg_hex(code, bytes(data))
