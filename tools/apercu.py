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
            "startup": startup, "cleanup": cleanup, "partieScan": c.partie.scan()}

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
  reapply: async () => { SNAP.describe.suivi.drift.forEach((id) => { statuses[id] = "on"; queue.push({kind: "tweak", id, status: "on"}); });
    queue.push({kind: "result", action: "reapply", ok: SNAP.describe.suivi.drift.length, failed: 0});
    queue.push({kind: "suivi", ...SNAP.describe.suivi, drift: []}); return {ok: true}; },
  forget_drift: async () => { queue.push({kind: "suivi", ...SNAP.describe.suivi, drift: []}); return {ok: true}; },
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
  // priorité au jeu : relevé réel du PC (lecture seule) ; démarrage et fin simulés à l'écran seulement
  partie_scan: async () => { setTimeout(() => queue.push({kind: "partie_scan", ...SNAP.partieScan}), 200); return {ok: true}; },
  partie_prefs: async () => ({ok: true}),
  partie_start: async (choices) => { apercuPartie(choices); return {ok: true}; },
  partie_stop: async () => { apercuFin(); return {ok: true}; },
  check_update: async () => new Promise((ok) => setTimeout(() => ok(location.hash === "#maj" ?
    {ok: true, current: "3.2.1", latest: "3.3.0", newer: true, date: "2027-02-15", release: "https://github.com/HellOptimizer/regtweaker/releases"} :
    {ok: true, current: "3.2.1", latest: "3.2.1", newer: false, date: "2026-12-13", release: ""}), 700)),
}};
let liveTimer = 0;
function apercuPartie(choices) {
  const scan = SNAP.partieScan, d = SNAP.describe.partie;
  const closed = scan.apps.filter((a) => a.running && !a.protected && choices.apps[a.id])
    .map((a) => ({name: d.apps.find((x) => x.id === a.id).name, memory: a.memory}))
    .concat(scan.others.filter((o) => choices.others.includes(o.name)).map((o) => ({name: o.title || o.name, memory: o.memory})));
  const freed = closed.reduce((s, c) => s + c.memory, 0);
  const avail = scan.memory.avail;
  queue.push({kind: "job", state: "start", label: d.name, detail: d.subtitle});
  setTimeout(() => {
    queue.push({kind: "job", state: "end"});
    const session = {started: Date.now() / 1000 - (location.hash === "#jeu-actif" ? 754 : 0), closed, kept: [],
      games: [], paused: choices.options.updates ? ["Windows Update"] : [], power: choices.options.power ? "Performances optimales" : null,
      guard: 0, notes: [], measures: {before: {avail}, after: {avail: avail + freed}, memoryFreed: freed, cpuFreed: 3.4}};
    queue.push({kind: "partie_state", ...d, state: "active", session});
    queue.push({kind: "result", action: "partie_start", ok: true, session});
    let n = 0;
    clearInterval(liveTimer);
    liveTimer = setInterval(() => queue.push({kind: "partie_live", avail: avail + freed, total: scan.memory.total,
      cpu: 6.2, processes: scan.processes - closed.length * 4, game: ++n > 1 ? "jeu-exemple.exe" : null,
      gamePriority: n > 1 ? "Haute" : null, guard: n > 3 ? 1 : 0, elapsed: 0}), 1500);
  }, 900);
}
function apercuFin() {
  clearInterval(liveTimer);
  const d = SNAP.describe.partie;
  queue.push({kind: "partie_state", ...d, state: "idle", session: null, last: {durationText: "12 min", closed: 3, reopened: 2,
    memoryFreed: 1.2e9, guard: 1, restored: ["Windows Update", "Mode d'alimentation « Équilibré »"], problems: [], auto: false}});
  queue.push({kind: "result", action: "partie_stop", summary: {durationText: "12 min", problems: []}});
}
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
