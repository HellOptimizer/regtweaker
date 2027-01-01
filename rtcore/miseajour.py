# -*- coding: utf-8 -*-
"""Recherche d'une nouvelle version, uniquement quand l'utilisateur clique sur le bouton.

Une seule requête à l'API publique de GitHub (dernière version publiée du dépôt). Rien n'est envoyé sur le PC :
ni identifiant, ni nom d'utilisateur, ni réglage. Sans réponse, l'application continue normalement."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

API = "https://api.github.com/repos/{repo}/releases/latest"


def version_tuple(text: str) -> tuple:
    """« v3.1.0 » → (3, 1, 0). Tuple vide si le texte ne contient aucun numéro."""
    return tuple(int(n) for n in re.findall(r"\d+", text or "")[:3])


def check(repo: str, current: str, timeout: float = 8) -> dict:
    """Compare la version installée avec la dernière version publiée sur GitHub."""
    request = urllib.request.Request(
        API.format(repo=repo),
        headers={"Accept": "application/vnd.github+json", "User-Agent": f"{repo.split('/')[-1]}/{current}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 403:  # limite de l'API publique : 60 requêtes par heure et par adresse
            return {"ok": False, "error": "GitHub limite les recherches pour le moment : réessayez dans une heure."}
        if error.code == 404:
            return {"ok": False, "error": "Aucune version publiée n'a été trouvée sur GitHub."}
        return {"ok": False, "error": f"GitHub a répondu par une erreur {error.code} : réessayez plus tard."}
    except (urllib.error.URLError, OSError):
        return {"ok": False, "error": "GitHub ne répond pas : vérifiez la connexion à Internet."}
    except ValueError:
        return {"ok": False, "error": "La réponse de GitHub est illisible : réessayez plus tard."}
    data = data if isinstance(data, dict) else {}
    latest = version_tuple(str(data.get("tag_name") or ""))
    if not latest:
        return {"ok": False, "error": "Aucune version publiée n'a été trouvée sur GitHub."}
    return {
        "ok": True,
        "current": current,
        "latest": ".".join(str(n) for n in latest),
        "newer": latest > version_tuple(current),
        "date": str(data.get("published_at") or "")[:10],
        "release": str(data.get("html_url") or ""),
    }
