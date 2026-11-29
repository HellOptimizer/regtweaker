# Vérifier que RegTweaker-2.1.0.exe correspond à ces sources

L'exécutable publié sur https://helloptimizer.fr/download/regtweaker est construit par `build.py` (PyInstaller).
Le même fichier est joint à la [Release v2.1.0](https://github.com/HellOptimizer/regtweaker/releases/tag/v2.1.0).
PyInstaller ne produit pas un exe identique octet pour octet d'une compilation à l'autre, mais il embarque le code
compilé de chaque fichier source. `tools/verify_release.py` l'extrait de l'exe publié et le compare au code
compilé à partir des sources.

## Quelles sources utiliser

L'exe publié correspond à l'étiquette `v2.1.0` de ce dépôt :

```
git clone -c core.autocrlf=false https://github.com/HellOptimizer/regtweaker.git
cd regtweaker
git checkout v2.1.0
```

L'option `-c core.autocrlf=false` compte sous Windows : par défaut, Git y convertit les fins de ligne
à l'extraction, et les fichiers de l'interface ne seraient plus identiques octet par octet
à ceux de l'exe. Sous Linux et macOS, elle ne change rien.

L'archive « Source code » de la Release et l'archive des sources proposée sur https://helloptimizer.fr/code-source
contiennent les mêmes sources.

La branche `main` contient le même code remis en forme (indentation, guillemets, retours à la ligne),
sans changement de comportement. Comme la vérification compare les fichiers de l'interface octet par octet, elle ne réussit
que sur l'étiquette `v2.1.0`. `git diff v2.1.0 main` montre les différences.

## Lancer la vérification

```
pip install "pyinstaller>=6"
python tools/verify_release.py RegTweaker-2.1.0.exe .
```

Prérequis : **Python 3.12** (le bytecode dépend de la version de Python). Le script compare :

- `RegTweaker.py` et les 7 modules de `rtcore/` : bytecode, constantes et noms, hors numéros de ligne et chemins ;
- `ui/index.html`, `ui/app.css`, `ui/app.js`, `ui/logo.png` : octet par octet.

Résultat attendu : `12 éléments comparés : TOUS IDENTIQUES`.

SHA-256 de l'exe publié : `f174a91b1ace77e46fc0926b754a585465a49693f341dcaec1ae14641d9ff6f9`

## Composants tiers présents dans l'exe

Python 3.12 (licence PSF), pywebview (BSD), et le chargeur de PyInstaller (GPL avec exception, qui autorise la diffusion de l'exe).
L'interface s'affiche avec Microsoft Edge WebView2, fourni par Windows.
