# -*- coding: utf-8 -*-
"""Les guides de helloptimizer.fr auxquels l'application renvoie : adresse et titre, en un seul endroit."""
GUIDE = "https://helloptimizer.fr/articles-list/"
GUIDES = {
    "mode-alimentation-performances-windows-11": "Mode d'alimentation pour jouer",
    "cpu-100-pourcent-windows": "CPU à 100 % sous Windows",
    "activer-xmp-expo-ram": "Activer XMP ou EXPO",
    "windows-11-ram-elevee-au-repos": "RAM élevée au repos",
    "memoire-virtuelle-windows-11": "Mémoire virtuelle : quelle taille ?",
    "integrite-memoire-vbs-jeux": "Intégrité de la mémoire et jeux",
    "ecran-144hz-bloque-60hz": "Écran bloqué à 60 Hz",
    "gpu-sous-utilise": "GPU sous-utilisé en jeu",
    "temperature-cpu-gpu-normale": "Températures normales",
    "resizable-bar-smart-access-memory": "Resizable BAR et SAM",
    "desinstaller-pilote-graphique-ddu": "Pilote graphique propre (DDU)",
    "planification-gpu-acceleree-materiel": "Planification GPU accélérée",
    "windows-11-jeux-fenetres": "Optimisations des jeux fenêtrés",
    "mode-jeu-windows-11": "Mode Jeu de Windows 11",
    "fps-instables-pc": "FPS instables",
    "jeu-plante-crash-pc": "Jeu qui plante sur PC",
    "discord-overlay-acceleration-materielle-performances": "Discord : overlay et accélération matérielle",
    "activer-secure-boot-tpm-2-0": "Secure Boot et TPM 2.0",
    "desinstaller-edge": "Edge en arrière-plan",
    "liberer-espace-disque-windows-11": "Libérer de l'espace disque",
    "pc-lent-windows": "PC lent sous Windows",
    "unexpected-store-exception": "Disque, mémoire ou pilote ?",
    "demarrage-lent-windows-11": "Démarrage lent",
    "pc-lent-apres-mise-a-jour-windows-11": "PC lent après une mise à jour",
    "ecran-bleu-windows-11": "Écran bleu : diagnostic",
    "ping-eleve-pertes-paquets": "Ping élevé et pertes de paquets",
    "optimisation_latence_reseau": "Latence réseau : réglages Ethernet",
    "16-go-ram-suffisant-pour-jouer": "Mémoire : combien, et en double canal",
    "Cache": "Vider le cache NVIDIA DXCache et DirectX",
    "compilation-shaders-saccades": "Compilation des shaders et saccades",
    "reduire-input-lag-pc": "Réduire l'input lag",
    "windows-11-resoudre-les-problemes-usb-et-deconnexions": "Déconnexions USB : que faire",
    "windows-update-bloque-windows-11": "Windows Update bloqué",
    "disque-100-pourcent-windows-11": "Disque à 100 %",
    "nouveau-pc-gamer-que-faire-en-premier": "Nouveau PC : que faire en premier",
}


def link(slug):
    """{"url", "title"} d'un guide, ou None."""
    return {"url": GUIDE + slug, "title": GUIDES[slug]} if slug else None
