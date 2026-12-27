# -*- coding: utf-8 -*-
"""Tests du suivi (rtcore/suivi.py), sans Windows : aucune valeur du registre n'est lue ni écrite.
Usage : python tests/test_suivi.py"""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rtcore.suivi import MEASURES_MAX, Suivi  # noqa: E402

BILAN = [
    {"id": "power", "state": "warn"},
    {"id": "ram", "state": "ok"},
    {"id": "net-type", "state": "info"},
]


class SuiviTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="rt-suivi-")

    def launch(self, statuses, windows="26300.1"):
        suivi = Suivi(self.folder)
        suivi.load()
        suivi.start(statuses, windows)
        return suivi

    def test_premier_lancement_ne_signale_rien(self):
        suivi = self.launch({"a": "on", "b": "off"})
        self.assertEqual(suivi.drift, [])
        self.assertEqual(suivi.data["en_marche"], ["a"])

    def test_reglage_remis_par_windows(self):
        self.launch({"a": "on", "b": "on", "c": "off"})
        suivi = self.launch({"a": "off", "b": "on", "c": "off"}, "26300.2")
        self.assertEqual(suivi.drift, ["a"])
        public = suivi.public()
        self.assertEqual((public["windowsAvant"], public["windowsMaintenant"]), ("26300.1", "26300.2"))

    def test_partiellement_applique_est_signale(self):
        self.launch({"a": "on"})
        self.assertEqual(self.launch({"a": "partial"}).drift, ["a"])

    def test_etat_illisible_ou_reglage_absent_non_signale(self):
        self.launch({"a": "on", "b": "on", "c": "on"})
        self.assertEqual(self.launch({"a": "denied", "b": "unknown"}).drift, [])

    def test_signalement_conserve_tant_que_rien_n_est_decide(self):
        self.launch({"a": "on"})
        self.launch({"a": "off"})
        self.assertEqual(self.launch({"a": "off"}).drift, ["a"])

    def test_choix_dans_regtweaker(self):
        self.launch({"a": "on", "b": "on"})
        suivi = self.launch({"a": "off", "b": "off"})
        suivi.mark("a", True)  # remis en marche
        suivi.forget(["b"])  # laissé comme ça
        self.assertEqual(suivi.drift, [])
        self.assertEqual(self.launch({"a": "on", "b": "off"}).drift, [])
        suivi = self.launch({"a": "on", "b": "off"})
        suivi.mark("a", False)  # coupé par l'utilisateur : ce n'est pas un réglage perdu
        self.assertEqual(self.launch({"a": "off", "b": "off"}).drift, [])

    def test_tout_annuler_repart_de_l_etat_du_pc(self):
        suivi = self.launch({"a": "on", "b": "on"})
        suivi.reset({"a": "off", "b": "on"})
        self.assertEqual(self.launch({"a": "off", "b": "on"}).drift, [])

    def test_fichier_abime(self):
        for content in ("", "{", "[]", '{"format": 9}', '{"format": 1, "bilans": [1, {"date": 3}]}'):
            Path(self.folder, "suivi.json").write_text(content, encoding="utf-8")
            suivi = self.launch({"a": "on"})
            self.assertEqual(suivi.drift, [])
            self.assertEqual(suivi.data["bilans"], [])

    def test_un_releve_par_passage_puis_comparaison(self):
        suivi = self.launch({})
        suivi.add_measure(BILAN)
        suivi.add_measure(BILAN)
        self.assertEqual(len(suivi.data["bilans"]), 1)
        self.assertIsNone(suivi.compare())
        self.assertNotIn("net-type", suivi.data["bilans"][0]["points"])
        suivi.data["bilans"][0]["date"] = (datetime.now() - timedelta(days=3)).isoformat()
        suivi.add_measure([{"id": "power", "state": "ok"}, {"id": "ram", "state": "warn"}, {"id": "disk", "state": "warn"}])
        result = suivi.compare()
        self.assertEqual((result["corriges"], result["nouveaux"]), (["power"], ["ram"]))
        self.assertEqual([b["warn"] for b in suivi.public()["bilans"]], [1, 2])

    def test_historique_borne_et_sans_donnee_personnelle(self):
        suivi = self.launch({})
        suivi.data["bilans"] = [{"date": f"2026-01-{d:02d}T10:00:00", "points": {"ram": "ok"}} for d in range(1, 31)]
        suivi.add_measure(BILAN)
        self.assertEqual(len(suivi.data["bilans"]), MEASURES_MAX)
        saved = json.loads(Path(self.folder, "suivi.json").read_text(encoding="utf-8"))
        self.assertEqual(set(saved), {"format", "windows", "vu_le", "en_marche", "bilans"})


if __name__ == "__main__":
    unittest.main()
