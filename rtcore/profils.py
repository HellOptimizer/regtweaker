# -*- coding: utf-8 -*-
"""Le choix guidé : un type de PC et des envies, traduits en une liste de réglages à relire avant de l'activer.

Les réglages avancés n'y figurent jamais, et ceux qui ne conviennent pas à un portable en sont retirés."""
from __future__ import annotations

PCS = [
    {"id": "jeu", "name": "PC de jeu fixe", "text": "Priorité au jeu, à la souris et au réseau.", "icon": "i-game",
     "ids": ["power_throttling", "mouse_accel", "windowed_games", "nic_power", "nic_saving", "edge_background", "active_hours"]},
    {"id": "portable", "name": "Portable", "text": "L'autonomie d'abord, sans rien couper d'utile.", "icon": "i-laptop",
     "ids": ["edge_background", "background_apps", "active_hours"],
     "never": ["power_throttling", "usb_suspend", "nic_power", "nic_saving", "clock_seconds"]},
    {"id": "quotidien", "name": "PC de tous les jours", "text": "Travail, famille, Internet : du calme et de l'ordre.",
     "icon": "i-desktop", "ids": ["active_hours", "this_pc"]},
    {"id": "modeste", "name": "PC ancien ou modeste", "text": "Le moins de choses possible en arrière-plan.", "icon": "i-gauge",
     "ids": ["light_effects", "edge_background", "background_apps"], "never": ["clock_seconds"]},
]
ENVIES = [
    {"id": "calme", "name": "Le moins de publicités et de données envoyées", "icon": "i-privacy",
     "ids": ["edge_ads", "cloud_search", "diagnostics", "activity", "typing_data", "online_speech", "language_list"]},
    {"id": "sans_ia", "name": "Sans les fonctions IA de Windows", "icon": "i-ai",
     "ids": ["recall", "click_to_do", "notepad_ai", "paint_ai"]},
    {"id": "pratique", "name": "Un Explorateur et une barre des tâches plus simples", "icon": "i-folder",
     "ids": ["this_pc", "classic_menu", "widgets", "search_icon", "task_view"]},
]


def choose(catalog, pc: str, envies) -> list:
    """Identifiants proposés, dans l'ordre du catalogue : les recommandés, puis ceux du PC et des envies."""
    chosen = {t.id for t in catalog if t.recommended}
    never = set()
    for item in PCS:
        if item["id"] == pc:
            chosen.update(item["ids"])
            never = set(item.get("never", ()))
    for item in ENVIES:
        if item["id"] in set(envies or ()):
            chosen.update(item["ids"])
    return [t.id for t in catalog if t.id in chosen - never and not t.advanced]
