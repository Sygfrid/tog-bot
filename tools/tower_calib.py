#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/tower_calib.py — aide a la calibration en live du bot « Gravissez la Tour ».

Sous-commandes (le jeu doit etre ouvert sur le minijeu) :
  shot NAME                      capture la fenetre du jeu -> refs/tower_calib/NAME.png
  phase                          affiche le score de chaque template de refs/templates_tower
  crop SRC X0 Y0 X1 Y1 OUT       recadre SRC.png (refs/tower_calib/) vers templates_tower/OUT.png
  mouse X [Y]                    deplace la souris client vers (X, Y par defaut 600)  [ENTREE REELLE]
  click NAME                     clique le centre du template NAME matche              [ENTREE REELLE]
  clickxy X Y                    clique aux coordonnees client (X, Y)                  [ENTREE REELLE]

Les commandes mouse/click/clickxy envoient de vraies entrees : reservees a la
calibration explicite (accord utilisateur).
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(ROOT / "tools"))

import togbase as tb  # noqa: E402
from tog_state import capture, client_origin  # noqa: E402

CALIB_DIR = ROOT / "refs" / "tower_calib"
TPL_DIR = ROOT / "refs" / "templates_tower"


def imread_u(p: Path):
    return cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["shot", "phase", "crop", "mouse", "click", "clickxy", "down", "up"])
    ap.add_argument("args", nargs="*")
    a = ap.parse_args()
    CALIB_DIR.mkdir(parents=True, exist_ok=True)
    TPL_DIR.mkdir(parents=True, exist_ok=True)

    if a.cmd == "shot":
        name = a.args[0] if a.args else time.strftime("%H%M%S")
        img = capture()
        if img is None:
            print("ECHEC capture (fenetre du jeu introuvable ?)")
            return 1
        p = CALIB_DIR / f"{name}.png"
        cv2.imencode(".png", img)[1].tofile(str(p))
        print(f"OK {p}  {img.shape[1]}x{img.shape[0]}")
        return 0

    if a.cmd == "phase":
        tpls = {p.stem: cv2.cvtColor(imread_u(p), cv2.COLOR_BGR2GRAY)
                for p in sorted(TPL_DIR.glob("*.png"))}
        img = capture()
        if img is None:
            print("ECHEC capture")
            return 1
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        if not tpls:
            print("aucun template dans refs/templates_tower/")
        for n, t in tpls.items():
            best = -1.0
            for s in (0.9, 1.0, 1.1):
                tw, th = int(t.shape[1] * s), int(t.shape[0] * s)
                if tw < 8 or th < 8 or tw > g.shape[1] or th > g.shape[0]:
                    continue
                res = cv2.matchTemplate(g, cv2.resize(t, (tw, th)), cv2.TM_CCOEFF_NORMED)
                best = max(best, float(cv2.minMaxLoc(res)[1]))
            print(f"{n:24s} {best:.3f}")
        return 0

    if a.cmd == "crop":
        src_name, x0, y0, x1, y1, out = a.args
        x0, y0, x1, y1 = int(x0), int(y0), int(x1), int(y1)
        p = CALIB_DIR / f"{src_name}.png"
        img = imread_u(p)
        if img is None:
            print(f"ECHEC lecture {p}")
            return 1
        crop = img[y0:y1, x0:x1]
        q = TPL_DIR / f"{out}.png"
        cv2.imencode(".png", crop)[1].tofile(str(q))
        print(f"OK {q}  {crop.shape[1]}x{crop.shape[0]}")
        return 0

    # --- entrees reelles (calibration)
    b = tb.Bot(argparse.Namespace(resume=False))
    if a.cmd == "mouse":
        x = int(a.args[0])
        y = int(a.args[1]) if len(a.args) > 1 else 600
        _, ox, oy, _, _ = client_origin()
        if tb.ADMIN:
            b._ensure_focus()
            import pyautogui
            pyautogui.moveTo(int(ox + x), int(oy + y), duration=0.15)
        else:
            from admin_client import send  # via l'agent eleve (meme principe que click)
            send({"cmd": "move", "x": int(ox + x), "y": int(oy + y), "duration": 0.15})
        print(f"OK souris client -> ({x},{y})")
        return 0

    if a.cmd == "click":
        name = a.args[0]
        p = TPL_DIR / f"{name}.png"
        t = cv2.cvtColor(imread_u(p), cv2.COLOR_BGR2GRAY)
        best = (-1.0, 0, 0)
        for _ in range(6):  # retry : la capture peut tomber sur le bureau securise UAC
            img = capture()
            if img is None:
                time.sleep(0.7)
                continue
            g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            best = (-1.0, 0, 0)
            for s in (0.9, 1.0, 1.1):
                tw, th = int(t.shape[1] * s), int(t.shape[0] * s)
                if tw < 8 or th < 8 or tw > g.shape[1] or th > g.shape[0]:
                    continue
                res = cv2.matchTemplate(g, cv2.resize(t, (tw, th)), cv2.TM_CCOEFF_NORMED)
                _, mx, _, ml = cv2.minMaxLoc(res)
                if mx > best[0]:
                    best = (float(mx), ml[0] + tw // 2, ml[1] + th // 2)
            if best[0] >= 0.70:
                break
            time.sleep(0.7)
        print(f"score {name} = {best[0]:.3f} @({best[1]},{best[2]})")
        if best[0] >= 0.70:
            b.click(best[1], best[2])
            print("OK clic envoye")
        else:
            print("score trop faible, pas de clic")
        return 0

    if a.cmd == "clickxy":
        x, y = int(a.args[0]), int(a.args[1])
        b.click(x, y)
        print(f"OK clic @({x},{y})")
        return 0

    if a.cmd in ("down", "up"):
        # mantient / relache le bouton souris (test politique « glisser »)
        x = int(a.args[0]) if a.args else -1
        y = int(a.args[1]) if len(a.args) > 1 else 600
        _, ox, oy, _, _ = client_origin()
        if tb.ADMIN:
            import pyautogui
            if x >= 0:
                pyautogui.moveTo(int(ox + x), int(oy + y), duration=0.1)
            if a.cmd == "down":
                pyautogui.mouseDown()
            else:
                pyautogui.mouseUp()
        else:
            from admin_client import send
            if x >= 0:
                send({"cmd": "move", "x": int(ox + x), "y": int(oy + y), "duration": 0.1})
            send({"cmd": "mousedown" if a.cmd == "down" else "mouseup"})
        print(f"OK {a.cmd} @({x},{y})")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())