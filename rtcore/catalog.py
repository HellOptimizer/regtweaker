# -*- coding: utf-8 -*-
"""Catalogue des réglages : uniquement des clés documentées ou lues par Windows, avec un effet concret.

Chaque réglage est un interrupteur :
  * activé    → les valeurs `value` sont écrites (après sauvegarde des valeurs d'origine) ;
  * désactivé → les valeurs d'origine sont restaurées, ou la valeur par défaut de Windows (`default`)
                si l'origine était déjà identique au réglage.
"""
from __future__ import annotations

import winreg
from dataclasses import dataclass

from . import externe
from .ecriture import Op
from .guides import link
from .registry import (
    WOW64,
    data_from_json,
    normalize_key,
    read_data,
    read_value,
    short_key,
    split_key,
    values_equal,
)
from .system import format_size


class _Delete:
    """Valeur par défaut « absente » : désactiver supprime la valeur."""

    def __repr__(self):
        return "DELETE"


class _Keep:
    """Valeur d'origine déjà identique au réglage : désactiver n'y touche pas (pilotes, valeurs sans défaut connu)."""

    def __repr__(self):
        return "KEEP"


DELETE = _Delete()
KEEP = _Keep()

EXPLORER, SESSION, REBOOT = "explorer", "session", "reboot"
RESTART_LABELS = {
    None: "Effet immédiat",
    EXPLORER: "Après redémarrage de l'Explorateur",
    SESSION: "Après reconnexion",
    REBOOT: "Après redémarrage",
}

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
EDGE = POL_LM + r"\Edge"
GPU_PREFERENCES = HKCU + r"\Software\Microsoft\DirectX\UserGpuPreferences"
ACTIVE_HOURS = (8, 2)  # de 8 h à 2 h : 18 heures, le plus que Windows accepte
# Économies d'énergie des cartes Ethernet : mots-clés de Microsoft (*EEE) et des pilotes Realtek et Intel
NIC_SAVING = ("*EEE", "EEE", "AdvancedEEE", "EnableGreenEthernet", "GigaLite", "PowerSavingMode")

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
    accept: tuple = ()  # autres valeurs qui vont aussi loin que le réglage : elles comptent comme « en marche »
    token: str = ""  # une seule option dans une valeur texte « A=1;B=0; » partagée avec d'autres réglages

    @property
    def ident(self):
        return (normalize_key(self.key).lower(), self.name.lower())

    def matches(self, data) -> bool:
        if self.token:
            return tokens(data).get(self.token) == str(self.value)
        return any(values_equal(self.type, data, v) for v in (self.value, *self.accept))

    def display_value(self) -> str:
        if self.token:
            return f"{self.token}={self.value}"
        if self.type in ("REG_DWORD", "REG_QWORD"):
            return f"{self.value} (0x{int(self.value):X})" if int(self.value) > 9 else str(self.value)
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
    extern: tuple = ()  # (identifiant, valeur en marche, valeur à l'arrêt) : réglage fait par une commande de Windows
    guide: str | None = None  # guide du site qui explique ce réglage
    new: bool = False  # arrivé avec cette version de RegTweaker
    settings: tuple = ()  # (adresse ms-settings, chemin) : où le faire soi-même quand Windows refuse l'écriture

    @property
    def hklm(self) -> bool:
        """Demande les droits administrateur : valeur commune au PC, ou commande de Windows."""
        return bool(self.extern) or any(normalize_key(c.key).startswith((HKLM, "HKEY_USERS")) for c in self.changes)


def dword(key, name, value, default=DELETE):
    return Change(key, name, "REG_DWORD", int(value), default)


def text(key, name, value, default=DELETE):
    return Change(key, name, "REG_SZ", str(value), default)


# ---------------------------------------------------------------- options dans une valeur texte
def tokens(data) -> dict:
    """{« SwapEffectUpgradeEnable » : « 1 »} d'une valeur « SwapEffectUpgradeEnable=1;VRROptimizeEnable=0; »."""
    return dict(part.split("=", 1) for part in str(data or "").split(";") if "=" in part)


def with_token(data, name: str, value) -> str:
    """La même valeur avec une option changée (None : retirée), les autres intactes et dans leur ordre."""
    options = tokens(data)
    if value is None:
        options.pop(name, None)
    else:
        options[name] = str(value)
    return "".join(f"{k}={v};" for k, v in options.items())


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


def ethernet_saving(adapters) -> list:
    """Valeurs d'économie d'énergie présentes sur les cartes Ethernet : [(sous-clé, nom, type)]. Le Wi-Fi et le
    Bluetooth sont écartés : ces valeurs y ont un autre sens."""
    found = []
    for sub, _ in adapters:
        key = NET_CLASS_KEY + "\\" + sub
        if str(read_data(key, "*PhysicalMediaType", "")) in ("9", "10"):
            continue
        for name in NIC_SAVING:
            try:
                value = read_value(key, name)
            except OSError:
                continue
            if value["exists"]:
                found.append((sub, name, value["type"]))
    return found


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


# ---------------------------------------------------------------- catalogue
def build_catalog(build: int) -> list:
    win11 = build >= 22000
    # Microsoft documente les stratégies de Recall et de Click to Do pour Professionnel, Entreprise et Éducation.
    famille = _edition().lower().startswith("core")
    hors_famille = (" Microsoft documente ce réglage pour les éditions Professionnel, Entreprise et Éducation, "
                    "pas pour Famille.") if famille else ""
    adapters = detect_physical_adapters()
    hiber = externe.hiberfil_size()
    hiber_text = (
        f"Libère {format_size(hiber)} sur le disque système (fichier hiberfil.sys)."
        if hiber
        else "Windows n'écrit plus la mémoire du PC dans le fichier hiberfil.sys, souvent lourd de plusieurs Go."
    )
    saving = ethernet_saving(adapters)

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
            restart=EXPLORER,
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
            restart=EXPLORER,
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
            restart=EXPLORER,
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
            restart=EXPLORER,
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
        Tweak(
            "typing_data",
            "privacy",
            "Saisie et écriture non analysées",
            "Windows ne se construit plus de dictionnaire à partir de ce que vous tapez ou écrivez au stylet, et n'envoie "
            "plus d'extraits de saisie à Microsoft.",
            [
                dword(HKCU + r"\Software\Microsoft\InputPersonalization", "RestrictImplicitTextCollection", 1),
                dword(HKCU + r"\Software\Microsoft\InputPersonalization", "RestrictImplicitInkCollection", 1),
                dword(HKCU + r"\Software\Microsoft\Input\TIPC", "Enabled", 0),
            ],
            note="Les suggestions du clavier tactile et la reconnaissance de votre écriture deviennent moins précises.",
            new=True,
        ),
        Tweak(
            "online_speech",
            "privacy",
            "Voix non envoyée à Microsoft",
            "Coupe la reconnaissance vocale en ligne : ce que vous dictez n'est plus traité sur les serveurs de Microsoft.",
            [dword(HKCU + r"\Software\Microsoft\Speech_OneCore\Settings\OnlineSpeechPrivacy", "HasAccepted", 0)],
            note="La dictée (Windows + H) demande cette option : elle vous proposera de la réactiver.",
            new=True,
        ),
        Tweak(
            "language_list",
            "privacy",
            "Liste de langues cachée aux sites",
            "Les sites web ne lisent plus la liste des langues installées dans Windows, un des détails qui servent à "
            "reconnaître un visiteur.",
            [dword(HKCU + r"\Control Panel\International\User Profile", "HttpAcceptLanguageOptOut", 1)],
            when="Au prochain lancement du navigateur",
            note="Concerne les navigateurs qui suivent ce réglage de Windows.",
            new=True,
        ),
        Tweak(
            "recent_files",
            "privacy",
            "Pas de fichiers récents affichés",
            "L'Explorateur et le menu Démarrer ne montrent plus les derniers fichiers et dossiers ouverts. Utile sur un PC "
            "partagé ou quand vous montrez votre écran.",
            [
                dword(CV_CU + r"\Explorer", "ShowRecent", 0),
                dword(CV_CU + r"\Explorer", "ShowFrequent", 0),
                # Depuis la version 26H2, le menu Démarrer a son propre réglage ; avant, il suit celui de tout Windows
                dword(CV_CU + r"\Start", "ShowSuggestedFiles", 0) if build >= 26300 else dword(ADV, "Start_TrackDocs", 0),
            ],
            restart=EXPLORER,
            note="" if build >= 26300 else "Les listes de fichiers récents des applications de la barre des tâches se vident aussi.",
            new=True,
        ),
        Tweak(
            "edge_ads",
            "privacy",
            "Edge sans publicités ni sollicitations",
            "Plus d'actualités sur la page d'accueil, de coupons et de comparateur de prix, de conseils, ni de demande "
            "de faire d'Edge et de Bing vos choix par défaut. Votre navigation ne sert plus à personnaliser les publicités.",
            [
                dword(EDGE, "NewTabPageContentEnabled", 0),
                dword(EDGE, "EdgeShoppingAssistantEnabled", 0),
                dword(EDGE, "ShowRecommendationsEnabled", 0),
                dword(EDGE, "SpotlightExperiencesAndRecommendationsEnabled", 0),
                dword(EDGE, "DefaultBrowserSettingsCampaignEnabled", 0),
                dword(EDGE, "PersonalizationReportingEnabled", 0),
            ],
            when="Au prochain lancement d'Edge",
            note="Edge affichera « Géré par votre organisation » : c'est normal. Microsoft précise que les actualités, les "
            "achats et les conseils ne suivent pas ces stratégies dans un profil Edge connecté à un compte Microsoft.",
            guide="desinstaller-edge",
            new=True,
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
            restart=EXPLORER,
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
            restart=EXPLORER,
            off_delete_tree=CLASSIC_MENU,
            available=win11,
        ),
        Tweak(
            "widgets",
            "desktop",
            "Retirer les Widgets",
            "Supprime le bouton Widgets (météo, actualités) de la barre des tâches.",
            [dword(POL_LM + r"\Dsh", "AllowNewsAndInterests", 0) if win11 else dword(POL_LM + r"\Windows\Windows Feeds", "EnableFeeds", 0)],
            restart=EXPLORER,
            settings=("ms-settings:taskbar", "Paramètres, Personnalisation, Barre des tâches, interrupteur Widgets"),
        ),
        Tweak(
            "hidden_files",
            "desktop",
            "Afficher les fichiers cachés",
            "Affiche les fichiers et dossiers masqués dans l'Explorateur.",
            [dword(ADV, "Hidden", 1, default=2)],
            live="explorer",
        ),
        Tweak(
            "dark_mode",
            "desktop",
            "Mode sombre",
            "Les applications, le menu Démarrer et la barre des tâches passent en sombre.",
            [
                dword(CV_CU + r"\Themes\Personalize", "AppsUseLightTheme", 0, default=1),
                dword(CV_CU + r"\Themes\Personalize", "SystemUsesLightTheme", 0, default=1),
            ],
            live="theme",
            new=True,
        ),
        Tweak(
            "taskbar_left",
            "desktop",
            "Barre des tâches à gauche",
            "Le bouton Démarrer et les icônes reviennent à gauche, comme dans Windows 10.",
            [dword(ADV, "TaskbarAl", 0, default=1)],
            restart=EXPLORER,
            available=win11,
            new=True,
        ),
        Tweak(
            "search_icon",
            "desktop",
            "Recherche réduite à une icône",
            "La zone de recherche de la barre des tâches devient une simple icône : plus de place pour vos applications.",
            [Change(CV_CU + r"\Search", "SearchboxTaskbarMode", "REG_DWORD", 1, accept=(0,))],  # 0 : déjà masquée en entier
            restart=EXPLORER,
            available=win11,
            new=True,
        ),
        Tweak(
            "task_view",
            "desktop",
            "Retirer le bouton Vue des tâches",
            "Enlève ce bouton de la barre des tâches. Windows + Tab l'ouvre toujours.",
            [dword(ADV, "ShowTaskViewButton", 0)],
            restart=EXPLORER,
            new=True,
        ),
        Tweak(
            "clock_seconds",
            "desktop",
            "Secondes dans l'horloge",
            "L'heure de la barre des tâches affiche aussi les secondes.",
            [dword(ADV, "ShowSecondsInSystemClock", 1)],
            restart=EXPLORER,
            note="Microsoft indique que cet affichage consomme un peu plus d'énergie.",
            available=build >= 22621 or not win11,
            new=True,
        ),
        Tweak(
            "compact_explorer",
            "desktop",
            "Explorateur plus dense",
            "Réduit l'espace entre les fichiers : davantage d'éléments à l'écran, comme avant Windows 11.",
            [dword(ADV, "UseCompactMode", 1)],
            restart=EXPLORER,
            available=win11,
            new=True,
        ),
        Tweak(
            "numlock",
            "desktop",
            "Verr Num actif au démarrage",
            "Le pavé numérique écrit des chiffres dès l'écran de connexion, pour taper votre code PIN sans y penser.",
            [
                text(HKCU + r"\Control Panel\Keyboard", "InitialKeyboardIndicators", "2", "0"),
                Change(r"HKEY_USERS\.DEFAULT\Control Panel\Keyboard", "InitialKeyboardIndicators", "REG_SZ", "2147483650",
                       "2147483648", accept=("2",)),
            ],
            restart=REBOOT,
            note="Si rien ne change, cherchez « NumLock » dans le BIOS : il peut imposer son propre choix.",
            new=True,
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
            guide="demarrage-lent-windows-11",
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
            guide="desinstaller-edge",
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
            guide="windows-11-ram-elevee-au-repos",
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
            guide="windows-11-resoudre-les-problemes-usb-et-deconnexions",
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
            guide="optimisation_latence_reseau",
        ),
        Tweak(
            "hibernate",
            "performance",
            "Supprimer la mise en veille prolongée",
            hiber_text + " Le démarrage rapide de Windows est aussi désactivé.",
            [dword(POWER, "HibernateEnabled", 0, default=1)],
            extern=(("hibernate", "off", "on"),),
            advanced=True,
            note="Déconseillé sur un portable si vous utilisez la veille prolongée. RegTweaker passe par la commande de Windows "
            "(powercfg /hibernate off), la seule qui supprime le fichier : jusqu'à la version 4, il restait sur le disque.",
            guide="liberer-espace-disque-windows-11",
        ),
        Tweak(
            "fast_startup",
            "performance",
            "Éteindre vraiment le PC",
            "Coupe le démarrage rapide : « Arrêter » ferme Windows en entier au lieu d'en garder une partie pour la fois "
            "suivante. Utile quand un périphérique, un pilote ou un double démarrage pose problème.",
            [dword(HKLM + r"\SYSTEM\CurrentControlSet\Control\Session Manager\Power", "HiberbootEnabled", 0, default=1)],
            when="Au prochain arrêt du PC",
            note="Le démarrage suivant peut être un peu plus long, surtout sur un disque dur.",
            guide="demarrage-lent-windows-11",
            new=True,
        ),
        Tweak(
            "active_hours",
            "performance",
            "Pas de redémarrage entre 8 h et 2 h",
            "Windows Update ne redémarre plus le PC de lui-même pendant ces 18 heures, le plus que Windows accepte.",
            [
                dword(POL_LM + r"\Windows\WindowsUpdate", "SetActiveHours", 1),
                dword(POL_LM + r"\Windows\WindowsUpdate", "ActiveHoursStart", ACTIVE_HOURS[0]),
                dword(POL_LM + r"\Windows\WindowsUpdate", "ActiveHoursEnd", ACTIVE_HOURS[1]),
            ],
            when="À la prochaine mise à jour",
            note="Windows Update affichera « Certains paramètres sont gérés par votre organisation ». Les mises à jour "
            "s'installent toujours : redémarrez quand vous le choisissez.",
            new=True,
        ),
        Tweak(
            "nic_saving",
            "performance",
            "Carte Ethernet sans économies d'énergie",
            "Coupe les modes d'économie de la carte (EEE, Ethernet vert…), qui la mettent en veille entre deux échanges. "
            "Intel indique que le retour à pleine puissance peut ajouter une petite latence.",
            [Change(NET_CLASS_KEY + "\\" + sub, name, kind, 0 if kind == "REG_DWORD" else "0", KEEP)
             for sub, name, kind in saving],
            restart=REBOOT,
            available=bool(saving),
            note="Ce sont les propriétés de l'onglet « Avancé » de la carte, dans le Gestionnaire de périphériques. Une mise à "
            "jour du pilote peut les remettre.",
            guide="optimisation_latence_reseau",
            new=True,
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
            guide="fps-instables-pc",
        ),
        Tweak(
            "xbox_button",
            "gaming",
            "Bouton Xbox de la manette libéré",
            "Appuyer sur le bouton Xbox n'ouvre plus la Game Bar par-dessus le jeu. Steam et les émulateurs peuvent alors "
            "l'utiliser. Windows + G l'ouvre toujours.",
            [dword(HKCU + r"\Software\Microsoft\GameBar", "UseNexusForGameBarEnabled", 0)],
            new=True,
        ),
        Tweak(
            "windowed_games",
            "gaming",
            "Optimisations des jeux fenêtrés",
            "Les jeux DirectX 10 et 11 en fenêtre ou sans bordure passent par un affichage plus direct : Microsoft annonce "
            "moins de latence, et c'est nécessaire à l'Auto HDR et à la fréquence variable dans ces jeux.",
            [Change(GPU_PREFERENCES, "DirectXUserGlobalSettings", "REG_SZ", "1", token="SwapEffectUpgradeEnable")],
            when="Au prochain lancement du jeu",
            note="Si un jeu s'affiche mal, coupez ce réglage ou excluez ce jeu dans Paramètres, Affichage, Graphiques.",
            guide="windows-11-jeux-fenetres",
            available=win11,
            new=True,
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
            guide="reduire-input-lag-pc",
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
            guide="planification-gpu-acceleree-materiel",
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
            guide="integrite-memoire-vbs-jeux",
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


# ---------------------------------------------------------------- état et écritures d'un réglage
def tweak_status(tweak: Tweak) -> str:
    """on, partial, off, ou denied (valeurs illisibles)."""
    matches = errors = 0
    for change in tweak.changes:
        try:
            current = read_value(change.key, change.name)
        except OSError:
            errors += 1
            continue
        if current["exists"] and change.matches(current["data"]):
            matches += 1
    for ident, on, _ in tweak.extern:
        try:
            matches += externe.read(ident) == on
        except OSError:
            errors += 1
    total = len(tweak.changes) + len(tweak.extern)
    if total and matches == total:
        return "on"
    if matches and not all(c.default is KEEP for c in tweak.changes):  # un pilote laisse souvent une de ces valeurs à zéro
        return "partial"
    return "denied" if errors else "off"


def apply_ops(tweak: Tweak) -> list:
    """Les écritures qui mettent le réglage en marche."""
    ops = []
    for c in tweak.changes:
        if c.accept and c.matches(read_data(c.key, c.name, None)):
            continue  # une autre valeur qui va aussi loin : celle de l'utilisateur est gardée
        data = with_token(read_data(c.key, c.name, ""), c.token, c.value) if c.token else c.value
        ops.append(Op(c.key, c.name, True, c.type, data))
    return ops


def revert_ops(tweak: Tweak, entry_for) -> list:
    """Les écritures qui l'arrêtent : la valeur d'origine si elle différait du réglage, sinon la valeur par défaut de
    Windows. `entry_for` donne la valeur sauvegardée d'un changement."""
    ops = []
    for c in tweak.changes:
        entry = entry_for(c) or {}
        saved = bool(entry.get("captured"))
        original = data_from_json(entry["type"], entry.get("data")) if saved and entry.get("exists") else None
        if c.token:
            before = tokens(original).get(c.token)
            data = with_token(read_data(c.key, c.name, ""), c.token, before if before != str(c.value) else None)
            ops.append(Op(c.key, c.name, bool(data), c.type, data, entry.get("ancestor")))
        elif saved and not (entry.get("exists") and c.matches(original)):
            if entry.get("exists"):
                ops.append(Op(c.key, c.name, True, entry["type"], original))
            else:
                ops.append(Op(c.key, c.name, False, ancestor=entry.get("ancestor")))
        elif c.default is KEEP:
            continue
        elif c.default is DELETE:
            ops.append(Op(c.key, c.name, False, ancestor=entry.get("ancestor")))
        else:
            ops.append(Op(c.key, c.name, True, c.type, c.default))
    return ops


def _shown(exists, data) -> str:
    if not exists:
        return "absente"
    if isinstance(data, (bytes, bytearray)):
        return bytes(data).hex(" ")[:60]
    return str(data) if str(data) else "(vide)"


def tweak_details(tweak: Tweak, entry_for=None):
    """Chaque valeur : ce que le réglage écrit, ce qu'elle vaut maintenant, ce qu'elle valait avant RegTweaker."""
    rows = []
    for c in tweak.changes:
        row = {"key": short_key(c.key), "name": c.name or "(par défaut)", "value": c.display_value()}
        try:
            now = read_value(c.key, c.name)
            row["now"] = _shown(now["exists"], now.get("data"))
        except OSError:
            row["now"] = "illisible"
        entry = entry_for(c) if entry_for else None
        row["origin"] = "inconnue" if not entry or not entry.get("captured") else _shown(entry.get("exists"), entry.get("data"))
        rows.append(row)
    return rows


def tweak_names(tweak: Tweak) -> list:
    """Noms des valeurs, pour la recherche."""
    return [c.token or c.name for c in tweak.changes if c.token or c.name]


def tweak_guide(tweak: Tweak):
    return link(tweak.guide)
