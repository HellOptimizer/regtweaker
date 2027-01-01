# -*- coding: utf-8 -*-
"""Avant une partie : ferme les applications choisies, met en pause ce qui travaille en arrière-plan et donne la
priorité au jeu au premier plan ; à la fin, rétablit tout.

Garde-fous :
  * rien n'est fermé hors du catalogue APPS ou des fenêtres que l'utilisateur coche lui-même ;
  * le système, la sécurité, les anti-triche, les pilotes, RegTweaker, le jeu et le lanceur dont il dépend sont
    protégés, quoi qu'on coche ;
  * chaque changement est inscrit dans un journal sur le disque avant d'être fait : si RegTweaker est fermé ou si le
    PC s'éteint pendant la partie, le rétablissement est proposé au lancement suivant ;
  * la pause des mises à jour expire d'elle-même le lendemain, même sans rétablissement.
Les mesures (mémoire disponible, charge du processeur) sont lues dans Windows au moment même, jamais estimées."""
from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from . import bilan, externe
from .registry import data_from_json, data_to_json, delete_value, read_value, write_value
from .system import format_size

NOM = "Priorité au jeu"  # nom affiché de la fonction, repris tel quel par l'interface
SOUS_TITRE = "Ferme le reste, rétablit après"
NO_WINDOW = 0x08000000


# ======================================================================
# Catalogue : ce qui peut être fermé
# ======================================================================
@dataclass(frozen=True)
class App:
    id: str
    name: str
    group: str
    process: tuple  # noms des processus, en minuscules
    default: bool = False  # coché d'avance
    reopen: bool = True  # rouverte à la fin
    tray: bool = False  # vit dans la zone de notification : rouverte même sans fenêtre visible
    chromium: bool = False  # navigateur Chromium : rouvert avec ses onglets (--restore-last-session)
    quit: tuple = ()  # arguments de fermeture propre, passés à l'application elle-même
    reopen_args: str | None = None  # arguments de réouverture, à la place de ceux d'origine
    guard: bool = False  # application d'arrière-plan : refermée si elle se relance pendant la partie


GROUPS = [
    {"id": "navigateurs", "name": "Navigateurs",
     "text": "Fermés comme avec la croix de la fenêtre, puis rouverts à la fin. Chrome, Edge et Brave rouvrent leurs "
             "onglets ; un onglet perdu se retrouve avec Ctrl+Maj+T."},
    {"id": "lanceurs", "name": "Lanceurs de jeux",
     "text": "À fermer seulement si votre jeu n'en a pas besoin. Celui qui a lancé le jeu en cours n'est jamais fermé."},
    {"id": "discussion", "name": "Discussion et musique",
     "text": "Gardez Discord ouvert si vous parlez en vocal pendant la partie."},
    {"id": "capture", "name": "Capture et overlays",
     "text": "Gardez-les si vous enregistrez vos parties."},
    {"id": "synchro", "name": "Synchronisation",
     "text": "Fermées pendant la partie : la synchronisation reprend à leur réouverture."},
    {"id": "arriere", "name": "Arrière-plan",
     "text": "Elles tournent sans fenêtre. Windows relance les siennes quand vous les ouvrez."},
    {"id": "autres", "name": "Autres fenêtres ouvertes",
     "text": "Les applications ouvertes en ce moment. Rien n'est coché d'avance."},
]

APPS = [
    App("chrome", "Google Chrome", "navigateurs", ("chrome.exe",), default=True, chromium=True),
    App("msedge", "Microsoft Edge", "navigateurs", ("msedge.exe",), default=True, chromium=True),
    App("firefox", "Mozilla Firefox", "navigateurs", ("firefox.exe",), default=True),
    App("brave", "Brave", "navigateurs", ("brave.exe",), default=True, chromium=True),
    App("opera", "Opera", "navigateurs", ("opera.exe",), default=True, chromium=True),
    App("vivaldi", "Vivaldi", "navigateurs", ("vivaldi.exe",), default=True, chromium=True),
    App("steam", "Steam", "lanceurs", ("steam.exe", "steamwebhelper.exe"), tray=True, quit=("-shutdown",)),
    App("epic", "Epic Games Launcher", "lanceurs", ("epicgameslauncher.exe", "epicwebhelper.exe"), tray=True),
    App("ea", "EA app", "lanceurs", ("eadesktop.exe",), tray=True),
    App("ubisoft", "Ubisoft Connect", "lanceurs", ("upc.exe", "uplaywebcore.exe", "ubisoftconnect.exe"), tray=True),
    App("gog", "GOG GALAXY", "lanceurs", ("galaxyclient.exe", "galaxyclient helper.exe"), tray=True),
    App("battlenet", "Battle.net", "lanceurs", ("battle.net.exe",), tray=True),
    App("riot", "Riot Client", "lanceurs",
        ("riotclientservices.exe", "riotclientux.exe", "riotclientuxrender.exe", "riot client.exe"), tray=True),
    App("xbox", "Xbox", "lanceurs", ("xboxpcapp.exe",), tray=True),
    App("discord", "Discord", "discussion", ("discord.exe", "discordptb.exe", "discordcanary.exe"), tray=True),
    App("teams", "Microsoft Teams", "discussion", ("ms-teams.exe", "teams.exe"), tray=True),
    App("slack", "Slack", "discussion", ("slack.exe",), tray=True),
    App("whatsapp", "WhatsApp", "discussion", ("whatsapp.exe", "whatsapp.root.exe"), tray=True),
    App("telegram", "Telegram", "discussion", ("telegram.exe",), tray=True),
    App("spotify", "Spotify", "discussion", ("spotify.exe",)),
    App("medal", "Medal", "capture", ("medal.exe", "medalencoder.exe"), tray=True),
    App("overwolf", "Overwolf", "capture",
        ("overwolf.exe", "overwolfbrowser.exe", "overwolfhelper.exe", "overwolfhelper64.exe"), tray=True),
    App("onedrive", "OneDrive", "synchro", ("onedrive.exe",), default=True, tray=True, quit=("/shutdown",),
        reopen_args="/background"),
    App("dropbox", "Dropbox", "synchro", ("dropbox.exe",), tray=True),
    App("gdrive", "Google Drive", "synchro", ("googledrivefs.exe",), tray=True),
    App("widgets", "Widgets", "arriere", ("widgets.exe", "widgetservice.exe"), default=True, reopen=False, guard=True),
    App("phonelink", "Mobile connecté", "arriere", ("phoneexperiencehost.exe",), default=True, reopen=False,
        guard=True),
    App("adobe", "Adobe Creative Cloud", "arriere",
        ("creative cloud.exe", "ccxprocess.exe", "adobeipcbroker.exe", "coresync.exe", "adobe desktop service.exe"),
        tray=True),
]
APP_BY_ID = {a.id: a for a in APPS}
APP_BY_PROCESS = {p: a for a in APPS for p in a.process}

# Jamais fermés ni modifiés, même cochés : Windows, sécurité, anti-triche, pilotes et son.
PROTECTED = frozenset({
    "system", "registry", "secure system", "memory compression", "smss.exe", "csrss.exe", "wininit.exe",
    "winlogon.exe", "services.exe", "lsass.exe", "lsaiso.exe", "svchost.exe", "dwm.exe", "explorer.exe", "sihost.exe",
    "fontdrvhost.exe", "ctfmon.exe", "textinputhost.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe",
    "shellhost.exe", "searchhost.exe", "searchapp.exe", "runtimebroker.exe", "applicationframehost.exe",
    "taskhostw.exe", "conhost.exe", "audiodg.exe", "dllhost.exe", "wudfhost.exe", "lockapp.exe", "userinit.exe",
    "taskmgr.exe", "systemsettings.exe", "wmiprvse.exe", "spoolsv.exe", "dashost.exe", "sgrmbroker.exe",
    "securityhealthsystray.exe", "securityhealthservice.exe", "msmpeng.exe", "nissrv.exe", "smartscreen.exe",
    "mpdefendercoreservice.exe", "msedgewebview2.exe", "wwahost.exe", "credentialuibroker.exe", "consent.exe", "regtweaker.exe", "openconsole.exe", "windowsterminal.exe",
    # anti-triche
    "vgc.exe", "vgtray.exe", "vgm.exe", "easyanticheat.exe", "easyanticheat_eos.exe", "beservice.exe",
    "beservice_x64.exe", "faceit.exe", "faceitservice.exe", "faceitclient.exe", "eaanticheat.gameservice.exe",
    "eaanticheat.installer.exe", "gameguard.exe", "gamemon.des", "pnkbstra.exe", "pnkbstrb.exe", "xigncode.exe",
    # pilotes graphiques, son et périphériques
    "nvcontainer.exe", "nvdisplay.container.exe", "nvidia share.exe", "nvidia overlay.exe", "nvidia app.exe",
    "amdrsserv.exe", "amdrssrcext.exe", "atieclxx.exe", "atiesrxx.exe", "radeonsoftware.exe", "igfxem.exe",
    "igfxcuiservice.exe", "rtkauduservice64.exe", "nahimicsvc64.exe", "nahimicsvc32.exe",
})

# Dossiers d'installation des jeux : un programme lancé d'ici, avec une fenêtre, est un jeu.
GAME_DIRS = ("\\steamapps\\common\\", "\\epic games\\", "\\riot games\\", "\\xboxgames\\", "\\gog galaxy\\games\\",
             "\\ubisoft game launcher\\games\\", "\\ea games\\")
# Plein écran sans être un jeu : lecteurs vidéo, visionneuses, diaporamas.
NOT_GAMES = frozenset({"vlc.exe", "mpc-hc64.exe", "mpc-hc.exe", "mpc-be64.exe", "potplayermini64.exe",
                       "wmplayer.exe", "microsoft.media.player.exe", "video.ui.exe", "photos.exe",
                       "microsoft.photos.exe", "obs64.exe", "powerpnt.exe", "mspaint.exe"})

OPTIONS = [
    {"id": "updates", "default": True, "admin": True, "name": "Mettre en pause Windows Update",
     "text": "Comme « Suspendre les mises à jour » dans Windows Update, au plus tard jusqu'au lendemain. "
             "Reprise à la fin de la partie."},
    {"id": "search", "default": True, "admin": True, "name": "Mettre en pause l'indexation",
     "text": "Le service Windows Search est arrêté pendant la partie, puis relancé."},
    {"id": "power", "default": True, "admin": False, "name": "Mode d'alimentation le plus performant",
     "text": "« Performances optimales » (« Performances élevées » sur un portable) pendant la partie, "
             "puis retour à votre mode."},
    {"id": "priority", "default": True, "admin": False, "name": "Le jeu en priorité « Haute »",
     "text": "Le jeu au premier plan passe en priorité « Haute », comme dans le Gestionnaire des tâches "
             "(Détails, Définir la priorité). Certains anti-triche refusent : RegTweaker l'indique."},
    {"id": "guard", "default": True, "admin": False, "name": "Refermer ce qui se relance",
     "text": "Les applications d'arrière-plan fermées qui redémarrent pendant la partie sont refermées."},
    {"id": "autoend", "default": True, "admin": False, "name": "Fin automatique avec le jeu",
     "text": "Tout est rétabli 20 secondes après la fermeture du jeu détecté."},
    {"id": "reopen", "default": True, "admin": False, "name": "Rouvrir les applications à la fin",
     "text": "Celles qui ont été fermées sont rouvertes, avec les droits ordinaires de votre session."},
    {"id": "minimize", "default": True, "admin": False, "name": "Réduire RegTweaker",
     "text": "La fenêtre se réduit dans la barre des tâches au début de la partie."},
]

WU_KEY = r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\WindowsUpdate\UX\Settings"
WU_PAUSE = ("PauseUpdatesStartTime", "PauseUpdatesExpiryTime", "PauseFeatureUpdatesStartTime",
            "PauseFeatureUpdatesEndTime", "PauseQualityUpdatesStartTime", "PauseQualityUpdatesEndTime")
SEARCH_SERVICE = "WSearch"
HIGH = 0x80  # HIGH_PRIORITY_CLASS
NORMAL = 0x20
AUTO_END_DELAY = 20  # secondes sans jeu avant la fin automatique
PRIORITY_NAMES = {0x40: "Basse", 0x4000: "Inférieure à la normale", NORMAL: "Normale",
                  0x8000: "Supérieure à la normale", HIGH: "Haute", 0x100: "Temps réel"}


# ======================================================================
# Accès à Windows (remplacé par un double dans les tests)
# ======================================================================
class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t)]


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD), ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD)]


class SERVICE_STATUS(ctypes.Structure):
    _fields_ = [("dwServiceType", wintypes.DWORD), ("dwCurrentState", wintypes.DWORD),
                ("dwControlsAccepted", wintypes.DWORD), ("dwWin32ExitCode", wintypes.DWORD),
                ("dwServiceSpecificExitCode", wintypes.DWORD), ("dwCheckPoint", wintypes.DWORD),
                ("dwWaitHint", wintypes.DWORD)]


class STARTUPINFOEXW(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
                ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD), ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD),
                ("dwXCountChars", wintypes.DWORD), ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
                ("lpReserved2", ctypes.c_void_p), ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE),
                ("hStdError", wintypes.HANDLE), ("lpAttributeList", ctypes.c_void_p)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE), ("dwProcessId", wintypes.DWORD),
                ("dwThreadId", wintypes.DWORD)]


class UNICODE_STRING(ctypes.Structure):
    _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", ctypes.c_void_p)]


QUERY_LIMITED = 0x1000
VM_READ = 0x0010
SET_INFORMATION = 0x0200
TERMINATE = 0x0001
SYNCHRONIZE = 0x00100000
WM_CLOSE = 0x0010
STILL_ACTIVE = 259
CREATE_PROCESS = 0x0080
PARENT_PROCESS = 0x00020000  # PROC_THREAD_ATTRIBUTE_PARENT_PROCESS
EXTENDED_STARTUPINFO, UNICODE_ENVIRONMENT = 0x00080000, 0x00000400


def _dlls():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    nt = ctypes.WinDLL("ntdll")
    H = wintypes.HANDLE
    k32.CreateToolhelp32Snapshot.restype = H
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = [H, ctypes.POINTER(PROCESSENTRY32W)]
    k32.OpenProcess.restype = H
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.CloseHandle.argtypes = [H]
    k32.QueryFullProcessImageNameW.argtypes = [H, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    k32.GetProcessTimes.argtypes = [H] + [ctypes.POINTER(ctypes.c_ulonglong)] * 4
    k32.K32GetProcessMemoryInfo.argtypes = [H, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
    k32.GetExitCodeProcess.argtypes = [H, ctypes.POINTER(wintypes.DWORD)]
    k32.GetPriorityClass.argtypes = [H]
    k32.SetPriorityClass.argtypes = [H, wintypes.DWORD]
    k32.TerminateProcess.argtypes = [H, wintypes.UINT]
    k32.WaitForSingleObject.argtypes = [H, wintypes.DWORD]
    k32.ProcessIdToSessionId.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    k32.GetSystemTimes.argtypes = [ctypes.POINTER(ctypes.c_ulonglong)] * 3
    k32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MEMORYSTATUSEX)]
    k32.GetTickCount64.restype = ctypes.c_ulonglong
    k32.GetApplicationUserModelId.argtypes = [H, ctypes.POINTER(wintypes.UINT), wintypes.LPWSTR]
    nt.NtQueryInformationProcess.argtypes = [H, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG,
                                             ctypes.POINTER(wintypes.ULONG)]
    u32.GetForegroundWindow.restype = wintypes.HWND
    u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    u32.MonitorFromWindow.restype = wintypes.HANDLE
    u32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    u32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)]
    u32.IsWindowVisible.argtypes = u32.IsIconic.argtypes = [wintypes.HWND]
    u32.GetWindow.restype = wintypes.HWND
    u32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    u32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    adv.OpenSCManagerW.restype = adv.OpenServiceW.restype = wintypes.HANDLE
    adv.OpenSCManagerW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
    adv.OpenServiceW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD]
    adv.QueryServiceStatus.argtypes = [wintypes.HANDLE, ctypes.POINTER(SERVICE_STATUS)]
    adv.ControlService.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(SERVICE_STATUS)]
    adv.StartServiceW.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p]
    adv.CloseServiceHandle.argtypes = [wintypes.HANDLE]
    adv.QueryServiceConfigW.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                        ctypes.POINTER(wintypes.DWORD)]
    u32.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
    return k32, u32, adv, nt


WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class Systeme:
    """Les appels à Windows dont la partie a besoin, en ctypes : aucun module à installer."""

    def __init__(self):
        self.k32, self.u32, self.adv, self.nt = _dlls()
        self.own_pid = os.getpid()
        self.session_id = self._session(self.own_pid)
        self.cpus = os.cpu_count() or 1

    # ------------------------------------------------------------------ processus
    def processes(self) -> list:
        """[(pid, pid du parent, nom en minuscules)] des processus de cette session Windows."""
        out = []
        snap = self.k32.CreateToolhelp32Snapshot(0x2, 0)
        if not snap or snap == ctypes.c_void_p(-1).value:
            return out
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(entry)
            ok = self.k32.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                pid = entry.th32ProcessID
                if pid and self._session(pid) == self.session_id:
                    out.append((pid, entry.th32ParentProcessID, entry.szExeFile.lower()))
                ok = self.k32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            self.k32.CloseHandle(snap)
        return out

    def _session(self, pid):
        sid = wintypes.DWORD()
        return sid.value if self.k32.ProcessIdToSessionId(pid, ctypes.byref(sid)) else None

    def _open(self, pid, access):
        return self.k32.OpenProcess(access, False, pid)

    def created(self, pid):
        """Date de création (identifie un processus de façon sûre : un numéro peut être réutilisé). None s'il est terminé :
        Windows le garde encore tant qu'un autre logiciel (antivirus, overlay) tient une référence vers lui."""
        handle = self._open(pid, QUERY_LIMITED)
        if not handle:
            return None
        try:
            code = wintypes.DWORD()
            if self.k32.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value != STILL_ACTIVE:
                return None
            c, e, k, u = (ctypes.c_ulonglong() for _ in range(4))
            if self.k32.GetProcessTimes(handle, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)):
                return c.value
            return None
        finally:
            self.k32.CloseHandle(handle)

    def info(self, pid) -> dict | None:
        """Chemin, date de création, temps processeur, mémoire, ligne de commande et identifiant d'application."""
        handle = self._open(pid, QUERY_LIMITED | VM_READ) or self._open(pid, QUERY_LIMITED)
        if not handle:
            return None
        try:
            size = wintypes.DWORD(1024)
            buf = ctypes.create_unicode_buffer(1024)
            path = buf.value if self.k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)) else ""
            c, e, k, u = (ctypes.c_ulonglong() for _ in range(4))
            self.k32.GetProcessTimes(handle, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u))
            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(counters)
            memory = (counters.WorkingSetSize
                      if self.k32.K32GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb) else 0)
            return {"path": path, "created": c.value, "cpu": k.value + u.value, "memory": memory,
                    "cmdline": self._cmdline(handle), "aumid": self._aumid(handle)}
        finally:
            self.k32.CloseHandle(handle)

    def cpu_time(self, pid):
        handle = self._open(pid, QUERY_LIMITED)
        if not handle:
            return None
        try:
            c, e, k, u = (ctypes.c_ulonglong() for _ in range(4))
            ok = self.k32.GetProcessTimes(handle, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u))
            return k.value + u.value if ok else None
        finally:
            self.k32.CloseHandle(handle)

    def _cmdline(self, handle) -> str:
        """Ligne de commande du processus (ProcessCommandLineInformation, Windows 8.1 et suivants)."""
        size = wintypes.ULONG(0)
        self.nt.NtQueryInformationProcess(handle, 60, None, 0, ctypes.byref(size))
        if not size.value or size.value > 1 << 20:
            return ""
        buf = ctypes.create_string_buffer(size.value)
        if self.nt.NtQueryInformationProcess(handle, 60, buf, size.value, ctypes.byref(size)) != 0:
            return ""
        text = UNICODE_STRING.from_buffer(buf)
        return ctypes.wstring_at(text.Buffer, text.Length // 2) if text.Buffer and text.Length else ""

    def _aumid(self, handle):
        """Identifiant des applications du Microsoft Store : elles se rouvrent par lui, pas par leur chemin."""
        length = wintypes.UINT(256)
        buf = ctypes.create_unicode_buffer(256)
        return buf.value if self.k32.GetApplicationUserModelId(handle, ctypes.byref(length), buf) == 0 else None

    def alive(self, pid, created) -> bool:
        return created is not None and self.created(pid) == created

    def terminate(self, pid, created) -> bool:
        if not self.alive(pid, created):
            return True
        handle = self._open(pid, TERMINATE)
        if not handle:
            return False
        try:
            return bool(self.k32.TerminateProcess(handle, 1))
        finally:
            self.k32.CloseHandle(handle)

    def get_priority(self, pid):
        handle = self._open(pid, QUERY_LIMITED)
        if not handle:
            return None
        try:
            return self.k32.GetPriorityClass(handle) or None
        finally:
            self.k32.CloseHandle(handle)

    def set_priority(self, pid, value) -> bool:
        handle = self._open(pid, SET_INFORMATION | QUERY_LIMITED)
        if not handle:
            return False
        try:
            return bool(self.k32.SetPriorityClass(handle, value))
        finally:
            self.k32.CloseHandle(handle)

    # ------------------------------------------------------------------ fenêtres
    def windows(self) -> dict:
        """{pid: [(hwnd, titre)]} des fenêtres principales visibles (ni masquées, ni appartenant à une autre)."""
        found = {}

        def visit(hwnd, _):
            if self.u32.IsWindowVisible(hwnd) and not self.u32.GetWindow(hwnd, 4):  # GW_OWNER
                length = self.u32.GetWindowTextLengthW(hwnd)
                if length:
                    title = ctypes.create_unicode_buffer(length + 1)
                    self.u32.GetWindowTextW(hwnd, title, length + 1)
                    pid = wintypes.DWORD()
                    self.u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    found.setdefault(pid.value, []).append((hwnd, title.value))
            return True

        callback = WNDENUMPROC(visit)
        self.u32.EnumWindows(ctypes.cast(callback, ctypes.c_void_p), 0)
        return found

    def close_window(self, hwnd):
        """Demande la fermeture, exactement comme la croix de la fenêtre (l'application peut demander confirmation)."""
        self.u32.PostMessageW(hwnd, WM_CLOSE, 0, 0)

    def foreground(self):
        """(pid, plein écran) de la fenêtre au premier plan ; plein écran = elle couvre tout son écran."""
        hwnd = self.u32.GetForegroundWindow()
        if not hwnd:
            return None, False
        cls = ctypes.create_unicode_buffer(64)
        self.u32.GetClassNameW(hwnd, cls, 64)
        if cls.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            return None, False
        pid = wintypes.DWORD()
        self.u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        rect, info = wintypes.RECT(), MONITORINFO()
        info.cbSize = ctypes.sizeof(info)
        full = False
        if self.u32.GetWindowRect(hwnd, ctypes.byref(rect)) and not self.u32.IsIconic(hwnd):
            monitor = self.u32.MonitorFromWindow(hwnd, 2)
            if monitor and self.u32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                m = info.rcMonitor
                full = rect.left <= m.left and rect.top <= m.top and rect.right >= m.right and rect.bottom >= m.bottom
        return pid.value, full

    # ------------------------------------------------------------------ mesures
    def memory(self):
        """(disponible, totale) en octets : la « mémoire disponible » du Gestionnaire des tâches."""
        status = MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(status)
        self.k32.GlobalMemoryStatusEx(ctypes.byref(status))
        return status.ullAvailPhys, status.ullTotalPhys

    def system_times(self):
        """(inactif, total) du processeur, tous cœurs confondus, en centaines de nanosecondes."""
        idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
        self.k32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        return idle.value, kernel.value + user.value  # le temps noyau comprend le temps inactif

    def boot_time(self) -> int:
        """Heure du dernier démarrage de Windows, à la minute près."""
        return int((time.time() - self.k32.GetTickCount64() / 1000) // 60)

    # ------------------------------------------------------------------ services
    def service_state(self, name):
        """running, stopped, disabled ou None (service absent ou illisible)."""
        manager = self.adv.OpenSCManagerW(None, None, 0x0001)  # SC_MANAGER_CONNECT
        if not manager:
            return None
        try:
            service = self.adv.OpenServiceW(manager, name, 0x0004 | 0x0001)  # QUERY_STATUS | QUERY_CONFIG
            if not service:
                return None
            try:
                status = SERVICE_STATUS()
                if not self.adv.QueryServiceStatus(service, ctypes.byref(status)):
                    return None
                if status.dwCurrentState in (4, 2):  # RUNNING, START_PENDING
                    return "running"
                return "disabled" if self._start_type(service) == 4 else "stopped"
            finally:
                self.adv.CloseServiceHandle(service)
        finally:
            self.adv.CloseServiceHandle(manager)

    def _start_type(self, service):
        needed = wintypes.DWORD()
        self.adv.QueryServiceConfigW(service, None, 0, ctypes.byref(needed))
        if not needed.value:
            return None
        buf = ctypes.create_string_buffer(needed.value)
        if not self.adv.QueryServiceConfigW(service, buf, needed.value, ctypes.byref(needed)):
            return None
        return ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD))[1]  # dwServiceType, puis dwStartType

    def service_stop(self, name) -> bool:
        return self._service(name, 0x0020, lambda s: self.adv.ControlService(s, 1, ctypes.byref(SERVICE_STATUS())))

    def service_start(self, name) -> bool:
        return self._service(name, 0x0010, lambda s: self.adv.StartServiceW(s, 0, None) or
                             ctypes.get_last_error() == 1056)  # ERROR_SERVICE_ALREADY_RUNNING

    def _service(self, name, access, action) -> bool:
        manager = self.adv.OpenSCManagerW(None, None, 0x0001)
        if not manager:
            return False
        try:
            service = self.adv.OpenServiceW(manager, name, access)
            if not service:
                return False
            try:
                return bool(action(service))
            finally:
                self.adv.CloseServiceHandle(service)
        finally:
            self.adv.CloseServiceHandle(manager)

    # ------------------------------------------------------------------ alimentation et registre
    def power_active(self):
        return bilan.active_scheme()

    def power_performance(self):
        return bilan.performance_scheme()

    def power_set(self, guid):
        bilan.set_scheme(guid)

    read_value = staticmethod(read_value)
    write_value = staticmethod(write_value)
    delete_value = staticmethod(delete_value)

    # ------------------------------------------------------------------ ouverture sans élévation
    def launch(self, folder, items) -> None:
        """Ouvre des programmes avec les droits ordinaires de la session, même si RegTweaker est administrateur : un
        programme ouvert directement hériterait de ses droits. Chacun est ouvert au nom du bureau de la session ; si
        Windows le refuse, l'Explorateur ouvre à sa place un raccourci préparé ici.
        items : [{"target", "args", "cwd"} ou {"aumid"}]."""
        shell = self.shell_pid()
        items = [item for item in items if not (shell and self.open_as_child_of(shell, *self._command(item)))]
        if items:
            self._launch_shortcuts(folder, items)

    def shell_pid(self) -> int:
        """Le processus du bureau : il porte les droits ordinaires de la personne devant l'écran."""
        pid = wintypes.DWORD()
        self.u32.GetShellWindow.restype = wintypes.HWND
        hwnd = self.u32.GetShellWindow()
        if hwnd:
            self.u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value

    @staticmethod
    def _command(item) -> tuple:
        if item.get("aumid"):
            return f'"{externe.tool("explorer")}" shell:AppsFolder\\{item["aumid"]}', None
        return f'"{item["target"]}" {item.get("args") or ""}'.strip(), item.get("cwd") or None

    def open_as_child_of(self, parent: int, command: str, cwd=None) -> int:
        """Crée le processus comme si `parent` l'avait ouvert : il en reçoit les droits et l'environnement
        (PROC_THREAD_ATTRIBUTE_PARENT_PROCESS, documenté par Microsoft). Retourne son numéro, 0 si Windows refuse."""
        k32, void = self.k32, ctypes.c_void_p
        userenv = externe.dll("userenv")
        k32.InitializeProcThreadAttributeList.argtypes = [void, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t)]
        k32.UpdateProcThreadAttribute.argtypes = [void, wintypes.DWORD, ctypes.c_size_t, void, ctypes.c_size_t, void, void]
        k32.DeleteProcThreadAttributeList.argtypes = [void]
        k32.CreateProcessW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, void, void, wintypes.BOOL, wintypes.DWORD, void,
                                       wintypes.LPCWSTR, void, ctypes.POINTER(PROCESS_INFORMATION)]
        self.adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
        userenv.CreateEnvironmentBlock.argtypes = [ctypes.POINTER(void), wintypes.HANDLE, wintypes.BOOL]
        userenv.DestroyEnvironmentBlock.argtypes = [void]
        handle = wintypes.HANDLE(self._open(parent, CREATE_PROCESS | QUERY_LIMITED))
        if not handle:
            return 0
        token, block, size = wintypes.HANDLE(), void(), ctypes.c_size_t()
        try:
            if self.adv.OpenProcessToken(handle, 0x0008 | 0x0002, ctypes.byref(token)):  # TOKEN_QUERY | TOKEN_DUPLICATE
                userenv.CreateEnvironmentBlock(ctypes.byref(block), token, False)
            k32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
            attributes = ctypes.create_string_buffer(size.value)
            if not k32.InitializeProcThreadAttributeList(attributes, 1, 0, ctypes.byref(size)):
                return 0
            try:
                if not k32.UpdateProcThreadAttribute(attributes, 0, PARENT_PROCESS, ctypes.byref(handle), ctypes.sizeof(handle), None, None):
                    return 0
                startup, made = STARTUPINFOEXW(), PROCESS_INFORMATION()
                startup.cb, startup.lpAttributeList = ctypes.sizeof(startup), ctypes.addressof(attributes)
                cwd = cwd if cwd and os.path.isdir(cwd) else None
                if not k32.CreateProcessW(None, ctypes.create_unicode_buffer(command), None, None, False,
                                          EXTENDED_STARTUPINFO | UNICODE_ENVIRONMENT, block, cwd, ctypes.byref(startup), ctypes.byref(made)):
                    return 0
                k32.CloseHandle(made.hThread)
                k32.CloseHandle(made.hProcess)
                return made.dwProcessId
            finally:
                k32.DeleteProcThreadAttributeList(attributes)
        finally:
            if block:
                userenv.DestroyEnvironmentBlock(block)
            if token:
                k32.CloseHandle(token)
            k32.CloseHandle(handle)

    def _launch_shortcuts(self, folder, items) -> None:
        os.makedirs(folder, exist_ok=True)
        shortcuts, opens = [], []
        for index, item in enumerate(items):
            if item.get("aumid"):
                opens.append("shell:AppsFolder\\" + item["aumid"])
                continue
            link = os.path.join(folder, f"ouvrir-{index}-{int(time.time())}.lnk")
            shortcuts.append((link, item["target"], item.get("args") or "", item.get("cwd") or ""))
            opens.append(link)
        if shortcuts:
            quote = _powershell_text
            script = "$w = New-Object -ComObject WScript.Shell\n" + "".join(
                f"$s = $w.CreateShortcut({quote(link)}); $s.TargetPath = {quote(target)}; "
                f"$s.Arguments = {quote(args)}; $s.WorkingDirectory = {quote(cwd)}; $s.Save()\n"
                for link, target, args, cwd in shortcuts)
            subprocess.run([externe.tool("powershell"), "-NoProfile", "-NonInteractive", "-Command", "-"], input=script,
                           text=True, encoding="ascii", capture_output=True, timeout=30, creationflags=NO_WINDOW)
            if not all(os.path.isfile(link) for link, *_ in shortcuts):
                raise OSError("Windows n'a pas créé le raccourci d'ouverture")
        for target in opens:
            subprocess.Popen([externe.tool("explorer"), target], creationflags=NO_WINDOW)


# ======================================================================
# Moteur
# ======================================================================
def _powershell_text(text) -> str:
    """Chaîne PowerShell littérale, en ASCII : un accent du chemin (C:\\Users\\Jérôme) serait abîmé en passant par l'entrée
    du programme, dont le codage dépend du PC."""
    parts = re.split(r"([^\x20-\x7e]+)", str(text))
    units = lambda part: [int.from_bytes(pair, "little") for pair in zip(*[iter(part.encode("utf-16-le"))] * 2)]
    return "(" + "+".join("+".join(f"[string][char]{u}" for u in units(part)) if i % 2 else
                          "'" + part.replace("'", "''") + "'" for i, part in enumerate(parts)) + ")"


def _split_cmdline(cmdline: str) -> str:
    """Arguments d'une ligne de commande, sans le programme lui-même."""
    text = (cmdline or "").strip()
    if text.startswith('"'):
        end = text.find('"', 1)
        return text[end + 1:].strip() if end > 0 else ""
    return text.split(" ", 1)[1].strip() if " " in text else ""


def _without_links(args: str) -> str:
    """Arguments d'un navigateur sans les adresses ouvertes au lancement (un lien cliqué) : la session restaurée
    les contient déjà, elles s'ouvriraient en double."""
    args = args.split("--single-argument", 1)[0]
    return " ".join(t for t in args.split() if not re.match(r'"?(https?|file|ftp)://', t, re.I)).strip()


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(text):
    try:
        return datetime.strptime(str(text), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def duration_text(seconds) -> str:
    seconds = max(0, int(seconds))
    hours, minutes = seconds // 3600, seconds % 3600 // 60
    if hours:
        return f"{hours} h {minutes:02d} min"
    return f"{minutes} min" if minutes else f"{seconds} s"


class Partie:
    """Prépare le PC pour une partie et le rétablit ensuite. Les appels qui modifient le PC passent par la file de
    travail du contrôleur (start, stop) ; la surveillance pendant la partie tourne dans son propre fil."""

    def __init__(self, root, log, emit, admin, on_auto_end=None, system=None, sleep=time.sleep):
        self.root = root
        self.prefs_file = os.path.join(root, "partie.json")
        self.journal_file = os.path.join(root, "partie_en_cours.json")
        self.links_dir = os.path.join(root, "raccourcis")
        self.log = log
        self.emit = emit
        self.admin = admin
        self.on_auto_end = on_auto_end
        self.sys = system or Systeme()
        self.sleep = sleep
        self.journal = None
        self.state = "idle"
        self.prefs = self._load_prefs()
        self.last = self.prefs.get("last")
        self._stop_monitor = threading.Event()
        self._monitor = None
        self._lock = threading.RLock()
        self._live = None
        self._no_game_since = None

    # ------------------------------------------------------------------ préférences et journal
    def _load_prefs(self) -> dict:
        try:
            with open(self.prefs_file, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_json(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        temp = path + ".tmp"
        with open(temp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(temp, path)  # écriture atomique : jamais de journal à moitié écrit

    def save_prefs(self, prefs: dict):
        clean = {
            "apps": {k: bool(v) for k, v in dict(prefs.get("apps") or {}).items() if k in APP_BY_ID},
            "others": sorted({str(n).lower() for n in prefs.get("others") or [] if str(n).lower().endswith(".exe")}),
            "options": {o["id"]: bool(dict(prefs.get("options") or {}).get(o["id"], o["default"])) for o in OPTIONS},
        }
        self.prefs.update(clean)
        self._save_json(self.prefs_file, self.prefs)

    def _save_journal(self):
        self._save_json(self.journal_file, self.journal)

    def load(self):
        """Au lancement : une partie non terminée (RegTweaker fermé, PC éteint) reste à rétablir."""
        try:
            with open(self.journal_file, encoding="utf-8") as f:
                journal = json.load(f)
        except FileNotFoundError:
            return False
        except (OSError, ValueError):
            return False
        if not isinstance(journal, dict) or not isinstance(journal.get("closed"), list):
            return False
        self.journal = journal
        self.state = "interrupted"
        return True

    def options(self) -> dict:
        saved = self.prefs.get("options") or {}
        return {o["id"]: bool(saved.get(o["id"], o["default"])) for o in OPTIONS}

    # ------------------------------------------------------------------ état public
    def public(self) -> dict:
        return {
            "name": NOM,
            "subtitle": SOUS_TITRE,
            "state": self.state,
            "admin": self.admin,
            "groups": GROUPS,
            "apps": [{"id": a.id, "name": a.name, "group": a.group, "default": a.default} for a in APPS],
            "options": [dict(o, locked=o["admin"] and not self.admin) for o in OPTIONS],
            "prefs": {"apps": self.prefs.get("apps") or {}, "others": self.prefs.get("others") or [],
                      "options": self.options()},
            "session": self._session_public(),
            "last": self.last,
        }

    def _session_public(self):
        j = self.journal
        if not j:
            return None
        closed = [c for c in j.get("closed", []) if c.get("state") == "fermé"]
        return {
            "started": j.get("startedTs"),
            "closed": [{"name": c["name"], "memory": c.get("memory", 0)} for c in closed],
            "kept": [{"name": c["name"], "reason": c.get("reason", "")} for c in j.get("closed", [])
                     if c.get("state") != "fermé"],
            "games": [{"name": g["name"], "priority": g.get("priority")} for g in j.get("games", [])],
            "measures": j.get("measures") or {},
            "paused": [p["label"] for p in j.get("paused", [])],
            "power": (j.get("power") or {}).get("appliedName"),
            "guard": j.get("guard", 0),
            "notes": j.get("notes", []),
        }

    # ------------------------------------------------------------------ relevé
    def _snapshot(self):
        procs = self.sys.processes()
        by_pid = {pid: (ppid, name) for pid, ppid, name in procs}
        return procs, by_pid

    @staticmethod
    def _family(by_pid, pid, up=True, down=True) -> set:
        """Le processus, ses ancêtres et ses descendants."""
        found = {pid}
        if up:
            current, seen = pid, set()
            while current in by_pid and current not in seen:
                seen.add(current)
                current = by_pid[current][0]
                if current in by_pid:
                    found.add(current)
        if down:
            children = {}
            for child, (parent, _) in by_pid.items():
                children.setdefault(parent, []).append(child)
            stack = [pid]
            while stack:
                for child in children.get(stack.pop(), []):
                    if child not in found:
                        found.add(child)
                        stack.append(child)
        return found

    def _is_game(self, name, path, has_window) -> bool:
        if name in PROTECTED or name in APP_BY_PROCESS or name in NOT_GAMES or not has_window:
            return False
        low = (path or "").lower()
        return any(d in low for d in GAME_DIRS)

    def _protected(self, by_pid, windows, infos) -> tuple:
        """(pids protégés, jeux détectés) : RegTweaker et sa famille, les jeux et leur famille."""
        shield = self._family(by_pid, self.sys.own_pid)
        games = []
        for pid, (_, name) in by_pid.items():
            if name in PROTECTED:
                shield.add(pid)
                continue
            info = infos.get(pid)
            if info and self._is_game(name, info["path"], pid in windows):
                games.append({"pid": pid, "created": info["created"], "name": name, "path": info["path"]})
                shield |= self._family(by_pid, pid)
        for game in (self.journal or {}).get("games", []):  # jeux repérés pendant la partie
            if game["pid"] in by_pid:
                shield |= self._family(by_pid, game["pid"])
        return shield, games

    def scan(self) -> dict:
        """Ce qui est ouvert maintenant : applications du catalogue, autres fenêtres, jeux. Lecture seule."""
        procs, by_pid = self._snapshot()
        windows = self.sys.windows()
        infos = {pid: self.sys.info(pid) for pid, _, name in procs
                 if name in APP_BY_PROCESS or pid in windows or name not in PROTECTED}
        infos = {pid: i for pid, i in infos.items() if i}
        shield, games = self._protected(by_pid, windows, infos)
        own = self._family(by_pid, self.sys.own_pid)
        apps = []
        for app in APPS:
            pids = [pid for pid, _, name in procs if name in app.process and pid not in own]
            free = [pid for pid in pids if pid not in shield]
            apps.append({"id": app.id, "running": bool(pids), "count": len(pids),
                         "memory": sum(infos.get(p, {}).get("memory", 0) for p in pids),
                         "protected": bool(pids) and not free})
        others = {}
        for pid, items in windows.items():
            if pid not in by_pid or pid in shield:
                continue
            name = by_pid[pid][1]
            if name in APP_BY_PROCESS or name in PROTECTED:
                continue
            if name not in others:
                others[name] = {"name": name, "title": items[0][1][:80],
                                "memory": sum(infos.get(p, {}).get("memory", 0) for p, (_, n) in by_pid.items()
                                              if n == name)}
        avail, total = self.sys.memory()
        return {"apps": apps, "others": sorted(others.values(), key=lambda o: -o["memory"]),
                "games": [{"name": g["name"]} for g in games], "memory": {"avail": avail, "total": total},
                "processes": len(procs)}

    # ------------------------------------------------------------------ démarrage
    def start(self, choices: dict, progress=lambda *a: None) -> dict:
        """Ferme, met en pause, règle. Chaque étape est inscrite au journal avant d'être faite."""
        with self._lock:
            if self.state in ("active", "interrupted"):
                return {"ok": False, "error": "Une partie est déjà en cours : terminez-la d'abord."}
            self.save_prefs(choices)
            options = self.options()
            chosen_apps = [APP_BY_ID[i] for i, on in self.prefs["apps"].items() if on]
            chosen_others = set(self.prefs["others"])
            self.journal = {"version": 1, "startedTs": time.time(), "boot": self.sys.boot_time(), "options": options,
                            "closed": [], "paused": [], "power": None, "updates": None, "games": [], "guard": 0,
                            "measures": {}, "notes": []}
            self.state = "active"
            self._save_journal()
            total_steps = 6
            progress(0, total_steps, "Relevé des applications ouvertes")

            procs, by_pid = self._snapshot()
            windows = self.sys.windows()
            infos = {pid: self.sys.info(pid) for pid, _, _ in procs}
            infos = {pid: i for pid, i in infos.items() if i}
            shield, games = self._protected(by_pid, windows, infos)
            self.journal["games"] = [dict(g, priority=None, previous=None) for g in games]

            targets = self._targets(procs, by_pid, windows, infos, shield, chosen_apps, chosen_others)
            progress(1, total_steps, "Mesure avant fermeture")
            before = self._measure([pid for t in targets for pid in t.pop("pids_now")])
            self.journal["measures"]["before"] = before
            self.journal["closed"] = targets  # mêmes objets : l'état réel de chaque fermeture est noté
            self._save_journal()

            progress(2, total_steps, "Fermeture des applications")
            self._close(targets, by_pid)
            progress(3, total_steps, "Mise en pause de l'arrière-plan")
            if options["updates"]:
                self._pause_updates()
            if options["search"]:
                self._pause_search()
            progress(4, total_steps, "Réglage du mode d'alimentation et du jeu")
            if options["power"]:
                self._power_on()
            if options["priority"]:
                for game in self.journal["games"]:
                    self._prioritize(game)
            progress(5, total_steps, "Mesure après fermeture")
            self.sleep(1.5)  # Windows rend la mémoire des applications fermées en une ou deux secondes
            after = self._measure([])
            self.journal["measures"]["after"] = after
            self.journal["measures"]["memoryFreed"] = after["avail"] - before["avail"]
            self.journal["measures"]["cpuFreed"] = before["targetsCpu"]
            self._save_journal()
            progress(6, total_steps, "Prêt")
            self._start_monitor()
            closed = [c for c in self.journal["closed"] if c["state"] == "fermé"]
            self.log("ok", f"✓ {NOM} : {len(closed)} application(s) fermée(s), mémoire disponible "
                           f"{format_size(before['avail'])} → {format_size(after['avail'])}.")
            return {"ok": True, "session": self._session_public()}

    def _targets(self, procs, by_pid, windows, infos, shield, chosen_apps, chosen_others) -> list:
        own = self._family(by_pid, self.sys.own_pid)  # RegTweaker et ce qui l'a lancé : jamais proposés
        procs = [(pid, ppid, name) for pid, ppid, name in procs if pid not in own]
        groups = []
        for app in chosen_apps:
            pids = [pid for pid, _, name in procs if name in app.process]
            groups.append((app.id, app.name, app, pids))
        for name in sorted(chosen_others):
            if name in PROTECTED or name in APP_BY_PROCESS:
                continue
            pids = [pid for pid, _, n in procs if n == name]
            info = next((infos[p] for p in pids if p in infos), None)
            if info and self._is_game(name, info["path"], True):
                continue  # un jeu n'est jamais fermé, même coché
            groups.append(("autre:" + name, name, None, pids))
        targets = []
        for ident, label, app, pids in groups:
            if not pids:
                continue
            free = [p for p in pids if p not in shield]
            entry = {"id": ident, "name": label, "pids": [], "memory": 0, "had_window": False, "state": "fermé",
                     "reason": "", "reopen": bool(app.reopen) if app else True, "target": "", "args": "",
                     "cwd": "", "aumid": None, "pids_now": free}
            if not free:
                entry.update(state="conservé", reason="le jeu en cours en dépend", reopen=False)
                targets.append(entry)
                continue
            pid_set = set(free)
            roots = [p for p in free if by_pid[p][0] not in pid_set] or free
            root_info = next((infos[p] for p in roots if p in infos and infos[p]["path"]), None)
            entry["pids"] = [[p, infos[p]["created"]] for p in free if p in infos]
            entry["memory"] = sum(infos[p]["memory"] for p in free if p in infos)
            entry["had_window"] = any(p in windows for p in free)
            if root_info:
                entry["target"] = root_info["path"]
                entry["cwd"] = os.path.dirname(root_info["path"])
                entry["aumid"] = root_info["aumid"]
                args = _split_cmdline(root_info["cmdline"])
                if app and app.reopen_args is not None:
                    args = app.reopen_args
                elif app and app.chromium and entry["had_window"]:
                    args = _without_links(args)
                    if "--restore-last-session" not in args:
                        args = (args + " --restore-last-session").strip()
                entry["args"] = args
            if app and not app.tray and not entry["had_window"]:
                entry["reopen"] = False  # processus d'arrière-plan d'un navigateur : rien à rouvrir
            if not entry["target"] and not entry["aumid"]:
                entry["reopen"] = False
            targets.append(entry)
        return targets

    def _close(self, targets, by_pid):
        live = [t for t in targets if t["state"] == "fermé"]
        # 1. fermeture propre par l'application elle-même (Steam, OneDrive)
        quits = []
        for t in live:
            app = APP_BY_ID.get(t["id"])
            if app and app.quit and t["target"]:
                quits.append({"target": t["target"], "args": " ".join(app.quit), "cwd": t["cwd"]})
        if quits:
            try:
                self.sys.launch(self.links_dir, quits)
            except (OSError, subprocess.SubprocessError) as error:  # la suite les ferme autrement
                self.log("warn", f"Fermeture par l'application elle-même impossible ({error}).")
                quits = []
        # 2. la croix de chaque fenêtre
        windows = self.sys.windows()
        for t in live:
            for pid, _ in t["pids"]:
                for hwnd, _ in windows.get(pid, []):
                    self.sys.close_window(hwnd)
        self._wait_gone(live, 8 if quits else 6)
        # 3. ce qui reste sans fenêtre (zone de notification, arrière-plan) est arrêté ;
        #    une fenêtre encore ouverte attend une réponse (document non enregistré) : on la laisse
        windows = self.sys.windows()
        for t in live:
            remaining = [(p, c) for p, c in t["pids"] if self.sys.alive(p, c)]
            if any(p in windows for p, _ in remaining):
                t.update(state="laissé ouvert", reason="une fenêtre attend votre réponse", reopen=False)
                self.log("warn", f"{t['name']} : laissé ouvert, une fenêtre attend votre réponse.")
                continue
            failed = [p for p, c in remaining if not self.sys.terminate(p, c)]
            if failed:
                t.update(state="laissé ouvert", reason="Windows a refusé la fermeture", reopen=False)
                self.log("warn", f"{t['name']} : Windows a refusé la fermeture (droits insuffisants).")
            else:
                self.log("ok", f"✓ {t['name']} fermé ({format_size(t['memory'])} en mémoire).")
        self._save_journal()

    def _wait_gone(self, targets, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if not any(self.sys.alive(p, c) for t in targets for p, c in t["pids"]):
                return
            self.sleep(0.25)

    def _measure(self, pids) -> dict:
        """Mémoire disponible et charge du processeur, relevées sur une seconde ; part des processus donnés."""
        start = {p: self.sys.cpu_time(p) for p in pids}
        idle0, total0 = self.sys.system_times()
        self.sleep(1.0)
        idle1, total1 = self.sys.system_times()
        span = max(1, total1 - total0)
        used = 0
        for p, t0 in start.items():
            t1 = self.sys.cpu_time(p)
            if t0 is not None and t1 is not None:
                used += max(0, t1 - t0)
        avail, total = self.sys.memory()
        return {"avail": avail, "total": total, "cpu": round(100 * (1 - (idle1 - idle0) / span), 1),
                "targetsCpu": round(100 * used / span, 1), "time": time.time()}

    def _pause_updates(self):
        """Comme « Suspendre les mises à jour » : les dates de pause que Paramètres écrit lui-même."""
        if not self.admin:
            return
        current = {n: self.sys.read_value(WU_KEY, n) for n in WU_PAUSE}
        expiry = _parse_iso(current["PauseUpdatesExpiryTime"].get("data")) if current["PauseUpdatesExpiryTime"][
            "exists"] else None
        if expiry and expiry > datetime.now(timezone.utc):
            self.journal["notes"].append("Windows Update était déjà en pause : rien n'a été changé.")
            return
        now = datetime.now(timezone.utc)
        until = now + timedelta(days=1)
        written = {}
        for name in WU_PAUSE:
            written[name] = _iso(until if ("End" in name or "Expiry" in name) else now)
        self.journal["updates"] = {
            "original": {n: {"exists": v["exists"], "type": v.get("type"),
                             "data": data_to_json(v.get("type"), v.get("data")) if v["exists"] else None}
                         for n, v in current.items()},
            "written": written,
        }
        self._save_journal()
        try:
            for name, value in written.items():
                self.sys.write_value(WU_KEY, name, "REG_SZ", value)
            self.journal["paused"].append({"id": "updates", "label": "Windows Update"})
            self.log("ok", "✓ Windows Update en pause jusqu'à la fin de la partie (au plus tard demain).")
        except OSError as error:
            self.log("error", f"✗ Windows Update : pause impossible ({error}).")
        self._save_journal()

    def _pause_search(self):
        if not self.admin:
            return
        state = self.sys.service_state(SEARCH_SERVICE)
        if state != "running":
            return
        self.journal["paused"].append({"id": "search", "label": "Indexation de la recherche", "service": SEARCH_SERVICE})
        self._save_journal()
        if self.sys.service_stop(SEARCH_SERVICE):
            self.log("ok", "✓ Indexation de la recherche (Windows Search) en pause.")
        else:
            self.journal["paused"].pop()
            self.log("warn", "Windows Search n'a pas pu être arrêté.")
        self._save_journal()

    def _power_on(self):
        try:
            previous, previous_name = self.sys.power_active()
            if bilan.is_performance(previous, previous_name):
                self.journal["notes"].append(f"Le mode d'alimentation était déjà « {previous_name} ».")
                return
            target, target_name = self.sys.power_performance()
            self.journal["power"] = {"previous": previous, "previousName": previous_name, "applied": target,
                                     "appliedName": target_name}
            self._save_journal()
            self.sys.power_set(target)
            self.log("ok", f"✓ Mode d'alimentation : « {target_name} » pendant la partie.")
        except (OSError, subprocess.SubprocessError) as error:
            self.journal["power"] = None
            self.log("warn", f"Mode d'alimentation inchangé ({error}).")
        self._save_journal()

    def _prioritize(self, game):
        previous = self.sys.get_priority(game["pid"])
        if previous is None or previous == HIGH:
            return
        game["previous"] = previous
        self._save_journal()
        if self.sys.set_priority(game["pid"], HIGH):
            game["priority"] = "Haute"
            self.log("ok", f"✓ {game['name']} : priorité « Haute ».")
        else:
            game["priority"] = "refusée"
            game["previous"] = None
            self.log("warn", f"{game['name']} : priorité inchangée, le jeu ou son anti-triche refuse.")
        self._save_journal()

    # ------------------------------------------------------------------ pendant la partie
    def _start_monitor(self):
        self._stop_monitor.clear()
        self._no_game_since = None
        self._monitor = threading.Thread(target=self._watch, daemon=True)
        self._monitor.start()

    def _watch(self):
        last = self.sys.system_times()
        full_since = {}
        while not self._stop_monitor.wait(2.0):
            try:
                last = self.tick(last, full_since)
            except Exception as error:  # la surveillance ne doit jamais faire tomber l'application
                self.log("warn", f"Surveillance de la partie : {error!r}")

    def tick(self, last, full_since):
        """Un passage de surveillance : mesures en direct, jeu au premier plan, relances, fin automatique."""
        with self._lock:
            if self.state != "active" or not self.journal:
                return last
            idle, total = self.sys.system_times()
            load = round(100 * (1 - (idle - last[0]) / max(1, total - last[1])), 1)
            avail, mem_total = self.sys.memory()
            procs, by_pid = self._snapshot()
            games = self.journal["games"]
            # jeu au premier plan : plein écran depuis au moins 4 secondes, ou lancé d'un dossier de jeux
            pid, full = self.sys.foreground()
            known = {g["pid"] for g in games}
            if pid and pid in by_pid and pid not in known:
                name = by_pid[pid][1]
                info = self.sys.info(pid)
                own = self._family(by_pid, self.sys.own_pid, down=True)
                eligible = info and pid not in own and name not in PROTECTED and name not in APP_BY_PROCESS \
                    and name not in NOT_GAMES
                by_dir = eligible and self._is_game(name, info["path"], True)
                if eligible and full:
                    full_since.setdefault(pid, time.monotonic())
                if eligible and (by_dir or (full and time.monotonic() - full_since[pid] >= 4)):
                    game = {"pid": pid, "created": info["created"], "name": name, "path": info["path"],
                            "priority": None, "previous": None}
                    games.append(game)
                    self.log("info", f"Jeu au premier plan : {name}.")
                    if self.journal["options"].get("priority"):
                        self._prioritize(game)
                    self._save_journal()
            # relances des applications d'arrière-plan fermées
            if self.journal["options"].get("guard"):
                shield = set()
                for g in games:
                    if g["pid"] in by_pid:
                        shield |= self._family(by_pid, g["pid"])
                for closed in self.journal["closed"]:
                    app = APP_BY_ID.get(closed["id"])
                    if not app or not app.guard or closed["state"] != "fermé":
                        continue
                    for p, _, name in procs:
                        if name in app.process and p not in shield:
                            created = self.sys.created(p)
                            if self.sys.terminate(p, created):
                                self.journal["guard"] += 1
                                self.log("info", f"{app.name} s'est relancé : refermé.")
                self._save_journal()
            # fin automatique : plus aucun jeu détecté depuis AUTO_END_DELAY secondes
            alive = [g for g in games if self.sys.alive(g["pid"], g["created"])]
            if games and not alive and self.journal["options"].get("autoend"):
                self._no_game_since = self._no_game_since or time.monotonic()
                if time.monotonic() - self._no_game_since >= AUTO_END_DELAY and self.on_auto_end:
                    self._stop_monitor.set()
                    self.on_auto_end()
            else:
                self._no_game_since = None
            self._live = {"avail": avail, "total": mem_total, "cpu": load, "processes": len(procs),
                          "game": alive[-1]["name"] if alive else None,
                          "gamePriority": alive[-1].get("priority") if alive else None, "guard": self.journal["guard"],
                          "elapsed": time.time() - self.journal["startedTs"]}
            self.emit("partie_live", **self._live)
            return idle, total

    # ------------------------------------------------------------------ fin
    def stop(self, progress=lambda *a: None, auto=False) -> dict:
        """Rétablit tout ce que le journal a noté, dans l'ordre inverse, sans toucher à ce que vous avez changé
        vous-même entre-temps."""
        self._stop_monitor.set()
        if self._monitor and self._monitor is not threading.current_thread():
            self._monitor.join(timeout=5)
        with self._lock:
            j = self.journal
            if not j:
                self.state = "idle"
                return {"ok": True, "summary": None}
            problems, done = [], []
            progress(0, 4, "Priorités et mode d'alimentation")
            for game in j.get("games", []):
                if game.get("previous") and self.sys.alive(game["pid"], game["created"]):
                    if self.sys.get_priority(game["pid"]) == HIGH:
                        self.sys.set_priority(game["pid"], game["previous"])
            power = j.get("power")
            if power:
                try:
                    active, _ = self.sys.power_active()
                    if active == power["applied"]:
                        self.sys.power_set(power["previous"])
                        done.append(f"Mode d'alimentation « {power['previousName']} »")
                except (OSError, subprocess.SubprocessError) as error:
                    problems.append(f"Mode d'alimentation : {error}")
            progress(1, 4, "Windows Update et indexation")
            updates = j.get("updates")
            if updates:
                problems += self._restore_updates(updates, done)
            for paused in j.get("paused", []):
                if paused.get("service"):
                    if self.sys.service_start(paused["service"]):
                        done.append(paused["label"])
                    else:
                        problems.append(f"{paused['label']} : le service n'a pas redémarré")
            progress(2, 4, "Réouverture des applications")
            reopened = self._reopen(j, problems)
            progress(3, 4, "Bilan")
            elapsed = time.time() - j.get("startedTs", time.time())
            closed = [c for c in j.get("closed", []) if c.get("state") == "fermé"]
            measures = j.get("measures") or {}
            self.last = {"ended": time.time(), "duration": elapsed, "durationText": duration_text(elapsed),
                         "closed": len(closed), "reopened": reopened, "restored": done, "problems": problems,
                         "memoryFreed": measures.get("memoryFreed"), "cpuFreed": measures.get("cpuFreed"),
                         "guard": j.get("guard", 0), "games": [g["name"] for g in j.get("games", [])],
                         "auto": auto, "interrupted": self.state == "interrupted"}
            self.prefs["last"] = self.last
            self._save_json(self.prefs_file, self.prefs)
            try:
                os.remove(self.journal_file)
            except OSError:
                pass
            self.journal = None
            self.state = "idle"
            self._live = None
            progress(4, 4, "Terminé")
            level = "warn" if problems else "ok"
            self.log(level, f"{'✓ ' if not problems else ''}{NOM} : partie terminée après {duration_text(elapsed)} : "
                            f"{len(done)} réglage(s) rétabli(s), {reopened} application(s) rouverte(s)"
                            + (f", {len(problems)} point(s) à vérifier." if problems else "."))
            return {"ok": not problems, "summary": self.last}

    def _restore_updates(self, updates, done) -> list:
        problems = []
        changed_by_user = False
        for name, written in updates["written"].items():
            current = self.sys.read_value(WU_KEY, name)
            if not current["exists"] or current.get("data") != written:
                changed_by_user = True
                continue
            original = updates["original"].get(name) or {"exists": False}
            try:
                if original["exists"]:
                    self.sys.write_value(WU_KEY, name, original["type"],
                                         data_from_json(original["type"], original["data"]))
                else:
                    self.sys.delete_value(WU_KEY, name)
            except OSError as error:
                problems.append(f"Windows Update : {error}")
        if not problems:
            done.append("Windows Update" + (" (dates modifiées entre-temps laissées telles quelles)"
                                            if changed_by_user else ""))
        return problems

    def _reopen(self, j, problems) -> int:
        if not j.get("options", {}).get("reopen"):
            return 0
        if abs((j.get("boot") or 0) - self.sys.boot_time()) > 2:  # Windows recale l'heure : une minute d'écart est possible
            j["notes"] = j.get("notes", []) + ["Le PC a redémarré depuis : les applications n'ont pas été rouvertes."]
            return 0
        running = {name for _, _, name in self.sys.processes()}
        items, names, wanted = [], [], []
        for c in j.get("closed", []):
            if c.get("state") != "fermé" or not c.get("reopen"):
                continue
            app = APP_BY_ID.get(c["id"])
            process = app.process if app else (c["id"].split(":", 1)[1],)
            if any(p in running for p in process):
                continue  # déjà rouverte par vous
            items.append({"aumid": c["aumid"]} if c.get("aumid") else
                         {"target": c["target"], "args": c.get("args", ""), "cwd": c.get("cwd", "")})
            names.append(c["name"])
            wanted.append(process)
        if not items:
            return 0
        try:
            self.sys.launch(self.links_dir, items)
        except (OSError, subprocess.SubprocessError) as error:
            problems.append(f"Réouverture : {error}")
            return 0
        missing = wanted
        for _ in range(40):  # dix secondes : une application peut être lente à s'ouvrir
            running = {name for _, _, name in self.sys.processes()}
            missing = [p for p in wanted if not any(x in running for x in p)]
            if not missing:
                break
            self.sleep(0.25)
        lost = [n for n, p in zip(names, wanted) if p in missing]
        if lost:
            problems.append(f"À rouvrir vous-même : {', '.join(lost)}")
        back = [n for n in names if n not in lost]
        if back:
            self.log("ok", "✓ Rouvert : " + ", ".join(back) + ".")
        return len(back)

    def live(self):
        return self._live
