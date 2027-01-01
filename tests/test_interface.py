# -*- coding: utf-8 -*-
"""L'interface dans un vrai navigateur, branchée sur le vrai moteur et une clé de test du registre.

  python tests/test_interface.py                       lance l'aperçu, puis les tests (Windows)
  python tests/test_interface.py http://127.0.0.1:8793 utilise un aperçu déjà lancé avec --exemple
Prérequis : pip install playwright, puis playwright install chromium"""
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PAGES = ["home", "bilan", "repair", "choose", "privacy", "ai", "desktop", "performance", "gaming", "startup", "cleanup", "history", "backup", "about", "jeu"]
bad, done = [], 0
OVERFLOW = """() => { const c = document.querySelector('#content'), edge = c.getBoundingClientRect().right;
  const nav = document.querySelector('.nav').getBoundingClientRect().right;
  return [...document.querySelectorAll('#page *, .nav *')].filter((e) => { const r = e.getBoundingClientRect();
    return r.width && r.height && r.right > (e.closest('.nav') ? nav : edge) + 1; }).map((e) => e.className || e.tagName).slice(0, 5); }"""


def check(label, ok, detail=""):
    global done
    done += 1
    if not ok:
        bad.append(f"{label} {detail}")
        print("  ÉCHEC", label, detail)


def run(url):
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 860})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(url)
        page.wait_for_function("document.querySelector('#splash').classList.contains('done') && S.bilan && S.repair && S.startup && !S.cleanScanning")
        status = lambda ident: page.evaluate("(i) => S.statuses[i]", ident)
        idle = lambda: page.wait_for_function("!S.busy.size && document.querySelector('#overlay').classList.contains('hidden')")

        # chaque page, aux deux thèmes et à trois largeurs
        for width, height in ((1280, 860), (980, 620), (1920, 1000)):
            page.set_viewport_size({"width": width, "height": height})
            for theme in ("dark", "light"):
                page.evaluate("(t) => { document.documentElement.dataset.theme = t; }", theme)
                for name in PAGES:
                    page.evaluate("(n) => go(n)", name)
                    found = page.evaluate(OVERFLOW)
                    check(f"{name} {width} {theme} : rien ne dépasse", not found, str(found))
                    unnamed = page.evaluate("() => [...document.querySelectorAll('#page button')].filter((b) => !(b.textContent.trim() || b.getAttribute('aria-label'))).length")
                    check(f"{name} : boutons nommés", unnamed == 0, str(unnamed))
        page.set_viewport_size({"width": 1280, "height": 860})

        # un réglage : en marche, détails, annulé depuis la notification, puis depuis l'historique
        page.evaluate("go('desktop')")
        before = status("compact_explorer")
        page.click("[data-tweak='compact_explorer']")
        page.wait_for_function("S.statuses.compact_explorer === 'on'")
        page.click("[data-details='compact_explorer']")
        page.wait_for_selector("#r-compact_explorer table")
        check("détails : trois colonnes de valeurs", "UseCompactMode" in page.inner_text("#r-compact_explorer"))
        page.click(".toast button")
        page.wait_for_function("S.statuses.compact_explorer === 'off'")
        check("annulé depuis la notification", before == status("compact_explorer"))
        page.click("[data-tweak='clock_seconds']")
        page.wait_for_function("S.statuses.clock_seconds === 'on'")
        page.evaluate("go('history')")
        page.click("[data-undo] >> nth=0")
        page.wait_for_function("S.statuses.clock_seconds === 'off'")
        page.wait_for_selector(".action.undone")
        page.keyboard.press("Control+z")
        check("Ctrl + Z propose d'annuler la dernière action", page.is_visible("#modal"))
        page.keyboard.press("Escape")

        # réparer : ignorer, signaler à nouveau, tout remettre
        page.evaluate("go('repair')")
        total = page.evaluate("repairList().length")
        check("des points à réparer", total > 1, str(total))
        page.click("[data-repair-hide] >> nth=0")
        page.wait_for_function("(n) => repairList().length === n - 1", arg=total)
        page.click("[data-repair-show]")
        page.wait_for_function("(n) => repairList().length === n", arg=total)
        page.click("[data-action='repair-all']")
        page.click("#modalActions button:last-child")
        page.wait_for_function("repairList().every((i) => i.caution)")
        idle()

        # choix guidé
        page.evaluate("go('choose')")
        page.click("[data-pc='portable']")
        page.wait_for_selector("[data-action='choose-apply']")
        check("portable : pas de réglage gourmand", "power_throttling" not in page.evaluate("S.picked"))
        page.click("[data-envie='calme']")
        page.wait_for_function("S.picked.includes('edge_ads')")
        page.click("[data-pick='edge_ads']")
        page.click("[data-action='choose-apply']")
        page.wait_for_function("S.statuses.diagnostics === 'on'")
        idle()
        check("réglage décoché laissé", status("edge_ads") == "off")

        # recherche, clavier
        page.keyboard.press("Control+f")
        page.keyboard.type("hpet")
        check("recherche : mène à Réparer", "Réparer" in page.inner_text("#page"))
        page.keyboard.press("Control+a")
        page.keyboard.type("latence")
        check("recherche : trouve la carte Ethernet", "Ethernet" in page.inner_text("#page"))
        page.keyboard.press("Escape")

        # démarrage
        page.evaluate("go('startup')")
        for i in range(page.locator("[data-startup]").count()):
            page.click(f"[data-startup] >> nth={i}")
            idle()
        check("démarrage : tout coupé", page.evaluate("S.startup.every((i) => !i.enabled)"))

        # veille prolongée : le défaut de la version 4 se répare d'un clic
        page.evaluate("openTweak('hibernate')")
        check("veille prolongée : partielle au départ", status("hibernate") == "partial")
        page.click("[data-tweak='hibernate']")
        page.wait_for_function("S.statuses.hibernate === 'on'")

        # tout annuler
        page.evaluate("go('backup')")
        page.click("[data-action='undo-all']")
        page.click("#modalActions button:last-child")
        page.wait_for_function("Object.entries(S.statuses).every(([i, s]) => s === 'off' || i === 'hibernate')")
        idle()
        check("aucune erreur dans la page", not errors, str(errors[:3]))
        browser.close()


if __name__ == "__main__":
    url = next((a for a in sys.argv[1:] if a.startswith("http")), "")
    server = None
    if not url:
        url = "http://127.0.0.1:8795"
        server = subprocess.Popen([sys.executable, "-X", "utf8", str(ROOT / "tools" / "apercu.py"), "8795", "--exemple"])
        time.sleep(8)
    try:
        run(url)
    finally:
        if server:
            server.terminate()
    print(f"{done} vérifications, {len(bad)} échec(s)")
    sys.exit(1 if bad else 0)
