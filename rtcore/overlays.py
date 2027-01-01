# -*- coding: utf-8 -*-
"""Overlays en jeu : quels logiciels capables d'afficher un overlay par-dessus les jeux sont installés, lesquels sont
ouverts, et où se coupe chacun.

Ce module ne fait que lire. Chaque logiciel garde le réglage de son overlay dans ses propres paramètres (souvent liés
au compte) : RegTweaker indique où le trouver, ouvre l'application et sa page d'aide officielle. La Xbox Game Bar fait
exception : son enregistrement en arrière-plan se coupe depuis RegTweaker, avec le réglage « game_dvr » du catalogue.
Les chemins indiqués suivent les pages d'aide des éditeurs ; ceux de Steam viennent de ses fichiers de traduction."""
import os
import subprocess
import winreg
from dataclasses import dataclass

from . import externe

NO_WINDOW = 0x08000000
UNINSTALL = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
PACKAGES = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"


@dataclass(frozen=True)
class Overlay:
    id: str
    name: str
    names: tuple        # nom affiché dans les applications installées, en minuscules (égal, ou suivi d'une version)
    process: tuple      # processus de l'application, en minuscules
    where: str          # où se coupe l'overlay
    help: str = ""      # page d'aide officielle de l'éditeur
    exe: tuple = ()     # emplacements de l'application, pour l'ouvrir
    protocol: str = ""  # adresse qui ouvre l'application (Steam, Discord), si elle est enregistrée sur ce PC


PF, PF86, LAD = "%ProgramFiles%", "%ProgramFiles(x86)%", "%LOCALAPPDATA%"

OVERLAYS = (
    Overlay("steam", "Steam", ("steam",), ("steam.exe",),
            "Paramètres Steam › En jeu : décochez « Activer l'overlay Steam ».",
            protocol="steam://open/settings"),
    Overlay("discord", "Discord", ("discord", "discord ptb", "discord canary"),
            ("discord.exe", "discordptb.exe", "discordcanary.exe"),
            "Paramètres utilisateur, rubrique Overlay : coupez-le pour tous les jeux, ou seulement pour celui qui saccade.",
            "https://support.discord.com/hc/fr/articles/217659737", protocol="discord://"),
    Overlay("nvidia_app", "NVIDIA App", ("nvidia app",), ("nvidia app.exe",),
            "Paramètres › Fonctionnalités : désactivez l'overlay en jeu (celui qui s'ouvre avec Alt+Z).",
            "https://nvidia.custhelp.com/app/answers/detail/a_id/5084",
            (PF + r"\NVIDIA Corporation\NVIDIA app\CEF\NVIDIA app.exe",)),
    Overlay("geforce_experience", "GeForce Experience", ("nvidia geforce experience",),
            ("nvidia geforce experience.exe", "nvidia share.exe"),
            "Paramètres (roue dentée) › Général : désactivez l'overlay en jeu (Alt+Z).",
            "",  # page d'aide retirée par NVIDIA ; celle de la NVIDIA App décrit un autre chemin
            (PF86 + r"\NVIDIA Corporation\NVIDIA GeForce Experience\NVIDIA GeForce Experience.exe",
             PF + r"\NVIDIA Corporation\NVIDIA GeForce Experience\NVIDIA GeForce Experience.exe")),
    Overlay("amd", "AMD Software", ("amd software",), ("radeonsoftware.exe",),
            "Paramètres › Préférences : désactivez l'overlay en jeu. Le suivi des performances a son propre overlay, "
            "dans l'onglet Performances (Ctrl+Maj+O).",
            "https://www.amd.com/en/resources/support-articles/faqs/DH3-001.html",  # pas de version française
            (PF + r"\AMD\CNext\CNext\RadeonSoftware.exe",)),
    Overlay("rtss", "RivaTuner Statistics Server", ("rivatuner statistics server",), ("rtss.exe",),
            "C'est lui qui affiche les compteurs de MSI Afterburner dans les jeux. L'overlay disparaît quand vous le "
            "quittez (icône près de l'horloge).",
            exe=(PF86 + r"\RivaTuner Statistics Server\RTSS.exe",)),
    Overlay("ea", "EA app", ("ea app",), ("eadesktop.exe",),
            "Profil › Paramètres › Application : désactivez l'overlay en jeu.",
            "https://help.ea.com/fr/articles/orders-and-rewards/ea-app-game-download-installation-loading-not-working/",
            (PF + r"\Electronic Arts\EA Desktop\EA Desktop\EADesktop.exe",)),
    Overlay("ubisoft", "Ubisoft Connect", ("ubisoft connect",), ("upc.exe",),
            "Paramètres : décochez l'overlay en jeu pour les jeux compatibles (Maj+F2 ne l'ouvre plus).",
            "https://www.ubisoft.com/fr-fr/help/connectivity-and-performance/article/"
            "disabling-the-ubisoft-connect-pc-overlay/000064954",
            (PF86 + r"\Ubisoft\Ubisoft Game Launcher\UbisoftConnect.exe",)),
    Overlay("gog", "GOG GALAXY", ("gog galaxy",), ("galaxyclient.exe",),
            "Dans les paramètres de GOG GALAXY : l'overlay se coupe pour tous les jeux, ou jeu par jeu.",
            "https://docs.gog.com/gc-overlay/",
            (PF86 + r"\GOG Galaxy\GalaxyClient.exe",)),
    Overlay("overwolf", "Overwolf", ("overwolf",), ("overwolf.exe",),
            "Paramètres › Overlay & Hotkeys : coupez l'overlay jeu par jeu.",
            "https://support.overwolf.com/support/solutions/articles/9000178795-overwolf-game-settings",
            (PF86 + r"\Overwolf\OverwolfLauncher.exe",)),
    Overlay("medal", "Medal", ("medal",), ("medal.exe",),
            "Paramètres › Overlay : réglez l'overlay sur Off, ou jeu par jeu.",
            "https://support.medal.tv/support/solutions/articles/48001271094-medal-overlay-faq",
            (LAD + r"\Medal\Medal.exe",)),
)
BY_ID = {o.id: o for o in OVERLAYS}
HELP = {o.id: o.help for o in OVERLAYS if o.help}
TARGETS: dict = {}  # id → ce qui ouvre l'application, relevé au dernier bilan (l'interface n'envoie qu'un id)


def _installed_names() -> set:
    """Noms des applications installées (tous les utilisateurs et l'utilisateur courant), en minuscules."""
    names = set()
    for root, view in ((winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY), (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY),
                       (winreg.HKEY_CURRENT_USER, 0)):
        try:
            with winreg.OpenKey(root, UNINSTALL, 0, winreg.KEY_READ | view) as key:
                for i in range(winreg.QueryInfoKey(key)[0]):
                    try:
                        with winreg.OpenKey(key, winreg.EnumKey(key, i)) as sub:
                            names.add(str(winreg.QueryValueEx(sub, "DisplayName")[0]).strip().lower())
                    except OSError:
                        continue
        except OSError:
            continue
    return names


def _matches(names: set, wanted: tuple) -> bool:
    """Le nom exact, ou suivi d'un numéro de version (« NVIDIA app 11.0 ») : « Medal of Honor » n'est pas Medal."""
    return any(n == w or (n.startswith(w + " ") and n[len(w) + 1:len(w) + 2].isdigit()) for n in names for w in wanted)


def _running() -> set:
    """Noms des processus ouverts, en minuscules."""
    try:
        out = subprocess.run([externe.tool("tasklist"), "/fo", "csv", "/nh"], capture_output=True, text=True, timeout=15,
                             creationflags=NO_WINDOW, encoding="mbcs", errors="replace").stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    return {line.split('","')[0].strip('"').lower() for line in out.splitlines() if line.startswith('"')}


def _protocol_ready(protocol: str) -> bool:
    scheme = protocol.split(":")[0]
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, scheme + r"\shell\open\command"):
            return True
    except OSError:
        return False


def _target(o: Overlay) -> str | None:
    if o.protocol and _protocol_ready(o.protocol):
        return o.protocol
    for path in o.exe:
        full = os.path.expandvars(path)
        if os.path.isfile(full):
            return full
    return None


def game_bar_installed() -> bool:
    """La Xbox Game Bar est une application du Microsoft Store : elle peut avoir été désinstallée."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PACKAGES) as key:
            return any(winreg.EnumKey(key, i).startswith("Microsoft.XboxGamingOverlay_")
                       for i in range(winreg.QueryInfoKey(key)[0]))
    except OSError:
        return False


def detect() -> list:
    """Les overlays installés : [{id, name, open, target}], dans l'ordre de OVERLAYS."""
    names, running = _installed_names(), _running()
    found = []
    for o in OVERLAYS:
        target = _target(o)
        # MSI Afterburner seul n'affiche rien dans les jeux : ses compteurs passent par RivaTuner, cherché à part
        if _matches(names, o.names) or (target is not None and not o.protocol):
            found.append({"id": o.id, "name": o.name, "open": any(p in running for p in o.process), "target": target})
    TARGETS.clear()
    TARGETS.update({f["id"]: f["target"] for f in found if f["target"]})
    return found


def game_bar_open() -> bool:
    return "gamebar.exe" in _running()
