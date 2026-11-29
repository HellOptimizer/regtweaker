# -*- coding: utf-8 -*-
"""Génère le logo RegTweaker (SVG vectoriel -> PNG/ICO) avec Chromium (Playwright).

Concept : un bouclier (protection : chaque valeur est sauvegardée) qui contient trois curseurs de
réglage (les « tweaks »). Sans texte, pour rester lisible jusqu'en 16 px.
Sorties : assets/logo/*.svg, assets/regtweaker_logo.png (512), assets/regtweaker_logo_1024.png,
assets/regtweaker.ico (16 → 256 px, variante simplifiée pour les petites tailles).
"""
import io
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
LOGO_DIR = ASSETS / "logo"

DEFS = """
<defs>
  <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="#232c42"/><stop offset=".55" stop-color="#121725"/><stop offset="1" stop-color="#07090f"/>
  </linearGradient>
  <radialGradient id="halo" cx=".5" cy=".42" r=".55">
    <stop offset="0" stop-color="#f3c96b" stop-opacity=".32"/><stop offset="1" stop-color="#f3c96b" stop-opacity="0"/>
  </radialGradient>
  <linearGradient id="gold" x1="0" y1="0" x2=".35" y2="1">
    <stop offset="0" stop-color="#fff0c2"/><stop offset=".38" stop-color="#f2c45f"/><stop offset="1" stop-color="#b9781f"/>
  </linearGradient>
  <linearGradient id="goldFill" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#f2c45f" stop-opacity=".16"/><stop offset="1" stop-color="#f2c45f" stop-opacity=".02"/>
  </linearGradient>
  <linearGradient id="gloss" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#ffffff" stop-opacity=".10"/><stop offset=".5" stop-color="#ffffff" stop-opacity="0"/>
  </linearGradient>
  <filter id="glow" x="-30%" y="-30%" width="160%" height="160%">
    <feGaussianBlur stdDeviation="18" result="b"/>
    <feColorMatrix in="b" type="matrix" values="0 0 0 0 .95  0 0 0 0 .72  0 0 0 0 .3  0 0 0 .55 0"/>
    <feMerge><feMergeNode/><feMergeNode in="SourceGraphic"/></feMerge>
  </filter>
  <filter id="knob" x="-50%" y="-50%" width="200%" height="200%">
    <feDropShadow dx="0" dy="6" stdDeviation="7" flood-color="#000" flood-opacity=".55"/>
  </filter>
</defs>"""

SHIELD = "M512 168 L806 268 V492 C806 690 684 812 512 874 C340 812 218 690 218 492 V268 Z"


def slider(y, x1, x2, pos, track, knob_r):
    kx = x1 + (x2 - x1) * pos
    return (
        f'<line x1="{x1}" y1="{y}" x2="{x2}" y2="{y}" stroke="#e9e4da" stroke-opacity=".22" '
        f'stroke-width="{track}" stroke-linecap="round"/>'
        f'<line x1="{x1}" y1="{y}" x2="{kx:.0f}" y2="{y}" stroke="url(#gold)" stroke-width="{track}" stroke-linecap="round"/>'
        f'<g filter="url(#knob)"><circle cx="{kx:.0f}" cy="{y}" r="{knob_r}" fill="url(#gold)"/>'
        f'<circle cx="{kx:.0f}" cy="{y}" r="{knob_r * 0.36:.0f}" fill="#141a28"/></g>'
    )


def logo_svg(small=False) -> str:
    if small:  # 16–32 px : traits plus épais, deux curseurs seulement
        sliders = slider(438, 352, 672, 0.72, 54, 64) + slider(628, 372, 652, 0.32, 54, 64)
        stroke = 64
    else:
        sliders = (
            slider(408, 340, 684, 0.70, 30, 46)
            + slider(532, 350, 674, 0.30, 30, 46)
            + slider(656, 382, 642, 0.58, 30, 46)
        )
        stroke = 40
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="1024" height="1024">
{DEFS}
<rect x="40" y="40" width="944" height="944" rx="232" fill="url(#bg)"/>
<rect x="40" y="40" width="944" height="944" rx="232" fill="url(#halo)"/>
<rect x="40" y="40" width="944" height="944" rx="232" fill="url(#gloss)"/>
<rect x="41.5" y="41.5" width="941" height="941" rx="230.5" fill="none" stroke="#ffffff" stroke-opacity=".09" stroke-width="3"/>
<g filter="url(#glow)">
  <path d="{SHIELD}" fill="url(#goldFill)" stroke="url(#gold)" stroke-width="{stroke}" stroke-linejoin="round"/>
</g>
{sliders}
</svg>"""


def render(page, svg: str, size: int) -> Image.Image:
    page.set_viewport_size({"width": size, "height": size})
    page.set_content(
        f'<html><body style="margin:0;background:transparent">'
        f'{svg.replace("width=\"1024\" height=\"1024\"", f"width=\"{size}\" height=\"{size}\"")}</body></html>'
    )
    return Image.open(
        io.BytesIO(page.screenshot(omit_background=True, clip={"x": 0, "y": 0, "width": size, "height": size}))
    ).convert("RGBA")


def main():
    LOGO_DIR.mkdir(parents=True, exist_ok=True)
    full, small = logo_svg(), logo_svg(small=True)
    (LOGO_DIR / "regtweaker-logo.svg").write_text(full, encoding="utf-8")
    (LOGO_DIR / "regtweaker-logo-small.svg").write_text(small, encoding="utf-8")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        big = render(page, full, 1024)
        tiny = {s: render(page, small, s * 4).resize((s, s), Image.LANCZOS) for s in (16, 20, 24, 32)}
        browser.close()
    big.save(ASSETS / "regtweaker_logo_1024.png")
    big.resize((512, 512), Image.LANCZOS).save(ASSETS / "regtweaker_logo.png")
    sizes = [16, 20, 24, 32, 40, 48, 64, 96, 128, 256]
    frames = [tiny[s] if s in tiny else big.resize((s, s), Image.LANCZOS) for s in sizes]
    frames[-1].save(ASSETS / "regtweaker.ico", sizes=[(s, s) for s in sizes], append_images=frames[:-1])
    # Planche de contrôle (fond clair + fond sombre, toutes tailles)
    sheet = Image.new("RGBA", (1100, 420), (236, 233, 226, 255))
    dark = Image.new("RGBA", (1100, 210), (13, 16, 22, 255))
    sheet.paste(dark, (0, 210))
    x = 20
    for s in (256, 128, 64, 48, 32, 24, 16):
        icon = frames[sizes.index(s)]
        for row in (0, 210):
            sheet.alpha_composite(icon, (x, row + (210 - s) // 2))
        x += s + 30
    sheet.save(ASSETS / "logo" / "planche.png")
    print("Logo généré :", ASSETS / "regtweaker_logo.png")


if __name__ == "__main__":
    main()
