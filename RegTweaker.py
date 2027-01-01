#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
RegTweaker — réglages Windows simples, sauvegardés et réversibles, par HellOptimizer.fr

  * chaque réglage est un interrupteur qui reflète l'état réel du PC et s'applique tout de suite, en entier ou pas du tout ;
  * la valeur d'origine est sauvegardée avant toute écriture : tout peut être annulé, action par action ou d'un coup ;
  * la page Réparer remet les valeurs de Windows que d'autres logiciels d'optimisation ont abîmées ;
  * outils du quotidien : applications au démarrage et nettoyage de disque ;
  * interface HTML/CSS affichée dans une fenêtre native (WebView2, pywebview).
"""
from __future__ import annotations

import argparse
import collections
import contextlib
import json
import ctypes
import logging
import os
import queue
import re
import subprocess
import sys
import threading
import webbrowser
from datetime import datetime

from rtcore import APP_NAME, APP_VERSION, DOWNLOAD_URL, REPO, SITE_URL, SUPPORT_URL
from rtcore import bilan, ecriture, externe, miseajour, overlays, partage, partie, profils, reparer, session
from rtcore import startup as demarrage
from rtcore.backup import BackupStore
from rtcore.catalog import (
    ACCESS,
    CATEGORIES,
    DESKTOP,
    EXPLORER,
    MOUSE,
    REBOOT,
    RESTART_LABELS,
    SESSION,
    Change,
    apply_ops,
    build_catalog,
    revert_ops,
    tweak_details,
    tweak_guide,
    tweak_names,
    tweak_status,
)
from rtcore.cleanup import ITEMS as CLEANUP_ITEMS
from rtcore.cleanup import clean as clean_item
from rtcore.cleanup import previous_windows
from rtcore.cleanup import scan as scan_item
from rtcore.historique import Historique
from rtcore.registry import (
    data_to_json,
    delete_tree,
    describe_os_error,
    read_data,
    read_value,
    short_key,
    use_user,
)
from rtcore.suivi import Suivi
from rtcore.system import (
    broadcast_setting_change,
    copy_text,
    create_restore_point,
    format_size,
    is_admin,
    light_theme,
    logoff,
    reboot,
    refresh_explorer,
    relaunch_as_admin,
    restart_explorer,
    set_accessibility_flags,
    set_hover_time,
    set_menu_delay,
    set_min_animate,
    set_mouse,
    shell_started,
    windows_build,
    windows_label,
    windows_version,
)


# ======================================================================
# Chemins & journal
# ======================================================================
def current_user() -> str:
    return os.getenv("USERNAME") or "utilisateur"


class AppPaths:
    def __init__(self, user: str, roaming: str = ""):
        appdata = roaming or os.getenv("APPDATA", os.path.expanduser("~"))
        root = os.getenv("REGTWEAKER_DATA_DIR") or os.path.join(appdata, APP_NAME)
        safe_user = re.sub(r"[^A-Za-z0-9._-]+", "_", user)
        self.root = root
        self.backup_dir = os.path.join(root, "startup_backup")  # emplacement conservé depuis la v1
        self.backup_file = os.path.join(self.backup_dir, f"startup_values_{safe_user}.json")
        self.log_dir = os.path.join(root, "logs")
        self.preferences = os.path.join(root, "preferences.json")
        for path in (self.backup_dir, self.log_dir):
            os.makedirs(path, exist_ok=True)


class Preferences:
    """Petits choix gardés d'un lancement à l'autre. Un fichier absent ou abîmé remet les valeurs de départ."""

    DEFAULTS = {"version": "", "restore_point": True, "ignored": []}

    def __init__(self, path: str):
        self.path, self.values = path, dict(self.DEFAULTS)
        try:
            with open(path, encoding="utf-8") as handle:
                saved = json.load(handle)
            self.values.update({k: saved[k] for k, v in self.DEFAULTS.items() if isinstance(saved.get(k), type(v))})
        except (OSError, ValueError, AttributeError):
            pass

    def set(self, **values):
        self.values.update(values)
        temporary = self.path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(self.values, handle, ensure_ascii=False, indent=1)
        os.replace(temporary, self.path)


def setup_file_logger(log_dir: str) -> logging.Logger:
    logger = logging.getLogger(APP_NAME)
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = logging.FileHandler(
            os.path.join(log_dir, f"regtweaker-{datetime.now():%Y-%m-%d}.log"), encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        logger.addHandler(handler)
    return logger


def resource_path(name: str) -> str:
    """Ressource embarquée (PyInstaller) ou fichier à côté du script (ou dans assets/)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    for candidate in (os.path.join(base, name), os.path.join(base, "assets", name)):
        if os.path.exists(candidate):
            return candidate
    return os.path.join(base, name)


# ======================================================================
# Contrôleur
# ======================================================================
class Controller:
    """Logique applicative. Les modifications passent par une file unique (aucune écriture concurrente) ;
    les analyses en lecture seule tournent à part. L'interface lit les événements par sondage."""

    def __init__(self, admin: bool):
        self.admin = admin
        self.build = windows_build()
        # élévation avec le mot de passe d'un autre compte : les réglages vont à l'utilisateur de la session
        self.other = session.other_user() if admin else None
        self.user = self.other["name"] if self.other else current_user()
        roaming = ""
        if self.other:
            use_user(self.other["sid"])
            demarrage.use_profile(self.other["profile"])
            roaming = demarrage.user_folder("APPDATA") if self.other["profile"] else ""
        self.paths = AppPaths(self.user, roaming)
        self.file_log = setup_file_logger(self.paths.log_dir)
        self.prefs = Preferences(self.paths.preferences)
        self.backup = BackupStore(self.paths.backup_file, self.user)
        self.suivi = Suivi(self.paths.root)
        self.historique = Historique(self.paths.root)
        self.catalog = build_catalog(self.build)
        self.by_id = {t.id: t for t in self.catalog}
        self.catalog_idents = {c.ident for t in self.catalog for c in t.changes}
        self.sources = {c.ident: t.name for t in self.catalog for c in t.changes}
        self.statuses = {t.id: "unknown" for t in self.catalog}
        self.pending = {EXPLORER: [], SESSION: [], REBOOT: []}
        self.restore_point = {"enabled": admin and self.prefs.values["restore_point"], "done": False}
        self.startup_items = {}
        self.last_bilan = []
        self.repair = None
        self.legacy_count = 0
        self.started = False
        self.window = None
        self.events = queue.Queue()
        self.jobs = queue.Queue()
        self.log_lines = collections.deque(maxlen=300)
        self._job_depth = 0
        self._seq = 0
        self.on_page_ready = None
        self.partie = partie.Partie(self.paths.root, log=self.log, emit=self.emit, admin=admin,
                                    on_auto_end=lambda: self.submit(self.task_partie_stop, True))
        self.partie.load()  # partie non terminée (RegTweaker fermé, PC éteint) : rétablissement proposé
        threading.Thread(target=self._worker, daemon=True).start()

    # ------------------------------------------------------------------ événements
    def emit(self, kind, **payload):
        self.events.put({"kind": kind, **payload})

    def log(self, level, text):
        self.file_log.log({"error": logging.ERROR, "warn": logging.WARNING}.get(level, logging.INFO), text)
        self._seq += 1
        entry = {"seq": self._seq, "level": level, "text": text, "time": datetime.now().strftime("%H:%M:%S")}
        self.log_lines.append(entry)
        self.emit("log", **entry)

    def drain(self):
        items = []
        try:
            while len(items) < 300:
                items.append(self.events.get_nowait())
        except queue.Empty:
            pass
        return items

    # ------------------------------------------------------------------ file de travail
    def submit(self, function, *args):
        self.jobs.put((function, args))

    @property
    def busy(self) -> bool:
        return self.jobs.unfinished_tasks > 0

    def _worker(self):
        while True:
            function, args = self.jobs.get()
            try:
                function(*args)
            except Exception as error:  # filet de sécurité : jamais d'échec silencieux
                self.log("error", f"Erreur inattendue : {error!r}")
                self.emit("toast", level="error", text="Une erreur inattendue est survenue (détails dans Sauvegarde).")
                self._job_depth = 0
                self.emit("job", state="end")
            finally:
                self.jobs.task_done()

    @contextlib.contextmanager
    def job(self, label, detail=""):
        self._job_depth += 1
        self.emit("job", state="start" if self._job_depth == 1 else "label", label=label, detail=detail)
        try:
            yield
        finally:
            self._job_depth = max(0, self._job_depth - 1)
            if self._job_depth == 0:
                self.emit("job", state="end")

    def progress(self, value, total, text):
        self.emit("job", state="progress", value=value, total=total, text=text)

    # ------------------------------------------------------------------ état
    @staticmethod
    def tweak_public(t):
        return {
            "id": t.id,
            "category": t.category,
            "name": t.name,
            "description": t.description,
            "note": t.note,
            "restart": t.restart,
            "restartLabel": t.when or RESTART_LABELS[t.restart],
            "recommended": t.recommended,
            "advanced": t.advanced,
            "hklm": t.hklm,
            "names": tweak_names(t),
            "guide": tweak_guide(t),
            "isNew": t.new,
            "settings": t.settings[0] if t.settings else None,
        }

    def details(self, tweak_id):
        tweak = self.by_id.get(tweak_id)
        return tweak_details(tweak, self.backup.entry_for) if tweak else []

    def push_pending(self):
        """Ce qui attend l'Explorateur, une reconnexion ou un redémarrage, relu dans l'historique : rien n'est oublié quand
        on ferme RegTweaker, et un réglage remis comme avant n'attend plus rien."""
        since = {}
        for level, moment in ((EXPLORER, shell_started), (SESSION, session.logon_time), (REBOOT, session.boot_time)):
            try:
                since[level] = moment()
            except (OSError, AttributeError, ValueError):
                since[level] = None
        self.pending = {level: self.historique.waiting(level, moment) for level, moment in since.items()}
        if self.other:  # relancer l'Explorateur d'ici ouvrirait le bureau sous le compte administrateur
            self.pending[SESSION] = list(dict.fromkeys(self.pending[SESSION] + self.pending[EXPLORER]))
            self.pending[EXPLORER] = []
        self.emit("pending", **self.pending)

    def backup_info(self):
        info = self.backup.stats()
        info.update(legacy=self.legacy_count, path=self.backup.path)
        return info

    def describe(self):
        return {
            "app": {"name": APP_NAME, "version": APP_VERSION, "site": SITE_URL, "repo": REPO, "download": DOWNLOAD_URL},
            "admin": self.admin,
            "user": self.user,
            "otherUser": self.other["name"] if self.other else None,
            "managed": reparer.managed(),
            "profils": {"pcs": profils.PCS, "envies": profils.ENVIES},
            "windows": windows_label(self.build),
            "build": self.build,
            "theme": "light" if light_theme() else "dark",
            "categories": [c for c in CATEGORIES if any(t.category == c["id"] for t in self.catalog)],
            "tweaks": [self.tweak_public(t) for t in self.catalog],
            "statuses": self.statuses,
            "backup": self.backup_info() if self.backup.data else None,
            "pending": self.pending,
            "restorePoint": self.restore_point,
            "cleanupItems": [dict(item, locked=item["admin"] and not self.admin) for item in CLEANUP_ITEMS],
            "log": list(self.log_lines),
            "historique": self.historique.public(),
            "repair": self.repair,
            "ignored": self.prefs.values["ignored"],
            "seenVersion": self.prefs.values["version"],
            "returning": os.path.exists(self.backup.path),
            "previousWindows": previous_windows(),
            "partie": self.partie.public(),
            "suivi": self.suivi.public(),
        }

    def push_statuses(self):
        self.statuses = {t.id: tweak_status(t) for t in self.catalog}
        self.emit("statuses", statuses=self.statuses)

    def push_backup(self):
        legacy = self.backup.legacy_entries(self.catalog_idents)
        self.legacy_count = sum(1 for e in legacy if e.get("captured") and self._differs_from_backup(e))
        self.emit("backup", **self.backup_info())

    def push_suivi(self):
        self.emit("suivi", **self.suivi.public())

    def push_history(self):
        self.emit("historique", items=self.historique.public())
        self.push_pending()

    def _note(self, kind, label, changes=(), extern=(), **more):
        """Ajoute l'action à l'historique ; un disque plein ne doit pas bloquer un réglage déjà fait."""
        try:
            return self.historique.add(kind, label, changes, extern, **more)
        except OSError as error:
            self.log("warn", f"Historique non enregistré : {error}")
            return None

    def _follow(self, action, *args):
        """Le suivi est un confort : un disque plein ou un fichier verrouillé ne doit jamais bloquer un réglage."""
        try:
            action(*args)
        except OSError as error:
            self.log("warn", f"Suivi des réglages non enregistré : {error}")

    @staticmethod
    def _differs_from_backup(entry):
        try:
            current = read_value(entry["key"], entry["value_name"])
        except OSError:
            return False
        if current["exists"] != bool(entry.get("exists")):
            return True
        return bool(current["exists"]) and data_to_json(current["type"], current["data"]) != entry.get("data")

    # ------------------------------------------------------------------ démarrage de l'application
    def task_init(self):
        try:
            self._init_state()
        finally:
            self.emit("ready")  # l'écran de démarrage ne reste jamais bloqué, même en cas d'erreur

    def _init_state(self, background=True):
        self.log(
            "info",
            f"{APP_NAME} {APP_VERSION} — {windows_label(self.build)} (build {self.build}), session de "
            f"{self.user}{' (administrateur)' if self.admin else ' (mode limité)'}.",
        )
        if self.other:
            self.log("info", "RegTweaker tourne sous un autre compte : les réglages vont à l'utilisateur de la session.")
        self.historique.load()
        try:
            if self.backup.load():
                self.log("info", f"Sauvegarde chargée : {self.backup.stats()['captured']} valeurs d'origine.")
                if self.backup.recovered:
                    self.log("warn", "Le fichier de sauvegarde était abîmé : sa copie précédente a été reprise.")
                if self.backup.migrated_from:
                    self.log(
                        "dim",
                        f"Sauvegarde convertie depuis le format v{self.backup.migrated_from} "
                        "(copie de l'original conservée).",
                    )
            else:
                self.backup.new()
                self.log("info", "Premier lancement : enregistrement des valeurs d'origine.")
        except (OSError, ValueError) as error:
            archived = self.backup.archive()
            self.backup.new()
            self.log(
                "error",
                f"Sauvegarde illisible ({error}) : une nouvelle est créée"
                + (f", l'ancienne est conservée ({archived})." if archived else "."),
            )
        added, failed = self.backup.ensure([c for t in self.catalog for c in t.changes], self.sources)
        self.backup.save()
        if added:
            self.log("ok", f"{added} valeur(s) d'origine sauvegardée(s) avant toute modification.")
        if failed:
            self.log("warn", f"{len(failed)} valeur(s) illisible(s) sans droits administrateur.")
        self.push_statuses()
        self.push_backup()
        self.push_history()
        self.suivi.load()
        seen = dict(self.statuses)
        if externe.hibernate_read() == "reste":  # coupée par une version qui laissait le fichier : rien n'a été remis par Windows
            seen["hibernate"] = "on"
        self._follow(self.suivi.start, seen, windows_version())
        if self.suivi.drift:
            names = ", ".join(self.by_id[i].name for i in self.suivi.drift)
            self.log("warn", f"{len(self.suivi.drift)} réglage(s) ne sont plus en marche depuis le dernier passage : {names}.")
        self.push_suivi()
        if self.partie.state == "interrupted":
            self.log("warn", f"{partie.NOM} : la dernière partie n'a pas été terminée, tout reste à rétablir.")
        if background:  # relevés en lecture seule, hors de la file de travail
            for scan in (self.refresh_startup, self.scan_cleanup, self.refresh_repair):
                threading.Thread(target=scan, daemon=True).start()

    # ------------------------------------------------------------------ point de restauration
    def ensure_restore_point(self):
        state = self.restore_point
        if state["done"] or not state["enabled"] or not self.admin:
            return
        state["done"] = True
        with self.job(
            "Création d'un point de restauration système…",
            "Une seule fois par session, avant la première modification. Cela peut prendre une minute.",
        ):
            try:
                ok, output = create_restore_point(f"{APP_NAME} - avant modification")
            except (OSError, subprocess.SubprocessError) as error:
                ok, output = False, str(error)
        if ok:
            self.log("ok", "Point de restauration système créé." + (f" ({output})" if output else ""))
        else:
            self.log(
                "warn",
                f"Point de restauration non créé : {output or 'erreur inconnue'}. "
                "La sauvegarde RegTweaker reste active.",
            )

    # ------------------------------------------------------------------ réglages
    def _apply(self, tweak):
        """Met un réglage en marche. Retourne (message d'erreur, changements du registre, changements par commande)."""
        _, failed = self.backup.ensure(tweak.changes, self.sources)
        self.backup.save()
        if failed:
            return "valeur d'origine illisible, rien n'a été modifié", [], []
        extern, error = self._commands([(i, on) for i, on, _ in tweak.extern])
        if error:
            return error, [], []
        changes, error = ecriture.apply(apply_ops(tweak))
        if error and extern:
            externe.undo(extern)
            extern = []
        return error, changes, extern

    def _revert(self, tweak):
        """Arrête un réglage : valeur d'origine si elle différait du réglage, sinon valeur par défaut de Windows."""
        self.backup.ensure(tweak.changes, self.sources)
        self.backup.save()
        # la commande d'abord : remettre HibernateEnabled suffirait à faire croire que la veille prolongée est revenue
        extern, error = self._commands([(i, off) for i, _, off in tweak.extern])
        if error:
            return error, [], []
        changes, error = ecriture.apply(revert_ops(tweak, self.backup.entry_for))
        if error:
            externe.undo(extern)
            return error, [], []
        if tweak.off_delete_tree:
            try:
                delete_tree(tweak.off_delete_tree)
            except OSError as problem:
                self.log("warn", f"{short_key(tweak.off_delete_tree)} : {describe_os_error(problem)}")
        return "", changes, extern

    @staticmethod
    def _commands(wanted):
        """Réglages faits par une commande de Windows : (changements, message d'erreur). Tout ou rien, là aussi."""
        done = []
        for ident, value in wanted:
            try:
                made = externe.change(ident, value)
            except (OSError, ValueError) as error:
                externe.undo(done)
                return [], f"{ident} : {describe_os_error(error)}"
            if made:
                done.append(made)
        return done, ""

    def _live_apply(self, tweak):
        """Applique tout de suite dans la session ce qui peut l'être (sans reconnexion)."""
        try:
            if tweak.live == "menus":
                set_menu_delay(int(read_data(DESKTOP, "MenuShowDelay", "400")))
                set_hover_time(int(read_data(MOUSE, "MouseHoverTime", "400")))
            elif tweak.live == "mouse":
                set_mouse(
                    int(read_data(MOUSE, "MouseThreshold1", "6")),
                    int(read_data(MOUSE, "MouseThreshold2", "10")),
                    int(read_data(MOUSE, "MouseSpeed", "1")),
                )
            elif tweak.live == "accessibility":
                for kind, sub, fallback in (
                    ("sticky", "StickyKeys", 510),
                    ("filter", "Keyboard Response", 126),
                    ("toggle", "ToggleKeys", 62),
                ):
                    set_accessibility_flags(kind, int(read_data(ACCESS + "\\" + sub, "Flags", str(fallback))))
            elif tweak.live == "effects":
                set_min_animate(str(read_data(DESKTOP + r"\WindowMetrics", "MinAnimate", "1")) != "0")
                broadcast_setting_change("ImmersiveColorSet")
            elif tweak.live == "theme":
                broadcast_setting_change("ImmersiveColorSet")
                self.emit("theme", theme="light" if light_theme() else "dark")
            elif tweak.live == "explorer":
                refresh_explorer()
        except (OSError, ValueError, TypeError) as error:
            self.log("warn", f"{tweak.name} : application immédiate impossible ({error}), effet à la reconnexion.")

    def _set(self, tweak, on, quiet=False, kind="reglage"):
        """Change un réglage, le note dans l'historique et prévient l'interface. Retourne True si tout s'est bien passé."""
        error, changes, extern = self._apply(tweak) if on else self._revert(tweak)
        action = self._note(kind, tweak.name, changes, extern, ref=tweak.id, on=on, restart=tweak.restart)
        if tweak.live:
            self._live_apply(tweak)
        status = tweak_status(tweak)
        self.statuses[tweak.id] = status
        if error and tweak.settings:
            error = f"Windows protège ce réglage contre les logiciels. Il se fait dans {tweak.settings[1]}."
        if error:
            self.log("error", f"✗ {tweak.name} — {error}")
        else:
            when = f" ({RESTART_LABELS[tweak.restart].lower()})" if tweak.restart else ""
            self.log("ok", f"✓ {tweak.name} : {'activé' if on else 'désactivé'}{when}.")
            self._follow(self.suivi.mark, tweak.id, on)
            self.push_suivi()
        self.emit("tweak", id=tweak.id, status=status, error=error or None, quiet=quiet, action=action["id"] if action else None, on=on)
        return not error

    def task_set_tweak(self, tweak_id, on):
        tweak = self.by_id.get(tweak_id)
        if tweak is None:
            return
        if tweak.hklm and not self.admin:
            self.emit("tweak", id=tweak.id, status=self.statuses.get(tweak.id), error="Droits administrateur requis.")
            return
        self.ensure_restore_point()
        self._set(tweak, on)
        self.push_history()

    def _batch(self, todo, label, action):
        """Plusieurs réglages d'affilée : un seul point de restauration, une seule ligne de résultat."""
        done, failed = [], []
        if todo:
            with self.job(label):
                self.ensure_restore_point()
                for index, tweak in enumerate(todo, start=1):
                    self.progress(index - 1, len(todo), tweak.name)
                    (done if self._set(tweak, True, quiet=True) else failed).append(tweak.name)
                self.progress(len(todo), len(todo), "Terminé")
            self.push_history()
        self.emit("result", action=action, ok=len(done), failed=len(failed), names=done)

    def _available(self, ids):
        return [self.by_id[i] for i in ids
                if i in self.by_id and self.statuses.get(i) != "on" and (self.admin or not self.by_id[i].hklm)]

    def task_apply_recommended(self):
        self._batch(self._available([t.id for t in self.catalog if t.recommended]), "Activation des réglages recommandés…",
                    "recommended")

    def task_apply_selection(self, ids, action="import", label="Activation des réglages importés…"):
        """Réglages lus dans un fichier exporté, choisis avec l'aide ou remis par Windows depuis le dernier passage :
        seuls ceux qui ne sont pas déjà en marche sont activés."""
        self._batch(self._available(ids), label, action)

    # ------------------------------------------------------------------ historique
    def task_undo_action(self, ident):
        """Annule une seule action. Ce qui a été changé depuis, par vous ou par Windows, n'est pas écrasé."""
        action = self.historique.get(ident)
        if action is None or action.get("undone"):
            return
        label = action["label"]
        kept, error = [], ""
        try:
            _, kept = externe.undo(action.get("extern") or [])
        except (OSError, ValueError) as problem:
            error = describe_os_error(problem)
        if not error:
            result = ecriture.undo(action["changes"])
            kept, error = result["kept"] + kept, result["error"]
        if error:
            self.log("error", f"✗ Annulation de « {label} » : {error}")
            self.emit("toast", level="error", text=f"« {label} » n'a pas pu être annulé : {error}")
        else:
            self._follow(self.historique.mark_undone, action)
            self.log("ok", f"✓ Annulé : {label}." + (f" Laissé tel quel, car changé depuis : {', '.join(kept)}." if kept else ""))
            self.emit("toast", level="info" if kept else "ok",
                      text=f"Annulé : {label}." + (" Une partie a changé depuis et n'a pas été touchée." if kept else ""))
        tweak = self.by_id.get(action.get("ref"))
        if tweak:
            if tweak.live:
                self._live_apply(tweak)
            if not error:
                self._follow(self.suivi.mark, tweak.id, tweak_status(tweak) == "on")
                self.push_suivi()
        self.push_statuses()
        self.push_history()
        if action["kind"] == "demarrage":
            self.refresh_startup()
        if action["kind"] == "reparation":
            self.refresh_repair()

    # ------------------------------------------------------------------ réparer
    def refresh_repair(self):
        """Relevé en lecture seule des réglages laissés par d'autres logiciels."""
        try:
            skip = [(e["key"], e["value_name"]) for e in self.backup.legacy_entries(self.catalog_idents)
                    if e.get("captured") and self._differs_from_backup(e)]  # déjà proposés dans « Anciens réglages »
            self.repair = reparer.scan(self.admin, skip)
            found = ", ".join(i["id"] for i in self.repair["items"]) or "aucun"
            self.file_log.info(f"Réparer : {self.repair['checked']} vérifications, points trouvés : {found}."
                               + (f" Non vérifié : {' ; '.join(self.repair['unread'])}." if self.repair["unread"] else ""))
        except Exception as error:  # un relevé ne doit jamais faire tomber l'application
            self.log("warn", f"Recherche des réglages gênants incomplète : {error!r}")
            self.repair = {"items": [], "checked": 0, "managed": False, "unread": [str(error)], "levels": reparer.LEVELS}
        self.emit("repair", **self.repair)

    def leftovers(self):
        if self.repair is None:
            return None
        return sum(1 for i in self.repair["items"] if i["id"] not in self.prefs.values["ignored"])

    def task_repair(self, ids):
        ids = [i for i in ids if i in reparer.BY_ID]
        if not ids:
            return
        if not self.admin:
            self.emit("toast", level="error", text="Droits administrateur requis pour réparer.")
            return
        ok, failed = [], []
        with self.job("Retour aux valeurs de Windows…"):
            self.ensure_restore_point()
            for index, ident in enumerate(ids, start=1):
                check = reparer.BY_ID[ident]
                self.progress(index - 1, len(ids), check.title)
                try:
                    changes, extern, error = reparer.fix(ident)
                except (OSError, ValueError) as problem:
                    changes, extern, error = [], [], describe_os_error(problem)
                self._note("reparation", reparer.DONE.get(ident, check.title), changes, extern, ref=ident, restart=check.restart)
                if error:
                    failed.append(check.title)
                    self.log("error", f"✗ {check.title} : {error}")
                elif changes or extern:
                    ok.append(check.title)
                    self.log("ok", f"✓ {reparer.DONE.get(ident, check.title)}.")
            self.progress(len(ids), len(ids), "Terminé")
        self.push_history()
        self.push_statuses()
        self.emit("result", action="repair", ok=len(ok), failed=len(failed), names=ok)
        self.refresh_repair()

    def set_ignored(self, ident, ignored):
        names = [i for i in self.prefs.values["ignored"] if i != ident] + ([ident] if ignored and ident in reparer.BY_ID else [])
        self._follow(lambda: self.prefs.set(ignored=names))
        return names

    def report_text(self):
        startup = sum(1 for i in self.startup_items.values() if i.get("enabled")) if self.startup_items else None
        return partage.report(
            f"{APP_NAME} {APP_VERSION}",
            windows_label(self.build),
            self.build,
            self.admin,
            self.catalog,
            self.statuses,
            CATEGORIES,
            self.last_bilan,
            startup,
            (self.repair or {}).get("items"),
        )

    def _restore_entries(self, entries, label):
        ok = fail = skipped = 0
        with self.job(label):
            for index, entry in enumerate(entries, start=1):
                self.progress(index - 1, len(entries), entry["value_name"] or "(par défaut)")
                result, message = BackupStore.restore_entry(entry)
                if result is None:
                    skipped += 1
                elif result:
                    ok += 1
                else:
                    fail += 1
                    self.log("error", f"✗ {short_key(entry['key'])}\\{entry['value_name']} : {message}")
            for tweak in self.catalog:
                if tweak.live:
                    self._live_apply(tweak)
            self.push_statuses()
            self.push_backup()
        self.log("ok" if not fail else "warn", f"{label.rstrip('…')} : {ok} valeur(s) restaurée(s), {fail} échec(s).")
        return ok, fail, skipped

    def task_undo_all(self):
        """Remet chaque valeur d'origine. Les réparations restent : elles s'annulent une par une dans l'historique."""
        self._undo_commands()
        ok, fail, _ = self._restore_entries(list(self.backup.entries), "Annulation de toutes les modifications…")
        self._power_restore()
        for action in self.historique.actions:
            if action["kind"] != "reparation" and not action.get("undone"):
                self._follow(self.historique.mark_undone, action)
        self.push_history()
        self.refresh_startup()
        self._follow(self.suivi.reset, self.statuses)
        self.push_suivi()
        self.emit("result", action="undo_all", ok=ok, failed=fail)

    def _undo_commands(self):
        """Les réglages faits par une commande reviennent à leur premier état connu."""
        first = {}
        for action in self.historique.actions:
            if action["kind"] != "reparation":
                for item in action.get("extern") or []:
                    first.setdefault(item["id"], item["before"])
        for tweak in self.catalog:  # veille prolongée coupée par une version sans historique
            for ident, on, off in tweak.extern:
                entry = self.backup.entry_for(tweak.changes[0]) if tweak.changes else None
                if entry and not tweak.changes[0].matches(BackupStore.original_value(entry)):
                    first.setdefault(ident, off)
        for ident, value in first.items():
            value = "off" if value == "reste" else value
            try:
                if externe.change(ident, value):
                    self.log("ok", f"✓ {ident} : état d'origine rétabli.")
            except (OSError, ValueError) as error:
                self.log("error", f"✗ {ident} : {describe_os_error(error)}")

    def task_undo_legacy(self):
        entries = self.backup.legacy_entries(self.catalog_idents)
        ok, fail, _ = self._restore_entries(entries, "Annulation des anciens réglages…")
        self.emit("result", action="undo_legacy", ok=ok, failed=fail)

    # ------------------------------------------------------------------ bilan de performance
    @property
    def _power_file(self):
        return os.path.join(self.paths.backup_dir, "mode_alimentation.json")

    def refresh_bilan(self):
        """Lecture seule, hors de la file de travail : le bilan ne bloque jamais un réglage en cours."""
        try:
            startup = sum(1 for i in self.startup_items.values() if i.get("enabled")) if self.startup_items else None
            items = bilan.checks(self.statuses, startup, self.leftovers())
        except Exception as error:  # le bilan ne doit jamais faire tomber l'application
            self.log("warn", f"Bilan de performance incomplet : {error}")
            items = []
        self.last_bilan = items
        self._follow(self.suivi.add_measure, items)
        self.push_suivi()
        self.emit("bilan", items=items)

    def _power_on(self):
        guid, name = bilan.active_scheme()
        if bilan.is_performance(guid, name):
            return
        if not os.path.exists(self._power_file):  # on garde le mode d'origine, pas un mode intermédiaire
            with open(self._power_file, "w", encoding="utf-8") as f:
                json.dump({"guid": guid, "name": name}, f)
        target, target_name = bilan.performance_scheme()
        self._note("alimentation", f"Mode d'alimentation : « {target_name} »", extern=[externe.change("scheme", target)])
        self.log("ok", f"✓ Mode d'alimentation : « {target_name} » (avant : « {name} »).")

    def _power_restore(self):
        if not os.path.exists(self._power_file):
            return
        try:
            with open(self._power_file, encoding="utf-8") as f:
                saved = json.load(f)
            bilan.set_scheme(saved["guid"])
            os.remove(self._power_file)
            self.log("ok", f"✓ Mode d'alimentation d'origine rétabli : « {saved.get('name', '')} ».")
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
            self.log("error", f"✗ Mode d'alimentation d'origine non rétabli : {error}")

    def _game_mode_on(self):
        """Remet le Mode Jeu par défaut de Windows (valeurs supprimées), après sauvegarde pour pouvoir annuler."""
        changes = [Change(bilan.GAMEBAR, name, "REG_DWORD", 1) for name in bilan.GAME_MODE_VALUES]
        self.backup.ensure(changes, {c.ident: "Mode Jeu" for c in changes})
        self.backup.save()
        done, error = ecriture.apply([ecriture.Op(c.key, c.name, False) for c in changes])
        if error:
            raise OSError(error)
        self._note("reglage", "Mode Jeu réactivé", done)
        self.log("ok", "✓ Mode Jeu réactivé (réglage par défaut de Windows).")

    def _fix(self, fix_id):
        if fix_id == "power":
            self._power_on()
        elif fix_id == "game_mode":
            self._game_mode_on()
        elif fix_id in self.by_id:
            self._set(self.by_id[fix_id], True, quiet=True)

    def task_fix(self, fix_ids):
        fix_ids = [f for f in fix_ids if f in ("power", "game_mode") or f in self.by_id]
        if not fix_ids:
            return
        if not self.admin:
            self.emit("toast", level="error", text="Droits administrateur requis pour corriger le bilan.")
            return
        with self.job("Correction du bilan de performance…"):
            self.ensure_restore_point()
            for index, fix_id in enumerate(fix_ids, start=1):
                self.progress(index - 1, len(fix_ids), fix_id)
                try:
                    self._fix(fix_id)
                except (OSError, subprocess.SubprocessError, ValueError) as error:
                    self.log("error", f"✗ {fix_id} : {error}")
            self.progress(len(fix_ids), len(fix_ids), "Terminé")
            self.push_backup()
            self.push_history()
        self.refresh_bilan()

    # ------------------------------------------------------------------ applications au démarrage
    @staticmethod
    def _startup_public(item):
        return {k: item[k] for k in ("id", "kind", "display", "publisher", "command", "scope", "admin", "enabled", "locked", "missing")}

    def refresh_startup(self):
        try:
            items = demarrage.list_items(self.admin)
        except Exception as error:
            self.log("warn", f"Lecture des applications au démarrage impossible : {error}")
            items = []
        self.startup_items = {item["id"]: item for item in items}
        self.emit("startup", items=[self._startup_public(i) for i in items])

    def task_set_startup(self, item_id, enabled):
        item = self.startup_items.get(item_id)
        if item is None:
            return
        error, done, extern = "", [], []
        if item["admin"] and not self.admin:
            error = "Droits administrateur requis."
        elif item["locked"]:
            error = "Windows impose ce choix par une stratégie."
        else:
            ops, commands = demarrage.toggle(item, enabled)
            refs = [Change(op.key, op.name, op.type, op.data) for op in ops]
            self.backup.ensure(refs, {ref.ident: f"Démarrage : {item['display']}" for ref in refs}, group="startup")
            self.backup.save()
            done, error = ecriture.apply(ops)
            if not error:
                extern, error = self._commands(commands)
            try:
                item["enabled"] = demarrage.item_enabled(item)
            except OSError as problem:
                error = error or describe_os_error(problem)
            if error:
                self.log("error", f"✗ Démarrage de {item['display']} : {error}")
            else:
                state = "se lance au démarrage" if item["enabled"] else "ne se lance plus au démarrage"
                self.log("ok", f"✓ {item['display']} {state}.")
                self._note("demarrage", f"{item['display']} {state}", done, extern, ref=item["id"], on=item["enabled"])
                self.push_history()
        self.emit("startup_item", item=self._startup_public(item), error=error or None)

    # ------------------------------------------------------------------ nettoyage
    def scan_cleanup(self):
        results = []
        for item in CLEANUP_ITEMS:
            locked = item["admin"] and not self.admin
            size = None
            if not locked:
                try:
                    size = scan_item(item["id"])
                except Exception:
                    size = None
            result = {
                "id": item["id"],
                "size": size,
                "locked": locked,
                "sizeText": format_size(size) if size is not None else None,
            }
            results.append(result)
            self.emit("cleanup_item", **result)
        self.emit("cleanup_done", items=results)

    # ------------------------------------------------------------------ Explorateur
    def task_restart_explorer(self):
        if self.other:
            return
        with self.job("Redémarrage de l'Explorateur…", "Le bureau et la barre des tâches disparaissent quelques secondes."):
            ok = restart_explorer(self.partie.sys.processes(), lambda: subprocess.Popen([externe.tool("explorer")]))
        if ok:
            self.log("ok", "✓ Explorateur, menu Démarrer et recherche relancés.")
        else:
            self.log("warn", "L'Explorateur n'a pas pu être relancé : déconnectez-vous ou redémarrez le PC.")
        self.push_pending()
        self.emit("result", action="explorer", ok=1 if ok else 0, failed=0 if ok else 1)

    # ------------------------------------------------------------------ priorité au jeu
    def scan_partie(self):
        """Relevé en lecture seule de ce qui est ouvert (applications, fenêtres, jeux)."""
        try:
            self.emit("partie_scan", **self.partie.scan())
        except Exception as error:
            self.log("warn", f"{partie.NOM} : relevé impossible ({error!r}).")
            self.emit("partie_scan", apps=[], others=[], games=[], memory=None, processes=0)

    def task_partie_start(self, choices):
        with self.job(partie.NOM, partie.SOUS_TITRE):
            try:
                result = self.partie.start(choices, progress=self.progress)
            except Exception as error:  # rien ne reste fermé ou en pause sans que l'interface le sache
                self.log("error", f"{partie.NOM} : démarrage interrompu ({error!r}), tout est rétabli.")
                self.partie.stop()
                result = {"ok": False, "error": "Le démarrage a échoué. Tout a été rétabli ; le détail est dans le journal."}
        self.emit("partie_state", **self.partie.public())
        self.emit("result", action="partie_start", **result)
        if result.get("ok") and self.partie.options().get("minimize") and self.window:
            with contextlib.suppress(Exception):
                self.window.minimize()

    def task_partie_stop(self, auto=False):
        with self.job("Rétablissement…", "Tout revient comme avant la partie."):
            result = self.partie.stop(progress=self.progress, auto=auto)
        self.emit("partie_state", **self.partie.public())
        self.emit("result", action="partie_stop", **result)
        if auto and self.window:  # fin automatique : le bilan s'affiche une fois le jeu fermé
            with contextlib.suppress(Exception):
                self.window.restore()

    def task_cleanup(self, ids):
        known = {item["id"]: item for item in CLEANUP_ITEMS}
        ids = [i for i in ids if i in known and (self.admin or not known[i]["admin"])]
        freed = skipped = 0
        with self.job("Nettoyage en cours…"):
            for index, item_id in enumerate(ids, start=1):
                self.progress(index - 1, len(ids), known[item_id]["name"])
                try:
                    item_freed, item_skipped = clean_item(item_id)
                except Exception as error:
                    self.log("error", f"✗ {known[item_id]['name']} : {error}")
                    continue
                freed += item_freed
                skipped += item_skipped
                busy = f" ({item_skipped} fichier(s) en cours d'utilisation ignoré(s))" if item_skipped else ""
                self.log("ok", f"✓ {known[item_id]['name']} : {format_size(item_freed)} libérés{busy}.")
            self.progress(len(ids), len(ids), "Analyse…")
        self.emit("result", action="cleanup", freed=freed, freedText=format_size(freed), skipped=skipped)
        self.scan_cleanup()


class Api:
    """Méthodes appelables depuis la page (window.pywebview.api.*). Les attributs privés ne sont pas exposés."""

    def __init__(self, controller: Controller):
        self._c = controller

    def init(self):
        c = self._c
        if not c.started:
            c.started = True
            c.submit(c.task_init)
            if c.on_page_ready:
                threading.Thread(target=c.on_page_ready, daemon=True).start()
        return c.describe()

    def poll(self):
        return self._c.drain()

    def set_tweak(self, tweak_id, on):
        self._c.submit(self._c.task_set_tweak, str(tweak_id), bool(on))
        return {"ok": True}

    def apply_recommended(self):
        self._c.submit(self._c.task_apply_recommended)
        return {"ok": True}

    def undo_all(self):
        self._c.submit(self._c.task_undo_all)
        return {"ok": True}

    def undo_action(self, ident):
        self._c.submit(self._c.task_undo_action, int(ident))
        return {"ok": True}

    def details(self, tweak_id):
        """Valeurs d'un réglage : écrite, actuelle, d'origine. Lues au moment où l'utilisateur les demande."""
        return self._c.details(str(tweak_id))

    def profile(self, pc, envies):
        """Les réglages proposés pour ce type de PC et ces envies ; rien n'est appliqué ici."""
        return profils.choose(self._c.catalog, str(pc), [str(e) for e in (envies or [])])

    def apply_profile(self, ids):
        self._c.submit(self._c.task_apply_selection, [str(i) for i in (ids or [])], "profile", "Activation de vos réglages…")
        return {"ok": True}

    def scan_repair(self):
        threading.Thread(target=self._c.refresh_repair, daemon=True).start()
        return {"ok": True}

    def repair(self, ids):
        self._c.submit(self._c.task_repair, [str(i) for i in (ids or [])])
        return {"ok": True}

    def ignore_repair(self, ident, ignored):
        return self._c.set_ignored(str(ident), bool(ignored))

    def open_hosts(self):
        """Ouvre le fichier hosts dans le Bloc-notes : RegTweaker ne le modifie jamais lui-même."""
        subprocess.Popen([externe.tool("notepad"), reparer.hosts_path()])
        return {"ok": True}

    def restart_explorer(self):
        self._c.submit(self._c.task_restart_explorer)
        return {"ok": True}

    def seen_version(self):
        c = self._c
        c._follow(lambda: c.prefs.set(version=APP_VERSION))
        return {"ok": True}

    def reapply(self):
        """Remet en marche les réglages signalés au lancement ; la liste vient du moteur, pas de l'interface."""
        self._c.submit(self._c.task_apply_selection, list(self._c.suivi.drift), "reapply", "Remise en marche des réglages…")
        return {"ok": True}

    def forget_drift(self):
        c = self._c
        c._follow(c.suivi.forget, list(c.suivi.drift))
        c.push_suivi()
        return {"ok": True}

    def undo_legacy(self):
        self._c.submit(self._c.task_undo_legacy)
        return {"ok": True}

    def refresh_startup(self):
        threading.Thread(target=self._c.refresh_startup, daemon=True).start()
        return {"ok": True}

    def bilan(self):
        threading.Thread(target=self._c.refresh_bilan, daemon=True).start()
        return {"ok": True}

    def fix(self, ids):
        self._c.submit(self._c.task_fix, [str(i) for i in (ids or [])])
        return {"ok": True}

    def open_uri(self, uri):
        allowed = ("ms-settings:", "https://helloptimizer.fr/", f"https://github.com/{REPO}/")
        if str(uri).startswith(allowed):  # jamais d'adresse arbitraire
            os.startfile(str(uri))
        return {"ok": True}

    def open_overlay(self, overlay_id):
        """Ouvre l'application d'un overlay détecté au dernier bilan : l'interface n'envoie qu'un identifiant."""
        target = overlays.TARGETS.get(str(overlay_id))
        if target:
            os.startfile(target)
        return {"ok": bool(target)}

    def open_overlay_help(self, overlay_id):
        """La page d'aide de l'éditeur, prise dans la liste du module : jamais une adresse venue de l'interface."""
        url = overlays.HELP.get(str(overlay_id))
        if url:
            os.startfile(url)
        return {"ok": bool(url)}

    def set_startup(self, item_id, enabled):
        self._c.submit(self._c.task_set_startup, str(item_id), bool(enabled))
        return {"ok": True}

    def scan_cleanup(self):
        threading.Thread(target=self._c.scan_cleanup, daemon=True).start()
        return {"ok": True}

    def clean(self, ids):
        self._c.submit(self._c.task_cleanup, [str(i) for i in (ids or [])])
        return {"ok": True}

    def partie_scan(self):
        threading.Thread(target=self._c.scan_partie, daemon=True).start()
        return {"ok": True}

    def partie_start(self, choices):
        self._c.submit(self._c.task_partie_start, dict(choices or {}))
        return {"ok": True}

    def partie_stop(self):
        self._c.submit(self._c.task_partie_stop, False)
        return {"ok": True}

    def partie_prefs(self, prefs):
        self._c.partie.save_prefs(dict(prefs or {}))
        return {"ok": True}

    def set_restore_point(self, enabled):
        c = self._c
        c.restore_point["enabled"] = bool(enabled) and c.admin
        c._follow(lambda: c.prefs.set(restore_point=bool(enabled)))
        return c.restore_point

    def export_backup(self):
        c = self._c
        if not c.backup.entries:
            return {"ok": False, "error": "Aucune sauvegarde disponible."}
        import webview  # dépendance d'interface, importée à la demande

        result = c.window.create_file_dialog(
            webview.FileDialog.SAVE,
            directory=os.path.expanduser("~\\Documents"),
            save_filename=f"RegTweaker_sauvegarde_{datetime.now():%Y-%m-%d}.reg",
            file_types=("Fichier de registre (*.reg)",),
        )
        if not result:
            return {"ok": False, "cancelled": True}
        path = result if isinstance(result, str) else result[0]
        if not path.lower().endswith(".reg"):
            path += ".reg"
        try:
            count = c.backup.export_reg(path)
        except OSError as error:
            c.log("error", f"Export impossible : {error}")
            return {"ok": False, "error": str(error)}
        c.log("ok", f"{count} valeur(s) exportée(s) : {path}")
        return {"ok": True, "count": count, "path": path}

    # ------------------------------------------------------------------ partage, mises à jour, soutien
    def _file_dialog(self, kind, name, types):
        import webview  # dépendance d'interface, importée à la demande

        mode = webview.FileDialog.SAVE if kind == "save" else webview.FileDialog.OPEN
        options = {"directory": os.path.expanduser("~\\Documents"), "file_types": types}
        if kind == "save":
            options["save_filename"] = name
        result = self._c.window.create_file_dialog(mode, **options)
        if not result:
            return None
        return result if isinstance(result, str) else result[0]

    def export_selection(self):
        c = self._c
        data = partage.selection_data(c.catalog, c.statuses, f"{APP_NAME} {APP_VERSION}", windows_label(c.build))
        if not data["reglages"]:
            return {"ok": False, "error": "Aucun réglage n'est en marche : il n'y a rien à exporter."}
        path = self._file_dialog("save", f"RegTweaker_reglages_{datetime.now():%Y-%m-%d}.json", ("Réglages RegTweaker (*.json)",))
        if not path:
            return {"ok": False, "cancelled": True}
        if not path.lower().endswith(".json"):
            path += ".json"
        try:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
        except OSError as error:
            c.log("error", f"Export impossible : {error}")
            return {"ok": False, "error": str(error)}
        c.log("ok", f"{len(data['reglages'])} réglage(s) exporté(s) : {path}")
        return {"ok": True, "count": len(data["reglages"]), "path": path}

    def import_selection(self):
        """Lit un fichier exporté et renvoie ce qu'il changerait ; rien n'est appliqué avant la confirmation."""
        c = self._c
        path = self._file_dialog("open", "", ("Réglages RegTweaker (*.json)", "Tous les fichiers (*.*)"))
        if not path:
            return {"ok": False, "cancelled": True}
        try:
            found, unknown = partage.read_selection(path, c.by_id)
        except ValueError as error:
            return {"ok": False, "error": str(error)}
        todo = [i for i in found if c.statuses.get(i) != "on"]
        locked = [i for i in todo if c.by_id[i].hklm and not c.admin]
        return {
            "ok": True,
            "file": os.path.basename(path),
            "total": len(found),
            "todo": [i for i in todo if i not in locked],
            "locked": locked,
            "already": len(found) - len(todo),
            "unknown": len(unknown),
        }

    def apply_selection(self, ids):
        self._c.submit(self._c.task_apply_selection, [str(i) for i in (ids or [])])
        return {"ok": True}

    def copy_report(self):
        text = self._c.report_text()
        if not copy_text(text):
            return {"ok": False, "error": "Le presse-papiers est occupé par une autre application : réessayez."}
        return {"ok": True, "lines": text.count("\n") + 1}

    def save_report(self):
        c = self._c
        path = self._file_dialog("save", f"RegTweaker_rapport_{datetime.now():%Y-%m-%d}.txt", ("Texte (*.txt)",))
        if not path:
            return {"ok": False, "cancelled": True}
        if not path.lower().endswith(".txt"):
            path += ".txt"
        try:
            with open(path, "w", encoding="utf-8-sig") as handle:  # BOM : le Bloc-notes affiche les accents
                handle.write(c.report_text())
        except OSError as error:
            return {"ok": False, "error": str(error)}
        c.log("ok", f"Rapport enregistré : {path}")
        return {"ok": True, "path": path}

    def check_update(self):
        result = miseajour.check(REPO, APP_VERSION)
        if result["ok"]:
            self._c.log("info", f"Recherche de mise à jour : dernière version publiée {result['latest']}.")
        return result

    def open_support(self):
        webbrowser.open(SUPPORT_URL)
        return {"ok": True}

    def open_folder(self, which):
        c = self._c
        os.startfile(c.paths.log_dir if which == "logs" else c.paths.backup_dir)

    def open_site(self, url=None):
        webbrowser.open(url or SITE_URL)

    def relaunch_admin(self):
        c = self._c
        if c.busy:
            return {"ok": False, "error": "Attendez la fin de l'opération en cours."}
        if relaunch_as_admin(["--no-elevate"]):
            threading.Timer(0.3, c.window.destroy).start()
            return {"ok": True}
        return {"ok": False, "error": "Élévation annulée."}

    def logoff(self):
        self._c.log("accent", "Déconnexion de la session demandée.")
        logoff()
        return {"ok": True}

    def reboot(self):
        self._c.log("accent", "Redémarrage programmé dans 10 secondes (annuler : shutdown /a).")
        reboot(10)
        return {"ok": True}


# ======================================================================
# Fenêtre native (WebView2) et point d'entrée
# ======================================================================
def native_message(title, text, flags=0x40):
    try:
        return ctypes.windll.user32.MessageBoxW(None, text, title, flags)
    except Exception:
        print(f"{title}\n{text}")
        return 0


def style_native_window(title: str, light: bool):
    """Barre de titre accordée au thème, uniquement par appels Win32 (sûrs depuis n'importe quel thread :
    toucher l'objet .NET de la fenêtre hors du thread d'interface peut bloquer l'application)."""
    user32 = ctypes.windll.user32
    hwnd = 0
    for _ in range(50):
        hwnd = user32.FindWindowW(None, title)
        if hwnd:
            break
        threading.Event().wait(0.1)
    if not hwnd:
        return
    try:
        dwm = externe.dll("dwmapi")
        dark = ctypes.c_int(0 if light else 1)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE
            if dwm.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(dark), 4) == 0:
                break
        caption = ctypes.c_int(0x00FFFBFC if light else 0x00381D23)  # COLORREF 0x00BBGGRR : la couleur du menu
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption), 4)
    except Exception:
        pass


# ======================================================================
# Sans fenêtre : pour un script lancé après une réinstallation de Windows
# ======================================================================
def headless(apply_path=None, report_path=None, advanced=False) -> int:
    """Applique un fichier de réglages exporté ou écrit le rapport du PC, sans interface. Code de sortie : 0 si tout est
    fait, 1 si un réglage a échoué, 2 si le fichier est illisible ou si les droits manquent."""
    controller = Controller(admin=is_admin())
    controller._init_state(background=False)
    code = 0
    if apply_path:
        try:
            found, unknown = partage.read_selection(apply_path, controller.by_id)
        except ValueError as error:
            controller.log("error", str(error))
            return 2
        ids = [i for i in found if advanced or not controller.by_id[i].advanced]
        locked = [i for i in ids if controller.by_id[i].hklm and not controller.admin]
        controller.task_apply_selection(ids)
        wrong = [i for i in ids if controller.statuses.get(i) != "on"]
        controller.log("info", f"Fichier appliqué : {len(ids) - len(wrong)} réglage(s) en marche sur {len(ids)}"
                       + (f", {len(unknown)} inconnu(s) de cette version" if unknown else "") + ".")
        code = 2 if locked else 1 if wrong else 0
    if report_path:
        controller.startup_items = {i["id"]: i for i in demarrage.list_items(controller.admin)}
        controller.refresh_repair()
        controller.refresh_bilan()
        try:
            with open(report_path, "w", encoding="utf-8-sig") as handle:
                handle.write(controller.report_text())
        except OSError as error:
            controller.log("error", f"Rapport non enregistré : {error}")
            return 2
    return code


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog=APP_NAME, description="Réglages Windows simples et réversibles — HellOptimizer.fr"
    )
    parser.add_argument("--no-elevate", action="store_true", help="ne pas demander l'élévation UAC au démarrage")
    parser.add_argument("--debug", action="store_true", help="active les outils de développement de l'interface")
    parser.add_argument("--appliquer", metavar="FICHIER", help="active les réglages d'un fichier exporté, sans fenêtre")
    parser.add_argument("--avances", action="store_true", help="avec --appliquer : active aussi les réglages avancés du fichier")
    parser.add_argument("--rapport", metavar="FICHIER", help="écrit le rapport de ce PC dans un fichier texte, sans fenêtre")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {APP_VERSION}")
    args = parser.parse_args(argv)

    if os.name != "nt":
        print("RegTweaker est conçu pour Windows uniquement.")
        return 1
    if args.appliquer or args.rapport:  # lancé par un script : jamais de fenêtre ni de demande d'élévation ici
        if args.appliquer and not session.first_instance("Local\\RegTweaker-HellOptimizer"):
            print("RegTweaker est déjà ouvert : fermez sa fenêtre, puis relancez la commande.")
            return 2
        return headless(args.appliquer, args.rapport, args.avances)
    if not is_admin() and not args.no_elevate and relaunch_as_admin(["--no-elevate"]):
        return 0
    try:
        import webview
    except ImportError:
        native_message(APP_NAME, "Le module pywebview est introuvable.\nInstallez-le : pip install pywebview", 0x10)
        return 1

    title = f"{APP_NAME} — HellOptimizer"
    if not session.first_instance("Local\\RegTweaker-HellOptimizer"):
        session.show_window(title)  # une seule fenêtre : deux écriraient dans la même sauvegarde
        return 0
    controller = Controller(admin=is_admin())
    controller.file_log.info(f"Démarrage de {APP_NAME} {APP_VERSION} (administrateur : {controller.admin}).")
    light = light_theme()
    width, height, x, y = 1280, 860, None, None
    try:  # zone de travail de l'écran principal (hors barre des tâches), par Win32 : ne pas utiliser
        # webview.screens ici, qui initialise WinForms hors du thread d'interface et peut bloquer la fenêtre.
        area = (ctypes.c_long * 4)()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, area, 0):  # SPI_GETWORKAREA
            left, top, right, bottom = area
            width, height = min(width, int((right - left) * 0.94)), min(height, int((bottom - top) * 0.94))
            x, y = left + (right - left - width) // 2, top + (bottom - top - height) // 2
    except Exception:
        pass
    window = webview.create_window(
        title,
        url=resource_path(os.path.join("ui", "index.html")),
        js_api=Api(controller),
        width=width,
        height=height,
        x=x,
        y=y,
        min_size=(min(980, width), min(620, height)),  # jamais plus grande que l'écran
        background_color="#efebfa" if light else "#1a1629",
        text_select=False,
    )
    controller.window = window
    controller.on_page_ready = lambda: style_native_window(
        title, light
    )  # après chargement : jamais pendant l'initialisation de WebView2

    def on_closing():
        if controller.busy:
            answer = native_message(
                "Opération en cours",
                "Une opération est en cours. Quitter maintenant peut laisser un réglage à moitié appliqué "
                "(il reste annulable).\n\nQuitter quand même ?",
                0x34,
            )
            return answer == 6  # IDYES
        if controller.partie.state == "active":
            answer = native_message(
                partie.NOM,
                "Une partie est en cours : des applications sont fermées et des réglages modifiés.\n\n"
                "Oui : tout rétablir, puis quitter.\nNon : quitter sans rétablir (RegTweaker le proposera au "
                "prochain lancement).\nAnnuler : rester.",
                0x23,  # MB_YESNOCANCEL | MB_ICONQUESTION
            )
            if answer == 2:  # IDCANCEL
                return False
            if answer == 6:
                controller.partie.stop()
        return True

    window.events.closing += on_closing
    try:
        webview.start(gui="edgechromium", debug=args.debug, private_mode=True)
    except Exception as error:
        native_message(
            APP_NAME,
            "Impossible d'ouvrir l'interface : le composant Microsoft Edge WebView2 est "
            f"peut-être absent.\n\nDétail : {error}\n\nTéléchargez-le sur "
            "https://go.microsoft.com/fwlink/p/?LinkId=2124703",
            0x10,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
