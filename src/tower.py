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
        self._last_restart = 0.0  # cooldown clics « redemarrer » (fix figeage s27)
        self._fallback_n = 0      # clics aveugles « sous le titre » (bornes, fix s28b)
        self._prev = None
        self._last_diff_log = 0.0
        self._last_dbg = 0.0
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
        self._last_tpl_log = 0.0  # throttling du log « rescue template perso »
        self._stuck = 0   # frames d'affilée sans déplacement horizontal (perso vu mais figé)
        self._saw_move = False  # le perso a-t-il DEJA bouge dans l'episode de detection ?
        self._lost = 0    # frames d'affilée sans détection du perso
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
        Retourne [(centre_x, centre_y, largeur, kind), ...] ou kind vaut :
        - 'gray'  : marche GRISE sure (A VISER) — froid B>G>R ~(143,153,193) ;
        - 'brown' : marche MARRON qui CASSE (A EVITER) — chaud R>G>B ~(129,105,99)
          (weakboard ; demande utilisateur 2026-12-16).
        Discriminant = ordre des canaux : sol = froid (B max), marron = chaud (R max)."""
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        gray = cv2.inRange(hsv, (0, 0, 110), (180, 70, 255))     # dalles grises
        tan = cv2.inRange(hsv, (10, 60, 90), (35, 200, 230))     # dalles bois (tan)
        m = cv2.bitwise_or(gray, tan)
        m[:160, :] = 0          # HUD du haut
        m[900:, :] = 0          # sol / HUD du bas
        n, lab, st, cent = cv2.connectedComponentsWithStats(m, 8)
        out = []
        for i in range(1, n):
            x, y, w, h, area = st[i]
            if 35 <= w <= 170 and 10 <= h <= 34 and area > 0.5 * w * h:
                mi = (lab == i)
                mean = img[mi].mean(0)          # BGR moyen du blob
                bb, gg, rr = float(mean[0]), float(mean[1]), float(mean[2])
                # Classification STRICTE (user 2026-12-17) : on ne vise QUE les
                # dalles grises froides (palette board : B>G>R, B-R modere,
                # RGB ~(143,153,193) + reflet (191,199,225)).
                # - 'brown' : chaud R max (R>G, R>B+15) -> CASSE, a eviter ;
                # - 'gray'  : froid B max, G entre B et R -> A VISER ;
                # - 'other' : tout le reste (trampoline violet B-G>70, fusee
                #   rouge/orange, decor) -> JAMAIS vise (les bonus = opportuns,
                #   « trop compliqué de faire viser les bonus » — user).
                if rr > gg and rr > bb + 15:
                    kind = "brown"
                elif bb >= gg >= rr - 5 and 12 <= bb - rr <= 100 and bb - gg <= 70:
                    kind = "gray"
                else:
                    kind = "other"
                out.append((float(cent[i][0]), float(y + h // 2), float(w), kind))
        return out

    def detect_char(self, img):
        """Personnage = « petit bonhomme rouge a la lance » (couleur in-game confirmee
        par crop utilisateur 2026-12-16 : RGB ~(190,100,75) rouge brique, silhouette
        verticale). Retourne (x, y, aire) ou None.

        Le masque STRICT isole cette couleur : b<120 ecarte la fleur rose
        (240,128,128), r>145 ecarte les decors rouges sombres (120,24,24). On privi-
        legie le blob le plus proche de la derniere position (continuite temporelle),
        SANS fallback elargi (il verrouillait un decor -> faux sauts -> chute cote).
        Une 2e passe permissive (occlusion) rattrape le perso mal eclaire."""
        h, w = img.shape[:2]
        y0, y1 = 165, 885
        x0 = 15
        sub = img[y0:y1, x0:w - 15]
        b = sub[:, :, 0].astype(np.int16)
        g = sub[:, :, 1].astype(np.int16)
        r = sub[:, :, 2].astype(np.int16)

        def blobs(rmin, rmax, rg, rgmax, rb, bmax, amin, amax, wmin, wmax, hmin, hmax):
            m = (((r > rmin) & (r < rmax) & (r - g > rg) & (r - g < rgmax) & (r - b > rb) & (b < bmax)).astype(np.uint8)) * 255
            n, _l, st, cent = cv2.connectedComponentsWithStats(m, 8)
            out = []
            for i in range(1, n):
                x, y, ww, hh, area = st[i]
                if amin <= area <= amax and wmin <= ww <= wmax and hmin <= hh <= hmax:
                    out.append((x0 + cent[i][0], y0 + cent[i][1], int(area)))
            return out

        # Le perso (« bonhomme rouge a la lance ») change de couleur selon l'animation
        # (confirme par frames live 2026-12-16) : FRAC en l'air/etire (RGB ~184,96,78,
        # 36x45), SOMBRE accroupi/atterrissage (~133,55,51, 32x18). UN SEUL masque
        # couvre les deux et ecarte les confusionneurs :
        #   r>128  ecarte les decors rouges SOMBRES (120,24,24) ;
        #   r<225  ecarte la fleur ROSE (240,128,128) ;
        #   b<115  ecarte la fleur (b=128) ;
        #   r-g>40  ecarte les plateformes tan (138,110,104, r-g=28) ;
        #   r-g<110 ecarte le BOOSTER rouge (fusee, sprite 216,48,24 => r-g=168)
        #     ET son nez in-game (184,66,69 => r-g=118 : verrouillage observe en
        #     live s22-s25 = saut de suivi 326->451px = flips fantomes « bord »).
        #     Perso mesure : r-g 78-99 -> 110 laisse 11px de marge.
        # (Plus de duo strict+permissif : le permissif exigeait last_cx -> deadlock
        #  au demarrage du run -> « ne detecte plus rien ».)
        cands = blobs(128, 225, 40, 110, 45, 115, 120, 3500, 14, 90, 12, 110)

        if not cands:
            # [FIX TEMPLATE PERSO 2026-12-17] Masque couleur aveugle (ex : etat
            # accroupi sombre r~100 < seuil 128) -> rescousse par template
            # apparence (user 2026-12-17 : crops perso etire + accroupi).
            return self._tpl_rescue(img)
        if self.last_cx is None or self.last_cy is None:
            # 1ere detection (nouveau run) : on prend le plus gros blob (= le perso
            # franc etire, plus gros que l'accroupi sombre).
            cands.sort(key=lambda c: -c[2])
            return (round(cands[0][0]), round(cands[0][1]), cands[0][2])
        # Continuite : blob le plus proche de la derniere position (fenetre near).
        # PLUS de fallback « elargi » : il verrouillait un decor lointain -> faux
        # sauts -> chute dans le vide COTE. Si rien de proche => « perdu ».
        near = [c for c in cands
                if abs(c[0] - self.last_cx) < 140 and abs(c[1] - self.last_cy) < 220]
        if near:
            near.sort(key=lambda c: abs(c[0] - self.last_cx) + abs(c[1] - self.last_cy))
            return (round(near[0][0]), round(near[0][1]), near[0][2])
        return None

    def _tpl_rescue(self, img):
        """[FIX TEMPLATE PERSO 2026-12-17] Rescousse quand le masque couleur STRICT
        ne trouve RIEN (cands vide).

        Templates perso fournis par l'utilisateur (refs/templates_tower/perso_etire.png
        22x44 + perso_accroupi.png 22x12, echelle native, crops jeux non-pause) ->
        matchTemplate RESTREINT a la ROI de jeu. Cas valide (frames s37 play_002) :
        etat accroupi sombre (RGB~(100,44,66), r < seuil 128) = masque aveugle,
        template 0.91 a la bonne position.

        NE remplace JAMAIS la detection couleur (appelee uniquement si cands vide) :
        des « doubles paires » perso+fusee apparaissent dans certain frames
        (play_003 : 2 paires identiques a ~120px d'echart = trainees de boost ?) —
        la continuite couleur/arbitre deja, le template seul risquerait de verrouiller
        la mauvaise copie.

        Anti-faux-positifs (v2 apres echec v1 : garde centree 24x24 trop etroite,
        le centre du match est defcale de ~13px du blob) :
        - score >= 0.82 (vrais matchs 0.83-0.92 dont play_026 accroupi 0.826 et
          play_034 0.923 ; MEILLEUR non-perso observe sur 42 frames = 0.735 ;
          leurre barre 0.70-0.72 hors ROI ; scatter 0.5-0.6) ;
        - sanity par COMPTE : >= 60 pixels « brique relachee » (r>90, r-g 35-115,
          b<135) dans la fenetre de match elargie de 8px -> ecarte la fusee
          (r-g 118-168) et le scatter de fond ;
        - position finale = CENTROIDE des pixels brique relachees de la fenetre
          (plus juste que le centre du match, defcale de ~13px)."""
        tpls = [t for t in (self.tpl.get("perso_etire"), self.tpl.get("perso_accroupi"))
                if t is not None]
        if not tpls:
            return None
        y0, y1 = 165, 885
        x0 = 15
        sub = img[y0:y1, x0:img.shape[1] - 15]
        gray = cv2.cvtColor(sub, cv2.COLOR_BGR2GRAY)
        best_s, best_win = 0.0, None   # (score, (loc_x, loc_y, tw, th))
        for t in tpls:
            for s in SCALES:
                tw, th = int(t.shape[1] * s), int(t.shape[0] * s)
                if tw < 8 or th < 8 or tw >= gray.shape[1] or th >= gray.shape[0]:
                    continue
                tt = cv2.resize(t, (tw, th))
                res = cv2.matchTemplate(gray, tt, cv2.TM_CCOEFF_NORMED)
                _mn, mx, _ml, loc = cv2.minMaxLoc(res)
                if mx > best_s:
                    best_s, best_win = float(mx), (loc[0], loc[1], tw, th)
        if best_s < 0.82 or best_win is None:
            return None
        lx, ly, tw, th = best_win
        # fenetre elargie de 8px (bornee ROI)
        ex0, ey0 = max(0, lx - 8), max(0, ly - 8)
        ex1, ey1 = min(sub.shape[1], lx + tw + 8), min(sub.shape[0], ly + th + 8)
        zone = img[y0 + ey0:y0 + ey1, x0 + ex0:x0 + ex1]
        b, g, r = [zone[:, :, i].astype(np.int16) for i in range(3)]
        brick = (r > 90) & (r - g > 35) & (r - g < 115) & (b < 135)
        n_brick = int(brick.sum())
        if n_brick < 60:
            return None   # sanity echouee : pas un perso (fusee, decor, UI)
        # centroide des pixels brique = position snapped du perso
        ys, xs = np.where(brick)
        cx = int(xs.mean()) + x0 + ex0
        cy = int(ys.mean()) + y0 + ey0
        t_now = time.time()
        if t_now - self._last_tpl_log > 3.0:
            self._last_tpl_log = t_now
            self.log(f"  rescue template perso : score={best_s:.2f} -> ({cx},{cy}) "
                     f"({n_brick} px brique)")
        return (cx, cy, n_brick)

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
            self._perdu_done = False   # re-detecte : on peut re-flipper a l'aveugle plus tard
            x, y = char[0], char[1]
            # Blob FIGE : (x,y) identiques sur >= 8 frames (~2.5 s) => ce n'est PAS
            # le perso (auto-saut => y oscille toujours). Verrou sur un objet
            # statique (UI/decor/ecran de chargement apres redemarrage).
            # Reaction : log 1 fois, flips COUPES (inutiles, vx=0), et
            # re-acquisition forcee toutes les 16 frames (plus gros blob).
            if x == self._static_x and y == self._static_y:
                self._static_n += 1
            else:
                self._static_n = 0
            self._static_x, self._static_y = x, y
            fige = self._static_n >= 8
            reacq = fige and (self._static_n % 16 == 0)
            if fige and self._static_n == 8:
                self.log(f"  blob figé en ({x},{y}) >= 8 frames : objet statique "
                         f"(pas le perso) -> flips coupes + re-acquisition")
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
            for cx, py, w, kind in plats:
                if kind != "gray":
                    continue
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
            for cx, py, w, kind in plats:
                if kind != "gray":
                    # User 2026-12-17 : on vise UNIQUEMENT les dalles grises.
                    # brown = casse (ne jamais viser) ; other (trampoline/fusee/
                    # decor) = bonus opportunistes, jamais vises a la place du gris.
                    continue
                # [REVERT 2026-12-16] exclusion des plateformes de la zone de bord (cx<EDGE) :
                # la regle n'a jamais ete testee en conditions reelles (session s21 invalide :
                # le jeu n'etait pas sur le minijeu -> 0 data). A re-evaluer au prochain test.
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
        ag = False   # arrivee sur gris (garde flip) : voir plus bas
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
            if self._flip_lock_side == "G":
                if left_bad and not (x >= self._flip_lock_x + 40
                                     or now - self._flip_lock_t > 2.5):
                    left_bad = False
            elif self._flip_lock_side == "D":
                if right_bad and not (x <= self._flip_lock_x - 40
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
            blocked = False  # [EXPERIENCE s28] garde desactivee (etait: ag and not stuck)
            # pour isoler son effet : s27 (garde ON) moy 14.1 vs s22 (sans) 31.3.
            # 2) TROU : aucune plateforme dans sa colonne -> il va tomber ;
            #    on repart vers la plateforme la plus proche s'il s'en eloigne.
            dx_np = (near_plat - x) if near_plat is not None else 0.0
            trou = ((not col_ok) and near_plat is not None
                    and ((dx_np < 0 and self.vx > 2.0) or (dx_np > 0 and self.vx < -2.0)))
            # 3) s'eloigne de la cible — STRICTE (vx plus fort + zone morte plus
            #    grande) pour ne plus flipper a la moindre oscillation du rebond.
            dx_t = (self.target_x - x) if self.target_x is not None else 0.0
            away = (dx_t < 0 and self.vx > 4.0) or (dx_t > 0 and self.vx < -4.0)

            if edge and not blocked:
                # cooldown 0.80 (etait 0.40) : laisse le temps au toggle de prendre
                # effet avant le prochain clic possible (anti-cancel, voir user s33)
                want, why, cd = True, "bord", 0.80
            # [REMOVED coince 2026-12-17 — user : « le perso ne se coince jamais, il
            # bouge toujours »] Le flip « coince » reagissait a des artefacts de
            # detection (chute a x fige / re-acquisition apres occlusion), pas a un vrai
            # blocage -> flips nuisibles (5 morts precoces sur 7 en s29). Branche retiree.
            elif trou and abs(dx_np) > 20 and not blocked:
                # 0.60 (etait 0.20) : anti-cancel — pas de clic avant que le precedent
                # ait pris effet (toggle) ; cf. bord plus haut
                want, why, cd = True, "trou", 0.60
            elif away and abs(dx_t) > 55 and not blocked:
                want, why, cd = True, "eloigne", 0.80
        elif ((not fresh) and self.target_x is not None and not self._perdu_done
                and 5 <= self._lost <= 9):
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
            self.log(f"  dbg plats={len(plats)} cible={tgt} perso={per} vx={self.vx:+.1f} "
                     f"col={'OK' if col_ok else 'TROU'} plus_proche={npl} "
                     f"stuck={self._stuck} lost={self._lost} ag={'1' if ag else '0'}"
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