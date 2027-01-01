# -*- coding: utf-8 -*-
"""L'interface dans un navigateur, pour la retoucher et la tester.

  python -X utf8 tools/apercu.py [port]            le vrai moteur sur une clé de test du registre : tout se clique, rien
                                                   n'est changé dans Windows (commandes de Windows simulées)
  python -X utf8 tools/apercu.py [port] --reel     les vraies données du PC, en lecture seule : les boutons ne font rien
  … --exemple                                      avec la clé de test : un PC déjà réglé, avec des points à réparer

L'interface appelle le moteur par HTTP au lieu de pywebview. Le serveur n'écoute que sur ce PC (127.0.0.1)."""
import functools
import http.server
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REAL = "--reel" in sys.argv
os.environ["REGTWEAKER_DATA_DIR"] = tempfile.mkdtemp(prefix="rt-apercu-")  # jamais la vraie sauvegarde
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

SHIM = """<script>
window.pywebview = { api: new Proxy({}, { get: (_, name) => async (...args) => {
  const answer = await fetch("/api/" + name, { method: "POST", body: JSON.stringify(args) });
  return answer.json();
} }) };
addEventListener("DOMContentLoaded", () => dispatchEvent(new Event("pywebviewready")));
</script>"""
READ_ONLY = {"init", "poll", "details", "profile", "bilan", "refresh_startup", "scan_cleanup", "scan_repair", "partie_scan"}


def real():
    import RegTweaker as RT

    return RT.Api(RT.Controller(admin=True))


def sandbox():
    import commun
    import exemple

    commun.install()
    exemple.avant(full="--exemple" in sys.argv)
    c = commun.controller()
    c.started = False
    del c.refresh_startup
    exemple.apres(c, full="--exemple" in sys.argv)
    import RegTweaker as RT

    return RT.Api(c)


api = real() if REAL else sandbox()


class Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.split("?")[0] in ("/", "/index.html"):
            html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8").replace('<script src="app.js">', SHIM + '<script src="app.js">')
            return self.answer(html.encode("utf-8"), "text/html; charset=utf-8")
        super().do_GET()

    def do_POST(self):
        name = self.path.removeprefix("/api/")
        args = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or "[]")
        if name.startswith("_") or not hasattr(api, name):
            return self.send_error(404)
        if name == "init":  # chaque page ouverte refait le premier relevé
            api._c.started = False
        result = getattr(api, name)(*args) if not REAL or name in READ_ONLY else {"ok": False, "error": "Aperçu en lecture seule."}
        self.answer(json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def answer(self, data, kind):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    port = int(next((a for a in sys.argv[1:] if a.isdigit()), 8793))
    print(f"Aperçu : http://localhost:{port}/", flush=True)
    http.server.ThreadingHTTPServer(("127.0.0.1", port), functools.partial(Handler, directory=str(ROOT / "ui"))).serve_forever()
