#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Interface graphique des bots (Tower of God: New World) — customtkinter, thème sombre.

- Écran d'accueil (« menu ») : choix du bot à lancer (onglets Sanctuaire + Minijeux).
- Fenêtre Sanctuaire : carte fixe retournée (murs, sol, herbes, position, itinéraire),
  temps réel via refs/bot2_state.json, boutons Lancer/Arrêter/Changer emplacement,
  clic sur une case herbe pour la basculer disponible/passée, journal du bot.
- Fenêtre Minijeu « Gravissez la Tour ! » : lance src/tower.py, état via
  refs/tower_state.json, arrêt via refs/stop_tower.txt (voir docs/tour.md).
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

import customtkinter as ctk

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
REF = ROOT / "refs"
SFILE = REF / "bot2_state.json"
STOPFILE = REF / "stop.txt"
LOGFILE = REF / "bot.log"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(ROOT / "tools"))

import sanctuary as t2  # noqa: E402

GW, GH = t2.GW, t2.GH
GRASS = set(t2.TARGETS)          # cases herbes (union D1/D2/D3)
BOSS = tuple(t2.BOSS)            # case de l'Administrateur (configurable : state "boss" / --boss) : a faire en dernier
BOSS_KNOWN = [(4, 5), (14, 11)]  # emplacements de l'Administrateur deja memorises (changes selon les patches)
WALK = {(x, y) for y in range(GH) for x in range(GW) if t2.walk(x, y)}
CELL = 15
MX = 16
MY = 16

# couleurs de la carte
C_WALL = "#1b1b33"
C_FLOOR = "#efe3b8"
C_GRASS = "#4fb44a"
C_CLEARED = "#7a5a3c"
C_GRID = "#d8d8d8"
C_CANVAS = "#f5f5f5"
C_POS = "#e02020"
C_BOSS = "#ffcc00"
C_PATH = "#4d8dff"

# palette sombre de l'interface
BG_WINDOW = "#242424"
BG_CARD = "#2b2b2b"
BG_CARD2 = "#262626"
BORDER = "#3a3a3a"
FG_MAIN = "#e8eaed"
FG_DIM = "#9aa0a6"
FG_ACCENT = "#8ab4f8"
FG_OK = "#7dffa5"
FG_WARN = "#ff8a80"
BTN_GREEN = "#2e9e5b"
BTN_GREEN_H = "#27824b"
BTN_RED = "#c0453d"
BTN_RED_H = "#a03a33"
BTN_GRAY = "#3d4b5c"
BTN_GRAY_H = "#33404e"
BTN_BLUE = "#1f6aa5"


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def center(win, w, h):
    x = (win.winfo_screenwidth() - w) // 2
    y = max(0, (win.winfo_screenheight() - h) // 2 - 40)
    win.geometry(f"{w}x{h}+{x}+{y}")


def sanctuary_info() -> str:
    """Petit résumé d'état affiché sur la carte du menu."""
    try:
        d = json.loads(SFILE.read_text(encoding="utf-8"))
        rest = len({tuple(t) for t in d.get("targets", [])} & GRASS)
        cnt = "  ·  ".join(d.get("counters") or []) or "?"
        return (f"Herbes restantes : {rest}/{len(GRASS)}"
                f"   ·   Compteurs : {cnt}"
                f"   ·   Endurance : {d.get('stamina')}")
    except Exception:
        return "Aucun état sauvegardé — le bot démarrera au départ (10, 51)."


class BotMenu:
    """Écran d'accueil : sélection du bot à lancer."""

    def __init__(self, win, open_sanctuary):
        self.win = win
        win.title("Bots — Tower of God: New World")
        win.configure(fg_color=BG_WINDOW)
        center(win, 560, 640)
        win.resizable(False, False)

        wrap = ctk.CTkFrame(win, fg_color="transparent")
        wrap.pack(fill="both", expand=True, padx=28, pady=22)

        ctk.CTkLabel(wrap, text="BOTS  ·  TOWER OF GOD: NEW WORLD",
                     font=("Segoe UI", 13, "bold"), text_color=FG_ACCENT).pack(anchor="w")
        ctk.CTkLabel(wrap, text="Choisis un bot à lancer",
                     font=("Segoe UI", 22, "bold"), text_color=FG_MAIN).pack(anchor="w", pady=(2, 18))

        self.tabs = ctk.CTkSegmentedButton(wrap, values=["Sanctuaire", "Minijeux"],
                                           command=self._switch, height=36,
                                           font=("Segoe UI", 12, "bold"))
        self.tabs.pack(fill="x", pady=(0, 14))
        self.page_sanct = ctk.CTkFrame(wrap, fg_color="transparent")
        self.page_mini = ctk.CTkFrame(wrap, fg_color="transparent")

        # ---------------- carte Sanctuaire (active)
        card = ctk.CTkFrame(self.page_sanct, corner_radius=14, fg_color=BG_CARD,
                            border_width=1, border_color=BORDER)
        card.pack(fill="x", pady=(0, 12))
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="x", padx=20, pady=16)

        row = ctk.CTkFrame(inner, fg_color="transparent")
        row.pack(fill="x")
        ctk.CTkLabel(row, text="Sanctuaire", font=("Segoe UI", 17, "bold"),
                     text_color=FG_MAIN).pack(side="left")
        ctk.CTkLabel(row, text="ACTIF", font=("Segoe UI", 9, "bold"), text_color=FG_OK,
                     fg_color="#1d3a2a", corner_radius=9, width=56, height=22).pack(side="right", padx=(8, 0))

        ctk.CTkLabel(inner, justify="left", text_color=FG_DIM, font=("Segoe UI", 11),
                     text=("Parcourt les 420 cases herbes de la carte fixe (BFS), règle les combats,\n"
                           "fait l'Administrateur (boss, position configurable) en dernier, recharge\n"
                           "l'endurance et s'arrête quand tous les compteurs sont pleins.")).pack(anchor="w", pady=(8, 10))

        ctk.CTkLabel(inner, text_color=FG_ACCENT, font=("Segoe UI", 11),
                     text=sanctuary_info()).pack(anchor="w", pady=(0, 12))

        ctk.CTkButton(inner, text="Lancer le bot Sanctuaire", height=40,
                      font=("Segoe UI", 13, "bold"), fg_color=BTN_GREEN, hover_color=BTN_GREEN_H,
                      command=lambda: (win.destroy(), open_sanctuary())).pack(fill="x")

        # ---------------- carte Gravissez la Tour (minijeu)
        card2 = ctk.CTkFrame(self.page_mini, corner_radius=14, fg_color=BG_CARD,
                             border_width=1, border_color=BORDER)
        card2.pack(fill="x", pady=(0, 12))
        inner2 = ctk.CTkFrame(card2, fg_color="transparent")
        inner2.pack(fill="x", padx=20, pady=16)
        row2 = ctk.CTkFrame(inner2, fg_color="transparent")
        row2.pack(fill="x")
        ctk.CTkLabel(row2, text="Gravissez la Tour !", font=("Segoe UI", 17, "bold"),
                     text_color=FG_MAIN).pack(side="left")
        ctk.CTkLabel(row2, text="MINIJEUX", font=("Segoe UI", 9, "bold"), text_color=FG_ACCENT,
                     fg_color="#1d2a3a", corner_radius=9, width=70, height=22).pack(side="right", padx=(8, 0))
        ctk.CTkLabel(inner2, justify="left", text_color=FG_DIM, font=("Segoe UI", 11),
                     text=("Le personnage rebondit tout seul sur les plateformes ; le bot vise\n"
                           "à la souris pour grimper le plus haut possible. Après une chute\n"
                           "(écran « Résultats »), il reclique « Redémarrer » et rejoue.")).pack(anchor="w", pady=(8, 10))
        ctk.CTkLabel(inner2, text_color=FG_WARN, font=("Segoe UI", 11),
                     text="Calibration en cours : politique souris à valider en live.").pack(anchor="w", pady=(0, 12))
        ctk.CTkButton(inner2, text="Lancer le bot", height=40,
                      font=("Segoe UI", 13, "bold"), fg_color=BTN_GREEN, hover_color=BTN_GREEN_H,
                      command=lambda: (win.destroy(), open_tower())).pack(fill="x")

        # ---------------- carte « autres minijeux » (désactivée)
        card3 = ctk.CTkFrame(self.page_mini, corner_radius=14, fg_color=BG_CARD2,
                             border_width=1, border_color="#333333")
        card3.pack(fill="x", pady=(0, 12))
        inner3 = ctk.CTkFrame(card3, fg_color="transparent")
        inner3.pack(fill="x", padx=20, pady=16)
        row3 = ctk.CTkFrame(inner3, fg_color="transparent")
        row3.pack(fill="x")
        ctk.CTkLabel(row3, text="Autres minijeux", font=("Segoe UI", 15, "bold"),
                     text_color=FG_DIM).pack(side="left")
        ctk.CTkLabel(row3, text="BIENTÔT", font=("Segoe UI", 9, "bold"), text_color=FG_DIM,
                     fg_color="#333333", corner_radius=9, width=68, height=22).pack(side="right", padx=(8, 0))
        ctk.CTkLabel(inner3, justify="left", text_color="#6f757c", font=("Segoe UI", 11),
                     text=("D'autres minijeux seront ajoutés ici au fil de l'eau.")).pack(anchor="w", pady=(6, 0))

        # ---------------- quitter
        ctk.CTkButton(wrap, text="Quitter", width=130, height=32, fg_color="#3a3a3a",
                      hover_color="#4a4a4a", text_color=FG_DIM,
                      command=win.destroy).pack(side="bottom", pady=(10, 0))
        self.tabs.set("Sanctuaire")
        self._switch("Sanctuaire")

    def _switch(self, choice):
        for pg in (self.page_sanct, self.page_mini):
            pg.pack_forget()
        (self.page_sanct if choice == "Sanctuaire" else self.page_mini).pack(fill="both", expand=True)


class App:
    def __init__(self, root, on_back=None):
        self.root = root
        self._on_back = on_back
        root.title("Bot Sanctuaire - Tower of God: New World")
        root.configure(fg_color=BG_WINDOW)
        root.resizable(False, False)
        self.place_mode = False
        self.bot_proc = None
        self._last_sig = None
        self._last_log = None

        cw, ch = GW * CELL, GH * CELL
        self.cw, self.ch = cw, ch
        self.canvas = tk.Canvas(root, width=cw + 2 * MX, height=ch + 2 * MY,
                                bg=C_CANVAS, highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="n")
        self.canvas.bind("<Button-1>", self.on_click)

        panel = ctk.CTkFrame(root, fg_color=BG_WINDOW)
        panel.grid(row=0, column=1, sticky="n", padx=(14, 16), pady=12)

        ctk.CTkLabel(panel, text="Carte fixe du jeu — RETOURNÉE verticalement (24×54)",
                     font=("Segoe UI", 12, "bold"), text_color=FG_MAIN,
                     anchor="w").grid(row=0, column=0, sticky="w")
        self.btn_menu = ctk.CTkButton(panel, text="← Menu", width=84, height=30,
                                      font=("Segoe UI", 11), fg_color="#3a3a3a",
                                      hover_color="#4a4a4a", text_color=FG_DIM,
                                      command=self.on_back_menu)
        self.btn_menu.grid(row=0, column=1, rowspan=2, sticky="ne", padx=(14, 0))
        ctk.CTkLabel(panel, text="x = colonne (droite), y = ligne écran (bas)",
                     text_color=FG_DIM, font=("Segoe UI", 10),
                     anchor="w").grid(row=1, column=0, sticky="w")

        self.lbl_pos = ctk.CTkLabel(panel, text="Position : ?", font=("Segoe UI", 12, "bold"),
                                    text_color=FG_WARN, anchor="w")
        self.lbl_pos.grid(row=2, column=0, sticky="w", pady=(10, 0))
        self.lbl_dist = ctk.CTkLabel(panel, text="Distance administrateur : ?", text_color=FG_DIM,
                                     font=("Segoe UI", 11), anchor="w")
        self.lbl_dist.grid(row=3, column=0, sticky="w")
        self.lbl_stam = ctk.CTkLabel(panel, text="Endurance : ?", text_color=FG_DIM,
                                     font=("Segoe UI", 11), anchor="w")
        self.lbl_stam.grid(row=4, column=0, sticky="w")
        self.lbl_cnt = ctk.CTkLabel(panel, text="Compteurs : ?", text_color=FG_DIM,
                                    font=("Segoe UI", 11), anchor="w", justify="left")
        self.lbl_cnt.grid(row=5, column=0, sticky="w")
        self.lbl_rest = ctk.CTkLabel(panel, text="Herbes restantes : ?", text_color=FG_DIM,
                                     font=("Segoe UI", 11), anchor="w")
        self.lbl_rest.grid(row=6, column=0, sticky="w")
        self.lbl_goal = ctk.CTkLabel(panel, text="Prochaine cible : ?", text_color=FG_DIM,
                                     font=("Segoe UI", 11), anchor="w", justify="left")
        self.lbl_goal.grid(row=7, column=0, sticky="w")
        self.lbl_warn = ctk.CTkLabel(panel, text="", text_color=FG_WARN,
                                     font=("Segoe UI", 11), anchor="w", justify="left")
        self.lbl_warn.grid(row=8, column=0, sticky="w")
        self.lbl_bot = ctk.CTkLabel(panel, text="Bot : arrêté", text_color=FG_DIM,
                                    font=("Segoe UI", 11), anchor="w", justify="left")
        self.lbl_bot.grid(row=9, column=0, sticky="w", pady=(8, 2))
        self.lbl_mode = ctk.CTkLabel(panel, text="", text_color=FG_ACCENT,
                                     font=("Segoe UI", 11), anchor="w", justify="left")
        self.lbl_mode.grid(row=10, column=0, sticky="w")

        bf = ctk.CTkFrame(panel, fg_color="transparent")
        bf.grid(row=11, column=0, sticky="w", pady=10)
        self.btn_lancer = ctk.CTkButton(bf, text="Lancer", width=105, height=36,
                                        font=("Segoe UI", 12, "bold"),
                                        fg_color=BTN_GREEN, hover_color=BTN_GREEN_H,
                                        command=self.on_start)
        self.btn_lancer.grid(row=0, column=0, padx=(0, 6))
        self.btn_stop = ctk.CTkButton(bf, text="Arrêter", width=105, height=36,
                                      font=("Segoe UI", 12, "bold"),
                                      fg_color=BTN_RED, hover_color=BTN_RED_H,
                                      command=self.on_stop)
        self.btn_stop.grid(row=0, column=1, padx=6)
        self.btn_place = ctk.CTkButton(bf, text="Changer emplacement", width=160, height=36,
                                       font=("Segoe UI", 12), fg_color=BTN_GRAY,
                                       hover_color=BTN_GRAY_H, command=self.on_place)
        self.btn_place.grid(row=0, column=2, padx=(6, 0))
        self.btn_reset = ctk.CTkButton(bf, text="Tout en vert", width=150, height=36,
                                       font=("Segoe UI", 12), fg_color=BTN_GREEN,
                                       hover_color=BTN_GREEN_H, command=self.on_reset_green)
        self.btn_reset.grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.btn_brown = ctk.CTkButton(bf, text="Tout en marron", width=150, height=36,
                                       font=("Segoe UI", 12), fg_color="#7a5a3c",
                                       hover_color="#66492f", command=self.on_reset_brown)
        self.btn_brown.grid(row=1, column=1, sticky="w", padx=(8, 0), pady=(8, 0))
        # Force : passe --force a sanctuary.py (continuer vers les cases vertes
        # meme si les compteurs d'objets sont pleins).
        self.var_force = tk.BooleanVar(value=False)
        self.chk_force = ctk.CTkCheckBox(bf, text="Force (compteurs pleins)",
                                         variable=self.var_force, font=("Segoe UI", 11),
                                         fg_color=BTN_GREEN, hover_color=BTN_GREEN_H)
        self.chk_force.grid(row=1, column=2, sticky="w", padx=(8, 0), pady=(8, 0))
        # Deplacer le boss (Administrateur) : cible de la distance, stockee dans le state ("boss").
        bfr = ctk.CTkFrame(bf, fg_color="transparent")
        bfr.grid(row=2, column=0, columnspan=3, sticky="w", pady=(8, 0))
        ctk.CTkLabel(bfr, text="Boss :", font=("Segoe UI", 11), text_color=FG_MAIN).grid(row=0, column=0, padx=(0, 4))
        self.var_boss = tk.StringVar()
        self.oo_boss = ctk.CTkOptionMenu(bfr, values=(), variable=self.var_boss, width=110,
                                         font=("Segoe UI", 11), command=self._boss_menu_pick)
        self.oo_boss.grid(row=0, column=1, padx=(0, 6))
        self.ent_bx = ctk.CTkEntry(bfr, width=44, font=("Segoe UI", 11), placeholder_text="x")
        self.ent_bx.grid(row=0, column=2, padx=(0, 2))
        self.ent_by = ctk.CTkEntry(bfr, width=44, font=("Segoe UI", 11), placeholder_text="y")
        self.ent_by.grid(row=0, column=3, padx=(0, 6))
        ctk.CTkButton(bfr, text="Déplacer le boss", width=130, height=28, font=("Segoe UI", 11),
                      fg_color=BTN_GRAY, hover_color=BTN_GRAY_H, command=self.on_boss_apply).grid(row=0, column=4, padx=(0, 6))
        self.lbl_boss = ctk.CTkLabel(bfr, text="", text_color=FG_DIM, font=("Segoe UI", 10))
        self.lbl_boss.grid(row=0, column=5, sticky="w", padx=(6, 0))

        ctk.CTkLabel(panel, justify="left", text_color=FG_DIM, font=("Segoe UI", 10),
                     text=("Clic sur une case herbe : disponible (vert) <-> passée (brun)\n"
                           "Changer emplacement : puis clic sur la carte (sol praticable)\n"
                           "La case B (jaune) = Administrateur (boss), fait en dernier ; déplaçable via « Boss ».\n"
                           "« Force » : continue vers les cases vertes meme compteurs pleins.")).grid(
            row=12, column=0, sticky="w")

        self.logbox = tk.Text(panel, width=58, height=11, font=("Consolas", 9),
                              state="disabled", bg="#1e1e1e", fg="#c9d1d9",
                              insertbackground="#c9d1d9", relief="flat",
                              highlightthickness=1, highlightbackground=BORDER,
                              highlightcolor=BORDER)
        self.logbox.grid(row=13, column=0, sticky="w", pady=(10, 0))

        # légende (2 lignes)
        lg = tk.Frame(panel, bg=BG_WINDOW)
        lg.grid(row=14, column=0, sticky="w", pady=(8, 0))
        items = ((C_WALL, "mur"), (C_FLOOR, "sol"), (C_GRASS, "herbe à faire"), (C_CLEARED, "herbe passée"),
                 (C_POS, "position"), (C_BOSS, "B = boss (en dernier)"), (C_PATH, "itinéraire"))
        for i, (col, lab) in enumerate(items):
            rr, cc = divmod(i, 4)
            c = tk.Canvas(lg, width=12, height=12, highlightthickness=0, bg=BG_WINDOW)
            c.create_rectangle(0, 0, 11, 11, fill=col, outline="#555")
            c.grid(row=rr, column=2 * cc, padx=(6, 2), pady=1)
            tk.Label(lg, text=lab, font=("Segoe UI", 9), bg=BG_WINDOW, fg=FG_DIM).grid(
                row=rr, column=2 * cc + 1, sticky="w")

        self.st = {}
        self.pos = (10, 51)
        self.targets = set(GRASS)
        self.boss = tuple(t2.BOSS)
        self._last_boss = None
        self.load_state(initial=True)
        self.refresh_boss_menu(prefill=True)
        self.redraw()
        self.update_labels()
        self.root.after(500, self.poll)

    # ------------------------------------------------------------- état
    def load_state(self, initial=False):
        """Relit l'état. Ne JAMAIS écraser le fichier en cas d'erreur de lecture
        (le bot peut être en train de l'écrire) : on garde l'état précédent."""
        if not SFILE.exists():
            if not initial:
                return
            d = {"pos": [10, 51], "targets": [list(t) for t in sorted(GRASS)], "steps": 0,
                 "counters": None, "stamina": None, "potions": None, "last_dist": None, "rev": 1}
            self._atomic_write(d)
        else:
            try:
                d = json.loads(SFILE.read_text(encoding="utf-8"))
            except Exception:
                return
        if not isinstance(d, dict):
            return
        d.setdefault("rev", 1)
        self.st = d
        self.pos = tuple(d.get("pos", [10, 51]))
        self.targets = {tuple(t) for t in d.get("targets", [])}
        b = d.get("boss")
        if isinstance(b, (list, tuple)) and len(b) == 2:
            self.boss = (int(b[0]), int(b[1]))
        if self.boss != getattr(self, "_last_boss", None):
            self._last_boss = self.boss
            if hasattr(self, "oo_boss"):
                self.refresh_boss_menu(prefill=True)

    def _atomic_write(self, d):
        tmp = SFILE.with_name(SFILE.name + ".gui.tmp")
        try:
            tmp.write_text(json.dumps(d), encoding="utf-8")
            os.replace(tmp, SFILE)
        except Exception:
            try:
                SFILE.write_text(json.dumps(d), encoding="utf-8")
            except Exception:
                pass

    def write_mod(self, new_pos=None, new_targets=None, reset_dist=False):
        """Modifie le fichier d'état proprement (relecture, mise à jour, rev+1)."""
        try:
            d = json.loads(SFILE.read_text(encoding="utf-8"))
        except Exception:
            d = json.loads(json.dumps(self.st))
        if not isinstance(d, dict):
            d = json.loads(json.dumps(self.st))
        d["rev"] = int(d.get("rev", 1)) + 1
        if new_pos is not None:
            d["pos"] = [int(new_pos[0]), int(new_pos[1])]
            d["last_dist"] = None          # l'ancienne distance ne correspond plus a la nouvelle position
        if new_targets is not None:
            d["targets"] = [list(t) for t in sorted(new_targets)]
        if reset_dist:
            d["reset_dist"] = True
        self._atomic_write(d)
        self.load_state()

    # ------------------------------------------------------------ dessin
    def redraw(self):
        c = self.canvas
        c.delete("all")
        for y in range(GH):
            for x in range(GW):
                px = MX + x * CELL
                py = MY + y * CELL
                if (x, y) in GRASS:
                    fill = C_GRASS if (x, y) in self.targets else C_CLEARED
                elif (x, y) in WALK:
                    fill = C_FLOOR
                else:
                    fill = C_WALL
                c.create_rectangle(px, py, px + CELL - 1, py + CELL - 1, fill=fill, outline=C_GRID)
        # itineraire prevu par le bot (meme BFS que sanctuary.find_path) : points bleus + cadre sur la cible
        try:
            goal, path = t2.find_path(self.pos, self.targets)
            for (x, y) in (path or [])[1:-1]:
                cx = MX + x * CELL + CELL // 2
                cy = MY + y * CELL + CELL // 2
                c.create_oval(cx - 2, cy - 2, cx + 2, cy + 2, fill=C_PATH, outline="")
            if path and len(path) >= 2:
                gx, gy = path[-1]
                c.create_rectangle(MX + gx * CELL + 1, MY + gy * CELL + 1, MX + (gx + 1) * CELL - 2,
                                   MY + (gy + 1) * CELL - 2, outline=C_PATH, width=2)
        except Exception:
            pass
        # case du boss : contour jaune + lettre B
        bx, by = MX + self.boss[0] * CELL, MY + self.boss[1] * CELL
        c.create_rectangle(bx, by, bx + CELL - 1, by + CELL - 1, outline=C_BOSS, width=2)
        c.create_text(bx + CELL // 2, by + CELL // 2 + 1, text="B", font=("Segoe UI", 8, "bold"),
                      fill="#000000")
        # position
        px = MX + self.pos[0] * CELL
        py = MY + self.pos[1] * CELL
        c.create_oval(px + 2, py + 2, px + CELL - 3, py + CELL - 3, fill=C_POS, outline="#500000")
        # graduations
        for x in range(0, GW, 2):
            c.create_text(MX + x * CELL + CELL // 2, MY - 8, text=str(x), font=("Segoe UI", 7),
                          fill="#333333")
        for y in range(0, GH, 2):
            c.create_text(MX - 9, MY + y * CELL + CELL // 2, text=str(y), font=("Segoe UI", 7),
                          fill="#333333")

    def update_labels(self):
        d = self.st
        self.lbl_pos.configure(text=f"Position : ({self.pos[0]}, {self.pos[1]})")
        ld0 = d.get("last_dist")
        self.lbl_dist.configure(text=f"Distance administrateur : {ld0 if ld0 is not None else '?'}"
                                     f"   (attendue pour cette position : {t2.dist_boss(self.pos)})")
        self.lbl_stam.configure(text=f"Endurance : {d.get('stamina')}   Potions : {d.get('potions')}")
        cnt = d.get("counters") or []
        self.lbl_cnt.configure(text="Compteurs : " + ("  |  ".join(cnt) if cnt else "?"))
        self.lbl_rest.configure(text=f"Herbes restantes : {len(self.targets)} / {len(GRASS)}"
                                     f"   (pas : {d.get('steps')})")
        try:
            g, _p = t2.find_path(self.pos, self.targets)
        except Exception:
            g = None
        if g is None:
            self.lbl_goal.configure(text="Prochaine cible : aucune")
        else:
            tag = "   (BOSS - en dernier)" if tuple(g) == self.boss else ""
            self.lbl_goal.configure(text=f"Prochaine cible : ({g[0]}, {g[1]}){tag}")
        ld = d.get("last_dist")
        if ld is not None and not d.get("reset_dist") and int(ld) != t2.dist_boss(self.pos):
            self.lbl_warn.configure(text=f"⚠ Position/distance incohérentes : D lue = {ld}, attendue ="
                                         f" {t2.dist_boss(self.pos)} pour ({self.pos[0]}, {self.pos[1]})\n"
                                         f"→ La recherche (BFS) est valide : ce n'est pas un bug du programme. C'est la position du BOSS\n"
                                         f"  (elle change selon les patches) ou du perso qui est fausse → corrige via « Boss » ou « Changer emplacement ».")
        else:
            self.lbl_warn.configure(text="")

    # -------------------------------------------------------- interactions
    def on_click(self, ev):
        x = int((ev.x - MX) // CELL)
        y = int((ev.y - MY) // CELL)
        if not (0 <= x < GW and 0 <= y < GH):
            return
        if self.place_mode:
            if (x, y) not in WALK:
                self.lbl_mode.configure(text="Case non praticable : choisis une case sol/herbe.")
                return
            self.place_mode = False
            self.btn_place.configure(fg_color=BTN_GRAY)
            self.write_mod(new_pos=(x, y), reset_dist=True)
            self.lbl_mode.configure(text=f"Emplacement corrigé : ({x}, {y}).")
            self.redraw()
            self.update_labels()
            return
        if (x, y) not in GRASS:
            self.lbl_mode.configure(text="Seules les cases herbes (vert/brun) sont cliquables.")
            return
        if (x, y) in self.targets:
            self.targets.discard((x, y))
            msg = f"({x}, {y}) marquée passée (brun)."
        else:
            self.targets.add((x, y))
            msg = f"({x}, {y}) remise disponible (vert)."
        self.write_mod(new_targets=self.targets)
        self.lbl_mode.configure(text=msg)
        self.redraw()
        self.update_labels()

    def on_place(self):
        self.place_mode = not self.place_mode
        self.btn_place.configure(fg_color=BTN_BLUE if self.place_mode else BTN_GRAY)
        self.lbl_mode.configure(text="Mode placement : clique la case où se trouve le perso."
                              if self.place_mode else "")

    # ------------------------------------------------- boss (Administrateur)
    def refresh_boss_menu(self, prefill: bool = False):
        """Rafraichit la liste deroulante des emplacements connus et prefille x/y."""
        opts = []
        for b in list(BOSS_KNOWN) + [self.boss]:
            s = f"({b[0]}, {b[1]})"
            if s not in opts:
                opts.append(s)
        self.oo_boss.configure(values=opts)
        self.var_boss.set(f"({self.boss[0]}, {self.boss[1]})")
        if prefill:
            self.ent_bx.delete(0, "end")
            self.ent_bx.insert(0, str(self.boss[0]))
            self.ent_by.delete(0, "end")
            self.ent_by.insert(0, str(self.boss[1]))

    def _boss_menu_pick(self, choice):
        """Option choisie dans la liste : prefille les champs x/y."""
        try:
            xs, ys = choice.strip("()").split(",")
            self.ent_bx.delete(0, "end")
            self.ent_bx.insert(0, xs.strip())
            self.ent_by.delete(0, "end")
            self.ent_by.insert(0, ys.strip())
        except Exception:
            pass

    def on_boss_apply(self):
        """Change la position de l'Administrateur : ecrit dans le state ("boss", rev+1)
        et l'applique immediatement (carte, distance attendue, itineraire)."""
        txt_x = self.ent_bx.get().strip()
        txt_y = self.ent_by.get().strip()
        try:
            if txt_x and txt_y:
                bx, by = int(txt_x), int(txt_y)
            else:
                xs, ys = self.var_boss.get().strip("()").split(",")
                bx, by = int(xs.strip()), int(ys.strip())
        except Exception:
            self.lbl_boss.configure(text="⚠ Entre x et y (ex : 14 et 11)", text_color="#ff9090")
            return
        if not (0 <= bx < GW and 0 <= by < GH) or not t2.walk(bx, by):
            self.lbl_boss.configure(text=f"⚠ ({bx}, {by}) n'est pas du sol praticable", text_color="#ff9090")
            return
        # Ecrit dans le state (rev+1) pour le bot (sync live) et les prochains lancements.
        if SFILE.exists():
            try:
                d = json.loads(SFILE.read_text(encoding="utf-8"))
            except Exception:
                self.lbl_boss.configure(text="⚠ State illisible — corrige-le avant", text_color="#ff9090")
                return
            if not isinstance(d, dict):
                d = {}
        else:
            d = {}
        if "pos" not in d:
            d = {"pos": [10, 51], "targets": [list(t) for t in sorted(GRASS)], "steps": 0,
                 "counters": None, "stamina": None, "potions": None, "last_dist": None, "rev": 1}
        d["boss"] = [bx, by]
        d["rev"] = int(d.get("rev", 1)) + 1
        self._atomic_write(d)
        t2.set_boss((bx, by))
        self.boss = (bx, by)
        if (bx, by) not in BOSS_KNOWN:
            BOSS_KNOWN.append((bx, by))
        self.refresh_boss_menu(prefill=True)
        running = self.bot_proc is not None and self.bot_proc.poll() is None
        self.lbl_boss.configure(text=f"✓ Boss = ({bx}, {by})" + (" (pris en compte au prochain sync)" if running else ""),
                                text_color="#7ec87e")
        self.redraw()
        self.update_labels()

    def _set_all_grass(self, available: bool):
        """Remet toutes les cases herbes en vert (available=True) ou en marron (False)."""
        if self.bot_proc is not None and self.bot_proc.poll() is None:
            self.lbl_mode.configure(text="Le bot tourne : arrête-le d'abord avant de réinitialiser.")
            return
        if available:
            titre, phrase = "Tout en vert", "Remettre TOUTES les herbes en VERT (disponibles) ?\nLes cases passées (brunes) redeviennent des cibles du bot."
            msg = f"Toutes les herbes remises en vert ({len(GRASS)} cases)."
        else:
            titre, phrase = "Tout en marron", "Marquer TOUTES les herbes en MARRON (passées) ?\nAucune case herbe ne sera ciblée : le bot ira directement au boss " + str(self.boss) + "."
            msg = "Toutes les herbes marquées passées (brunes) — plus que le boss."
        if not messagebox.askyesno(titre, phrase):
            return
        self.targets = set(GRASS) if available else set()
        self.write_mod(new_targets=self.targets)
        self.lbl_mode.configure(text=msg)
        self.redraw()
        self.update_labels()

    def on_reset_green(self):
        self._set_all_grass(True)

    def on_reset_brown(self):
        self._set_all_grass(False)

    def on_back_menu(self):
        if self.bot_proc is not None and self.bot_proc.poll() is None:
            self.lbl_mode.configure(text="Le bot tourne : clique « Arrêter » avant de revenir au menu.")
            return
        try:
            self.root.destroy()
        except Exception:
            pass
        if self._on_back:
            self._on_back()

    def on_start(self):
        if self.bot_proc is not None and self.bot_proc.poll() is None:
            return
        if self.place_mode:
            self.lbl_mode.configure(text="Termine d'abord le placement.")
            return
        try:
            STOPFILE.unlink(missing_ok=True)
        except Exception:
            pass
        out = open(REF / "run_gui.out", "ab")
        args = [sys.executable, "-u", str(SRC / "sanctuary.py"), "--resume"]
        if self.var_force.get():
            args.append("--force")
        self.bot_proc = subprocess.Popen(args,
                                         cwd=str(ROOT), stdout=out, stderr=subprocess.STDOUT,
                                         creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        self.lbl_mode.configure(text=f"Bot lancé (pid {self.bot_proc.pid}).")

    def on_stop(self):
        try:
            STOPFILE.write_text("stop", encoding="ascii")
            self.lbl_mode.configure(text="Arrêt demandé (le bot s'arrête à la fin du pas en cours).")
        except Exception as e:  # noqa: BLE001
            self.lbl_mode.configure(text=f"Erreur arrêt : {e}")

    # ------------------------------------------------------------ polling
    def poll(self):
        try:
            self.load_state()
            sig = (tuple(self.st.get("pos", [])), len(self.targets), self.st.get("rev"),
                   self.st.get("last_dist"), tuple(self.st.get("counters") or []),
                   self.st.get("stamina"), self.st.get("potions"), self.st.get("steps"),
                   tuple(self.st.get("goal") or []), tuple(self.st.get("cap") or []))
            if sig != self._last_sig:
                self._last_sig = sig
                self.redraw()
                self.update_labels()
            running = self.bot_proc is not None and self.bot_proc.poll() is None
            self.lbl_bot.configure(text=f"Bot : {'EN COURS (pid %d)' % self.bot_proc.pid if running else 'arrêté'}",
                                   text_color=FG_OK if running else FG_DIM)
            self.btn_lancer.configure(state="disabled" if running else "normal")
            try:
                lines = LOGFILE.read_text(encoding="utf-8", errors="replace").splitlines()[-11:]
                ltxt = "\n".join(lines)
                if ltxt != self._last_log:
                    self._last_log = ltxt
                    self.logbox.configure(state="normal")
                    self.logbox.delete("1.0", "end")
                    self.logbox.insert("end", ltxt)
                    self.logbox.see("end")
                    self.logbox.configure(state="disabled")
            except Exception:
                pass
        except Exception:
            pass
        self.root.after(600, self.poll)


TOWER_STATE = REF / "tower_state.json"
TOWER_STOP = REF / "stop_tower.txt"
TOWER_LOG = REF / "tower.log"


class TowerApp:
    """Fenetre du bot minijeu « Gravissez la Tour ! » (lance src/tower.py en sous-processus)."""

    def __init__(self, root, on_back=None):
        self.root = root
        self._on_back = on_back
        root.title("Bot Gravissez la Tour - Tower of God: New World")
        root.configure(fg_color=BG_WINDOW)
        root.resizable(False, False)
        self.bot_proc = None
        self._last_sig = None
        self._last_log = None

        panel = ctk.CTkFrame(root, fg_color=BG_WINDOW)
        panel.pack(fill="both", expand=True, padx=18, pady=14)
        head = ctk.CTkFrame(panel, fg_color="transparent")
        head.pack(fill="x")
        ctk.CTkLabel(head, text="Gravissez la Tour ! — bot minijeu", font=("Segoe UI", 14, "bold"),
                     text_color=FG_MAIN, anchor="w").pack(side="left")
        self.btn_menu = ctk.CTkButton(head, text="← Menu", width=84, height=30, font=("Segoe UI", 11),
                                      fg_color="#3a3a3a", hover_color="#4a4a4a", text_color=FG_DIM,
                                      command=self.on_back_menu)
        self.btn_menu.pack(side="right")

        self.lbl_phase = ctk.CTkLabel(panel, text="Phase : ?", font=("Segoe UI", 13, "bold"),
                                      text_color=FG_ACCENT, anchor="w")
        self.lbl_phase.pack(anchor="w", pady=(10, 0))
        self.lbl_runs = ctk.CTkLabel(panel, text="Parties lancées : ?", text_color=FG_DIM,
                                     font=("Segoe UI", 11), anchor="w")
        self.lbl_runs.pack(anchor="w")
        self.lbl_bot = ctk.CTkLabel(panel, text="Bot : arrêté", text_color=FG_DIM,
                                    font=("Segoe UI", 11), anchor="w")
        self.lbl_bot.pack(anchor="w")
        self.lbl_note = ctk.CTkLabel(panel, text="", text_color=FG_WARN, font=("Segoe UI", 11),
                                     anchor="w", justify="left")
        self.lbl_note.pack(anchor="w")

        bf = ctk.CTkFrame(panel, fg_color="transparent")
        bf.pack(anchor="w", pady=10)
        self.btn_start = ctk.CTkButton(bf, text="Lancer", width=110, height=36,
                                       font=("Segoe UI", 12, "bold"),
                                       fg_color=BTN_GREEN, hover_color=BTN_GREEN_H, command=self.on_start)
        self.btn_start.grid(row=0, column=0, padx=(0, 6))
        self.btn_stop = ctk.CTkButton(bf, text="Arrêter", width=110, height=36,
                                      font=("Segoe UI", 12, "bold"),
                                      fg_color=BTN_RED, hover_color=BTN_RED_H, command=self.on_stop)
        self.btn_stop.grid(row=0, column=1, padx=6)

        self.logbox = tk.Text(panel, width=64, height=12, font=("Consolas", 9), state="disabled",
                              bg="#1e1e1e", fg="#c9d1d9", insertbackground="#c9d1d9", relief="flat",
                              highlightthickness=1, highlightbackground=BORDER, highlightcolor=BORDER)
        self.logbox.pack(anchor="w", pady=(4, 0))
        self.poll()

    def on_start(self):
        if self.bot_proc is not None and self.bot_proc.poll() is None:
            return
        try:
            TOWER_STOP.unlink(missing_ok=True)
        except Exception:
            pass
        out = open(REF / "run_tower.out", "ab")
        self.bot_proc = subprocess.Popen([sys.executable, "-u", str(SRC / "tower.py")],
                                         cwd=str(ROOT), stdout=out, stderr=subprocess.STDOUT,
                                         creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))

    def on_stop(self):
        try:
            TOWER_STOP.write_text("stop", encoding="ascii")
        except Exception as e:  # noqa: BLE001
            self.lbl_note.configure(text=f"Erreur arrêt : {e}")

    def on_back_menu(self):
        if self.bot_proc is not None and self.bot_proc.poll() is None:
            self.lbl_note.configure(text="Le bot tourne : clique « Arrêter » avant de revenir au menu.")
            return
        try:
            self.root.destroy()
        except Exception:
            pass
        if self._on_back:
            self._on_back()

    def poll(self):
        try:
            if TOWER_STATE.exists():
                d = json.loads(TOWER_STATE.read_text(encoding="utf-8"))
                sig = (d.get("phase"), d.get("runs"), d.get("note"))
                if sig != self._last_sig:
                    self._last_sig = sig
                    self.lbl_phase.configure(text=f"Phase : {d.get('phase')}")
                    self.lbl_runs.configure(text=f"Parties lancées : {d.get('runs')}")
                    self.lbl_note.configure(text=d.get("note") or "")
            running = self.bot_proc is not None and self.bot_proc.poll() is None
            self.lbl_bot.configure(text=f"Bot : {'EN COURS (pid %d)' % self.bot_proc.pid if running else 'arrêté'}",
                                   text_color=FG_OK if running else FG_DIM)
            self.btn_start.configure(state="disabled" if running else "normal")
            if TOWER_LOG.exists():
                lines = TOWER_LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-12:]
                ltxt = "\n".join(lines)
                if ltxt != self._last_log:
                    self._last_log = ltxt
                    self.logbox.configure(state="normal")
                    self.logbox.delete("1.0", "end")
                    self.logbox.insert("end", ltxt)
                    self.logbox.see("end")
                    self.logbox.configure(state="disabled")
        except Exception:
            pass
        self.root.after(600, self.poll)


def open_tower():
    root = ctk.CTk()
    TowerApp(root, on_back=show_menu)
    root.mainloop()


def open_sanctuary():
    root = ctk.CTk()
    App(root, on_back=show_menu)
    root.mainloop()


def show_menu():
    win = ctk.CTk()
    BotMenu(win, open_sanctuary)
    win.mainloop()


def main():
    if os.environ.get("TOG_GUI_CHILD") != "1" and not is_admin():
        # se relancer en administrateur (l'agent admin n'est pas necessaire)
        env = dict(os.environ)
        env["TOG_GUI_CHILD"] = "1"
        try:
            subprocess.Popen(["powershell", "-NoProfile", "-Command",
                              f"Start-Process -FilePath '{sys.executable}' -ArgumentList '\"{Path(__file__).resolve()}\"' -Verb RunAs"])
            return 0
        except Exception:
            pass
    ctk.set_appearance_mode("dark")
    show_menu()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())