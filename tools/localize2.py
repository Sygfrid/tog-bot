#!/usr/bin/env python3
"""Localisation live sur la carte fixe (retournee) par sondes clavier + lecture de la DISTANCE.
Sauvegarde le belief dans refs/loc_belief2.json. Usage: python tools/localize2.py [--continue]"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))
import togbase as tb
import sanctuary as t2
from tog_state import capture, parse_hud

GW, GH = 24, 54
NEI = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
KEY = {"up": "z", "down": "s", "left": "q", "right": "d"}
BF = tb.REF / "loc_belief2.json"


def main():
    bot = tb.Bot(argparse.Namespace(resume=False))
    b2 = t2.Bot2.__new__(t2.Bot2)
    b2.ocr = None
    b2.tpl = bot.tpl
    b2._tpl_cache = {}

    def rd(img):
        return b2.read_dist(img)

    img = capture()
    if bot.is_combat_screen(img) or bot.is_quit_dialog(img) or not bot.is_map(img):
        bot.log("localize2: ecran non-carte -> resolve_combat")
        bot.resolve_combat(img)
        img = capture()
    lastD = rd(img)
    bot.log(f"localize2: etat={parse_hud(img)['state']} D={lastD}")
    if "--continue" in sys.argv and BF.exists():
        belief = {tuple(c) for c in json.loads(BF.read_text(encoding="utf-8"))}
    else:
        belief = {(x, y) for y in range(GH) for x in range(GW) if t2.walk(x, y)}
    bot.log(f"belief: {len(belief)}")

    def save():
        BF.write_text(json.dumps([list(c) for c in sorted(belief)]), encoding="utf-8")

    save()
    steps = 0
    while len(belief) > 1 and steps < 40:
        # direction qui coupe le mieux
        best = None
        for d, (dx, dy) in NEI.items():
            mv = {c for c in belief if t2.walk(c[0] + dx, c[1] + dy)}
            bl = belief - mv
            sc = min(len(mv), len(bl))
            if best is None or sc > best[0]:
                best = (sc, d)
        d = best[1]
        dx, dy = NEI[d]
        moved = None
        for attempt in range(4):
            bot.key(KEY[d], 0.08)
            time.sleep(1.3)
            f = capture()
            if bot.is_combat_screen(f) or bot.is_quit_dialog(f) or not bot.is_map(f):
                bot.log(f"  sonde {d}: combat/ecran special -> resolve")
                bot.resolve_combat(f)
                f = capture()
                # suppose: perso reste sur place ; cible marchable
                belief = {c for c in belief if t2.walk(c[0] + dx, c[1] + dy)}
                moved = None
                break
            nd = rd(f)
            if nd is None:
                time.sleep(0.4)
                continue
            if nd != lastD:
                moved = True
                lastD = nd
                break
            # pas de changement -> nouvel essai (appui perdu) sauf si deja 3 essais
        if moved is None:
            pass  # combat: belief deja filtre
        elif moved:
            belief = {c for c in belief if t2.walk(c[0] + dx, c[1] + dy)}
            belief = {(c[0] + dx, c[1] + dy) for c in belief}
        else:
            belief = {c for c in belief if not t2.walk(c[0] + dx, c[1] + dy)}
        steps += 1
        save()
        bot.log(f"  sonde {d}: {'DEPLACE' if moved else ('combat' if moved is None else 'bloque')} D={lastD} -> {len(belief)} candidats: {sorted(belief)[:15]}")
    if len(belief) == 1:
        pos = next(iter(belief))
        bot.log(f"LOCALISE: position = {pos} (D={lastD})")
        print("POSITION", pos, "D", lastD)
    else:
        bot.log(f"FIN: {len(belief)} candidats")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
