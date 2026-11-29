# -*- coding: utf-8 -*-
"""Preuve de correspondance : RegTweaker-2.1.0.exe publié <-> sources (25/11/2026).
Compare le bytecode Python embarqué dans l'exe (PyInstaller) avec la compilation des fichiers sources,
et les fichiers de l'interface (ui/) octet par octet.
Usage : python -I -X utf8 verify_regtweaker.py <exe> <dossier source>"""
import marshal, sys, zlib
from pathlib import Path
from PyInstaller.archive.readers import CArchiveReader, ZlibArchiveReader

sys.stdout.reconfigure(encoding='utf-8')
exe, src = Path(sys.argv[1]), Path(sys.argv[2])
car = CArchiveReader(str(exe))
ok = True; checked = 0


def strip(co):
    """Bytecode + constantes récursives, sans le nom de fichier ni les numéros de ligne (chemins de compilation)."""
    consts = tuple(strip(c) if hasattr(c, 'co_code') else c for c in co.co_consts)
    return (co.co_name, co.co_code, consts, co.co_names, co.co_varnames, co.co_freevars, co.co_cellvars)


def compare(label, embedded, path):
    global ok, checked
    mine = compile(path.read_text(encoding='utf-8-sig'), str(path), 'exec')
    same = strip(embedded) == strip(mine)
    checked += 1; ok &= same
    print(('identique ' if same else 'DIFFÉRENT ') + label)


# 1. script principal
for name, entry in car.toc.items():
    if entry[4] == 's' and name == 'RegTweaker':
        compare('RegTweaker.py (script principal)', marshal.loads(car.extract(name)), src / 'RegTweaker.py')

# 2. paquet rtcore dans l'archive PYZ
pyz_name = next(n for n, e in car.toc.items() if e[4] == 'z')
tmp = Path(sys.argv[3]) if len(sys.argv) > 3 else exe.with_suffix('.pyz.tmp')
tmp.write_bytes(car.extract(pyz_name))
pyz = ZlibArchiveReader(str(tmp))
for mod in sorted(m for m in pyz.toc if m == 'rtcore' or m.startswith('rtcore.')):
    rel = Path(*mod.split('.'))
    path = src / rel / '__init__.py' if (src / rel).is_dir() else src / rel.with_suffix('.py')
    compare(f'{path.relative_to(src).as_posix()} (module {mod})', pyz.extract(mod), path)
tmp.unlink()

# 3. interface HTML/CSS/JS embarquée
for name in sorted(n for n in car.toc if n.replace('\\', '/').startswith('ui/')):
    rel = name.replace('\\', '/')
    same = car.extract(name) == (src / rel).read_bytes()
    checked += 1; ok &= same
    print(('identique ' if same else 'DIFFÉRENT ') + rel + ' (octet par octet)')

print(f'\n{checked} éléments comparés :', 'TOUS IDENTIQUES' if ok else 'ÉCART TROUVÉ')
sys.exit(0 if ok else 1)
