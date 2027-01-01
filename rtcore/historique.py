# -*- coding: utf-8 -*-
"""Historique des actions de RegTweaker, gardé d'un lancement à l'autre (historique.json).

Chaque action note les valeurs d'avant et d'après : elle s'annule séparément, même des mois plus tard, sans toucher au reste.
Ce que l'utilisateur ou Windows a changé depuis n'est jamais écrasé. Le fichier ne contient ni nom d'utilisateur ni nom
de PC."""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime

from .ecriture import same_state
from .registry import short_key

FORMAT = 1
MAX_ACTIONS = 600


def _display(state: dict) -> str:
    if not state.get("exists"):
        return "absente"
    data = state.get("data")
    if state.get("type") in ("REG_DWORD", "REG_QWORD"):
        return str(data)
    if isinstance(data, list):
        return " ; ".join(str(x) for x in data)
    return str(data) if str(data) else "(vide)"


class Historique:
    def __init__(self, root: str):
        self.path = os.path.join(root, "historique.json")
        self.lock = threading.RLock()
        self.actions = []

    def load(self):
        """Un fichier absent ou abîmé n'est jamais bloquant ; un fichier abîmé est gardé à côté."""
        with self.lock:
            self.actions = []
            try:
                with open(self.path, encoding="utf-8") as handle:
                    data = json.load(handle)
                if not isinstance(data, dict) or data.get("format") != FORMAT:
                    raise ValueError("format inattendu")
                self.actions = [a for a in data.get("actions") or [] if self._valid(a)][-MAX_ACTIONS:]
            except FileNotFoundError:
                pass
            except (OSError, ValueError, TypeError, AttributeError):
                try:
                    os.replace(self.path, self.path + ".abime")
                except OSError:
                    pass

    @staticmethod
    def _valid(action) -> bool:
        return (isinstance(action, dict) and isinstance(action.get("id"), int) and isinstance(action.get("date"), str)
                and isinstance(action.get("changes"), list) and isinstance(action.get("label"), str))

    def save(self):
        with self.lock:
            temporary = self.path + ".tmp"
            with open(temporary, "w", encoding="utf-8") as handle:
                json.dump({"format": FORMAT, "actions": self.actions}, handle, ensure_ascii=False, indent=1)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)

    # ---------------------------------------------------------------- actions
    def add(self, kind: str, label: str, changes=(), extern=(), ref="", on=None, restart=None) -> dict | None:
        """Note une action qui a vraiment changé quelque chose ; une action sans effet n'est pas notée."""
        changes, extern = list(changes), [e for e in extern if e]
        if not changes and not extern:
            return None
        with self.lock:
            action = {"id": (self.actions[-1]["id"] + 1) if self.actions else 1,
                      "date": datetime.now().replace(microsecond=0).isoformat(), "kind": kind, "label": label, "ref": ref,
                      "on": on, "restart": restart, "changes": changes, "extern": extern, "undone": ""}
            self.actions.append(action)
            del self.actions[:-MAX_ACTIONS]
            self.save()
            return action

    def get(self, ident) -> dict | None:
        return next((a for a in self.actions if a["id"] == ident), None)

    def mark_undone(self, action: dict):
        with self.lock:
            action["undone"] = datetime.now().replace(microsecond=0).isoformat()
            self.save()

    def waiting(self, restart: str, since: datetime | None) -> list:
        """Noms des réglages changés depuis `since` (démarrage du PC, ouverture de session…) et qui attendent donc encore
        le suivant. Un réglage remis ensuite dans son état d'avant n'attend plus rien."""
        if since is None:
            return []
        first, last, owner, names = {}, {}, {}, []
        with self.lock:
            for action in self.actions:
                if action.get("restart") != restart:
                    continue
                try:
                    done = datetime.fromisoformat(action["date"]) > since
                    undone = bool(action.get("undone")) and datetime.fromisoformat(action["undone"]) > since
                except ValueError:
                    continue
                if undone and not done:  # action ancienne, annulée depuis
                    names.append(action["label"])
                if not done or action.get("undone"):
                    continue
                parts = [((c["key"].lower(), c["name"].lower()), c["before"], c["after"]) for c in action["changes"]]
                parts += [((e["id"], ""), {"exists": True, "data": e["before"]}, {"exists": True, "data": e["after"]})
                          for e in action.get("extern") or []]
                for key, before, after in parts:
                    first.setdefault(key, before)
                    last[key], owner[key] = after, action["label"]
        names += [owner[k] for k in last if not same_state(first[k], last[k])]
        return list(dict.fromkeys(names))

    # ---------------------------------------------------------------- interface
    @staticmethod
    def public_action(action: dict) -> dict:
        values = [{"key": short_key(c["key"]), "name": c["name"] or "(par défaut)", "before": _display(c["before"]),
                   "after": _display(c["after"])} for c in action["changes"]]
        values += [{"key": "Commande de Windows", "name": e["id"], "before": e["before"] or "absente",
                    "after": e["after"] or "absente"} for e in action.get("extern") or []]
        return {"id": action["id"], "date": action["date"], "kind": action["kind"], "label": action["label"],
                "ref": action.get("ref") or "", "on": action.get("on"), "undone": action.get("undone") or "", "values": values}

    def public(self, limit=200) -> list:
        with self.lock:
            return [self.public_action(a) for a in reversed(self.actions[-limit:])]
