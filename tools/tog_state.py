#!/usr/bin/env python3
"""Helpers live pour Tower of God : fenêtre, capture, OCR, état, clics/claviers via agent admin."""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from rapidocr_onnxruntime import RapidOCR

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from capture_window import find_window, client_rect_screen, capture_client, save_png  # noqa: E402
from focus_window import focus, get_foreground  # noqa: E402
from admin_client import send as agent_send  # noqa: E402

_OCR = None


def ocr_engine():
    global _OCR
    if _OCR is None:
        _OCR = RapidOCR()
    return _OCR


def norm(s: str) -> str:
    s = s.lower()
    for a, b in (("é", "e"), ("è", "e"), ("ê", "e"), ("à", "a"), ("ç", "c"), ("ù", "u"), ("î", "i"), ("ô", "o")):
        s = s.replace(a, b)
    return s


def game_hwnd():
    wins = find_window(None, "tog.exe")
    if not wins:
        return None
    return wins[0][0]


def client_origin():
    h = game_hwnd()
    x, y, w, hh = client_rect_screen(h)
    return h, x, y, w, hh


def capture():
    h = game_hwnd()
    return capture_client(h)


def click_client(bx, by):
    h, x, y, w, hh = client_origin()
    return agent_send({"cmd": "click", "x": int(x + bx), "y": int(y + by)})


def key_client(key, hold=0.08):
    return agent_send({"cmd": "key", "key": key, "hold": hold})


def ocr_blocks(img, conf=0.3):
    res, _ = ocr_engine()(img)
    out = []
    for box, text, score in (res or []):
        if score < conf:
            continue
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        out.append({"t": text, "s": score, "cx": sum(xs) / 4, "cy": sum(ys) / 4,
                    "x0": min(xs), "y0": min(ys), "x1": max(xs), "y1": max(ys)})
    return out


def parse_hud(img, blocks=None):
    """Lit le HUD de la carte : endurance, potions, compteurs, distance."""
    if blocks is None:
        blocks = ocr_blocks(img)
    joined = " | ".join(b["t"] for b in blocks)
    j = norm(joined)
    info = {"blocks": blocks, "joined": joined}
    m = re.search(r"\b(\d+)\s*/\s*30\b", joined)
    info["stam"] = int(m.group(1)) if m else None
    m = re.search(r"[x×]\s*(\d+)", joined, re.I)
    info["potions"] = int(m.group(1)) if m else None
    counters = re.findall(r"\b(\d+)\s*/\s*(\d+)\b", joined)
    info["counters"] = [f"{a}/{b}" for a, b in counters if b in ("50", "45", "20", "3", "1")]
    # distance : crop en haut à gauche, upscalé
    crop = img[140:230, 0:130]
    big = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    res, _ = ocr_engine()(big)
    dist = None
    for b, t, s in (res or []):
        mm = re.search(r"(\d+)\s*M\b", t)
        if mm:
            dist = int(mm.group(1))
    info["dist"] = dist
    # état
    state = "other"
    if info["stam"] and len(info["counters"]) >= 4 and "sanctuaire" in j:
        state = "map"
    if "appuyez" in j and "fermer" in j:
        state = "encounter"
    if "resultats rapides" in j or "resultats" in j and "rapides" in j:
        state = "battle"
    if "victoire" in j or "vaincu" in j:
        state = "victory"
    if "participer au combat" in j and state == "other":
        state = "battle"
    info["state"] = state
    return info


def resolve_combat(max_loops=14, verbose=True, log=None):
    """Depuis un écran de rencontre/combat/victoire, revient à la carte. Retourne l'info HUD finale."""
    def P(*a):
        msg = " ".join(str(x) for x in a)
        if verbose:
            print(msg, flush=True)
        if log is not None:
            log.append(msg)

    last = None
    for it in range(max_loops):
        h, x, y, w, hh = client_origin()
        img = capture()
        info = parse_hud(img)
        st = info["state"]
        P(f"[resolve {it}] state={st} stam={info['stam']} dist={info['dist']} counters={info['counters']}")
        if st == "map":
            return info
        blocks = info["blocks"]
        j = norm(info["joined"])
        if st == "encounter" or "appuyez" in j:
            # clic sur le texte "Appuyez pour fermer" (sinon centre)
            tgt = None
            for b in blocks:
                if "appuyez" in norm(b["t"]) or "fermer" in norm(b["t"]):
                    tgt = b
                    break
            if tgt:
                P("  clic 'Appuyez pour fermer' @", round(tgt["cx"]), round(tgt["cy"]))
                click_client(tgt["cx"], tgt["cy"])
            else:
                P("  clic centre (popup)")
                click_client(w / 2, hh / 2)
            time.sleep(1.3)
            continue
        if st == "battle":
            tgt = None
            for b in blocks:
                if "resultats" in norm(b["t"]) or "rapides" in norm(b["t"]):
                    tgt = b
                    break
            if tgt:
                P("  clic 'Resultats rapides' @", round(tgt["cx"]), round(tgt["cy"]))
                click_client(tgt["cx"], tgt["cy"])
                time.sleep(2.5)
                continue
            for b in blocks:
                if "participer" in norm(b["t"]):
                    P("  clic 'Participer au combat' @", round(b["cx"]), round(b["cy"]))
                    click_client(b["cx"], b["cy"])
                    time.sleep(2.5)
                    break
            continue
        if st == "victory":
            # flèche retour en bas à gauche (~6.5% w, ~96.5% h)
            bx, by = int(w * 0.065), int(hh * 0.965)
            P("  clic fleche retour @", bx, by)
            click_client(bx, by)
            time.sleep(1.2)
            continue
        # état inconnu : clic centre prudemment puis on regarde
        P("  etat inconnu, OCR:", info["joined"][:200])
        click_client(w / 2, hh / 2)
        time.sleep(1.2)
    return parse_hud(capture())


if __name__ == "__main__":
    h, x, y, w, hh = client_origin()
    print(f"client=({x},{y}) {w}x{hh} fg={get_foreground()}")
    info = parse_hud(capture())
    print("state", info["state"], "stam", info["stam"], "dist", info["dist"], "counters", info["counters"], "potions", info["potions"])
    if info["state"] != "map":
        info = resolve_combat()
        print("APRES:", info["state"], "stam", info["stam"], "dist", info["dist"], "counters", info["counters"])
