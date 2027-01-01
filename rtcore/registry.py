# -*- coding: utf-8 -*-
"""Accès natif au registre Windows (winreg), vue 64 bits forcée : pas de redirection WOW6432Node."""
from __future__ import annotations

import winreg

HIVES = {
    "HKEY_LOCAL_MACHINE": winreg.HKEY_LOCAL_MACHINE,
    "HKEY_CURRENT_USER": winreg.HKEY_CURRENT_USER,
    "HKEY_USERS": winreg.HKEY_USERS,
    "HKEY_CLASSES_ROOT": winreg.HKEY_CLASSES_ROOT,
}
TYPE_BY_NAME = {
    "REG_NONE": winreg.REG_NONE,
    "REG_SZ": winreg.REG_SZ,
    "REG_EXPAND_SZ": winreg.REG_EXPAND_SZ,
    "REG_BINARY": winreg.REG_BINARY,
    "REG_DWORD": winreg.REG_DWORD,
    "REG_MULTI_SZ": winreg.REG_MULTI_SZ,
    "REG_QWORD": winreg.REG_QWORD,
}
NAME_BY_TYPE = {code: name for name, code in TYPE_BY_NAME.items()}
HIVE_ALIASES = {
    "HKLM": "HKEY_LOCAL_MACHINE",
    "HKCU": "HKEY_CURRENT_USER",
    "HKU": "HKEY_USERS",
    "HKCR": "HKEY_CLASSES_ROOT",
}
SHORT_HIVES = {
    "HKEY_LOCAL_MACHINE": "HKLM",
    "HKEY_CURRENT_USER": "HKCU",
    "HKEY_USERS": "HKU",
    "HKEY_CLASSES_ROOT": "HKCR",
}
WOW64 = winreg.KEY_WOW64_64KEY
SEP = "\\"

# Quand RegTweaker est élevé avec un autre compte que celui de la session (compte standard, mot de passe d'un
# administrateur), HKEY_CURRENT_USER désigne la ruche de l'administrateur. Les réglages de l'utilisateur sont alors lus
# et écrits dans HKEY_USERS\\<son identifiant de sécurité>.
_user_sid = None


# Essais : toutes les clés, quelle que soit la ruche, sont lues et écrites sous une clé de test de l'utilisateur.
_sandbox = None


def use_sandbox(key: str | None) -> None:
    global _sandbox
    _sandbox = key


def use_user(sid: str | None) -> None:
    """Dirige HKEY_CURRENT_USER vers la ruche de ce compte (None : comportement normal)."""
    global _user_sid
    _user_sid = sid or None


def redirected_user() -> str | None:
    return _user_sid


# ---------------------------------------------------------------- chemins
def normalize_key(path: str) -> str:
    hive, _, sub = path.strip().strip(SEP).partition(SEP)
    hive = HIVE_ALIASES.get(hive.upper(), hive.upper())
    return hive + SEP + sub if sub else hive


def short_key(path: str) -> str:
    hive, _, sub = normalize_key(path).partition(SEP)
    return SHORT_HIVES.get(hive, hive) + SEP + sub


def parent_key(path: str) -> str | None:
    path = normalize_key(path)
    if SEP not in path:
        return None
    return path.rsplit(SEP, 1)[0]


def split_key(path: str):
    hive_name, _, sub = normalize_key(path).partition(SEP)
    if hive_name not in HIVES:
        raise ValueError(f"Ruche inconnue : {hive_name}")
    if _sandbox:
        return winreg.HKEY_CURRENT_USER, SEP.join(x for x in (_sandbox, hive_name, sub) if x)
    if _user_sid and hive_name == "HKEY_CURRENT_USER":
        return winreg.HKEY_USERS, _user_sid + SEP + sub if sub else _user_sid
    return HIVES[hive_name], sub


# ---------------------------------------------------------------- types et sérialisation JSON
def type_code(type_name) -> int:
    if isinstance(type_name, int):
        return type_name
    if type_name in TYPE_BY_NAME:
        return TYPE_BY_NAME[type_name]
    if str(type_name).isdigit():
        return int(type_name)
    raise ValueError(f"Type de registre inconnu : {type_name}")


def type_name_of(code: int) -> str:
    return NAME_BY_TYPE.get(code, str(code))


def is_bytes_type(type_name) -> bool:
    return type_code(type_name) not in (
        winreg.REG_SZ,
        winreg.REG_EXPAND_SZ,
        winreg.REG_DWORD,
        winreg.REG_QWORD,
        winreg.REG_MULTI_SZ,
    )


def data_to_json(type_name, data):
    if isinstance(data, (bytes, bytearray)):
        return bytes(data).hex()
    if data is None and is_bytes_type(type_name):
        return ""
    return data


def data_from_json(type_name, data):
    if is_bytes_type(type_name):
        return bytes.fromhex(data or "")
    return data


def values_equal(type_name, current, target) -> bool:
    code = type_code(type_name)
    if code in (winreg.REG_DWORD, winreg.REG_QWORD):
        try:
            return int(current) == int(target)
        except (TypeError, ValueError):
            return False
    if code in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
        return str(current).strip() == str(target).strip()
    if isinstance(current, (bytes, bytearray)) and isinstance(target, (bytes, bytearray)):
        return bytes(current) == bytes(target)
    return current == target


def describe_os_error(error: Exception) -> str:
    if isinstance(error, PermissionError) or getattr(error, "winerror", None) == 5:
        return "accès refusé par Windows (droits administrateur ou protection du système)"
    return str(error)


# ---------------------------------------------------------------- lecture / écriture
def read_value(path: str, name: str) -> dict:
    """{"exists": bool, "type": str, "data": ...}. Lève OSError si l'accès est refusé."""
    hive, sub = split_key(path)
    try:
        with winreg.OpenKey(hive, sub, 0, winreg.KEY_QUERY_VALUE | WOW64) as key:
            data, code = winreg.QueryValueEx(key, name)
    except FileNotFoundError:
        return {"exists": False}
    return {"exists": True, "type": type_name_of(code), "data": data}


def read_data(path: str, name: str, default=None):
    """Donnée brute, ou `default` si absente ou illisible."""
    try:
        value = read_value(path, name)
    except OSError:
        return default
    return value["data"] if value["exists"] else default


def write_value(path: str, name: str, type_name, data) -> None:
    hive, sub = split_key(path)
    with winreg.CreateKeyEx(hive, sub, 0, winreg.KEY_SET_VALUE | WOW64) as key:
        winreg.SetValueEx(key, name, 0, type_code(type_name), data)


def delete_value(path: str, name: str) -> None:
    hive, sub = split_key(path)
    try:
        with winreg.OpenKey(hive, sub, 0, winreg.KEY_SET_VALUE | WOW64) as key:
            winreg.DeleteValue(key, name)
    except FileNotFoundError:
        pass


# ---------------------------------------------------------------- clés
def key_exists(path: str) -> bool:
    hive, sub = split_key(path)
    if not sub:
        return True
    try:
        with winreg.OpenKey(hive, sub, 0, winreg.KEY_READ | WOW64):
            return True
    except FileNotFoundError:
        return False
    except OSError:  # accès refusé : la clé existe
        return True


def nearest_existing_ancestor(path: str) -> str:
    """Première clé existante en remontant depuis `path` (incluse)."""
    current = normalize_key(path)
    while current and not key_exists(current):
        current = parent_key(current)
    return current or normalize_key(path).split(SEP, 1)[0]


def _is_empty(hive, sub) -> bool:
    with winreg.OpenKey(hive, sub, 0, winreg.KEY_READ | WOW64) as key:
        subkeys, values, _ = winreg.QueryInfoKey(key)
    return subkeys == 0 and values == 0


def prune_empty_keys(path: str, stop_at: str) -> None:
    """Supprime les clés devenues vides que RegTweaker avait créées, de `path` jusqu'à `stop_at` (exclu)."""
    current = normalize_key(path)
    stop = normalize_key(stop_at).lower()
    while current and current.lower() != stop and current.lower().startswith(stop + SEP):
        hive, sub = split_key(current)
        try:
            if not _is_empty(hive, sub):
                break
            winreg.DeleteKeyEx(hive, sub, WOW64, 0)
        except FileNotFoundError:
            pass
        except OSError:
            break
        current = parent_key(current)


def delete_tree(path: str) -> None:
    """Supprime une clé et toutes ses sous-clés (utilisé pour un seul réglage, sur une clé qu'il crée)."""
    path = normalize_key(path)
    hive, sub = split_key(path)
    if not sub:
        raise ValueError("Refus de supprimer une ruche entière")
    children = []
    try:
        with winreg.OpenKey(hive, sub, 0, winreg.KEY_READ | WOW64) as key:
            index = 0
            while True:
                try:
                    children.append(winreg.EnumKey(key, index))
                except OSError:
                    break
                index += 1
    except FileNotFoundError:
        return
    for child in children:
        delete_tree(path + SEP + child)
    try:
        winreg.DeleteKeyEx(hive, sub, WOW64, 0)
    except FileNotFoundError:
        pass


def enum_values(path: str):
    """[(nom, donnée, type)] d'une clé, liste vide si absente."""
    hive, sub = split_key(path)
    out = []
    try:
        with winreg.OpenKey(hive, sub, 0, winreg.KEY_READ | WOW64) as key:
            index = 0
            while True:
                try:
                    name, data, code = winreg.EnumValue(key, index)
                except OSError:
                    break
                out.append((name, data, code))
                index += 1
    except OSError:
        pass
    return out
