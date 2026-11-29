# Vérifier que RegTweaker-2.1.0.exe correspond à ces sources

L'exécutable publié sur https://helloptimizer.fr/download/regtweaker est construit par `build.py` (PyInstaller).
PyInstaller ne produit pas un exe identique octet pour octet d'une compilation à l'autre, mais il embarque le code
compilé de chaque fichier source. `tools/verify_release.py` l'extrait de l'exe publié et le compare au code
compilé à partir de ce dossier.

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
