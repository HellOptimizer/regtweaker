# RegTweaker 3.0 — HellOptimizer.fr

RegTweaker propose des réglages Windows simples, sauvegardés et réversibles, pour Windows 10 et 11, un **bilan de performance** qui mesure ce qui freine réellement le PC, et deux outils du quotidien : les applications au démarrage et le nettoyage de disque.

- Page publique : https://helloptimizer.fr/download/regtweaker
- Fiche détaillée : https://helloptimizer.fr/software/pack-details-3
- Version publiée : [Release v3.1.0](https://github.com/HellOptimizer/regtweaker/releases/tag/v3.1.0), exécutable identique à celui du site (voir `VERIFIER.md`)

## Utilisation

| Méthode | Commande |
|---|---|
| Exécutable (recommandé) | `RegTweaker-3.1.0.exe` téléchargé sur le site, ou `dist\RegTweaker.exe` après `python build.py` : il demande lui-même les droits administrateur |
| Depuis les sources | `python RegTweaker.py` (relance automatique en administrateur) |
| Sans élévation | `python RegTweaker.py --no-elevate` (mode limité : les réglages du système sont verrouillés) |
| Outils de développement | `python RegTweaker.py --no-elevate --debug` |

- **Accueil** : l'état du PC et un bouton **Activer les recommandations**. Les 14 réglages recommandés conviennent à tous les PC, portables compris.
- **Bilan de performance** : les vérifications mesurables des guides de helloptimizer.fr, jusqu'à 26 points en cinq thèmes. Chaque ligne affiche la valeur relevée et le guide qui l'explique. Le test réseau échange 20 pings avec la box, sans passer par Internet. Le bilan ne fait que lire ; chaque correction proposée (**Corriger**, **Tout corriger**) est sauvegardée et annulable, y compris le passage au mode d'alimentation **Performances optimales**.
  - Processeur et mémoire : mode d'alimentation (y compris « Meilleures performances »), charge du processeur au repos, vitesse de la mémoire (XMP ou EXPO), mémoire disponible, mémoire virtuelle, intégrité de la mémoire.
  - Carte graphique et écran : écran branché sur la carte graphique ou sur la carte mère, fréquence de l'écran, température et ralentissement thermique (NVIDIA), Resizable BAR, âge du pilote, planification GPU, optimisations des jeux fenêtrés.
  - Windows et jeux : Mode Jeu, enregistrement de la Game Bar, Edge en arrière-plan, Secure Boot et TPM 2.0.
  - Stockage et stabilité : place libre, type et état du disque système, applications au démarrage, mise à jour en attente, écrans bleus des 30 derniers jours.
  - Réseau : Wi-Fi ou Ethernet, 20 pings vers la box (sans passer par Internet), économies d'énergie de la carte Ethernet, mise en veille de la carte réseau.
- **Réglages** (4 pages) : chaque réglage est un interrupteur qui montre l'état réel du PC et **s'applique tout de suite**. Les réglages délicats sont repliés dans « Réglages avancés ».
- **Applications au démarrage** : le même mécanisme que l'onglet Démarrage du Gestionnaire des tâches. Rien n'est supprimé.
- **Nettoyage** : fichiers temporaires, rapports d'erreurs, cache des mises à jour et corbeille, avec la taille récupérable.
- **Sauvegarde** : export `.reg`, point de restauration, **Tout annuler** et historique. **Exporter mes réglages** enregistre la liste des réglages en marche dans un fichier ; après une réinstallation de Windows ou sur un autre PC, **Importer** la relit, montre ce qui sera activé (les réglages avancés restent à cocher) et l'applique après un point de restauration.
- **Demander de l'aide** (bas du bilan) : un rapport texte du PC (Windows, bilan, réglages en marche) à copier ou à enregistrer, à coller sur un forum ou sur Discord. Il ne contient ni le nom d'utilisateur ni le nom du PC.
- **À propos** : version, licence, liens, et **Rechercher une mise à jour**. La recherche n'a lieu que sur demande : une requête à l'API publique de GitHub, sans rien envoyer sur le PC.

L'interface se présente comme un tableau de commande : chaque réglage a son levier Marche/Arrêt et l'étiquette de la valeur écrite dans le registre, l'accueil montre un témoin par réglage, et le bilan affiche la valeur relevée (Hz, MT/s, %). Elle suit le thème clair ou sombre de Windows. Elle utilise Microsoft Edge WebView2, déjà intégré à Windows 10 et 11 à jour.

## Fonctionnement d'un réglage

1. **Activer** : la valeur d'origine est sauvegardée, puis les nouvelles valeurs sont écrites.
2. **Désactiver** : la valeur d'origine est rétablie. Si elle était déjà identique au réglage, RegTweaker rétablit la valeur par défaut de Windows.
3. **Tout annuler** : chaque valeur sauvegardée revient à son état d'origine. Les clés créées par RegTweaker sont supprimées.

Certains réglages agissent immédiatement : menus, souris, touches rémanentes, effets visuels, Explorateur. Les autres prennent effet après une reconnexion ou un redémarrage, et un bandeau le signale.

## Architecture

| Élément | Rôle |
|---|---|
| `RegTweaker.py` | Contrôleur (file de travail unique pour les modifications) et API exposée à l'interface |
| `rtcore/registry.py` | Accès natif au registre (`winreg`, vue 64 bits), nettoyage des clés créées |
| `rtcore/catalog.py` | Les 33 réglages : valeurs, valeurs par défaut de Windows, prise d'effet, recommandés ou avancés |
| `rtcore/backup.py` | Sauvegarde des valeurs d'origine (format v3, conversion automatique depuis v1 et v2), export `.reg` |
| `rtcore/bilan.py` | Bilan de performance (lecture seule : `powercfg`, affichage, WMI, `nvidia-smi`, `tpmtool`, registre, ping de la box) et mode d'alimentation, avec retour au mode d'origine |
| `rtcore/startup.py` | Applications au démarrage (`StartupApproved`, comme le Gestionnaire des tâches) |
| `rtcore/cleanup.py` | Nettoyage de disque, avec garde-fous : aucun lien suivi, dossiers vérifiés, fichiers récents conservés |
| `rtcore/system.py` | Droits, version de Windows, thème, point de restauration, application immédiate (`SystemParametersInfo`), presse-papiers |
| `rtcore/partage.py` | Export et relecture des réglages en marche (fichier JSON), rapport texte pour demander de l'aide |
| `rtcore/miseajour.py` | Recherche de mise à jour à la demande (dernière version publiée sur GitHub) |
| `ui/` | Interface HTML/CSS/JS |
| `tools/make_logo.py`, `assets/` | Logo « l'arborescence » (une clé du registre dont la branche se termine par un interrupteur) et icône multi-tailles |
| `tools/apercu.py` | Aperçu de l'interface dans un navigateur, avec les données réelles du PC, sans rien modifier |
| `tools/verify_release.py` | Vérifie que l'exe publié correspond à ces sources (voir `VERIFIER.md`) |

Fichiers de l'utilisateur : `%APPDATA%\RegTweaker\startup_backup\` pour la sauvegarde et `%APPDATA%\RegTweaker\logs\` pour les journaux.

## Construire l'exécutable

```
pip install -r requirements.txt
python build.py
```

> L'exécutable n'est pas signé, donc SmartScreen avertit au premier lancement. Pour le signer, il faut un certificat de signature de code émis à votre nom (par exemple Certum Open Source) et la commande `signtool sign /fd sha256 /tr http://timestamp.digicert.com /td sha256 dist\RegTweaker.exe`.

## Licence

Code publié sous **licence MIT** (fichier `LICENSE`) : vous pouvez le lire, le compiler, le modifier et le réutiliser,
y compris dans un projet commercial, à condition de conserver la mention de copyright. Le logiciel est fourni tel quel, sans garantie.

## Soutenir le projet

Le logiciel est gratuit, sans publicité ni collecte de données. S’il vous rend service, vous pouvez soutenir
son développement sur [Ko-fi](https://ko-fi.com/helloptimizer) (carte bancaire ou soutien mensuel)
ou par [PayPal](https://paypal.me/HellOptimizerFR). Tout reste gratuit, avec ou sans don.
