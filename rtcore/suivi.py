# -*- coding: utf-8 -*-
"""Mémoire de RegTweaker d'un lancement à l'autre, dans un seul fichier (suivi.json) :

  * les réglages en marche, pour signaler ceux que Windows ou un autre logiciel a remis entre deux lancements ;
  * les relevés du bilan de performance, pour montrer ce qui a changé depuis le précédent.

Rien n'est écrit dans Windows ici, et le fichier ne contient ni nom d'utilisateur ni nom de PC.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timedelta

FORMAT = 1
MEASURES_MAX = 30
SAME_VISIT = timedelta(minutes=30)  # le bilan est relu après chaque changement : un seul relevé par passage
UNREADABLE = ("unknown", "denied")  # état illisible : on ne conclut rien


def _now() -> datetime:
    return datetime.now().replace(microsecond=0)


class Suivi:
    def __init__(self, root: str):
        self.path = os.path.join(root, "suivi.json")
        self.lock = threading.RLock()
        self.data = self._empty()
        self.known = False  # vrai si un lancement précédent a laissé un suivi
        self.previous = {}  # version de Windows et date du lancement précédent
        self.drift = []

    @staticmethod
    def _empty() -> dict:
        return {"format": FORMAT, "windows": "", "vu_le": "", "en_marche": [], "bilans": []}

    # ---------------------------------------------------------------- fichier
    def load(self):
        """Un fichier absent ou abîmé n'est jamais bloquant : le suivi repart de zéro."""
        with self.lock:
            try:
                with open(self.path, encoding="utf-8") as handle:
                    data = json.load(handle)
                if not isinstance(data, dict) or data.get("format") != FORMAT:
                    raise ValueError("format inattendu")
                clean = self._empty()
                clean["windows"] = str(data.get("windows") or "")
                clean["vu_le"] = str(data.get("vu_le") or "")
                clean["en_marche"] = [str(i) for i in data.get("en_marche") or []]
                clean["bilans"] = [b for b in data.get("bilans") or [] if self._valid(b)][-MEASURES_MAX:]
                self.data, self.known = clean, True
            except (OSError, ValueError, TypeError, AttributeError):
                self.data, self.known = self._empty(), False
            self.previous = {"windows": self.data["windows"], "vu_le": self.data["vu_le"]}

    @staticmethod
    def _valid(measure) -> bool:
        return isinstance(measure, dict) and isinstance(measure.get("date"), str) and isinstance(measure.get("points"), dict)

    def save(self):
        with self.lock:
            temporary = self.path + ".tmp"
            with open(temporary, "w", encoding="utf-8") as handle:
                json.dump(self.data, handle, ensure_ascii=False, indent=1)
            os.replace(temporary, self.path)

    # ---------------------------------------------------------------- réglages remis sans vous
    def start(self, statuses: dict, windows: str):
        """Au lancement : compare les réglages suivis avec l'état réel du PC, puis note ce passage."""
        with self.lock:
            if self.known:
                self.drift = [i for i in self.data["en_marche"] if self._lost(statuses.get(i))]
            else:  # premier lancement avec le suivi : il part de l'état actuel
                self.drift = []
                self.data["en_marche"] = [i for i, s in statuses.items() if s == "on"]
            # un réglage mis en marche ailleurs (guide suivi à la main) est suivi lui aussi
            self.data["en_marche"] += [i for i, s in statuses.items() if s == "on" and i not in self.data["en_marche"]]
            self.data["windows"], self.data["vu_le"] = windows, _now().isoformat()
            self.save()

    @staticmethod
    def _lost(status) -> bool:
        return status is not None and status != "on" and status not in UNREADABLE

    def mark(self, tweak_id: str, on: bool):
        """Un choix fait dans RegTweaker : il remplace l'ancien, et le réglage n'est plus signalé."""
        with self.lock:
            followed = self.data["en_marche"]
            if on and tweak_id not in followed:
                followed.append(tweak_id)
            elif not on and tweak_id in followed:
                followed.remove(tweak_id)
            if tweak_id in self.drift:
                self.drift.remove(tweak_id)
            self.save()

    def forget(self, ids):
        """« Laisser comme ça » : ces réglages ne sont plus suivis."""
        with self.lock:
            ids = set(ids)
            self.data["en_marche"] = [i for i in self.data["en_marche"] if i not in ids]
            self.drift = [i for i in self.drift if i not in ids]
            self.save()

    def reset(self, statuses: dict):
        """Après « Tout annuler » : le suivi repart de l'état du PC."""
        with self.lock:
            self.drift = []
            self.data["en_marche"] = [i for i, s in statuses.items() if s == "on"]
            self.save()

    # ---------------------------------------------------------------- relevés du bilan
    def add_measure(self, items: list):
        """Garde l'état de chaque point mesuré (jamais les textes ni les valeurs)."""
        points = {b["id"]: b["state"] for b in items if b.get("state") in ("ok", "warn")}
        if not points:
            return
        with self.lock:
            now, measures = _now(), self.data["bilans"]
            measure = {"date": now.isoformat(), "points": points}
            if measures and now - datetime.fromisoformat(measures[-1]["date"]) < SAME_VISIT:
                measures[-1] = measure
            else:
                measures.append(measure)
            del measures[:-MEASURES_MAX]
            self.save()

    def compare(self) -> dict | None:
        """Dernier relevé face au précédent, sur les seuls points présents dans les deux."""
        measures = self.data["bilans"]
        if len(measures) < 2:
            return None
        before, now = measures[-2]["points"], measures[-1]["points"]
        both = [i for i in now if i in before]
        return {
            "depuis": measures[-2]["date"],
            "corriges": [i for i in both if before[i] == "warn" and now[i] == "ok"],
            "nouveaux": [i for i in both if before[i] == "ok" and now[i] == "warn"],
        }

    # ---------------------------------------------------------------- interface
    def public(self) -> dict:
        with self.lock:
            return {
                "drift": list(self.drift),
                "windowsAvant": self.previous.get("windows", ""),
                "windowsMaintenant": self.data["windows"],
                "vuLe": self.previous.get("vu_le", ""),
                "bilans": [
                    {
                        "date": b["date"],
                        "warn": sum(1 for s in b["points"].values() if s == "warn"),
                        "total": len(b["points"]),
                    }
                    for b in self.data["bilans"]
                ],
                "comparaison": self.compare(),
            }
