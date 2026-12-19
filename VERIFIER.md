# Vérifier que RegTweaker-3.4.0.exe correspond à ces sources

L’exécutable publié sur https://helloptimizer.fr/download/regtweaker est construit par `build.py` (PyInstaller).
Le même fichier est joint à la [Release v3.4.0](https://github.com/HellOptimizer/regtweaker/releases/tag/v3.4.0).
PyInstaller ne produit pas un exe identique octet pour octet d’une compilation à l’autre, mais il embarque le code
compilé de chaque fichier source. `tools/verify_release.py` l’extrait de l’exe publié et le compare au code
compilé à partir des sources.

## Quelles sources utiliser

L’exe publié correspond à l’étiquette `v3.4.0` de ce dépôt :

```
git clone -c core.autocrlf=false https://github.com/HellOptimizer/regtweaker.git
cd regtweaker
git checkout v3.4.0
```

L’option `-c core.autocrlf=false` compte sous Windows : par défaut, Git y convertit les fins de ligne
à l’extraction, et les fichiers de l’interface ne seraient plus identiques octet par octet
à ceux de l’exe. Sous Linux et macOS, elle ne change rien.

L’archive « Source code » de la Release et l’archive des sources proposée sur https://helloptimizer.fr/code-source
contiennent les mêmes sources.

À la sortie de la version 3.4.0, l’étiquette `v3.4.0` et la branche `main` contiennent les mêmes sources.

## Lancer la vérification

```
pip install "pyinstaller>=6"
python tools/verify_release.py RegTweaker-3.4.0.exe .
```

Prérequis : **Python 3.12** (le bytecode dépend de la version de Python). Le script compare :

- `RegTweaker.py` et les 11 modules de `rtcore/` : bytecode, constantes et noms, hors numéros de ligne et chemins ;
- `ui/index.html`, `ui/app.css`, `ui/app.js`, `ui/logo.png` : octet par octet.

Résultat attendu : `17 éléments comparés : TOUS IDENTIQUES`.

SHA-256 de l’exe publié : `a9b4f9828bdfff8ffaee07bcfb98f1125ff429534205dd5dfad38d59c6735d41`

## Composants tiers présents dans l’exe

Python 3.12 (licence PSF), pywebview (BSD), et le chargeur de PyInstaller (GPL avec exception, qui autorise la diffusion de l’exe).
L’interface s’affiche avec Microsoft Edge WebView2, fourni par Windows.
