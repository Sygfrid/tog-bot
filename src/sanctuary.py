#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sanctuary.py — bot Sanctuaire basé sur la CARTE FIXE du jeu (retournée verticalement pour coller à l'écran).

Coordonnées : x = colonne 0..23 (vers la droite), y = ligne écran 0..53 (vers le bas).
Touches : z = haut (y-1), s = bas (y+1), q = gauche (x-1), d = droite (x+1).
Itinéraire : marche vers la case HERBE (verte) non visitée la plus proche (BFS sur les cases marchables).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(ROOT / "tools"))

import togbase as tb  # noqa: E402
from togbase import Bot, REF  # noqa: E402

GW, GH = 24, 54
_jm = json.loads((REF / "sanctuary_textassets" / "fd74c42e74501d33253a68a3c81515fd__Sanctuary_Map_Client_01.bin").read_text(encoding="utf-8-sig"))
BASE_WALK = {i: bool(_jm[str(i)]["walkable"]) for i in range(1, GW * GH + 1)}


def base_id(x: int, y: int) -> int:
    """(x,y) repère écran retourné -> id de la carte JSON d'origine (lignes inversées)."""
    return (GH - 1 - y) * GW + x + 1


def walk(x: int, y: int) -> bool:
    return 0 <= x < GW and 0 <= y < GH and BASE_WALK.get(base_id(x, y), False)


def _grass_sets():
    """Herbes = cellules 'Ground_Triggers' des scenes D1/D2/D3, identifiees par leur POSITION monde
    (refs/sanctuary_scenes_bycell.json, genere par tools/scene_tree6.py : 420 cases par difficulte).
    NB : l'ancien fichier sanctuary_scenes_real.json indexait par nom d'objet ('Cell_<id>') qui a des
    doublons -> 11 cases herbes perdues, visibles en beige/blanc sur la carte ; c'est corrige ici."""
    by = json.loads((REF / "sanctuary_scenes_bycell.json").read_text(encoding="utf-8"))
    out = {}
    for name, gd in by.items():
        out[name[-2:]] = {(int(c[0]), int(c[1])) for c in gd.get("Ground_Triggers", [])}
    return out


GRASS = _grass_sets()
TARGETS = set().union(*GRASS.values())   # union D1/D2/D3 (409 cases)
SFILE = REF / "bot2_state.json"
# Emplacement de l'Administrateur (cible de la distance affichee par le jeu).
# Il a bouge entre les patches ((4,5) puis (14,11) le 28/12/2026) : charge depuis
# le champ "boss" du state, sinon BOSS_DEFAULT. A faire EN DERNIER par find_path.
BOSS_DEFAULT = (14, 11)


def _boss_from_state():
    try:
        b = json.loads(SFILE.read_text(encoding="utf-8")).get("boss")
        if isinstance(b, (list, tuple)) and len(b) == 2:
            return (int(b[0]), int(b[1]))
    except Exception:
        pass
    return BOSS_DEFAULT


BOSS = _boss_from_state()


def _bfs_from(start):
    """Distances en nombre de PAS (plus court chemin sur les cases marchables) depuis start."""
    dist = {start: 0}
    q = deque([start])
    while q:
        x, y = q.popleft()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            v = (x + dx, y + dy)
            if v not in dist and walk(*v):
                dist[v] = dist[(x, y)] + 1
                q.append(v)
    return dist


# Distance affichee en haut a gauche du jeu ('NN M') = nombre de PAS reels (BFS)
# jusqu'a l'Administrateur (cible BOSS, configurable : state "boss" ou --boss x y).
# Preuve 28/12/2026 au soir : avec BOSS=(14,11), le BFS collait a 7/7 des mesures
# (rangée 49 : min 52 en x=10) ; l'ancien modele Manhattan vers (4,3) etait faux.
# IMPORTANT : la recherche (BFS/find_path) est validee. Si une distance lue ne
# correspond PAS, ce n'est PAS un probleme de programme : c'est la position du BOSS
# (il bouge selon les patches) ou celle du perso qui est fausse. Les garde-fous de
# run2 arretent le bot dans ce cas ; corriger via la GUI (« Boss » / « Changer
# emplacement »), --boss x y, ou le champ "boss" du state.
_DIST_CACHE = None


def set_boss(xy):
    """Change la cible (Administrateur) et invalide le cache BFS."""
    global BOSS, _DIST_CACHE
    BOSS = (int(xy[0]), int(xy[1]))
    _DIST_CACHE = None


def dist_boss(pos):
    """Distance lue en haut a gauche du jeu = BFS (pas reels) jusqu'a la cible BOSS."""
    global _DIST_CACHE
    if _DIST_CACHE is None:
        _DIST_CACHE = _bfs_from(BOSS)
    return _DIST_CACHE.get(tuple(pos))


def find_path(pos, rem):
    """Itineraire : BFS sur les cases marchables vers la case herbe restante la plus proche
    (en nombre de pas). La case du boss n'est ni traversee ni ciblee tant qu'il reste
    d'autres herbes ; elle n'est visee qu'en dernier. Retourne (goal, path) ou (None, [])."""
    pos = tuple(pos)
    rem = {tuple(c) for c in rem}
    others = rem - {BOSS}
    last = not others
    goals = rem if last else others
    if not goals:
        return None, []
    prev = {pos: None}
    q = deque([pos])
    goal = None
    while q:
        u = q.popleft()
        if u != pos and u in goals:
            goal = u
            break
        x, y = u
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            v = (x + dx, y + dy)
            if v in prev or not walk(*v):
                continue
            if v == BOSS and not last:
                continue  # ne pas passer par la case du boss avant la fin
            prev[v] = u
            q.append(v)
    if goal is None:
        return None, []
    path = []
    u = goal
    while u is not None:
        path.append(u)
        u = prev[u]
    path.reverse()
    return goal, path


JOY = {"left": (66, 794), "up": (115, 744), "right": (165, 794), "down": (115, 843)}
KEY_TO_DIR = {"z": "up", "s": "down", "q": "left", "d": "right"}


class Bot2(Bot):
    # Deplacement au CLAVIER : on utilise Bot.key (pyautogui keyDown/keyUp, PAUSE=0.02).

    def __init__(self, args):
        super().__init__(args)
        self.pos = None
        self.rem = set()
        self.last_dist = None
        self.rev = 0
        self.goal_cur = None
        self.cap_cur = None
        if getattr(args, "resume", False) and SFILE.exists():
            d = json.loads(SFILE.read_text(encoding="utf-8"))
            self.pos = tuple(d["pos"])
            self.rem = {tuple(t) for t in d["targets"]}
            self.steps = d.get("steps", 0)
            self.counters = d.get("counters")
            self.stamina = d.get("stamina")
            self.potions = d.get("potions")
            self.last_dist = d.get("last_dist")
            self.rev = int(d.get("rev", 0))
            self.log(f"REPRISE bot2: pos={self.pos} cibles restantes={len(self.rem)} steps={self.steps} counters={self.counters} stamina={self.stamina}")
        else:
            sx, sy = args.start
            self.pos = (int(sx), int(sy))
            self.rem = set(TARGETS)
            self.log(f"DEMARRAGE bot2: depart={self.pos} cases vertes={len(self.rem)} par difficulte={[(k, len(v)) for k, v in sorted(GRASS.items())]}")

    def save2(self):
        d = {"pos": list(self.pos), "targets": [list(t) for t in sorted(self.rem)], "steps": self.steps,
             "counters": self.counters, "stamina": self.stamina, "potions": self.potions,
             "last_dist": getattr(self, "last_dist", None), "rev": getattr(self, "rev", 0),
             "boss": list(BOSS),
             "goal": list(self.goal_cur) if getattr(self, "goal_cur", None) else None,
             "cap": list(self.cap_cur) if getattr(self, "cap_cur", None) else None}
        tmp = SFILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(d), encoding="utf-8")
        try:
            os.replace(tmp, SFILE)
        except Exception:
            SFILE.write_text(json.dumps(d), encoding="utf-8")

    def read_dist(self, img):
        """Lit la distance a l'administrateur (ex: '27 M') ; None si echec.
        Crop serre d'abord (zone du nombre : x 20..105, y 148..208), puis recadrages plus larges en repli."""
        import cv2
        import re
        for (y0, y1, x0, x1, fx) in ((148, 208, 20, 105, 3), (140, 230, 0, 160, 2.5), (120, 260, 0, 160, 2.5), (150, 230, 0, 120, 3)):
            crop = cv2.resize(img[y0:y1, x0:x1], None, fx=fx, fy=fx, interpolation=cv2.INTER_CUBIC)
            for b, t, sc in self._ocr(crop):
                m = re.search(r"(\d+)\s*M", t)
                if m:
                    return int(m.group(1))
        return None

    def next_step(self):
        """Prochain pas vers la cible (case herbe) non visitée la plus proche (boss en dernier).
        Retourne (cible, (nx,ny), direction écran) ou None."""
        goal, path = find_path(self.pos, self.rem)
        if goal is None or len(path) < 2:
            return None
        nx, ny = path[1]
        dx, dy = nx - self.pos[0], ny - self.pos[1]
        d = "right" if dx > 0 else "left" if dx < 0 else "down" if dy > 0 else "up"
        return goal, (nx, ny), d

    def refill_tout(self):
        """Recharge l'endurance : bouton + -> bouton 'Tout' -> 'Utiliser'."""
        import cv2
        self.log(f"  recharge endurance (Tout) : stamina={self.stamina} potions={self.potions}")
        img = tb.capture()
        if not self.is_map(img):
            img = self.ensure_map()
        self.click(448, 151)   # bouton +
        time.sleep(tb.jit(1.0))
        img = tb.capture()
        if not self.is_refill(img):
            self.log("  popup de recharge non detectee")
            return False
        # lire le texte du popup (quantite) pour le log
        try:
            big = cv2.resize(img[480:560, :], None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
            self.log("    popup avant: " + " | ".join(t for b, t, sc in self._ocr(big)))
        except Exception:
            pass
        self.click(466, 534)   # 'Tout' (a droite)
        time.sleep(tb.jit(0.6))
        img = tb.capture()
        try:
            big = cv2.resize(img[480:560, :], None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
            self.log("    popup apres Tout: " + " | ".join(t for b, t, sc in self._ocr(big)))
        except Exception:
            pass
        self.click(386, 674)   # Utiliser
        time.sleep(tb.jit(1.5))
        img = tb.capture()
        if self.is_combat_screen(img):
            self.resolve_combat(img)
            img = tb.capture()
        if not self.is_refill(img) and not self.is_map(img):
            img = self.handle_unknown(img)
        if self.is_refill(img):
            f = self.match(img, "btn_fermer")
            if f[0] >= tb.THR:
                self.click(f[1], f[2])
                time.sleep(tb.jit(0.8))
                img = tb.capture()
        stam, pot = self.read_top(img)
        if stam is not None:
            self.stamina = stam
        if pot is not None:
            self.potions = pot
        self.log(f"  recharge (Tout) -> stamina={self.stamina} potions={self.potions}")
        return self.stamina is not None and self.stamina > 0

    def do_press(self, d):
        """Un appui clavier (zqsd), attente, capture, gestion popup/combat.
        Retourne (img, diff, kind) ; kind in ('normal','combat','unknown')."""
        before = tb.capture()
        self.key(tb.KEYS[d])
        time.sleep(tb.jit(tb.SETTLE))
        img = tb.capture()
        if self.is_quit_dialog(img):
            img = self.dismiss_quit_dialog()
        if self.is_combat_screen(img):
            self.log(f"    pas {d}: combat déclenché (diff={self.dm(before, img):.1f}%)")
            self.resolve_combat(img)
            img = tb.capture()
            if not self.is_map(img):
                img = self.handle_unknown(img)
            return img, 100.0, "combat"
        if not self.is_map(img):
            self.log(f"    après pas {d}: écran non-carte inattendu")
            img = self.handle_unknown(img)
            return img, 0.0, "unknown"
        return img, self.dm(before, img), "normal"

    def move_verified(self, d):
        """Un pas, verdict par la DISTANCE. Retourne (kind, img, diff, k).
        Rapide : 2 lectures OCR par pas normal (1re lecture apres l'appui, 1 confirmation apres changement)."""
        img = tb.capture()
        diff = 0.0
        for attempt in range(6):
            img, diff, kind = self.do_press(d)
            if kind == "combat":
                return "combat", img, diff, 0
            base = self.last_dist
            if base is None:
                if diff > tb.MOVE_DIFF:
                    return "moved", img, diff, 1
                self.log(f"    [verif] pas {d}: distance inconnue, diff={diff:.1f}% -> bloque")
                return "blocked", img, diff, 0
            # --- 1re lecture (capture fraiche juste apres SETTLE)
            img = tb.capture()
            nd = self.read_dist(img)
            if nd is None:
                # ecran special apparu apres l'appui (combat/popup en retard) ?
                img2 = tb.capture()
                if self.is_quit_dialog(img2):
                    img2 = self.dismiss_quit_dialog()
                if self.is_combat_screen(img2):
                    self.log(f"    pas {d}: combat déclenché (2e capture)")
                    self.resolve_combat(img2)
                    img2 = tb.capture()
                    if not self.is_map(img2):
                        img2 = self.handle_unknown(img2)
                    return "combat", img2, 100.0, 0
                nd = self.read_dist(img2)
                if nd is None:
                    self.log(f"    [verif] pas {d}: distance illisible -> bloque")
                    return "blocked", tb.capture(), diff, 0
                img = img2
            if nd == base:
                # 2e lecture de grace : le HUD peut avoir 0.2-0.4s de retard sur l'appui
                time.sleep(tb.jit(0.35))
                img2 = tb.capture()
                if self.is_combat_screen(img2):
                    self.log(f"    pas {d}: combat déclenché (2e capture)")
                    self.resolve_combat(img2)
                    img2 = tb.capture()
                    if not self.is_map(img2):
                        img2 = self.handle_unknown(img2)
                    return "combat", img2, 100.0, 0
                nd2 = self.read_dist(img2)
                if nd2 is None or nd2 == base:
                    self.log(f"    [verif] pas {d} non effectue (diff={diff:.1f}%, dist={nd} inchangee) -> essai {attempt + 2}")
                    time.sleep(tb.jit(0.15))
                    continue
                nd = nd2
                img = img2
            # --- changement detecte : 1 confirmation a +0.25s ; si ca bouge encore, on attend 2 lectures identiques
            prev = nd
            stable = 0
            moved_again = False
            for k in range(6):
                time.sleep(tb.jit(0.25))
                img2 = tb.capture()
                v = self.read_dist(img2)
                if v is None:
                    continue
                if v == prev:
                    stable += 1
                    if stable >= (2 if moved_again else 1):
                        img = img2
                        break
                else:
                    prev = v
                    nd = v
                    stable = 0
                    moved_again = True
                    img = img2
            dd = nd - base
            if abs(dd) in (1, 2):
                self.last_dist = nd
                if abs(dd) == 2:
                    self.log(f"    [verif] pas {d}: distance {dd:+d} -> DEUX cases parcourues")
                return "moved", img, diff, abs(dd)
            self.log(f"    [verif] ANOMALIE distance {base}->{nd} (delta {dd}) apres {d} depuis {self.pos}")
            return "anomaly", img, diff, 0
        self.log(f"    [verif] pas {d}: toujours pas effectue apres 6 essais")
        return "blocked", img, diff, 0

    def run2(self, max_steps=None, max_minutes=None, force=False):
        t0 = time.time()
        img = self.ensure_map()
        # Toujours (re)lire le HUD en direct : au reprise (--resume), stamina/counters
        # viennent du state et peuvent être perimes (le jeu a rejoue entre deux lances).
        # Ne plus se fier au state ici, sinon un "compteurs pleins" perime arrete le bot.
        self.log("lecture HUD (live)...")
        self.read_hud(img)
        self.log(f"HUD: stamina={self.stamina} potions={self.potions} counters={self.counters}")
        self.last_dist = self.read_dist(img)
        self.goal_cur = None
        self.cap_cur = None
        self.log(f"distance initiale: {self.last_dist} (attendue pour pos={self.pos} : {dist_boss(self.pos)})")
        if self.last_dist is not None and self.last_dist != dist_boss(self.pos):
            self.log(f"  ATTENTION: distance {self.last_dist} incompatible avec pos={self.pos} (attendu {dist_boss(self.pos)}) - la recherche (BFS) est validee, ce n'est PAS un bug de programme : c'est la position du BOSS (il bouge selon les patches) ou du perso qui est fausse. Corrige via la GUI (« Boss » / « Changer emplacement »), --boss x y, ou le champ 'boss' du state")
            self.save2()
            self.log(f"FIN bot2: pos={self.pos} steps={self.steps} reste={len(self.rem)} counters={self.counters} stamina={self.stamina} potions={self.potions} dist={self.last_dist}")
            return
        self.save2()
        STOPFILE = REF / "stop.txt"
        while True:
            # --- synchro avec la GUI (fichier d'etat modifie par l'utilisateur : rev) ---
            try:
                dsk = json.loads(SFILE.read_text(encoding="utf-8"))
                if int(dsk.get("rev", 0)) != int(getattr(self, "rev", 0)):
                    self.rev = int(dsk.get("rev", 0))
                    if "pos" in dsk:
                        self.pos = tuple(dsk["pos"])
                    self.rem = {tuple(t) for t in dsk.get("targets", [])}
                    if dsk.get("reset_dist"):
                        self.last_dist = None
                    b = dsk.get("boss")
                    if isinstance(b, (list, tuple)) and len(b) == 2 and tuple(int(v) for v in b) != BOSS:
                        set_boss(b)
                        self.log(f"  [sync GUI] nouvelle cible Administrateur : {BOSS}")
                    self.log(f"  [sync GUI] pos={self.pos} reste={len(self.rem)} rev={self.rev} boss={BOSS}")
            except Exception:
                pass
            if self.last_dist is None:
                try:
                    nd0 = None
                    for _ in range(4):
                        nd0 = self.read_dist(tb.capture())
                        if nd0 is not None:
                            break
                        time.sleep(tb.jit(0.3))
                    if nd0 is not None:
                        self.last_dist = nd0
                        ok = (nd0 == dist_boss(self.pos))
                        self.log(f"  [sync] last_dist={nd0} pour pos={self.pos} (attendu {dist_boss(self.pos)}) -> {'OK' if ok else 'INCOHERENT'}")
                        if not ok:
                            self.log(f"  ATTENTION: position {self.pos} incompatible avec la distance {nd0} - la recherche (BFS) est validee, ce n'est PAS un bug de programme : c'est la position du BOSS (il bouge selon les patches) ou du perso qui est fausse. Corrige via la GUI (« Boss » / « Changer emplacement ») puis relance ; ou --boss x y / champ 'boss' du state")
                            self.save2()
                            self.log(f"FIN bot2: pos={self.pos} steps={self.steps} reste={len(self.rem)} counters={self.counters} stamina={self.stamina} potions={self.potions} dist={self.last_dist}")
                            return
                except Exception:
                    pass
            if STOPFILE.exists():
                self.log("ARRET demande via refs/stop.txt")
                try:
                    STOPFILE.unlink()
                except Exception:
                    pass
                break
            if max_steps is not None and self.steps >= max_steps:
                self.log(f"limite de pas atteinte ({max_steps}) - arret demande")
                break
            if max_minutes is not None and (time.time() - t0) / 60.0 >= max_minutes:
                self.log(f"limite de temps atteinte ({max_minutes} min) - arret demande")
                break
            if self.counters_full():
                if not force:
                    self.log(f"TOUS LES COMPTEURS SONT PLEINS ! {self.counters}")
                    break
                if not getattr(self, "_full_logged", False):
                    self._full_logged = True
                    self.log(f"COMPTEURS PLEINS {self.counters} - option --force : on continue vers les cibles restantes ({len(self.rem)})")
            if self.pos in self.rem:
                self.rem.discard(self.pos)
                self.log(f"  case herbe {self.pos} nettoyee - reste {len(self.rem)}")
                self.save2()
            if not self.rem:
                self.log(f"TOUTES LES CASES VERTES PARCOURUES. counters={self.counters}")
                break
            if self.stamina is not None and self.stamina <= 0:
                ok = self.refill_tout()
                if not ok:
                    ok = self.refill_tout()
                if not ok:
                    self.log("recharge impossible - arret")
                    break
                time.sleep(tb.jit(0.8))
                img = tb.capture()
            ns = self.next_step()
            if ns is None:
                self.log(f"AUCUNE cible atteignable - reste {len(self.rem)} : {sorted(self.rem)[:12]}")
                break
            goal, (nx, ny), d = ns
            self.goal_cur, self.cap_cur = goal, (nx, ny)
            kind, img, diff, kk = self.move_verified(d)
            self.steps += 1
            if kind == "combat":
                # Combat detecte pendant un pas : tres souvent un popup EN RETARD de la case ou
                # le perso se trouvait deja (il reste sur place) — la case cible (nx,ny) n'a PAS
                # ete foulee et ne doit SURTOUT PAS etre marquee comme traitee (bug constate le
                # 29/12/2026 : 30 cases brunies a tort sur un run). On ne retire (nx,ny) des
                # cibles que si la distance prouve que le perso a AVANCE sur elle.
                # Apres la victoire, le perso reste GENERALEMENT sur sa case, mais il peut AUSSI
                # avancer sur la case cible (observe sur la case du boss : dist 1 -> 0).
                # On tranche avec la distance : nombre de pas (BFS) jusqu'a la case du boss (BOSS).
                stam, _ = self.read_top(img)
                cnt = self.read_counters(img)
                if stam is not None:
                    self.stamina = stam
                if cnt and (self.counters is None or len(cnt) > len(self.counters) or len(cnt) == 5):
                    self.counters = cnt
                time.sleep(tb.jit(0.5))
                img = tb.capture()
                nd = None
                for _ in range(4):
                    nd = self.read_dist(img)
                    if nd is not None:
                        break
                    time.sleep(tb.jit(0.4))
                    img = tb.capture()
                stay_d = dist_boss(self.pos)
                adv_d = dist_boss((nx, ny))
                cible_etat = "inconnue"
                if nd is None:
                    self.log(f"  [combat] distance illisible -> perso suppose reste sur place {self.pos} ; case cible {(nx, ny)} laissee verte")
                elif nd == stay_d:
                    self.last_dist = nd
                    if adv_d == stay_d:
                        cible_etat = "LAISSEE VERTE (AMBIGU : distances identiques, distance illuee ne prouve rien)"
                        self.log(f"  [combat] AMBIGU stay/adv a {stay_d} : perso suppose reste sur {self.pos}, cible {(nx, ny)} laissee verte ; le garde-fou du pas suivant verifiera")
                    else:
                        cible_etat = "LAISSEE VERTE (non foulee)"
                        self.log(f"  [combat] perso reste sur {self.pos} -> case cible {(nx, ny)} laissee verte (non foulee)")
                elif nd == adv_d and adv_d != stay_d:
                    self.last_dist = nd
                    self.pos = (nx, ny)
                    self.rem.discard(self.pos)
                    cible_etat = "nettoyee (le perso a avance sur la case)"
                    self.log(f"  [combat] le perso a AVANCE sur la case cible {(nx, ny)} (dist={nd}) -> pos mise a jour")
                else:
                    self.log(f"  INCOHERENCE apres combat: dist lue={nd}, attendu {stay_d} (reste sur {self.pos}) ou {adv_d} (avance sur {(nx, ny)}) -> ARRET pour verifier. La recherche (BFS) est validee : c'est la position du BOSS (il bouge selon les patches) ou du perso qui est fausse — corrige via la GUI (« Boss » / « Changer emplacement »)")
                    self.save2()
                    break
                self.goal_cur, self.cap_cur = None, None
                self.log(f"  COMBAT termine: stamina={self.stamina} counters={self.counters} | pos={self.pos} (case cible {(nx, ny)} {cible_etat}) dist={self.last_dist} reste={len(self.rem)}")
                self.log(f"step {self.steps}: {d} combat -> pos={self.pos} cap={(nx, ny)} reste={len(self.rem)} stam={self.stamina} counters={self.counters}")
                self.save2()
                continue
            if kind == "anomaly":
                self.log(f"  ANOMALIE mouvement sur pas {d} depuis {self.pos} -> ARRET pour verifier (dist={self.last_dist})")
                self.save2()
                break
            if kind == "moved":
                dx_, dy_ = tb.DIRV[d]
                for _i in range(max(1, kk)):
                    self.pos = (self.pos[0] + dx_, self.pos[1] + dy_)
                    self.rem.discard(self.pos)
                exp = dist_boss(self.pos)
                if self.last_dist is not None and self.last_dist != exp:
                    self.log(f"  INCOHERENCE position/distance: pos={self.pos} -> distance attendue {exp}, lue {self.last_dist} -> ARRET pour verifier. La recherche (BFS) est validee, ce n'est PAS un bug de programme : c'est la position du BOSS (il bouge selon les patches) ou du perso qui est fausse. Corrige via la GUI (« Boss » / « Changer emplacement ») ; ou --boss x y / champ 'boss' du state")
                    self.save2()
                    break
                if self.steps % 25 == 0:
                    stam, _ = self.read_top(img)
                    cnt = self.read_counters(img)
                    if stam is not None:
                        self.stamina = stam
                    if cnt and (self.counters is None or len(cnt) > len(self.counters) or len(cnt) == 5):
                        self.counters = cnt
                    self.log(f"  [check] steps={self.steps} pos={self.pos} stamina={self.stamina} counters={self.counters}")
            else:
                self.log(f"  PAS BLOQUE inattendu: {self.pos} -> {(nx, ny)} dir={d} (carte: libre) diff={diff:.1f}% -> ARRET pour verifier")
                self.save2()
                break
            self.log(f"step {self.steps}: {d} {kind} -> pos={self.pos} cap={goal} reste={len(self.rem)} stam={self.stamina} counters={self.counters} dist={self.last_dist}")
            self.save2()
            time.sleep(tb.jit(0.35))  # pause entre pas : rythme plus calme, laisse le jeu s'aligner
        self.save2()
        self.log(f"FIN bot2: pos={self.pos} steps={self.steps} reste={len(self.rem)} counters={self.counters} stamina={self.stamina} potions={self.potions} dist={self.last_dist}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--reset-state", action="store_true")
    ap.add_argument("--start", nargs=2, type=int, default=[13, 28])
    ap.add_argument("--max-steps", type=int, default=None)
    ap.add_argument("--max-minutes", type=float, default=None)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--force", action="store_true", help="continuer meme si les compteurs sont pleins (ex: aller finir la case du boss)")
    ap.add_argument("--boss", nargs=2, type=int, default=None,
                    help="position de l'Administrateur (x y) ; sinon champ 'boss' du state ou %s" % (BOSS_DEFAULT,))
    a = ap.parse_args()
    if a.boss:
        set_boss(a.boss)
    if a.selftest:
        print("grass sets:", {k: len(v) for k, v in GRASS.items()}, "union:", len(TARGETS), "walkable:", sum(1 for y in range(GH) for x in range(GW) if walk(x, y)))
        for p in [(10, 51), (13, 28)]:
            print(p, "walk", walk(*p), "grass", p in TARGETS)
        print("BOSS (admin):", BOSS, "| dist_boss((9,48)):", dist_boss((9, 48)), "| dist_boss((10,49)):", dist_boss((10, 49)))
        sys.exit(0)
    if a.reset_state and SFILE.exists():
        SFILE.unlink()
    bot = Bot2(a)
    bot.log(f"=== demarrage bot2 admin={tb.ADMIN} args={vars(a)} ===")
    try:
        bot.run2(max_steps=a.max_steps, max_minutes=a.max_minutes, force=a.force)
    except Exception as e:  # noqa: BLE001
        bot.log(f"ARRET SUR ERREUR: {e!r}")
        raise
