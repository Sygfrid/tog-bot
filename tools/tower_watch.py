#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tower Watch — viewer TEMPS REEL de ce que le bot « Gravissez la Tour » VOIT.

Standalone et LECTURE SEULE : n'envoie aucun clic ni touche. Reutilise
`TowerBot(no_input=True)` et ses methodes de detection (`detect`, `detect_platforms`,
`detect_char`) A L'IDENTIQUE du bot, donc ce que tu vois = ce que le bot percoit.

Affiche en direct :
  - la capture du jeu (fenetre tog.exe) ;
  - les PLATFORMES detectees : vert = grise (A VISER), rouge = marron (a EVITER),
    jaune = autre (ignore : decor/trampoline/fusee) ;
  - le PERSONNAGE : reticule vert + zone ; « PERDU » (rouge) si la detection rate ;
  - une fleche de vitesse (vx estime) ;
  - un HUD : phase, perso (x,y)/PERDU, perdu (frames), vx, colonne OK/TROU,
    plateforme la plus proche, nb de dalles par type.

IMPORTANT : la capture est un grab SCREEN (mss). NE COUVRE PAS la fenetre du jeu
avec cette fenetre-la, sinon tu verras le viewer au lieu du jeu. Le viewer se
place automatiquement a COTE de la fenetre du jeu (option --no-position pour
desactiver). Le jeu peut tourner derriere (le bot continue) ou etre absent
(le viewer montre quand meme la qualite de la detection).

Usage :
    python tools/tower_watch.py            # auto-position a cote du jeu
    python tools/tower_watch.py --no-position
    python tools/tower_watch.py --scale 0.9 --fps 15
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import tkinter as tk

import numpy as np
import cv2
from PIL import Image, ImageTk

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(ROOT / "tools"))

from tower import TowerBot                    # noqa: E402
from tog_state import capture, game_hwnd      # noqa: E402
from capture_window import client_rect_screen  # noqa: E402

# --- couleurs des overlays (RGB hex pour tkinter) ---
C_GRAY = "#25d366"    # dalle grise = CIBLE
C_BROWN = "#ff4444"   # dalle marron = A EVITER (casse)
C_OTHER = "#ffcc33"   # autre = ignore
C_CHAR = "#00ff88"    # personnage detecte
C_LOST = "#ff3366"    # personnage PERDU
C_VX = "#66ccff"      # fleche de vitesse
C_HUD_BG = "#101418"
C_HUD_FG = "#d8e0e8"


class Watcher:
    def __init__(self, scale: float, fps: int, no_position: bool):
        self.bot = TowerBot(no_input=True)     # lecture seule : aucun clic
        self.target_fps = max(1, fps)
        self.user_scale = scale
        self.no_position = no_position
        self.pos_done = False

        self.root = tk.Tk()
        self.root.title("Tower Watch — ce que le bot voit (LECTURE SEULE)")
        self.root.configure(bg="#0b0e12")
        self.canvas = tk.Canvas(self.root, bg="#0b0e12", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.hud = tk.Label(self.root, bg=C_HUD_BG, fg=C_HUD_FG, anchor="w",
                            justify="left", font=("Consolas", 10),
                            padx=8, pady=6)
        self.hud.pack(side="bottom", fill="x")

        self.photo = None            # ref pour eviter le GC de la PhotoImage
        self.scale = 1.0
        self.disp_w = self.disp_h = 0
        self.hud_h = 96

        # --- etat de perception du viewer (miroir simplifie du bot) ---
        self.anchor = None           # (x, y) derniere position connue du perso
        self.prev_cx = None
        self.vx_est = 0.0
        self.lost_n = 0
        self.stuck_n = 0
        self.fps_real = 0.0
        self._t_last = time.time()
        self._n_frames = 0

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(60, self.tick)

    # ------------------------------------------------------------------ placement
    def _place_next_to_game(self):
        """Place la fenetre a cote de la fenetre du jeu (pour ne pas la couvrir)."""
        if self.no_position or self.pos_done:
            return
        try:
            h = game_hwnd()
            gx, gy, gw, gh = client_rect_screen(h)
        except Exception:
            self.pos_done = True
            return
        total_w = self.disp_w
        total_h = self.disp_h + self.hud_h
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        # a droite si la place, sinon a gauche, sinon sous
        if gx + gw + 12 + total_w <= sw:
            vx, vy = gx + gw + 12, max(0, gy)
        elif gx - 12 - total_w >= 0:
            vx, vy = gx - 12 - total_w, max(0, gy)
        else:
            vx, vy = max(0, (sw - total_w) // 2), min(sh - total_h, gy + gh + 12)
        vy = min(vy, max(0, sh - total_h))
        self.root.geometry(f"{total_w}x{total_h}+{vx}+{vy}")
        self.pos_done = True

    # ---------------------------------------------------------------------- boucle
    def tick(self):
        try:
            self._frame()
        except Exception as e:  # noqa: BLE001 — le viewer ne doit jamais mourir
            self.hud.configure(text=f"ERREUR viewer : {type(e).__name__}: {e}")
        self.root.after(max(1, int(1000 / self.target_fps)), self.tick)

    def _frame(self):
        now = time.time()
        img = capture()
        if img is None:
            self.canvas.delete("all")
            self.canvas.create_text(200, 200, fill="#ff6666", anchor="nw",
                                    text="Fenetre du jeu introuvable.\n"
                                         "Lance le jeu (tog.exe) puis relance le viewer.",
                                    font=("Consolas", 12))
            self.hud.configure(text="capture() -> None (jeu absent ?)")
            return

        H, W = img.shape[:2]
        # echelle d'affichage : calsee sur l'utilisateur, plafonnee pour tenir l'ecran
        scale = self.user_scale
        max_h = self.root.winfo_screenheight() - self.hud_h - 60
        if H * scale > max_h:
            scale = max_h / H
        self.scale = scale
        self.disp_w = int(W * scale)
        self.disp_h = int(H * scale)

        # --- perception (memes methodes que le bot) ---
        phase, pos = self.bot.detect(img)
        plats = []
        char = None
        col_ok = False
        near_plat = None
        if phase == "playing":
            plats = self.bot.detect_platforms(img)
            # synchronise l'ancre du bot AVANT detect_char (continuite temporelle)
            if self.anchor is not None:
                self.bot.last_cx, self.bot.last_cy = self.anchor
            else:
                self.bot.last_cx = self.bot.last_cy = None
            char = self.bot.detect_char(img)
            # miroir du suivi du bot : ancre + vx + perdu + stuck + garde anti-saut
            if char is not None:
                cx, cy, _area = char
                if self.anchor is None or abs(cx - self.anchor[0]) <= 45:
                    if self.prev_cx is not None:
                        dx = cx - self.prev_cx
                        self.vx_est = 0.6 * self.vx_est + 0.4 * dx
                        self.stuck_n = self.stuck_n + 1 if abs(dx) < 2 else 0
                    self.prev_cx = cx
                    self.anchor = (cx, cy)
                    self.lost_n = 0
                else:
                    self.lost_n += 1     # saut de detection > 45 : ancre gardee
            else:
                self.lost_n += 1
                self.stuck_n += 1
            # colonne + plateforme la plus proche (comme play_step)
            px = self.anchor[0] if self.anchor else (char[0] if char else None)
            if px is not None:
                for cx, cy, w, kind in plats:
                    if kind != "gray":
                        continue
                    if abs(cx - px) <= w / 2 + 10:
                        col_ok = True
                grays = [p for p in plats if p[3] == "gray"]
                if grays:
                    near_plat = min(grays, key=lambda p: abs(p[0] - px))[0]

        # --- rendu de la capture ---
        disp = cv2.resize(img, (self.disp_w, self.disp_h), interpolation=cv2.INTER_AREA)
        disp = cv2.cvtColor(disp, cv2.COLOR_BGR2RGB)
        self.photo = ImageTk.PhotoImage(Image.fromarray(disp))
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor="nw", image=self.photo)

        s = self.scale
        if phase == "playing":
            self._draw_platforms(plats, s)
            self._draw_char(char, s)
            self._draw_vx(s)
        else:
            self.canvas.create_text(self.disp_w // 2, 24, fill="#ffcc33",
                                    text=f"phase = {phase}", font=("Consolas", 13, "bold"))

        self._update_hud(phase, char, plats, col_ok, near_plat)
        self._place_next_to_game()

        # fps reels
        self._n_frames += 1
        dt = now - self._t_last
        if dt >= 1.0:
            self.fps_real = self._n_frames / dt
            self._n_frames = 0
            self._t_last = now

    # ------------------------------------------------------------------- overlays
    def _draw_platforms(self, plats, s):
        for cx, cy, w, kind in plats:
            col = {"gray": C_GRAY, "brown": C_BROWN}.get(kind, C_OTHER)
            x0, x1 = (cx - w / 2) * s, (cx + w / 2) * s
            y0, y1 = (cy - 11) * s, (cy + 11) * s
            self.canvas.create_rectangle(x0, y0, x1, y1, outline=col, width=2)
            if kind == "gray":
                self.canvas.create_text((x0 + x1) / 2, y0 - 7, fill=col,
                                        text="CIBLE", font=("Consolas", 8, "bold"))
            elif kind == "brown":
                self.canvas.create_text((x0 + x1) / 2, y0 - 7, fill=col,
                                        text="casse", font=("Consolas", 8))

    def _draw_char(self, char, s):
        if char is not None:
            cx, cy, _ = char
            x, y = cx * s, cy * s
            r = 22
            self.canvas.create_oval(x - r, y - r, x + r, y + r, outline=C_CHAR, width=2)
            self.canvas.create_line(x - r - 6, y, x + r + 6, y, fill=C_CHAR, width=1)
            self.canvas.create_line(x, y - r - 6, x, y + r + 6, fill=C_CHAR, width=1)
            self.canvas.create_text(x, y - r - 14, fill=C_CHAR,
                                    text=f"perso ({cx},{cy})", font=("Consolas", 9, "bold"))
        elif self.anchor is not None:
            # PERDU : dessin a l'ancienne ancre
            ax, ay = self.anchor
            x, y = ax * s, ay * s
            r = 22
            self.canvas.create_oval(x - r, y - r, x + r, y + r, outline=C_LOST,
                                    width=2, dash=(4, 3))
            self.canvas.create_text(x, y - r - 14, fill=C_LOST,
                                    text=f"PERDU ({self.lost_n})",
                                    font=("Consolas", 10, "bold"))

    def _draw_vx(self, s):
        if self.anchor is None or abs(self.vx_est) < 1.0:
            return
        ax, ay = self.anchor
        x, y = ax * s, ay * s
        ln = self.vx_est * s * 3.0     # x3 pour visibilite
        col = C_VX
        self.canvas.create_line(x, y + 30 * s, x + ln, y + 30 * s, fill=col, width=2,
                                arrow=tk.LAST)
        self.canvas.create_text(x + ln / 2, y + 30 * s + 10, fill=col,
                                text=f"vx {self.vx_est:+.1f}", font=("Consolas", 8))

    # ------------------------------------------------------------------------ HUD
    def _update_hud(self, phase, char, plats, col_ok, near_plat):
        n_gray = sum(1 for p in plats if p[3] == "gray")
        n_brown = sum(1 for p in plats if p[3] == "brown")
        n_other = sum(1 for p in plats if p[3] == "other")
        if char is not None:
            pers = f"perso=({char[0]},{char[1]}) aire={char[2]}"
        elif self.anchor is not None:
            pers = f"PERDU perdes={self.lost_n}f (ancre {self.anchor[0]},{self.anchor[1]})"
        else:
            pers = "perso=absent (pas d'ancre)"
        near = "-" if near_plat is None else f"{near_plat:.0f}"
        lines = [
            f"phase={phase}   fps={self.fps_real:.1f}   "
            f"dallas: gris(cible)={n_gray} marron(casse)={n_brown} autre={n_other}",
            f"{pers}   vx={self.vx_est:+.1f}   stuck={self.stuck_n}   "
            f"colonne={'OK' if col_ok else 'TROU'}   plus_proche_grise={near}",
            "vert=CIBLE gris | rouge=marron A EVITER | jaune=autre ignore | "
            "reticule=perso | PERDU=detection ratee | fleche=vx",
        ]
        self.hud.configure(text="\n".join(lines))

    def _on_close(self):
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def main():
    ap = argparse.ArgumentParser(description="Viewer temps reel de la perception du bot tower")
    ap.add_argument("--scale", type=float, default=0.78, help="echelle d'affichage (defaut 0.78)")
    ap.add_argument("--fps", type=int, default=12, help="images/seconde cible (defaut 12)")
    ap.add_argument("--no-position", action="store_true",
                    help="ne pas auto-positionner a cote de la fenetre du jeu")
    args = ap.parse_args()
    Watcher(args.scale, args.fps, args.no_position).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())