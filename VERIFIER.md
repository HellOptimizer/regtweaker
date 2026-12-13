# Vérifier que RegTweaker-3.2.1.exe correspond à ces sources

L’exécutable publié sur https://helloptimizer.fr/download/regtweaker est construit par `build.py` (PyInstaller).
Le même fichier est joint à la [Release v3.2.1](https://github.com/HellOptimizer/regtweaker/releases/tag/v3.2.1).
PyInstaller ne produit pas un exe identique octet pour octet d’une compilation à l’autre, mais il embarque le code
compilé de chaque fichier source. `tools/verify_release.py` l’extrait de l’exe publié et le compare au code
compilé à partir des sources.

## Quelles sources utiliser

L’exe publié correspond à l’étiquette `v3.2.1` de ce dépôt :

```
git clone -c core.autocrlf=false https://github.com/HellOptimizer/regtweaker.git
cd regtweaker
git checkout v3.2.1
```

L’option `-c core.autocrlf=false` compte sous Windows : par défaut, Git y convertit les fins de ligne
à l’extraction, et les fichiers de l’interface ne seraient plus identiques octet par octet
à ceux de l’exe. Sous Linux et macOS, elle ne change rien.

L’archive « Source code » de la Release et l’archive des sources proposée sur https://helloptimizer.fr/code-source
contiennent les mêmes sources.

À la sortie de la version 3.2.1, l’étiquette `v3.2.1` et la branche `main` contiennent les mêmes sources.

## Lancer la vérification

```
pip install "pyinstaller>=6"
python tools/verify_release.py RegTweaker-3.2.1.exe .
```

Prérequis : **Python 3.12** (le bytecode dépend de la version de Python). Le script compare :

- `RegTweaker.py` et les 10 modules de `rtcore/` : bytecode, constantes et noms, hors numéros de ligne et chemins ;
- `ui/index.html`, `ui/app.css`, `ui/app.js`, `ui/logo.png` : octet par octet.

Résultat attendu : `15 éléments comparés : TOUS IDENTIQUES`.

SHA-256 de l’exe publié : `0ac142aab7e7cc6d80de9c15dda4b90115e04e77700e4209311f29c6c3dc1dfb`

## Composants tiers présents dans l’exe

Python 3.12 (licence PSF), pywebview (BSD), et le chargeur de PyInstaller (GPL avec exception, qui autorise la diffusion de l’exe).
L’interface s’affiche avec Microsoft Edge WebView2, fourni par Windows.
