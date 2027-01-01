# -*- coding: utf-8 -*-
"""Priorité au jeu, face à un faux Windows : aucun programme du PC n'est lu, fermé ni modifié.
  cd tests && python -X utf8 -m unittest test_partie"""
import ctypes
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import commun

from rtcore import bilan, partie, registry

WINDLL = ctypes.WinDLL


class SansAumid(ctypes.WinDLL):
    """kernel32, avec une fonction absente de Wine."""

    def __init__(self, **options):
        super().__init__("kernel32", **options)
        if commun.WINE:
            self.GetApplicationUserModelId = mock.Mock()


SYSTEME = partie.Systeme  # le vrai, avant que les essais du contrôleur ne le remplacent
CHROME, FICHIERS = r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Jeux\steamapps\common\Jeu\jeu.exe"
EQUILIBRE, PERFORMANCES = (bilan.BALANCED, "Utilisation normale"), (bilan.HIGH, "Performances élevées")


class FauxWindows:
    """Des programmes ouverts, leurs fenêtres, deux services et un mode d'alimentation."""

    own_pid = 1000

    def __init__(self):
        self.procs, self.hwnds, self.windows_of = {}, {}, {}
        self.priority, self.launched, self.refuse_kill, self.refuse_priority, self.stubborn = {}, [], set(), set(), set()
        self.services, self.scheme, self.boot, self.front, self.clock = {"WSearch": "running"}, EQUILIBRE, 29_000_000, (None, False), 0
        self.launch_error = self.power_error = None
        self.silent = set()  # programmes qui ne s'ouvrent pas, sans erreur de Windows
        self.add(4, 0, "system", "")
        self.add(900, 4, "explorer.exe", r"C:\Windows\explorer.exe", window="Program Manager")
        self.add(1000, 900, "regtweaker.exe", r"C:\RegTweaker.exe", window="RegTweaker")

    def add(self, pid, parent, name, path, window=None, cmdline=None, aumid=None, memory=100_000_000):
        self.procs[pid] = {"parent": parent, "name": name, "path": path, "created": pid * 10, "memory": memory,
                           "cmdline": cmdline if cmdline is not None else f'"{path}"', "aumid": aumid}
        if window:
            self.windows_of[pid] = [(pid + 50_000, window)]
            self.hwnds[pid + 50_000] = pid

    def kill(self, pid):
        self.procs.pop(pid, None)
        self.windows_of.pop(pid, None)

    # ---- ce que le moteur appelle
    def processes(self):
        return [(pid, p["parent"], p["name"]) for pid, p in self.procs.items()]

    def info(self, pid):
        p = self.procs.get(pid)
        return dict(path=p["path"], created=p["created"], cpu=0, memory=p["memory"], cmdline=p["cmdline"], aumid=p["aumid"]) if p else None

    def created(self, pid):
        return self.procs[pid]["created"] if pid in self.procs else None

    def alive(self, pid, created):
        return created is not None and self.created(pid) == created

    def terminate(self, pid, created):
        if not self.alive(pid, created):
            return True
        if pid in self.refuse_kill:
            return False
        self.kill(pid)
        return True

    def windows(self):
        return dict(self.windows_of)

    def close_window(self, hwnd):
        pid = self.hwnds.get(hwnd)
        if pid in self.procs and pid not in self.stubborn:
            self.kill(pid)

    def foreground(self):
        return self.front

    def memory(self):
        return 16_000_000_000 - sum(p["memory"] for p in self.procs.values()), 16_000_000_000

    def cpu_time(self, pid):
        return self.clock if pid in self.procs else None

    def system_times(self):
        self.clock += 1000
        return self.clock // 2, self.clock

    def boot_time(self):
        return self.boot

    def get_priority(self, pid):
        return self.priority.get(pid, partie.NORMAL) if pid in self.procs else None

    def set_priority(self, pid, value):
        if pid in self.refuse_priority:
            return False
        self.priority[pid] = value
        return True

    def service_state(self, name):
        return self.services.get(name)

    def service_stop(self, name):
        self.services[name] = "stopped"
        return True

    def service_start(self, name):
        self.services[name] = "running"
        return True

    def power_active(self):
        if self.power_error:
            raise self.power_error
        return self.scheme

    def power_performance(self):
        return PERFORMANCES

    def power_set(self, guid):
        self.scheme = next(s for s in (EQUILIBRE, PERFORMANCES, (bilan.SAVER, "Économie")) if s[0] == guid)

    def launch(self, folder, items):
        if self.launch_error:
            raise self.launch_error
        self.launched += items
        for index, item in enumerate(items):  # le programme s'ouvre vraiment, sauf panne simulée
            name = os.path.basename(item["target"]).lower() if item.get("target") else item["aumid"].split("_")[0].lower() + ".exe"
            if "shutdown" not in (item.get("args") or "") and name not in self.silent:
                self.add(9000 + len(self.procs) + index, 900, name, item.get("target") or "")

    read_value = staticmethod(registry.read_value)
    write_value = staticmethod(registry.write_value)
    delete_value = staticmethod(registry.delete_value)


class PartieTest(unittest.TestCase):
    def setUp(self):
        commun.install(self)
        self.win, self.lines, self.events = FauxWindows(), [], []
        self.root = tempfile.mkdtemp(prefix="rt-partie-")
        self.p = self.moteur()

    def moteur(self, admin=True):
        p = partie.Partie(self.root, lambda level, text: self.lines.append((level, text)), lambda kind, **e: self.events.append((kind, e)),
                          admin, on_auto_end=lambda: self.events.append(("fin", {})), system=self.win, sleep=lambda s: None)
        p._start_monitor = lambda: None  # la surveillance est appelée à la main, passage par passage
        return p

    def start(self, apps=(), others=(), **options):
        return self.p.start({"apps": dict.fromkeys(apps, True), "others": list(others), "options": options})

    def wu(self):
        return {n: registry.read_value(partie.WU_KEY, n).get("data") for n in partie.WU_PAUSE if registry.read_value(partie.WU_KEY, n)["exists"]}

    # ---- une partie complète
    def test_partie_complete(self):
        self.win.add(200, 900, "chrome.exe", CHROME, window="Un onglet", cmdline=f'"{CHROME}" --profile-directory=Default https://exemple.fr')
        self.win.add(201, 200, "chrome.exe", CHROME)
        self.win.add(300, 900, "jeu.exe", FICHIERS, window="Mon jeu")
        result = self.start(["chrome"])
        self.assertTrue(result["ok"])
        self.assertNotIn(200, self.win.procs)
        self.assertNotIn(201, self.win.procs)
        self.assertEqual(self.win.priority[300], partie.HIGH)
        self.assertEqual(self.win.scheme, PERFORMANCES)
        self.assertEqual(self.win.services["WSearch"], "stopped")
        self.assertEqual(set(self.wu()), set(partie.WU_PAUSE))
        end = datetime.strptime(self.wu()["PauseUpdatesExpiryTime"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        self.assertLess(end, datetime.now(timezone.utc) + timedelta(days=1, minutes=1))
        self.assertTrue(os.path.exists(self.p.journal_file))
        self.assertGreater(result["session"]["measures"]["memoryFreed"], 0)

        summary = self.p.stop()["summary"]
        self.assertEqual(summary["problems"], [])
        self.assertEqual((summary["closed"], summary["reopened"]), (1, 1))
        self.assertEqual(self.win.priority[300], partie.NORMAL)
        self.assertEqual(self.win.scheme, EQUILIBRE)
        self.assertEqual(self.win.services["WSearch"], "running")
        self.assertEqual(self.wu(), {})
        self.assertFalse(os.path.exists(self.p.journal_file))
        self.assertEqual(self.win.launched, [{"target": CHROME, "args": "--profile-directory=Default --restore-last-session",
                                              "cwd": os.path.dirname(CHROME)}])

    def test_rien_de_coche_rien_de_ferme(self):
        self.win.add(200, 900, "chrome.exe", CHROME, window="Un onglet")
        before = dict(self.win.procs)
        self.assertTrue(self.start(updates=False, search=False, power=False, priority=False)["ok"])
        self.assertEqual((self.win.procs, self.win.scheme, self.win.services["WSearch"], self.wu()), (before, EQUILIBRE, "running", {}))
        self.assertEqual(self.p.stop()["summary"]["restored"], [])

    # ---- ce qui n'est jamais fermé
    def test_programmes_proteges(self):
        for index, name in enumerate(sorted(partie.PROTECTED)):
            self.win.add(5000 + index, 4, name, rf"C:\Windows\{name}", window=name)
        before = set(self.win.procs)
        self.start(others=[*partie.PROTECTED, "regtweaker.exe"])
        self.assertEqual(set(self.win.procs), before)
        self.assertEqual({a.id for a in partie.APPS if set(a.process) & partie.PROTECTED}, set())

    def test_le_jeu_et_son_lanceur(self):
        """Steam a lancé le jeu : ni l'un ni l'autre n'est fermé, même cochés."""
        self.win.add(400, 900, "steam.exe", r"C:\Steam\steam.exe", window="Steam")
        self.win.add(300, 400, "jeu.exe", FICHIERS, window="Mon jeu")
        result = self.start(["steam"], ["jeu.exe"])
        self.assertIn(400, self.win.procs)
        self.assertIn(300, self.win.procs)
        self.assertEqual(result["session"]["kept"], [{"name": "Steam", "reason": "le jeu en cours en dépend"}])
        self.assertEqual(self.win.launched, [])

    def test_document_non_enregistre(self):
        """Une fenêtre qui pose une question reste ouverte : aucun travail n'est perdu."""
        self.win.add(500, 900, "notepad.exe", r"C:\Windows\notepad.exe", window="*Sans titre")
        self.win.stubborn.add(500)
        result = self.start(others=["notepad.exe"])
        self.assertIn(500, self.win.procs)
        self.assertEqual(result["session"]["kept"][0]["reason"], "une fenêtre attend votre réponse")
        self.assertEqual(self.p.stop()["summary"]["reopened"], 0)

    def test_fermeture_refusee(self):
        self.win.add(600, 900, "discord.exe", r"C:\Discord\discord.exe")
        self.win.refuse_kill.add(600)
        result = self.start(["discord"])
        self.assertEqual(result["session"]["kept"][0]["reason"], "Windows a refusé la fermeture")
        self.assertEqual(self.p.stop()["summary"]["reopened"], 0)

    def test_numero_de_processus_reutilise(self):
        """Le numéro d'un programme fermé peut être repris par un autre : celui-là n'est pas touché."""
        self.win.add(700, 900, "slack.exe", r"C:\Slack\slack.exe")
        original, seen = self.win.windows, []

        def windows():
            seen.append(1)
            if len(seen) == 2:  # entre le relevé et la fermeture
                self.win.kill(700)
                self.win.add(700, 900, "travail.exe", r"C:\travail.exe")
                self.win.procs[700]["created"] = 999
            return original()
        self.win.windows = windows
        self.start(["slack"])
        self.assertEqual(self.win.procs[700]["name"], "travail.exe")

    # ---- fermeture et réouverture
    def test_arret_propre_puis_secours(self):
        self.win.add(800, 900, "onedrive.exe", r"C:\OneDrive\OneDrive.exe", cmdline=r'"C:\OneDrive\OneDrive.exe" /tray')
        self.win.launch_error = TimeoutError("PowerShell n'a pas répondu")
        self.assertTrue(self.start(["onedrive"])["ok"])
        self.assertNotIn(800, self.win.procs)  # arrêté autrement
        self.win.launch_error = None
        self.assertEqual(self.p.stop()["summary"]["reopened"], 1)
        self.assertEqual(self.win.launched[-1]["args"], "/background")

    def test_application_du_store_rouverte(self):
        self.win.add(810, 900, "whatsapp.exe", r"C:\Program Files\WindowsApps\x\whatsapp.exe", window="WhatsApp", aumid="WhatsApp_abc!App")
        self.start(["whatsapp"])
        self.p.stop()
        self.assertEqual(self.win.launched, [{"aumid": "WhatsApp_abc!App"}])

    def test_deja_rouverte_ou_pc_redemarre(self):
        self.win.add(200, 900, "chrome.exe", CHROME, window="Un onglet")
        self.start(["chrome"])
        self.win.add(201, 900, "chrome.exe", CHROME, window="Rouvert par l'utilisateur")
        self.assertEqual(self.p.stop()["summary"]["reopened"], 0)
        self.start(["chrome"])
        self.win.boot += 600
        self.assertEqual(self.p.stop()["summary"]["reopened"], 0)

    def test_heure_recalee_pendant_la_partie(self):
        self.win.add(200, 900, "chrome.exe", CHROME, window="Un onglet")
        self.start(["chrome"])
        self.win.boot += 1  # même démarrage, lu une minute plus tard
        self.assertEqual(self.p.stop()["summary"]["reopened"], 1)

    def test_reouverture_impossible_signalee(self):
        self.win.add(200, 900, "chrome.exe", CHROME, window="Un onglet")
        self.start(["chrome"])
        self.win.launch_error = OSError("bloqué")
        result = self.p.stop()
        self.assertFalse(result["ok"])
        self.assertEqual(self.win.services["WSearch"], "running")  # le reste est rétabli quand même

    def test_application_qui_ne_se_rouvre_pas(self):
        """Windows accepte la demande, mais l'application ne s'ouvre pas : l'utilisateur doit le savoir."""
        self.win.add(200, 900, "chrome.exe", CHROME, window="Un onglet")
        self.win.add(210, 900, "spotify.exe", r"C:\Spotify\spotify.exe", window="Spotify")
        self.win.silent.add("chrome.exe")
        self.start(["chrome", "spotify"])
        summary = self.p.stop()["summary"]
        self.assertEqual((summary["closed"], summary["reopened"]), (2, 1))
        self.assertEqual(summary["problems"], ["À rouvrir vous-même : Google Chrome"])

    # ---- ce que l'utilisateur change entre-temps est gardé
    def test_changements_de_l_utilisateur_gardes(self):
        self.win.add(300, 900, "jeu.exe", FICHIERS, window="Mon jeu")
        self.start()
        self.win.scheme = (bilan.SAVER, "Économie")
        self.win.priority[300] = 0x8000
        registry.write_value(partie.WU_KEY, "PauseUpdatesExpiryTime", "REG_SZ", "2031-01-01T00:00:00Z")
        self.p.stop()
        self.assertEqual(self.win.scheme[0], bilan.SAVER)
        self.assertEqual(self.win.priority[300], 0x8000)
        self.assertEqual(self.wu(), {"PauseUpdatesExpiryTime": "2031-01-01T00:00:00Z"})

    def test_deja_en_pause_ou_deja_performant(self):
        later = (datetime.now(timezone.utc) + timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        registry.write_value(partie.WU_KEY, "PauseUpdatesExpiryTime", "REG_SZ", later)
        self.win.scheme, self.win.services["WSearch"] = PERFORMANCES, "disabled"
        self.start()
        self.p.stop()
        self.assertEqual(self.wu(), {"PauseUpdatesExpiryTime": later})
        self.assertEqual((self.win.scheme, self.win.services["WSearch"]), (PERFORMANCES, "disabled"))

    # ---- coupure, erreurs, droits
    def test_pc_eteint_pendant_la_partie(self):
        self.start()
        again = self.moteur()
        self.assertTrue(again.load())
        self.assertEqual(again.public()["state"], "interrupted")
        self.assertFalse(again.start({})["ok"])  # d'abord rétablir
        self.win.boot += 600
        summary = again.stop()["summary"]
        self.assertTrue(summary["interrupted"])
        self.assertEqual((self.wu(), self.win.scheme, self.win.services["WSearch"]), ({}, EQUILIBRE, "running"))
        self.assertFalse(self.moteur().load())

    def test_journal_abime(self):
        for content in ("", "{", "[]", "null", "3", '{"closed": 1}', "{}", "\x00\x00"):
            Path(self.p.journal_file).write_text(content, encoding="utf-8")
            again = self.moteur()
            self.assertFalse(again.load(), content)
            self.assertEqual(again.public()["state"], "idle")
            self.assertIsNone(again.public()["session"])

    def test_preferences_abimees(self):
        for content in ("", "{", "[]", "null", '{"apps": 3}', '{"options": []}', '{"others": "x"}', '{"last": 4}'):
            Path(self.p.prefs_file).write_text(content, encoding="utf-8")
            self.assertEqual(self.moteur().public()["state"], "idle", content)

    def test_sans_droits_administrateur(self):
        self.p = self.moteur(admin=False)
        self.start()
        self.assertEqual((self.wu(), self.win.services["WSearch"], self.win.scheme), ({}, "running", PERFORMANCES))
        self.p.stop()
        self.assertEqual(self.win.scheme, EQUILIBRE)

    def test_alimentation_illisible(self):
        self.win.power_error = OSError("powercfg a échoué")
        self.assertTrue(self.start()["ok"])
        self.assertTrue(self.p.stop()["ok"])

    def test_anti_triche_refuse_la_priorite(self):
        self.win.add(300, 900, "jeu.exe", FICHIERS, window="Mon jeu")
        self.win.refuse_priority.add(300)
        self.assertEqual(self.start()["session"]["games"], [{"name": "jeu.exe", "priority": "refusée"}])
        self.assertTrue(self.p.stop()["ok"])
        self.assertNotIn(300, self.win.priority)

    # ---- surveillance pendant la partie
    def test_jeu_repere_puis_fin_automatique(self):
        self.start()
        self.win.add(300, 900, "jeu.exe", r"D:\Ailleurs\jeu.exe", window="Mon jeu")
        self.win.front, full = (300, True), {}
        last = self.p.tick((0, 0), full)
        self.assertEqual(self.p.journal["games"], [])  # plein écran depuis moins de 4 secondes
        full[300] -= 5
        last = self.p.tick(last, full)
        self.assertEqual(self.p.journal["games"][0]["name"], "jeu.exe")
        self.assertEqual(self.win.priority[300], partie.HIGH)
        self.win.kill(300)
        self.win.front = (None, False)
        last = self.p.tick(last, full)
        self.assertNotIn(("fin", {}), self.events)
        self.p._no_game_since -= partie.AUTO_END_DELAY
        self.p.tick(last, full)
        self.assertIn(("fin", {}), self.events)

    def test_video_en_plein_ecran_n_est_pas_un_jeu(self):
        self.start()
        for pid, name in ((310, "vlc.exe"), (311, "chrome.exe"), (312, "explorer.exe")):
            self.win.add(pid, 900, name, rf"C:\{name}", window=name)
            self.win.front = (pid, True)
            full = {pid: time.monotonic() - 60}
            self.p.tick((0, 0), full)
        self.assertEqual(self.p.journal["games"], [])

    def test_application_relancee_refermee(self):
        self.win.add(820, 900, "widgets.exe", r"C:\Widgets\widgets.exe")
        self.start(["widgets"])
        self.win.add(821, 900, "widgets.exe", r"C:\Widgets\widgets.exe")
        self.p.tick((0, 0), {})
        self.assertNotIn(821, self.win.procs)
        self.assertEqual(self.p.journal["guard"], 1)

    def test_releve(self):
        self.win.add(200, 900, "chrome.exe", CHROME, window="Un onglet")
        self.win.add(300, 900, "jeu.exe", FICHIERS, window="Mon jeu")
        self.win.add(500, 900, "notepad.exe", r"C:\Windows\notepad.exe", window="<b>Notes</b>")
        scan = self.p.scan()
        self.assertEqual([a["id"] for a in scan["apps"] if a["running"]], ["chrome"])
        self.assertEqual([o["name"] for o in scan["others"]], ["notepad.exe"])
        self.assertEqual(scan["games"], [{"name": "jeu.exe"}])

    def test_lignes_de_commande(self):
        self.assertEqual(partie._split_cmdline('"C:\\a b\\x.exe" --un "deux trois"'), '--un "deux trois"')
        self.assertEqual(partie._split_cmdline("x.exe"), "")
        self.assertEqual(partie._split_cmdline('"jamais fermé'), "")
        self.assertEqual(partie._without_links("--profil=1 https://a.fr --single-argument https://b.fr x"), "--profil=1")
        self.assertEqual([partie.duration_text(s) for s in (-3, 42, 61, 3725)], ["0 s", "42 s", "1 min", "1 h 02 min"])


class ProcessusTest(unittest.TestCase):
    def vrai_systeme(self):
        system = SYSTEME.__new__(SYSTEME)
        with mock.patch.object(partie.ctypes, "WinDLL", side_effect=lambda name, **o: WINDLL(name, **o) if name != "kernel32" else SansAumid(**o)):
            system.k32, system.u32, system.adv, system.nt = partie._dlls()
        system.session_id = system._session(os.getpid())
        return system

    def test_ouvert_au_nom_d_un_autre_programme(self):
        """RegTweaker est administrateur, pas ce qu'il rouvre : le programme est créé comme si le bureau l'avait ouvert."""
        system, folder = self.vrai_systeme(), tempfile.mkdtemp(prefix="rt été ")
        parent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"])
        self.addCleanup(parent.kill)
        code = "import os, time; open('fait.txt', 'w', encoding='utf-8').write(os.getcwd()); time.sleep(3)"
        pid = system.open_as_child_of(parent.pid, f'"{sys.executable}" -X utf8 -c "{code}"', folder)
        self.assertTrue(pid)
        limit = time.time() + 15
        while time.time() < limit and not (Path(folder, "fait.txt").exists() and Path(folder, "fait.txt").read_text(encoding="utf-8")):
            time.sleep(0.1)
        self.assertEqual(os.path.normcase(Path(folder, "fait.txt").read_text(encoding="utf-8")), os.path.normcase(folder))
        self.assertEqual({p: parent_ for p, parent_, _ in system.processes()}[pid], parent.pid)
        self.assertEqual(system.open_as_child_of(parent.pid, r'"C:\absent\rien.exe"'), 0)
        self.assertEqual(system.open_as_child_of(999_999_996, f'"{sys.executable}"'), 0)

    def test_programme_termine_mais_encore_reference(self):
        """Un antivirus garde souvent une référence vers un programme qui vient de se fermer : il n'est plus « ouvert »."""
        system = self.vrai_systeme()
        process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1.5)"])
        created = system.created(process.pid)
        self.assertTrue(created)
        self.assertTrue(system.alive(process.pid, created))
        process.wait()  # terminé, mais ce test garde sa référence : Windows connaît encore ce numéro
        self.assertFalse(system.alive(process.pid, created))
        self.assertTrue(system.terminate(process.pid, created))


class RaccourciTest(unittest.TestCase):
    def test_chemin_avec_accents(self):
        """Le script envoyé à PowerShell est en ASCII, et rend le chemin exact."""
        for path in (r"C:\Users\Jérôme\l'été\jeu.exe", "abc", "", "é", "日本\\x", "a😀b", "x'; calc; '"):
            code = partie._powershell_text(path)
            self.assertTrue(code.isascii())
            units = []
            for part in re.findall(r"'((?:[^']|'')*)'|\[string\]\[char\](\d+)", code):
                units += [int(part[1])] if part[1] else [ord(x) for x in part[0].replace("''", "'")]
            self.assertEqual(b"".join(u.to_bytes(2, "little") for u in units).decode("utf-16-le"), path)

    def test_raccourci_non_cree(self):
        """PowerShell bloqué par une stratégie : l'échec est signalé, l'Explorateur n'ouvre pas un dossier à la place."""
        system, opened = SYSTEME.__new__(SYSTEME), []
        system.shell_pid = lambda: 0  # pas de bureau : seul le raccourci reste possible
        with mock.patch.object(partie.subprocess, "run"), mock.patch.object(partie.subprocess, "Popen", opened.append):
            with self.assertRaises(OSError):
                system.launch(tempfile.mkdtemp(), [{"target": r"C:\x.exe"}])
        self.assertEqual(opened, [])


class ControleurTest(unittest.TestCase):
    def test_demarrage_qui_echoue_est_retabli(self):
        """Une erreur au milieu du démarrage ne laisse ni service arrêté ni Windows Update en pause."""
        commun.install(self)
        c, win = commun.controller(), FauxWindows()
        c.partie.sys, c.partie.sleep = win, lambda s: None
        c.partie._start_monitor = lambda: None
        c.partie._measure, steps = None, c.partie._measure

        def measure(pids):
            if "before" in c.partie.journal["measures"]:
                raise RuntimeError("mesure impossible")
            return steps(pids)
        c.partie._measure = measure
        c.drain()
        c.task_partie_start({})
        result = next(e for e in c.drain() if e["kind"] == "result")
        self.assertFalse(result["ok"])
        self.assertEqual((c.partie.state, win.scheme, win.services["WSearch"]), ("idle", EQUILIBRE, "running"))
        self.assertFalse(registry.read_value(partie.WU_KEY, "PauseUpdatesExpiryTime")["exists"])
        self.assertFalse(os.path.exists(c.partie.journal_file))

    def test_journal_lisible(self):
        commun.install(self)
        c, win = commun.controller(), FauxWindows()
        c.partie.sys, c.partie.sleep, c.partie._start_monitor = win, lambda s: None, lambda: None
        c.task_partie_start({"apps": {}, "others": [], "options": {}})
        self.assertIsInstance(json.loads(Path(c.partie.journal_file).read_text(encoding="utf-8"))["paused"], list)
        c.task_partie_stop()
        self.assertEqual(c.partie.state, "idle")


if __name__ == "__main__":
    unittest.main(verbosity=1)
