# -*- coding: utf-8 -*-
"""Réparer : les réglages laissés par d'autres logiciels ou par d'anciens tutoriels, qui gênent Windows aujourd'hui.

Chaque vérification lit une valeur précise et ne signale que ce qui s'écarte de la valeur de Windows d'une façon connue
pour bloquer une fonction, réduire la sécurité ou ralentir le PC. « Remettre par défaut » écrit la valeur de Windows,
jamais une valeur à nous, et l'action s'annule dans l'historique. Rien n'est supprimé au hasard : ce n'est pas un
nettoyeur de registre."""
from __future__ import annotations

import functools
import os
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import winreg

from . import externe
from .bilan import WINDOWS_ENDS
from .ecriture import Op
from .registry import WOW64, describe_os_error, read_value, short_key, split_key

HKLM, HKCU = "HKEY_LOCAL_MACHINE", "HKEY_CURRENT_USER"
CONTROL = HKLM + r"\SYSTEM\CurrentControlSet\Control"
SERVICES = HKLM + r"\SYSTEM\CurrentControlSet\Services"
MEMORY = CONTROL + r"\Session Manager\Memory Management"
POLICIES = HKLM + r"\SOFTWARE\Policies\Microsoft"
WU = POLICIES + r"\Windows\WindowsUpdate"
WU_UX = HKLM + r"\SOFTWARE\Microsoft\WindowsUpdate\UX\Settings"
SYSTEM_POLICIES = r"\Software\Microsoft\Windows\CurrentVersion\Policies\System"
EXPLORER_POLICIES = r"\Software\Microsoft\Windows\CurrentVersion\Policies\Explorer"
DEFENDER = POLICIES + r"\Windows Defender"
FIREWALL = SERVICES + r"\SharedAccess\Parameters\FirewallPolicy"
DESKTOP = HKCU + r"\Control Panel\Desktop"

LEVELS = [
    {"id": "bloque", "name": "Bloque une fonction de Windows"},
    {"id": "securite", "name": "Réduit la sécurité"},
    {"id": "ralentit", "name": "Peut ralentir ou déstabiliser le PC"},
    {"id": "inutile", "name": "Sans intérêt aujourd'hui"},
]

# Services dont Windows a besoin, et le démarrage qui leur suffit (2 : automatique, 3 : manuel, lancé à la demande)
ESSENTIAL = {
    "wuauserv": ("Windows Update", 3),
    "UsoSvc": ("Orchestrateur des mises à jour", 3),
    "BITS": ("Transfert en arrière-plan", 3),
    "CryptSvc": ("Services de chiffrement", 2),
    "TrustedInstaller": ("Programme d'installation de Windows", 3),
    "msiserver": ("Windows Installer", 3),
    "Appinfo": ("Informations d'application (fenêtre « Autoriser ? »)", 3),
    "AppXSvc": ("Installation des applications du Microsoft Store", 3),
    "ClipSVC": ("Licences des applications du Microsoft Store", 3),
    "LicenseManager": ("Gestionnaire de licences", 3),
    "InstallService": ("Installation du Microsoft Store", 3),
    "EventLog": ("Journal d'événements", 2),
    "W32Time": ("Heure de Windows", 3),
}
# Adresses sans lesquelles Windows Update, le Store ou Xbox ne fonctionnent plus
HOSTS_NEEDED = re.compile(r"^(?!msedge\.)(?:.*\.)?(windowsupdate\.com|update\.microsoft\.com|delivery\.mp\.microsoft\.com|login\.live\.com|"
                          r"login\.microsoftonline\.com|xboxlive\.com|store-images\.s-microsoft\.com)$", re.I)


@dataclass
class Finding:
    """Ce qu'une vérification a trouvé : la valeur lue, les écritures qui remettent Windows par défaut."""

    reading: str
    ops: list = field(default_factory=list)
    extern: list = field(default_factory=list)  # [(identifiant, valeur)]
    detail: str = ""


@dataclass(frozen=True)
class Check:
    id: str
    level: str
    title: str
    why: str  # ce que cela provoque, et pourquoi revenir à la valeur de Windows
    probe: object  # fonction sans argument : Finding ou None
    restart: str | None = None  # None, "explorer", "session" ou "reboot"
    caution: str = ""  # cas où la valeur peut être voulue
    admin: bool = True


# ---------------------------------------------------------------- lecture
def _value(key: str, name: str):
    try:
        found = read_value(key, name)
    except OSError:
        return None
    return found["data"] if found["exists"] else None


def _int(key: str, name: str):
    try:
        return int(_value(key, name))
    except (TypeError, ValueError):
        return None


def _delete(key: str, name: str) -> Op:
    return Op(key, name, False)


def _dword(key: str, name: str, value: int) -> Op:
    return Op(key, name, True, "REG_DWORD", value)


def _flags(items) -> tuple[list, list]:
    """[(clé, nom, libellé)] dont la valeur vaut 1 : (libellés, suppressions)."""
    names, ops = [], []
    for key, name, label in items:
        if _int(key, name) == 1:
            if label not in names:
                names.append(label)
            ops.append(_delete(key, name))
    return names, ops


# ---------------------------------------------------------------- fonctions de Windows bloquées
def _tools():
    names, ops = _flags(
        [(h + SYSTEM_POLICIES, n, label) for h in (HKCU, HKLM) for n, label in
         (("DisableTaskMgr", "Gestionnaire des tâches"), ("DisableRegistryTools", "Éditeur du Registre"))]
        + [(h + EXPLORER_POLICIES, n, label) for h in (HKCU, HKLM) for n, label in
           (("NoControlPanel", "Paramètres et Panneau de configuration"), ("NoRun", "Exécuter"),
            ("NoFolderOptions", "Options des dossiers"))])
    for hive in (HKCU, HKLM):
        key = hive + r"\Software\Policies\Microsoft\Windows\System"
        if _int(key, "DisableCMD") in (1, 2):
            names.append("Invite de commandes")
            ops.append(_delete(key, "DisableCMD"))
    return Finding(", ".join(names), ops) if ops else None


def _updates():
    names, ops = _flags([
        (WU + r"\AU", "NoAutoUpdate", "mises à jour automatiques coupées"),
        (WU, "DisableWindowsUpdateAccess", "accès à Windows Update interdit"),
        (WU, "SetDisableUXWUAccess", "page Windows Update grisée"),
        (WU, "DoNotConnectToWindowsUpdateInternetLocations", "serveurs de Microsoft interdits"),
        (HKCU + EXPLORER_POLICIES, "NoWindowsUpdate", "accès à Windows Update interdit"),
        (HKLM + EXPLORER_POLICIES, "NoWindowsUpdate", "accès à Windows Update interdit"),
    ])
    server = str(_value(WU, "WUServer") or "")
    if server and re.search(r"localhost|127\.0\.0|0\.0\.0\.0|\.invalid|//\s*$|//[^.:/]+(:\d+)?/?$", server, re.I):
        names.append("faux serveur de mises à jour")
        ops += [_delete(WU, "WUServer"), _delete(WU, "WUStatusServer"), _delete(WU + r"\AU", "UseWUServer")]
    return Finding(", ".join(names), ops) if ops else None


PAUSE = ("PauseUpdatesStartTime", "PauseUpdatesExpiryTime", "PauseFeatureUpdatesStartTime", "PauseFeatureUpdatesEndTime",
         "PauseQualityUpdatesStartTime", "PauseQualityUpdatesEndTime")


def _pause():
    """Windows permet cinq semaines de pause ; au-delà de deux mois, la date a été écrite par un script."""
    text = str(_value(WU_UX, "PauseUpdatesExpiryTime") or "")
    try:
        end = datetime.fromisoformat(text.replace("Z", "+00:00"))
        end = end if end.tzinfo else end.replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    if end - datetime.now(timezone.utc) < timedelta(days=60):
        return None
    return Finding(f"suspendues jusqu'au {end:%d/%m/%Y}", [_delete(WU_UX, n) for n in PAUSE if _value(WU_UX, n) is not None])


def _target_release():
    if _int(WU, "TargetReleaseVersion") != 1:
        return None
    info = str(_value(WU, "TargetReleaseVersionInfo") or "").upper()
    end = WINDOWS_ENDS.get(info)
    if not end or datetime.now() < datetime.fromisoformat(end):
        return None
    names = ("TargetReleaseVersion", "TargetReleaseVersionInfo", "ProductVersion")
    return Finding(f"bloqué sur la version {info}", [_delete(WU, n) for n in names if _value(WU, n) is not None])


def _store():
    items = [(h + r"\Software\Policies\Microsoft\WindowsStore", n, label) for h in (HKLM, HKCU)
             for n, label in (("RemoveWindowsStore", "Store masqué"), ("DisableStoreApps", "applications du Store coupées"))]
    names, ops = _flags(items)
    return Finding(", ".join(names), ops) if ops else None


def _services():
    off = [n for n in ESSENTIAL if _int(SERVICES + "\\" + n, "Start") == 4]
    if not off:
        return None
    return Finding(", ".join(ESSENTIAL[n][0] for n in off),
                   [_dword(SERVICES + "\\" + n, "Start", ESSENTIAL[n][1]) for n in off])


def _pagefile():
    """« PagingFiles » vide : aucun fichier d'échange. « ?:\\pagefile.sys » est la gestion automatique de Windows."""
    data = _value(MEMORY, "PagingFiles")
    if data is None or (isinstance(data, list) and any(str(x).strip() for x in data)):
        return None
    if not isinstance(data, list) and str(data).strip():
        return None
    return Finding("aucun fichier d'échange", [Op(MEMORY, "PagingFiles", True, "REG_MULTI_SZ", ["?:\\pagefile.sys"])])


def hosts_path() -> str:
    return os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32", "drivers", "etc", "hosts")


def _hosts():
    try:
        with open(hosts_path(), encoding="utf-8", errors="replace") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return None
    found = []
    for line in lines:
        parts = line.split("#", 1)[0].split()
        if len(parts) >= 2 and (parts[0].startswith("127.") or parts[0] in ("0.0.0.0", "::1", "::")):
            found += [h.lower() for h in parts[1:] if HOSTS_NEEDED.search(h)]
    found = sorted(set(found))
    if not found:
        return None
    return Finding(f"{len(found)} adresse{'s' if len(found) > 1 else ''} de Microsoft bloquée{'s' if len(found) > 1 else ''}",
                   detail="Dans le fichier hosts : " + ", ".join(found[:6]) + ("…" if len(found) > 6 else "") + ".")


# ---------------------------------------------------------------- options de démarrage (une seule lecture pour toutes)
_bcd = {}
_lock = threading.RLock()


def _alone(function):
    """Un relevé en arrière-plan et une réparation partagent cette lecture : jamais les deux à la fois."""
    @functools.wraps(function)
    def wrapper(*args, **more):
        with _lock:
            return function(*args, **more)
    return wrapper


def _yes(name: str) -> bool:
    return str(_bcd.get(name) or "").strip().lower() in ("yes", "oui", "on", "true", "1")


def _bcd_finding(names, label) -> Finding | None:
    return Finding(label, extern=[("bcd:" + n, None) for n in names]) if names else None


def _boot_limits():
    names = [n for n in ("numproc", "truncatememory", "removememory") if n in _bcd]
    parts = []
    if "numproc" in _bcd:
        parts.append(f"{_bcd['numproc']} processeur(s) utilisé(s) sur {os.cpu_count() or '?'}")
    if len(names) > ("numproc" in _bcd):
        parts.append("mémoire limitée")
    return _bcd_finding(names, ", ".join(parts))


def _boot_timers():
    names = [n for n in ("useplatformclock", "useplatformtick", "disabledynamictick") if _yes(n)]
    if str(_bcd.get("tscsyncpolicy") or "default").lower() != "default":
        names.append("tscsyncpolicy")
    return _bcd_finding(names, ", ".join(names))


def _boot_security():
    names = [n for n in ("testsigning", "nointegritychecks") if _yes(n)]
    finding = _bcd_finding(names, ", ".join({"testsigning": "mode test", "nointegritychecks": "pilotes non vérifiés"}[n]
                                            for n in names)) or Finding("")
    if str(_bcd.get("nx") or "").lower() == "alwaysoff":
        finding.extern.append(("bcd:nx", "OptIn"))
        finding.reading = ", ".join(x for x in (finding.reading, "protection DEP coupée") if x)
    return finding if finding.extern else None


# ---------------------------------------------------------------- sécurité
def _uac():
    key, ops, parts = HKLM + SYSTEM_POLICIES, [], []
    if _int(key, "EnableLUA") == 0:
        ops.append(_dword(key, "EnableLUA", 1))
        parts.append("contrôle de compte coupé")
    if _int(key, "ConsentPromptBehaviorAdmin") == 0:
        ops.append(_dword(key, "ConsentPromptBehaviorAdmin", 5))
        parts.append("aucune demande d'autorisation")
    return Finding(", ".join(parts), ops) if ops else None


def _smartscreen():
    ops = []
    if _int(POLICIES + r"\Windows\System", "EnableSmartScreen") == 0:
        ops.append(_delete(POLICIES + r"\Windows\System", "EnableSmartScreen"))
    key = HKLM + r"\SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer"
    if str(_value(key, "SmartScreenEnabled") or "").lower() == "off":
        ops.append(Op(key, "SmartScreenEnabled", True, "REG_SZ", "Warn"))
    return Finding("aucun avertissement", ops) if ops else None


def _defender():
    live = DEFENDER + r"\Real-Time Protection"
    names, ops = _flags([(DEFENDER, "DisableAntiSpyware", "antivirus coupé"), (DEFENDER, "DisableAntiVirus", "antivirus coupé")]
                        + [(live, n, "protection en temps réel coupée") for n in
                           ("DisableRealtimeMonitoring", "DisableBehaviorMonitoring", "DisableOnAccessProtection",
                            "DisableScanOnRealtimeEnable")])
    return Finding(", ".join(names), ops) if ops else None


def _firewall():
    ops, names = [], []
    for profile, label in (("StandardProfile", "réseau privé"), ("PublicProfile", "réseau public")):
        if _int(FIREWALL + "\\" + profile, "EnableFirewall") == 0:
            ops.append(_dword(FIREWALL + "\\" + profile, "EnableFirewall", 1))
            names.append(label)
        policy = POLICIES + "\\WindowsFirewall\\" + profile
        if _int(policy, "EnableFirewall") == 0:
            ops.append(_delete(policy, "EnableFirewall"))
            names.append(label)
    return Finding(", ".join(dict.fromkeys(names)), ops) if ops else None


def _mitigations():
    override, mask = _int(MEMORY, "FeatureSettingsOverride"), _int(MEMORY, "FeatureSettingsOverrideMask")
    if override is None or mask is None or override & 3 != 3 or mask & 3 != 3:
        return None
    return Finding(f"FeatureSettingsOverride à {override}", [_delete(MEMORY, "FeatureSettingsOverride"), _delete(MEMORY, "FeatureSettingsOverrideMask")])


# ---------------------------------------------------------------- lenteurs et instabilités
def _tcp():
    level = externe.autotuning_read()
    if level in (None, "normal"):
        return None
    return Finding(level, extern=[("autotuning", "normal")])


def _cpu_max():
    value = externe.cpu_max_read()
    if value is None or int(value) >= 100 or int(value) == 0:
        return None
    return Finding(f"{value} % au maximum", extern=[("cpu_max", "100")])


def _tdr():
    key = CONTROL + r"\GraphicsDrivers"
    if _int(key, "TdrLevel") in (None, 3):
        return None
    return Finding(f"TdrLevel à {_int(key, 'TdrLevel')} au lieu de 3", [_delete(key, "TdrLevel")])


def _memory():
    names = {"DisablePagingExecutive": "noyau gardé en mémoire vive", "LargeSystemCache": "cache de fichiers réglé comme sur un serveur",
             "ClearPageFileAtShutdown": "mémoire virtuelle effacée à chaque arrêt"}
    found = [n for n in names if _int(MEMORY, n) == 1]
    return Finding(", ".join(names[n] for n in found), [_dword(MEMORY, n, 0) for n in found]) if found else None


def _prefetch():
    key = MEMORY + r"\PrefetchParameters"
    return Finding("EnablePrefetcher à 0 au lieu de 3", [_dword(key, "EnablePrefetcher", 3)]) if _int(key, "EnablePrefetcher") == 0 else None


def _trim():
    key = CONTROL + r"\FileSystem"
    return Finding("DisableDeleteNotification à 1 au lieu de 0", [_dword(key, "DisableDeleteNotification", 0)]) if _int(key, "DisableDeleteNotification") == 1 else None


def _forced_close():
    ops, parts = [], []
    if str(_value(DESKTOP, "AutoEndTasks") or "").strip() == "1":
        ops.append(_delete(DESKTOP, "AutoEndTasks"))
        parts.append("applications fermées sans demander")
    for key, name in ((DESKTOP, "WaitToKillAppTimeout"), (DESKTOP, "HungAppTimeout"), (CONTROL, "WaitToKillServiceTimeout")):
        value = _int(key, name)
        if value is not None and value < 5000:
            ops.append(Op(key, name, True, "REG_SZ", "5000") if key == CONTROL else _delete(key, name))
            parts.append(f"{name} à {value} ms")
    return Finding(", ".join(parts), ops) if ops else None


def _ipv6():
    key = SERVICES + r"\Tcpip6\Parameters"
    value = _int(key, "DisabledComponents")
    return Finding(f"DisabledComponents à {value}", [_delete(key, "DisabledComponents")]) if value in (0xFF, 0xFFFFFFFF) else None


def _foreground():
    """2 et 38 (0x26) donnent le même partage du processeur sur un PC : priorité à l'application au premier plan."""
    key = CONTROL + r"\PriorityControl"
    value = _int(key, "Win32PrioritySeparation")
    return Finding(f"Win32PrioritySeparation à {value} au lieu de 2", [_dword(key, "Win32PrioritySeparation", 2)]) if value not in (None, 2, 38) else None


def _svchost():
    value = _int(CONTROL, "SvcHostSplitThresholdInKB")
    if not value or value <= 0x380000:
        return None
    return Finding(f"seuil à {value / 1024 ** 2:.0f} Go au lieu de 3,5", [_dword(CONTROL, "SvcHostSplitThresholdInKB", 0x380000)])


CHECKS = [
    Check("outils", "bloque", "Outils de Windows interdits",
          "Une stratégie empêche de les ouvrir. Des logiciels malveillants et certains scripts s'en servent : si personne "
          "n'administre ce PC à votre place, rétablissez l'accès puis lancez une analyse antivirus.", _tools, "session"),
    Check("windows_update", "bloque", "Windows Update bloqué",
          "Sans mises à jour, les failles de sécurité restent ouvertes et le Microsoft Store, le Game Pass ou les anti-triche "
          "finissent par refuser de fonctionner.", _updates, "reboot"),
    Check("pause", "bloque", "Mises à jour suspendues pour des années",
          "Windows permet de suspendre les mises à jour quelques semaines. Une date plus lointaine vient d'un script, et le PC "
          "ne reçoit plus aucun correctif.", _pause),
    Check("version", "bloque", "Windows bloqué sur une ancienne version",
          "Cette version ne reçoit plus de correctifs de sécurité, et une stratégie empêche Windows de passer à la suivante.",
          _target_release, "reboot"),
    Check("services", "bloque", "Services essentiels désactivés",
          "Sans eux, les mises à jour, l'installation des logiciels, le Microsoft Store ou l'heure du PC ne fonctionnent plus. "
          "Ils ne consomment presque rien : Windows les lance à la demande.", _services, "reboot"),
    Check("store", "bloque", "Microsoft Store bloqué",
          "Une stratégie masque le Store ou coupe ses applications : la Calculatrice, les Photos et les jeux du Game Pass en "
          "dépendent.", _store, "session"),
    Check("limites", "bloque", "Windows n'utilise pas tout le PC",
          "Une option de démarrage limite le nombre de processeurs ou la mémoire, souvent après la case « Nombre de "
          "processeurs » de msconfig. Windows utilise déjà tout le PC sans cette case.", _boot_limits, "reboot"),
    Check("echange", "bloque", "Mémoire virtuelle coupée",
          "Un jeu qui dépasse la mémoire vive plante au lieu de ralentir, même avec 32 Go. La gestion automatique convient à "
          "presque tous les PC.", _pagefile, "reboot"),
    Check("hosts", "bloque", "Adresses de Microsoft bloquées",
          "Le fichier hosts empêche le PC de joindre Windows Update, le Store ou Xbox. RegTweaker ne modifie pas ce fichier : "
          "ouvrez-le et retirez les lignes ajoutées par un script.", _hosts),
    Check("defender", "securite", "Microsoft Defender coupé par une stratégie",
          "Sans autre antivirus, le PC n'est plus protégé. La stratégie n'a aucun intérêt avec un autre antivirus : Windows met "
          "alors Defender en retrait tout seul.", _defender, "reboot"),
    Check("uac", "securite", "Contrôle de compte d'utilisateur coupé",
          "N'importe quel programme obtient les droits administrateur sans rien demander, et des applications du Microsoft Store "
          "refusent de s'ouvrir.", _uac, "reboot"),
    Check("smartscreen", "securite", "SmartScreen coupé",
          "Windows n'avertit plus avant d'ouvrir un programme téléchargé inconnu ou signalé comme dangereux.", _smartscreen),
    Check("parefeu", "securite", "Pare-feu Windows coupé",
          "Le PC accepte les connexions entrantes des autres appareils du réseau.", _firewall, "reboot",
          caution="Si un autre pare-feu est installé, laissez ce point : il a pu couper celui de Windows."),
    Check("demarrage_securite", "securite", "Protections du démarrage coupées",
          "Windows accepte des pilotes non vérifiés ou ne protège plus la mémoire des programmes. Les anti-triche refusent "
          "souvent de se lancer dans ce cas.", _boot_security, "reboot"),
    Check("failles", "securite", "Protections Spectre et Meltdown coupées",
          "Ce réglage retire des protections du processeur contre la lecture de données par un programme ou une page web. Le "
          "gain en jeu est faible sur un processeur récent, qui a des protections intégrées.", _mitigations, "reboot"),
    Check("tcp", "ralentit", "Téléchargements bridés",
          "La fenêtre de réception TCP n'est plus réglée automatiquement : le débit plafonne sur une connexion rapide.", _tcp),
    Check("processeur", "ralentit", "Processeur bridé",
          "Sous 100 %, beaucoup de processeurs ne montent plus à leur fréquence la plus haute.", _cpu_max,
          caution="Certains le font exprès sur un portable qui chauffe : gardez alors ce réglage."),
    Check("horloge", "ralentit", "Horloge de débogage forcée",
          "Microsoft réserve ces options de démarrage au débogage. Elles reviennent dans d'anciens tutoriels et peuvent ajouter "
          "des saccades ou de la consommation.", _boot_timers, "reboot"),
    Check("tdr", "ralentit", "Récupération du pilote graphique coupée",
          "Quand la carte graphique ne répond plus, Windows relance son pilote. Sans cette récupération, le PC se fige ou "
          "affiche un écran bleu.", _tdr, "reboot"),
    Check("trim", "ralentit", "TRIM coupé",
          "Windows n'indique plus au SSD les blocs libérés : ses écritures ralentissent avec le temps.", _trim),
    Check("prefetch", "ralentit", "Préchargement des applications coupé",
          "Windows ne prépare plus le démarrage et l'ouverture des applications. Le couper ne protège pas un SSD.", _prefetch,
          "reboot"),
    Check("fermeture", "ralentit", "Applications fermées de force à l'arrêt",
          "Windows n'attend plus que les applications enregistrent leur travail : un document ou une sauvegarde de jeu peut être "
          "perdu.", _forced_close, "session"),
    Check("memoire", "ralentit", "Gestion de la mémoire modifiée",
          "Ces valeurs datent de Windows XP ou des serveurs : elles retiennent de la mémoire ou allongent l'arrêt du PC.", _memory,
          "reboot"),
    Check("ipv6", "ralentit", "IPv6 coupé",
          "Microsoft déconseille de couper IPv6 : des composants de Windows en dépendent, et le jeu en ligne Xbox l'utilise.",
          _ipv6, "reboot", caution="Un fournisseur de VPN peut l'avoir demandé."),
    Check("premier_plan", "ralentit", "Partage du processeur modifié",
          "Windows donne par défaut plus de temps à l'application au premier plan, donc au jeu. Cette valeur, recopiée d'un "
          "tutoriel ou écrite par un script, change ce partage.",
          _foreground),
    Check("svchost", "inutile", "Services de Windows regroupés",
          "Cet ancien réglage économise un peu de mémoire, mais un service qui plante entraîne les autres avec lui.", _svchost,
          "reboot"),
]
# Ce que dit l'historique une fois la valeur de Windows remise
DONE = {
    "outils": "Outils de Windows rétablis",
    "windows_update": "Windows Update débloqué",
    "pause": "Mises à jour reprises",
    "version": "Windows libre de passer à la version suivante",
    "services": "Services essentiels rétablis",
    "store": "Microsoft Store rétabli",
    "limites": "Windows utilise de nouveau tout le PC",
    "echange": "Mémoire virtuelle rétablie",
    "defender": "Stratégie contre Microsoft Defender retirée",
    "uac": "Contrôle de compte d'utilisateur rétabli",
    "smartscreen": "SmartScreen rétabli",
    "parefeu": "Pare-feu Windows rétabli",
    "demarrage_securite": "Protections du démarrage rétablies",
    "failles": "Protections Spectre et Meltdown rétablies",
    "tcp": "Téléchargements débridés",
    "processeur": "Processeur débridé",
    "horloge": "Horloge de débogage retirée",
    "tdr": "Récupération du pilote graphique rétablie",
    "trim": "TRIM rétabli",
    "prefetch": "Préchargement des applications rétabli",
    "fermeture": "Fermeture normale des applications rétablie",
    "memoire": "Gestion de la mémoire rétablie",
    "ipv6": "IPv6 rétabli",
    "premier_plan": "Partage du processeur rétabli",
    "svchost": "Services de Windows séparés",
}
BY_ID = {c.id: c for c in CHECKS}


# ---------------------------------------------------------------- PC géré par une organisation
def managed() -> bool:
    """PC relié à un domaine ou à un compte professionnel : ces stratégies sont alors voulues par l'organisation."""
    if str(_value(SERVICES + r"\Tcpip\Parameters", "Domain") or "").strip():
        return True
    try:
        hive, sub = split_key(CONTROL + r"\CloudDomainJoin\JoinInfo")
        with winreg.OpenKey(hive, sub, 0, winreg.KEY_READ | WOW64) as key:
            return winreg.QueryInfoKey(key)[0] > 0
    except OSError:
        return False


# ---------------------------------------------------------------- relevé
def _shown(op: Op) -> dict:
    return {"key": short_key(op.key), "name": op.name, "value": "supprimée" if not op.exists else
            " ; ".join(op.data) if isinstance(op.data, list) else str(op.data)}


@_alone
def scan(admin: bool, skip_keys=()) -> dict:
    """Passe toutes les vérifications. `skip_keys` : valeurs gérées ailleurs dans RegTweaker, à ne pas signaler deux fois."""
    _bcd.clear()
    unread = []
    if admin:
        try:
            _bcd.update(externe.bcd_options())
        except OSError as error:
            unread.append(f"options de démarrage ({describe_os_error(error)})")
    skip = {(k.lower(), n.lower()) for k, n in skip_keys}
    items = []
    for check in CHECKS:
        try:
            finding = check.probe()
        except (OSError, ValueError) as error:
            unread.append(f"{check.title.lower()} ({describe_os_error(error)})")
            continue
        if finding is None:
            continue
        finding.ops = [op for op in finding.ops if (op.key.lower(), op.name.lower()) not in skip]
        if not finding.ops and not finding.extern and check.id != "hosts":
            continue
        items.append({
            "id": check.id, "level": check.level, "title": check.title, "why": check.why, "caution": check.caution,
            "reading": finding.reading, "detail": finding.detail, "restart": check.restart, "fixable": bool(finding.ops or finding.extern),
            "values": [_shown(op) for op in finding.ops] + [
                {"key": "Commande de Windows", "name": i.replace("bcd:", ""), "value": v or "supprimée"} for i, v in finding.extern],
        })
    return {"items": items, "checked": len(CHECKS), "managed": managed(), "unread": unread, "levels": LEVELS}


@_alone
def fix(check_id: str) -> tuple[list, list, str]:
    """Remet les valeurs de Windows, relues au moment même. Retourne (changements du registre, autres changements, erreur)."""
    from . import ecriture

    check = BY_ID[check_id]
    if check.probe in (_boot_limits, _boot_timers, _boot_security):
        _bcd.clear()  # jamais la lecture d'un relevé précédent
        _bcd.update(externe.bcd_options())
    finding = check.probe()
    if finding is None:
        return [], [], ""
    done, error = ecriture.apply(finding.ops)
    if error:
        return [], [], error
    extern = []
    for ident, value in finding.extern:
        try:
            extern.append(externe.change(ident, value))
        except (OSError, ValueError) as problem:
            return done, [e for e in extern if e], f"{ident.replace('bcd:', '')} : {describe_os_error(problem)}"
    _bcd.clear()
    return done, [e for e in extern if e], ""
