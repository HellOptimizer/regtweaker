# -*- coding: utf-8 -*-
"""Aperçu de l'interface dans un navigateur, sans rien modifier sur le PC.

Lit l'état réel (réglages, bilan, applications au démarrage) avec une sauvegarde dans un dossier temporaire, puis
sert ui/ avec une fausse API pywebview qui rejoue ces données : les interrupteurs basculent à l'écran seulement.
Usage : python -X utf8 tools/apercu.py [port]   (8793 par défaut ; capture : ajouter --captures)"""
import functools
import http.server
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ["REGTWEAKER_DATA_DIR"] = tempfile.mkdtemp(prefix="rt-apercu-")  # jamais la vraie sauvegarde
sys.path.insert(0, str(ROOT))
import RegTweaker as RT  # noqa: E402
from rtcore import bilan  # noqa: E402

c = RT.Controller(admin=True)
c._init_state()
c.refresh_startup()
startup = [c._startup_public(i) for i in c.startup_items.values()]
cleanup = []  # tailles réelles des fichiers à nettoyer (lecture seule)
for item in RT.CLEANUP_ITEMS:
    try:
        size = RT.scan_item(item["id"])
    except Exception:
        size = None
    cleanup.append({"kind": "cleanup_item", "id": item["id"], "size": size, "locked": False,
                    "sizeText": RT.format_size(size) if size is not None else None})
snapshot = {"describe": c.describe(), "bilan": bilan.checks(c.statuses, sum(1 for i in startup if i["enabled"])),
            "startup": startup, "cleanup": cleanup}

MOCK = """<script>
const SNAP = %s;
const queue = [{kind: "ready"}, {kind: "startup", items: SNAP.startup}, {kind: "bilan", items: SNAP.bilan},
  ...SNAP.cleanup, {kind: "cleanup_done", items: SNAP.cleanup}];
const statuses = SNAP.describe.statuses;
window.pywebview = {api: {
  init: async () => SNAP.describe,
  poll: async () => queue.splice(0),
  set_tweak: async (id, on) => { statuses[id] = on ? "on" : "off";
    setTimeout(() => queue.push({kind: "tweak", id, status: statuses[id]}), 250); return {ok: true}; },
  bilan: async () => { setTimeout(() => queue.push({kind: "bilan", items: SNAP.bilan}), 300); return {ok: true}; },
  fix: async (ids) => { queue.push({kind: "toast", level: "info", text: "Aperçu : " + ids.join(", ") + " seraient corrigés."}); return {ok: true}; },
  apply_recommended: async () => ({ok: true}), undo_all: async () => ({ok: true}), refresh_startup: async () => ({ok: true}),
  set_startup: async () => ({ok: true}), scan_cleanup: async () => ({ok: true}), clean: async () => ({ok: true}),
  set_restore_point: async (e) => ({enabled: e}), open_site: async () => {}, open_uri: async () => {}, open_folder: async () => {},
  open_overlay: async () => ({ok: true}), open_overlay_help: async () => ({ok: true}),
  open_support: async () => ({ok: true}),
  copy_report: async () => ({ok: true, lines: 40}), save_report: async () => ({ok: false, cancelled: true}),
  export_selection: async () => ({ok: true, count: Object.values(statuses).filter((s) => s === "on").length, path: "aperçu"}),
  import_selection: async () => ({ok: true, file: "RegTweaker_reglages.json", total: 6, already: 2, unknown: 1, locked: [],
    todo: SNAP.describe.tweaks.filter((t) => statuses[t.id] !== "on").slice(0, 3).map((t) => t.id)
      .concat(SNAP.describe.tweaks.filter((t) => t.advanced && statuses[t.id] !== "on").slice(0, 1).map((t) => t.id))}),
  apply_selection: async (ids) => { ids.forEach((id) => { statuses[id] = "on"; queue.push({kind: "tweak", id, status: "on"}); });
    queue.push({kind: "result", action: "import", ok: ids.length, failed: 0, names: []}); return {ok: true}; },
  check_update: async () => new Promise((ok) => setTimeout(() => ok(location.hash === "#maj" ?
    {ok: true, current: "3.2.1", latest: "3.3.0", newer: true, date: "2027-02-15", release: "https://github.com/HellOptimizer/regtweaker/releases"} :
    {ok: true, current: "3.2.1", latest: "3.2.1", newer: false, date: "2026-12-13", release: ""}), 700)),
}};
addEventListener("DOMContentLoaded", () => dispatchEvent(new Event("pywebviewready")));
</script>""" % json.dumps(snapshot, ensure_ascii=False).replace("</", "<\\/")


class Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.split("?")[0] in ("/", "/index.html"):
            html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8").replace('<script src="app.js">', MOCK + '<script src="app.js">')
            data = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        super().do_GET()

    def log_message(self, *args):
        pass


port = int(next((a for a in sys.argv[1:] if a.isdigit()), 8793))
print(f"Aperçu : http://localhost:{port}/", flush=True)
http.server.ThreadingHTTPServer(("127.0.0.1", port), functools.partial(Handler, directory=str(ROOT / "ui"))).serve_forever()
