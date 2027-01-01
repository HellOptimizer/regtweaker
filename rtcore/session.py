# -*- coding: utf-8 -*-
"""La session Windows : qui est devant l'écran, depuis quand, et une seule fenêtre de RegTweaker à la fois."""
from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes
from datetime import datetime, timedelta, timezone

import winreg

from .externe import dll

PROFILES = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList"
WTS_USERNAME, WTS_DOMAIN, WTS_INFO = 5, 7, 24
CURRENT_SESSION = 0xFFFFFFFF


def _wts(info_class: int) -> bytes:
    wts = dll("wtsapi32", use_last_error=True)
    wts.WTSQuerySessionInformationW.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p),
                                                ctypes.POINTER(wintypes.DWORD)]
    wts.WTSFreeMemory.argtypes = [ctypes.c_void_p]
    buffer, size = ctypes.c_void_p(), wintypes.DWORD()
    if not wts.WTSQuerySessionInformationW(None, CURRENT_SESSION, info_class, ctypes.byref(buffer), ctypes.byref(size)):
        return b""
    try:
        return ctypes.string_at(buffer, size.value)
    finally:
        wts.WTSFreeMemory(buffer)


def _text(data: bytes) -> str:
    return data.decode("utf-16-le", "replace").split("\0", 1)[0]


def _sid_text(sid) -> str:
    adv, k32 = ctypes.WinDLL("advapi32"), ctypes.WinDLL("kernel32")
    adv.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    k32.LocalFree.argtypes = [ctypes.c_void_p]
    out = ctypes.c_void_p()
    if not adv.ConvertSidToStringSidW(sid, ctypes.byref(out)):
        return ""
    try:
        return ctypes.wstring_at(out)
    finally:
        k32.LocalFree(out)


def _sid_of(account: str) -> str:
    adv = ctypes.WinDLL("advapi32")
    sid, size = ctypes.create_string_buffer(256), wintypes.DWORD(256)
    domain, length, use = ctypes.create_unicode_buffer(256), wintypes.DWORD(256), wintypes.DWORD()
    adv.LookupAccountNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD),
                                       wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD)]
    ok = adv.LookupAccountNameW(None, account, sid, ctypes.byref(size), domain, ctypes.byref(length), ctypes.byref(use))
    return _sid_text(sid) if ok else ""


def process_sid() -> str:
    """Identifiant de sécurité du compte qui fait tourner RegTweaker."""
    adv, k32 = ctypes.WinDLL("advapi32"), ctypes.WinDLL("kernel32")
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    adv.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                        ctypes.POINTER(wintypes.DWORD)]
    token = wintypes.HANDLE()
    if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
        return ""
    try:
        size = wintypes.DWORD()
        adv.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))  # TokenUser
        buffer = ctypes.create_string_buffer(size.value or 256)
        if not adv.GetTokenInformation(token, 1, buffer, len(buffer), ctypes.byref(size)):
            return ""
        return _sid_text(ctypes.c_void_p.from_buffer(buffer).value)
    finally:
        k32.CloseHandle(token)


def _profile_dir(sid: str) -> str:
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, PROFILES + "\\" + sid, 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_WOW64_64KEY) as key:
            return os.path.expandvars(str(winreg.QueryValueEx(key, "ProfileImagePath")[0]))
    except OSError:
        return ""


def _hive_loaded(sid: str) -> bool:
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_USERS, sid + r"\Software", 0, winreg.KEY_READ))
        return True
    except OSError:
        return False


def other_user() -> dict | None:
    """Le compte ouvert à l'écran quand ce n'est pas celui qui fait tourner RegTweaker (élévation avec le mot de passe
    d'un administrateur) : {"sid", "name", "profile"}. None dans le cas habituel, ou si le doute est permis."""
    try:
        name, domain = _text(_wts(WTS_USERNAME)), _text(_wts(WTS_DOMAIN))
        mine = process_sid()
        if not name or not mine:
            return None
        sid = _sid_of(f"{domain}\\{name}" if domain else name)
        if not sid or sid == mine or not _hive_loaded(sid):
            return None
        return {"sid": sid, "name": name, "profile": _profile_dir(sid)}
    except (OSError, AttributeError, ValueError):
        return None


# ---------------------------------------------------------------- depuis quand
def boot_time() -> datetime:
    """Dernier vrai démarrage de Windows : avec le démarrage rapide, éteindre le PC ne remet pas ce compteur à zéro."""
    k32 = ctypes.WinDLL("kernel32")
    k32.GetTickCount64.restype = ctypes.c_ulonglong
    return datetime.now() - timedelta(milliseconds=k32.GetTickCount64())


class _WTSINFOW(ctypes.Structure):
    _fields_ = [("State", ctypes.c_int), ("SessionId", wintypes.DWORD), ("IncomingBytes", wintypes.DWORD),
                ("OutgoingBytes", wintypes.DWORD), ("IncomingFrames", wintypes.DWORD), ("OutgoingFrames", wintypes.DWORD),
                ("IncomingCompressedBytes", wintypes.DWORD), ("OutgoingCompressedBytes", wintypes.DWORD),
                ("WinStationName", wintypes.WCHAR * 32), ("Domain", wintypes.WCHAR * 17), ("UserName", wintypes.WCHAR * 21),
                ("ConnectTime", ctypes.c_longlong), ("DisconnectTime", ctypes.c_longlong), ("LastInputTime", ctypes.c_longlong),
                ("LogonTime", ctypes.c_longlong), ("CurrentTime", ctypes.c_longlong)]


def logon_time() -> datetime | None:
    """Ouverture de la session en cours, ou None si Windows ne la donne pas."""
    try:
        data = _wts(WTS_INFO)
        if len(data) < ctypes.sizeof(_WTSINFOW):
            return None
        value = _WTSINFOW.from_buffer_copy(data).LogonTime
        if value <= 0:
            return None
        utc = datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=value / 10)
        return utc.astimezone().replace(tzinfo=None)
    except (OSError, AttributeError, ValueError, OverflowError):
        return None


# ---------------------------------------------------------------- une seule fenêtre
_mutex = None


def first_instance(name: str, wait: float = 3.0) -> bool:
    """Réserve RegTweaker pour cette fenêtre. Deux fenêtres écriraient dans la même sauvegarde. On attend un peu : la
    relance en administrateur ferme l'ancienne fenêtre juste après avoir ouvert la nouvelle."""
    global _mutex
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    deadline = time.monotonic() + wait
    while True:
        ctypes.set_last_error(0)
        handle = k32.CreateMutexW(None, False, name)
        error = ctypes.get_last_error()
        if handle and error != 183:  # ERROR_ALREADY_EXISTS
            _mutex = handle
            return True
        if handle:
            k32.CloseHandle(handle)
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.2)


def show_window(title: str) -> bool:
    """Ramène au premier plan la fenêtre déjà ouverte."""
    u32 = ctypes.WinDLL("user32")
    u32.FindWindowW.restype = wintypes.HWND
    u32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u32.SetForegroundWindow.argtypes = [wintypes.HWND]
    hwnd = u32.FindWindowW(None, title)
    if not hwnd:
        return False
    u32.ShowWindow(hwnd, 9)  # SW_RESTORE
    return bool(u32.SetForegroundWindow(hwnd))
