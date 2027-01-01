# -*- coding: utf-8 -*-
"""Bac à sable des tests : un vrai registre Windows, mais une clé de test (HKCU\\Software\\RegTweakerEssai-…), et de
fausses commandes de Windows. Aucun réglage du PC n'est lu ni modifié, hors de cette clé."""
import ctypes
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TEST_KEY = rf"Software\RegTweakerEssai-{os.getpid()}"  # une clé par essai : deux peuvent tourner à la fois
os.environ["REGTWEAKER_DATA_DIR"] = tempfile.mkdtemp(prefix="rt-tests-")

WINE = hasattr(ctypes.WinDLL("ntdll"), "wine_get_version")
if WINE:  # Wine 9 n'a pas la copie de fichiers de Windows 11
    shutil.copy2 = shutil.copyfile

from rtcore import externe, registry, reparer, session, startup  # noqa: E402


class Windows:
    """Les commandes de Windows, rejouées en mémoire avec des sorties en français."""

    def __init__(self):
        self.hibernate, self.scheme, self.cpu_max = True, "381b4222-f694-41f0-9685-ff5bb260df2e", 100
        self.bcd, self.autotuning, self.calls, self.fail = {"nx": "OptIn"}, "normal", [], set()
        self.folder = tempfile.mkdtemp(prefix="rt-win-")
        self.hiberfil = os.path.join(self.folder, "hiberfil.sys")
        Path(self.hiberfil).write_bytes(b"x" * 1000)

    def run(self, *args, timeout=60):
        args = [str(a) for a in args]
        self.calls.append(" ".join(args))
        if args[0] in self.fail:
            raise OSError("Accès refusé.")
        if args[:2] == ["powercfg", "/hibernate"]:
            if args[2] == "off" and registry.read_data(externe.POWER, "HibernateEnabled", 1) == 0:
                return ""  # comme le vrai Windows : déjà coupée, le fichier reste
            self.hibernate = args[2] == "on"
            registry.write_value(externe.POWER, "HibernateEnabled", "REG_DWORD", int(self.hibernate))
            if self.hibernate:
                Path(self.hiberfil).write_bytes(b"x" * 1000)
            elif os.path.exists(self.hiberfil):
                os.remove(self.hiberfil)
            return ""
        if args[:2] == ["powercfg", "/getactivescheme"]:
            return f"GUID du mode de gestion de l'alimentation : {self.scheme}  (Utilisation normale)\n"
        if args[:2] == ["powercfg", "/setactive"]:
            if args[2] != "SCHEME_CURRENT":
                self.scheme = args[2]
            return ""
        if args[:2] == ["powercfg", "/query"]:
            return ("    Index du paramètre possible : 0x00000000\n    Index actuel du paramètre de courant alternatif : "
                    f"0x{self.cpu_max:08x}\n    Index actuel du paramètre de courant continu : 0x00000064\n")
        if args[:2] == ["powercfg", "/setacvalueindex"]:
            self.cpu_max = int(args[-1])
            return ""
        if args[:2] == ["bcdedit", "/enum"]:
            lines = ["", "Chargeur de démarrage Windows", "-----------------------------", "identificateur          {current}",
                     "device                  partition=C:", "description             Windows 11", "locale                  fr-FR"]
            return "\n".join(lines + [f"{k:<24}{v}" for k, v in self.bcd.items()]) + "\n"
        if args[:2] == ["bcdedit", "/deletevalue"]:
            del self.bcd[args[3]]
            return ""
        if args[:2] == ["bcdedit", "/set"]:
            self.bcd[args[3]] = {"yes": "Yes", "no": "No"}.get(args[4], args[4])
            return ""
        if args[:4] == ["netsh", "int", "tcp", "show"]:
            return ("Recherche du statut actif...\n\nParamètres globaux TCP\n----------------------------------------------\n"
                    "État de la mise à l'échelle côté réception          : enabled \n"
                    f"Niveau de réglage automatique de la fenêtre de réception    : {self.autotuning} \n"
                    "Capacité ECN                        : disabled \n")
        if args[:4] == ["netsh", "int", "tcp", "set"]:
            self.autotuning = args[-1].split("=")[1]
            return ""
        if args[:2] == ["schtasks", "/change"]:
            path = Path(startup.TASKS_ROOT + args[3])
            on = args[4] == "/enable"
            text = path.read_bytes().decode("utf-16").replace(f"<Settings><Enabled>{str(not on).lower()}", f"<Settings><Enabled>{str(on).lower()}")
            path.write_bytes(text.encode("utf-16"))
            return ""
        raise OSError(f"commande inattendue : {args}")


def install(test=None):
    """Prépare une clé de test vide et de fausses commandes ; `test` les retire à la fin."""
    registry.use_sandbox(None)
    registry.delete_tree("HKEY_CURRENT_USER\\" + TEST_KEY)
    registry.use_sandbox(TEST_KEY)
    windows = Windows()
    externe.run = windows.run
    externe.hiberfil_path = lambda: windows.hiberfil
    reparer.hosts_path = lambda: os.path.join(windows.folder, "hosts")
    startup.TASKS_ROOT = os.path.join(windows.folder, "Tasks")
    session.other_user = lambda: None
    if test is not None:
        test.addCleanup(remove)
    return windows


def remove():
    registry.use_sandbox(None)
    registry.delete_tree("HKEY_CURRENT_USER\\" + TEST_KEY)


def dump():
    """Tout le contenu de la clé de test : {chemin: {nom: (type, donnée)}}. Deux états égaux sont identiques à la valeur près."""
    import winreg
    out = {}

    def walk(path):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
                subs, values, _ = winreg.QueryInfoKey(key)
                out[path] = {n: (t, repr(d)) for n, d, t in (winreg.EnumValue(key, i) for i in range(values))}
                names = [winreg.EnumKey(key, i) for i in range(subs)]
        except FileNotFoundError:
            return
        for name in names:
            walk(path + "\\" + name)
    walk(TEST_KEY)
    return out


def values():
    """Comme dump(), sans les clés vides (la racine des ruches fictives)."""
    return {k: v for k, v in dump().items() if v}


class SansProcessus:
    """Priorité au jeu n'est pas testée ici : aucun programme ouvert n'est lu ni fermé."""

    own_pid = 0

    def memory(self):
        return 9_300_000_000, 17_000_000_000

    def foreground(self):
        return None, False

    def __getattr__(self, name):
        return lambda *args, **more: [] if name == "processes" else {} if name == "windows" else None


def controller(build=26300, adapters=True, admin=True):
    """Contrôleur complet, sur la clé de test, avec une carte réseau fictive."""
    import RegTweaker as RT
    from rtcore import bilan, catalog, partie

    partie.Systeme = SansProcessus
    data = tempfile.mkdtemp(prefix="rt-tests-")
    os.environ["REGTWEAKER_DATA_DIR"] = data
    if adapters:
        key = catalog.NET_CLASS_KEY + r"\0001"
        for name, kind, value in (("Characteristics", "REG_DWORD", 0x84), ("DriverDesc", "REG_SZ", "Carte de test"),
                                  ("*PhysicalMediaType", "REG_DWORD", 14), ("*EEE", "REG_SZ", "1"),
                                  ("EnableGreenEthernet", "REG_SZ", "1"), ("GigaLite", "REG_SZ", "0")):
            registry.write_value(key, name, kind, value)
    if not registry.read_value(externe.POWER, "HibernateEnabled")["exists"]:  # présente sur tout Windows
        registry.write_value(externe.POWER, "HibernateEnabled", "REG_DWORD", 1)
    RT.windows_build = lambda: build
    bilan.active_scheme = lambda: (externe.scheme_read(), "Utilisation normale")
    bilan.performance_scheme = lambda: (bilan.ULTIMATE, "Performances optimales")
    bilan.set_scheme = externe.scheme_write
    c = RT.Controller(admin=admin)
    c.ensure_restore_point = lambda: None
    c._live_apply = lambda tweak: None  # rien ne change à l'écran pendant les tests
    c.refresh_startup = lambda: None
    c._init_state(background=False)
    c.drain()
    return c


def wait(c, seconds=20):
    limit = time.time() + seconds
    while c.busy and time.time() < limit:
        time.sleep(0.01)


def saved(c, name):
    return json.loads(Path(c.paths.root, name).read_text(encoding="utf-8"))
