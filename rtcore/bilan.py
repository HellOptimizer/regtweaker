# -*- coding: utf-8 -*-
"""Bilan de performance : ce qui freine réellement ce PC, mesuré sur la machine.

Chaque point renvoie un état (« ok », « warn » pour un frein probable, « info » pour un repère utile) et, quand
c'est possible, une action : activer un réglage du catalogue, changer de mode d'alimentation, ouvrir la bonne page
des Paramètres de Windows ou un guide. Rien n'est modifié ici : le bilan ne fait que lire.

Les relevés WMI passent par un seul appel PowerShell (CIM), lancé sans fenêtre, pour rester rapide.
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import socket
import subprocess
import time
import winreg
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from datetime import datetime

from . import externe, overlays
from .guides import GUIDE, GUIDES
from .registry import read_value
from .system import format_size

NO_WINDOW = 0x08000000
GAMEBAR = r"HKEY_CURRENT_USER\Software\Microsoft\GameBar"
GAME_MODE_VALUES = ("AutoGameModeEnabled", "AllowAutoGameMode")  # absentes = Mode Jeu actif (réglage par défaut)


def game_mode_off() -> bool:
    """Vrai si une valeur à 0 coupe le Mode Jeu (souvent laissée par un ancien logiciel d'optimisation)."""
    for name in GAME_MODE_VALUES:
        try:
            v = read_value(GAMEBAR, name)
        except OSError:
            continue
        if v["exists"] and str(v["data"]) == "0":
            return True
    return False

# modes d'alimentation fournis par Windows
HIGH = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
ULTIMATE = "e9a42b02-d5df-448d-aa00-03f14749eb61"
BALANCED = "381b4222-f694-41f0-9685-ff5bb260df2e"
SAVER = "a1841308-3541-4fab-bc81-f71556f20b4a"
BEST_PERFORMANCE = "ded574b5-45a0-4f42-8737-46345c09c238"  # « Meilleures performances » dans Paramètres > Alimentation


# ---------------------------------------------------------------------------- mode d'alimentation
def _powercfg(*args) -> str:
    out = subprocess.run([externe.tool("powercfg"), *args], capture_output=True, text=True, creationflags=NO_WINDOW,
                         encoding="oem", errors="replace", timeout=20)
    if out.returncode != 0:
        raise OSError((out.stderr or out.stdout).strip() or f"powercfg {' '.join(args)} a échoué")
    return out.stdout


def _guid(text: str) -> str | None:
    m = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", text)
    return m.group(1).lower() if m else None


def active_scheme() -> tuple[str | None, str]:
    """(GUID, nom affiché) du mode d'alimentation actif."""
    out = _powercfg("/getactivescheme")
    name = out.split("(", 1)[1].rsplit(")", 1)[0] if "(" in out else ""
    return _guid(out), name.strip()


def schemes() -> dict[str, str]:
    out = _powercfg("/list")
    found = {}
    for line in out.splitlines():
        g = _guid(line)
        if g:
            found[g] = line.split("(", 1)[1].rsplit(")", 1)[0].strip() if "(" in line else g
    return found


def on_battery_device() -> bool:
    """Portable (une batterie est présente) : on y préfère « Performances élevées » à « Performances optimales »."""
    class SPS(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_byte), ("BatteryFlag", ctypes.c_byte), ("BatteryLifePercent", ctypes.c_byte),
                    ("SystemStatusFlag", ctypes.c_byte), ("BatteryLifeTime", wintypes.DWORD), ("BatteryFullLifeTime", wintypes.DWORD)]
    s = SPS()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
        return False
    return (s.BatteryFlag & 0xFF) not in (128, 255)  # 128 : pas de batterie ; 255 : inconnu


def performance_scheme() -> tuple[str, str]:
    """Le mode le plus performant adapté au PC, créé s'il n'existe pas encore (copie du modèle de Windows)."""
    wanted = HIGH if on_battery_device() else ULTIMATE
    existing = schemes()
    # une copie déjà créée porte le nom du modèle : on la réutilise plutôt que d'en créer une de plus
    template_name = {HIGH: ("performances élevées", "high performance"),
                     ULTIMATE: ("performances optimales", "ultimate performance")}[wanted]
    for g, n in existing.items():
        if g == wanted or n.lower() in template_name:
            return g, n
    g = _guid(_powercfg("/duplicatescheme", wanted))
    if not g:
        raise OSError("impossible de créer le mode d'alimentation")
    return g, schemes().get(g, "Performances")


def set_scheme(guid: str):
    _powercfg("/setactive", guid)


def is_performance(guid: str | None, name: str) -> bool:
    return guid in (HIGH, ULTIMATE) or name.lower() in ("performances élevées", "performances optimales",
                                                         "high performance", "ultimate performance")


# ---------------------------------------------------------------------------- écran
class DEVMODE(ctypes.Structure):
    _fields_ = [("dmDeviceName", wintypes.WCHAR * 32), ("dmSpecVersion", wintypes.WORD), ("dmDriverVersion", wintypes.WORD),
                ("dmSize", wintypes.WORD), ("dmDriverExtra", wintypes.WORD), ("dmFields", wintypes.DWORD),
                ("dmPositionX", ctypes.c_long), ("dmPositionY", ctypes.c_long), ("dmDisplayOrientation", wintypes.DWORD),
                ("dmDisplayFixedOutput", wintypes.DWORD), ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short),
                ("dmYResolution", ctypes.c_short), ("dmTTOption", ctypes.c_short), ("dmCollate", ctypes.c_short),
                ("dmFormName", wintypes.WCHAR * 32), ("dmLogPixels", wintypes.WORD), ("dmBitsPerPel", wintypes.DWORD),
                ("dmPelsWidth", wintypes.DWORD), ("dmPelsHeight", wintypes.DWORD), ("dmDisplayFlags", wintypes.DWORD),
                ("dmDisplayFrequency", wintypes.DWORD), ("dmICMMethod", wintypes.DWORD), ("dmICMIntent", wintypes.DWORD),
                ("dmMediaType", wintypes.DWORD), ("dmDitherType", wintypes.DWORD), ("dmReserved1", wintypes.DWORD),
                ("dmReserved2", wintypes.DWORD), ("dmPanningWidth", wintypes.DWORD), ("dmPanningHeight", wintypes.DWORD)]


def refresh_rates(device=None) -> tuple[int, int, str]:
    """(fréquence actuelle, fréquence la plus haute proposée à la même résolution, « 2560 × 1440 ») d'un écran."""
    user32 = ctypes.windll.user32
    cur = DEVMODE()
    cur.dmSize = ctypes.sizeof(DEVMODE)
    if not user32.EnumDisplaySettingsW(device, -1, ctypes.byref(cur)):  # ENUM_CURRENT_SETTINGS
        return 0, 0, ""
    best, i, mode = cur.dmDisplayFrequency, 0, DEVMODE()
    mode.dmSize = ctypes.sizeof(DEVMODE)
    while user32.EnumDisplaySettingsW(device, i, ctypes.byref(mode)):
        if (mode.dmPelsWidth, mode.dmPelsHeight) == (cur.dmPelsWidth, cur.dmPelsHeight):
            best = max(best, mode.dmDisplayFrequency)
        i += 1
    return int(cur.dmDisplayFrequency), int(best), f"{cur.dmPelsWidth}\u00a0×\u00a0{cur.dmPelsHeight}"


# ---------------------------------------------------------------------------- WMI (un seul appel)
# Le processeur est mesuré sur une seconde (deux relevés de Get-Process) ; RegTweaker, son interface et PowerShell
# sont exclus du calcul, sinon le bilan mesurerait surtout son propre lancement.
_PS = r"""
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$before = @{}
Get-Process | ForEach-Object { $before[$_.Id] = $_.TotalProcessorTime.TotalMilliseconds }
$t0 = Get-Date
$m = Get-CimInstance Win32_PhysicalMemory | Select-Object Speed, ConfiguredClockSpeed, SMBIOSMemoryType, Capacity, DeviceLocator, BankLabel
$boot = Get-WinEvent -FilterHashtable @{LogName='Microsoft-Windows-Diagnostics-Performance/Operational'; Id=100} -MaxEvents 5 |
        ForEach-Object { $x = [xml]$_.ToXml(); [pscustomobject]@{ Date = $_.TimeCreated.ToString('yyyy-MM-dd')
          Ms = [int64](($x.Event.EventData.Data | Where-Object { $_.Name -eq 'BootTime' }).'#text') } }
$g = Get-CimInstance Win32_VideoController | Where-Object { $_.AdapterCompatibility -notmatch 'Microsoft' } |
     Select-Object Name, DriverVersion, @{n='DriverDate';e={ if ($_.DriverDate) { $_.DriverDate.ToString('yyyy-MM-dd') } }}
$d = Get-CimInstance -Namespace root\Microsoft\Windows\DeviceGuard -ClassName Win32_DeviceGuard |
     Select-Object SecurityServicesRunning, VirtualizationBasedSecurityStatus
$cs = Get-CimInstance Win32_ComputerSystem | Select-Object AutomaticManagedPagefile
$pf = Get-CimInstance Win32_PageFileUsage | Select-Object Name, AllocatedBaseSize
$os = Get-CimInstance Win32_OperatingSystem |
      Select-Object FreePhysicalMemory, TotalVisibleMemorySize, TotalVirtualMemorySize, FreeVirtualMemory
$part = Get-Partition -DriveLetter $env:SystemDrive.TrimEnd(':') | Select-Object -First 1
$disk = Get-PhysicalDisk | Where-Object { $_.DeviceId -eq [string]$part.DiskNumber } |
        Select-Object FriendlyName, MediaType, BusType, HealthStatus
$route = Get-NetRoute -DestinationPrefix 0.0.0.0/0 | Sort-Object { $_.RouteMetric + $_.InterfaceMetric } | Select-Object -First 1
$net = $null; $adv = @()
if ($route) {
  $na = Get-NetAdapter -InterfaceIndex $route.ifIndex
  $net = [pscustomobject]@{ Name = $na.InterfaceDescription; Media = [string]$na.PhysicalMediaType; Speed = $na.LinkSpeed }
  $adv = Get-NetAdapterAdvancedProperty -Name $na.Name -AllProperties |
         Where-Object { $_.RegistryKeyword -in @('*EEE', 'EEE', 'AdvancedEEE', 'EnableGreenEthernet', 'GigaLite',
                        'PowerSavingMode', '*InterruptModeration', '*FlowControl') } |
         Select-Object RegistryKeyword, DisplayName, @{n='Value';e={ ($_.RegistryValue -join ',') }}
}
$wait = 1000 - ((Get-Date) - $t0).TotalMilliseconds
if ($wait -gt 0) { Start-Sleep -Milliseconds $wait }
$elapsed = ((Get-Date) - $t0).TotalMilliseconds
$use = @{}
Get-Process | Where-Object { $_.ProcessName -notmatch '^(Idle|powershell|RegTweaker.*|msedgewebview2)$' } | ForEach-Object {
  if ($before.ContainsKey($_.Id)) { $use[$_.ProcessName] += $_.TotalProcessorTime.TotalMilliseconds - $before[$_.Id] }
}
$scale = $elapsed * [Environment]::ProcessorCount / 100
$top = $use.GetEnumerator() | Sort-Object Value -Descending | Select-Object -First 1
$cpu = [pscustomobject]@{ total = [math]::Round((($use.Values | Measure-Object -Sum).Sum) / $scale, 1)
                          top = $top.Key; topPct = [math]::Round($top.Value / $scale, 1) }
[pscustomobject]@{ memory = @($m); gpu = @($g); guard = $d; cs = $cs; pf = @($pf); os = $os; disk = $disk;
                   net = $net; adv = @($adv); cpu = $cpu; boot = @($boot) } | ConvertTo-Json -Depth 4 -Compress
"""


def wmi() -> dict:
    try:
        out = subprocess.run([externe.tool("powershell"), "-NoProfile", "-NonInteractive", "-Command", _PS], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW, timeout=60)
        return json.loads(out.stdout or "{}")
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}


def _list(value) -> list:
    """ConvertTo-Json donne un objet seul au lieu d'une liste d'un élément."""
    if value is None:
        return []
    return [v for v in (value if isinstance(value, list) else [value]) if isinstance(v, dict)]


def _run(args: list, timeout=15) -> str:
    out = subprocess.run(args, capture_output=True, text=True, encoding="oem", errors="replace",
                         creationflags=NO_WINDOW, timeout=timeout)
    return out.stdout if out.returncode == 0 else ""


# ---------------------------------------------------------------------------- carte graphique NVIDIA
def nvidia() -> dict:
    """Température, ralentissement thermique et Resizable BAR (BAR1 aussi grande que la mémoire vidéo = actif)."""
    exe = externe.tool("nvidia-smi")  # installé là par les pilotes NVIDIA depuis 2018
    if not os.path.exists(exe):
        return {}
    try:
        line = _run([exe, "--query-gpu=name,temperature.gpu,memory.total,clocks_throttle_reasons.hw_thermal_slowdown,"
                     "clocks_throttle_reasons.sw_thermal_slowdown,pcie.link.width.current,pcie.link.width.max",
                     "--format=csv,noheader,nounits"]).splitlines()
        name, temp, vram, hw, sw, width, width_max = [x.strip() for x in line[0].split(",")][:7]
        info = {"name": name, "temp": float(temp), "vram": int(float(vram)), "throttle": "Active" in (hw, sw),
                "lanes": int(width) if width.isdigit() else 0, "lanes_max": int(width_max) if width_max.isdigit() else 0}
        mem = _run([exe, "-q", "-d", "MEMORY"])
        m = re.search(r"BAR1 Memory Usage\s+Total\s*:\s*(\d+)\s*MiB", mem)
        info["bar1"] = int(m.group(1)) if m else None
        return info
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return {}


# ---------------------------------------------------------------------------- écran principal : quelle puce ?
class DISPLAY_DEVICE(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("DeviceName", wintypes.WCHAR * 32), ("DeviceString", wintypes.WCHAR * 128),
                ("StateFlags", wintypes.DWORD), ("DeviceID", wintypes.WCHAR * 128), ("DeviceKey", wintypes.WCHAR * 128)]


DISCRETE = re.compile(r"NVIDIA|Radeon\s*(\(TM\)\s*)?(RX|Pro|VII)|Arc\s*(\(TM\)\s*)?[AB]\d", re.I)


def screens() -> list:
    """Écrans allumés, le principal d'abord : [(fréquence actuelle, la plus haute, taille)]."""
    dev, i, found = DISPLAY_DEVICE(), 0, []
    dev.cb = ctypes.sizeof(DISPLAY_DEVICE)
    while ctypes.windll.user32.EnumDisplayDevicesW(None, i, ctypes.byref(dev), 0):
        if dev.StateFlags & 0x1:  # DISPLAY_DEVICE_ATTACHED_TO_DESKTOP
            found.append((not dev.StateFlags & 0x4, refresh_rates(dev.DeviceName)))
        i += 1
    return [rate for _, rate in sorted(found, key=lambda x: x[0]) if rate[0]]


def primary_adapter() -> str:
    """Nom de la puce graphique qui affiche l'écran principal."""
    dev, i = DISPLAY_DEVICE(), 0
    dev.cb = ctypes.sizeof(DISPLAY_DEVICE)
    while ctypes.windll.user32.EnumDisplayDevicesW(None, i, ctypes.byref(dev), 0):
        if dev.StateFlags & 0x4:  # DISPLAY_DEVICE_PRIMARY_DEVICE
            return dev.DeviceString
        i += 1
    return ""


# ---------------------------------------------------------------------------- réseau : la box, sans passer par Internet
class _ROUTE(ctypes.Structure):
    _fields_ = [(n, wintypes.DWORD) for n in ("dest", "mask", "policy", "next_hop", "if_index", "type", "proto", "age",
                                              "next_hop_as", "m1", "m2", "m3", "m4", "m5")]


class _ECHO(ctypes.Structure):
    _fields_ = [("address", ctypes.c_ulong), ("status", ctypes.c_ulong), ("rtt", ctypes.c_ulong),
                ("size", ctypes.c_ushort), ("reserved", ctypes.c_ushort), ("data", ctypes.c_void_p),
                ("ttl", ctypes.c_ubyte), ("tos", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("opt_size", ctypes.c_ubyte),
                ("opt_data", ctypes.c_void_p)]


def gateway() -> str | None:
    """Adresse de la box (passerelle de la route vers Internet), lue dans la table de routage : aucun paquet envoyé."""
    row = _ROUTE()
    dest = int.from_bytes(socket.inet_aton("1.1.1.1"), "little")
    if externe.dll("iphlpapi").GetBestRoute(wintypes.DWORD(dest), wintypes.DWORD(0), ctypes.byref(row)) != 0:
        return None
    hop = socket.inet_ntoa(row.next_hop.to_bytes(4, "little"))
    return None if hop == "0.0.0.0" else hop


def ping(address: str, count=20) -> list:
    """Temps de réponse en ms (None = perdu) de `count` échos ICMP vers `address`, un toutes les 50 ms."""
    icmp = externe.dll("iphlpapi")
    icmp.IcmpCreateFile.restype = wintypes.HANDLE
    icmp.IcmpSendEcho.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.WORD, ctypes.c_void_p,
                                  ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD]
    icmp.IcmpCloseHandle.argtypes = [wintypes.HANDLE]
    handle = icmp.IcmpCreateFile()
    if not handle or handle == wintypes.HANDLE(-1).value:
        return []
    data = b"RegTweaker-bilan"
    buf = ctypes.create_string_buffer(ctypes.sizeof(_ECHO) + len(data) + 8)
    ip = int.from_bytes(socket.inet_aton(address), "little")
    out = []
    try:
        for _ in range(count):
            n = icmp.IcmpSendEcho(handle, ip, data, len(data), None, buf, len(buf), 1000)
            reply = _ECHO.from_buffer_copy(buf)
            out.append(reply.rtt if n and reply.status == 0 else None)
            time.sleep(0.05)
    finally:
        icmp.IcmpCloseHandle(handle)
    return out


# ---------------------------------------------------------------------------- mémoire : combien de canaux
def memory_channels(sticks: list) -> tuple[int, int] | None:
    """(barrettes, canaux occupés) d'un PC à barrettes DDR4 ou DDR5 ; None pour une mémoire soudée ou illisible. Les
    cartes mères nomment leurs emplacements « DIMM_A2 », « ChannelB-DIMM1 », « P0 CHANNEL A »… La lettre est le canal."""
    kinds = {int(m.get("SMBIOSMemoryType") or 0) for m in sticks}
    if not sticks or not kinds <= {26, 34}:  # DDR4, DDR5
        return None
    letters = set()
    for m in sticks:
        text = f"{m.get('BankLabel') or ''} {m.get('DeviceLocator') or ''}".upper()
        found = re.search(r"(?:CHANNEL|CHAN|CH)[\s_-]*([A-H])(?![A-Z])", text) or re.search(r"DIMM[\s_-]*([A-H])[\s_-]*\d?(?![A-Z])", text)
        if not found:
            return len(sticks), 0  # nombre de canaux inconnu
        letters.add(found.group(1))
    return len(sticks), len(letters)


# ---------------------------------------------------------------------------- version de Windows
# Fin des mises à jour pour les éditions Famille et Professionnel (page « Windows 11 Home and Pro » de Microsoft)
WINDOWS_ENDS = {"21H2": "2023-10-10", "22H2": "2024-10-08", "23H2": "2025-11-11", "24H2": "2026-10-13",
                "25H2": "2027-10-12", "26H1": "2028-03-14", "26H2": "2028-10-10"}


def windows_support(today=None) -> tuple[str, str, int] | None:
    """(version, fin des mises à jour, jours restants) de ce Windows 11 ; None si Microsoft suit un autre calendrier."""
    key = r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows NT\CurrentVersion"
    version, edition = str(_reg(key, "DisplayVersion") or ""), str(_reg(key, "EditionID") or "").lower()
    build = str(_reg(key, "CurrentBuild") or "0")
    end = WINDOWS_ENDS.get(version)
    if not end or not build.isdigit() or int(build) < 22000 or not edition.startswith(("core", "professional")):
        return None
    last = datetime.fromisoformat(end)
    return version, f"{last:%d/%m/%Y}", (last - (today or datetime.now())).days


# ---------------------------------------------------------------------------- petites lectures du registre et du disque
def _reg(key: str, name: str):
    try:
        v = read_value(key, name)
        return v["data"] if v["exists"] else None
    except OSError:
        return None


def _key_exists(path: str) -> bool:
    root, _, sub = path.partition("\\")
    hive = {"HKEY_LOCAL_MACHINE": winreg.HKEY_LOCAL_MACHINE, "HKEY_CURRENT_USER": winreg.HKEY_CURRENT_USER}[root]
    try:
        winreg.CloseKey(winreg.OpenKey(hive, sub, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY))
        return True
    except OSError:
        return False


def other_drives(system: str) -> list:
    """Disques fixes autres que celui de Windows : [(lettre, octets libres, octets au total)]."""
    mask, found = ctypes.windll.kernel32.GetLogicalDrives(), []
    for i in range(26):
        root = f"{chr(65 + i)}:\\"
        if not mask & (1 << i) or root.upper() == system.upper() or ctypes.windll.kernel32.GetDriveTypeW(root) != 3:  # fixe
            continue
        try:
            usage = shutil.disk_usage(root)
        except OSError:
            continue
        if usage.total > 20 * 1024 ** 3:  # les petites partitions de récupération n'apprennent rien
            found.append((root[:2], usage.free, usage.total))
    return found


def reboot_pending() -> bool:
    """Une mise à jour attend un redémarrage pour se terminer."""
    return (_key_exists(r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired")
            or _key_exists(r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending"))


def recent_crashes(days=30) -> tuple[int, datetime | None] | None:
    """(écrans bleus des `days` derniers jours, date du dernier), d'après les minidumps ; None si le dossier est illisible."""
    folder = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Minidump")
    try:
        dates = [datetime.fromtimestamp(e.stat().st_mtime) for e in os.scandir(folder) if e.name.lower().endswith(".dmp")]
    except FileNotFoundError:
        return 0, None
    except OSError:
        return None
    recent = [d for d in dates if (datetime.now() - d).days < days]
    return len(recent), max(dates) if dates else None


def tpm_state() -> str | None:
    """Version du TPM actif (« 2.0 »), ou None. tpmtool répond sans droits administrateur, contrairement à WMI qui
    attend plusieurs secondes avant de refuser ; ses libellés sont traduits, on n'y lit que le numéro de version."""
    try:
        for line in _run(["tpmtool", "getdeviceinformation"]).splitlines():
            m = re.search(r"TPM[^:]*:\s*(\d\.\d+)\s*$", line)
            if m:
                return m.group(1)
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def power_overlay() -> str | None:
    """Mode choisi dans Paramètres > Alimentation (« Meilleures performances »…), qui s'ajoute au mode « Équilibré »."""
    v = _reg(r"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes", "ActiveOverlayAcPowerScheme")
    return str(v).lower() if v else None


# ---------------------------------------------------------------------------- le bilan
# Chaque point renvoie au guide de helloptimizer.fr qui l'explique : le bilan reprend leurs vérifications mesurables.
OVERLAYS = "Overlays en jeu"
GROUPS = ["Processeur et mémoire", "Carte graphique et écran", "Windows et jeux", OVERLAYS, "Stockage et stabilité",
          "Réseau"]


def _item(id_, group, title, state, detail, action=None, fix=None, reading="", guide=None):
    """`reading` : la valeur relevée, courte (« 300 Hz », « 12 % ») ; `guide` : le guide du site qui explique ce point."""
    link = {"url": GUIDE + guide, "title": GUIDES[guide]} if guide else None
    return {"id": id_, "group": group, "title": title, "state": state, "detail": detail, "action": action, "fix": fix,
            "reading": reading, "guide": link}


def _guide_action(slug, label):
    return {"type": "guide", "url": GUIDE + slug, "label": label}


def _pct(x: float) -> str:
    return f"{x * 100:.0f}\u00a0%"


def _tweak_line(out, statuses, group, tid, title, guide, ok_text, warn_text, ok_reading, warn_reading, state="warn",
                label="Activer"):
    """Point qui correspond à un réglage du catalogue : « Activer » ouvre ce réglage, « Tout corriger » l'applique."""
    st = statuses.get(tid)
    if st == "on":
        out.append(_item(tid, group, title, "ok", ok_text, reading=ok_reading, guide=guide))
    elif st in ("off", "partial"):
        out.append(_item(tid, group, title, state, warn_text, {"type": "tweak", "id": tid, "label": label},
                         tid if state == "warn" else None, warn_reading, guide))


OUVRIR = {"steam": "Paramètres Steam", "rtss": "Ouvrir RivaTuner", "geforce_experience": "Ouvrir GeForce Experience"}
CONSEIL = "Discord, EA et Ubisoft conseillent de couper un overlay quand un jeu saccade, plante ou ne se lance pas."


def _overlay_lines(out, statuses):
    """Overlays en jeu : la Game Bar (son enregistrement se coupe ici), puis chaque logiciel d'overlay installé, avec
    l'endroit où le couper, un bouton qui ouvre l'application et la page d'aide de l'éditeur."""
    G = OVERLAYS
    if overlays.game_bar_installed():
        _tweak_line(out, statuses, G, "game_dvr", "Xbox Game Bar", "fps-instables-pc",
                    "Son enregistrement en arrière-plan est coupé. Win+G l'ouvre encore par-dessus le jeu.",
                    "Elle enregistre vos parties en arrière-plan, ce qui coûte des images par seconde. Win+G l'ouvre "
                    "par-dessus le jeu.", "Arrêt", "Marche", label="Couper l'enregistrement")
    else:
        _tweak_line(out, statuses, G, "game_dvr", "Enregistrement en arrière-plan", "fps-instables-pc", "Désactivé.",
                    "La Xbox Game Bar enregistre vos parties en permanence, ce qui coûte des images par seconde.", "Arrêt",
                    "Marche", label="Couper")
    try:
        found = overlays.detect()
    except OSError:
        found = []
    if not found:
        out.append(_item("overlays", G, "Autres overlays", "ok", "Aucun logiciel d'overlay installé en dehors de Windows "
                         "(Steam, Discord, NVIDIA, AMD, RivaTuner, EA app, Ubisoft Connect…).", reading="Aucun"))
        return
    ouverts = [f["name"] for f in found if f["open"]]
    if len(ouverts) >= 2:
        out.append(_item("overlays", G, "Overlays ouverts", "warn",
                         f"{len(ouverts)} logiciels capables d'afficher un overlay sont ouverts en même temps : "
                         f"{', '.join(ouverts)}. Ils peuvent se gêner dans le même jeu. " + CONSEIL,
                         reading=f"{len(ouverts)} ouverts", guide="jeu-plante-crash-pc"))
    else:
        n = len(found)
        out.append(_item("overlays", G, "Overlays installés", "info",
                         f"{', '.join(f['name'] for f in found)} : chacun peut s'afficher par-dessus vos jeux. " + CONSEIL,
                         reading=f"{n} installé{'s' if n > 1 else ''}", guide="jeu-plante-crash-pc"))
    for f in found:
        o = overlays.BY_ID[f["id"]]
        action = {"type": "overlay", "id": o.id, "label": OUVRIR.get(o.id, "Ouvrir " + o.name)} if f["target"] else None
        item = _item("overlay-" + o.id, G, o.name, "info", o.where, action, reading="Ouvert" if f["open"] else "Installé",
                     guide="discord-overlay-acceleration-materielle-performances" if o.id == "discord" else None)
        if o.help:
            item["help"] = {"label": "Aide de " + o.name}  # l'adresse reste dans overlays.HELP : l'interface n'envoie que l'id
        out.append(item)


def checks(statuses: dict, startup_count: int | None, leftovers: int | None = None) -> list:
    """Les points du bilan, groupés par thème. `statuses` : état des réglages du catalogue ; `leftovers` : nombre de
    réglages gênants trouvés par la page Réparer."""
    with ThreadPoolExecutor(max_workers=4) as pool:  # les mesures lentes en parallèle (environ cinq secondes)
        f_wmi, f_nv, f_tpm = pool.submit(wmi), pool.submit(nvidia), pool.submit(tpm_state)
        gw = gateway()
        f_ping = pool.submit(ping, gw) if gw else None
        w, nv, tpm = f_wmi.result(), f_nv.result(), f_tpm.result()
        pings = f_ping.result() if f_ping else []
    laptop = on_battery_device()
    out = []
    CPU, GPU, WIN, _, DISK, NET = GROUPS

    # ---- processeur et mémoire
    try:
        guid, name = active_scheme()
        overlay = power_overlay()
        if is_performance(guid, name):
            out.append(_item("power", CPU, "Mode d'alimentation", "ok", f"« {name} » : le processeur monte en fréquence sans délai.",
                             reading="Performances", guide="mode-alimentation-performances-windows-11"))
        elif guid == BALANCED and overlay == BEST_PERFORMANCE:
            out.append(_item("power", CPU, "Mode d'alimentation", "ok", "« Équilibré » avec « Meilleures performances » "
                             "dans les Paramètres : le réglage conseillé pour jouer sur secteur.", reading="Meilleures perf.",
                             guide="mode-alimentation-performances-windows-11"))
        else:
            out.append(_item("power", CPU, "Mode d'alimentation", "warn",
                             f"« {name or 'inconnu'} » : Windows retarde la montée en fréquence du processeur pour "
                             "économiser l'énergie." + (" Sur un portable, l'écart est important : à utiliser branché." if laptop else
                                                        " Sur un PC fixe récent, l'écart est souvent faible, mais réel dans les jeux limités par le processeur."),
                             {"type": "power", "label": "Passer en Performances"}, "power", "Économie",
                             "mode-alimentation-performances-windows-11"))
    except (OSError, subprocess.SubprocessError, IndexError):
        out.append(_item("power", CPU, "Mode d'alimentation", "info", "Mode d'alimentation illisible sur ce PC.", reading="?"))

    cpu = w.get("cpu") or {}
    if isinstance(cpu.get("total"), (int, float)):
        total, top, top_pct = cpu["total"], cpu.get("top") or "", cpu.get("topPct") or 0
        if total >= 30 and top_pct >= 15:
            out.append(_item("cpu", CPU, "Processeur au repos", "warn",
                             f"{total:.0f} % d'utilisation sans jeu lancé, dont {top_pct:.0f} % pour « {top} ». "
                             "Ce temps de calcul manque ensuite au jeu : vérifiez ce que fait ce programme.",
                             _guide_action("cpu-100-pourcent-windows", "Trouver la cause"), reading=f"{total:.0f}\u00a0%",
                             guide="cpu-100-pourcent-windows"))
        else:
            out.append(_item("cpu", CPU, "Processeur au repos", "ok",
                             f"{total:.0f} % d'utilisation, mesurée sur une seconde"
                             + (f" (le plus actif : « {top} »)." if top and top_pct >= 2 else "."),
                             reading=f"{total:.0f}\u00a0%", guide="cpu-100-pourcent-windows"))

    mem = _list(w.get("memory"))
    total_ram = sum(int(m.get("Capacity") or 0) for m in mem)
    if mem:
        speed = max(int(m.get("ConfiguredClockSpeed") or m.get("Speed") or 0) for m in mem)
        kind = {26: "DDR4", 34: "DDR5"}.get(int(mem[0].get("SMBIOSMemoryType") or 0), "")
        base = {"DDR4": 2666, "DDR5": 4800}.get(kind)
        size = format_size(total_ram) if total_ram else ""
        if base and speed and speed <= base:
            out.append(_item("ram", CPU, "Vitesse de la mémoire", "warn",
                             f"{size} de {kind} à {speed} MT/s : c'est la vitesse de base, le profil XMP ou EXPO de vos "
                             "barrettes n'est probablement pas activé dans le BIOS.",
                             _guide_action("activer-xmp-expo-ram", "Activer XMP ou EXPO"), reading=f"{speed} MT/s",
                             guide="activer-xmp-expo-ram"))
        elif speed:
            out.append(_item("ram", CPU, "Vitesse de la mémoire", "ok", f"{size} {kind} à {speed} MT/s.".replace("  ", " "),
                             reading=f"{speed} MT/s", guide="activer-xmp-expo-ram"))

    channels = memory_channels(mem)
    if channels:
        sticks, used = channels
        one = sticks == 1
        if one or used == 1:
            out.append(_item("ram-channel", CPU, "Double canal", "warn",
                             ("Une seule barrette : la mémoire travaille sur un seul canal, deux fois moins rapide. Une deuxième "
                              "barrette identique est souvent le gain le moins cher en jeu." if one else
                              f"Vos {sticks} barrettes sont sur le même canal : déplacez-les dans les emplacements indiqués par le "
                              "manuel de la carte mère, en général A2 et B2."),
                             _guide_action("16-go-ram-suffisant-pour-jouer", "Vérifier mes barrettes"),
                             reading="1 barrette" if one else "1 canal", guide="16-go-ram-suffisant-pour-jouer"))
        elif used:
            out.append(_item("ram-channel", CPU, "Double canal", "ok", f"{sticks} barrettes sur {used} canaux.",
                             reading=f"{used} canaux", guide="16-go-ram-suffisant-pour-jouer"))

    osd = w.get("os") or {}
    try:
        free_kb, total_kb = int(osd["FreePhysicalMemory"]), int(osd["TotalVisibleMemorySize"])
        commit_total, commit_free = int(osd["TotalVirtualMemorySize"]), int(osd["FreeVirtualMemory"])
    except (KeyError, TypeError, ValueError):
        free_kb = total_kb = commit_total = commit_free = 0
    if total_kb:
        free = free_kb / total_kb
        small = total_ram and total_ram < 15.5 * 1024 ** 3
        if free < 0.10:
            out.append(_item("ram-free", CPU, "Mémoire disponible", "warn",
                             f"Il ne reste que {format_size(free_kb * 1024)} disponibles : Windows va puiser dans le disque "
                             "pendant les jeux. Fermez les applications lourdes ou cherchez ce qui occupe la mémoire.",
                             _guide_action("windows-11-ram-elevee-au-repos", "Ce qui occupe la mémoire"),
                             reading=format_size(free_kb * 1024), guide="windows-11-ram-elevee-au-repos"))
        else:
            out.append(_item("ram-free", CPU, "Mémoire disponible", "info" if small else "ok",
                             f"{format_size(free_kb * 1024)} disponibles sur {format_size(total_kb * 1024)}."
                             + (" Beaucoup de jeux récents demandent 16 Go : fermez les applications inutiles avant de jouer."
                                if small else ""),
                             reading=format_size(free_kb * 1024), guide="windows-11-ram-elevee-au-repos"))

    pf = _list(w.get("pf"))
    auto = (w.get("cs") or {}).get("AutomaticManagedPagefile")
    commit = 1 - commit_free / commit_total if commit_total else 0
    if not pf and auto is False:
        out.append(_item("pagefile", CPU, "Mémoire virtuelle", "warn",
                         "Désactivée : un jeu qui dépasse la mémoire vive plante au lieu de ralentir. Repassez-la en "
                         "« Gestion automatique ».", {"type": "open", "uri": "ms-settings:about", "label": "Paramètres système"},
                         reading="Arrêt", guide="memoire-virtuelle-windows-11"))
    elif commit > 0.9:
        out.append(_item("pagefile", CPU, "Mémoire virtuelle", "warn",
                         f"{_pct(commit)} de la mémoire engagée : au-delà, les applications plantent. "
                         + ("Elle est en taille fixe : repassez-la en « Gestion automatique »." if auto is False else
                            "Fermez des applications."), reading=_pct(commit), guide="memoire-virtuelle-windows-11"))
    elif auto is False:
        size = sum(int(p.get("AllocatedBaseSize") or 0) for p in pf)
        out.append(_item("pagefile", CPU, "Mémoire virtuelle", "info",
                         f"Taille fixée à la main ({size} Mo). La gestion automatique convient presque toujours mieux.",
                         reading="Manuelle", guide="memoire-virtuelle-windows-11"))
    elif auto:
        out.append(_item("pagefile", CPU, "Mémoire virtuelle", "ok", "Gestion automatique : le réglage conseillé.",
                         reading="Auto", guide="memoire-virtuelle-windows-11"))

    guard = w.get("guard") or {}
    running = guard.get("SecurityServicesRunning") or []
    running = running if isinstance(running, list) else [running]
    if 2 in [int(x) for x in running if str(x).isdigit()]:
        out.append(_item("vbs", CPU, "Intégrité de la mémoire", "warn",
                         "Active : elle protège Windows mais peut coûter des images par seconde dans certains jeux. "
                         "À désactiver seulement sur un PC de jeu, en connaissance de cause.",
                         {"type": "tweak", "id": "vbs_off", "label": "Voir le réglage"}, reading="Marche",
                         guide="integrite-memoire-vbs-jeux"))
    elif guard:
        out.append(_item("vbs", CPU, "Intégrité de la mémoire", "ok", "Désactivée : aucun coût sur les jeux.",
                         reading="Arrêt", guide="integrite-memoire-vbs-jeux"))

    # ---- carte graphique et écran
    gpus = [g for g in _list(w.get("gpu")) if g.get("Name")]
    discrete = [g for g in gpus if DISCRETE.search(g["Name"])]
    primary = primary_adapter()
    if discrete and primary:
        if DISCRETE.search(primary):
            out.append(_item("display-gpu", GPU, "Branchement de l'écran", "ok", f"L'écran principal est affiché par « {primary} ».",
                             reading="Carte graphique", guide="gpu-sous-utilise"))
        elif laptop:
            out.append(_item("display-gpu", GPU, "Branchement de l'écran", "info",
                             f"Portable : l'écran passe par « {primary} » et Windows confie les jeux à « {discrete[0]['Name']} ». "
                             "Vérifiez le choix de la puce dans Paramètres > Affichage > Graphiques.",
                             {"type": "open", "uri": "ms-settings:display-advancedgraphics", "label": "Choisir la puce"},
                             reading="Puce intégrée", guide="gpu-sous-utilise"))
        else:
            out.append(_item("display-gpu", GPU, "Branchement de l'écran", "warn",
                             f"L'écran principal est affiché par « {primary} », la puce du processeur, et non par "
                             f"« {discrete[0]['Name']} » : le câble est sans doute branché sur la carte mère. "
                             "Branchez-le sur une sortie de la carte graphique.",
                             _guide_action("ecran-144hz-bloque-60hz", "Câble et prise"), reading="Carte mère",
                             guide="ecran-144hz-bloque-60hz"))

    shown = screens()
    cur, best = shown[0][:2] if shown else refresh_rates()[:2]
    for number, (now, top, size) in enumerate(shown[1:], start=2):
        if now < top:
            out.append(_item(f"display-{number}", GPU, f"Fréquence de l'écran {number}", "info",
                             f"Votre écran {number} ({size}) tourne à {now} Hz et peut afficher {top} Hz.",
                             {"type": "open", "uri": "ms-settings:display-advanced", "label": "Ouvrir l'affichage avancé"},
                             reading=f"{now} Hz", guide="ecran-144hz-bloque-60hz"))
    if cur and best and cur < best:
        out.append(_item("display", GPU, "Fréquence de l'écran", "warn",
                         f"L'écran tourne à {cur} Hz alors qu'il peut afficher {best} Hz : vous voyez moins d'images que "
                         "votre carte graphique n'en calcule.",
                         {"type": "open", "uri": "ms-settings:display-advanced", "label": "Ouvrir l'affichage avancé"},
                         reading=f"{cur} Hz", guide="ecran-144hz-bloque-60hz"))
    elif cur:
        out.append(_item("display", GPU, "Fréquence de l'écran", "ok", f"{cur} Hz, la fréquence la plus haute proposée.",
                         reading=f"{cur} Hz", guide="ecran-144hz-bloque-60hz"))

    if nv:
        if nv["throttle"] or nv["temp"] >= 85:
            out.append(_item("gpu-temp", GPU, "Température de la carte graphique", "warn",
                             f"{nv['temp']:.0f} °C" + (" et ralentissement thermique en cours" if nv["throttle"] else "")
                             + " alors que le PC est au repos : vérifiez la ventilation et la poussière.",
                             _guide_action("temperature-cpu-gpu-normale", "Repères de température"),
                             reading=f"{nv['temp']:.0f} °C", guide="temperature-cpu-gpu-normale"))
        else:
            out.append(_item("gpu-temp", GPU, "Température de la carte graphique", "ok",
                             f"{nv['temp']:.0f} °C au repos, sans ralentissement thermique.",
                             reading=f"{nv['temp']:.0f} °C", guide="temperature-cpu-gpu-normale"))
        lanes, lanes_max = nv.get("lanes") or 0, nv.get("lanes_max") or 0
        if lanes and lanes_max:
            if lanes <= lanes_max // 4 and not laptop:
                out.append(_item("pcie", GPU, "Emplacement de la carte graphique", "warn",
                                 f"La carte communique sur {lanes} lignes PCIe au lieu de {lanes_max} : elle est sans doute dans le "
                                 "mauvais emplacement. Placez-la dans celui qui est le plus proche du processeur.",
                                 _guide_action("gpu-sous-utilise", "Vérifier le branchement"), reading=f"x{lanes}",
                                 guide="gpu-sous-utilise"))
            elif lanes < lanes_max:
                out.append(_item("pcie", GPU, "Emplacement de la carte graphique", "info",
                                 f"{lanes} lignes PCIe sur {lanes_max} possibles : un autre emplacement occupé (SSD, carte) ou le "
                                 "processeur peut partager ces lignes. L'écart en jeu est faible.", reading=f"x{lanes}",
                                 guide="gpu-sous-utilise"))
            else:
                out.append(_item("pcie", GPU, "Emplacement de la carte graphique", "ok",
                                 f"{lanes} lignes PCIe, le maximum de la carte.", reading=f"x{lanes}", guide="gpu-sous-utilise"))
        if nv.get("bar1"):
            if nv["bar1"] >= 0.9 * nv["vram"]:
                out.append(_item("rebar", GPU, "Resizable BAR", "ok", "Actif : le processeur accède à toute la mémoire "
                                 "de la carte graphique ; le pilote l'utilise jeu par jeu.", reading="Marche",
                                 guide="resizable-bar-smart-access-memory"))
            elif nv["bar1"] <= 256:
                out.append(_item("rebar", GPU, "Resizable BAR", "warn",
                                 "Inactif : à activer dans le BIOS (Above 4G Decoding puis Re-Size BAR), si Windows est "
                                 "installé en mode UEFI. Le gain va de nul à quelques pour cent selon le jeu.",
                                 _guide_action("resizable-bar-smart-access-memory", "Activer Resizable BAR"),
                                 reading="Arrêt", guide="resizable-bar-smart-access-memory"))
    elif any("Radeon" in g["Name"] for g in discrete):
        out.append(_item("rebar", GPU, "Smart Access Memory", "info", "Vérifiez son état dans AMD Software, onglet "
                         "Performances > Réglages : l'option s'active dans le BIOS.", reading="À vérifier",
                         guide="resizable-bar-smart-access-memory"))

    for g in discrete[:1] or gpus[:1]:
        try:
            age = (datetime.now() - datetime.strptime(g.get("DriverDate") or "", "%Y-%m-%d")).days
        except ValueError:
            age = None
        if age is not None and age > 180:
            out.append(_item("driver", GPU, "Pilote graphique", "warn",
                             f"{g['Name']} : pilote daté d'il y a {age // 30} mois. Les pilotes récents corrigent souvent "
                             "des saccades dans les jeux récents.",
                             _guide_action("desinstaller-pilote-graphique-ddu", "Mettre à jour proprement"),
                             reading=f"{age // 30} mois", guide="desinstaller-pilote-graphique-ddu"))
        else:
            out.append(_item("driver", GPU, "Pilote graphique", "ok", f"{g['Name']}, pilote {g.get('DriverVersion', '')}.",
                             reading=("Récent" if age < 60 else f"{age // 30} mois") if age is not None else "",
                             guide="desinstaller-pilote-graphique-ddu"))

    _tweak_line(out, statuses, GPU, "hags", "Planification GPU accélérée", "planification-gpu-acceleree-materiel",
                "Activée.", "Désactivée : nécessaire pour la génération d'images DLSS. Effet variable sur la latence.",
                "Marche", "Arrêt")

    wo = statuses.get("windowed_games")
    if wo == "on":
        out.append(_item("windowed", GPU, "Optimisations des jeux fenêtrés", "ok", "Activées pour les jeux DirectX 10 et 11 "
                         "en fenêtre ou sans bordure.", reading="Marche", guide="windows-11-jeux-fenetres"))
    elif wo:
        out.append(_item("windowed", GPU, "Optimisations des jeux fenêtrés", "info",
                         "Elles peuvent réduire la latence des jeux DirectX 10 et 11 en fenêtre ou sans bordure : à essayer, puis "
                         "comparer.", {"type": "tweak", "id": "windowed_games", "label": "Voir le réglage"},
                         reading="Arrêt", guide="windows-11-jeux-fenetres"))

    # ---- Windows et jeux
    support = windows_support()
    if support:
        version, end, days = support
        if days < 0:
            out.append(_item("windows", WIN, "Version de Windows", "warn",
                             f"Windows 11 {version} ne reçoit plus de correctifs de sécurité depuis le {end} (éditions Famille et "
                             "Professionnel). Installez la version suivante depuis Windows Update : elle est gratuite.",
                             {"type": "open", "uri": "ms-settings:windowsupdate", "label": "Ouvrir Windows Update"}, reading=version,
                             guide="windows-update-bloque-windows-11"))
        elif days < 90:
            out.append(_item("windows", WIN, "Version de Windows", "info",
                             f"Windows 11 {version} ne recevra plus de correctifs après le {end}.",
                             {"type": "open", "uri": "ms-settings:windowsupdate", "label": "Ouvrir Windows Update"}, reading=version,
                             guide="windows-update-bloque-windows-11"))
        else:
            out.append(_item("windows", WIN, "Version de Windows", "ok",
                             f"Windows 11 {version}, suivi par Microsoft jusqu'au {end}.", reading=version,
                             guide="windows-update-bloque-windows-11"))
    if leftovers:
        out.append(_item("leftovers", WIN, "Réglages à réparer", "warn",
                         f"{leftovers} réglage{'s' if leftovers > 1 else ''} gêne{'nt' if leftovers > 1 else ''} Windows ou sa sécurité : un "
                         "ancien logiciel d'optimisation, un tutoriel ou un choix passé a pu les laisser.",
                         {"type": "page", "page": "repair", "label": "Voir et réparer"}, reading=str(leftovers)))
    elif leftovers == 0:
        out.append(_item("leftovers", WIN, "Réglages à réparer", "ok", "Aucun réglage gênant trouvé.",
                         reading="Aucun"))
    if game_mode_off():
        out.append(_item("game_mode", WIN, "Mode Jeu", "warn", "Désactivé : Windows ne donne plus la priorité au jeu en cours "
                         "et peut installer des mises à jour pendant que vous jouez.",
                         {"type": "fix", "label": "Réactiver"}, "game_mode", "Arrêt", "mode-jeu-windows-11"))
    else:
        out.append(_item("game_mode", WIN, "Mode Jeu", "ok", "Actif : Windows donne la priorité au jeu en cours.",
                         reading="Marche", guide="mode-jeu-windows-11"))
    _tweak_line(out, statuses, WIN, "edge_background", "Edge en arrière-plan", "desinstaller-edge",
                "Edge ne se précharge plus au démarrage et se ferme vraiment.",
                "Edge se précharge au démarrage et reste ouvert après sa fermeture.", "Arrêt", "Marche",
                state="info", label="Voir le réglage")

    sb = _reg(r"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Control\SecureBoot\State", "UEFISecureBootEnabled")
    sb_on, tpm_ok = str(sb) == "1", bool(tpm) and tpm.startswith("2")
    if sb_on and tpm_ok:
        out.append(_item("anticheat", WIN, "Secure Boot et TPM 2.0", "ok", "Actifs : rien ne bloque les anti-triche de "
                         "Battlefield 6, Call of Duty ou Valorant.", reading="Marche", guide="activer-secure-boot-tpm-2-0"))
    else:
        missing = [x for x, ok in (("le démarrage sécurisé (Secure Boot)", sb_on), ("le TPM 2.0", tpm_ok)) if not ok]
        out.append(_item("anticheat", WIN, "Secure Boot et TPM 2.0", "warn",
                         f"Il manque {' et '.join(missing)} : Battlefield 6, Call of Duty et Valorant refusent de se lancer. "
                         "Ils s'activent dans l'UEFI, dans un ordre précis.",
                         _guide_action("activer-secure-boot-tpm-2-0", "Activer pas à pas"),
                         reading="Secure Boot coupé" if tpm_ok else "TPM inactif" if sb_on else "Arrêt",
                         guide="activer-secure-boot-tpm-2-0"))

    _overlay_lines(out, statuses)

    # ---- stockage et stabilité
    drive = (os.environ.get("SystemDrive") or "C:") + "\\"
    try:
        du = shutil.disk_usage(drive)
        free = du.free / du.total
        if free < 0.15:
            out.append(_item("disk", DISK, "Place sur le disque système", "warn",
                             f"Il reste {format_size(du.free)} ({_pct(free)}) : sous 15 %, Windows et les jeux ralentissent.",
                             {"type": "page", "page": "cleanup", "label": "Nettoyer"}, reading=_pct(free),
                             guide="liberer-espace-disque-windows-11"))
        else:
            out.append(_item("disk", DISK, "Place sur le disque système", "ok", f"{format_size(du.free)} libres ({_pct(free)}).",
                             reading=_pct(free), guide="liberer-espace-disque-windows-11"))
    except OSError:
        pass

    for letter, free_bytes, total_bytes in other_drives(drive):
        if free_bytes / total_bytes < 0.10:
            out.append(_item("disk-" + letter[0].lower(), DISK, f"Place sur le disque {letter}", "warn",
                             f"Il reste {format_size(free_bytes)} ({_pct(free_bytes / total_bytes)}) : les mises à jour des jeux demandent "
                             "souvent autant de place que le jeu lui-même, et un SSD presque plein ralentit.",
                             reading=_pct(free_bytes / total_bytes), guide="liberer-espace-disque-windows-11"))

    disk = w.get("disk") or {}
    if disk.get("MediaType"):
        kind = {"HDD": "Disque dur", "SSD": "SSD"}.get(disk["MediaType"], disk.get("BusType") or "Disque")
        if disk["MediaType"] == "SSD" and disk.get("BusType") == "NVMe":
            kind = "SSD NVMe"
        health = disk.get("HealthStatus") or ""
        if health and health != "Healthy":
            out.append(_item("disk-health", DISK, "État du disque système", "warn",
                             f"Windows signale le disque « {disk.get('FriendlyName', '')} » en état « {health} » : "
                             "sauvegardez vos fichiers et vérifiez-le avec l'outil de sa marque.",
                             _guide_action("unexpected-store-exception", "Vérifier le disque"), reading="À surveiller",
                             guide="unexpected-store-exception"))
        elif disk["MediaType"] == "HDD":
            out.append(_item("disk-health", DISK, "État du disque système", "warn",
                             "Windows est installé sur un disque dur mécanique : démarrage, mises à jour et chargements "
                             "sont plusieurs fois plus lents que sur un SSD.",
                             _guide_action("pc-lent-windows", "PC lent : que faire"), reading=kind, guide="pc-lent-windows"))
        else:
            out.append(_item("disk-health", DISK, "État du disque système", "ok",
                             f"« {disk.get('FriendlyName', '')} », en bon état selon Windows.", reading=kind,
                             guide="unexpected-store-exception"))

    boots = [b for b in _list(w.get("boot")) if b.get("Ms")]
    if boots:
        seconds = boots[0]["Ms"] / 1000
        others = [f"{b['Ms'] / 1000:.0f} s" for b in boots[1:]]
        try:
            day = f"{datetime.strptime(boots[0]['Date'], '%Y-%m-%d'):%d/%m}"
        except (ValueError, KeyError):
            day = "?"
        out.append(_item("boot", DISK, "Durée du démarrage", "info",
                         f"{seconds:.0f} secondes le {day}, d'après le journal de Windows"
                         + (f". Avant : {', '.join(others)}" if others else "") + ". Il n'y a pas de durée officielle : c'est un écart "
                         "qui dure qui signale un problème.", reading=f"{seconds:.0f} s", guide="demarrage-lent-windows-11"))

    if startup_count is not None:
        if startup_count > 8:
            out.append(_item("startup", DISK, "Applications au démarrage", "warn",
                             f"{startup_count} applications se lancent avec Windows et restent en arrière-plan.",
                             {"type": "page", "page": "startup", "label": "Choisir"}, reading=str(startup_count),
                             guide="demarrage-lent-windows-11"))
        else:
            out.append(_item("startup", DISK, "Applications au démarrage", "ok", f"{startup_count} au démarrage.",
                             reading=str(startup_count), guide="demarrage-lent-windows-11"))

    if reboot_pending():
        out.append(_item("update", DISK, "Mise à jour en attente", "warn",
                         "Une mise à jour de Windows attend un redémarrage : tant qu'elle n'est pas terminée, Windows "
                         "peut rester plus lent.", {"type": "action", "action": "reboot", "label": "Redémarrer"},
                         reading="Redémarrer", guide="pc-lent-apres-mise-a-jour-windows-11"))
    else:
        out.append(_item("update", DISK, "Mise à jour en attente", "ok", "Aucune mise à jour n'attend de redémarrage.",
                         reading="Aucune", guide="pc-lent-apres-mise-a-jour-windows-11"))

    crashes = recent_crashes()
    if crashes is not None:
        n, last = crashes
        if n:
            out.append(_item("bsod", DISK, "Écrans bleus récents", "warn",
                             f"{n} écran{'s' if n > 1 else ''} bleu{'s' if n > 1 else ''} en 30 jours, le dernier le "
                             f"{last:%d/%m}. Le code d'arrêt indique la piste à suivre (pilote, mémoire, disque).",
                             _guide_action("ecran-bleu-windows-11", "Trouver la cause"), reading=f"{n} en 30 j",
                             guide="ecran-bleu-windows-11"))
        else:
            out.append(_item("bsod", DISK, "Écrans bleus récents", "ok", "Aucun écran bleu ces 30 derniers jours.",
                             reading="Aucun", guide="ecran-bleu-windows-11"))

    # ---- réseau
    net = w.get("net") or {}
    wifi = "802.11" in str(net.get("Media") or "")
    if net:
        if wifi:
            out.append(_item("net-type", NET, "Connexion", "info", f"Wi-Fi ({net.get('Speed', '')}) : plus sensible aux "
                             "interférences qu'un câble. Si le jeu saccade côté réseau, comparez en Ethernet.",
                             reading="Wi-Fi", guide="ping-eleve-pertes-paquets"))
        elif re.match(r"100? Mbps$", str(net.get("Speed") or "")):
            out.append(_item("net-type", NET, "Connexion", "warn", f"Câble Ethernet, mais la liaison se limite à {net.get('Speed', '')} : "
                             "presque toujours un câble abîmé ou ancien. Essayez-en un autre (catégorie 5e ou mieux), puis un "
                             "autre port de la box.", reading=str(net.get("Speed") or ""), guide="ping-eleve-pertes-paquets"))
        else:
            out.append(_item("net-type", NET, "Connexion", "ok", f"Câble Ethernet, liaison à {net.get('Speed', '')} "
                             f"(« {net.get('Name', '')} »).", reading="Ethernet", guide="ping-eleve-pertes-paquets"))
    if gw and pings:
        got = [p for p in pings if p is not None]
        lost = len(pings) - len(got)
        if not got:
            out.append(_item("ping", NET, "Liaison avec la box", "info", f"La box ({gw}) ne répond pas au ping : "
                             "elle le filtre souvent, ce n'est pas une panne.", reading="—", guide="ping-eleve-pertes-paquets"))
        else:
            avg, peak = sum(got) / len(got), max(got)
            limit_avg, limit_peak = (15, 60) if wifi else (3, 15)
            shown = "< 1 ms" if avg < 1 else f"{avg:.0f} ms"
            if lost or avg > limit_avg or peak > limit_peak:
                why = (f"{lost} paquet{'s' if lost > 1 else ''} perdu{'s' if lost > 1 else ''} sur {len(pings)}" if lost else
                       f"{avg:.0f} ms en moyenne, jusqu'à {peak} ms")
                out.append(_item("ping", NET, "Liaison avec la box", "warn",
                                 f"{why} entre le PC et la box, avant même Internet : "
                                 + ("rapprochez-vous de la box ou passez en câble." if wifi else "essayez un autre câble ou port."),
                                 _guide_action("ping-eleve-pertes-paquets", "Diagnostiquer le réseau"),
                                 reading=f"{lost} perdu{'s' if lost > 1 else ''}" if lost else shown,
                                 guide="ping-eleve-pertes-paquets"))
            else:
                out.append(_item("ping", NET, "Liaison avec la box", "ok",
                                 f"{len(pings)} échanges avec la box, aucun perdu, {shown} en moyenne (maximum "
                                 + ("< 1 ms)." if peak < 1 else f"{peak} ms)."),
                                 reading=shown, guide="ping-eleve-pertes-paquets"))

    if net and not wifi:
        adv = _list(w.get("adv"))
        saving = [a for a in adv if a.get("RegistryKeyword") in ("*EEE", "EEE", "AdvancedEEE", "EnableGreenEthernet",
                                                                 "GigaLite", "PowerSavingMode") and a.get("Value") not in ("0", "")]
        other = [a for a in adv if a.get("RegistryKeyword") in ("*InterruptModeration", "*FlowControl")
                 and a.get("Value") not in ("0", "")]
        names = ", ".join(f"« {a.get('DisplayName') or a['RegistryKeyword']} »" for a in saving + other)
        if saving:
            here = statuses.get("nic_saving") in ("off", "partial")
            saved = ", ".join(f"« {a.get('DisplayName') or a['RegistryKeyword']} »" for a in saving)
            out.append(_item("nic", NET, "Économies d'énergie de la carte Ethernet", "warn",
                             f"Actives : {saved}. "
                             "Elles peuvent ajouter un peu de latence.",
                             {"type": "tweak", "id": "nic_saving", "label": "Couper"} if here else
                             _guide_action("optimisation_latence_reseau", "Régler la carte"),
                             "nic_saving" if here else None, "Marche", "optimisation_latence_reseau"))
        elif other:
            out.append(_item("nic", NET, "Économies d'énergie de la carte Ethernet", "info",
                             f"Aucune économie d'énergie active. Encore actives : {names}, que la configuration du guide "
                             "désactive aussi (à comparer, une propriété à la fois).", reading="Arrêt",
                             guide="optimisation_latence_reseau"))
        else:
            out.append(_item("nic", NET, "Économies d'énergie de la carte Ethernet", "ok",
                             "Aucune économie d'énergie active sur la carte.", reading="Arrêt", guide="optimisation_latence_reseau"))
    _tweak_line(out, statuses, NET, "nic_power", "Mise en veille de la carte réseau", "optimisation_latence_reseau",
                "Windows n'éteint plus la carte réseau pour économiser l'énergie.",
                "Windows peut éteindre la carte réseau pour économiser l'énergie, ce qui provoque des coupures.",
                "Arrêt", "Marche", label="Empêcher")

    order = {"warn": 0, "info": 1, "ok": 2}
    return sorted(out, key=lambda x: (GROUPS.index(x["group"]), order[x["state"]]))
