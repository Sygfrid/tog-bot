#!/usr/bin/env python3
"""Carte fixe du jeu RETOURNÉE verticalement (lignes inversées) pour coller à l'écran du jeu.
Gauche/droite inchangés ; y écran augmente vers le BAS (comme sur l'écran) = lignes inversées par rapport à la carte de base.
Usage: python tools/draw_fixed_map_flip.py [D1|D2|D3] [start_x start_y]
"""
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
REF = ROOT / "refs"
GW, GH = 24, 54
jm = json.loads((REF / "sanctuary_textassets" / "fd74c42e74501d33253a68a3c81515fd__Sanctuary_Map_Client_01.bin").read_text(encoding="utf-8-sig"))
walk = {i: bool(jm[str(i)]["walkable"]) for i in range(1, GW * GH + 1)}
scenes = json.loads((REF / "sanctuary_scenes_real.json").read_text(encoding="utf-8"))
scene_names = list(scenes.keys())


def categories(scene):
    pos = {}
    for g, cells in scenes[scene].items():
        for cid, xz in cells.items():
            x, z = xz[0], xz[1]
            col = int(round(x + 11.5))
            row = int(round(z + 26.5))
            pos[(row, col)] = {"Walls_Impassable": "wall", "Floors_Walkable": "floor", "Ground_Triggers": "grass"}[g]
    return pos


def draw(scene, out, start=None, diff="D1"):
    pos = categories(scene)
    CELL = 20
    M = 44
    HEAD = 88
    W = M + GW * CELL + 14
    H = HEAD + GH * CELL + M
    img = Image.new("RGB", (W, H), (255, 255, 255))
    dr = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 14)
        fsmall = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 10)
        fhead = ImageFont.truetype(r"C:\Windows\Fonts\arialbd.ttf", 16)
    except Exception:
        font = fsmall = fhead = ImageFont.load_default()
    n_wall = n_floor = n_grass = 0
    for dy in range(GH):
        r = GH - 1 - dy  # ligne d'origine (carte de base) = inversée
        for c in range(GW):
            cat = pos.get((r, c))
            if cat is None:
                w = walk[r * GW + c + 1]
                fill = (205, 230, 205) if w else (90, 90, 90)
                if w:
                    n_floor += 1
                else:
                    n_wall += 1
            elif cat == "wall":
                fill = (25, 25, 50)
                n_wall += 1
            elif cat == "grass":
                fill = (80, 185, 80)
                n_grass += 1
            else:
                fill = (240, 230, 190)
                n_floor += 1
            px = M + c * CELL
            py = HEAD + dy * CELL
            dr.rectangle([px, py, px + CELL - 1, py + CELL - 1], fill=fill, outline=(215, 215, 215))
    if start is not None:
        sx, sy = start
        px = M + sx * CELL
        py = HEAD + sy * CELL
        dr.rectangle([px - 1, py - 1, px + CELL, py + CELL], outline=(255, 0, 0), width=2)
        dr.ellipse([px + 4, py + 4, px + CELL - 5, py + CELL - 5], fill=(255, 60, 60), outline=(0, 0, 0))
    dr.text((M, 6), f"Carte fixe du jeu — RETOURNÉE verticalement ({diff}) — {GW}x{GH}", fill=(0, 0, 0), font=fhead)
    dr.text((M, 30), f"x = colonne (droite), y = ligne écran (vers le bas)  | murs={n_wall}  sol={n_floor}  herbe={n_grass}  | rouge = départ supposé {start}", fill=(40, 40, 40), font=font)
    lx, ly = M, 56
    for col, lab in (((25, 25, 50), "mur"), ((240, 230, 190), "sol"), ((80, 185, 80), "herbe/déclencheur"), ((205, 230, 205), "sans tuile (marchable JSON)")):
        dr.rectangle([lx, ly, lx + 12, ly + 12], fill=col, outline=(0, 0, 0))
        dr.text((lx + 18, ly - 2), lab, fill=(0, 0, 0), font=fsmall)
        lx += 34 + int(dr.textlength(lab, font=fsmall))
    for c in range(GW):
        if c % 2 == 0 or c == GW - 1:
            px = M + c * CELL + CELL // 2
            dr.text((px - dr.textlength(str(c), font=fsmall) / 2, HEAD - 14), str(c), fill=(0, 0, 0), font=fsmall)
    for y in range(GH):
        if y % 2 == 0 or y == GH - 1:
            py = HEAD + y * CELL + CELL // 2
            dr.text((M - 6 - dr.textlength(str(y), font=fsmall), py - 6), str(y), fill=(0, 0, 0), font=fsmall)
    img.save(out)
    print("->", out, img.size, f"murs={n_wall} sol={n_floor} herbe={n_grass}")


if __name__ == "__main__":
    suffix = sys.argv[1] if len(sys.argv) > 1 else "D1"
    start = None
    if len(sys.argv) > 3:
        start = (int(sys.argv[2]), int(sys.argv[3]))
    names = [n for n in scene_names if n.endswith(suffix)] or scene_names
    out = ROOT / "refs" / f"carte_jeu_fixe_flip_{suffix}.png"
    draw(names[0], out, start, suffix)
