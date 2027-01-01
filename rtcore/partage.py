# -*- coding: utf-8 -*-
"""Ce que RegTweaker peut emporter hors du PC : la liste des réglages en marche (pour les retrouver après une
réinstallation de Windows ou sur un autre PC) et un rapport texte à coller dans une demande d'aide.
Aucun des deux ne contient de nom d'utilisateur, de nom de PC ni de chemin personnel."""
from __future__ import annotations

import json
from datetime import datetime

FORMAT = "regtweaker-reglages"
FORMAT_VERSION = 1


# ---------------------------------------------------------------------- réglages en marche
def selection_data(catalog, statuses: dict, app: str, windows: str) -> dict:
    """Contenu du fichier exporté : les identifiants des réglages en marche, dans l'ordre du catalogue."""
    return {
        "format": FORMAT,
        "version": FORMAT_VERSION,
        "app": app,
        "windows": windows,
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "reglages": [t.id for t in catalog if statuses.get(t.id) == "on"],
    }


def read_selection(path: str, known_ids) -> tuple[list[str], list[str]]:
    """Lit un fichier exporté. Retourne (réglages connus, identifiants inconnus de cette version).
    ValueError avec un message lisible si le fichier n'en est pas un."""
    try:
        with open(path, encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(f"Fichier illisible : {error}") from None
    except json.JSONDecodeError:
        raise ValueError("Ce fichier n'est pas un export de RegTweaker (contenu JSON invalide).") from None
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError("Ce fichier n'est pas un export de réglages RegTweaker.")
    version = data.get("version")
    if isinstance(version, (int, float)) and version > FORMAT_VERSION:
        raise ValueError("Ce fichier vient d'une version plus récente de RegTweaker : mettez l'application à jour.")
    ids = data.get("reglages")
    if not isinstance(ids, list):
        raise ValueError("Le fichier ne contient aucune liste de réglages.")
    known = set(known_ids)
    seen, found, unknown = set(), [], []
    for item in ids:
        ident = str(item)
        if ident in seen:
            continue
        seen.add(ident)
        (found if ident in known else unknown).append(ident)
    return found, unknown


# ---------------------------------------------------------------------- rapport
MARKS = {"warn": "à améliorer", "ok": "bon réglage", "info": "information"}


def report(app: str, windows: str, build: int, admin: bool, catalog, statuses: dict, categories,
           bilan_items, startup_on, leftovers=None) -> str:
    """Rapport en texte brut, prêt à coller sur Discord, dans un e-mail ou sur un forum."""
    names = {c["id"]: c["name"] for c in categories}
    now = datetime.now()
    lines = [
        f"{app} : rapport du {now:%d/%m/%Y} à {now:%H:%M}",
        f"Système : {windows} (build {build}) · {'administrateur' if admin else 'mode limité'}",
        "",
    ]
    if bilan_items:
        warn = sum(1 for b in bilan_items if b.get("state") == "warn")
        lines.append(f"Bilan de performance : {len(bilan_items)} points mesurés, {warn} à améliorer")
        for b in bilan_items:
            reading = f" : {b['reading']}" if b.get("reading") else ""
            lines.append(f"  [{MARKS.get(b.get('state'), 'information')}] {b.get('title', '')}{reading}")
    else:
        lines.append("Bilan de performance : pas encore mesuré")
    lines.append("")
    on = [t for t in catalog if statuses.get(t.id) == "on"]
    lines.append(f"Réglages en marche : {len(on)} sur {len(catalog)}")
    for t in on:
        lines.append(f"  - {t.name} ({names.get(t.category, t.category)})")
    if leftovers is not None:
        lines += ["", f"Réglages à réparer : {len(leftovers) or 'aucun'}"]
        lines += [f"  - {i['title']} : {i['reading']}" for i in leftovers]
    if startup_on is not None:
        lines += ["", f"Applications lancées au démarrage : {startup_on}"]
    lines += ["", "Rapport créé par RegTweaker (helloptimizer.fr). Il ne contient ni nom d'utilisateur ni nom de PC."]
    return "\n".join(lines)
