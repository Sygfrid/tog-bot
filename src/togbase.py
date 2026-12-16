#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bot Sanctuaire — Tower of God: New World.

Exploration automatique du plateau par DFS en coordonnées relatives :
- lit l'écran (capture mss + templates + OCR),
- se déplace avec ZQSD (1 appui = 1 case), détecte déplacement/blocage par diff d'image,
- gère les rencontres/combats (templates) et les écrans inconnus (OCR),
- recharge l'endurance avec les potions (+ puis Utiliser),
- s'arrête quand tous les compteurs du bas sont au maximum.

Entrées clavier/souris : directement (pyautogui) si le script tourne en admin,
sinon via l'agent admin (tools/admin_agent.py, socket 127.0.0.1:50557).
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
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
USE_LOCALIZE = False   # localisation sur carte fixe desactivee (non fiable)
THR = 0.70
SETTLE = 0.80          # attente apres un appui (avant 1.25s) ; le HUD peut avoir 0.2-0.4s de retard : move_verified
                       # fait une 2e lecture de grace avant de conclure que l'appui est perdu (retry).
# Zones de recherche (x0, y0, x1, y1) des templates a position fixe dans la fenetre 558x992 :
# cherche dans un petit ROI au lieu de toute l'image (matchTemplate ~3-10x plus rapide).
ROIS = {
    "marker_map_title": (0, 0, 280, 110),
    "btn_passer": (380, 0, 558, 120),
    "btn_resultats_rapides": (40, 840, 450, 992),
    "marker_appuyez_fermer": (120, 380, 450, 992),
}
MOVE_DIFF = 12.0        # % de pixels changés (zone centrale) => déplacement
CTX = (180, 900, 20, 540)  # y0,y1,x0,x1 zone de jeu pour le diff
KEYS = {"up": "z", "down": "s", "left": "q", "right": "d"}
DIRV = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
OPP = {"up": "down", "down": "up", "left": "right", "right": "left"}
DIR_ORDER = ["right", "down", "left", "up"]
COUNTER_TARGETS = (50, 45, 1, 20, 3)
SCALES = (0.85, 0.95, 1.0, 1.05, 1.15)
REF = ROOT / "refs"
TPL_DIR = REF / "templates"
STATE_FILE = REF / "bot_state.json"
LOG_FILE = REF / "bot.log"
UNKNOWN_DIR = REF / "unknown"
UNKNOWN_DIR.mkdir(parents=True, exist_ok=True)

TPL_NAMES = ("marker_appuyez_fermer", "btn_resultats_rapides", "marker_victoire", "marker_map_title",
             "marker_potion_endurance", "btn_utiliser", "btn_fermer", "btn_back_arrow",
             "marker_quit_dialog", "btn_annuler", "btn_passer")

# --- carte fixe (JSON client validé 100% contre les scènes Unity) ---
GW, GH = 24, 54
MAPFILE = REF / "sanctuary_textassets" / "fd74c42e74501d33253a68a3c81515fd__Sanctuary_Map_Client_01.bin"
GR = {"up": (-1, 0), "down": (1, 0), "left": (0, -1), "right": (0, 1)}
ORIENTS = []
for _fx in (1, -1):
    for _fy in (1, -1):
        for _swap in (False, True):
            _o = {}
            for _k, (_dr, _dc) in GR.items():
                if _swap:
                    _dr, _dc = _dc, _dr
                _o[_k] = (_dr * _fy, _dc * _fx)
            ORIENTS.append(_o)
FIXED = None


def fixed_walk():
    global FIXED
    if FIXED is None:
        j = json.loads(MAPFILE.read_text(encoding="utf-8-sig"))
        FIXED = {i: bool(j[str(i)]["walkable"]) for i in range(1, GW * GH + 1)}
    return FIXED


def is_walk_rc(r, c):
    if 0 <= r < GH and 0 <= c < GW:
        return fixed_walk().get(r * GW + c + 1, False)
    return False


def fneighbors(n):
    r, c = divmod(n - 1, GW)
    out = []
    for dr, dc in GR.values():
        nr, nc = r + dr, c + dc
        if is_walk_rc(nr, nc):
            out.append(nr * GW + nc + 1)
    return out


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
        self.known = {}      # (x,y) -> 'visited' | 'wall'
        self.cur = (0, 0)
        self.path = []       # directions depuis (0,0) jusqu'à cur
        self.start_time = time.time()
        self.last_img = None
        self._tpl_cache = {}
        self.wall_v2 = False
        if ADMIN:
            try:
                import pyautogui
                pyautogui.PAUSE = 0.02   # sinon pause par defaut 0.1s apres keyDown => hold effectif 0.2s => 2 cases par appui !
            except Exception:
                pass
        self.mode = "dfs"          # 'dfs' (coordonnées relatives) -> 'route' (itinéraire sur la carte fixe)
        self.loc_candidate = None
        self.loc_confirm = 0
        self.refuted = set()
        self.loc = None            # (oi, r0, c0) : orientation + position de (0,0) relatif sur la carte fixe
        self.abs_cur = None        # nœud absolu courant (1..GW*GH) en mode route
        self.route = []            # nœuds absolus restants à parcourir (mode route)
        self.visited_abs = []      # nœuds absolus déjà visités (mode route)
        if args.resume and STATE_FILE.exists():
            d = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            self.known = {tuple(map(int, k.split(","))): v for k, v in d["known"].items()}
            self.cur = tuple(d["cur"])
            self.path = list(d["path"])
            self.counters = d.get("counters")
            self.stamina = d.get("stamina")
            self.potions = d.get("potions")
            self.steps = d.get("steps", 0)
            self.wall_v2 = bool(d.get("wall_v2", False))
            self.mode = d.get("mode", "dfs")
            self.loc = tuple(d["loc"]) if d.get("loc") else None
            self.abs_cur = d.get("abs_cur")
            self.route = list(d.get("route", []))
            self.visited_abs = list(d.get("visited_abs", []))
            if not self.wall_v2:
                # anciens murs éventuellement faux (1 seul appui avant le double-appui de confirmation) :
                # on les repasse en 'wall?' pour les re-tester une fois.
                self.known = {k: ("wall?" if v == "wall" else v) for k, v in self.known.items()}
                self.wall_v2 = True
                self.log("migration: anciens murs -> 'wall?' (re-test une fois)")
            self.log(f"REPRISE: cur={self.cur} path={len(self.path)} connu={len(self.known)} steps={self.steps} counters={self.counters}")
        else:
            self.known[(0, 0)] = "visited"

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

    def save_state(self):
        d = {"known": {f"{k[0]},{k[1]}": v for k, v in self.known.items()}, "cur": list(self.cur),
             "path": self.path, "counters": self.counters, "stamina": self.stamina, "potions": self.potions,
             "steps": self.steps, "wall_v2": True, "mode": self.mode, "loc": list(self.loc) if self.loc else None,
             "abs_cur": self.abs_cur, "route": self.route, "visited_abs": self.visited_abs}
        STATE_FILE.write_text(json.dumps(d), encoding="utf-8")

    # --------------------------------------------------------------- input
    def _ensure_focus(self):
        h, _, _, _, _ = client_origin()
        fg = get_foreground_hwnd()
        if fg != h:
            focus(h)
            time.sleep(0.15)

    def key(self, k: str, hold: float = 0.10):
        self._ensure_focus()
        if ADMIN:
            import pyautogui
            pyautogui.keyDown(k)
            time.sleep(hold)
            pyautogui.keyUp(k)
        else:
            _agent_key(k, hold)

    def click(self, bx: float, by: float):
        self._ensure_focus()
        if ADMIN:
            import pyautogui
            _, x, y, _, _ = client_origin()
            pyautogui.moveTo(int(x + bx), int(y + by), duration=0.1)
            time.sleep(0.05)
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
        return self.match(img, "marker_map_title")[0] >= 0.68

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
        time.sleep(0.9)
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
                time.sleep(1.2)
                img = None
                continue
            if self.is_battle(img):
                sc, cx, cy = self.match(img, "btn_resultats_rapides")
                self.log(f"  combat: clic 'Resultats rapides' @({cx},{cy}) score={sc:.2f}")
                self.click(cx, cy)
                time.sleep(1.6)
                img = None
                continue
            if self.is_victory(img):
                n = tries.get("victory", 0) + 1
                tries["victory"] = n
                sc, cx, cy = self.match(img, "btn_back_arrow")
                if sc >= 0.75:
                    self.log(f"  combat: victoire -> clic flèche retour @({cx},{cy}) score={sc:.2f}")
                    self.click(cx, cy)
                    time.sleep(1.1)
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
                        time.sleep(0.9)
                time.sleep(1.3)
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
                    time.sleep(1.0)
                    img = None
                    if n >= 30:
                        raise RuntimeError("popup rencontre bloqué (30 essais)")
                    continue
                self.click(cx, cy)
                time.sleep(1.0)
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
                    time.sleep(0.8)
                    img = None
                    continue
            time.sleep(0.45)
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
            time.sleep(1.3)
            img = capture()
            if self.is_combat_screen(img):
                self.resolve_combat(img)
                img = capture()
                if self.is_map(img):
                    return img
            if self.is_map(img):
                return img
        raise RuntimeError("écran inconnu non résolu")

    # ---------------------------------------------------------- recharge
    def refill(self, target=30):
        """Utilise des potions (+ puis Utiliser) jusqu'à stamina >= target ou plus de potions."""
        self.log(f"  recharge endurance: {self.stamina} -> {target} (potions={self.potions})")
        guard = 0
        while guard < 60:
            guard += 1
            if self.stamina is None or self.potions is None:
                img = capture()
                self.read_hud(img)
            if self.stamina is not None and self.stamina >= target:
                return True
            if self.potions is not None and self.potions <= 0:
                self.log("  plus de potions !")
                return False
            self.click(448, 151)  # bouton +
            time.sleep(0.9)
            img = capture()
            if not self.is_refill(img):
                self.log("  popup de recharge non détectée")
                return False
            sc, cx, cy = self.match(img, "btn_utiliser")
            if sc < THR:
                self.log("  bouton Utiliser introuvable")
                return False
            self.click(cx, cy)
            time.sleep(1.0)
            img = capture()
            if not self.is_map(img):
                if self.is_combat_screen(img):
                    self.resolve_combat(img)
                else:
                    img = self.handle_unknown(img)
                img = capture()
            stam, pot = self.read_top(img)
            if stam is not None:
                self.stamina = stam
            if pot is not None:
                self.potions = pot
            self.log(f"  potion utilisée -> stamina={self.stamina} potions={self.potions}")
        return self.stamina is not None and self.stamina >= target

    # ---------------------------------------------------------- exploration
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

    def _try_step(self, before, d, verbose=True):
        """Appuie sur la touche d et analyse. Retourne (moved, combat, img_apres, diff)."""
        self.key(KEYS[d])
        time.sleep(SETTLE)
        img = capture()
        if self.is_quit_dialog(img):
            img = self.dismiss_quit_dialog()
        if self.is_combat_screen(img):
            self.log(f"    pas {d}: combat déclenché (diff={self.dm(before, img):.1f}%)")
            self.resolve_combat(img)
            img = capture()
            if not self.is_map(img):
                img = self.handle_unknown(img)
            return True, True, img, 100.0
        if not self.is_map(img):
            self.log(f"    après pas {d}: écran non-carte inattendu")
            dd = self.dm(before, img)
            img = self.handle_unknown(img)
            moved = self.dm(before, img) > MOVE_DIFF
            return moved, False, img, dd
        diff = self.dm(before, img)
        if 8.0 < diff <= 16.0:
            # zone grise : on attend un peu et on reconfirme
            time.sleep(0.5)
            img2 = capture()
            if self.is_combat_screen(img2):
                self.log(f"    pas {d}: combat déclenché (2e capture)")
                self.resolve_combat(img2)
                img2 = capture()
                if not self.is_map(img2):
                    img2 = self.handle_unknown(img2)
                return True, True, img2, 100.0
            diff = self.dm(before, img2)
            img = img2
        if verbose:
            self.log(f"    pas {d}: diff={diff:.1f}% -> {'DEPLACE' if diff > MOVE_DIFF else 'bloque?'}")
        return diff > MOVE_DIFF, False, img, diff

    def do_move(self, d, verbose=True):
        """Un pas dans la direction écran d, avec confirmation d'un blocage par un 2e appui.
        Retourne (moved, combat, img_apres, diff)."""
        before = capture()
        moved, combat, img, diff = self._try_step(before, d, verbose)
        if moved or combat:
            return moved, combat, img, diff
        # Blocage suspecté : un appui a pu être perdu/retardé -> on confirme avec un 2e appui.
        time.sleep(0.2)
        moved2, combat2, img2, diff2 = self._try_step(img, d, verbose=False)
        if verbose:
            if moved2 or combat2:
                self.log(f"    pas {d}: 2e appui -> DEPLACE (le 1er avait ete perdu) diff={diff2:.1f}%")
            else:
                self.log(f"    pas {d}: 2e appui -> bloque confirme (diff={diff2:.1f}%)")
        if moved2 or combat2:
            return moved2, combat2, img2, diff2
        return False, False, img2, diff2

    # ---------------------------------------------- carte fixe : localisation & itinéraire
    def try_localize(self):
        """Aligne la carte relative (self.known) sur la carte fixe. Accepte après confirmation."""
        if self.mode == "route":
            return True
        nv = sum(1 for v in self.known.values() if v == "visited")
        nw = sum(1 for v in self.known.values() if v.startswith("wall"))
        if nv < 15 or nw < 8:
            return False
        known = self.known
        sols = []
        for oi, o in enumerate(ORIENTS):
            rx = o["right"]
            dy = o["down"]
            items = [(x * rx[0] + y * dy[0], x * rx[1] + y * dy[1], v) for (x, y), v in known.items()]
            for r0 in range(GH):
                for c0 in range(GW):
                    bad = 0
                    for dr, dc, v in items:
                        w = is_walk_rc(r0 + dr, c0 + dc)
                        if v == "visited":
                            if not w:
                                bad = 1
                                break
                        else:
                            if w:
                                bad = 1
                                break
                    if bad == 0:
                        if (oi, r0, c0) in self.refuted:
                            continue
                        x, y = self.cur
                        rc = (r0 + x * rx[0] + y * dy[0], c0 + x * rx[1] + y * dy[1])
                        sols.append((oi, r0, c0, rc))
        if len(sols) != 1:
            self.loc_candidate = None
            self.loc_confirm = 0
            return False
        oi, r0, c0, (r, c) = sols[0]
        cand = (oi, r0, c0)
        if self.loc_candidate == cand:
            self.loc_confirm += 1
        else:
            self.loc_candidate = cand
            self.loc_confirm = 1
            self.log(f"  [loc] candidat unique (a confirmer) ori#{oi} r0={r0} c0={c0} ; abs_cur={r*GW+c+1} ; visited={nv} walls={nw}")
            return False
        if self.loc_confirm < 2:
            return False
        o = ORIENTS[oi]
        rx = o["right"]
        dy = o["down"]
        vis_abs = set()
        for (xx, yy), v in known.items():
            if v == "visited":
                rr = r0 + xx * rx[0] + yy * dy[0]
                cc = c0 + xx * rx[1] + yy * dy[1]
                if 0 <= rr < GH and 0 <= cc < GW:
                    vis_abs.add(rr * GW + cc + 1)
        self.mode = "route"
        self.loc = (oi, [r0, c0])
        self.abs_cur = r * GW + c + 1
        self.visited_abs = sorted(vis_abs)
        self.log(f"  >>> LOCALISE (confirme) ! orientation#{oi} {o} ; abs_cur={self.abs_cur} (r={r},c={c}) ; visites_abs={len(vis_abs)}")
        self.build_route()
        self.save_state()
        return True

    def build_route(self):
        """Itinéraire glouton couvrant toutes les cases marchables non visitées depuis abs_cur."""
        from collections import deque
        walk = fixed_walk()
        allw = {i for i, w in walk.items() if w}
        todo = allw - set(self.visited_abs) - {self.abs_cur}
        cur = self.abs_cur
        route = []
        while todo:
            prev = {cur: None}
            q = deque([cur])
            found = None
            while q:
                u = q.popleft()
                if u in todo and u != cur:
                    found = u
                    break
                for v in fneighbors(u):
                    if v not in prev:
                        prev[v] = u
                        q.append(v)
            if found is None:
                self.log(f"  build_route: {len(todo)} cases inaccessibles restantes")
                break
            path = []
            u = found
            while u is not None:
                path.append(u)
                u = prev[u]
            path.reverse()
            route.extend(path[1:])
            for pp in path:
                todo.discard(pp)
            cur = found
        self.route = route
        self.log(f"  itineraire planifie : {len(route)} pas ; cases marchables={len(allw)} ; deja visitees={len(self.visited_abs)}")

    def plan_dir(self, nxt):
        oi, _ = self.loc
        o = ORIENTS[oi]
        r, c = divmod(self.abs_cur - 1, GW)
        r2, c2 = divmod(nxt - 1, GW)
        dr, dc = r2 - r, c2 - c
        for sd, (or_, oc) in o.items():
            if (or_, oc) == (dr, dc):
                return sd
        return None

    def run(self, max_steps=None, max_minutes=None):
        t0 = time.time()
        img = self.ensure_map()
        if self.stamina is None or self.counters is None:
            self.log("lecture HUD initiale...")
            self.read_hud(img)
            self.log(f"HUD: stamina={self.stamina} potions={self.potions} counters={self.counters}")
        self.log(f"DEPART exploration: mode={self.mode} cur={self.cur} connu={len(self.known)} steps={self.steps} route={len(self.route)}")
        self.save_state()

        def f8():
            try:
                return bool(ctypes.windll.user32.GetAsyncKeyState(0x77) & 0x8001)
            except Exception:
                return False

        STOPFILE = REF / "stop.txt"
        while True:
            if STOPFILE.exists():
                self.log("ARRET demandé via refs/stop.txt")
                try:
                    STOPFILE.unlink()
                except Exception:
                    pass
                break
            if max_steps is not None and self.steps >= max_steps:
                self.log(f"limite de pas atteinte ({max_steps}) — arrêt demandé")
                break
            if max_minutes is not None and (time.time() - t0) / 60.0 >= max_minutes:
                self.log(f"limite de temps atteinte ({max_minutes} min) — arrêt demandé")
                break
            if f8():
                self.log("ARRET F8 demandé")
                break
            if self.counters_full():
                self.log(f"TOUS LES COMPTEURS SONT PLEINS ! {self.counters}")
                break
            if self.stamina is not None and self.stamina <= 0:
                if not self.refill(30):
                    self.log("recharge impossible — arrêt")
                    break
                img = capture()
            moved = False
            combat = False
            diff = 0.0
            kind = "?"
            d = "?"
            if self.mode == "route":
                if not self.route:
                    self.log(f"ITINERAIRE TERMINE: plus de case planifiee. counters={self.counters}")
                    break
                nxt = self.route[0]
                d = self.plan_dir(nxt)
                if d is None:
                    self.log(f"  plan_dir: aucune direction de {self.abs_cur} vers {nxt} -> LOCALISATION INVALIDE, retour DFS")
                    if self.loc:
                        self.refuted.add((self.loc[0], self.loc[1][0], self.loc[1][1]))
                    self.mode = "dfs"
                    self.route = []
                    self.known = {(0, 0): "visited"}
                    self.cur = (0, 0)
                    self.path = []
                    self.loc_candidate = None
                    self.loc_confirm = 0
                    self.loc = None
                    self.abs_cur = None
                    continue
                kind = "route"
                moved, combat, img, diff = self.do_move(d)
                self.steps += 1
                if moved:
                    self.abs_cur = nxt
                    self.route.pop(0)
                    self.visited_abs.append(nxt)
                else:
                    self.log(f"  ITINERAIRE: pas {d} vers {nxt} BLOQUE (attendu libre) -> LOCALISATION INVALIDE, retour DFS")
                    if self.loc:
                        self.refuted.add((self.loc[0], self.loc[1][0], self.loc[1][1]))
                    self.mode = "dfs"
                    self.route = []
                    self.known = {(0, 0): "visited"}
                    self.cur = (0, 0)
                    self.path = []
                    self.loc_candidate = None
                    self.loc_confirm = 0
                    self.loc = None
                    self.abs_cur = None
            else:
                action = None
                for dd in DIR_ORDER:
                    tgt = (self.cur[0] + DIRV[dd][0], self.cur[1] + DIRV[dd][1])
                    if tgt not in self.known:
                        action = ("try", dd)
                        break
                if action is None:
                    for dd in DIR_ORDER:
                        tgt = (self.cur[0] + DIRV[dd][0], self.cur[1] + DIRV[dd][1])
                        if self.known.get(tgt) == "wall?":
                            action = ("try", dd)
                            break
                if action is None:
                    if not self.path:
                        self.log(f"EXPLORATION TERMINEE: plus rien a explorer. connu={len(self.known)} steps={self.steps} counters={self.counters}")
                        break
                    action = ("back", OPP[self.path[-1]])
                kind, d = action
                target = (self.cur[0] + DIRV[d][0], self.cur[1] + DIRV[d][1])
                moved, combat, img, diff = self.do_move(d)
                self.steps += 1
                if kind == "try":
                    if moved:
                        self.known[target] = "visited"
                        self.cur = target
                        self.path.append(d)
                    else:
                        self.known[target] = "wall"
                else:
                    if moved:
                        self.cur = target
                        self.path.pop()
                    else:
                        self.log(f"  RETOUR echoue vers {target} (d={d}, diff={diff:.1f}%) -> pause + nouvel essai")
                        time.sleep(0.6)
                        moved, combat, img, diff = self.do_move(d)
                        self.steps += 1
                        if moved:
                            self.cur = target
                            self.path.pop()
                            self.log("  retour OK au 2e essai")
                        else:
                            self.log(f"  RETOUR TOUJOURS BLOQUE depuis cur={self.cur} d={d} (diff={diff:.1f}%) -> arret")
                            self.save_state()
                            raise RuntimeError("retour bloqué")
                if USE_LOCALIZE and self.steps % 4 == 0:
                    self.try_localize()
            if combat and img is not None:
                stam, _ = self.read_top(img)
                cnt = self.read_counters(img)
                if stam is not None:
                    self.stamina = stam
                if len(cnt) >= 4:
                    self.counters = cnt
                self.log(f"  COMBAT termine: stamina={self.stamina} counters={self.counters} | mode={self.mode} cur={self.cur} abs={self.abs_cur} visited={sum(1 for v in self.known.values() if v=='visited')} walls={sum(1 for v in self.known.values() if v in ('wall','wall?'))} path={len(self.path)} route={len(self.route)}")
            elif self.steps % 25 == 0 and img is not None:
                stam, _ = self.read_top(img)
                cnt = self.read_counters(img)
                if stam is not None:
                    self.stamina = stam
                if len(cnt) >= 4:
                    self.counters = cnt
                self.log(f"  [check] steps={self.steps} mode={self.mode} cur={self.cur} abs={self.abs_cur} stamina={self.stamina} counters={self.counters}")
            self.log(f"step {self.steps}: {kind} {d} moved={moved} diff={diff:.1f}% -> cur={self.cur} mode={self.mode} abs={self.abs_cur} | visited={sum(1 for v in self.known.values() if v=='visited')} walls={sum(1 for v in self.known.values() if v in ('wall','wall?'))} path={len(self.path)} route={len(self.route)} stam={self.stamina} counters={self.counters}")
            self.save_state()
        self.save_state()
        self.log(f"FIN: steps={self.steps} mode={self.mode} abs={self.abs_cur} cur={self.cur} visited={sum(1 for v in self.known.values() if v=='visited')} walls={sum(1 for v in self.known.values() if v in ('wall','wall?'))} route={len(self.route)} counters={self.counters} stamina={self.stamina} potions={self.potions}")


def selftest():
    tpl = load_templates()
    frames = [("battle_screen", REF / "battle_screen.png"), ("encounter_popup", REF / "encounter_popup.png"),
              ("victory_screen", REF / "victory_screen.png"), ("refill_popup", REF / "refill_popup.png")]
    for name, p in frames:
        img = _imread_u(p)
        b = Bot.__new__(Bot)
        b.tpl = tpl
        b._tpl_cache = {}
        print(f"[{name}] {img.shape[1]}x{img.shape[0]} battle={b.is_battle(img)} victory={b.is_victory(img)} encounter={b.is_encounter(img)} refill={b.is_refill(img)} map={b.is_map(img)}")
    print("templates OK:", sorted(tpl))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--max-steps", type=int, default=None)
    ap.add_argument("--max-minutes", type=float, default=None)
    ap.add_argument("--reset-state", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest()
        sys.exit(0)
    if a.reset_state and STATE_FILE.exists():
        STATE_FILE.unlink()
    bot = Bot(a)
    bot.log(f"=== demarrage bot admin={ADMIN} args={vars(a)} ===")
    try:
        bot.run(max_steps=a.max_steps, max_minutes=a.max_minutes)
    except Exception as e:  # noqa: BLE001
        bot.log(f"ARRET SUR ERREUR: {e!r}")
        raise
