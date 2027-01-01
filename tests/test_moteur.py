# -*- coding: utf-8 -*-
"""Tests du moteur sur une clé de test du registre (sous Windows, ou sous Wine). Usage : python tests/test_moteur.py"""
import json
import os
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from commun import controller, dump, install, saved, values, wait

import RegTweaker as RT  # noqa: E402
from rtcore import bilan, catalog, ecriture, externe, partage, profils, registry, reparer, startup  # noqa: E402
from rtcore.ecriture import Op  # noqa: E402

HKCU, HKLM = "HKEY_CURRENT_USER", "HKEY_LOCAL_MACHINE"


class EcritureTest(unittest.TestCase):
    def setUp(self):
        install(self)

    def test_tout_ou_rien(self):
        registry.write_value(HKCU + r"\A", "garde", "REG_SZ", "avant")
        before = dump()
        ops = [Op(HKCU + r"\A", "garde", True, "REG_SZ", "après"), Op(HKCU + r"\B\C", "neuve", True, "REG_DWORD", 1),
               Op(HKCU + r"\A", "fausse", True, "REG_DWORD", "pas un nombre")]
        done, error = ecriture.apply(ops)
        self.assertEqual(done, [])
        self.assertIn("fausse", error)
        self.assertEqual(dump(), before)

    def test_annulation_n_ecrase_pas_un_changement_plus_recent(self):
        key = HKCU + r"\A"
        done, error = ecriture.apply([Op(key, "x", True, "REG_DWORD", 1), Op(key, "y", True, "REG_DWORD", 1)])
        self.assertEqual(error, "")
        registry.write_value(key, "x", "REG_DWORD", 7)  # changé ensuite par quelqu'un d'autre
        result = ecriture.undo(done)
        self.assertEqual(len(result["kept"]), 1)
        self.assertEqual(registry.read_value(key, "x")["data"], 7)
        self.assertFalse(registry.read_value(key, "y")["exists"])

    def test_cles_creees_puis_retirees(self):
        before = values()
        done, _ = ecriture.apply([Op(HKCU + r"\Neuf\Deux\Trois", "x", True, "REG_SZ", "1")])
        ecriture.undo(done)
        self.assertEqual(values(), before)
        self.assertFalse(registry.key_exists(HKCU + r"\Neuf"))

    def test_utilisateur_de_la_session(self):
        registry.use_sandbox(None)
        registry.use_user("S-1-5-21-1-2-3-1001")
        try:
            hive, sub = registry.split_key(HKCU + r"\Software\X")
            self.assertEqual(sub, r"S-1-5-21-1-2-3-1001\Software\X")
            self.assertEqual(hive, registry.HIVES["HKEY_USERS"])
            self.assertEqual(registry.split_key(HKLM + r"\SOFTWARE")[1], "SOFTWARE")
        finally:
            registry.use_user(None)


class CatalogueTest(unittest.TestCase):
    def setUp(self):
        self.windows = install(self)

    def test_chaque_reglage_s_active_et_revient_a_l_identique(self):
        for build in (19045, 22631, 26100, 26300):
            with self.subTest(build=build):
                install()
                c = controller(build)
                before, hibernate = values(), externe.hibernate_read()
                for t in c.catalog:
                    self.assertEqual(c.statuses[t.id], "off", t.id)
                    self.assertTrue(c._set(t, True), t.id)
                    self.assertEqual(c.statuses[t.id], "on", t.id)
                    self.assertTrue(c._set(t, False), t.id)
                    self.assertEqual(c.statuses[t.id], "off", t.id)
                self.assertEqual(values(), before)
                self.assertEqual(externe.hibernate_read(), hibernate)

    def test_valeur_d_origine_differente_retablie(self):
        key = catalog.ADV
        registry.write_value(key, "LaunchTo", "REG_DWORD", 3)
        c = controller()
        t = c.by_id["this_pc"]
        c._set(t, True)
        c._set(t, False)
        self.assertEqual(registry.read_value(key, "LaunchTo")["data"], 3)

    def test_deja_regle_avant_regtweaker(self):
        """L'origine est déjà le réglage : l'arrêter remet la valeur par défaut de Windows."""
        registry.write_value(catalog.ADV, "HideFileExt", "REG_DWORD", 0)
        c = controller()
        self.assertEqual(c.statuses["extensions"], "on")
        c._set(c.by_id["extensions"], False)
        self.assertEqual(registry.read_value(catalog.ADV, "HideFileExt")["data"], 1)

    def test_option_partagee_dans_une_valeur_texte(self):
        key, name = catalog.GPU_PREFERENCES, "DirectXUserGlobalSettings"
        registry.write_value(key, name, "REG_SZ", "VRROptimizeEnable=0;SwapEffectUpgradeEnable=0;AutoHDREnable=1;")
        c = controller()
        t = c.by_id["windowed_games"]
        c._set(t, True)
        self.assertEqual(registry.read_value(key, name)["data"], "VRROptimizeEnable=0;SwapEffectUpgradeEnable=1;AutoHDREnable=1;")
        registry.write_value(key, name, "REG_SZ", "VRROptimizeEnable=1;SwapEffectUpgradeEnable=1;AutoHDREnable=1;")
        c._set(t, False)  # l'option VRR changée entre-temps dans Windows est gardée
        self.assertEqual(registry.read_value(key, name)["data"], "VRROptimizeEnable=1;SwapEffectUpgradeEnable=0;AutoHDREnable=1;")

    def test_carte_reseau_deja_a_zero_non_touchee(self):
        key = catalog.NET_CLASS_KEY + r"\0001"
        c = controller()
        t = c.by_id["nic_saving"]
        c._set(t, True)
        self.assertEqual(c.statuses["nic_saving"], "on")
        c._set(t, False)
        self.assertEqual([registry.read_value(key, n)["data"] for n in ("*EEE", "EnableGreenEthernet", "GigaLite")], ["1", "1", "0"])

    def test_deja_plus_loin_que_le_reglage(self):
        """Recherche déjà masquée en entier : on ne propose pas de remettre une icône."""
        registry.write_value(catalog.CV_CU + r"\Search", "SearchboxTaskbarMode", "REG_DWORD", 0)
        self.assertEqual(controller().statuses["search_icon"], "on")

    def test_wifi_ecarte(self):
        key = catalog.NET_CLASS_KEY + r"\0001"
        registry.write_value(key, "*PhysicalMediaType", "REG_DWORD", 9)
        registry.write_value(key, "*EEE", "REG_SZ", "1")
        self.assertEqual(catalog.ethernet_saving([("0001", "Wi-Fi")]), [])

    def test_identifiants_uniques_et_textes(self):
        c = controller()
        ids = [t.id for t in c.catalog]
        self.assertEqual(len(ids), len(set(ids)))
        seen = {}
        for t in c.catalog:
            self.assertTrue(t.name and t.description.endswith("."), t.id)
            self.assertNotIn("  ", t.description + t.note, t.id)
            for change in t.changes:
                self.assertNotIn(change.ident, seen, f"{t.id} et {seen.get(change.ident)} écrivent la même valeur")
                seen[change.ident] = t.id


class VeilleProlongeeTest(unittest.TestCase):
    def setUp(self):
        self.windows = install(self)

    def test_le_fichier_disparait_puis_revient(self):
        c = controller()
        t = c.by_id["hibernate"]
        c._set(t, True)
        self.assertFalse(os.path.exists(self.windows.hiberfil))
        self.assertEqual(c.statuses["hibernate"], "on")
        c._set(t, False)
        self.assertTrue(os.path.exists(self.windows.hiberfil))
        self.assertEqual(c.statuses["hibernate"], "off")

    def test_defaut_de_la_version_4_repere_et_corrige(self):
        registry.write_value(catalog.POWER, "HibernateEnabled", "REG_DWORD", 0)  # ce que la 4.0.0 écrivait
        c = controller()
        self.assertEqual(c.statuses["hibernate"], "partial")
        c._set(c.by_id["hibernate"], True)
        self.assertEqual(c.statuses["hibernate"], "on")
        self.assertFalse(os.path.exists(self.windows.hiberfil))

        self.assertEqual(self.windows.calls[-3:], ["powercfg /hibernate off", "powercfg /hibernate on", "powercfg /hibernate off"])
        c.task_undo_action(c.historique.actions[-1]["id"])
        self.assertEqual(c.statuses["hibernate"], "on")  # le fichier orphelin n'est pas un état à recréer

    def test_refus_de_windows(self):
        c = controller()
        self.windows.fail.add("powercfg")
        self.assertFalse(c._set(c.by_id["hibernate"], True))
        self.assertEqual(c.statuses["hibernate"], "off")
        self.assertEqual(c.historique.actions, [])


class HistoriqueTest(unittest.TestCase):
    def setUp(self):
        self.windows = install(self)

    def test_annuler_une_action_precise(self):
        c = controller()
        before = values()
        c.task_set_tweak("extensions", True)
        c.task_set_tweak("start_ads", True)
        first = c.historique.actions[0]
        c.task_undo_action(first["id"])
        self.assertEqual(c.statuses["extensions"], "off")
        self.assertEqual(c.statuses["start_ads"], "on")
        c.task_undo_action(c.historique.actions[1]["id"])
        self.assertEqual(values(), before)
        self.assertEqual(c.suivi.data["en_marche"], [])

    def test_garde_d_un_lancement_a_l_autre(self):
        c = controller()
        c.task_set_tweak("hidden_files", True)
        again = RT.Historique(c.paths.root)
        again.load()
        self.assertEqual(again.public()[0]["label"], c.by_id["hidden_files"].name)
        self.assertEqual(again.public()[0]["values"][0]["after"], "1")
        text = Path(c.paths.root, "historique.json").read_text(encoding="utf-8")
        for private in (os.environ.get("USERNAME") or "¤", os.environ.get("COMPUTERNAME") or "¤"):
            self.assertNotIn(private, text)

    def test_fichier_abime_mis_de_cote(self):
        folder = os.environ["REGTWEAKER_DATA_DIR"]
        for content in ("", "{", "[]", '{"format": 9}'):
            path = Path(folder, "historique.json")
            path.write_text(content, encoding="utf-8")
            h = RT.Historique(folder)
            h.load()
            self.assertEqual(h.actions, [])
            self.assertTrue(Path(str(path) + ".abime").exists())

    def test_ce_qui_attend_un_redemarrage(self):
        c = controller()
        hour = datetime.now() - timedelta(hours=1)
        c.task_set_tweak("usb_suspend", True)
        self.assertEqual(c.historique.waiting("reboot", hour), [c.by_id["usb_suspend"].name])
        c.task_set_tweak("usb_suspend", False)  # remis comme avant : plus rien à attendre
        self.assertEqual(c.historique.waiting("reboot", hour), [])
        c.task_set_tweak("usb_suspend", True)
        self.assertEqual(c.historique.waiting("reboot", datetime.now() + timedelta(minutes=1)), [])

    def test_explorateur_d_un_autre_compte(self):
        """Ouvert avec le mot de passe d'un autre compte : relancer l'Explorateur d'ici ouvrirait son bureau à lui."""
        c = controller()
        item = next(t for t in c.catalog if t.restart == "explorer")
        c.other = {"sid": "S-1-5-21-0", "name": "Salon", "profile": ""}
        since, RT.shell_started = RT.shell_started, lambda: datetime.now() - timedelta(hours=1)
        self.addCleanup(setattr, RT, "shell_started", since)
        c._set(item, True)
        c.push_pending()
        self.assertEqual(c.pending["explorer"], [])
        self.assertIn(item.name, c.pending["session"])

    def test_tout_annuler(self):
        c = controller()
        before = values()
        for t in c.catalog:
            c._set(t, True)
        c._power_on()
        self.windows.bcd["useplatformclock"] = "Yes"
        c.refresh_repair()
        c.task_repair(["horloge"])
        c.task_undo_all()
        self.assertEqual(values(), before)
        self.assertTrue(all(s == "off" for s in c.statuses.values()), c.statuses)
        self.assertEqual(self.windows.scheme, bilan.BALANCED)
        self.assertTrue(os.path.exists(self.windows.hiberfil))
        self.assertNotIn("useplatformclock", self.windows.bcd)  # une réparation n'est pas défaite par « Tout annuler »
        self.assertTrue(all(a["undone"] for a in c.historique.actions if a["kind"] != "reparation"))

    def test_sauvegarde_abimee_reprise_dans_sa_copie(self):
        c = controller()
        c.task_set_tweak("extensions", True)
        Path(c.backup.path).write_text('{"version": 3, "ent', encoding="utf-8")
        store = RT.BackupStore(c.backup.path, "x")
        self.assertTrue(store.load())
        self.assertTrue(store.recovered)
        self.assertGreater(store.stats()["captured"], 50)


class ReparerTest(unittest.TestCase):
    def setUp(self):
        self.windows = install(self)

    def ids(self, admin=True):
        return [i["id"] for i in reparer.scan(admin)["items"]]

    def test_windows_par_defaut_ne_signale_rien(self):
        for key, name, kind, value in DEFAULTS:
            registry.write_value(key, name, kind, value)
        self.assertEqual(self.ids(), [])

    def test_chaque_point_trouve_corrige_et_annule(self):
        for ident, setup in BROKEN.items():
            with self.subTest(point=ident):
                self.windows = install()
                for key, name, kind, value in DEFAULTS:
                    registry.write_value(key, name, kind, value)
                setup(self.windows)
                c = controller(adapters=False)
                broken, bcd = values(), dict(self.windows.bcd)
                self.assertEqual(self.ids(), [ident])
                if ident == "hosts":
                    continue
                c.task_repair([ident])
                self.assertEqual(self.ids(), [], ident)
                c.task_undo_action(c.historique.actions[-1]["id"])
                self.assertEqual(self.windows.bcd, bcd)
                self.assertEqual(values(), broken)
                self.assertEqual(self.ids(), [ident])

    def test_tous_les_points_sont_testes(self):
        self.assertEqual({c.id for c in reparer.CHECKS}, set(BROKEN))

    def test_blocage_d_edge_non_signale(self):
        """Ces adresses ne servent qu'aux mises à jour d'Edge : un blocage voulu, sans effet sur Windows Update."""
        Path(self.windows.folder, "hosts").write_text("127.0.0.1 msedge.b.tlu.dl.delivery.mp.microsoft.com\n", encoding="utf-8")
        self.assertEqual(self.ids(), [])

    def test_pause_normale_non_signalee(self):
        end = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        registry.write_value(reparer.WU_UX, "PauseUpdatesExpiryTime", "REG_SZ", end)
        self.assertEqual(self.ids(), [])

    def test_reglages_de_regtweaker_jamais_signales(self):
        c = controller()
        for t in c.catalog:
            c._set(t, True)
        self.assertEqual(self.ids(), [])

    def test_ignorer(self):
        registry.write_value(reparer.MEMORY, "LargeSystemCache", "REG_DWORD", 1)
        c = controller()
        c.refresh_repair()
        self.assertEqual(c.leftovers(), 1)
        c.set_ignored("memoire", True)
        self.assertEqual(c.leftovers(), 0)
        self.assertEqual(saved(c, "preferences.json")["ignored"], ["memoire"])


def _reg(key, name, kind, value):
    return lambda w: registry.write_value(key, name, kind, value)


def _bcd(**options):
    return lambda w: w.bcd.update(options)


def _hosts(w):
    Path(w.folder, "hosts").write_text("# commentaire\n127.0.0.1 localhost\n0.0.0.0 fe2.update.microsoft.com # bloqué\n", encoding="utf-8")


DEFAULTS = [
    (reparer.MEMORY, "DisablePagingExecutive", "REG_DWORD", 0),
    (reparer.MEMORY, "LargeSystemCache", "REG_DWORD", 0),
    (reparer.MEMORY, "ClearPageFileAtShutdown", "REG_DWORD", 0),
    (reparer.MEMORY, "PagingFiles", "REG_MULTI_SZ", ["?:\\pagefile.sys"]),
    (reparer.MEMORY + r"\PrefetchParameters", "EnablePrefetcher", "REG_DWORD", 3),
    (reparer.CONTROL, "SvcHostSplitThresholdInKB", "REG_DWORD", 0x380000),
    (reparer.CONTROL, "WaitToKillServiceTimeout", "REG_SZ", "5000"),
    (reparer.CONTROL + r"\PriorityControl", "Win32PrioritySeparation", "REG_DWORD", 2),
    (reparer.CONTROL + r"\FileSystem", "DisableDeleteNotification", "REG_DWORD", 0),
    (reparer.HKLM + reparer.SYSTEM_POLICIES, "EnableLUA", "REG_DWORD", 1),
    (reparer.HKLM + reparer.SYSTEM_POLICIES, "ConsentPromptBehaviorAdmin", "REG_DWORD", 5),
    (reparer.FIREWALL + r"\StandardProfile", "EnableFirewall", "REG_DWORD", 1),
    (reparer.FIREWALL + r"\PublicProfile", "EnableFirewall", "REG_DWORD", 1),
] + [(reparer.SERVICES + "\\" + n, "Start", "REG_DWORD", d) for n, (_, d) in reparer.ESSENTIAL.items()]

BROKEN = {
    "outils": _reg(HKCU + reparer.SYSTEM_POLICIES, "DisableTaskMgr", "REG_DWORD", 1),
    "windows_update": _reg(reparer.WU + r"\AU", "NoAutoUpdate", "REG_DWORD", 1),
    "pause": _reg(reparer.WU_UX, "PauseUpdatesExpiryTime", "REG_SZ", "2077-01-01T00:00:00Z"),
    "version": lambda w: [registry.write_value(reparer.WU, n, k, v) for n, k, v in
                          (("TargetReleaseVersion", "REG_DWORD", 1), ("TargetReleaseVersionInfo", "REG_SZ", "22H2"),
                           ("ProductVersion", "REG_SZ", "Windows 11"))],
    "services": _reg(reparer.SERVICES + r"\wuauserv", "Start", "REG_DWORD", 4),
    "store": _reg(HKLM + r"\Software\Policies\Microsoft\WindowsStore", "RemoveWindowsStore", "REG_DWORD", 1),
    "limites": _bcd(numproc="4"),
    "echange": _reg(reparer.MEMORY, "PagingFiles", "REG_MULTI_SZ", []),
    "hosts": _hosts,
    "defender": _reg(reparer.DEFENDER, "DisableAntiSpyware", "REG_DWORD", 1),
    "uac": _reg(HKLM + reparer.SYSTEM_POLICIES, "EnableLUA", "REG_DWORD", 0),
    "smartscreen": _reg(reparer.POLICIES + r"\Windows\System", "EnableSmartScreen", "REG_DWORD", 0),
    "parefeu": _reg(reparer.FIREWALL + r"\PublicProfile", "EnableFirewall", "REG_DWORD", 0),
    "demarrage_securite": _bcd(testsigning="Yes", nx="AlwaysOff"),
    "failles": lambda w: [registry.write_value(reparer.MEMORY, n, "REG_DWORD", 3) for n in
                          ("FeatureSettingsOverride", "FeatureSettingsOverrideMask")],
    "tcp": lambda w: setattr(w, "autotuning", "disabled"),
    "processeur": lambda w: setattr(w, "cpu_max", 99),
    "horloge": _bcd(useplatformclock="Yes", disabledynamictick="Yes"),
    "tdr": _reg(reparer.CONTROL + r"\GraphicsDrivers", "TdrLevel", "REG_DWORD", 0),
    "trim": _reg(reparer.CONTROL + r"\FileSystem", "DisableDeleteNotification", "REG_DWORD", 1),
    "prefetch": _reg(reparer.MEMORY + r"\PrefetchParameters", "EnablePrefetcher", "REG_DWORD", 0),
    "fermeture": _reg(reparer.DESKTOP, "HungAppTimeout", "REG_SZ", "1000"),
    "memoire": _reg(reparer.MEMORY, "ClearPageFileAtShutdown", "REG_DWORD", 1),
    "ipv6": _reg(reparer.SERVICES + r"\Tcpip6\Parameters", "DisabledComponents", "REG_DWORD", 0xFF),
    "premier_plan": _reg(reparer.CONTROL + r"\PriorityControl", "Win32PrioritySeparation", "REG_DWORD", 24),
    "svchost": _reg(reparer.CONTROL, "SvcHostSplitThresholdInKB", "REG_DWORD", 33554432),
}


class DemarrageTest(unittest.TestCase):
    TASK = ('<?xml version="1.0" encoding="UTF-16"?><Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">'
            "<Triggers><{trigger}><Enabled>true</Enabled></{trigger}></Triggers><Settings><Enabled>{on}</Enabled></Settings>"
            "<Actions><Exec><Command>{command}</Command></Exec></Actions></Task>")

    def setUp(self):
        self.windows = install(self)

    def task(self, trigger="LogonTrigger", on="true", command=r"C:\Absent\app.exe"):
        return self.TASK.format(trigger=trigger, on=on, command=command).encode("utf-16")

    def test_lecture_d_une_tache(self):
        self.assertEqual(startup.parse_task(self.task())["enabled"], True)
        self.assertEqual(startup.parse_task(self.task(on="false"))["enabled"], False)
        self.assertIsNone(startup.parse_task(self.task("CalendarTrigger")))
        self.assertIsNone(startup.parse_task(b"n'importe quoi"))

    def test_taches_de_microsoft_jamais_proposees(self):
        root = Path(startup.TASKS_ROOT)
        (root / "Microsoft" / "Windows").mkdir(parents=True)
        (root / "Editeur").mkdir()
        (root / "Microsoft" / "Windows" / "Interne").write_bytes(self.task())
        (root / "Editeur" / "Mise a jour").write_bytes(self.task())
        items = startup._task_items()
        self.assertEqual([i["name"] for i in items], [r"\Editeur\Mise a jour"])
        self.assertTrue(items[0]["missing"])
        c = controller()
        del c.refresh_startup
        c.refresh_startup()
        ident = r"task|\Editeur\Mise a jour"
        c.task_set_startup(ident, False)
        self.assertFalse(c.startup_items[ident]["enabled"])
        c.task_undo_action(c.historique.actions[-1]["id"])
        self.assertTrue(c.startup_items[ident]["enabled"])

    def test_application_classique_et_du_store(self):
        run = HKCU + r"\Software\Microsoft\Windows\CurrentVersion\Run"
        registry.write_value(run, "Exemple", "REG_SZ", r'"C:\Absent\exemple.exe" --auto')
        full = "Editeur.MonAppli_1.0.0.0_x64__abcdefgh12345"
        registry.write_value(startup.PACKAGES + r"\Repository\Packages" + "\\" + full, "DisplayName", "REG_SZ", "Mon appli")
        state = startup.PACKAGES + r"\SystemAppData\Editeur.MonAppli_abcdefgh12345\Lancement"
        registry.write_value(state, "State", "REG_DWORD", 2)
        gone = startup.PACKAGES + r"\SystemAppData\Partie.Ancienne_zzzz\Lancement"
        registry.write_value(gone, "State", "REG_DWORD", 2)
        c = controller()
        del c.refresh_startup
        c.refresh_startup()
        items = {i["display"]: i for i in c.startup_items.values()}
        self.assertEqual(set(items), {"Exemple", "Mon appli"})
        self.assertTrue(items["Exemple"]["missing"])
        before = dump()
        for name in items:
            self.assertTrue(items[name]["enabled"])
            c.task_set_startup(items[name]["id"], False)
            self.assertFalse(items[name]["enabled"])
        self.assertEqual(registry.read_value(state, "State")["data"], 1)
        for action in list(c.historique.actions):
            c.task_undo_action(action["id"])
        self.assertEqual(values(), {k: v for k, v in before.items() if v})


class DiversTest(unittest.TestCase):
    def setUp(self):
        self.windows = install(self)

    def test_choix_guide(self):
        c = controller()
        fixed = profils.choose(c.catalog, "jeu", ["sans_ia"])
        laptop = profils.choose(c.catalog, "portable", [])
        self.assertIn("mouse_accel", fixed)
        self.assertIn("recall", fixed)
        self.assertNotIn("power_throttling", laptop)
        known = {t.id for t in c.catalog}
        for group in profils.PCS + profils.ENVIES:
            self.assertFalse(set(group["ids"]) - known, group["id"])
        for pc in [p["id"] for p in profils.PCS]:
            chosen = profils.choose(c.catalog, pc, [e["id"] for e in profils.ENVIES])
            self.assertFalse([i for i in chosen if c.by_id[i].advanced])

    def test_canaux_de_la_memoire(self):
        def sticks(*names, kind=26, bank=""):
            return [{"SMBIOSMemoryType": kind, "DeviceLocator": n, "BankLabel": bank} for n in names]
        self.assertEqual(bilan.memory_channels(sticks("DIMM_A2", "DIMM_B2")), (2, 2))
        self.assertEqual(bilan.memory_channels(sticks("DIMM_A1", "DIMM_A2")), (2, 1))
        self.assertEqual(bilan.memory_channels(sticks("ChannelA-DIMM0", "ChannelB-DIMM0")), (2, 2))
        self.assertEqual(bilan.memory_channels(sticks("DIMM 1", bank="P0 CHANNEL A") + sticks("DIMM 1", bank="P0 CHANNEL B")), (2, 2))
        self.assertEqual(bilan.memory_channels(sticks("Controller0-ChannelA-DIMM1", "Controller1-ChannelB-DIMM1")), (2, 2))
        self.assertEqual(bilan.memory_channels(sticks("DIMM 0", "DIMM 1")), (2, 0))  # noms sans canal : on ne conclut rien
        self.assertEqual(bilan.memory_channels(sticks("DIMM_A2")), (1, 1))
        self.assertIsNone(bilan.memory_channels(sticks("Motherboard", kind=35)))  # LPDDR5 soudée

    def test_version_de_windows(self):
        key = HKLM + r"\SOFTWARE\Microsoft\Windows NT\CurrentVersion"
        for name, value in (("DisplayVersion", "24H2"), ("EditionID", "Core"), ("CurrentBuild", "26100")):
            registry.write_value(key, name, "REG_SZ", value)
        self.assertLess(bilan.windows_support(datetime(2027, 1, 1))[2], 0)
        self.assertGreater(bilan.windows_support(datetime(2026, 1, 1))[2], 0)
        registry.write_value(key, "EditionID", "REG_SZ", "EnterpriseS")
        self.assertIsNone(bilan.windows_support())

    def test_export_puis_import(self):
        c = controller()
        for i in ("extensions", "start_ads", "hibernate"):
            c._set(c.by_id[i], True)
        data = partage.selection_data(c.catalog, c.statuses, "RegTweaker", "Windows 11")
        path = Path(c.paths.root, "reglages.json")
        path.write_text(json.dumps(data), encoding="utf-8")
        install()
        RT.is_admin = lambda: True
        code = RT.headless(str(path))
        self.assertEqual(code, 0)
        self.assertEqual(registry.read_value(catalog.ADV, "HideFileExt")["data"], 0)
        self.assertEqual(externe.hibernate_read(), "on")  # réglage avancé : seulement avec --avances
        self.assertEqual(RT.headless(str(path), advanced=True), 0)
        self.assertEqual(externe.hibernate_read(), "off")
        self.assertEqual(RT.headless(str(Path(c.paths.root, "absent.json"))), 2)

    def test_api_ne_plante_pas(self):
        c = controller()
        api = RT.Api(c)
        state = api.init()
        wait(c)
        json.dumps(state, ensure_ascii=False)
        for t in c.catalog:
            rows = api.details(t.id)
            self.assertEqual(len(rows), len(t.changes))
            self.assertTrue(all({"key", "name", "value", "now", "origin"} <= set(r) for r in rows))
        api.set_tweak("extensions", True)
        wait(c)
        api.undo_action(c.historique.actions[-1]["id"])
        wait(c)
        self.assertEqual(c.statuses["extensions"], "off")
        json.dumps(c.drain(), ensure_ascii=False)


if __name__ == "__main__":
    unittest.main()
