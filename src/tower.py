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
from tog_state import capture, ocr_blocks  # noqa: E402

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
        self.last_score = None  # derniere hauteur lue aux resultats (pour la GUI)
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
        self._stuck = 0   # frames d'affilée sans déplacement horizontal (perso vu mais figé)
        self._lost = 0    # frames d'affilée sans détection du perso
        self._score_done = False  # OCR des resultats fait pour la partie en cours ?
        # hystérésis anti-zigzag : la cible est tenue 0.6 s (pas de zigzag) ;
        # le bord n'a PLUS d'hystérésis (zone morte = mort), juste un cooldown.
        self._target_hold = 0.0   # tant qu'on tient la cible, on ne la change pas
        self._trace_until = 0.0   # log FIN chaque frame jusque la (post-flip / danger)
        self._agent_err_log = 0.0 # throttling du log « agent injoignable »
        self._perdu_done = False  # deja flippe a l'aveugle pendant cette perte ?
        # calibration : sauvegarde throttlee de frames de jeu (si TOG_TOWER_FRAMES)
        self._fc = 0
        self._last_fs = 0.0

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
             "last_score": self.last_score, "ts": time.time(), "rev": self.rev + 1}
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

    def _click_agent(self, x, y):
        """Clic via l'agent eleve en tolerantant ses pannes : ne crashe JAMAIS le bot.
        Si l'agent est injoignable (processus tue/mort), on loggue (throttled) et on
        continue — le bot reprend automatiquement des que l'agent est relance."""
        try:
            self.io.click(x, y)
            return True
        except Exception as e:  # noqa: BLE001
            now = time.time()
            if now - self._agent_err_log > 3.0:
                self._agent_err_log = now
                self.log(f"  agent eleve injoignable ({type(e).__name__}) — clic ignore ; "
                         f"relancer: python tools/admin_agent.py (UAC)")
            return False

    def click(self, x, y, why=""):
        if self.no_input:
            self.log(f"  [no-input] clic evite @({x},{y}) {why}")
            return
        now = time.time()
        if now - self._last_click < CLICK_COOLDOWN:
            return
        self._last_click = now
        if self._click_agent(x, y):
            self.log(f"  clic @({x},{y}) {why}")

    def reset_play(self):
        """Remet le suivi du personnage a zero au DEBUT d'un nouveau run.
        Sinon la reference de la position precedente (= run mort) provoque de
        faux « perdu » et de faux sauts de détection aux limites de run."""
        self.last_cx = None
        self.last_cy = None
        self.vx = 0.0
        self._lost = 0
        self._stuck = 0
        self._perdu_done = False
        self.target_x = None
        self._target_hold = 0.0
        self._trace_until = 0.0

    def _read_score(self, img):
        """OCR de l'ecran de resultats : lit « Hauteur finale » (score de la partie).
        Layout confirme (2026-12-16) : le label 'Hauteur finale' a le NOMBRE juste
        en dessous (~40 px), plus bas 'Hauteur max' (record ALL TIME). On cible
        specialement le bloc 'finale' pour ne PAS lire le record comme le score
        (bug observe : lecture de 'Hauteur max'=1233 sur un ecran partiel). Le max
        est loggue separe pour controle. Appelee une seule fois par partie."""
        try:
            blocks = ocr_blocks(img)
        except Exception as e:  # noqa: BLE001
            self.log(f"  score OCR erreur: {e}")
            return None

        def num_below(lab):
            """Le nombre juste sous le label (<=90 px en dessous, meme colonne)."""
            if lab is None:
                return None
            cands = [b for b in blocks
                     if b["t"].strip().isdigit()
                     and lab["cy"] < b["cy"] <= lab["cy"] + 90
                     and abs(b["cx"] - lab["cx"]) < 140]
            if not cands:
                return None
            cands.sort(key=lambda b: b["cy"])
            return cands[0]["t"].strip()

        lab_fin = next((b for b in blocks if "finale" in b["t"].lower()), None)
        lab_max = next((b for b in blocks if "max" in b["t"].lower()), None)
        score = num_below(lab_fin)          # on ne fait CONFIER que 'finale'
        maxv = num_below(lab_max)
        self.log(f"  RESULTAT finale={score or '?'} max={maxv or '?'} blocs={len(blocks)}")
        return score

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
        un objet rouge statique (banniere, portrait, decor).
        Fallback : si le seuil strict ne voit rien (personnage mal eclaire /
        partiellement occlu), une 2e passe plus permissive ancree sur la derniere
        position evite le figement de la detection en live."""
        h, w = img.shape[:2]
        y0, y1 = 165, 885
        x0 = 15
        sub = img[y0:y1, x0:w - 15]
        b = sub[:, :, 0].astype(np.int16)
        g = sub[:, :, 1].astype(np.int16)
        r = sub[:, :, 2].astype(np.int16)

        def blobs(rmin, rg, rb, amin, amax, wmin, wmax, hmin, hmax):
            m = (((r > rmin) & (r - g > rg) & (r - b > rb)).astype(np.uint8)) * 255
            n, _l, st, cent = cv2.connectedComponentsWithStats(m, 8)
            out = []
            for i in range(1, n):
                x, y, ww, hh, area = st[i]
                if amin <= area <= amax and wmin <= ww <= wmax and hmin <= hh <= hmax:
                    out.append((x0 + cent[i][0], y0 + cent[i][1], int(area)))
            return out

        cands = blobs(110, 45, 45, 150, 4000, 15, 90, 20, 110)
        if not cands and self.last_cx is not None:
            # 2e passe permissive : rattrape le perso mal eclaire ou occlu
            cands = blobs(85, 28, 28, 120, 5000, 12, 100, 16, 120)

        if not cands:
            return None
        if self.last_cx is None or self.last_cy is None:
            # 1ere detection (nouveau run) : on prend le plus gros blob.
            cands.sort(key=lambda c: -c[2])
            return (round(cands[0][0]), round(cands[0][1]), cands[0][2])
        near = [c for c in cands
                if abs(c[0] - self.last_cx) < 140 and abs(c[1] - self.last_cy) < 220]
        if near:
            near.sort(key=lambda c: abs(c[0] - self.last_cx) + abs(c[1] - self.last_cy))
            return (round(near[0][0]), round(near[0][1]), near[0][2])
        # Rien de proche : re-acquisition ONLY dans une fenetre elargie, sinon « perdu ».
        # Evite de verrouiller un decor rouge lointain -> faux sauts de position ->
        # faux flips « bord » (cause racine des morts observees : vx erratiques +-40).
        wide = [c for c in cands
                if abs(c[0] - self.last_cx) < 260 and abs(c[1] - self.last_cy) < 320]
        if wide:
            wide.sort(key=lambda c: abs(c[0] - self.last_cx) + abs(c[1] - self.last_cy))
            return (round(wide[0][0]), round(wide[0][1]), wide[0][2])
        return None

    def play_step(self, img):
        """Un pas de jeu — politique informée par le RE (IL2CPP/Ghidra).

        Mecanique confirmée : le perso SAUTE TOUT SEUL (auto-jump) et glisse
        horizontalement à vitesse constante ; CHAQUE clic inverse sa direction
        (ChangeJumpDir : v *= -1). Le bot ne choisit donc que le MOMENT d'inverser
        pour viser la plateforme au-dessus, sans osciller et en se décollant des
        murs (anti-coincure — cause n°1 des morts observées en live).
        """
        if self.no_input:
            plats = self.detect_platforms(img)
            if time.time() - self._last_diff_log > 2.0:
                self._last_diff_log = time.time()
                self.log(f"  [no-input] plateformes detectees={len(plats)}")
            return

        W = img.shape[1]
        now = time.time()

        # calibration : sauvegarde throttlee (~1 frame / 2 s, max 60) des frames de
        # JEU, si TOG_TOWER_FRAMES est active. Sert a identifier boosts/piques hors-ligne.
        if os.environ.get("TOG_TOWER_FRAMES") and now - self._last_fs > 2.0 and self._fc < 60:
            self._last_fs = now
            self._fc += 1
            try:
                d = ROOT / "refs" / "tower_calib"
                d.mkdir(parents=True, exist_ok=True)
                cv2.imencode(".png", img)[1].tofile(str(d / f"play_{self._fc:03d}.png"))
            except Exception:
                pass

        char = self.detect_char(img)
        fresh = char is not None

        # --- suivi du personnage : position, vitesse horizontale, stagnation ---
        if fresh:
            self._lost = 0
            self._perdu_done = False   # re-detecte : on peut re-flipper a l'aveugle plus tard
            x, y = char[0], char[1]
            if self.last_cx is not None and abs(x - self.last_cx) <= 150:
                dx = x - self.last_cx
                self.vx = 0.6 * self.vx + 0.4 * dx
                # horizontal figé => coincé (mur/obstacle) : on compte les frames
                self._stuck = self._stuck + 1 if abs(dx) < 2 else 0
            else:
                self._stuck = 0  # saut de détection : ne pas compter d'anciennes frames
            self.last_cx, self.last_cy = x, y
        else:
            self._lost += 1
            self.vx *= 0.5  # decay : sans détection, on ne fait pas confiance à vx
            if self._lost > 30:
                # Perte prolongée (~5 s) : on réinitialise la référence pour
                # re-acquérir de zéro (nouveau run, ou perso parti hors champ).
                self.last_cx = None
                self.last_cy = None

        x, y = self.last_cx, self.last_cy
        cy = y if y is not None else 540
        EDGE = 110  # marge de securite vs les bords (morts cote = cause n°1 : 7/11)

        plats = self.detect_platforms(img)

        # --- le perso est-il au-dessus d'une plateforme (sa colonne) ? ---
        # une plateforme couvre sa colonne si son centre est a +/- (largeur/2 + tol)
        # et qu'elle se trouve dans la bande ou il peut atterrir (autour de lui).
        col_ok = False
        near_plat = None          # centre de la plateforme la plus proche en x
        best_d = 1e9
        if x is not None:
            for cx, py, w in plats:
                if cy - 120 <= py <= cy + 340:          # bande ou il pourrait atterrir
                    d = abs(cx - x)
                    if d < best_d:
                        best_d, near_plat = d, cx
                    if d <= w / 2 + 26:
                        col_ok = True

        # --- cible : plateforme AU-DESSUS atteignable, la plus proche en hauteur ---
        # HISTERESIS : on ne re-evalue la cible que toutes les 0.6 s. Sans ça, la
        # cible saute d'une plateforme a l'autre a chaque frame (225->116->220...)
        # et le perso flippe en zigzag -> il finit dans le vide (bug observe en live).
        if x is not None and now >= self._target_hold:
            cands = []
            for cx, py, w in plats:
                dy = cy - py                            # >0 = au-dessus du perso
                if 10 <= dy <= 230 and abs(cx - x) <= 200:
                    # Biais CENTRE : on privilegie les plateformes proches du milieu
                    # (le centre est sur ; les bords = vide/mort). Demande utilisateur.
                    center_pen = 0.45 * abs(cx - W / 2)   # recentrage fort (morts dans les
                    # coins bas-gauche/droit observees : le perso y derape puis tombe)
                    cands.append((dy + 0.6 * abs(cx - x) + center_pen, cx))
            if cands:
                cands.sort()
                self.target_x = min(max(cands[0][1], EDGE), W - EDGE)
                self._target_hold = now + 0.6

        # --- décision de flip (priorite : bords > bloque > trou > eloigne) ---
        want = False
        why = ""
        cd = 0.35
        if fresh and x is not None:
            vx_p = max(-28.0, min(28.0, self.vx))       # clamp : filtre les glitches de
            # detection (vx erratiques +-40-50 = blob decor verrouille, PAS une vitesse
            # reelle — prouve par sauts de position impossibles). Evite les faux flips
            # « bord » déclenchés depuis le centre par proj = x + vx*gros.
            proj = x + vx_p * 1.2                       # prediction moderee (~1 frame devant)
            # 1) BORDS (cause n°1 des morts : 7/11) : flipper si le perso VA vers le
            #    bord ou VA l'atteindre (prediction). PLUS de desarmement : l'hystere
            #    creait une zone morte (90-150) ou le perso mourait desarme. Toujours
            #    arme ; le cooldown (0.25 s) evite le machine-gun.
            left_bad = self.vx < 0 and (x < EDGE or proj < EDGE)
            right_bad = self.vx > 0 and (x > W - EDGE or proj > W - EDGE)
            edge = left_bad or right_bad
            stuck = self._stuck >= 6                    # vu mais horizontal fige
            # 2) TROU : aucune plateforme dans sa colonne -> il va tomber ;
            #    on repart vers la plateforme la plus proche s'il s'en eloigne.
            dx_np = (near_plat - x) if near_plat is not None else 0.0
            trou = ((not col_ok) and near_plat is not None
                    and ((dx_np < 0 and self.vx > 2.0) or (dx_np > 0 and self.vx < -2.0)))
            # 3) s'eloigne de la cible — STRICTE (vx plus fort + zone morte plus
            #    grande) pour ne plus flipper a la moindre oscillation du rebond.
            dx_t = (self.target_x - x) if self.target_x is not None else 0.0
            away = (dx_t < 0 and self.vx > 4.0) or (dx_t > 0 and self.vx < -4.0)

            if edge:
                want, why, cd = True, "bord", 0.40
            elif stuck:
                want, why, cd = True, "coince", 0.20
            elif trou and abs(dx_np) > 20:
                want, why, cd = True, "trou", 0.20
            elif away and abs(dx_t) > 55:
                want, why, cd = True, "eloigne", 0.40
        elif ((not fresh) and self.target_x is not None and not self._perdu_done
                and 5 <= self._lost <= 9):
            # perso perdu (occlusion) : UN SEUL flip a l'aveugle, tot et court,
            # puis on attend de le revoir — les clics a l'aveugle le renvoyaient
            # dans le vide. (Demande utilisateur : reduire 'perdu'.)
            want, why, cd = True, "perdu", 0.40

        if want and now - self._last_flip > cd:
            self._last_flip = now
            self._stuck = 0
            if why == "perdu":
                self._perdu_done = True    # un seul flip a l'aveugle par episode de perte
            if self._click_agent(W // 2, 700):
                self._trace_until = now + 1.0   # trace fine : voir si le flip inverse vx
                tgt = "-" if self.target_x is None else f"{self.target_x:.0f}"
                px = -1 if x is None else x
                self.log(f"  flip @x={px:.0f} vx={self.vx:+.1f} cible={tgt} ({why})")

        # Log : CHAQUE frame pendant un post-flip (1 s) / danger de chute (bas de
        # l'ecran) / perte du perso / vx anomale -> trace fine pour diagnostiquer
        # les morts (le flip inverse-t-il vraiment vx ? le perso tombe-t-il ?).
        # Sinon 1 log / 0.8 s.
        fine = (now < self._trace_until or cy > 700 or not fresh or abs(self.vx) > 25)
        if fine or now - self._last_dbg > 0.8:
            self._last_dbg = now
            tgt = "-" if self.target_x is None else f"{self.target_x:.0f}"
            npl = "-" if near_plat is None else f"{near_plat:.0f}"
            per = "-" if x is None else f"({x:.0f},{cy})"
            self.log(f"  dbg plats={len(plats)} cible={tgt} perso={per} vx={self.vx:+.1f} "
                     f"col={'OK' if col_ok else 'TROU'} plus_proche={npl} "
                     f"stuck={self._stuck} lost={self._lost}"
                     + (" tr=1" if fine else ""))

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
                    self.reset_play()
                time.sleep(1.2)
            elif phase == "results":
                self.note = "Ecran Resultats : redemarrage"
                if not self._score_done:
                    # les chiffres arrivent avec l'animation d'entree : petit delai
                    time.sleep(1.0)
                    img2 = capture()
                    sc = self._read_score(img2 if img2 is not None else img)
                    if sc is not None:
                        self.last_score = int(sc)
                    self._score_done = True
                    self.save_state()
                if "tower_restart" in self.tpl:
                    sc, rx, ry = self.match(img, "tower_restart")
                    if sc >= THR:
                        self.runs += 1
                        self.click(rx, ry, f"resultats -> redemarrer (run {self.runs})")
                        self.reset_play()
                        time.sleep(1.5)
                        continue
                if pos:
                    self.runs += 1
                    self.click(pos[0], pos[1] + 120, "resultats -> clic sous le titre")
                    self.reset_play()
                time.sleep(1.2)
            elif phase == "playing":
                self.note = "En jeu"
                self._score_done = False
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