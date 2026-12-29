#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""togbase — socle du bot Sanctuaire (Tower of God: New World).

Utilitaires partages avec sanctuary.py :
- capture de la fenetre du jeu (mss) et templates OpenCV (match par ROI),
- OCR RapidOCR pour lire le HUD (endurance, potions, compteurs) et les ecrans inconnus,
- clics et touches simules (pyautogui si le script tourne en admin, sinon via l'agent admin),
- resolution des rencontres/combats/victoires (resolve_combat) et des ecrans inconnus.

La logique du bot (carte fixe, BFS, boss en dernier, deplacements verifies) est dans sanctuary.py.
"""
from __future__ import annotations

import ctypes
import random
import re
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(ROOT / "tools"))

from tog_state import capture, click_client as _agent_click, key_client as _agent_key, client_origin, norm  # noqa: E402
from focus_window import focus, get_foreground, get_foreground_hwnd  # noqa: E402

# ----------------------------------------------------------------------------
# Config
# ----------------------------------------------------------------------------
THR = 0.70
SETTLE = 1.00          # attente apres un appui ; le HUD peut avoir 0.2-0.4s de retard : move_verified
                       # (0.80 -> 1.00 le 29/12/2026 : bot juge trop rapide, marge de securite en plus)
                       # fait une 2e lecture de grace avant de conclure que l'appui est perdu (retry).

# [HUMAN 2026-12-17 — user : « on veut de l'aleatoire de partout »] Humanisation des
# clics : position (+-CLICK_JITTER px par axe) et duree du deplacement souris tirees au
# hasard a chaque clic — un humain ne reclique jamais le meme pixel. S'applique aux
# DEUX branches (pyautogui admin + agent eleve). Sans risque : les cibles UI font >= 20 px.
# NB : THR (seuil de DETECTION) volontairement PAS randomise — le jeu ne le voit jamais
# (aucun benefit anti-detection) et un seuil fluctuant ferait flapper la detection
# (meme screen detecte un coup, manque le coup d'apres) — decision discutee avec user.
CLICK_JITTER = 3.0                     # px, par axe
CLICK_MOVE_LO, CLICK_MOVE_HI = 0.08, 0.14   # s, duree du moveTo


def jit(t: float, down: float = 0.10, up: float = 0.15) -> float:
    """Temporisation aleatoire asymetrique : t dans [t*(1-down), t*(1+up)].

    Defaut -10 % / +15 % : borne en bas (un wait trop court peut lire le HUD
    avant sa mise a jour, retard 0.2-0.4 s), plus grande en haut (attendre un
    peu plus ne casse rien). But : que les actions ne tombent jamais pile aux
    memes instants. Ne PAS utiliser pour les durees fonctionnelles (hold d'une
    touche = 1 case parcourue, cf. key()).
    """
    return t * (1.0 + random.uniform(-down, up))


# Duree d'appui clavier (s) : tiree au hasard a chaque appui (user 2026-12-17).
# Invariant prouve : appui effectif (hold + PAUSE 0.02) = 0.12s -> 1 case ;
# 0.2s observes -> 2 cases. Bande [0.08, 0.12] => effectif [0.10, 0.14] :
# encadre la valeur proute, tres sous le seuil des 2 cases.
# Si « DEUX cases parcourues » / desync de distance dans les logs -> baisser HOLD_HI.
# Si retries « pas non effectue » augmentent -> remonter HOLD_LO.
HOLD_LO, HOLD_HI = 0.08, 0.12


def hold_jit() -> float:
    """Duree d'appui clavier aleatoire dans [HOLD_LO, HOLD_HI] secondes."""
    return random.uniform(HOLD_LO, HOLD_HI)
# Zones de recherche (x0, y0, x1, y1) des templates a position fixe dans la fenetre 558x992 :
# cherche dans un petit ROI au lieu de toute l'image (matchTemplate ~3-10x plus rapide).
ROIS = {
    "marker_map_title": (0, 0, 280, 110),
    "btn_passer": (380, 0, 558, 120),
    "btn_resultats_rapides": (40, 840, 450, 992),
    "marker_appuyez_fermer": (120, 380, 450, 992),
}
MOVE_DIFF = 12.0        # % de pixels changes (zone centrale) => deplacement
CTX = (180, 900, 20, 540)  # y0,y1,x0,x1 zone de jeu pour le diff
KEYS = {"up": "z", "down": "s", "left": "q", "right": "d"}
DIRV = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
COUNTER_TARGETS = (50, 45, 1, 20, 3)
SCALES = (0.85, 0.95, 1.0, 1.05, 1.15)
GW, GH = 24, 54          # dimensions de la carte
REF = ROOT / "refs"
TPL_DIR = REF / "templates"
LOG_FILE = REF / "bot.log"
UNKNOWN_DIR = REF / "unknown"
UNKNOWN_DIR.mkdir(parents=True, exist_ok=True)

TPL_NAMES = ("marker_appuyez_fermer", "btn_resultats_rapides", "marker_victoire", "marker_map_title",
             "marker_potion_endurance", "btn_utiliser", "btn_fermer", "btn_back_arrow",
             "marker_quit_dialog", "btn_annuler", "btn_passer")


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ADMIN = is_admin()


def _imread_u(p: Path):
    return cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)


def load_templates():
    out = {}
    for n in TPL_NAMES:
        p = TPL_DIR / f"{n}.png"
        if not p.exists():
            raise FileNotFoundError(p)
        out[n] = cv2.cvtColor(_imread_u(p), cv2.COLOR_BGR2GRAY)
    return out


class Bot:
    def __init__(self, args):
        self.args = args
        self.tpl = load_templates()
        self.ocr = None
        self.steps = 0
        self.counters = None
        self.stamina = None
        self.potions = None
        self._tpl_cache = {}
        if ADMIN:
            try:
                import pyautogui
                pyautogui.PAUSE = 0.02   # sinon pause par defaut 0.1s apres keyDown => hold effectif 0.2s => 2 cases par appui !
            except Exception:
                pass

    # ------------------------------------------------------------------ log
    def log(self, msg: str):
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        try:
            print(line, flush=True)
        except Exception:
            pass
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

    def _ensure_focus(self):
        h, _, _, _, _ = client_origin()
        fg = get_foreground_hwnd()
        if fg != h:
            focus(h)
            time.sleep(jit(0.15))

    def key(self, k: str, hold: float | None = None):
        # hold=None (defaut) : duree tiree au hasard dans la bande sure
        # [HOLD_LO, HOLD_HI] (cf. hold_jit). Un hold explicite (touches de
        # popup) reste fixe.
        if hold is None:
            hold = hold_jit()
        self._ensure_focus()
        if ADMIN:
            import pyautogui
            pyautogui.keyDown(k)
            time.sleep(hold)
            pyautogui.keyUp(k)
        else:
            _agent_key(k, hold)

    def click(self, bx: float, by: float):
        # [HUMAN 2026-12-17] jitter AVANT le branchement : les deux voies
        # (pyautogui / agent eleve) recoivent la position aleatoire.
        bx += random.uniform(-CLICK_JITTER, CLICK_JITTER)
        by += random.uniform(-CLICK_JITTER, CLICK_JITTER)
        self._ensure_focus()
        if ADMIN:
            import pyautogui
            _, x, y, _, _ = client_origin()
            pyautogui.moveTo(int(x + bx), int(y + by),
                             duration=random.uniform(CLICK_MOVE_LO, CLICK_MOVE_HI))
            time.sleep(random.uniform(0.04, 0.08))
            pyautogui.click()
        else:
            _agent_click(bx, by)

    # ------------------------------------------------------------ vision
    def match(self, img, name, thr=THR):
        g = self._tpl_cache.get(id(img))
        if g is None:
            g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            self._tpl_cache = {id(img): g}
        tg0 = self.tpl[name]
        roi = ROIS.get(name)
        if roi is not None:
            x0, y0, x1, y1 = roi
            gs = g[y0:y1, x0:x1]
        else:
            x0 = y0 = 0
            gs = g
        fh, fw = gs.shape
        best = (-1.0, 0, 0)
        for s in SCALES:
            tw, th = int(tg0.shape[1] * s), int(tg0.shape[0] * s)
            if tw < 8 or th < 8 or tw > fw or th > fh:
                continue
            tg = cv2.resize(tg0, (tw, th))
            res = cv2.matchTemplate(gs, tg, cv2.TM_CCOEFF_NORMED)
            _, mx, _, ml = cv2.minMaxLoc(res)
            if mx > best[0]:
                best = (float(mx), ml[0] + tw // 2 + x0, ml[1] + th // 2 + y0)
        return best

    def is_encounter(self, img):
        return self.match(img, "marker_appuyez_fermer")[0] >= THR

    def is_battle(self, img):
        return self.match(img, "btn_resultats_rapides")[0] >= THR

    def is_victory(self, img):
        return self.match(img, "marker_victoire")[0] >= THR

    def is_refill(self, img):
        return self.match(img, "marker_potion_endurance")[0] >= 0.80

    def is_quit_dialog(self, img):
        return self.match(img, "marker_quit_dialog")[0] >= 0.75

    def is_passer(self, img):
        return self.match(img, "btn_passer")[0] >= 0.75

    def is_map(self, img):
        # attention : le dialogue "quitter le Sanctuaire" laisse voir le titre derrière (score 0.92)
        if self.is_quit_dialog(img):
            return False
        if self.match(img, "marker_map_title")[0] >= 0.68:
            return True
        # Repli (MAJ 28/12) : la banniere d'evenement peut passer sur le titre "Sanctuaire" et faire
        # chuter le marqueur sous le seuil (observe 0.38) alors qu'on est toujours sur la carte.
        # Les compteurs d'herbe (HUD bas, denominateurs 50/45/1/20/3) ne sont lisibles que sur la
        # carte : s'ils sont la, c'est la carte. Evite un "ecran inconnu" factice -> clic centre ->
        # le perso est derange -> la position suivie par deltas derive -> arret du garde-fou distance.
        cnt = self.read_counters(img)
        return bool(cnt) and len(cnt) >= 4

    def is_combat_screen(self, img):
        return self.is_battle(img) or self.is_victory(img) or self.is_encounter(img) or self.is_passer(img)

    # --------------------------------------------------------------- OCR
    def _ocr(self, im):
        if self.ocr is None:
            from rapidocr_onnxruntime import RapidOCR
            self.ocr = RapidOCR()
        res, _ = self.ocr(im)
        return [(b, t, s) for b, t, s in (res or []) if s > 0.35]

    def read_top(self, img):
        """Retourne (stamina, potions)."""
        crop = img[125:185, 180:470]
        big = cv2.resize(crop, None, fx=2.5, fy=2.5, interpolation=cv2.INTER_CUBIC)
        stam = pot = None
        for b, t, s in self._ocr(big):
            m = re.search(r"(\d+)\s*/\s*30", t)
            if m:
                stam = int(m.group(1))
            m = re.search(r"[x×]\s*(\d+)", t, re.I)
            if m:
                pot = int(m.group(1))
        return stam, pot

    def read_counters(self, img):
        best = []
        for (y0, fx) in ((938, 2.5), (946, 2.4), (940, 2.8), (950, 2.6)):
            crop = img[y0:992, :]
            big = cv2.resize(crop, None, fx=fx, fy=fx, interpolation=cv2.INTER_CUBIC)
            items = []
            for b, t, s in self._ocr(big):
                m = re.search(r"(\d+)\s*/\s*(\d+)", t)
                if m and int(m.group(2)) in COUNTER_TARGETS:
                    cx = sum(p[0] for p in b) / 4
                    items.append((cx, f"{m.group(1)}/{m.group(2)}"))
            items.sort()
            res = [v for _, v in items]
            if len(res) > len(best):
                best = res
            if len(best) >= 5:
                break
        return best

    def read_hud(self, img=None):
        img = capture() if img is None else img
        stam, pot = self.read_top(img)
        cnt = self.read_counters(img)
        if stam is not None:
            self.stamina = stam
        if pot is not None:
            self.potions = pot
        if len(cnt) >= 4:
            self.counters = cnt
        return self.stamina, self.stamina, self.potions, self.counters

    def counters_full(self):
        c = self.counters or []
        if len(c) < 5:
            return False
        return all(int(x.split("/")[0]) == int(x.split("/")[1]) for x in c)

    # ---------------------------------------------------------- combat
    def _save_diag(self, img, name):
        ts = time.strftime("%H%M%S")
        p = UNKNOWN_DIR / f"{name}_{ts}.png"
        try:
            cv2.imencode(".png", img)[1].tofile(str(p))
        except Exception:
            return None
        return p

    def dismiss_quit_dialog(self):
        img = capture()
        sc, cx, cy = self.match(img, "btn_annuler")
        if sc >= 0.70:
            self.log(f"  dialogue 'quitter le Sanctuaire' -> clic Annuler @({cx},{cy})")
            self.click(cx, cy)
        else:
            self.log("  dialogue quitter -> clic Annuler (fallback 170,596)")
            self.click(170, 596)
        time.sleep(jit(0.9))
        return capture()

    def resolve_combat(self, img=None, timeout=180):
        """Résout popup rencontre / écran de combat / victoire jusqu'au retour carte."""
        t0 = time.time()
        tries = {}
        while time.time() - t0 < timeout:
            if img is None:
                img = capture()
            if self.is_quit_dialog(img):
                img = self.dismiss_quit_dialog()
                continue
            if self.is_passer(img):
                sc, cx, cy = self.match(img, "btn_passer")
                self.log(f"  combat: écran dialogue -> clic 'Passer' @({cx},{cy}) score={sc:.2f}")
                self.click(cx, cy)
                time.sleep(jit(1.2))
                img = None
                continue
            if self.is_battle(img):
                sc, cx, cy = self.match(img, "btn_resultats_rapides")
                self.log(f"  combat: clic 'Resultats rapides' @({cx},{cy}) score={sc:.2f}")
                self.click(cx, cy)
                time.sleep(jit(1.6))
                img = None
                continue
            if self.is_victory(img):
                n = tries.get("victory", 0) + 1
                tries["victory"] = n
                sc, cx, cy = self.match(img, "btn_back_arrow")
                if sc >= 0.75:
                    self.log(f"  combat: victoire -> clic flèche retour @({cx},{cy}) score={sc:.2f}")
                    self.click(cx, cy)
                    time.sleep(jit(1.1))
                    img = None
                    continue
                p = self._save_diag(img, f"victory_variant_{n}")
                blocks = self._ocr(img)
                joined = " | ".join(t for _, t, s in blocks)
                self.log(f"  combat: écran victoire sans flèche (essai {n}, {p.name if p else '?'}): {joined[:300]}")
                clicked = False
                for b, t, s in blocks:
                    tt = norm(t)
                    if any(k in tt for k in ("passer", "continuer", "confirmer", "fermer", "ok", "valider", "appuyez", "recevoir", "recuperer")):
                        cx2 = sum(q[0] for q in b) / 4
                        cy2 = sum(q[1] for q in b) / 4
                        self.log(f"    -> clic '{t}' @({cx2:.0f},{cy2:.0f})")
                        self.click(cx2, cy2)
                        clicked = True
                        break
                if not clicked:
                    if n <= 2:
                        self.log("    -> aucun bouton texte, clic centre")
                        h, x, y, w, hh = client_origin()
                        self.click(w / 2, hh / 2)
                    else:
                        time.sleep(jit(0.9))
                time.sleep(jit(1.3))
                img = None
                if n >= 8:
                    raise RuntimeError("écran victoire bloqué (variante non gérée)")
                continue
            if self.is_encounter(img):
                n = tries.get("encounter", 0) + 1
                tries["encounter"] = n
                sc, cx, cy = self.match(img, "marker_appuyez_fermer")
                if n <= 3 or n % 5 == 0:
                    self.log(f"  combat: clic 'Appuyez pour fermer' @({cx},{cy}) score={sc:.2f} (essai {n})")
                if n in (4, 8, 12, 16, 24, 29):
                    self._save_diag(img, f"encounter_essai{n}")
                if n >= 8 and n % 4 == 0:
                    # le clic sur le texte ne ferme pas ce popup : alternatives (touche, centre, Entree)
                    alt = {8: "space", 12: "center", 16: "enter", 20: "space", 24: "esc"}.get(n, "space")
                    if alt == "center":
                        h, x, y, w, hh = client_origin()
                        self.log(f"    -> popup résiste : clic centre ({int(w/2)},{int(hh/2)})")
                        self.click(w / 2, hh / 2)
                    else:
                        self.log(f"    -> popup résiste : touche '{alt}'")
                        self.key(alt, 0.12)
                    time.sleep(jit(1.0))
                    img = None
                    if n >= 30:
                        raise RuntimeError("popup rencontre bloqué (30 essais)")
                    continue
                self.click(cx, cy)
                time.sleep(jit(1.0))
                img = None
                if n >= 30:
                    raise RuntimeError("popup rencontre bloqué (30 essais)")
                continue
            if self.is_map(img):
                return True
            if self.is_refill(img):
                sc, cx, cy = self.match(img, "btn_fermer")
                if sc >= THR:
                    self.log(f"  popup recharge inattendu -> Fermer @({cx},{cy})")
                    self.click(cx, cy)
                    time.sleep(jit(0.8))
                    img = None
                    continue
            time.sleep(jit(0.45))
            img = capture()
            if self.is_map(img):
                return True
        raise TimeoutError("resolve_combat timeout")

    # ---------------------------------------------------- écrans inconnus
    def handle_unknown(self, img):
        ts = time.strftime("%H%M%S")
        p = UNKNOWN_DIR / f"unknown_{ts}.png"
        cv2.imencode(".png", img)[1].tofile(str(p))
        blocks = self._ocr(img)
        joined = " | ".join(t for _, t, s in blocks)
        self.log(f"  ECRAN INCONNU ({p.name}): {joined[:400]}")
        for attempt in range(8):
            if self.is_quit_dialog(img):
                img = self.dismiss_quit_dialog()
                if self.is_map(img):
                    return img
                continue
            if self.is_passer(img):
                sc, cx, cy = self.match(img, "btn_passer")
                self.log(f"  inconnu: clic 'Passer' @({cx},{cy}) score={sc:.2f}")
                self.click(cx, cy)
            else:
                blocks = self._ocr(img)
                txt_blocks = [{"t": t, "cx": sum(q[0] for q in b) / 4, "cy": sum(q[1] for q in b) / 4} for b, t, s in blocks]
                target = None
                for kw in ("passer", "appuyez", "fermer", "continuer", "confirmer", "valider", "recuperer", "utiliser", "ouvrir", "ok"):
                    for b in txt_blocks:
                        if kw in norm(b["t"]):
                            target = b
                            break
                    if target:
                        break
                if target:
                    self.log(f"  inconnu: clic '{target['t']}' @({target['cx']:.0f},{target['cy']:.0f})")
                    self.click(target["cx"], target["cy"])
                else:
                    self.log("  inconnu: clic centre")
                    h, x, y, w, hh = client_origin()
                    self.click(w / 2, hh / 2)
            time.sleep(jit(1.3))
            img = capture()
            if self.is_combat_screen(img):
                self.resolve_combat(img)
                img = capture()
                if self.is_map(img):
                    return img
            if self.is_map(img):
                return img
        raise RuntimeError("écran inconnu non résolu")

    # ---------------------------------------------------------- ecrans / diff
    def dm(self, a, b):
        y0, y1, x0, x1 = CTX
        d = np.abs(a[y0:y1, x0:x1].astype(np.int16) - b[y0:y1, x0:x1].astype(np.int16)).mean(axis=2)
        return float((d > 15).mean() * 100)

    def ensure_map(self):
        img = capture()
        if self.is_combat_screen(img):
            self.resolve_combat(img)
            img = capture()
        if not self.is_map(img):
            img = self.handle_unknown(img)
        return img
