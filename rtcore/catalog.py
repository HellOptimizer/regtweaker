# -*- coding: utf-8 -*-
"""Catalogue des réglages : uniquement des clés documentées ou lues par Windows, avec un effet concret.

Chaque réglage est un interrupteur :
  * activé    → les valeurs `value` sont écrites (après sauvegarde des valeurs d'origine) ;
  * désactivé → les valeurs d'origine sont restaurées, ou la valeur par défaut de Windows (`default`)
                si l'origine était déjà identique au réglage.
"""
from __future__ import annotations

import os
import winreg
from dataclasses import dataclass

from .registry import WOW64, normalize_key, read_data, read_value, short_key, split_key, values_equal
from .system import format_size


class _Delete:
    """Valeur par défaut « absente » : désactiver supprime la valeur."""

    def __repr__(self):
        return "DELETE"


DELETE = _Delete()

SESSION, REBOOT = "session", "reboot"
RESTART_LABELS = {None: "Effet immédiat", SESSION: "Après reconnexion", REBOOT: "Après redémarrage"}

HKCU, HKLM = "HKEY_CURRENT_USER", "HKEY_LOCAL_MACHINE"
CV_CU = HKCU + r"\Software\Microsoft\Windows\CurrentVersion"
CDM = CV_CU + r"\ContentDeliveryManager"
ADV = CV_CU + r"\Explorer\Advanced"
POL_CU = HKCU + r"\Software\Policies\Microsoft\Windows"
POL_LM = HKLM + r"\SOFTWARE\Policies\Microsoft"
ACCESS = HKCU + r"\Control Panel\Accessibility"
DESKTOP = HKCU + r"\Control Panel\Desktop"
MOUSE = HKCU + r"\Control Panel\Mouse"
POWER = HKLM + r"\SYSTEM\CurrentControlSet\Control\Power"
MM = HKLM + r"\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile"
CLASSIC_MENU = HKCU + r"\Software\Classes\CLSID\{86ca1aa0-34aa-4e8b-a509-50c905bae2a2}"
NET_CLASS_KEY = HKLM + r"\SYSTEM\CurrentControlSet\Control\Class\{4d36e972-e325-11ce-bfc1-08002be10318}"
# Stratégies de Microsoft pour les fonctions IA (modèle WindowsCopilot.admx et page « Manage Notepad »)
WINDOWS_AI = POL_LM + r"\Windows\WindowsAI"
PAINT_POLICY = HKLM + r"\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Paint"
NOTEPAD_POLICY = HKLM + r"\SOFTWARE\Policies\WindowsNotepad"

CATEGORIES = [
    {
        "id": "privacy",
        "name": "Publicités & confidentialité",
        "icon": "i-privacy",
        "subtitle": "Moins de publicités, de sollicitations et de données envoyées à Microsoft.",
    },
    {
        "id": "ai",
        "name": "IA de Windows",
        "icon": "i-ai",
        "subtitle": "Retrouver (Recall), Actions par clic (Click to Do), Bloc-notes et Paint : les stratégies de Microsoft.",
    },
    {
        "id": "desktop",
        "name": "Bureau & Explorateur",
        "icon": "i-desktop",
        "subtitle": "Un Explorateur et une barre des tâches plus pratiques au quotidien.",
    },
    {
        "id": "performance",
        "name": "Performances",
        "icon": "i-gauge",
        "subtitle": "Un démarrage plus rapide et un système plus réactif.",
    },
    {"id": "gaming", "name": "Jeux", "icon": "i-game", "subtitle": "Des réglages utiles quand vous jouez sur PC."},
]


@dataclass(frozen=True)
class Change:
    key: str
    name: str
    type: str
    value: object
    default: object = DELETE

    @property
    def ident(self):
        return (normalize_key(self.key).lower(), self.name.lower())

    def display_value(self) -> str:
        if self.type in ("REG_DWORD", "REG_QWORD"):
            return f"{self.value} (0x{int(self.value):X})"
        if self.name == "":
            return "(vide)"
        return str(self.value)


@dataclass
class Tweak:
    id: str
    category: str
    name: str
    description: str
    changes: list
    restart: str | None = None
    recommended: bool = False
    advanced: bool = False
    note: str = ""
    live: str | None = None  # application immédiate : menus, mouse, accessibility, effects, explorer
    off_delete_tree: str | None = None
    available: bool = True
    when: str | None = None  # libellé de prise d'effet personnalisé

    @property
    def hklm(self) -> bool:
        return any(normalize_key(c.key).startswith(HKLM) for c in self.changes)


def dword(key, name, value, default=DELETE):
    return Change(key, name, "REG_DWORD", int(value), default)


def text(key, name, value, default=DELETE):
    return Change(key, name, "REG_SZ", str(value), default)


# ---------------------------------------------------------------- éléments dynamiques
def detect_physical_adapters():
    """Cartes réseau physiques (drapeau NCF_PHYSICAL) : [(sous-clé, description)]."""
    adapters = []
    try:
        hive, sub = split_key(NET_CLASS_KEY)
        with winreg.OpenKey(hive, sub, 0, winreg.KEY_READ | WOW64) as root:
            index = 0
            while True:
                try:
                    name = winreg.EnumKey(root, index)
                except OSError:
                    break
                index += 1
                if not name.isdigit():
                    continue
                try:
                    with winreg.OpenKey(root, name, 0, winreg.KEY_QUERY_VALUE | WOW64) as adapter:
                        characteristics = winreg.QueryValueEx(adapter, "Characteristics")[0]
                        description = winreg.QueryValueEx(adapter, "DriverDesc")[0]
                except OSError:
                    continue
                if int(characteristics) & 0x4:
                    adapters.append((name, str(description)))
    except OSError:
        pass
    return adapters


def _hotkey_off(key, name, fallback: int):
    """Drapeaux d'accessibilité actuels sans le raccourci clavier (bit 0x4) : n'éteint jamais la fonction elle-même."""
    current = read_data(key, name, str(fallback))
    try:
        flags = int(str(current).strip())
    except ValueError:
        flags = fallback
    return text(key, name, str(flags & ~0x4), str(fallback))


def _edition() -> str:
    """Édition de Windows lue dans le registre : Core… = Famille, Professional, Enterprise, Education…"""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", 0,
                            winreg.KEY_QUERY_VALUE | WOW64) as key:
            return str(winreg.QueryValueEx(key, "EditionID")[0])
    except OSError:
        return ""


def _hiberfil_size():
    path = os.path.join((os.environ.get("SystemDrive") or "C:") + "\\", "hiberfil.sys")
    try:
        return os.path.getsize(path)
    except OSError:
        return None


# ---------------------------------------------------------------- catalogue
def build_catalog(build: int) -> list:
    win11 = build >= 22000
    # Microsoft documente les stratégies de Recall et de Click to Do pour Professionnel, Entreprise et Éducation.
    famille = _edition().lower().startswith("core")
    hors_famille = (" Microsoft documente ce réglage pour les éditions Professionnel, Entreprise et Éducation, "
                    "pas pour Famille.") if famille else ""
    adapters = detect_physical_adapters()
    hiber = _hiberfil_size()
    hiber_text = (
        f"Libère {format_size(hiber)} sur le disque système (fichier hiberfil.sys)."
        if hiber
        else "Libère l'espace du fichier hiberfil.sys (environ la taille de la mémoire vive)."
    )

    tweaks = [
        # ============================================================ Publicités & confidentialité
        Tweak(
            "start_ads",
            "privacy",
            "Menu Démarrer sans publicités",
            "Retire les applications suggérées, les recommandations et les notifications liées au compte Microsoft.",
            [
                dword(ADV, "Start_IrisRecommendations", 0),
                dword(ADV, "Start_AccountNotifications", 0),
                dword(CDM, "SubscribedContent-338388Enabled", 0),
                dword(CDM, "SystemPaneSuggestionsEnabled", 0),
            ],
            restart=SESSION,
            recommended=True,
        ),
        Tweak(
            "tips",
            "privacy",
            "Pas de conseils ni de sollicitations",
            "Supprime les astuces, l'écran « Terminons la configuration de votre appareil », l'accueil après "
            "les mises à jour et les suggestions dans Paramètres.",
            [
                dword(CDM, "SubscribedContent-338389Enabled", 0),
                dword(CDM, "SubscribedContent-310093Enabled", 0),
                dword(CDM, "SoftLandingEnabled", 0),
                dword(CV_CU + r"\UserProfileEngagement", "ScoobeSystemSettingEnabled", 0),
                dword(CDM, "SubscribedContent-338393Enabled", 0),
                dword(CDM, "SubscribedContent-353694Enabled", 0),
                dword(CDM, "SubscribedContent-353696Enabled", 0),
            ],
            recommended=True,
        ),
        Tweak(
            "lockscreen_ads",
            "privacy",
            "Écran de verrouillage sans publicités",
            "Retire les anecdotes, conseils et offres affichés sur l'écran de verrouillage.",
            [dword(CDM, "RotatingLockScreenOverlayEnabled", 0), dword(CDM, "SubscribedContent-338387Enabled", 0)],
            recommended=True,
            note="Sans effet si l'arrière-plan est « Windows à la une ».",
        ),
        Tweak(
            "silent_apps",
            "privacy",
            "Pas d'applications installées sans votre accord",
            "Empêche Windows d'installer de lui-même des jeux et applications sponsorisés.",
            [
                dword(CDM, "SilentInstalledAppsEnabled", 0),
                dword(CDM, "PreInstalledAppsEnabled", 0),
                dword(CDM, "OemPreInstalledAppsEnabled", 0),
            ],
            recommended=True,
        ),
        Tweak(
            "bing_search",
            "privacy",
            "Recherche Windows sans Bing",
            "La recherche du menu Démarrer n'affiche plus que vos applications, fichiers et paramètres : "
            "plus rapide et sans résultats web.",
            [
                dword(POL_CU + r"\Explorer", "DisableSearchBoxSuggestions", 1),
                dword(CV_CU + r"\Search", "BingSearchEnabled", 0),
            ],
            restart=SESSION,
            recommended=True,
        ),
        Tweak(
            "onedrive_ads",
            "privacy",
            "Explorateur sans publicités OneDrive",
            "Plus de bandeaux OneDrive en haut de l'Explorateur (sauvegarde de vos dossiers, espace de stockage). "
            "C'est l'option « Afficher les notifications du fournisseur de synchronisation » des Options des dossiers.",
            [dword(ADV, "ShowSyncProviderNotifications", 0)],
            recommended=True,
            live="explorer",
        ),
        Tweak(
            "search_highlights",
            "privacy",
            "Recherche sans « points forts »",
            "Plus d'image du jour, d'anecdotes ni d'actualités dans la zone et le panneau de recherche : la stratégie "
            "de Microsoft et l'option « Afficher les points forts de la recherche » de Paramètres.",
            [
                dword(POL_LM + r"\Windows\Windows Search", "EnableDynamicContentInWSB", 0),
                dword(CV_CU + r"\SearchSettings", "IsDynamicSearchBoxEnabled", 0),
            ],
            restart=SESSION,
            recommended=True,
            available=build >= 19044,
        ),
        Tweak(
            "cloud_search",
            "privacy",
            "Recherche sans résultats du cloud",
            "La recherche Windows ne montre plus le contenu de OneDrive, d'Outlook ni des autres services liés à vos "
            "comptes Microsoft, professionnel ou scolaire : seulement ce qui est sur le PC.",
            [
                dword(CV_CU + r"\SearchSettings", "IsMSACloudSearchEnabled", 0),
                dword(CV_CU + r"\SearchSettings", "IsAADCloudSearchEnabled", 0),
            ],
            restart=SESSION,
        ),
        Tweak(
            "feedback",
            "privacy",
            "Plus de demandes d'avis Windows",
            "Windows ne vous demande plus votre avis sur ses fonctions : la fréquence des commentaires passe sur "
            "« Jamais ».",
            [dword(HKCU + r"\Software\Microsoft\Siuf\Rules", "NumberOfSIUFInPeriod", 0)],
            recommended=True,
            note="« Données de diagnostic au minimum » ajoute la stratégie de Microsoft qui masque aussi ces demandes.",
        ),
        Tweak(
            "ad_id",
            "privacy",
            "Pas de publicité personnalisée",
            "Désactive l'identifiant de publicité et les suggestions personnalisées à partir de vos données "
            "de diagnostic.",
            [
                dword(CV_CU + r"\AdvertisingInfo", "Enabled", 0, default=1),
                dword(CV_CU + r"\Privacy", "TailoredExperiencesWithDiagnosticDataEnabled", 0),
            ],
            recommended=True,
        ),
        Tweak(
            "diagnostics",
            "privacy",
            "Données de diagnostic au minimum",
            "N'envoie à Microsoft que les données de diagnostic obligatoires et supprime les demandes d'avis.",
            [
                dword(POL_LM + r"\Windows\DataCollection", "AllowTelemetry", 1),
                dword(POL_LM + r"\Windows\DataCollection", "DoNotShowFeedbackNotifications", 1),
            ],
            restart=REBOOT,
            note="Paramètres affichera « Certains paramètres sont gérés par votre organisation ».",
        ),
        Tweak(
            "activity",
            "privacy",
            "Pas d'historique d'activité",
            "Windows n'enregistre plus la liste des applications et fichiers que vous ouvrez.",
            [
                dword(POL_LM + r"\Windows\System", "PublishUserActivities", 0),
                dword(POL_LM + r"\Windows\System", "UploadUserActivities", 0),
                dword(POL_LM + r"\Windows\System", "EnableActivityFeed", 0),
            ],
            restart=SESSION,
        ),
        # ============================================================ IA de Windows
        Tweak(
            "recall",
            "ai",
            "Supprimer Retrouver (Recall)",
            "Une fois activé, Retrouver enregistre régulièrement des instantanés de l'écran pour que vous puissiez y "
            "chercher ce que vous avez vu. Windows le retire et supprime les instantanés déjà enregistrés.",
            [
                dword(WINDOWS_AI, "AllowRecallEnablement", 0),
                dword(WINDOWS_AI, "DisableAIDataAnalysis", 1),
            ],
            restart=REBOOT,
            note="Retrouver n'existe que sur les PC Copilot+." + hors_famille,
            available=build >= 26100,
        ),
        Tweak(
            "click_to_do",
            "ai",
            "Désactiver Actions par clic (Click to Do)",
            "Actions par clic analyse l'écran pour proposer des actions sur le texte et les images (touche Windows + Q). "
            "Windows retire la fonction et ses raccourcis.",
            [dword(WINDOWS_AI, "DisableClickToDo", 1)],
            restart=REBOOT,
            note="Actions par clic n'existe que sur les PC Copilot+. Celui qui s'ouvre dans Retrouver ne change pas."
            + hors_famille,
            available=build >= 26100,
        ),
        Tweak(
            "notepad_ai",
            "ai",
            "Bloc-notes sans IA",
            "Retire du Bloc-notes les fonctions IA de Copilot, qui reformulent ou raccourcissent le texte.",
            [dword(NOTEPAD_POLICY, "DisableAIFeatures", 1)],
            when="Au prochain lancement du Bloc-notes",
            note="Vaut pour tous les comptes du PC.",
            available=build >= 22621,
        ),
        Tweak(
            "paint_ai",
            "ai",
            "Paint sans IA générative",
            "Retire de Paint le Cocréateur, le Remplissage génératif et le Créateur d'image.",
            [
                dword(PAINT_POLICY, "DisableCocreator", 1),
                dword(PAINT_POLICY, "DisableGenerativeFill", 1),
                dword(PAINT_POLICY, "DisableImageCreator", 1),
            ],
            when="Au prochain lancement de Paint",
            note="Le Cocréateur et le Remplissage génératif n'existent que sur les PC Copilot+. Les autres outils "
            "de Paint ne changent pas.",
            available=build >= 22621,
        ),
        # ============================================================ Bureau & Explorateur
        Tweak(
            "extensions",
            "desktop",
            "Afficher les extensions des fichiers",
            "Affiche .pdf, .exe, .zip… : vous repérez tout de suite les fichiers piégés comme « facture.pdf.exe ».",
            [dword(ADV, "HideFileExt", 0, default=1)],
            recommended=True,
            live="explorer",
        ),
        Tweak(
            "end_task",
            "desktop",
            "« Fin de tâche » dans la barre des tâches",
            "Un clic droit sur une application de la barre des tâches permet de la fermer quand elle ne répond plus.",
            [dword(ADV + r"\TaskbarDeveloperSettings", "TaskbarEndTask", 1)],
            restart=SESSION,
            recommended=True,
            available=build >= 22631,
        ),
        _sticky_keys_tweak(),
        Tweak(
            "autorun",
            "desktop",
            "Bloquer l'exécution automatique",
            "Une clé USB ou un CD ne peut plus lancer de programme tout seul à l'insertion.",
            [
                dword(CV_CU + r"\Policies\Explorer", "NoDriveTypeAutoRun", 0xFF),
                dword(
                    HKLM + r"\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Explorer",
                    "NoDriveTypeAutoRun",
                    0xFF,
                    default=0x91,
                ),
            ],
            restart=SESSION,
            recommended=True,
        ),
        Tweak(
            "this_pc",
            "desktop",
            "Ouvrir l'Explorateur sur « Ce PC »",
            "L'Explorateur s'ouvre directement sur vos disques au lieu de l'Accueil.",
            [dword(ADV, "LaunchTo", 1)],
        ),
        Tweak(
            "classic_menu",
            "desktop",
            "Menu du clic droit complet",
            "Le clic droit affiche directement toutes les options, sans passer par « Afficher plus d'options ».",
            [text(CLASSIC_MENU + r"\InprocServer32", "", "")],
            restart=SESSION,
            off_delete_tree=CLASSIC_MENU,
            available=win11,
        ),
        Tweak(
            "widgets",
            "desktop",
            "Retirer les Widgets",
            "Supprime le bouton Widgets (météo, actualités) de la barre des tâches.",
            [
                dword(POL_LM + r"\Dsh", "AllowNewsAndInterests", 0),
                dword(POL_LM + r"\Windows\Windows Feeds", "EnableFeeds", 0),
            ],
            restart=SESSION,
        ),
        Tweak(
            "hidden_files",
            "desktop",
            "Afficher les fichiers cachés",
            "Affiche les fichiers et dossiers masqués dans l'Explorateur.",
            [dword(ADV, "Hidden", 1, default=2)],
            live="explorer",
        ),
        # ============================================================ Performances
        Tweak(
            "startup_delay",
            "performance",
            "Applications de démarrage sans délai",
            "Windows lance vos applications de démarrage dès l'ouverture de session, sans attendre une dizaine "
            "de secondes.",
            [dword(CV_CU + r"\Explorer\Serialize", "StartupDelayInMSec", 0)],
            restart=SESSION,
            recommended=True,
        ),
        Tweak(
            "menus",
            "performance",
            "Menus et info-bulles plus rapides",
            "Les sous-menus s'ouvrent sans attendre et les info-bulles apparaissent plus vite.",
            [text(DESKTOP, "MenuShowDelay", "100", "400"), text(MOUSE, "MouseHoverTime", "200", "400")],
            recommended=True,
            live="menus",
        ),
        Tweak(
            "light_effects",
            "performance",
            "Effets visuels allégés",
            "Désactive les animations des fenêtres et la transparence. Utile sur un PC modeste.",
            [
                text(DESKTOP + r"\WindowMetrics", "MinAnimate", "0", "1"),
                dword(ADV, "TaskbarAnimations", 0),
                dword(CV_CU + r"\Themes\Personalize", "EnableTransparency", 0, default=1),
            ],
            live="effects",
            note="Les animations de la barre des tâches changent après reconnexion.",
        ),
        Tweak(
            "edge_background",
            "performance",
            "Edge ne tourne plus en arrière-plan",
            "Edge ne se précharge plus au démarrage de Windows et se ferme vraiment quand vous le quittez.",
            [dword(POL_LM + r"\Edge", "StartupBoostEnabled", 0), dword(POL_LM + r"\Edge", "BackgroundModeEnabled", 0)],
            when="Au prochain lancement d'Edge",
            note="Edge affichera « Géré par votre organisation » : c'est normal.",
        ),
        Tweak(
            "background_apps",
            "performance",
            "Applications en arrière-plan coupées",
            "Les applications du Microsoft Store (Courrier, Météo, Photos…) ne tournent plus en arrière-plan quand "
            "vous ne les utilisez pas : moins de processeur et de mémoire occupés.",
            [dword(POL_LM + r"\Windows\AppPrivacy", "LetAppsRunInBackground", 2)],
            restart=REBOOT,
            note="Les notifications de ces applications n'arrivent plus quand elles sont fermées.",
        ),
        Tweak(
            "maps_updates",
            "performance",
            "Cartes hors connexion jamais mises à jour en arrière-plan",
            "Windows ne télécharge plus de lui-même les mises à jour des cartes hors connexion : la stratégie de "
            "Microsoft qui coupe le téléchargement automatique.",
            [dword(POL_LM + r"\Windows\Maps", "AutoDownloadAndUpdateMapData", 0)],
            recommended=True,
            when="À la prochaine vérification des cartes",
            note="Utile seulement si des cartes hors connexion sont installées.",
        ),
        Tweak(
            "delivery_opt",
            "performance",
            "Pas de partage des mises à jour",
            "Windows n'envoie plus de morceaux de mises à jour aux autres PC d'Internet : votre connexion reste "
            "libre, utile en jeu en ligne.",
            [dword(POL_LM + r"\Windows\DeliveryOptimization", "DODownloadMode", 0)],
            recommended=True,
            when="Au prochain téléchargement de mise à jour",
        ),
        Tweak(
            "usb_suspend",
            "performance",
            "Éviter les déconnexions USB",
            "Windows ne met plus en veille les périphériques USB. Utile si une souris, un casque ou une "
            "interface audio se déconnecte.",
            [dword(HKLM + r"\SYSTEM\CurrentControlSet\Services\USB", "DisableSelectiveSuspend", 1)],
            restart=REBOOT,
        ),
        Tweak(
            "nic_power",
            "performance",
            "Éviter les coupures réseau",
            "Windows n'éteint plus votre carte réseau pour économiser l'énergie"
            + (" : " + ", ".join(desc for _, desc in adapters) + "." if adapters else "."),
            [dword(NET_CLASS_KEY + "\\" + sub, "PnPCapabilities", 24) for sub, _ in adapters],
            restart=REBOOT,
            available=bool(adapters),
        ),
        Tweak(
            "hibernate",
            "performance",
            "Supprimer la mise en veille prolongée",
            hiber_text + " Le démarrage rapide de Windows est aussi désactivé.",
            [dword(POWER, "HibernateEnabled", 0, default=1)],
            restart=REBOOT,
            advanced=True,
            note="Déconseillé sur un portable si vous utilisez la veille prolongée.",
        ),
        # ============================================================ Jeux
        Tweak(
            "game_dvr",
            "gaming",
            "Pas d'enregistrement en arrière-plan",
            "La Xbox Game Bar n'enregistre plus vos parties en permanence, ce qui évite des baisses d'images "
            "par seconde.",
            [
                dword(HKCU + r"\System\GameConfigStore", "GameDVR_Enabled", 0, default=1),
                dword(POL_LM + r"\Windows\GameDVR", "AllowGameDVR", 0),
            ],
            restart=SESSION,
            recommended=True,
        ),
        Tweak(
            "game_priority",
            "gaming",
            "Priorité multimédia des jeux",
            "Donne une priorité plus haute aux jeux qui passent par le service multimédia de Windows (MMCSS). Peu de "
            "jeux l'utilisent : l'effet est souvent nul, testez avant et après.",
            [
                dword(MM + r"\Tasks\Games", "GPU Priority", 8, default=8),
                dword(MM + r"\Tasks\Games", "Priority", 6, default=2),
                text(MM + r"\Tasks\Games", "Scheduling Category", "High", "Medium"),
                text(MM + r"\Tasks\Games", "SFIO Priority", "High", "Normal"),
                dword(MM, "SystemResponsiveness", 10, default=20),
                dword(MM, "NetworkThrottlingIndex", 0xFFFFFFFF, default=10),
            ],
            restart=REBOOT,
            advanced=True,
        ),
        Tweak(
            "power_throttling",
            "gaming",
            "Processeur à pleine puissance",
            "Windows ne bride plus les applications en arrière-plan. Conseillé sur un PC de bureau ; réduit "
            "l'autonomie d'un portable.",
            [dword(POWER + r"\PowerThrottling", "PowerThrottlingOff", 1)],
            restart=REBOOT,
        ),
        Tweak(
            "mouse_accel",
            "gaming",
            "Désactiver l'accélération de la souris",
            "Le pointeur suit exactement le mouvement de votre main : indispensable pour viser dans les jeux de tir.",
            [
                text(MOUSE, "MouseSpeed", "0", "1"),
                text(MOUSE, "MouseThreshold1", "0", "6"),
                text(MOUSE, "MouseThreshold2", "0", "10"),
            ],
            live="mouse",
        ),
        Tweak(
            "hags",
            "gaming",
            "Planification GPU accélérée (HAGS)",
            "Nécessaire à la génération d'images DLSS. L'effet sur la latence et les images par seconde varie selon "
            "le jeu : mesurez avant et après. Demande une carte graphique et un pilote récents.",
            [dword(HKLM + r"\SYSTEM\CurrentControlSet\Control\GraphicsDrivers", "HwSchMode", 2, default=1)],
            restart=REBOOT,
            advanced=True,
        ),
        Tweak(
            "vbs_off",
            "gaming",
            "Désactiver l'intégrité de la mémoire",
            "La protection « intégrité de la mémoire » (VBS) peut coûter des images par seconde dans certains jeux. "
            "La couper retire une protection de Windows contre les pilotes malveillants.",
            [dword(HKLM + r"\SYSTEM\CurrentControlSet\Control\DeviceGuard\Scenarios\HypervisorEnforcedCodeIntegrity",
                   "Enabled", 0, default=1)],
            restart=REBOOT,
            advanced=True,
            note="Réservé à un PC de jeu. Certains anti-triches, comme Vanguard (Valorant), peuvent l'exiger. Microsoft "
            "conseille de la laisser active ; vous pouvez la réactiver ici ou dans Sécurité Windows, Sécurité de l'appareil, Isolation du noyau.",
        ),
        Tweak(
            "timer_resolution",
            "gaming",
            "Résolution de minuterie globale",
            "Rétablit la précision de minuterie demandée par certains jeux, pour des images plus régulières.",
            [
                dword(
                    HKLM + r"\SYSTEM\CurrentControlSet\Control\Session Manager\kernel",
                    "GlobalTimerResolutionRequests",
                    1,
                )
            ],
            restart=REBOOT,
            advanced=True,
            available=win11,
        ),
        Tweak(
            "driver_updates",
            "gaming",
            "Garder vos pilotes",
            "Windows ne remplace plus vos pilotes (graphiques et autres) par ses propres versions. Pensez à les "
            "mettre à jour vous-même depuis le site du fabricant.",
            [
                dword(
                    HKLM + r"\SOFTWARE\Microsoft\Windows\CurrentVersion\DriverSearching",
                    "SearchOrderConfig",
                    0,
                    default=1,
                )
            ],
            advanced=True,
        ),
    ]
    return [t for t in tweaks if t.available]


def _sticky_keys_tweak() -> Tweak:
    return Tweak(
        "sticky_keys",
        "desktop",
        "Plus de fenêtre « Touches rémanentes » par erreur",
        "Appuyer cinq fois sur Maj ou maintenir Maj enfoncée n'ouvre plus les fenêtres d'accessibilité. "
        "Les fonctions restent disponibles dans Paramètres.",
        [
            _hotkey_off(ACCESS + r"\StickyKeys", "Flags", 510),
            _hotkey_off(ACCESS + r"\Keyboard Response", "Flags", 126),
            _hotkey_off(ACCESS + r"\ToggleKeys", "Flags", 62),
        ],
        recommended=True,
        live="accessibility",
    )


def tweak_status(tweak: Tweak) -> str:
    """on, partial, off, ou denied (valeurs illisibles)."""
    matches = errors = 0
    for change in tweak.changes:
        try:
            current = read_value(change.key, change.name)
        except OSError:
            errors += 1
            continue
        if current["exists"] and values_equal(change.type, current["data"], change.value):
            matches += 1
    if tweak.changes and matches == len(tweak.changes):
        return "on"
    if matches:
        return "partial"
    return "denied" if errors else "off"


def tweak_details(tweak: Tweak):
    return [
        {"key": short_key(c.key), "name": c.name or "(par défaut)", "value": c.display_value()} for c in tweak.changes
    ]
