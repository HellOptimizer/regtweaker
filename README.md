# RegTweaker 2.1 — HellOptimizer.fr

RegTweaker propose des réglages Windows simples, sauvegardés et réversibles, pour Windows 10 et 11, ainsi que deux outils du quotidien : les applications au démarrage et le nettoyage de disque.

- Page publique : https://helloptimizer.fr/download/regtweaker
- Fiche détaillée : https://helloptimizer.fr/software/pack-details-3
- Version publiée : [Release v2.1.0](https://github.com/HellOptimizer/regtweaker/releases/tag/v2.1.0), exécutable identique à celui du site (voir `VERIFIER.md`)

## Utilisation

| Méthode | Commande |
|---|---|
| Exécutable (recommandé) | `RegTweaker-2.1.0.exe` téléchargé sur le site, ou `dist\RegTweaker.exe` après `python build.py` : il demande lui-même les droits administrateur |
| Depuis les sources | `python RegTweaker.py` (relance automatique en administrateur) |
| Sans élévation | `python RegTweaker.py --no-elevate` (mode limité : les réglages du système sont verrouillés) |
| Outils de développement | `python RegTweaker.py --no-elevate --debug` |

- **Accueil** : l'état du PC et un bouton **Activer les recommandations**. Les 13 réglages recommandés conviennent à tous les PC, portables compris.
- **Réglages** (4 pages) : chaque réglage est un interrupteur qui montre l'état réel du PC et **s'applique tout de suite**. Les réglages délicats sont repliés dans « Réglages avancés ».
- **Applications au démarrage** : le même mécanisme que l'onglet Démarrage du Gestionnaire des tâches. Rien n'est supprimé.
- **Nettoyage** : fichiers temporaires, rapports d'erreurs, cache des mises à jour et corbeille, avec la taille récupérable.
- **Sauvegarde** : export `.reg`, point de restauration, **Tout annuler** et historique.

L'interface suit le thème clair ou sombre de Windows. Elle utilise Microsoft Edge WebView2, déjà intégré à Windows 10 et 11 à jour.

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
| `rtcore/catalog.py` | Les 30 réglages : valeurs, valeurs par défaut de Windows, prise d'effet, recommandés ou avancés |
| `rtcore/backup.py` | Sauvegarde des valeurs d'origine (format v3, conversion automatique depuis v1 et v2), export `.reg` |
| `rtcore/startup.py` | Applications au démarrage (`StartupApproved`, comme le Gestionnaire des tâches) |
| `rtcore/cleanup.py` | Nettoyage de disque, avec garde-fous : aucun lien suivi, dossiers vérifiés, fichiers récents conservés |
| `rtcore/system.py` | Droits, version de Windows, thème, point de restauration, application immédiate (`SystemParametersInfo`) |
| `ui/` | Interface HTML/CSS/JS |
| `tools/make_logo.py`, `assets/` | Logo vectoriel et icône multi-tailles |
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
