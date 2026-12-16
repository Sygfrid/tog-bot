#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Interface graphique du bot Sanctuaire (carte fixe retournée).

- Affiche la carte : murs (bleu nuit), sol (beige), herbes disponibles (vert), herbes déjà passées (brun),
  position du bot (point rouge).
- Temps réel : relit refs/bot2_state.json toutes les 0,6 s et redessine.
- Clic gauche sur une case herbe : bascule disponible (vert) <-> passée (brun).
- Bouton « Changer emplacement » puis clic sur la carte : indique au bot où il se trouve réellement.
- Boutons « Lancer » / « Arrêter » : lance/arrête sanctuary.py.
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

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
BOSS = tuple(t2.BOSS)            # case du boss (4,5) : a faire en dernier
WALK = {(x, y) for y in range(GH) for x in range(GW) if t2.walk(x, y)}
CELL = 15
MX = 16
MY = 16

C_WALL = "#1b1b33"
C_FLOOR = "#efe3b8"
C_GRASS = "#4fb44a"
C_CLEARED = "#7a5a3c"
C_GRID = "#d8d8d8"
C_POS = "#e02020"
C_BOSS = "#ffcc00"
C_PATH = "#1e66ff"


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


class App:
    def __init__(self, root):
        import tkinter as tk

        self.tk = tk
        self.root = root
        root.title("Bot Sanctuaire - Tower of God: New World")
        root.resizable(False, False)
        self.place_mode = False
        self.bot_proc = None
        self._last_sig = None
        self._last_log = None

        cw, ch = GW * CELL, GH * CELL
        self.cw, self.ch = cw, ch
        self.canvas = tk.Canvas(root, width=cw + 2 * MX, height=ch + 2 * MY, bg="#f5f5f5", highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="n")
        self.canvas.bind("<Button-1>", self.on_click)

        panel = tk.Frame(root)
        panel.grid(row=0, column=1, sticky="n", padx=10, pady=8)

        tk.Label(panel, text="Carte fixe du jeu - RETOURNEE verticalement (24x54)", font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w")
        tk.Label(panel, text="x = colonne (droite), y = ligne ecran (bas)", fg="#555").grid(row=1, column=0, sticky="w")
        self.lbl_pos = tk.Label(panel, text="Position : ?", font=("Segoe UI", 10, "bold"), fg="#b00000")
        self.lbl_pos.grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.lbl_dist = tk.Label(panel, text="Distance administrateur : ?")
        self.lbl_dist.grid(row=3, column=0, sticky="w")
        self.lbl_stam = tk.Label(panel, text="Endurance : ?")
        self.lbl_stam.grid(row=4, column=0, sticky="w")
        self.lbl_cnt = tk.Label(panel, text="Compteurs : ?", justify="left")
        self.lbl_cnt.grid(row=5, column=0, sticky="w")
        self.lbl_rest = tk.Label(panel, text="Herbes restantes : ?")
        self.lbl_rest.grid(row=6, column=0, sticky="w")
        self.lbl_goal = tk.Label(panel, text="Prochaine cible : ?", justify="left")
        self.lbl_goal.grid(row=7, column=0, sticky="w")
        self.lbl_warn = tk.Label(panel, text="", fg="#b00000", justify="left")
        self.lbl_warn.grid(row=8, column=0, sticky="w")
        self.lbl_bot = tk.Label(panel, text="Bot : arrêté", justify="left")
        self.lbl_bot.grid(row=9, column=0, sticky="w", pady=(6, 2))
        self.lbl_mode = tk.Label(panel, text="", fg="#0050a0")
        self.lbl_mode.grid(row=10, column=0, sticky="w")

        bf = tk.Frame(panel)
        bf.grid(row=11, column=0, sticky="w", pady=8)
        self.btn_lancer = tk.Button(bf, text="Lancer", width=10, bg="#49d07a", command=self.on_start)
        self.btn_lancer.grid(row=0, column=0, padx=2)
        self.btn_stop = tk.Button(bf, text="Arrêter", width=10, bg="#ff8a80", command=self.on_stop)
        self.btn_stop.grid(row=0, column=1, padx=2)
        self.btn_place = tk.Button(bf, text="Changer emplacement", command=self.on_place)
        self.btn_place.grid(row=0, column=2, padx=2)

        tk.Label(panel, text="Clic sur une case herbe : disponible (vert) <-> passée (brun)\n"
                             "Changer emplacement : puis clic sur la carte (sol praticable)\n"
                             "La case B (jaune) = boss (4,5), faite en dernier ; points bleus = itinéraire prévu.",
                 fg="#666", justify="left").grid(row=12, column=0, sticky="w")

        self.logbox = tk.Text(panel, width=58, height=11, font=("Consolas", 8), state="disabled")
        self.logbox.grid(row=13, column=0, sticky="w", pady=(8, 0))

        # légende (2 lignes)
        lg = tk.Frame(panel)
        lg.grid(row=14, column=0, sticky="w", pady=(6, 0))
        items = ((C_WALL, "mur"), (C_FLOOR, "sol"), (C_GRASS, "herbe a faire"), (C_CLEARED, "herbe passee"),
                 (C_POS, "position"), (C_BOSS, "B = boss (en dernier)"), (C_PATH, "itineraire"))
        for i, (col, lab) in enumerate(items):
            rr, cc = divmod(i, 4)
            c = tk.Canvas(lg, width=12, height=12, highlightthickness=0)
            c.create_rectangle(0, 0, 11, 11, fill=col, outline="#333")
            c.grid(row=rr, column=2 * cc, padx=(6, 2), pady=1)
            tk.Label(lg, text=lab, font=("Segoe UI", 8)).grid(row=rr, column=2 * cc + 1, sticky="w")

        self.st = {}
        self.pos = (10, 51)
        self.targets = set(GRASS)
        self.load_state(initial=True)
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
                c.create_rectangle(MX + gx * CELL + 1, MY + gy * CELL + 1, MX + (gx + 1) * CELL - 2, MY + (gy + 1) * CELL - 2, outline=C_PATH, width=2)
        except Exception:
            pass
        # case du boss : contour jaune + lettre B
        bx, by = MX + BOSS[0] * CELL, MY + BOSS[1] * CELL
        c.create_rectangle(bx, by, bx + CELL - 1, by + CELL - 1, outline=C_BOSS, width=2)
        c.create_text(bx + CELL // 2, by + CELL // 2 + 1, text="B", font=("Segoe UI", 8, "bold"), fill="#000000")
        # position
        px = MX + self.pos[0] * CELL
        py = MY + self.pos[1] * CELL
        c.create_oval(px + 2, py + 2, px + CELL - 3, py + CELL - 3, fill=C_POS, outline="#500000")
        # graduations
        for x in range(0, GW, 2):
            c.create_text(MX + x * CELL + CELL // 2, MY - 8, text=str(x), font=("Segoe UI", 7))
        for y in range(0, GH, 2):
            c.create_text(MX - 9, MY + y * CELL + CELL // 2, text=str(y), font=("Segoe UI", 7))

    def update_labels(self):
        d = self.st
        self.lbl_pos.config(text=f"Position : ({self.pos[0]}, {self.pos[1]})")
        ld0 = d.get("last_dist")
        self.lbl_dist.config(text=f"Distance administrateur : {ld0 if ld0 is not None else '?'}   (attendue pour cette position : {t2.dist_boss(self.pos)})")
        self.lbl_stam.config(text=f"Endurance : {d.get('stamina')}   Potions : {d.get('potions')}")
        cnt = d.get("counters") or []
        self.lbl_cnt.config(text="Compteurs : " + ("  |  ".join(cnt) if cnt else "?"))
        self.lbl_rest.config(text=f"Herbes restantes : {len(self.targets)} / {len(GRASS)}   (pas : {d.get('steps')})")
        try:
            g, _p = t2.find_path(self.pos, self.targets)
        except Exception:
            g = None
        if g is None:
            self.lbl_goal.config(text="Prochaine cible : aucune")
        else:
            tag = "   (BOSS - en dernier)" if tuple(g) == BOSS else ""
            self.lbl_goal.config(text=f"Prochaine cible : ({g[0]}, {g[1]}){tag}")
        ld = d.get("last_dist")
        if ld is not None and not d.get("reset_dist") and int(ld) != t2.dist_boss(self.pos):
            self.lbl_warn.config(text=f"⚠ Position/distance incohérentes : D lue = {ld}, attendue = {t2.dist_boss(self.pos)} pour ({self.pos[0]}, {self.pos[1]})\n→ Arrête le bot et corrige avec « Changer emplacement ».")
        else:
            self.lbl_warn.config(text="")

    # -------------------------------------------------------- interactions
    def on_click(self, ev):
        x = int((ev.x - MX) // CELL)
        y = int((ev.y - MY) // CELL)
        if not (0 <= x < GW and 0 <= y < GH):
            return
        if self.place_mode:
            if (x, y) not in WALK:
                self.lbl_mode.config(text="Case non praticable : choisis une case sol/herbe.")
                return
            self.place_mode = False
            self.btn_place.config(relief="raised")
            self.write_mod(new_pos=(x, y), reset_dist=True)
            self.lbl_mode.config(text=f"Emplacement corrigé : ({x}, {y}).")
            self.redraw()
            self.update_labels()
            return
        if (x, y) not in GRASS:
            self.lbl_mode.config(text="Seules les cases herbes (vert/brun) sont cliquables.")
            return
        if (x, y) in self.targets:
            self.targets.discard((x, y))
            msg = f"({x}, {y}) marquée passée (brun)."
        else:
            self.targets.add((x, y))
            msg = f"({x}, {y}) remise disponible (vert)."
        self.write_mod(new_targets=self.targets)
        self.lbl_mode.config(text=msg)
        self.redraw()
        self.update_labels()

    def on_place(self):
        self.place_mode = not self.place_mode
        self.btn_place.config(relief="sunken" if self.place_mode else "raised")
        self.lbl_mode.config(text="Mode placement : clique la case où se trouve le perso." if self.place_mode else "")

    def on_start(self):
        if self.bot_proc is not None and self.bot_proc.poll() is None:
            return
        if self.place_mode:
            self.lbl_mode.config(text="Termine d'abord le placement.")
            return
        try:
            STOPFILE.unlink(missing_ok=True)
        except Exception:
            pass
        out = open(REF / "run_gui.out", "ab")
        self.bot_proc = subprocess.Popen([sys.executable, "-u", str(SRC / "sanctuary.py"), "--resume"],
                                         cwd=str(ROOT), stdout=out, stderr=subprocess.STDOUT,
                                         creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        self.lbl_mode.config(text=f"Bot lancé (pid {self.bot_proc.pid}).")

    def on_stop(self):
        try:
            STOPFILE.write_text("stop", encoding="ascii")
            self.lbl_mode.config(text="Arrêt demandé (le bot s'arrête à la fin du pas en cours).")
        except Exception as e:  # noqa: BLE001
            self.lbl_mode.config(text=f"Erreur arrêt : {e}")

    # ------------------------------------------------------------ polling
    def poll(self):
        try:
            self.load_state()
            sig = (tuple(self.st.get("pos", [])), len(self.targets), self.st.get("rev"), self.st.get("last_dist"),
                   tuple(self.st.get("counters") or []), self.st.get("stamina"), self.st.get("potions"), self.st.get("steps"),
                   tuple(self.st.get("goal") or []), tuple(self.st.get("cap") or []))
            if sig != self._last_sig:
                self._last_sig = sig
                self.redraw()
                self.update_labels()
            running = self.bot_proc is not None and self.bot_proc.poll() is None
            self.lbl_bot.config(text=f"Bot : {'EN COURS (pid %d)' % self.bot_proc.pid if running else 'arrêté'}",
                                fg="#007a00" if running else "#666")
            self.btn_lancer.config(state="disabled" if running else "normal")
            try:
                lines = LOGFILE.read_text(encoding="utf-8", errors="replace").splitlines()[-11:]
                ltxt = "\n".join(lines)
                if ltxt != self._last_log:
                    self._last_log = ltxt
                    self.logbox.config(state="normal")
                    self.logbox.delete("1.0", "end")
                    self.logbox.insert("end", ltxt)
                    self.logbox.see("end")
                    self.logbox.config(state="disabled")
            except Exception:
                pass
        except Exception:
            pass
        self.root.after(600, self.poll)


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
    import tkinter as tk
    root = tk.Tk()
    App(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
