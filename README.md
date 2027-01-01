# RegTweaker

RegTweaker rassemble les réglages Windows que je conseille dans les guides de [helloptimizer.fr](https://helloptimizer.fr), avec une règle simple : tout ce qu’il change, il sait le défaire. Il est testé sous Windows 11 26H2 ; Windows 10 est visé, sans essai publié.

![RegTweaker 5.0.0, l’accueil](docs/accueil.webp)

*L’accueil, sur un PC d’exemple. Chaque feuille de l’arbre est un réglage : une capsule violette, il est en marche ; un carré vide, il est à l’arrêt.*

## Télécharger

Prenez l’exe de la [dernière Release](https://github.com/HellOptimizer/regtweaker/releases/latest) ou celui de la [page du site](https://helloptimizer.fr/download/regtweaker), c’est le même fichier. Il n’y a rien à installer : il se lance tel quel et demande les droits administrateur.

L’exe n’est pas signé, donc SmartScreen affiche un avertissement au premier lancement (« Informations complémentaires », puis « Exécuter quand même »). Si vous voulez vérifier avant de le lancer, [VERIFIER.md](VERIFIER.md) explique comment le comparer aux sources de ce dépôt.

L’interface s’affiche avec WebView2, déjà présent sur un Windows 10 ou 11 à jour. Elle suit le thème clair ou sombre de Windows, et tout se fait aussi au clavier.

## Ce qu’il fait

Jusqu’à 59 réglages, selon la version de Windows et le matériel, sont rangés sur 5 pages : Publicités & confidentialité, IA de Windows, Bureau & Explorateur, Performances et Jeux. Chacun est un interrupteur qui montre l’état réel du PC et s’applique tout de suite. Les plus délicats sont repliés dans « Réglages avancés ». Des filtres montrent ceux qui sont en marche, à l’arrêt, recommandés ou nouveaux. « Détails » compare chaque valeur du registre : maintenant, en marche et à l’origine.

**Choisir pour mon PC** pose deux questions (à quoi sert ce PC, ce que vous aimeriez en plus), puis propose une liste à relire : vous décochez ce que vous ne voulez pas, et rien ne change avant le bouton du bas. Les réglages avancés n’y figurent jamais.

**Chercher un réglage** (Ctrl + F) fouille toutes les pages à la fois, y compris les points du bilan, les noms des valeurs du registre et les mots que l’on emploie d’habitude : « pub », « télémétrie », « latence ».

Si un réglage n’est plus en marche depuis votre dernier passage, l’accueil le dit, avec la version de Windows d’avant et celle de maintenant quand elle a changé. **Remettre en marche** les rétablit d’un clic ; **Laisser comme ça** cesse de les signaler.

La page **IA de Windows** applique les stratégies que Microsoft documente pour ses fonctions IA : **Supprimer Retrouver (Recall)** (avec les instantanés déjà enregistrés), **Désactiver Actions par clic (Click to Do)**, **Bloc-notes sans IA** et **Paint sans IA générative** (Cocréateur, Remplissage génératif, Créateur d’image). Retrouver et Actions par clic sont les noms de Recall et de Click to Do dans Windows en français ; ils n’existent que sur les PC Copilot+ et s’affichent à partir de Windows 11 24H2 ; les deux autres, à partir de Windows 11 22H2. Sous Windows 10, la page n’apparaît pas. Les valeurs viennent de ces pages de Microsoft : [WindowsAI Policy CSP](https://learn.microsoft.com/windows/client-management/mdm/policy-csp-windowsai), [Manage Recall](https://learn.microsoft.com/windows/client-management/manage-recall), [Manage Click to Do](https://learn.microsoft.com/windows/client-management/manage-click-to-do) et [Manage Notepad](https://learn.microsoft.com/windows/client-management/manage-notepad).

Sur l’accueil, **Activer les recommandations** met en marche les 18 réglages recommandés, ceux qui conviennent à tous les PC, portables compris. Les autres, c’est vous qui choisissez.

Le **Bilan de performance** reprend les vérifications mesurables des guides du site : jusqu’à 32 points, en six thèmes, plus une ligne par logiciel d’overlay installé, par écran supplémentaire mal réglé et par disque presque plein. Chaque ligne donne la valeur relevée et le guide qui l’explique.

- Processeur et mémoire : mode d’alimentation, charge du processeur au repos, vitesse de la mémoire (XMP ou EXPO), double canal, mémoire disponible, mémoire virtuelle, intégrité de la mémoire.
- Carte graphique et écran : écran branché sur la carte graphique ou sur la carte mère, fréquence des écrans, température et ralentissement thermique (NVIDIA), emplacement PCIe (NVIDIA), Resizable BAR, âge du pilote, planification GPU, optimisations des jeux fenêtrés.
- Windows et jeux : version de Windows encore suivie ou non par Microsoft, réglages à réparer, Mode Jeu, Edge en arrière-plan, Secure Boot et TPM 2.0.
- Overlays en jeu : la Xbox Game Bar, dont l’enregistrement en arrière-plan se coupe en un clic, puis les logiciels qui peuvent s’afficher par-dessus les jeux : Steam, Discord, NVIDIA App, GeForce Experience, AMD Software, RivaTuner Statistics Server (les compteurs de MSI Afterburner), EA app, Ubisoft Connect, GOG GALAXY, Overwolf et Medal. Pour chacun : installé ou ouvert, où couper son overlay, un bouton qui ouvre l’application et, quand l’éditeur en publie une, sa page d’aide. Leurs réglages sont rangés dans chaque application, souvent avec le compte : RegTweaker n’y touche pas.
- Stockage et stabilité : place libre, type et état du disque système, durée du démarrage d’après le journal de Windows, applications au démarrage, mise à jour en attente, écrans bleus des 30 derniers jours.
- Réseau : Wi-Fi ou Ethernet, câble limité à 100 Mbps, 20 pings vers la box (sans passer par Internet), économies d’énergie de la carte Ethernet, mise en veille de la carte réseau.

Le bilan garde aussi le nombre de points à améliorer à chaque passage : un petit graphique montre l’évolution, et une ligne dit ce qui a été corrigé et ce qui est nouveau depuis le relevé précédent.

Le bilan ne fait que lire. Quand il propose une correction, sur une ligne ou avec **Tout corriger**, elle est sauvegardée et annulable comme le reste, y compris le passage au mode d’alimentation **Performances optimales**.

À côté, il y a trois outils du quotidien :

- **Applications au démarrage** : applications classiques et du Microsoft Store, avec le même mécanisme que l’onglet Démarrage du Gestionnaire des tâches, et les tâches planifiées, que cet onglet ne montre pas. Un programme supprimé depuis est signalé. Rien n’est supprimé.
- **Nettoyage** : fichiers temporaires, rapports d’erreurs, cache des mises à jour, caches de shaders (DirectX, NVIDIA, AMD, Intel), anciens installateurs de pilotes, fichiers de plantage et corbeille, avec la taille que vous allez récupérer.
- **Sauvegarde** : export `.reg`, point de restauration et **Tout annuler**. Dans « Mes réglages dans un fichier », **Exporter** enregistre la liste de ce qui est en marche ; après une réinstallation de Windows ou sur un autre PC, **Importer** la relit, montre ce qui sera activé (les réglages avancés restent à cocher) et l’applique après un point de restauration.

En bas du bilan, **Demander de l’aide** prépare un rapport texte du PC (Windows, bilan, réglages en marche) à coller sur un forum ou sur Discord. Il ne contient ni votre nom d’utilisateur ni le nom du PC.

La page **À propos** propose **Rechercher une mise à jour**. Rien ne part tant que vous ne cliquez pas : c’est une requête à l’API publique de GitHub, et aucune information sur votre PC n’est envoyée.

## Réparer

D’autres logiciels d’optimisation, des scripts et d’anciens tutoriels laissent des réglages qui gênent Windows longtemps après. La page **Réparer** passe 26 vérifications précises et explique ce que chaque point provoque :

![La page Réparer](docs/reparer.webp)

- **Ce qui bloque une fonction** : Windows Update coupé ou suspendu pour des années, services essentiels ou Microsoft Store désactivés, Gestionnaire des tâches interdit, nombre de processeurs limité dans msconfig, mémoire virtuelle coupée, adresses de Microsoft bloquées dans le fichier hosts.
- **Ce qui réduit la sécurité** : Microsoft Defender, pare-feu, SmartScreen ou contrôle de compte coupés, mode test, protections Spectre et Meltdown retirées.
- **Ce qui ralentit ou déstabilise** : horloge de débogage forcée (`useplatformclock`), téléchargements bridés (fenêtre TCP), processeur limité sous 100 %, TRIM coupé, récupération du pilote graphique coupée, IPv6 coupé, applications fermées de force à l’arrêt.

**Remettre par défaut** écrit la valeur de Windows, jamais une valeur à nous, et l’action s’annule dans l’historique. **Ne plus signaler** laisse un choix volontaire tranquille. Ce n’est pas un nettoyeur de registre : rien n’est supprimé au hasard.

## Priorité au jeu

Le bouton **Priorité au jeu**, en haut du menu (« Ferme le reste, rétablit après »), prépare le PC avant une partie, puis remet tout comme avant.

![Priorité au jeu, avant la partie](docs/priorite-au-jeu.webp)

- **Ce qui est fermé** : les applications ouvertes, rangées par famille (navigateurs, lanceurs de jeux, discussion et musique, capture et overlays, synchronisation, arrière-plan), et les autres fenêtres ouvertes que vous cochez vous-même. Les applications sont fermées comme avec la croix de la fenêtre ; une fenêtre qui demande d’enregistrer un document reste ouverte.
- **Pendant la partie** : Windows Update en pause (comme « Suspendre les mises à jour », au plus tard jusqu’au lendemain), indexation de la recherche arrêtée, mode d’alimentation le plus performant, jeu au premier plan en priorité « Haute », applications d’arrière-plan refermées si elles se relancent. Chaque point se coupe ; la pause des mises à jour et de l’indexation demande les droits administrateur.
- **À la fin** (**Terminer et tout rétablir**, ou 20 secondes après la fermeture du jeu) : tout est rétabli et les applications fermées sont rouvertes avec les droits ordinaires de votre session ; une application qui ne se rouvre pas est signalée. Ce que vous avez changé vous-même pendant la partie n’est pas écrasé.

Pendant la partie, l’écran affiche la mémoire libérée (la mémoire disponible avant et après la fermeture), la part du processeur qu’utilisaient les applications fermées, puis en direct la mémoire disponible et la charge du processeur. Ces chiffres sont lus dans Windows, sur votre PC.

Jamais fermés, même cochés : Windows, la sécurité, les anti-triche, les pilotes, RegTweaker, le jeu et le lanceur dont il dépend. Chaque changement est noté dans `%APPDATA%\RegTweaker\partie_en_cours.json` avant d’être fait : si le PC s’éteint pendant la partie, RegTweaker propose de tout rétablir au lancement suivant.

## Comment il annule

1. Avant d’écrire quoi que ce soit, RegTweaker sauvegarde la valeur d’origine.
2. Un réglage s’applique en entier ou pas du tout : si Windows refuse une de ses valeurs, celles déjà écrites sont remises aussitôt. Chaque écriture est relue.
3. Quand vous coupez un réglage, la valeur d’origine revient. Si elle était déjà identique au réglage, c’est la valeur par défaut de Windows qui est remise.
4. L’**Historique** garde chaque action, avec ses valeurs d’avant et d’après. Chacune s’annule séparément (Ctrl + Z pour la dernière), même des semaines plus tard, et ce que vous avez changé depuis n’est pas écrasé.
5. **Tout annuler** remet chaque valeur sauvegardée et supprime les clés que RegTweaker a créées.

Certains réglages agissent immédiatement (menus, souris, touches rémanentes, effets visuels). D’autres attendent l’Explorateur, une reconnexion ou un redémarrage : un bandeau le dit, même après avoir fermé RegTweaker, et l’Explorateur se relance d’un clic sans fermer vos applications.

Si RegTweaker est ouvert avec le mot de passe d’un autre compte administrateur, il règle quand même la session ouverte à l’écran, et l’accueil l’indique.

La sauvegarde est rangée dans `%APPDATA%\RegTweaker\startup_backup\`, les journaux dans `%APPDATA%\RegTweaker\logs\`. Le suivi d’un passage à l’autre tient dans `%APPDATA%\RegTweaker\suivi.json` (la version de Windows, les réglages en marche et l’état des points du bilan) et l’historique dans `historique.json`, sans nom d’utilisateur ni nom de PC.

## Lancer depuis les sources

Il faut Python 3.9 ou plus récent, sous Windows :

```
pip install -r requirements.txt
python RegTweaker.py
```

Il se relance tout seul en administrateur. Avec `--no-elevate`, il s’ouvre sans les droits et les réglages du système restent verrouillés ; `--debug` ajoute les outils de développement.

Sans fenêtre, pour un script lancé après une réinstallation (dans une invite de commandes ouverte en administrateur) :

```
start /wait RegTweaker.exe --appliquer mes-reglages.json     active les réglages d’un fichier exporté (ajouter --avances pour les réglages avancés)
start /wait RegTweaker.exe --rapport rapport.txt             écrit le rapport du PC
```

Le code de sortie vaut 0 si tout est fait, 1 si un réglage a échoué, 2 si le fichier est illisible, si les droits manquent ou si RegTweaker est déjà ouvert.

Pour construire l’exe, `python build.py` le crée dans `dist\RegTweaker.exe`.

## Où est quoi

- `RegTweaker.py` : la fenêtre et la file de travail, qui passe les modifications une par une.
- `rtcore/catalog.py` : les réglages, avec leurs valeurs, la valeur par défaut de Windows et le moment où ils prennent effet. `rtcore/profils.py` : le choix guidé.
- `rtcore/ecriture.py` : l’écriture « tout ou rien » et l’annulation. `rtcore/historique.py` : les actions gardées d’un lancement à l’autre.
- `rtcore/reparer.py` : les 26 vérifications de la page Réparer.
- `rtcore/externe.py` : les réglages qui passent par une commande de Windows (`powercfg`, `bcdedit`, `netsh`, `schtasks`), toujours relus et annulables.
- `rtcore/session.py` : le compte ouvert à l’écran et la fenêtre unique.
- `rtcore/registry.py` et `rtcore/backup.py` : l’écriture dans le registre (vue 64 bits), la sauvegarde des valeurs d’origine et l’export `.reg`.
- `rtcore/bilan.py` : le bilan, en lecture seule (`powercfg`, WMI, `nvidia-smi`, `tpmtool`, registre, ping de la box).
- `rtcore/overlays.py` : les overlays en jeu, en lecture seule (applications installées, processus ouverts).
- `rtcore/partie.py` : Priorité au jeu (relevé des processus et des fenêtres, fermeture, pauses, journal, rétablissement), par les fonctions de Windows, sans module à installer.
- `rtcore/suivi.py` : la mémoire d’un passage à l’autre, réglages remis par Windows et relevés du bilan.
- `rtcore/startup.py` et `rtcore/cleanup.py` : le démarrage et le nettoyage. Le nettoyage ne suit aucun lien, vérifie chaque dossier et garde les fichiers récents.
- `rtcore/partage.py`, `rtcore/miseajour.py` et `rtcore/system.py` : l’export et l’import, le rapport d’aide, la recherche de mise à jour, les droits et le thème.
- `ui/` : l’interface, en HTML, CSS et JavaScript. La police est [Bricolage Grotesque](https://github.com/ateliertriay/bricolage), sous licence OFL (`ui/fonts/OFL.txt`).
- `tests/` : les tests du moteur, sur une vraie clé du registre créée pour l’occasion (`HKCU\Software\RegTweakerEssai-…`) et retirée ensuite : chaque réglage y est activé puis annulé, et l’état final doit être identique à la valeur près. `test_partie.py` joue des parties entières face à un faux Windows, `test_robustesse.py` essaie chaque version de Windows, des fichiers abîmés et des droits refusés, et `test_interface.py` clique dans l’interface branchée sur ce moteur.
- `tools/apercu.py` : ouvre l’interface dans un navigateur, sur une clé de test, ou avec les vraies données du PC en lecture seule (`--reel`). C’est pratique pour retoucher l’interface.
- `tools/verify_release.py` : la vérification décrite dans [VERIFIER.md](VERIFIER.md).

## Un problème, une idée ?

Ouvrez une issue ici, ou écrivez-moi depuis [helloptimizer.fr/contact](https://helloptimizer.fr/contact).

## Licence

MIT, voir [LICENSE](LICENSE). Vous pouvez lire le code, le modifier et le réutiliser, y compris dans un projet commercial, tant que la mention de copyright reste. Le logiciel est fourni tel quel, sans garantie.

## Soutenir

RegTweaker est gratuit, sans publicité, et il ne collecte rien. S’il vous a rendu service, un don sur [Ko-fi](https://ko-fi.com/helloptimizer) (carte bancaire ou soutien mensuel) ou par [PayPal](https://paypal.me/HellOptimizerFR) m’aide à continuer. Avec ou sans don, tout reste gratuit.
