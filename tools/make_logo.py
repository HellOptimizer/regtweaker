# -*- coding: utf-8 -*-
"""Génère le logo RegTweaker (SVG vectoriel -> PNG/ICO) avec Chromium (Playwright).

Concept « l'arborescence » : la tige d'une clé du registre, trois branches, et celle du milieu se termine par un
interrupteur en position « activé ». C'est ce que fait le logiciel : une valeur du registre, un réglage qu'on bascule.
Aplats seulement (ni dégradé ni halo), une seule couleur d'accent, le violet RegTweaker, sur un graphite violacé.
Variante simplifiée sous 48 px (deux branches, traits plus épais) pour rester lisible jusqu'en 16 px.
Sorties : assets/logo/*.svg, assets/regtweaker_logo.png (512), assets/regtweaker_logo_1024.png,
assets/regtweaker.ico (16 à 256 px), ui/logo.png.
"""
import io
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
LOGO_DIR = ASSETS / "logo"

TILE, EDGE = "#17141f", "#2e2843"  # graphite violacé, filet
VIOLET, LILAS, NODE, KNOB = "#8b7bff", "#c9bfff", "#2c2647", "#f5f2ff"


def logo(simple=False) -> str:
    w = 64 if simple else 46  # épaisseur des traits
    parts = [f'<rect x="56" y="56" width="912" height="912" rx="196" fill="{TILE}" stroke="{EDGE}" stroke-width="8"/>']
    if simple:
        parts.append(f'<path d="M300 250V700a40 40 0 0 0 40 40H520" fill="none" stroke="{LILAS}" stroke-width="{w}" '
                     'stroke-linecap="round" stroke-linejoin="round"/>')
        parts.append(f'<path d="M300 470H470" stroke="{LILAS}" stroke-width="{w}" stroke-linecap="round"/>')
        parts.append(f'<rect x="450" y="380" width="380" height="180" rx="90" fill="{VIOLET}"/>')
        parts.append(f'<circle cx="740" cy="470" r="64" fill="{KNOB}"/>')
    else:
        stem = f'stroke="{LILAS}" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round" fill="none"'
        parts.append(f'<path d="M300 236V748" {stem}/>')
        parts.append(f'<path d="M300 330H500" {stem}/>')
        parts.append(f'<path d="M300 512H470" {stem}/>')
        parts.append(f'<path d="M300 748a0 0 0 0 0 0 0H500" {stem}/>')
        for y in (330, 748):  # clés filles : petits carrés à filet
            parts.append(f'<rect x="500" y="{y - 46}" width="92" height="92" rx="24" fill="{NODE}" stroke="{VIOLET}" stroke-width="20"/>')
        parts.append(f'<rect x="452" y="434" width="360" height="156" rx="78" fill="{VIOLET}"/>')
        parts.append(f'<circle cx="734" cy="512" r="56" fill="{KNOB}"/>')
    # le dessin penche à droite (l'interrupteur) : décalé pour être centré optiquement dans la tuile
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="1024" height="1024">'
            + parts[0] + '<g transform="translate(-40 0)">' + "".join(parts[1:]) + "</g></svg>")


def render(page, svg: str, size: int) -> Image.Image:
    page.set_viewport_size({"width": size, "height": size})
    page.set_content(f'<html><body style="margin:0;background:transparent">{svg.replace("width=\"1024\" height=\"1024\"", f"width=\"{size}\" height=\"{size}\"")}</body></html>')
    return Image.open(io.BytesIO(page.screenshot(omit_background=True, clip={"x": 0, "y": 0, "width": size, "height": size})))


def main():
    LOGO_DIR.mkdir(parents=True, exist_ok=True)
    full, small = logo(), logo(simple=True)
    (LOGO_DIR / "regtweaker-logo.svg").write_text(full, encoding="utf-8")
    (LOGO_DIR / "regtweaker-logo-small.svg").write_text(small, encoding="utf-8")
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page()
        big = render(page, full, 1024)
        big.save(ASSETS / "regtweaker_logo_1024.png")
        big.resize((512, 512), Image.LANCZOS).save(ASSETS / "regtweaker_logo.png")
        big.resize((256, 256), Image.LANCZOS).save(ROOT / "ui" / "logo.png")
        icons = [render(page, small if s < 48 else full, s) for s in (16, 24, 32, 48, 64, 128, 256)]
        icons[-1].save(ASSETS / "regtweaker.ico", sizes=[(i.width, i.height) for i in icons], append_images=icons[:-1])
        # planche de contrôle : toutes les tailles côte à côte, sur fond clair et sombre
        sheet = Image.new("RGBA", (1100, 330), "#f3f3f3")
        dark = Image.new("RGBA", (1100, 165), "#0b0a10")
        sheet.paste(dark, (0, 165))
        x = 20
        for s, im in zip((16, 24, 32, 48, 64, 128), icons):
            for y in (20, 185):
                sheet.alpha_composite(im, (x, y))
            x += s + 40
        sheet.alpha_composite(icons[-1].resize((128, 128), Image.LANCZOS), (x, 20))
        sheet.save(LOGO_DIR / "planche.png")
        b.close()
    print("logo écrit")


if __name__ == "__main__":
    main()
