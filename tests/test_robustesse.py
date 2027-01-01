# -*- coding: utf-8 -*-
"""Versions de Windows, droits, fichiers abîmés, sécurité des commandes, export et recherche de mise à jour.
  cd tests && python -X utf8 -m unittest test_robustesse"""
import io
import json
import os
import re
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import commun
from commun import ROOT, controller, dump, values

import RegTweaker as RT
from rtcore import backup, bilan, catalog, cleanup, ecriture, externe, miseajour, overlays, partage, registry, reparer, session, startup

BUILDS = {"Windows 10 22H2": 19045, "11 21H2": 22000, "11 23H2": 22631, "11 24H2": 26100, "11 25H2": 26200, "11 26H2": 26300,
          "11 26H1": 28000, "version à venir": 32000}
SOURCES = [ROOT / "RegTweaker.py", *sorted((ROOT / "rtcore").glob("*.py"))]
JUNK = ["", " ", "{", "[]", "null", "3", '"texte"', "\x00\x00\x00", "{}", '{"version": "abc"}', '{"entries": [1]}',
        '{"version": 3, "entries": [{}]}', '{"version": 3, "entries": [{"key": 4, "value_name": null}]}', '{"version": null, "entries": []}',
        '{"format": 1, "actions": [3, {"id": "x"}]}', '{"format": 1, "en_marche": 5, "bilans": 2}', '{"ignored": "x", "version": 2}', "é" * 5000]


class VersionsTest(unittest.TestCase):
    def test_chaque_version_de_windows(self):
        """Tout activer puis tout annuler, sur chaque version : le registre revient à la valeur près."""
        for name, build in BUILDS.items():
            with self.subTest(name):
                commun.install(self)
                c = controller(build=build)
                before = values()
                for tweak in c.catalog:
                    self.assertTrue(c._set(tweak, True), tweak.id)
                wrong = [t.id for t in c.catalog if catalog.tweak_status(t) != "on"]
                self.assertEqual(wrong, [])
                c.task_undo_all()
                self.assertEqual(values(), before)

    def test_windows_10_sans_reglages_de_windows_11(self):
        ids = {t.id for t in catalog.build_catalog(19045)}
        for only11 in ("taskbar_left", "end_task", "compact_explorer", "context_menu"):
            self.assertNotIn(only11, ids, only11)
        self.assertGreater(len(ids), 25)

    def test_textes_du_catalogue(self):
        for build in BUILDS.values():
            tweaks = catalog.build_catalog(build)
            self.assertEqual(len({t.id for t in tweaks}), len(tweaks))
            self.assertEqual(len({t.name for t in tweaks}), len(tweaks))
            for t in tweaks:
                self.assertTrue(t.name and t.description, t.id)
                self.assertTrue(t.description.rstrip().endswith((".", "»", "…")), t.id)
                self.assertFalse(t.recommended and t.advanced, t.id)


class DroitsTest(unittest.TestCase):
    def test_sans_droits_administrateur(self):
        """Rien n'est écrit dans la partie commune du registre, et chaque refus est expliqué."""
        commun.install(self)
        c = controller(admin=False)
        before = {k: v for k, v in values().items() if "HKLM" in k.upper() or "LOCAL_MACHINE" in k.upper()}
        for tweak in c.catalog:
            c.task_set_tweak(tweak.id, True)
        c.task_apply_recommended()
        c.task_repair([x.id for x in reparer.CHECKS])
        c.task_fix(["power", "game_mode"])
        c.task_cleanup([i["id"] for i in cleanup.ITEMS if i["admin"]])
        after = {k: v for k, v in values().items() if "HKLM" in k.upper() or "LOCAL_MACHINE" in k.upper()}
        self.assertTrue(before)
        self.assertEqual(after, before)
        refused = [e for e in c.drain() if e["kind"] == "tweak" and e.get("error")]
        self.assertEqual(len(refused), sum(t.hklm for t in c.catalog))

    def test_registre_refuse(self):
        """Un antivirus ou une stratégie refuse chaque écriture : aucune valeur ne change, aucune action n'est notée."""
        commun.install(self)
        c = controller()
        before = values()
        with mock.patch("rtcore.ecriture.write_value", side_effect=PermissionError(13, "Accès refusé")):
            for tweak in c.catalog:
                if not tweak.extern:
                    c._set(tweak, True)
        self.assertEqual(values(), before)
        self.assertEqual([a for a in c.historique.actions if a["changes"]], [])


    def test_reglage_protege_par_windows(self):
        """Windows 11 refuse l'écriture du réglage des Widgets, même à un administrateur : rien n'est annoncé comme abîmé,
        et l'utilisateur sait où le faire."""
        commun.install(self)
        c = controller()
        before, write = values(), registry.write_value

        def refuse(key, name, *args):
            if name == "AllowNewsAndInterests":
                raise PermissionError(13, "Accès refusé")
            return write(key, name, *args)
        with mock.patch("rtcore.ecriture.write_value", refuse):
            self.assertFalse(c._set(c.by_id["widgets"], True))
        self.assertEqual(values(), before)
        error = [e for e in c.drain() if e["kind"] == "tweak"][-1]["error"]
        self.assertIn("Paramètres", error)
        self.assertEqual(c.tweak_public(c.by_id["widgets"])["settings"], "ms-settings:taskbar")
        with mock.patch("rtcore.ecriture.write_value", refuse):
            _, message = ecriture.apply([ecriture.Op(registry.normalize_key(c.by_id["widgets"].changes[0].key), "AllowNewsAndInterests", True, "REG_DWORD", 0)])
        self.assertNotIn("non remise", message)
        registry.write_value(catalog.POL_LM + r"\Dsh", "AllowNewsAndInterests", "REG_DWORD", 0)
        with mock.patch("rtcore.ecriture.write_value", refuse):  # déjà coupés : rien à écrire, donc rien à refuser
            self.assertTrue(c._set(c.by_id["widgets"], True))

    def test_choix_de_l_utilisateur_garde(self):
        """Recherche masquée en entier, Verr Num déjà actif autrement : appliquer le réglage n'y touche pas."""
        commun.install(self)
        keyboard = r"HKEY_USERS\.DEFAULT\Control Panel\Keyboard"
        registry.write_value(catalog.CV_CU + r"\Search", "SearchboxTaskbarMode", "REG_DWORD", 0)
        registry.write_value(keyboard, "InitialKeyboardIndicators", "REG_SZ", "2")
        c = controller()
        for ident in ("search_icon", "numlock"):
            c._set(c.by_id[ident], True)
            self.assertEqual(c.statuses[ident], "on")
        self.assertEqual(registry.read_data(catalog.CV_CU + r"\Search", "SearchboxTaskbarMode"), 0)
        self.assertEqual(registry.read_data(keyboard, "InitialKeyboardIndicators"), "2")


class FichiersAbimesTest(unittest.TestCase):
    @staticmethod
    def backup_name():
        """Le nom de la sauvegarde dépend de celui de la session."""
        return os.path.basename(controller().backup.path)

    def test_chaque_fichier_abime(self):
        """Coupure de courant, disque plein : quel que soit le contenu laissé, RegTweaker s'ouvre et reste utilisable."""
        commun.install(self)
        names = ("historique.json", "suivi.json", "preferences.json", "partie.json", "partie_en_cours.json",
                 r"startup_backup\mode_alimentation.json", "startup_backup\\" + self.backup_name())
        for name in names:
            for content in JUNK:
                with self.subTest(f"{name} : {content[:30]!r}"):
                    data = tempfile.mkdtemp(prefix="rt-abime-")
                    (Path(data) / "startup_backup").mkdir()
                    (Path(data) / name).write_text(content, encoding="utf-8")
                    with mock.patch.dict(os.environ, REGTWEAKER_DATA_DIR=data):
                        c = RT.Controller(admin=True)
                        c.ensure_restore_point, c._live_apply = (lambda: None), (lambda t: None)
                        c._init_state(background=False)
                        json.dumps(c.describe(), default=str)
                        c.task_set_tweak("extensions", True)
                        self.assertEqual(c.statuses["extensions"], "on")
                        c.task_undo_all()
                        self.assertEqual(c.statuses["extensions"], "off")

    def test_sauvegarde_abimee_conservee(self):
        """Une sauvegarde illisible n'est jamais écrasée : elle reste à côté."""
        commun.install(self)
        data = tempfile.mkdtemp(prefix="rt-abime-")
        folder = Path(data) / "startup_backup"
        folder.mkdir()
        (folder / self.backup_name()).write_text("{abîmé", encoding="utf-8")
        with mock.patch.dict(os.environ, REGTWEAKER_DATA_DIR=data):
            c = RT.Controller(admin=True)
            c._init_state(background=False)
        self.assertIn("{abîmé", [p.read_text(encoding="utf-8") for p in folder.iterdir()])

    def test_disque_plein(self):
        """Sauvegarde impossible à écrire : aucun réglage n'est modifié."""
        commun.install(self)
        c = controller()
        before = dump()
        with mock.patch.object(backup.os, "fsync", side_effect=OSError(28, "Espace insuffisant sur le disque")):
            with self.assertRaises(OSError):
                c.task_set_tweak("extensions", True)
        self.assertEqual(dump(), before)


class SecuriteTest(unittest.TestCase):
    def test_commandes_par_leur_chemin(self):
        """Appelée par son seul nom, une commande serait cherchée d'abord à côté de RegTweaker.exe."""
        call = re.compile(r"(?:subprocess\.\w+|Popen)\(\s*\[\s*[\"'](\w+)")
        loose = re.compile(r"ctypes\.(?:windll\.(\w+)|WinDLL\(\s*[\"'](\w+))")
        known = {"kernel32", "user32", "advapi32", "shell32", "shlwapi", "ntdll", "gdi32"}  # toujours prises dans System32 par Windows
        for path in SOURCES:
            text = path.read_text(encoding="utf-8")
            self.assertEqual(call.findall(text), [], path.name)
            self.assertEqual({a or b for a, b in loose.findall(text)} - known, set(), path.name)
            self.assertNotIn("shell=True", text, path.name)
            self.assertIsNone(re.search(r"\b(eval|exec|os\.system)\(", text), path.name)

    def test_programmes_de_windows_trouves(self):
        for name in ("powercfg", "bcdedit", "netsh", "schtasks", "shutdown", "powershell", "explorer", "tasklist", "notepad"):
            path = externe.tool(name)
            self.assertTrue(os.path.isabs(path), name)
            if not commun.WINE:
                self.assertTrue(os.path.isfile(path), path)

    def test_adresses_ouvertes(self):
        """L'interface ne peut faire ouvrir que Paramètres, le site et le dépôt."""
        api, opened = RT.Api(mock.Mock()), []
        with mock.patch.object(RT.os, "startfile", opened.append, create=True):
            for uri in ("calc.exe", "file:///C:/Windows", "https://helloptimizer.fr.exemple.com/", "https://exemple.com", "javascript:1", r"\\serveur\x",
                        "https://github.com/autre/depot", "", None, "ms-settings:windowsupdate", "https://helloptimizer.fr/guide"):
                api.open_uri(uri)
            api.open_overlay("inconnu")
            api.open_overlay_help("inconnu")
        self.assertEqual(opened, ["ms-settings:windowsupdate", "https://helloptimizer.fr/guide"])

    def test_options_de_demarrage_limitees(self):
        for name in ("path", "systemroot", "recoveryenabled", "", "nx & calc"):
            with self.assertRaises(ValueError):
                externe.bcd_write(name, None)

    def test_nettoyage_hors_des_dossiers_prevus(self):
        for path in ("", "C:\\", r"C:\Windows", r"C:\Windows\System32", r"C:\Users", r"C:\Users\x\Documents", "Temp", r"\\serveur\partage\x"):
            self.assertFalse(cleanup._safe_root(path), path)
        with mock.patch.object(cleanup.os.path, "isdir", return_value=True):
            for path in ("C:\\", "D:\\Temp", r"C:\Windows\System32", r"C:\Users\x\Documents", r"D:\AMD\Jeux", r"C:\Sauvegardes\DXCache"):
                self.assertFalse(cleanup._safe_root(path), path)

    def test_textes_du_systeme_echappes(self):
        """Nom d'application, titre de fenêtre ou valeur du registre : jamais insérés tels quels dans la page."""
        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        for field in (r"i\.display", r"i\.publisher", r"i\.command", r"o\.title", r"o\.name", r"v\.before", r"v\.after", r"v\.now"):
            for found in re.finditer(r"\$\{\s*" + field + r"\s*\}", js):
                line = js[js.rfind("\n", 0, found.start()) + 1:js.find("\n", found.end())]
                self.fail(f"texte non échappé : {line.strip()[:120]}")


class EnMemeTempsTest(unittest.TestCase):
    def test_releve_pendant_une_reparation(self):
        """Le relevé tourne dans son propre fil : il ne doit jamais faire manquer une réparation."""
        windows = commun.install(self)
        c = controller()
        stop, errors = threading.Event(), []

        def scans():
            while not stop.is_set():
                try:
                    reparer.scan(True)
                except Exception as error:
                    errors.append(error)
        threads = [threading.Thread(target=scans) for _ in range(3)]
        for t in threads:
            t.start()
        try:
            for _ in range(15):
                windows.bcd.update(useplatformclock="Yes", numproc="4")
                c.task_repair(["horloge", "limites"])
                self.assertFalse({"useplatformclock", "numproc"} & set(windows.bcd))
        finally:
            stop.set()
            for t in threads:
                t.join()
        self.assertEqual(errors, [])

    def test_clics_rapides(self):
        """Marche, arrêt, marche… en rafale : l'état final est le dernier demandé, et tout s'annule."""
        commun.install(self)
        c = controller()
        before, api = values(), RT.Api(c)
        for index in range(20):
            for ident in ("extensions", "tips", "usb_suspend", "hibernate"):
                api.set_tweak(ident, index % 2 == 0)
        commun.wait(c, 60)
        self.assertEqual({c.statuses[i] for i in ("extensions", "tips", "usb_suspend", "hibernate")}, {"off"})
        self.assertEqual(values(), before)


class PartageTest(unittest.TestCase):
    def read(self, content):
        path = os.path.join(tempfile.mkdtemp(), "x.json")
        Path(path).write_text(content, encoding="utf-8")
        return partage.read_selection(path, {"extensions", "tips"})

    def test_aller_retour(self):
        tweaks = catalog.build_catalog(26300)
        data = partage.selection_data(tweaks, {"extensions": "on", "tips": "partial", "start_ads": "on"}, "RegTweaker", "Windows 11")
        self.assertEqual(self.read(json.dumps(data)), (["extensions"], ["start_ads"]))

    def test_fichiers_refuses(self):
        good = {"format": partage.FORMAT, "version": 1, "reglages": ["extensions", "extensions", "inconnu", 4, None]}
        self.assertEqual(self.read(json.dumps(good)), (["extensions"], ["inconnu", "4", "None"]))
        self.assertEqual(self.read(json.dumps({**good, "version": "abc"}))[0], ["extensions"])
        for bad in ("", "{", "[]", "{}", json.dumps({**good, "format": "autre"}), json.dumps({**good, "version": 2}), json.dumps({**good, "reglages": "x"})):
            with self.assertRaises(ValueError) as caught:
                self.read(bad)
            self.assertNotIn("invalid literal", str(caught.exception))
        with self.assertRaises(ValueError):
            partage.read_selection(r"Z:\absent\x.json", set())

    def test_rapport_sans_donnee_personnelle(self):
        commun.install(self)
        c = controller()
        c.refresh_repair()
        text = c.report_text()
        for private in (os.environ.get("USERNAME"), os.environ.get("COMPUTERNAME"), os.environ.get("USERPROFILE")):
            if private and private.lower() not in ("root", "user", "admin"):
                self.assertNotIn(private.lower(), text.lower().replace("nom d'utilisateur", ""))

    def test_export_reg(self):
        """Le fichier .reg exporté reprend chaque type de valeur, lisible par l'Éditeur du Registre."""
        commun.install(self)
        key = r"HKEY_CURRENT_USER\Software\Essai"
        rows = [("texte", "REG_SZ", 'C:\\a "b"'), ("dword", "REG_DWORD", 4294967295), ("qword", "REG_QWORD", 5), ("liste", "REG_MULTI_SZ", ["a", "é"]),
                ("binaire", "REG_BINARY", b"\x02\xff"), ("variable", "REG_EXPAND_SZ", "%windir%"), ("", "REG_SZ", "défaut")]
        for name, kind, data in rows:
            registry.write_value(key, name, kind, data)
        store = backup.BackupStore(os.path.join(tempfile.mkdtemp(), "s.json"), "x")
        store.new()
        store.ensure([catalog.Change(key, n, k, d) for n, k, d in rows] + [catalog.Change(key, "absente", "REG_SZ", "x")])
        path = os.path.join(tempfile.mkdtemp(), "x.reg")
        self.assertEqual(store.export_reg(path), 8)
        text = Path(path).read_text(encoding="utf-16")
        for line in ("Windows Registry Editor Version 5.00", f"[{key}]", '"texte"="C:\\\\a \\"b\\""', '"dword"=dword:ffffffff', '"qword"=hex(b):05,00,00,00,00,00,00,00',
                     '"liste"=hex(7):61,00,00,00,e9,00,00,00,00,00', '"binaire"=hex:02,ff', '@="défaut"', '"absente"=-'):
            self.assertIn(line, text)
        self.assertRegex(text, r'"variable"=hex\(2\):25,00,77,00')


class MiseAJourTest(unittest.TestCase):
    def check(self, answer, current="5.0.0"):
        side = {"side_effect": answer} if isinstance(answer, Exception) else {"return_value": mock.MagicMock(
            __enter__=lambda s: io.BytesIO(answer.encode("utf-8")), __exit__=lambda *a: False)}
        with mock.patch.object(miseajour.urllib.request, "urlopen", **side):
            return miseajour.check("HellOptimizer/regtweaker", current)

    def test_versions(self):
        for tag, newer in (("v5.0.0", False), ("v4.0.0", False), ("v5.0.1", True), ("v5.1", True), ("5.10.0", True), ("v10.0.0", True)):
            result = self.check(json.dumps({"tag_name": tag, "published_at": "2027-01-02T10:00:00Z"}))
            self.assertEqual((result["ok"], result["newer"]), (True, newer), tag)
        self.assertTrue(self.check('{"tag_name": "v5.0.0"}', current="4.0.0")["newer"])

    def test_reponses_impossibles(self):
        for answer in ("", "<html>", "{}", '{"tag_name": null}', "null", "[]", urllib.error.URLError("hors ligne"), TimeoutError(),
                       *(urllib.error.HTTPError("u", code, "x", {}, None) for code in (403, 404, 500))):
            result = self.check(answer)
            self.assertFalse(result["ok"], answer)
            self.assertTrue(result["error"].strip())


class LectureTest(unittest.TestCase):
    """Sorties de commandes dans d'autres langues, et réponses vides ou inattendues."""

    def test_sorties_traduites(self):
        cases = {"Receive Window Auto-Tuning Level    : disabled": "disabled", "Autom. Abstimmungsgrad Empfangsfenster : normal": "normal",
                 "Niveau de réglage automatique de la fenêtre de réception    : highlyrestricted ": "highlyrestricted", "": None, "RSS : enabled": None}
        for line, wanted in cases.items():
            with mock.patch.object(externe, "run", return_value="Recherche...\n\n" + line + "\nECN Capability : disabled\n"):
                self.assertEqual(externe.autotuning_read(), wanted, line)
        for text in ("", "erreur", "a : 0x00000064"):
            with mock.patch.object(externe, "run", return_value=text):
                self.assertIsNone(externe.cpu_max_read())
                self.assertIsNone(externe.scheme_read())
                self.assertEqual(externe.bcd_options(), {})
        english = "Windows Boot Loader\nidentifier              {current}\nnumproc                 4\nuseplatformclock        Yes\ntestsigning             No\n"
        with mock.patch.object(externe, "run", return_value=english):
            self.assertEqual(externe.bcd_options(), {"numproc": "4", "useplatformclock": "Yes", "testsigning": "No"})

    def test_commande_absente_ou_refusee(self):
        with self.assertRaises(OSError):
            externe_run("commande-qui-n-existe-pas")
        commun.install(self)
        with mock.patch.object(externe, "run", side_effect=OSError("Accès refusé.")):
            scan = reparer.scan(True)
            self.assertEqual(scan["checked"], len(reparer.CHECKS))
            self.assertTrue(any("options de démarrage" in u for u in scan["unread"]))

    def test_taches_abimees(self):
        for data in (b"", b"<", b"\xff\xfe", "<Task/>".encode("utf-16"), b"\x00" * 50):
            self.assertIsNone(startup.parse_task(data))

    def test_bilan_sans_reponse_de_windows(self):
        """PowerShell bloqué, pas de carte NVIDIA, pas de réseau : le bilan se contente de ce qu'il sait lire."""
        commun.install(self)
        with mock.patch.object(bilan, "wmi", return_value={}), mock.patch.object(bilan, "nvidia", return_value={}), \
                mock.patch.object(bilan, "gateway", return_value=None), mock.patch.object(overlays, "_running", return_value=set()):
            items = bilan.checks({}, None, None)
        self.assertTrue(all(i["title"] and i["state"] in ("ok", "warn", "info") for i in items))

    def test_session(self):
        self.assertTrue(session.boot_time())
        if not commun.WINE:
            self.assertRegex(session.process_sid(), r"^S-1-5-")
            self.assertIsNotNone(session.logon_time())
            self.assertIsNone(session.other_user())


externe_run = externe.run  # la vraie fonction, avant que les tests ne la remplacent

if __name__ == "__main__":
    unittest.main(verbosity=1)
