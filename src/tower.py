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
        self._last_dbg = 0.0
        # politique « clic = flip » (voir play_step)
        self.target_x = None
        self.last_cx = None
        self.last_cy = None
        self.vx = 0.0
        self._last_flip = 0.0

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

    # --------------------------------------------------------------- jeu
    def detect_platforms(self, img):
        """Plateformes = dalles claires desaturees (V>110, S<70), forme large/plate.
        Retourne [(centre_x, centre_y, largeur), ...]."""
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        gray = cv2.inRange(hsv, (0, 0, 110), (180, 70, 255))     # dalles grises
        tan = cv2.inRange(hsv, (10, 60, 90), (35, 200, 230))     # dalles bois (tan)
        m = cv2.bitwise_or(gray, tan)
        m[:160, :] = 0          # HUD du haut
        m[900:, :] = 0          # sol / HUD du bas
        n, _lab, st, cent = cv2.connectedComponentsWithStats(m, 8)
        out = []
        for i in range(1, n):
            x, y, w, h, area = st[i]
            if 35 <= w <= 170 and 10 <= h <= 34 and area > 0.5 * w * h:
                out.append((float(cent[i][0]), float(y + h // 2), float(w)))
        return out

    def detect_char(self, img):
        """Personnage = blob rouge/orange DANS le champ de jeu (hors HUD/UI).
        Retourne (x, y, aire) ou None. On privilegie le blob le plus proche de la
        derniere position connue (continuite temporelle) pour ne pas verrouiller
        un objet rouge statique (banniere, portrait, decor)."""
        h, w = img.shape[:2]
        y0, y1 = 170, 880
        x0 = 20
        sub = img[y0:y1, x0:w - 20]
        b = sub[:, :, 0].astype(np.int16)
        g = sub[:, :, 1].astype(np.int16)
        r = sub[:, :, 2].astype(np.int16)
        m = (((r > 110) & (r - g > 45) & (r - b > 45)).astype(np.uint8)) * 255
        n, _l, st, cent = cv2.connectedComponentsWithStats(m, 8)
        cands = []
        for i in range(1, n):
            x, y, ww, hh, area = st[i]
            if 150 <= area <= 4000 and 15 <= ww <= 90 and 20 <= hh <= 110:
                cands.append((x0 + cent[i][0], y0 + cent[i][1], int(area)))
        if not cands:
            return None
        if self.last_cx is not None and self.last_cy is not None:
            near = [c for c in cands
                    if abs(c[0] - self.last_cx) < 140 and abs(c[1] - self.last_cy) < 220]
            if near:
                near.sort(key=lambda c: abs(c[0] - self.last_cx) + abs(c[1] - self.last_cy))
                return (round(near[0][0]), round(near[0][1]), near[0][2])
        cands.sort(key=lambda c: -c[2])
        return (round(cands[0][0]), round(cands[0][1]), cands[0][2])

    def play_step(self, img):
        """Un pas de jeu : politique « clic = inversion de direction ».

        Calibration (2026-12-16, info utilisateur) : le personnage se deplace
        horizontalement dans un sens ; CHAQUE clic inverse sa direction. Le bot
        suit le personnage (blob rouge), choisit la plateforme la plus proche
        au-dessus de lui et clic quand il s'eloigne d'elle (ou vers un mur).
        """
        if self.no_input:
            plats = self.detect_platforms(img)
            if time.time() - self._last_diff_log > 2.0:
                self._last_diff_log = time.time()
                self.log(f"  [no-input] plateformes detectees={len(plats)}")
            return
        char = self.detect_char(img)
        fresh = char is not None
        if char:
            if self.last_cx is not None and abs(char[0] - self.last_cx) <= 150:
                self.vx = 0.6 * self.vx + 0.4 * (char[0] - self.last_cx)  # sinon = saut de detection
            self.last_cx, self.last_cy = char[0], char[1]
        x, y = self.last_cx, self.last_cy
        cy = y if y is not None else 540
        plats = self.detect_platforms(img)
        if x is not None:
            cands = [(abs(cx - x), cx) for cx, py, w in plats if cy - 300 <= py <= cy - 20]
            if cands:
                cands.sort()
                self.target_x = min(max(cands[0][1], 40), img.shape[1] - 40)
        # on ne flippe QUE sur une detection fraiche (pas de donnee perimee)
        if fresh and x is not None and self.target_x is not None:
            dx_t = self.target_x - x
            away = (dx_t < 0 and self.vx > 2.0) or (dx_t > 0 and self.vx < -2.0)
            wall = (x < 45 and self.vx < 0) or (x > img.shape[1] - 45 and self.vx > 0)
            if ((away and abs(dx_t) > 40) or wall) and time.time() - self._last_flip > 0.6:
                self._last_flip = time.time()
                self.io.click(img.shape[1] // 2, 700)
                self.log(f"  flip @x={x:.0f} vx={self.vx:+.1f} cible={self.target_x:.0f}")
        if time.time() - self._last_dbg > 0.8:
            self._last_dbg = time.time()
            tgt = "-" if self.target_x is None else f"{self.target_x:.0f}"
            per = "-" if x is None else f"({x:.0f},{cy})"
            self.log(f"  dbg plats={len(plats)} cible={tgt} perso={per} vx={self.vx:+.1f}")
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
                time.sleep(0.12)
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