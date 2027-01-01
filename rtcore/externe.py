# -*- coding: utf-8 -*-
"""Les réglages de Windows qui ne tiennent pas dans une valeur du registre : veille prolongée, mode d'alimentation,
options de démarrage (BCD), fenêtre de réception TCP. Chacun se lit, s'écrit et s'annule par la commande que Microsoft
documente. Une valeur est toujours du texte ou None (option absente), pour tenir dans l'historique.

Écrire seulement HibernateEnabled = 0 dans le registre coupe la veille prolongée mais laisse hiberfil.sys sur le disque :
seule la commande powercfg le supprime."""
from __future__ import annotations

import ctypes
import os
import re
import subprocess

from .registry import read_data

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
POWER = r"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Control\Power"
SUB_PROCESSOR = "54533251-82be-4824-96c1-47b60b740d00"
CPU_MAX = "bc5038f7-23e0-4960-96da-33abaf5935ec"  # état maximal du processeur

# Options de démarrage que Microsoft réserve au débogage, ou qui limitent le PC (page « bcdedit /set »)
BCD_NAMES = ("useplatformclock", "useplatformtick", "disabledynamictick", "tscsyncpolicy", "numproc", "truncatememory",
             "removememory", "testsigning", "nointegritychecks", "nx")


def system_dir() -> str:
    """Le dossier System32, donné par Windows et non par une variable d'environnement."""
    buffer = ctypes.create_unicode_buffer(260)
    return buffer.value if ctypes.windll.kernel32.GetSystemDirectoryW(buffer, 260) else r"C:\Windows\System32"


def tool(name: str) -> str:
    """Chemin complet d'un programme de Windows. Appelé par son seul nom, il serait cherché d'abord dans le dossier de
    RegTweaker.exe, souvent Téléchargements : un faux programme posé là obtiendrait les droits administrateur."""
    folder = system_dir()
    if name == "explorer":
        return os.path.join(os.path.dirname(folder), "explorer.exe")
    if name == "powershell":
        return os.path.join(folder, "WindowsPowerShell", "v1.0", "powershell.exe")
    return os.path.join(folder, name + ".exe")


def dll(name: str, **options):
    """Bibliothèque de Windows, par son chemin complet, pour la même raison."""
    return ctypes.WinDLL(os.path.join(system_dir(), name + ".dll"), **options)


def run(*args, timeout=60) -> str:
    """Commande de Windows, sans fenêtre. OSError avec le message de Windows si elle échoue."""
    try:
        out = subprocess.run([tool(args[0]), *(str(a) for a in args[1:])], capture_output=True, text=True, encoding="oem", errors="replace",
                             creationflags=NO_WINDOW, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise OSError(f"{args[0]} n'a pas répondu en {timeout} secondes") from None
    if out.returncode != 0:
        text = " ".join((out.stderr or out.stdout).split())
        raise OSError(text[:300] or f"{args[0]} a renvoyé le code {out.returncode}")
    return out.stdout


# ---------------------------------------------------------------- veille prolongée
def hiberfil_path() -> str:
    return os.path.join((os.environ.get("SystemDrive") or "C:") + "\\", "hiberfil.sys")


def hiberfil_size() -> int | None:
    try:
        return os.path.getsize(hiberfil_path())
    except OSError:
        return None


def hibernate_read() -> str:
    """« off » seulement si la veille prolongée est coupée et que son fichier a disparu ; « reste » si le fichier est
    encore là (réglage écrit sans la commande de Windows, par une ancienne version de RegTweaker par exemple)."""
    if str(read_data(POWER, "HibernateEnabled", 1)) != "0":
        return "on"
    return "reste" if hiberfil_size() is not None else "off"


def hibernate_write(value) -> None:
    run("powercfg", "/hibernate", "off" if value == "off" else "on")
    if value == "off" and hiberfil_size() is not None:
        # déjà coupée dans le registre, powercfg ne fait rien et garde le fichier : la remettre, puis la couper, le supprime
        run("powercfg", "/hibernate", "on")
        run("powercfg", "/hibernate", "off")
    if value == "off" and hiberfil_size() is not None:
        raise OSError("Windows n'a pas supprimé hiberfil.sys")


# ---------------------------------------------------------------- alimentation
def _guid(text: str) -> str | None:
    found = re.search(r"([0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12})", text or "")
    return found.group(1).lower() if found else None


def scheme_read() -> str | None:
    return _guid(run("powercfg", "/getactivescheme"))


def scheme_write(value) -> None:
    run("powercfg", "/setactive", value)


def cpu_max_read() -> str | None:
    """État maximal du processeur sur secteur, en %, dans le mode actif. Les libellés sont traduits : les deux derniers
    nombres hexadécimaux sont toujours la valeur sur secteur puis celle sur batterie."""
    out = run("powercfg", "/query", "SCHEME_CURRENT", SUB_PROCESSOR, CPU_MAX)
    values = re.findall(r":\s*0x([0-9a-fA-F]{8})\s*$", out, re.M)
    return str(int(values[-2], 16)) if len(values) >= 2 else None


def cpu_max_write(value) -> None:
    run("powercfg", "/setacvalueindex", "SCHEME_CURRENT", SUB_PROCESSOR, CPU_MAX, int(value))
    run("powercfg", "/setactive", "SCHEME_CURRENT")


# ---------------------------------------------------------------- options de démarrage
def bcd_options() -> dict:
    """{option: valeur} des options surveillées présentes dans l'entrée de démarrage en cours (droits administrateur)."""
    found = {}
    for line in run("bcdedit", "/enum", "{current}").splitlines():
        part = line.split(None, 1)
        if len(part) == 2 and part[0].lower() in BCD_NAMES:
            found[part[0].lower()] = part[1].strip()
    return found


def bcd_read(name: str) -> str | None:
    return bcd_options().get(name)


def bcd_write(name: str, value) -> None:
    if name not in BCD_NAMES:
        raise ValueError(f"option de démarrage inconnue : {name}")
    if value is None:
        run("bcdedit", "/deletevalue", "{current}", name)
    else:
        run("bcdedit", "/set", "{current}", name, {"oui": "yes", "non": "no"}.get(str(value).lower(), value))


# ---------------------------------------------------------------- réseau
def autotuning_read() -> str | None:
    """Niveau de la fenêtre de réception TCP : « normal » par défaut. Le nom du niveau n'est pas traduit par Windows."""
    for line in run("netsh", "int", "tcp", "show", "global").splitlines():
        found = re.search(r":\s*(disabled|highlyrestricted|restricted|normal|experimental)\s*$", line.strip(), re.I)
        if found:  # première ligne de ce type : les suivantes (RSS, ECN…) disent « enabled » ou « disabled »
            if re.search(r"auto|tuning|r[ée]glage|fen[êe]tre|window", line, re.I):
                return found.group(1).lower()
    return None


def autotuning_write(value) -> None:
    run("netsh", "int", "tcp", "set", "global", f"autotuninglevel={value or 'normal'}")


# ---------------------------------------------------------------- tâches planifiées
def task_read(name: str) -> str | None:
    """« on » ou « off » d'après le fichier de la tâche : la sortie de schtasks est traduite."""
    from .startup import TASKS_ROOT, parse_task

    try:
        with open(TASKS_ROOT + name, "rb") as handle:
            task = parse_task(handle.read(1 << 20))
    except OSError:
        return None
    return None if task is None else "on" if task["enabled"] else "off"


def task_write(name: str, value) -> None:
    run("schtasks", "/change", "/tn", name, "/enable" if value == "on" else "/disable")


# ---------------------------------------------------------------- accès par identifiant
HANDLERS = {
    "hibernate": (hibernate_read, hibernate_write),
    "scheme": (scheme_read, scheme_write),
    "cpu_max": (cpu_max_read, cpu_max_write),
    "autotuning": (autotuning_read, autotuning_write),
}


def read(ident: str) -> str | None:
    if ident.startswith("bcd:"):
        return bcd_read(ident[4:])
    if ident.startswith("task:"):
        return task_read(ident[5:])
    return HANDLERS[ident][0]()


def write(ident: str, value) -> None:
    if ident.startswith("bcd:"):
        bcd_write(ident[4:], value)
    elif ident.startswith("task:"):
        task_write(ident[5:], value)
    else:
        HANDLERS[ident][1](value)


def change(ident: str, value) -> dict | None:
    """Écrit la valeur et rend le changement fait ({"id", "before", "after"}), ou None si rien n'a changé."""
    before = read(ident)
    if before == value:
        return None
    write(ident, value)
    return {"id": ident, "before": before, "after": read(ident)}


def undo(changes: list) -> tuple[list, list]:
    """Annule des changements. Retourne (changements faits, réglages modifiés depuis et donc laissés)."""
    done, kept = [], []
    for item in reversed(changes):
        now = read(item["id"])
        if now == item["before"]:
            continue
        if now != item["after"]:
            kept.append(item["id"])
            continue
        # « reste » (fichier orphelin) n'est pas un état à recréer : on revient à « coupée »
        target = "off" if item["before"] == "reste" else item["before"]
        made = change(item["id"], target)
        if made:
            done.append(made)
    return done, kept
