#!/usr/bin/env python3
"""Resume rapide de l'etat du bot (pour le suivi)."""
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))
import sanctuary as t2  # noqa: E402

REF = ROOT / "refs"


def main():
    d = json.loads((REF / "bot2_state.json").read_text(encoding="utf-8"))
    rem = {tuple(t) for t in d.get("targets", [])}
    pos = tuple(d.get("pos", []))
    print("heure:", time.strftime("%H:%M:%S"))
    print("state: pos=%s D=%s (attendu %s) reste=%d/%d boss=%s steps=%s rev=%s" % (
        pos, d.get("last_dist"), t2.dist_boss(pos), len(rem), len(t2.TARGETS), t2.BOSS in rem, d.get("steps"), d.get("rev")))
    print("counters:", d.get("counters"), "stam/pot:", d.get("stamina"), d.get("potions"))
    try:
        g, p = t2.find_path(pos, rem)
        print("cible: %s  chemin len=%d  cap=%s" % (g, len(p), p[1] if len(p) > 1 else None))
    except Exception as e:  # noqa: BLE001
        print("find_path err:", e)
    lines = (REF / "bot.log").read_text(encoding="utf-8", errors="replace").splitlines()
    keys = ("COMBAT termine", "recharge", "INCOHERENCE", "ATTENTION", "ANOMALIE", "ARRET", "FIN bot2", "TOUS LES COMPTEURS",
            "TOUTES LES CASES", "AVANCE", "DEUX cases", "PAS BLOQUE", "AUCUNE", "ERREUR", "popup", "non effectue", "[sync GUI]")
    last = [l for l in lines[-400:] if any(k in l for k in keys)]
    for l in last[-8:]:
        print("  LOG", l[:200])
    tail = [l for l in lines[-3:]]
    for l in tail:
        print("  ...", l[:160])


if __name__ == "__main__":
    main()
