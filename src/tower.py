#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tower.py — bot du minijeu « Gravissez la Tour ! » (Tower of God: New World).

Principe : le personnage rebondit tout seul sur les plateformes (saut automatique) ;
le bot vise avec la SOURIS pour atterrir le plus haut possible et faire un maximum
de points. Ecrans : titre (« Lancer la partie ») -> jeu -> chute -> « Résultats »
(avec « Redémarrer ») -> le bot relance une partie en boucle.

Etat partage GUI : refs/tower_state.json ; journal : refs/tower.log ;
arret propre : refs/stop_tower.txt ; templates : refs/templates_tower/*.png
(crees/recadres pendant la calibration avec tools/tower_calib.py).

NOTE calibration : tant que refs/templates_tower/ est vide, le bot n'envoie AUCUNE
entree et se contente de logguer. La politique souris (play_step) est validee en
live via tools/tower_calib.py avant d'etre activee.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(ROOT / "tools"))

import togbase as tb  # noqa: E402  (reutilise capture/focus/click/templates de base)
from tog_state import capture  # noqa: E402

REF = ROOT / "refs"
TPL_DIR = REF / "templates_tower"
STATE_FILE = REF / "tower_state.json"
STOP_FILE = REF / "stop_tower.txt"
LOG_FILE = REF / "tower.log"

THR = 0.75
SCALES = (0.9, 1.0, 1.1)
CLICK_COOLDOWN = 2.5     # sec entre deux clics auto (evite le spam pendant les transitions)


class TowerBot:
    def __init__(self, no_input: bool = False):
        self.io = tb.Bot(argparse.Namespace(resume=False))   # click / key / focus
        self.no_input = no_input
        self.tpl = self._load_templates()
        self.phase = "unknown"
        self.runs = 0
        self.note = ""
        self.rev = 0
        self._last_click = 0.0
        self._prev = None
        self._last_diff_log = 0.0

    # ---------------------------------------------------------------- base
    def log(self, msg: str):
        line = f"{time.strftime('%H:%M:%S')} [tower] {msg}"
        try:
            print(line, flush=True)
        except Exception:
            pass
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

    def _load_templates(self):
        out = {}
        if TPL_DIR.exists():
            for p in sorted(TPL_DIR.glob("*.png")):
                img = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
                if img is not None:
                    out[p.stem] = img
        return out

    def save_state(self, **kw):
        d = {"phase": self.phase, "runs": self.runs, "note": self.note,
             "ts": time.time(), "rev": self.rev + 1}
        d.update(kw)
        try:
            tmp = STATE_FILE.with_name(STATE_FILE.name + ".tmp")
            tmp.write_text(json.dumps(d), encoding="utf-8")
            os.replace(tmp, STATE_FILE)
        except Exception:
            pass
        self.rev += 1

    def stopped(self) -> bool:
        return STOP_FILE.exists()

    def match(self, img, name: str):
        """Retourne (score, x, y) du meilleur match du template name (echelles multiples)."""
        tpl = self.tpl.get(name)
        if tpl is None:
            return (-1.0, 0, 0)
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        gh, gw = g.shape
        best = (-1.0, 0, 0)
        for s in SCALES:
            tw, th = int(tpl.shape[1] * s), int(tpl.shape[0] * s)
            if tw < 8 or th < 8 or tw > gw or th > gh:
                continue
            t = cv2.resize(tpl, (tw, th))
            res = cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED)
            _, mx, _, ml = cv2.minMaxLoc(res)
            if mx > best[0]:
                best = (float(mx), ml[0] + tw // 2, ml[1] + th // 2)
        return best

    def click(self, x, y, why=""):
        if self.no_input:
            self.log(f"  [no-input] clic evite @({x},{y}) {why}")
            return
        now = time.time()
        if now - self._last_click < CLICK_COOLDOWN:
            return
        self._last_click = now
        self.io.click(x, y)
        self.log(f"  clic @({x},{y}) {why}")

    # --------------------------------------------------------------- phases
    def detect(self, img):
        """Retourne (phase, (x,y) ou None). Phases : title / results / playing / unknown."""
        if "tower_result" in self.tpl:
            sc, cx, cy = self.match(img, "tower_result")
            if sc >= THR:
                return "results", (cx, cy)
        if "tower_launch" in self.tpl:
            sc, cx, cy = self.match(img, "tower_launch")
            if sc >= THR:
                return "title", (cx, cy)
        if "tower_restart" in self.tpl:
            sc, cx, cy = self.match(img, "tower_restart")
            if sc >= THR:
                return "results", (cx, cy)
        if self.tpl:
            return "playing", None
        return "unknown", None

    def play_step(self, img):
        """Un pas de jeu. Politique souris : A VALIDER par calibration.

        Pour l'instant (squelette safe) : aucune entree, on loggue seulement le
        diff entre frames pour observer le rythme du jeu.
        """
        if self._prev is not None:
            d = float(np.abs(img.astype(np.int16) - self._prev.astype(np.int16)).mean())
            now = time.time()
            if now - self._last_diff_log > 2.0:
                self._last_diff_log = now
                self.log(f"  jeu: diff frame moyenne={d:.1f}")
        self._prev = img.copy()

    # ----------------------------------------------------------------- loop
    def run(self):
        self.log(f"demarrage bot tower (templates={sorted(self.tpl) or 'AUCUN'}, "
                 f"no_input={self.no_input})")
        if not self.tpl:
            self.log("refs/templates_tower/ vide : lancer la calibration "
                     "(python tools/tower_calib.py shot title) puis recadrer les templates.")
        self.note = ""
        while not self.stopped():
            img = capture()
            if img is None:
                time.sleep(0.5)
                continue
            try:
                phase, pos = self.detect(img)
            except Exception as e:  # noqa: BLE001
                self.log(f"  detect erreur: {e}")
                phase, pos = "unknown", None
            self.phase = phase
            if phase == "title":
                self.note = "Ecran titre : attente/launch"
                if pos and time.time() - self._last_click > CLICK_COOLDOWN:
                    self.runs += 1
                    self.click(pos[0], pos[1], f"titre -> run {self.runs}")
                time.sleep(1.2)
            elif phase == "results":
                self.note = "Ecran Resultats : redemarrage"
                if "tower_restart" in self.tpl:
                    sc, rx, ry = self.match(img, "tower_restart")
                    if sc >= THR:
                        self.runs += 1
                        self.click(rx, ry, f"resultats -> redemarrer (run {self.runs})")
                        time.sleep(1.5)
                        continue
                if pos:
                    self.runs += 1
                    self.click(pos[0], pos[1] + 120, "resultats -> clic sous le titre")
                time.sleep(1.2)
            elif phase == "playing":
                self.note = "En jeu"
                self.play_step(img)
                time.sleep(0.25)
            else:
                self.note = "Ecran inconnu (templates manquants ?)"
                time.sleep(2.0)
            self.save_state()
        self.phase = "stopped"
        self.note = "Arrete par l'utilisateur"
        self.save_state()
        self.log("arret demande -> stop")


def main():
    ap = argparse.ArgumentParser(description="Bot minijeu Gravissez la Tour")
    ap.add_argument("--no-input", action="store_true",
                    help="n'envoie aucune entree (observation seule)")
    args = ap.parse_args()
    TowerBot(no_input=args.no_input).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())