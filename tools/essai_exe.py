# -*- coding: utf-8 -*-
"""Essai réel de dist/RegTweaker.exe sans rien modifier : lancé sans élévation (RunAsInvoker, --no-elevate), données
dans un dossier temporaire, aucune action dans la fenêtre. Capture la fenêtre, relit le journal, ferme l'application.
Usage : python -X utf8 tools/essai_exe.py"""
import ctypes
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import ImageGrab

ROOT = Path(__file__).resolve().parents[1]
data = tempfile.mkdtemp(prefix="rt-essai-")
env = dict(os.environ, __COMPAT_LAYER="RunAsInvoker", REGTWEAKER_DATA_DIR=data)
proc = subprocess.Popen([str(ROOT / "dist" / "RegTweaker.exe"), "--no-elevate"], env=env)
user32 = ctypes.windll.user32


def window_of(pid):
    """Grande fenêtre visible appartenant à l'exe ou à ses processus enfants (l'exe PyInstaller se relance)."""
    import ctypes.wintypes as wt
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          f"(Get-CimInstance Win32_Process | ? {{ $_.ParentProcessId -eq {pid} -or $_.ProcessId -eq {pid} }}).ProcessId"],
                         capture_output=True, text=True)
    pids = {int(x) for x in out.stdout.split() if x.isdigit()}
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def cb(h, _):
        owner = wt.DWORD()
        user32.GetWindowThreadProcessId(h, ctypes.byref(owner))
        r = wt.RECT()
        user32.GetWindowRect(h, ctypes.byref(r))
        if owner.value in pids and user32.IsWindowVisible(h) and r.right - r.left > 600:
            found.append(h)
        return True
    user32.EnumWindows(cb, 0)
    return found[0] if found else 0
hwnd = 0
for _ in range(60):
    time.sleep(0.5)
    hwnd = window_of(proc.pid)
    if hwnd:
        break
time.sleep(6)  # analyse, bilan
ok = bool(hwnd)
if hwnd:
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.6)
    rect = ctypes.wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
    ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom), all_screens=True).save(ROOT / "essai-exe.png")
alive = proc.poll() is None
proc.terminate()
logs = list((Path(data) / "logs").glob("*.log"))
print("fenêtre :", ok, "| encore en vie :", alive)
for line in (logs[0].read_text(encoding="utf-8").splitlines() if logs else []):
    print("  ", line[:160])
sys.exit(0 if ok and alive else 1)
