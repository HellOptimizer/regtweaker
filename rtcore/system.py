# -*- coding: utf-8 -*-
"""Fonctions système : droits, version de Windows, thème, point de restauration, session,
et application immédiate de certains réglages (SystemParametersInfo) sans reconnexion."""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
import winreg
from ctypes import wintypes
from datetime import datetime

from .externe import tool
from .registry import read_data

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ---------------------------------------------------------------- droits et relance
def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin(extra_args=()) -> bool:
    """Relance le programme avec élévation UAC. Retourne True si la relance a démarré."""
    args = [a for a in sys.argv[1:] if a not in extra_args] + list(extra_args)
    if getattr(sys, "frozen", False):
        executable, params = sys.executable, subprocess.list2cmdline(args)
    else:
        pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        executable = pythonw if os.path.exists(pythonw) else sys.executable
        params = subprocess.list2cmdline([os.path.abspath(sys.argv[0])] + args)
    try:
        return ctypes.windll.shell32.ShellExecuteW(None, "runas", executable, params, None, 1) > 32
    except Exception:
        return False


# ---------------------------------------------------------------- informations
def windows_build() -> int:
    try:
        return int(sys.getwindowsversion().build)
    except Exception:
        return 0


def windows_version() -> str:
    """« 26200.7462 » : le numéro après le point change à chaque mise à jour mensuelle."""
    build = windows_build()
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as key:
            return f"{build}.{int(winreg.QueryValueEx(key, 'UBR')[0])}"
    except (OSError, ValueError, TypeError):
        return str(build)


def windows_label(build: int) -> str:
    return "Windows 11" if build >= 22000 else "Windows 10"


def total_ram_kb() -> int:
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return 0
    return status.ullTotalPhys // 1024


def light_theme() -> bool:
    """Thème des applications choisi dans Windows (Paramètres › Personnalisation › Couleurs)."""
    value = read_data(
        r"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "AppsUseLightTheme", 1
    )
    try:
        return bool(int(value))
    except (TypeError, ValueError):
        return True


def format_size(size) -> str:
    if size is None:
        return "?"
    size = float(size)
    for unit in ("octets", "Ko", "Mo", "Go", "To"):
        if size < 1024 or unit == "To":
            if unit == "octets":
                return f"{int(size)} octets"
            return f"{size:.1f} {unit}".replace(".", ",")
        size /= 1024
    return "?"


# ---------------------------------------------------------------- point de restauration, session
def create_restore_point(description: str):
    script = (
        f"Checkpoint-Computer -Description '{description}' "
        "-RestorePointType MODIFY_SETTINGS -ErrorAction Stop -WarningAction Continue 3>&1"
    )
    result = subprocess.run(
        [tool("powershell"), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True,
        text=True,
        encoding="oem",
        errors="replace",
        timeout=600,
        creationflags=NO_WINDOW,
    )
    output = " ".join(f"{result.stdout} {result.stderr}".split())
    return result.returncode == 0, output


def logoff():
    subprocess.Popen([tool("shutdown"), "/l"], creationflags=NO_WINDOW)


def reboot(delay: int = 10):
    subprocess.Popen(
        [tool("shutdown"), "/r", "/t", str(delay), "/c", "RegTweaker : redémarrage pour finaliser les réglages."],
        creationflags=NO_WINDOW,
    )


# ---------------------------------------------------------------- application immédiate
SPIF_SENDCHANGE = 0x02
SPI_GETFILTERKEYS, SPI_SETFILTERKEYS = 0x0032, 0x0033
SPI_GETTOGGLEKEYS, SPI_SETTOGGLEKEYS = 0x0034, 0x0035
SPI_GETSTICKYKEYS, SPI_SETSTICKYKEYS = 0x003A, 0x003B
SPI_GETMOUSE, SPI_SETMOUSE = 0x0003, 0x0004
SPI_GETANIMATION, SPI_SETANIMATION = 0x0048, 0x0049
SPI_GETMOUSEHOVERTIME, SPI_SETMOUSEHOVERTIME = 0x0066, 0x0067
SPI_GETMENUSHOWDELAY, SPI_SETMENUSHOWDELAY = 0x006A, 0x006B


class STICKYKEYS(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwFlags", wintypes.DWORD)]


class TOGGLEKEYS(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwFlags", wintypes.DWORD)]


class FILTERKEYS(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("dwFlags", wintypes.DWORD),
        ("iWaitMSec", wintypes.DWORD),
        ("iDelayMSec", wintypes.DWORD),
        ("iRepeatMSec", wintypes.DWORD),
        ("iBounceMSec", wintypes.DWORD),
    ]


class ANIMATIONINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("iMinAnimate", ctypes.c_int)]


ACCESSIBILITY = {
    "sticky": (SPI_GETSTICKYKEYS, SPI_SETSTICKYKEYS, STICKYKEYS),
    "filter": (SPI_GETFILTERKEYS, SPI_SETFILTERKEYS, FILTERKEYS),
    "toggle": (SPI_GETTOGGLEKEYS, SPI_SETTOGGLEKEYS, TOGGLEKEYS),
}


def _spi(action, uiparam, pvparam, winini=SPIF_SENDCHANGE) -> bool:
    return bool(ctypes.windll.user32.SystemParametersInfoW(action, uiparam, pvparam, winini))


def get_uint(action) -> int:
    value = wintypes.UINT()
    _spi(action, 0, ctypes.byref(value), 0)
    return value.value


def set_menu_delay(ms) -> bool:
    return _spi(SPI_SETMENUSHOWDELAY, int(ms), None)


def set_hover_time(ms) -> bool:
    return _spi(SPI_SETMOUSEHOVERTIME, int(ms), None)


def get_mouse():
    values = (ctypes.c_int * 3)()
    _spi(SPI_GETMOUSE, 0, values, 0)
    return list(values)


def set_mouse(threshold1, threshold2, acceleration) -> bool:
    values = (ctypes.c_int * 3)(int(threshold1), int(threshold2), int(acceleration))
    return _spi(SPI_SETMOUSE, 0, values)


def get_accessibility_flags(kind) -> int:
    getter, _, struct = ACCESSIBILITY[kind]
    data = struct()
    data.cbSize = ctypes.sizeof(struct)
    _spi(getter, data.cbSize, ctypes.byref(data), 0)
    return int(data.dwFlags)


def set_accessibility_flags(kind, flags) -> bool:
    getter, setter, struct = ACCESSIBILITY[kind]
    data = struct()
    data.cbSize = ctypes.sizeof(struct)
    if not _spi(getter, data.cbSize, ctypes.byref(data), 0):
        return False
    data.dwFlags = int(flags)
    return _spi(setter, data.cbSize, ctypes.byref(data))


def get_min_animate() -> bool:
    info = ANIMATIONINFO(ctypes.sizeof(ANIMATIONINFO), 0)
    _spi(SPI_GETANIMATION, info.cbSize, ctypes.byref(info), 0)
    return bool(info.iMinAnimate)


def set_min_animate(enabled) -> bool:
    info = ANIMATIONINFO(ctypes.sizeof(ANIMATIONINFO), 1 if enabled else 0)
    return _spi(SPI_SETANIMATION, info.cbSize, ctypes.byref(info))


def broadcast_setting_change(area: str) -> None:
    result = ctypes.c_size_t()
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, area, 0x0002, 1000, ctypes.byref(result))


def refresh_explorer() -> None:
    """Demande à l'Explorateur de relire ses options d'affichage (extensions, fichiers cachés…)."""
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)  # SHCNE_ASSOCCHANGED
    broadcast_setting_change("ShellState")


# ---------------------------------------------------------------- redémarrer l'Explorateur
SHELL_HELPERS = ("startmenuexperiencehost.exe", "searchhost.exe", "searchapp.exe")


def _kernel():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(ctypes.c_ulonglong)] * 4
    return k32


def _shell_pid() -> int:
    """Le processus explorer.exe qui affiche le bureau et la barre des tâches."""
    u32 = ctypes.WinDLL("user32")
    u32.GetShellWindow.restype = wintypes.HWND
    u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    pid = wintypes.DWORD()
    hwnd = u32.GetShellWindow()
    if hwnd:
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def shell_started() -> datetime | None:
    """Heure de lancement de l'Explorateur en cours."""
    pid = _shell_pid()
    if not pid:
        return None
    k32 = _kernel()
    handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        created, other = ctypes.c_ulonglong(), [ctypes.c_ulonglong() for _ in range(3)]
        if not k32.GetProcessTimes(handle, ctypes.byref(created), *[ctypes.byref(x) for x in other]):
            return None
        return datetime.fromtimestamp(created.value / 10_000_000 - 11644473600)
    finally:
        k32.CloseHandle(handle)


def restart_explorer(processes, start, timeout=10.0) -> bool:
    """Ferme l'Explorateur, le menu Démarrer et la recherche, puis attend le retour du bureau. Windows le relance souvent
    de lui-même ; sinon `start` l'ouvre, et Windows lui rend alors les droits ordinaires de la session.
    `processes` : [(pid, parent, nom)] de la session."""
    k32 = _kernel()
    shell = _shell_pid()
    if not shell:
        return False
    targets = [pid for pid, _, name in processes if name in SHELL_HELPERS] + [shell]
    for pid in targets:
        handle = k32.OpenProcess(0x0001 | 0x00100000, False, pid)  # TERMINATE | SYNCHRONIZE
        if handle:
            try:
                k32.TerminateProcess(handle, 1)  # code 1 : pour Windows, un arrêt anormal, donc une relance automatique
                k32.WaitForSingleObject(handle, 3000)
            finally:
                k32.CloseHandle(handle)
    begin, helped = time.monotonic(), False
    while time.monotonic() - begin < timeout:
        time.sleep(0.25)
        now = _shell_pid()
        if now and now != shell:
            return True
        if not helped and not now and time.monotonic() - begin > 2:
            helped = True
            start()
    return False


def copy_text(text: str) -> bool:
    """Place du texte dans le presse-papiers de Windows (format Unicode). False si le presse-papiers est occupé."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    data = text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-16-le") + b"\0\0"
    for _ in range(10):  # une autre application peut tenir le presse-papiers quelques instants
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return False
    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
        if not handle:
            return False
        pointer = kernel32.GlobalLock(handle)
        ctypes.memmove(pointer, data, len(data))
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(13, handle):  # CF_UNICODETEXT ; en cas de succès, Windows garde la mémoire
            kernel32.GlobalFree(handle)
            return False
        return True
    finally:
        user32.CloseClipboard()
