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
COARSE_THR = 0.65   # passe 1 de detect() (demi-resolution) : bruit jeu <=0.53,
                    # vrais ecrans >=0.96 -> 0.65 = marge des deux cotes
SCALES = (0.9, 1.0, 1.1)
CLICK_COOLDOWN = 2.5     # sec entre deux clics auto (evite le spam pendant les transitions)


class TowerBot:
    def __init__(self, no_input: bool = False, max_minutes: float = 0.0):
        self.io = tb.Bot(argparse.Namespace(resume=False))   # click / key / focus
        self.no_input = no_input
        self.max_minutes = max_minutes   # 0 = pas de limite ; auto-stop interne
        self._t_run = None               # instant du demarrage (pour max_minutes)
        self._last_save = 0.0            # throttle ecritures etat (fps)
        self._trans_t0 = 0.0             # debut du fade noir en cours (0 = pas de fade)
        self._last_trans_log = 0.0       # log throttled transition noire
        self._last_head_log = 0.0        # log throttled suivi tete/corps nu (v3)
        self._last_target_log = 0.0      # log throttled « cible boost » (diag s53)
        self._boost_f = 0                # compteur frames pour le throttle boosts
        self._boost_cache = []           # resultat detect_boosts (1 frame sur 2)
        self.tpl = self._load_templates()
        self.phase = "unknown"
        self.runs = 0
        self.last_score = None  # derniere hauteur lue aux resultats (pour la GUI)
        self.note = ""
        self.rev = 0
        self._last_click = 0.0
        self._last_restart = 0.0  # cooldown clics « redemarrer » (fix figeage s27)
        self._fallback_n = 0      # clics aveugles « sous le titre » (bornes, fix s28b)
        self._last_diff_log = 0.0
        self._last_dbg = 0.0
        self._fps_n = 0          # frames de jeu depuis le dernier log fps
        self._fps_proc = 0.0     # temps cumule play_step (s)
        self._fps_log_t = 0.0    # instant du dernier log fps
        # politique « clic = flip » (voir play_step)
        self.target_x = None
        self.last_cx = None
        self.last_cy = None
        self.vx = 0.0
        self._last_flip = 0.0
        # anti-cancel bords (user 2026-12-17 : « trop de clics — 2 clics = change puis
        # rechange = meme direction ») : apres un flip bord, un 2e flip du MEMME cote
        # n'est permis que si le perso a reellement avance vers le centre (voir plus bas)
        self._flip_lock_side = None   # 'G' / 'D' / None
        self._flip_lock_x = 0.0
        self._flip_lock_t = 0.0
        self._jump_n = 0          # sauts de suivi consecutifs (dx>45) — fix teleport
        self._anchor_stale = False # frames perdues depuis la derniere MAJ de l'ancre
        self._last_jump_log = 0.0 # throttling du log « saut de suivi rejeté »
        self._stuck = 0   # frames d'affilée sans déplacement horizontal (perso vu mais figé)
        self._saw_move = False  # le perso a-t-il DEJA bouge dans l'episode de detection ?
        self._lost = 0    # frames d'affilée sans détection du perso
        self._last_seen_t = 0.0  # instant de la derniere détection perso (perdu indep. du fps)
        self._score_done = False  # OCR des resultats fait pour la partie en cours ?
        # hystérésis anti-zigzag : la cible est tenue 0.6 s (pas de zigzag) ;
        # le bord n'a PLUS d'hystérésis (zone morte = mort), juste un cooldown.
        self._target_hold = 0.0   # tant qu'on tient la cible, on ne la change pas
        self._trace_until = 0.0   # log FIN chaque frame jusque la (post-flip / danger)
        self._agent_err_log = 0.0 # throttling du log « agent injoignable »
        self._perdu_done = False  # deja flippe a l'aveugle pendant cette perte ?
        # detecteur de blob FIGE : (x,y) identiques sur trop de frames => objet
        # statique verrouille (UI/decor/chargement), PAS le perso (auto-saut => y
        # oscille toujours). Evite le loop « coince » inutile apres un redemarrage
        # de run (bug observe 2026-12-16 : blob fige 15 s, 10 flips dans le vide).
        self._static_n = 0
        self._static_x = None
        self._static_y = None
        self._static_t0 = 0.0    # début du gel du blob (figé indep. du fps)
        self._fige_logged = False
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

    def _time_up(self) -> bool:
        """[AUTO-STOP 2026-12-17] Arret interne apres max_minutes : les jobs
        Start-Sleep externes ont Coupe s45 (92s au lieu de 180) et s46 (6s au
        lieu de 300) -> stop.txt ecrit tot, bot tue. L'auto-stop est cote bot,
        fiable, et ne laisse aucun processus orphelin."""
        if self.max_minutes <= 0 or self._t_run is None:
            return False
        el = time.time() - self._t_run
        if el >= self.max_minutes * 60:
            self.log(f"duree max atteinte ({self.max_minutes:.1f} min) -> stop")
            return True
        return False

    def _is_black_transition(self, img) -> bool:
        """[TRANSITION 2026-12-17] Fade au NOIR entre les runs (s47 : 5 frames
        sur 48, ~10% du temps) : le masque est alors aveugle (0 pixel colore)
        et le bot comptait des PERDU a tort + flipyait a l'aveugle pour rien.
        Mesures s47 : frames noires lum 45-51 + ~0 pixels ; jeu lum 60-78 +
        1471-3667 pixels brique. Double garde a l'echelle 1/4 (~19 px brique
        pour un perso debout) : lum > 55 OU >= 50 pixels brique => PAS noir."""
        small = cv2.resize(img, None, fx=0.25, fy=0.25)
        if cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).mean() > 55.0:
            return False
        b, g, r = [small[:, :, i].astype(np.int16) for i in range(3)]
        bricks = int(((r > 128) & (r - g > 40) & (r - b > 45)).sum())
        return bricks < 50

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
        self._saw_move = False   # nouveau run : le perso n'a pas encore bouge
        self._flip_lock_side = None   # anti-cancel : pas de verrou au debut d'un run
        self._flip_lock_x = 0.0
        self._flip_lock_t = 0.0
        self._jump_n = 0             # fix teleport : compteur de sauts a zero
        self._anchor_stale = False   # fix ancre perimee : ancre fraiche au run
        self._perdu_done = False
        self.target_x = None
        self._target_hold = 0.0
        self._trace_until = 0.0
        self._static_n = 0
        self._static_x = None
        self._static_y = None
        self._static_t0 = 0.0
        self._fige_logged = False
        self._last_seen_t = time.time()   # « perdu » mesuré depuis le début du run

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
        """Retourne (phase, (x,y) ou None). Phases : title / results / playing / unknown.

        [FAST PHASE 2026-12-17] Goulot mesure : en JEU, detect() coutait 75 ms/frame
        (3 templates x 3 echelles = 9 matchTemplate PLEINE RESOLUTION qui ne matchent
        jamais -> on rend « playing » a tort et a travers). Le bot tournait a 4,5 fps
        et perdait le perso entre 2 frames.
        Passe 1 « coarse » : frame entiere reducee a 1/2 (aire /4), echelle 1.0 seule,
        3 matchTemplates legers. Si RIEN n'atteint COARSE_THR (cas normal en jeu) ->
        « playing » immediat. Si un template est proche -> passe 2 = match() exact
        original (position precise, seuil THR). Les ecrans reels (results/title)
        marquent bien au-dessus de COARSE_THR meme a demi-resolution (gros elements
        UI) ; le risque restant est un faux « playing » -> le flip « perdu » a l'aveugle
        reste le filet, et le watchdog relance."""
        phase_tpls = [n for n in ("tower_result", "tower_launch", "tower_restart")
                      if n in self.tpl]
        if not phase_tpls:
            return ("unknown", None) if not self.tpl else ("playing", None)
        # --- passe 1 : coarse (demi-resolution, echelle 1.0) ---
        small = cv2.resize(img, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        gs = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        close = False
        for name in phase_tpls:
            tpl = self.tpl[name]
            tw, th = int(tpl.shape[1] * 0.5), int(tpl.shape[0] * 0.5)
            if tw < 8 or th < 8 or tw > gs.shape[1] or th > gs.shape[0]:
                continue
            t = cv2.resize(tpl, (tw, th))
            res = cv2.matchTemplate(gs, t, cv2.TM_CCOEFF_NORMED)
            if cv2.minMaxLoc(res)[1] >= COARSE_THR:
                close = True
                break
        if not close:
            return "playing", None
        # --- passe 2 : confirmation pleine resolution (code original) ---
        for name, phase in (("tower_result", "results"),
                            ("tower_launch", "title"),
                            ("tower_restart", "results")):
            if name not in self.tpl:
                continue
            sc, cx, cy = self.match(img, name)
            if sc >= THR:
                return phase, (cx, cy)
        return "playing", None

    # --------------------------------------------------------------- jeu
    def detect_platforms(self, img):
        """Plateformes = dalles claires desaturees (V>110, S<70), forme large/plate.
        Retourne [(centre_x, centre_y, largeur, kind), ...] ou kind vaut :
        - 'gray'  : marche GRISE sure (A VISER) — froid B>G>R ~(143,153,193) ;
        - 'pike'  : marche grise COUVERTE DE PICS (A EVITER) — rangée de pointes
          grises 6-14px alignées au-dessus (crop user 2026-12-17) ; atterrir dessus
          = dégâts. EXCLUSION RADICALE (user s55 : « il ne faut pas y aller ») ;
          ne compte pas comme colonne couverte.
        - 'other' : tout le reste (dalles MARRON cassables, decor violet, ...) —
          jamais vise. [S55b 2026-12-17, user : « enleve la dalle marron, ca pose
          probleme, c'est pas grave »] les marron ne sont plus classes 'brown' :
          leur teinte RGB(129,105,99) est quasi identique a la TETE du perso
          RGB(132,108,96) -> risque de verrouiller le perso (ou sa tete) comme
          dalle. Ils deviennent du decor inoffensif. Les boosts (trampoline,
          fusee, banane) sont détectes a part par detect_boosts() et VISES.
        Discriminant = ordre des canaux : sol = froid (B max), marron = chaud (R max).
        [PETITES 2026-12-17] wmin 35 -> 15 : les micro-plateformes (crop user :
        15-18px, tiers superieur plus clair) etaient ratees. Garde « haut clair »
        + remplissage >0.6 pour les w<35 (fragments de decor ecartes)."""
        # [FAST 2026-12-17] HSV + masques limites a la ROI utile (lignes 160..899) :
        # ~25% de pixels en moins (17.5 -> ~13 ms/frame). Les lignes hors ROI etaient
        # remises a zero apres coup — meme resultat, moins de calcul.
        Y0, Y1 = 160, 900
        sub = img[Y0:Y1]
        hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
        gray = cv2.inRange(hsv, (0, 0, 110), (180, 70, 255))     # dalles grises
        tan = cv2.inRange(hsv, (10, 60, 90), (35, 200, 230))     # dalles bois (tan)
        m = cv2.bitwise_or(gray, tan)
        n, lab, st, cent = cv2.connectedComponentsWithStats(m, 8)

        # [PICS 2026-12-17] passe 1 : rangées de pointes. Mesure s51 (play_023/
        # 024/054/055/056/057) : 5 pointes 7x16, espacees ~14px, meme y (+-2px),
        # remplissage >0.3. Une rangée = 3+ pointes alignees (y +-4px, espacement
        # <25px) -> plateformes dont le sommet est juste sous la rangée = pike.
        pointes = []
        for i in range(1, n):
            x, y, w, h, area = st[i]
            if 3 <= w <= 14 and 8 <= h <= 22 and area > 0.3 * w * h:
                pointes.append((float(x), float(y)))
        pointes.sort(key=lambda p: p[1])
        rows = []                       # (x_min, x_max, y_top) par rangée alignée

        def row_ok(xs):
            # espacement SERRE 8-20px : vraies pointes mesurees ~14px reguliers ;
            # des fragments de dalleauraient des ecarts irreguliers -> rangée rejetee.
            gaps = [b - a for a, b in zip(xs, xs[1:])]
            return bool(gaps) and all(8 <= g <= 20 for g in gaps)

        cur = [pointes[0]] if pointes else []
        for p in pointes[1:]:
            if p[1] - cur[0][1] <= 4:
                cur.append(p)
            else:
                if len(cur) >= 3 and row_ok(sorted(q[0] for q in cur)):
                    xs = sorted(q[0] for q in cur)
                    rows.append((xs[0], xs[-1] + 14, cur[0][1]))
                cur = [p]
        if len(cur) >= 3:
            xs = sorted(q[0] for q in cur)
            if row_ok(xs):
                rows.append((xs[0], xs[-1] + 14, cur[0][1]))

        out = []
        for i in range(1, n):
            x, y, w, h, area = st[i]
            if not (15 <= w <= 170 and 10 <= h <= 34 and area > 0.5 * w * h):
                continue
            if w <= 14 and h <= 22:
                continue                # (garde) pointes de pics, pas des dalles
            mi = (lab == i)
            if w < 35:
                # micro-plateforme : signature « tiers superieur plus clair »
                # (crop user : haut RGB 186-199,218-225 > bas 120-130,165-177).
                # Sans ça, les fragments de decor passent. Remplissage plus strict.
                px = sub[mi]
                npx = len(px)
                if npx < 30 or area <= 0.6 * w * h:
                    continue
                if px[:npx // 3].mean(0)[2] - px[2 * npx // 3:].mean(0)[2] < 15:
                    continue
            mean = sub[mi].mean(0)          # BGR moyen du blob
            bb, gg, rr = float(mean[0]), float(mean[1]), float(mean[2])
            # Classification STRICTE (user 2026-12-17) : on ne vise QUE les
            # dalles grises froides (palette board : B>G>R, B-R modere,
            # RGB ~(143,153,193) + reflet (191,199,225)).
            # [S55b] branche 'brown' SUPPRIMEE (user : « enleve la dalle marron ») :
            # teinte quasi identique a la tete du perso -> les dalles marron
            # tombent en 'other' (decor, jamais visees).
            # - 'gray'  : froid B max, G entre B et R -> A VISER ;
            # - 'other' : tout le reste (marron cassable, trampoline violet
            #   B-G>70, fusee rouge/orange, decor) -> JAMAIS vise.
            if bb >= gg >= rr - 5 and 12 <= bb - rr <= 100 and bb - gg <= 70:
                kind = "gray"
            else:
                kind = "other"
            # [PICS] rangée de pointes juste au-dessus du sommet => marche piégeuse
            for (px0, px1, py_top) in rows:
                if (py_top >= y - 26 and py_top <= y + 8
                        and px0 < x + w + 20 and px1 > x - 20):
                    kind = "pike"
                    break
            out.append((float(cent[i][0]), float(Y0 + y + h // 2), float(w), kind))

        # [PICS 2026-12-17] une rangée de pointes = piege A ELLE-MEME : pas de
        # dalle grise sous les pointes (base sombre V 62-77 invisible au masque —
        # verifie play_023 : pointes y=427, fond nu en dessous). La rangée est
        # donc émise directement comme plateforme 'pike' : jamais visée, ne
        # couvre jamais la colonne. Les pointes seules (w<=14) etaient sinon
        # invisibles -> le perso pouvait atterrir dessus sans que le bot le sache.
        for (px0, px1, py_top) in rows:
            out.append(((px0 + px1) / 2.0, float(Y0 + py_top + 8),
                        float(px1 - px0), "pike"))
        return out

    def detect_boosts(self, img):
        """[BOOSTS 2026-12-17 — user : « mettre le trampoline, fusée et banane en
        tant que cible »] Détection par couleur, masques validés sur les 60 frames
        s51 + vignettes utilisateur (montage 6 crops) :
        - 'trampoline' : violet B-G>70 (RGB ~148-203,75-121,184-223) ; 89 blobs
          s51, ~65x16, statique (posée sur la tour) -> rebond puissant ;
        - 'fusee' : rouge vif r-g>110 (RGB ~199,79,82 ; sprite 216,48,24) ; 76
          blobs s51, ~17x31 vertical, MOBILE (vole vers le haut) ;
        - 'banane' : or r>170,g>130,r-b>70,g-b>40 (RGB ~229,173,89 = vignette 3) ;
          389 blobs s51, ~15-35px, posée sur les plateformes (collecte).
        Exclusifs du perso : corps brique r-g 78-99 (<110), tête r-g 24-29,
        flamme r-g~80, dalles tan r<170. Retourne [(cx, cy, w, kind)]."""
        Y0, Y1, x0 = 160, 900, 15
        sub = img[Y0:Y1, x0:img.shape[1] - 15]
        b, g, r = [sub[:, :, i].astype(np.int16) for i in range(3)]
        out = []

        def scan(mask, amin, amax, wmin, wmax, hmin, hmax, kind):
            n, _l, st, cent = cv2.connectedComponentsWithStats(
                (mask.astype(np.uint8)) * 255, 8)
            for i in range(1, n):
                x, y, w, h, area = st[i]
                if amin <= area <= amax and wmin <= w <= wmax and hmin <= h <= hmax:
                    out.append((float(x0 + cent[i][0]),
                                float(Y0 + y + h // 2), float(w), kind))

        scan((b - g > 70) & (b > 110) & (r > 80),
             60, 3000, 15, 120, 6, 40, "trampoline")
        # fusée : verticale (h>w) pour ecarter les fragments carrés de décor
        fm = (r > 140) & (r - g > 110) & (b < 110)
        n, _l, st, cent = cv2.connectedComponentsWithStats(
            (fm.astype(np.uint8)) * 255, 8)
        for i in range(1, n):
            x, y, w, h, area = st[i]
            if (40 <= area <= 2000 and 5 <= w <= 40 and 8 <= h <= 60
                    and h > w):
                out.append((float(x0 + cent[i][0]),
                            float(Y0 + y + h // 2), float(w), "fusee"))
        scan((r > 170) & (g > 130) & (b < 130) & (r - b > 70) & (g - b > 40),
             40, 2000, 10, 60, 8, 40, "banane")
        return out

    def detect_char(self, img):
        """Suivi du perso v3 (user 2026-12-17) : « on suit la tete qui est marron,
        rien n'est de la meme couleur ». Retourne (x, y, aire) ou None.

        Constats (frames s50 + crops utilisateur) :
        - refs/templates_tower/_unused/perso_etire.png = LA FUSEE, pas le perso ->
          plus AUCUN template dans la detection. L'arbitre v2 « confirmait » (>=0.78)
          des positions de fusee et ecartait le vrai perso (0.48-0.76) ; la
          rescousse template « sauvait » des fusees (le sanity brique passe la
          flamme r-g~80). D'ou « il detecte toujours la fusee ».
        - Tete = marron sourd RGB(132,108,96) r-g~24-29 g-b~3-12, conservee dans
          TOUS les etats, y compris « en casse » ou le corps devient rouge fonce
          (120,40,36, r<128 => invisible au masque brique). Mesure 47 frames s50 :
          46 tetes+corps brique appariees, 17 tetes+corps sombre (persos sombres
          recupperes = l'amelioration cle).
        - Confusionneurs eloignes : sprite fusee r-g 118-168, flamme r-g~80,
          corps brique r-g 78-99, dalles grises/tan froides. Seule dalle marron
          (129,105,99 r-g=24) meme couleur => exclue par la TAILLE (tete <=28px,
          dalle >=35px).
        - La flamme/la fusee n'ont PAS de tete marron => presence d'une tete =
          confirmation perso (remplace l'arbitre template).

        Candidats : corps brique (perso franc) + tetes marron (tous persos).
        Corps CONFIRME = tete 5..50px au-dessus, |dx|<22. Selection :
        1) corps confirme le plus proche de l'ancre (fenetre ±140/±220) ;
        2) sinon tete orpheline (perso sombre) la plus proche (fenetre stricte
           ±90/±150 — l'ancre peut porter sur le corps, ~25px sous la tete) ;
        3) sinon corps NON confirme le plus proche (tete eclatée/non vue) ;
        4) sinon None. 1ere detection (ancre nulle) : plus gros corps confirme
        (spawn franc), sinon plus gros corps nu, sinon None — pas d'acquisition
        par tete orpheline sans ancre (impossible de trancher tete vs fragment
        de dalle)."""
        h, w = img.shape[:2]
        y0, y1 = 165, 885
        x0 = 15
        sub = img[y0:y1, x0:w - 15]
        b = sub[:, :, 0].astype(np.int16)
        g = sub[:, :, 1].astype(np.int16)
        r = sub[:, :, 2].astype(np.int16)

        def blobs(mask, amin, amax, wmin, wmax, hmin, hmax):
            n, _l, st, cent = cv2.connectedComponentsWithStats(
                (mask.astype(np.uint8)) * 255, 8)
            out = []
            for i in range(1, n):
                x, y, ww, hh, area = st[i]
                if amin <= area <= amax and wmin <= ww <= wmax and hmin <= hh <= hmax:
                    out.append((x0 + cent[i][0], y0 + cent[i][1], int(area)))
            return out

        # Corps brique (perso franc) : masque strict historique (r>128 ecarte les
        # decors rouges sombres, r-g<110 ecarte sprite fusee 118+ et nez 118,
        # b<115 ecarte la fleur rose, r-g>40 ecarte les dalles tan).
        body_m = ((r > 128) & (r < 225) & (r - g > 40) & (r - g < 110)
                  & (r - b > 45) & (b < 115))
        bodies = blobs(body_m, 120, 3500, 14, 90, 12, 110)
        # Tete marron : ranges ETROIT mesures sur les 47 frames s50 (meilleur
        # rapport appariees/orphelines vs range elargi : 46/88 vs 42/123).
        head_m = ((r > 108) & (r < 148) & (g > 80) & (g < 122)
                  & (b > 74) & (b < 114) & (r - g > 16) & (r - g < 33)
                  & (g - b > -2) & (g - b < 12))
        heads = blobs(head_m, 20, 350, 4, 28, 4, 28)

        def paired(hd):
            return any(abs(bx - hd[0]) < 22 and 5 <= by - hd[1] <= 50
                       for bx, by, _ in bodies)

        conf = [bd for bd in bodies
                if any(abs(hx - bd[0]) < 22 and 5 <= bd[1] - hy <= 50
                       for hx, hy, _ in heads)]

        def dist(c):
            return abs(c[0] - self.last_cx) + abs(c[1] - self.last_cy)

        def near_window(c, dx, dy):
            return abs(c[0] - self.last_cx) < dx and abs(c[1] - self.last_cy) < dy

        if self.last_cx is None or self.last_cy is None:
            # 1ere detection (nouveau run / re-acquisition) : spawn franc.
            pool = conf if conf else bodies
            if not pool:
                return None
            pool.sort(key=lambda c: -c[2])
            return (round(pool[0][0]), round(pool[0][1]), pool[0][2])

        # 1) corps confirms (tete vue) : le plus proche de l'ancre.
        near_c = [c for c in conf if near_window(c, 140, 220)]
        if near_c:
            near_c.sort(key=dist)
            return (round(near_c[0][0]), round(near_c[0][1]), near_c[0][2])
        # 2) tetes orphelines = persos sombres « en casse » (corps r<128 invisible)
        #    OU fragments de decor. Fenetre stricte : l'ancre est fraiche, le perso
        #    bouge peu par frame ; une tete loin de l'ancre = decor, pas le perso.
        near_h = [hd for hd in heads
                  if not paired(hd) and near_window(hd, 90, 150)]
        if near_h:
            near_h.sort(key=dist)
            t_now = time.time()
            if t_now - self._last_head_log > 3.0:
                self._last_head_log = t_now
                self.log(f"  suivi tete seule (perso sombre) : "
                         f"({near_h[0][0]:.0f},{near_h[0][1]:.0f}) aire={near_h[0][2]}")
            return (round(near_h[0][0]), round(near_h[0][1]), near_h[0][2])
        # 3) corps non confirms (tete eclatée/non vue, e.g. reflets clairs) :
        #    on suit le plus proche — comportement v2 (s47 : 55.2, meilleur score).
        near_b = [c for c in bodies if not any(
                      abs(c[0] - bx) < 22 and 5 <= c[1] - by <= 50
                      for bx, by, _ in heads) and near_window(c, 140, 220)]
        if near_b:
            near_b.sort(key=dist)
            t_now = time.time()
            if t_now - self._last_head_log > 3.0:
                self._last_head_log = t_now
                self.log(f"  suivi corps sans tete : ({near_b[0][0]:.0f},"
                         f"{near_b[0][1]:.0f}) aire={near_b[0][2]}")
            return (round(near_b[0][0]), round(near_b[0][1]), near_b[0][2])
        # 4) rien de plausible pres de l'ancre => perdu (pas de verrouillage
        #    d'un decor/une fusee lointaine).
        return None

    def _jump_accept(self, x):
        """[FIX v3 s38] Saut de position ACCEPTE (ancre perimee apres frame(s)
        perdue(s), ou resync apres 3 rejets consecutifs).

        Bug observe (s38) : vx restait PERIME apres un tel saut — runs 17/35
        morts figés au mur droit (x=482 vx=-1.4 ; x=503 lock D) alors que le
        flip « bord » exige vx>0 a droite / vx<0 a gauche : il ne partait jamais.
        On reconstruit vx depuis le dx du saut (clamp ±28 en aval dans proj) et
        on leve le verrou anti-cancel si |dx| >= 100 : une croyance aussi
        invalidee vide le verrou de son sens (il protegeait un toggle deja
        caduc — flip de secours @482/@503 bloque ~1 s par le lock precedent)."""
        dx_j = x - self.last_cx
        self.vx = 0.6 * self.vx + 0.4 * dx_j
        if abs(dx_j) >= 100:
            self._flip_lock_side = None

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
        fige = False
        if fresh:
            self._lost = 0
            self._last_seen_t = now    # repère temporel « perdu » (indép. du fps)
            self._perdu_done = False   # re-detecte : on peut re-flipper a l'aveugle plus tard
            x, y = char[0], char[1]
            # Blob FIGE : (x,y) identiques sur >= 8 frames (~2.5 s) => ce n'est PAS
            # le perso (auto-saut => y oscille toujours). Verrou sur un objet
            # statique (UI/decor/ecran de chargement apres redemarrage).
            # Reaction : log 1 fois, flips COUPES (inutiles, vx=0), et
            # re-acquisition forcee toutes les 16 frames (plus gros blob).
            if x == self._static_x and y == self._static_y:
                self._static_n += 1
                if self._static_n == 1:
                    self._static_t0 = now   # début du gel
            else:
                self._static_n = 0
            self._static_x, self._static_y = x, y
            # [FPS-INDEP 2026-12-17] figé = gel >= 1.3 s (équivalent des 8 frames
            # à 6 fps) et NON >= 8 frames : sans ça, monter les fps rendrait ce
            # détecteur hypersensible (faux « objet statique » sur un perso brièvement
            # immobile). Le perso auto-saute => y oscille => (x,y) change à chaque frame.
            fige = self._static_n >= 1 and (now - self._static_t0) >= 1.3
            reacq = fige and (self._static_n % 16 == 0)
            if fige and not self._fige_logged:
                self._fige_logged = True
                self.log(f"  blob figé en ({x},{y}) >= 1.3s : objet statique "
                         f"(pas le perso) -> flips coupes + re-acquisition")
            elif not fige:
                self._fige_logged = False
            teleport = False
            if reacq:
                self.last_cx = None          # force le plus-gros-blob au frame suivant
                self.last_cy = None
                self._jump_n = 0
                self._anchor_stale = False
            elif self.last_cx is not None and abs(x - self.last_cx) <= 45:
                dx = x - self.last_cx
                self.vx = 0.6 * self.vx + 0.4 * dx
                # horizontal figé => coincé (mur/obstacle) : on compte les frames
                self._stuck = self._stuck + 1 if abs(dx) < 2 else 0
                if abs(dx) >= 2:
                    self._saw_move = True   # a deja bouge -> un futur 'coince' est reel
                self._jump_n = 0
            else:
                self._stuck = 0  # saut de détection : ne pas compter d'anciennes frames
                # [FIX TELEPORT 2026-12-17 — user : « il ne peut pas faire de dash
                # horizontaux, si tu vois qu'il se teleporte c'est un bug » ; le
                # background qui descend vite propose d'autres blobs rouges]. Le seuil
                # etait 150 : les sauts de 60-130px passaient tous (24 % des dx en
                # s34 !) -> le tracker verrouillait un leurre et le bot pilotait un
                # fantome (morts « immobile puis RESULTAT », flips dans le vide).
                # Distribution reelle des dx (s34) : glisse 0-35, GAP 36-59, sauts
                # 60-132 -> seuil 45 au milieu du gap. En cas de saut : ON GARDE
                # L'ANCIENNE ANCRE (le vrai blob reste dans la fenetre ±140 au frame
                # suivant) + resync forcee apres 3 sauts consecutifs (anti-cascade :
                # une ancre trop vieille ne se reverrouille plus jamais).
                #
                # [FIX ANCRE PERIMEE 2026-12-17 — s36 : 7 morts/7 « immobile puis
                # RESULTAT », 0.6 flip/run]. Le rejet ne vaut QUE sur ancre FRAICHE
                # (aucune frame perdue depuis sa MAJ). Si le perso a ete perdu >=1
                # frame, il a pu bouger pendant la perte : le re-detection est
                # acceptee tel quel (resync immediate). Sans ça, une détection
                # flicker (persu/perdu/persu...) gardait l'ancre bloquee sur
                # l'ancienne position -> bot aveugle, plus aucun flip, mort cote.
                if self.last_cx is not None and not self._anchor_stale:
                    self._jump_n += 1
                    teleport = self._jump_n <= 3
                    if self._jump_n == 1 and now - self._last_jump_log > 2.0:
                        self._last_jump_log = now
                        self.log(f"  saut de suivi dx={x - self.last_cx:+d} (>45, "
                                 f"impossible) : leurre ignore, ancre gardee en "
                                 f"x={self.last_cx:.0f}")
                    if not teleport:
                        self._jump_n = 0   # resynchronise sur le nouveau blob
                        self._jump_accept(x)   # [FIX v3 s38] vx perime + lock
                else:
                    # ancre perimee (perte depuis la derniere MAJ) ou absente :
                    # resync immediate, pas de rejet
                    self._jump_n = 0
                    if self.last_cx is not None:
                        self._jump_accept(x)   # [FIX v3 s38] vx perime + lock
            if not reacq and not teleport:
                self.last_cx, self.last_cy = x, y
                self._anchor_stale = False
        else:
            self._lost += 1
            if self.last_cx is not None:
                self._anchor_stale = True   # l'ancre a vieilli : le perso a pu bouger
            self._saw_move = False   # episode de perte : le perso doit re-prouver qu'il bouge
            self.vx *= 0.5  # decay : sans détection, on ne fait pas confiance à vx
            if self._lost == 300:
                # [watchdog 2026-12-17] ~1 min de jeu SANS personnage detecte alors
                # que l'ecran est actif = jeu fige probable (cf. s27 run 36 : fige
                # 15 min apres un double clic restart). Log unique par episode.
                self.log("  [watchdog] jeu fige probable : ecran de jeu sans "
                         "personnage depuis ~1 min — intervention manuelle probable")
            if self._lost > 30:
                # Perte prolongée (~5 s) : on réinitialise la référence pour
                # re-acquérir de zéro (nouveau run, ou perso parti hors champ).
                self.last_cx = None
                self.last_cy = None
                self._anchor_stale = False

        x, y = self.last_cx, self.last_cy
        cy = y if y is not None else 540
        # [2026-12-17 USER] « si le perso est sur les bords, le faire revenir vers le
        # centre = cause n°1 des morts ». Etait 135 (puis 110). Elargi a 165 : flip des
        # bords plus tot (~30px de marge avant la zone de mort x>423/x<135) + cible
        # recentree sur [165, W-165]. A valider en test court (revert si moins bien).
        EDGE = 165

        plats = self.detect_platforms(img)
        # [FPS s54] detect_boosts coute 6.3 ms/frame (3 masques pleine res) ; les
        # boosts bougent peu en 250 ms (trampoline/banane statiques, fusee ~15px)
        # et la cible a deja une hysteresis de 0.6 s -> 1 frame sur 2 suffit.
        self._boost_f += 1
        if self._boost_f % 2 == 1:
            self._boost_cache = self.detect_boosts(img)
        boosts = self._boost_cache       # [BOOSTS 2026-12-17] voir detect_boosts

        # --- le perso est-il au-dessus d'une plateforme (sa colonne) ? ---
        # une plateforme couvre sa colonne si son centre est a +/- (largeur/2 + tol)
        # et qu'elle se trouve dans la bande ou il peut atterrir (autour de lui).
        col_ok = False
        near_plat = None          # centre de la plateforme la plus proche en x
        best_d = 1e9
        if x is not None:
            # User 2026-12-17 : la colonne « couverte » et la plateforme la plus
            # proche ne comptent QUE si c'est du GRIS (atterrir sur du marron
            # = casse, sur un bonus = chanceux mais pas fiable).
            # [BOOSTS] le trampoline compte comme surface couverte (rebond
            # automatique = ne surtout pas paniquer en mode « trou ») ; banane
            # (objet au sol) et fusee (mobile) ne comptent pas.
            for cx, py, w, kind in plats:
                if kind != "gray":
                    continue
                if cy - 120 <= py <= cy + 340:          # bande ou il pourrait atterrir
                    d = abs(cx - x)
                    if d < best_d:
                        best_d, near_plat = d, cx
                    if d <= w / 2 + 26:
                        col_ok = True
            for cx, py, w, kind in boosts:
                if kind != "trampoline":
                    continue
                if cy - 120 <= py <= cy + 340:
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
            # [PRIO s55 — user 2026-12-17] table UNIFIEE par type (bonus > 0 =
            # priorise) : banane +60 > trampoline +30 > fusee +15 > gris 0.
            # [S55b] « brown » retire (user : « enleve la dalle marron ») : les
            # dalles marron ne sont plus detectees (=> 'other', jamais visees).
            # PIQUES : EXCLUSION RADICALE (user : « -60 pour vraiment les
            # eviter, ce n'est pas un dernier recours, il ne faut pas y aller »)
            # -> jamais visees, meme seules dans la fenetre.
            # « other » (decor, marron cassable, ...) : jamais vise.
            KIND_BONUS = {"gray": 0.0,
                          "banane": 60.0, "trampoline": 30.0, "fusee": 15.0}
            # [PICS] rangées de pointes : une dalle SOUS une rangée oblige à
            # traverser les pics pour y atterrir -> pénalité de trajectoire.
            pikes = [(pcx, ppy, pw) for pcx, ppy, pw, pk in plats if pk == "pike"]
            for cx, py, w, kind in plats:
                if kind == "pike":
                    continue                      # pics : JAMAIS visés (user s55)
                if kind not in KIND_BONUS:
                    continue                      # decor : jamais vise
                dy = cy - py                            # >0 = au-dessus du perso
                if 10 <= dy <= 230 and abs(cx - x) <= 200:
                    # Biais CENTRE : on privilegie les plateformes proches du milieu
                    # (le centre est sur ; les bords = vide/mort). Demande utilisateur.
                    center_pen = 0.45 * abs(cx - W / 2)   # recentrage fort (morts dans les
                    # coins bas-gauche/droit observees : le perso y derape puis tombe)
                    spike_pen = 0.0
                    for pcx, ppy, pw in pikes:
                        # pointes AU-DESSUS de la dalle (py plus grand = plus bas)
                        # et proche en hauteur (<90px) et en colonne (<pw/2+25)
                        if (ppy < py - 10 and py - ppy < 90
                                and abs(pcx - cx) < pw / 2 + 25):
                            spike_pen = 80.0
                            break
                    cands.append((dy + 0.6 * abs(cx - x) + center_pen
                                  + spike_pen - KIND_BONUS[kind], cx, kind))
            # [BOOSTS] trampoline/fusee/banane : memes fenetre/cout, bonus unifies.
            for cx, py, w, kind in boosts:
                dy = cy - py
                if 10 <= dy <= 230 and abs(cx - x) <= 200:
                    center_pen = 0.45 * abs(cx - W / 2)
                    cands.append((dy + 0.6 * abs(cx - x) + center_pen
                                  - KIND_BONUS[kind], cx, kind))
            if cands:
                cands.sort()
                self.target_x = min(max(cands[0][1], EDGE), W - EDGE)
                # [DIAG] cible non-grise : log throttled pour corréler avec les
                # morts (chasse fusee mobile ? dernier recours brown/pike ?)
                if cands[0][2] != "gray" and now - self._last_target_log > 3.0:
                    self._last_target_log = now
                    self.log(f"  cible speciale : {cands[0][2]}@{cands[0][1]:.0f} "
                             f"cout={cands[0][0]:.0f} ({len(cands)} cands)")
                self._target_hold = now + 0.6

        # --- décision de flip (priorite : bords > bloque > trou > eloigne) ---
        want = False
        why = ""
        cd = 0.35
        ag = False   # diagnostic : perso au-dessus d'une dalle grise (log dbg)
        if fresh and x is not None and not fige:   # fige = blob statique : aucun flip
            vx_p = max(-28.0, min(28.0, self.vx))       # clamp : filtre les glitches de
            # detection (vx erratiques +-40-50 = blob decor verrouille, PAS une vitesse
            # reelle — prouve par sauts de position impossibles). Evite les faux flips
            # « bord » déclenchés depuis le centre par proj = x + vx*gros.
            # [REVERT anti-glitch s30 2026-12-17] le seuil |vx|>30 traitait de VRAIS
            # frames rapides comme des glitches (vx par iteration de boucle, timing
            # variable) -> flips divises par 2, moy 8.4 vs 28.5. vx NON neutralise.
            proj = x + vx_p * 1.2                       # prediction moderee (~1 frame devant)
            # 1) BORDS (cause n°1 des morts : 7/11) : flipper si le perso VA vers le
            #    bord ou VA l'atteindre (prediction). PLUS de desarmement : l'hystere
            #    creait une zone morte (90-150) ou le perso mourait desarme. Toujours
            #    arme ; le cooldown (0.25 s) evite le machine-gun.
            left_bad = self.vx < 0 and (x < EDGE or proj < EDGE)
            right_bad = self.vx > 0 and (x > W - EDGE or proj > W - EDGE)
            # [FIX URGENCE s38] Dans le mur de mort (x<135 / x>423) : forcer le
            # flip vers le centre MEME vx fige a 0 — morts figees x=46/41/25
            # (vx=0.0, premiere detection apres transition ou resync) en s38.
            # Sauf si le vx revient deja vers le centre (vx>0 a gauche / vx<0 a
            # droite) : ne pas renvoyer le perso vers le mur. Le verrou
            # anti-cancel s'applique toujours ci-dessous (pas de mitraillette).
            if x < 135 and self.vx <= 0:
                left_bad = True
            if x > W - 135 and self.vx >= 0:
                right_bad = True
            # [ANTI-CANCEL 2026-12-17 — user : « trop de clics : 2 clics = change puis
            # rechange = meme direction »] Le clic inverse la direction (toggle). Un 2e
            # clic avant que le 1er ait produit son effet (le perso a bouge) L'ANNULE :
            # direction nette = identique -> le perso continue vers le bord. Les ravales
            # s31-s33 montraient 5-7 flips en 2-3 s avec x MONOTONE malgre les clics
            # (427->438->451->468->481). Verrou : apres un flip bord, un 2e flip du meme
            # cote attend que le perso ait avance d'au moins 40px vers le centre
            # (preuve que le toggle a pris effet) OU 2.5s (timeout : clic rate/bloque).
            # [FIX MUR DE MORT 2026-12-17 — user : « si le perso est perdu c'est
            # trop tard, il faut que quand il arrive au bord il revienne au centre
            # seulement »]. Le verrou anti-cancel Bloquait le sauvetage legitime :
            # pattern des 8 morts mur droit (s41) = perso colle au mur (vx~0, n'avance
            # pas de 40px vers le centre) -> le verrou D/G refuse le 2e flip « bord »
            # -> il reste au bord -> detection perdue -> flip « perdu » a l'aveugle
            # (trop tard) -> mort. Dans la ZONE DE MORT (x<135 / x>W-135) on NE
            # bloque JAMAIS le retour au centre : un re-flip « bord » est un RETRY
            # (le precedents clic a rate ou le perso est fige), pas un cancel. Le
            # cooldown 0.80 s evite toujours la mitraillette.
            death_zone = (x < 135) or (x > W - 135)
            if self._flip_lock_side == "G":
                if left_bad and not death_zone and not (
                        x >= self._flip_lock_x + 40
                        or now - self._flip_lock_t > 2.5):
                    left_bad = False
            elif self._flip_lock_side == "D":
                if right_bad and not death_zone and not (
                        x <= self._flip_lock_x - 40
                        or now - self._flip_lock_t > 2.5):
                    right_bad = False
            edge = left_bad or right_bad
            stuck = self._stuck >= 6                    # vu mais horizontal fige
            # GARDE « ARRIVEE SUR GRIS » (user 2026-12-17, observe en live s22-s25) :
            # ne PAS appuyer quand le perso est SUR une dalle grise ou ARRIVE
            # dessus. Appuyer juste avant l'arrivee le faisait rater la marche et
            # tomber (82 % des flips « bord » etaient des quasi-arrivrees, 81 % de
            # chutes — ex. flip(bord) @x=450 alors que la dalle etait a 0 px).
            # Surtout cote : le flip « retour au milieu » tuait les atterissages
            # sur les marches laterales. Exception : « coince » reste admis.
            # [RESSERRE meme jour] version large (bande cy-20..cy+160 + « 60px
            # devant ») testee en s26 : bloquait presque tous les correctifs
            # (moy 10.0, PERDU 81 %, flips divises par 2) -> garde conservee
            # UNIQUEMENT pour la colonne couverte (au-dessus de la dalle).
            ag = False
            for cx, py, w, kind in plats:
                if kind != "gray" or py < cy - 10:
                    continue    # dalle au-dessus du perso (cible) : pas une arrivee
                d = cx - x
                if abs(d) <= w / 2 + 10:   # colonne couverte : dessus / arrivee
                    ag = True
                    break
            # [NETTOYAGE 2026-12-17] `blocked` (garde « arrivee sur gris ») retire :
            # desactivee depuis s28 (moy 14.1 avec vs 31.3 sans) — etait `False`
            # constant, les `and not blocked` n'avaient aucun effet.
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
                # cooldown 0.80 (etait 0.40) : laisse le temps au toggle de prendre
                # effet avant le prochain clic possible (anti-cancel, voir user s33)
                want, why, cd = True, "bord", 0.80
            # [REMOVED coince 2026-12-17 — user : « le perso ne se coince jamais, il
            # bouge toujours »] Le flip « coince » reagissait a des artefacts de
            # detection (chute a x fige / re-acquisition apres occlusion), pas a un vrai
            # blocage -> flips nuisibles (5 morts precoces sur 7 en s29). Branche retiree.
            elif trou and abs(dx_np) > 20:
                # 0.60 (etait 0.20) : anti-cancel — pas de clic avant que le precedent
                # ait pris effet (toggle) ; cf. bord plus haut
                want, why, cd = True, "trou", 0.60
            elif away and abs(dx_t) > 55:
                want, why, cd = True, "eloigne", 0.80
        elif ((not fresh) and self.target_x is not None and not self._perdu_done
                and 0.8 <= (now - self._last_seen_t) <= 1.5):
            # [FPS-INDEP 2026-12-17] fenetre « perdu » en SECONDES (0.8-1.5 s =
            # l'equivalent des 5-9 frames à 6 fps) et non en frames : le flip a
            # l'aveugle part au meme moment de la perte, quel que soit le fps.
            # perso perdu (occlusion) : UN SEUL flip a l'aveugle, tot et court,
            # puis on attend de le revoir — les clics a l'aveugle le renvoyaient
            # dans le vide. (Demande utilisateur : reduire 'perdu'.)
            # [RESTORE 2026-12-17] retire puis RESTAURE : la suppression (user :
            # « disparu = mort dans le vide ») a ete testee en s23/s24 (100 runs)
            # et DONNE MOINS BIEN que s22 (moy 19.8 vs 31.3, morts PERDU 74% vs
            # 58%) : la plupart des « disparus » sont des occlusions passageres,
            # pas des morts. Le flip unique sauvait des runs.
            want, why, cd = True, "perdu", 0.60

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
                # [FIX anti-oscillation bords 2026-12-17 — user : « il flippe pour
                # revenir au centre puis reflippe direct du coup il reste sur les
                # cotes »] Apres le clic, l'ancien vx est PERIME (le flip vient
                # d'ordonner un demi-tour) mais l'EMA 0.6/0.4 le garde dans le old
                # sens ~3 frames : avec x encore > W-EDGE, right_bad reste vrai ->
                # 2e flip « bord » qui ANNULE le 1er -> oscillation, le perso rebondit
                # sur le bord au lieu de revenir (seq s31 : x=484->517->501->492,
                # 4 flips bord en ~1.5 s). On neutralise vx : le re-flip du meme cote
                # n'aura lieu que si la POSITION confirme la derive (dx fait remonter
                # vx au frame suivant). Sans effet si le clic a rate (vx reconstruit).
                self.vx = 0.0
                if why == "bord" and x is not None:
                    # verrou anti-cancel meme cote : le prochain flip « bord » de ce
                    # cote exigera 40px vers le centre (ou 2.5s de timeout)
                    self._flip_lock_side = ("G" if x < EDGE
                                            else "D" if x > W - EDGE else None)
                    self._flip_lock_x = x
                    self._flip_lock_t = now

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
            self.log(f"  dbg plats={len(plats)} boosts={len(boosts)} cible={tgt} perso={per} vx={self.vx:+.1f} "
                     f"col={'OK' if col_ok else 'TROU'} plus_proche={npl} "
                     f"stuck={self._stuck} lost={self._lost} ag={'1' if ag else '0'}"
                     + (" tr=1" if fine else ""))

    # ----------------------------------------------------------------- loop
    def run(self):
        self._t_run = time.time()
        self.log(f"demarrage bot tower (templates={sorted(self.tpl) or 'AUCUN'}, "
                 f"no_input={self.no_input}, max_minutes={self.max_minutes or 'illimite'})")
        if not self.tpl:
            self.log("refs/templates_tower/ vide : lancer la calibration "
                     "(python tools/tower_calib.py shot title) puis recadrer les templates.")
        self.note = ""
        while not self.stopped() and not self._time_up():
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
            if phase != "results":
                self._fallback_n = 0   # nouvel episode : clics aveugles reautorises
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
                    now = time.time()
                    if sc >= THR and now - self._last_restart > 8.0:
                        # [FIX 2026-12-17] cooldown 8 s : un DOUBLE clic restart
                        # (ecran de resultats qui traine > CLICK_COOLDOWN 2.5 s)
                        # a fige le jeu 15 min (s27 run 36 : playfield actif mais
                        # personnage jamais spawnne). On attend la transition.
                        self.runs += 1
                        self._last_restart = now
                        self._fallback_n = 0
                        self.click(rx, ry, f"resultats -> redemarrer (run {self.runs})")
                        self.reset_play()
                        time.sleep(1.5)
                        continue
                if pos and self._fallback_n < 3:
                    # [FIX 2026-12-17] clics aveugles BORNES (s28b : bouton restart
                    # non detecte -> 100 s de clics, dont @(392,1002) HORS fenetre
                    # 992px). Max 3 clics, clampes dans la fenetre, puis attente
                    # passive (le bouton peut arriver avec l'animation).
                    self._fallback_n += 1
                    fx = min(max(pos[0], 20), img.shape[1] - 20)
                    fy = min(max(pos[1] + 120, 20), img.shape[0] - 20)
                    self.runs += 1
                    self.click(fx, fy, f"resultats -> clic sous le titre ({self._fallback_n}/3)")
                    self.reset_play()
                elif self._fallback_n == 3:
                    self._fallback_n = 4   # log unique
                    self.log("  [resultats] bouton restart introuvable : attente "
                             "passive (plus de clic a l'aveugle)")
                time.sleep(4.0 if self._fallback_n >= 4 else 1.2)
            elif phase == "playing":
                # [TRANSITION 2026-12-17] voir _is_black_transition : suspendre
                # le jeu pendant les fades noirs (pas de play_step => pas de
                # PERDU fantome ni de flip aveugle). Fade >= 2 s = entre deux
                # runs => reset_play() au retour (ancre fraiche pour le nouveau
                # perso).
                if self._is_black_transition(img):
                    self.note = "Transition (ecran noir)"
                    if self._trans_t0 == 0.0:
                        self._trans_t0 = time.time()
                    if time.time() - self._last_trans_log > 3.0:
                        self._last_trans_log = time.time()
                        self.log("  ecran noir : transition entre runs "
                                 "(jeu suspendu, pas de PERDU compte)")
                    time.sleep(0.25)
                    continue
                if self._trans_t0 != 0.0:
                    el_t = time.time() - self._trans_t0
                    self._trans_t0 = 0.0
                    if el_t >= 2.0:
                        self.log(f"  transition terminee ({el_t:.0f}s) -> "
                                 f"nouveau run (ancre reinitialisee)")
                        self.reset_play()
                self.note = "En jeu"
                self._score_done = False
                # [FPS 2026-12-17] compteur reel : log fps + proc moyen toutes les
                # 10 s de jeu (sinon le fps reste une estimation).
                t_f0 = time.perf_counter()
                self.play_step(img)
                t_f1 = time.perf_counter()
                self._fps_n += 1
                self._fps_proc += (t_f1 - t_f0)
                now_f = time.time()
                if self._fps_log_t == 0.0:
                    self._fps_log_t = now_f   # demarre la fenetre au 1er frame de jeu
                elif now_f - self._fps_log_t >= 10.0:
                    el = now_f - self._fps_log_t
                    self.log(f"  fps jeu: {self._fps_n / el:.1f} "
                             f"({self._fps_n} frames / {el:.0f}s, "
                             f"play_step moy {self._fps_proc / max(1, self._fps_n) * 1000:.0f} ms)")
                    self._fps_n = 0
                    self._fps_proc = 0.0
                    self._fps_log_t = now_f
                # [FPS 2026-12-17] 0.12 -> 0.04 -> 0.02 : avec detect() passe de
                # 75.7 a 6.1 ms (passe coarse demi-reso) et detect_platforms en ROI
                # (17.5 -> 12.7 ms), le proc/frame est ~39 ms + capture ~20 ms ; le
                # sleep devient le 1er poste -> 0.02 donne ~12 fps (vs 4.5 reels en
                # s44). Le perso bouge ~3x moins entre 2 frames => la continuite
                # ±45px suit sans rejection. Les compteurs critiques (fige, perdu)
                # sont en SECONDES (indep. du fps) ; cooldowns clics en secondes.
                time.sleep(0.02)
            else:
                self.note = "Ecran inconnu (templates manquants ?)"
                time.sleep(2.0)
            # [FPS 2026-12-17] save_state throttlee a 1 Hz : 2 ecritures fichier
            # par frame (~2-6 ms a 12 fps) pour rien — la GUI lit bot2_state.json
            # (champ rev) : une mise a jour par seconde suffit amplement.
            if time.time() - self._last_save > 1.0:
                self._last_save = time.time()
                self.save_state()
        self.phase = "stopped"
        self.note = "Arrete par l'utilisateur"
        self.save_state()
        self.log("arret demande -> stop")


def main():
    ap = argparse.ArgumentParser(description="Bot minijeu Gravissez la Tour")
    ap.add_argument("--no-input", action="store_true",
                    help="n'envoie aucune entree (observation seule)")
    ap.add_argument("--max-minutes", type=float, default=0.0,
                    help="auto-stop interne apres N minutes (0 = illimite)")
    args = ap.parse_args()
    TowerBot(no_input=args.no_input, max_minutes=args.max_minutes).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())