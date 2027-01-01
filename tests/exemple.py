# -*- coding: utf-8 -*-
"""Un PC d'exemple pour l'aperçu de l'interface et ses tests : données inventées, sur la clé de test seulement."""
from datetime import datetime, timedelta
from pathlib import Path

from rtcore import bilan, catalog, cleanup, registry, reparer, startup

RUN = r"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run"
MACHINE_RUN = r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows\CurrentVersion\Run"
TASK = ('<?xml version="1.0" encoding="UTF-16"?><Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">'
        "<Triggers><LogonTrigger/></Triggers><Settings><Enabled>true</Enabled></Settings>"
        "<Actions><Exec><Command>C:\\Windows\\explorer.exe</Command></Exec></Actions></Task>")


def avant(full=False):
    """Registre du PC d'exemple, avant le premier lancement de RegTweaker."""
    registry.write_value(RUN, "Discord", "REG_SZ", r'"C:\Absent\Discord\Update.exe" --processStart Discord.exe')
    registry.write_value(MACHINE_RUN, "SecurityHealth", "REG_EXPAND_SZ", r"%windir%\explorer.exe")
    state = startup.PACKAGES + r"\SystemAppData\Editeur.Musique_abcdefgh12345\Lancement"
    registry.write_value(state, "State", "REG_DWORD", 2)
    base = startup.PACKAGES + r"\Repository\Packages\Editeur.Musique_2.1.0.0_x64__abcdefgh12345"
    registry.write_value(base, "DisplayName", "REG_SZ", "Musique")
    folder = Path(startup.TASKS_ROOT)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "Mise à jour du logiciel").write_bytes(TASK.encode("utf-16"))
    key = r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows NT\CurrentVersion"
    for name, value in (("DisplayVersion", "26H2"), ("EditionID", "Core"), ("CurrentBuild", "26300")):
        registry.write_value(key, name, "REG_SZ", value)
    if full:
        registry.write_value(reparer.WU + r"\AU", "NoAutoUpdate", "REG_DWORD", 1)
        registry.write_value(reparer.DEFENDER, "DisableAntiSpyware", "REG_DWORD", 1)
        registry.write_value(reparer.FIREWALL + r"\PublicProfile", "EnableFirewall", "REG_DWORD", 0)
        registry.write_value(reparer.MEMORY, "ClearPageFileAtShutdown", "REG_DWORD", 1)
        registry.write_value(reparer.CONTROL, "SvcHostSplitThresholdInKB", "REG_DWORD", 33554432)
        registry.write_value(catalog.POWER, "HibernateEnabled", "REG_DWORD", 0)


def points(statuses, startup_count, leftovers=None):
    """Un bilan plausible, sans rien mesurer."""
    item, groups = bilan._item, bilan.GROUPS
    out = [
        item("power", groups[0], "Mode d'alimentation", "warn", "« Utilisation normale » : Windows retarde la montée en fréquence du processeur pour économiser l'énergie.",
             {"type": "power", "label": "Passer en Performances"}, "power", "Économie", "mode-alimentation-performances-windows-11"),
        item("ram-channel", groups[0], "Double canal", "warn", "Une seule barrette : la mémoire travaille sur un seul canal, deux fois moins rapide.",
             bilan._guide_action("16-go-ram-suffisant-pour-jouer", "Vérifier mes barrettes"), reading="1 barrette", guide="16-go-ram-suffisant-pour-jouer"),
        item("ram", groups[0], "Vitesse de la mémoire", "ok", "16,0 Go DDR5 à 6000 MT/s.", reading="6000 MT/s", guide="activer-xmp-expo-ram"),
        item("display", groups[1], "Fréquence de l'écran", "ok", "165 Hz, la fréquence la plus haute proposée.", reading="165 Hz", guide="ecran-144hz-bloque-60hz"),
        item("windows", groups[2], "Version de Windows", "ok", "Windows 11 26H2, suivi par Microsoft jusqu'au 10/10/2028.", reading="26H2", guide="windows-update-bloque-windows-11"),
        item("boot", groups[4], "Durée du démarrage", "info", "21 secondes le 30/12, d'après le journal de Windows.", reading="21 s", guide="demarrage-lent-windows-11"),
    ]
    if leftovers:
        out.append(item("leftovers", groups[2], "Réglages à réparer", "warn", f"{leftovers} réglage(s) gênent Windows.",
                        {"type": "page", "page": "repair", "label": "Voir et réparer"}, reading=str(leftovers)))
    bilan._tweak_line(out, statuses, groups[5], "nic_power", "Mise en veille de la carte réseau", "optimisation_latence_reseau",
                      "Windows n'éteint plus la carte réseau.", "Windows peut éteindre la carte réseau.", "Arrêt", "Marche", label="Empêcher")
    return sorted(out, key=lambda x: groups.index(x["group"]))


def programmes(systeme):
    """Quelques programmes ouverts, inventés, pour la page Priorité au jeu (elle ne peut pas les fermer)."""
    ouverts = {101: ("chrome.exe", 924), 102: ("discord.exe", 412), 103: ("spotify.exe", 286), 104: ("steam.exe", 318), 105: ("onedrive.exe", 97)}
    systeme.processes = lambda: [(p, 1, n) for p, (n, _) in ouverts.items()] + [(p, 1, "svchost.exe") for p in range(200, 246)]
    systeme.windows = lambda: {}
    systeme.info = lambda pid: {"path": "", "created": pid, "cpu": 0, "memory": ouverts.get(pid, ("", 9))[1] * 1_000_000, "cmdline": "", "aumid": None}


def apres(c, full=False):
    """Ce que l'utilisateur d'exemple a déjà fait, et des mesures inventées."""
    bilan.checks = points
    sizes = {"user_temp": 1_830_000_000, "windows_temp": 212_000_000, "error_reports": 48_000_000, "delivery_cache": 0,
             "shader_cache": 3_420_000_000, "driver_installers": 1_950_000_000, "crash_dumps": 640_000_000, "recycle_bin": 96_000_000}
    import RegTweaker as RT
    RT.scan_item = lambda ident: sizes[ident]
    RT.clean_item = lambda ident: (sizes.pop(ident, 0) or sizes.setdefault(ident, 0), 0)
    cleanup.scan = RT.scan_item
    if full:
        for name in ("start_ads", "tips", "extensions", "end_task", "menus", "mouse_accel", "hidden_files", "recent_files"):
            c._set(c.by_id[name], True)
        old = datetime.now() - timedelta(days=12)
        for index, action in enumerate(c.historique.actions[:5]):
            action["date"] = (old + timedelta(hours=index * 30)).replace(microsecond=0).isoformat()
        c.historique.save()
        programmes(c.partie.sys)
    c.drain()
