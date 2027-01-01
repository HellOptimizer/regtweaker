# -*- coding: utf-8 -*-
"""Le bilan avec des mesures fictives, et les garde-fous du nettoyage. Usage : python tests/test_bilan.py"""
import copy
import os
import tempfile
import time
import unittest
from pathlib import Path

from commun import controller, install

from rtcore import bilan, cleanup, overlays, registry

GOOD = {
    "memory": [{"Speed": 6000, "ConfiguredClockSpeed": 6000, "SMBIOSMemoryType": 34, "Capacity": 16 * 2 ** 30, "DeviceLocator": f"DIMM_{x}2",
                "BankLabel": ""} for x in "AB"],
    "gpu": [{"Name": "NVIDIA GeForce RTX 4070", "DriverVersion": "32.0.15.9000", "DriverDate": "2099-01-01"}],
    "guard": {"SecurityServicesRunning": [0]}, "cs": {"AutomaticManagedPagefile": True}, "pf": [{"Name": "C:\\pagefile.sys", "AllocatedBaseSize": 4096}],
    "os": {"FreePhysicalMemory": 20_000_000, "TotalVisibleMemorySize": 32_000_000, "TotalVirtualMemorySize": 40_000_000, "FreeVirtualMemory": 25_000_000},
    "disk": {"FriendlyName": "SSD de test", "MediaType": "SSD", "BusType": "NVMe", "HealthStatus": "Healthy"},
    "net": {"Name": "Carte de test", "Media": "802.3", "Speed": "2.5 Gbps"}, "adv": [], "cpu": {"total": 3.0, "top": "explorer", "topPct": 1.0},
    "boot": [{"Date": "2026-12-30", "Ms": 21400}, {"Date": "2026-12-28", "Ms": 24900}],
}
NVIDIA = {"name": "RTX 4070", "temp": 41.0, "vram": 12282, "throttle": False, "bar1": 16384, "lanes": 16, "lanes_max": 16}


class BilanTest(unittest.TestCase):
    def setUp(self):
        install(self)
        self.wmi, self.nv, self.statuses = copy.deepcopy(GOOD), dict(NVIDIA), {t.id: "on" for t in controller().catalog}
        self.screens, self.drives, self.leftovers, self.support = [(165, 165, "2560 × 1440")], [], 0, ("26H2", "10/10/2028", 600)
        fakes = {"wmi": lambda: self.wmi, "nvidia": lambda: self.nv, "tpm_state": lambda: "2.0", "gateway": lambda: "192.168.1.1",
                 "ping": lambda gw: [0] * 20, "screens": lambda: self.screens, "other_drives": lambda s: self.drives,
                 "windows_support": lambda: self.support, "primary_adapter": lambda: "NVIDIA GeForce RTX 4070", "on_battery_device": lambda: False,
                 "active_scheme": lambda: (bilan.ULTIMATE, "Performances optimales"), "recent_crashes": lambda: (0, None), "reboot_pending": lambda: False}
        for name, fake in fakes.items():
            old = getattr(bilan, name)
            setattr(bilan, name, fake)
            self.addCleanup(setattr, bilan, name, old)
        for name in ("detect", "game_bar_installed"):
            self.addCleanup(setattr, overlays, name, getattr(overlays, name))
        overlays.detect, overlays.game_bar_installed = (lambda: []), (lambda: True)
        registry.write_value(r"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Control\SecureBoot\State", "UEFISecureBootEnabled", "REG_DWORD", 1)

    def points(self):
        return {i["id"]: i for i in bilan.checks(self.statuses, 3, self.leftovers)}

    def test_pc_bien_regle(self):
        points = self.points()
        self.assertEqual([i for i, p in points.items() if p["state"] == "warn" and i != "disk"], [])
        for ident in ("ram-channel", "pcie", "windows", "leftovers", "boot", "windowed"):
            self.assertIn(ident, points)
        self.assertEqual(points["boot"]["reading"], "21 s")

    def test_freins_signales(self):
        self.wmi["memory"] = self.wmi["memory"][:1]
        self.nv.update(lanes=4)
        self.wmi["net"]["Speed"] = "100 Mbps"
        self.wmi["adv"] = [{"RegistryKeyword": "*EEE", "DisplayName": "Ethernet à économie d'énergie", "Value": "1"}]
        self.statuses["nic_saving"] = "off"
        self.screens.append((60, 144, "1920 × 1080"))
        self.drives = [("D:", 20 * 2 ** 30, 1000 * 2 ** 30)]
        self.support, self.leftovers = ("24H2", "13/10/2026", -80), 2
        points = self.points()
        for ident in ("ram-channel", "pcie", "net-type", "nic", "disk-d", "windows", "leftovers"):
            self.assertEqual(points[ident]["state"], "warn", ident)
        self.assertEqual(points["nic"]["fix"], "nic_saving")
        self.assertEqual(points["display-2"]["state"], "info")
        self.assertEqual(points["leftovers"]["action"]["page"], "repair")

    def test_carte_x8_ou_mesures_absentes(self):
        self.nv.update(lanes=8)
        self.assertEqual(self.points()["pcie"]["state"], "info")
        self.wmi, self.nv, self.screens, self.leftovers = {}, {}, [], None
        points = self.points()  # rien de mesurable : le bilan reste debout
        self.assertNotIn("ram-channel", points)
        self.assertNotIn("leftovers", points)


class NettoyageTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="rt-menage-"))
        self.saved = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(self.saved)))
        os.environ.update(LOCALAPPDATA=str(self.home / "AppData" / "Local"), SystemDrive=str(self.home), SystemRoot=str(self.home / "Windows"))

    def put(self, path, age=0, size=1000):
        file = self.home / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"x" * size)
        os.utime(file, (time.time() - age, time.time() - age))
        return file

    def test_caches_de_shaders(self):
        gone = [self.put("AppData/Local/D3DSCache/ab/1.idx"), self.put("AppData/LocalLow/NVIDIA/PerDriverVersion/DXCache/a.nvph"),
                self.put("AppData/Local/AMD/DxCache/b.bin")]
        kept = [self.put("AppData/Local/NVIDIA/reglages.json"), self.put("AppData/Local/AMD/CN/profils.xml"), self.put("AppData/Local/Jeu/sauvegarde.sav")]
        self.assertEqual(cleanup.scan("shader_cache"), 3000)
        self.assertEqual(cleanup.clean("shader_cache"), (3000, 0))
        self.assertFalse(any(f.exists() for f in gone))
        self.assertTrue(all(f.exists() for f in kept))

    def test_fichiers_de_plantage(self):
        dump, small = self.put("Windows/MEMORY.DMP"), self.put("Windows/Minidump/010127.dmp")
        self.put("AppData/Local/CrashDumps/jeu.exe.dmp")
        self.assertEqual(cleanup.clean("crash_dumps")[0], 2000)
        self.assertFalse(dump.exists())
        self.assertTrue(small.exists())  # le bilan compte les écrans bleus avec ces petits fichiers

    def test_dossiers_inattendus_refuses(self):
        for path in ("Documents", "AppData/Local/Jeu", "DXCache"):
            (self.home / path).mkdir(parents=True, exist_ok=True)
            self.assertFalse(cleanup._safe_root(str(self.home / path)), path)
        self.assertFalse(cleanup._safe_root("C:\\"))
        self.assertFalse(cleanup._safe_root(""))

    def test_fichiers_recents_gardes(self):
        os.environ["TEMP"] = str(self.home / "AppData" / "Local" / "Temp")
        old, new = self.put("AppData/Local/Temp/vieux.tmp", age=2 * 86400), self.put("AppData/Local/Temp/neuf.tmp")
        cleanup.clean("user_temp")
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())


if __name__ == "__main__":
    unittest.main()
