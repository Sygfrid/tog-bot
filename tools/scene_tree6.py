#!/usr/bin/env python3
"""Reconstruit la carte des herbes par POSITION monde (pas par nom d'objet, qui a des doublons).
Sauvegarde refs/sanctuary_scenes_bycell.json : pour chaque D, cellules par groupe (mapped x,y)."""
import json
import re
from collections import defaultdict, Counter
from pathlib import Path

import UnityPy

BUNDLE = r"D:\Jeux\Netmarble Game\TowerOfGod\tog_Data\bundles\b6dad81e342429ae1b3f8d800d36044d.ab"
env = UnityPy.load(BUNDLE)
byfile = defaultdict(list)
for o in env.objects:
    byfile[getattr(o.assets_file, "name", "?")].append(o)

out = {}
for name in ("BuildPlayer-Sanctuary_Map01_D1", "BuildPlayer-Sanctuary_Map01_D2", "BuildPlayer-Sanctuary_Map01_D3"):
    objs = byfile.get(name, [])
    trs = {}
    go_names = {}
    for o in objs:
        try:
            if o.type.name == "Transform":
                trs[o.path_id] = o.read()
            elif o.type.name == "GameObject":
                go_names[o.path_id] = o.read().m_Name
        except Exception:
            pass
    parent = {}
    for pid, d in trs.items():
        for k in (d.m_Children or []):
            try:
                parent[k.path_id] = pid
            except Exception:
                pass

    def tname(d):
        try:
            return go_names.get(d.m_GameObject.path_id, "?")
        except Exception:
            return "?"

    groups = defaultdict(set)
    unknown = []
    for pid, d in trs.items():
        nm = tname(d)
        if not nm.startswith("Cell_"):
            continue
        gname = tname(trs[parent[pid]]) if parent.get(pid) in trs else "?"
        p = d.m_LocalPosition
        cell = (int(round(p.x + 11.5)), 53 - int(round(p.z + 26.5)))
        groups[gname].add(cell)
        if gname not in ("Walls_Impassable", "Floors_Walkable", "Ground_Triggers"):
            unknown.append((nm, gname, cell))
    print(name[-2:], {k: len(v) for k, v in groups.items()})
    W, F, T = groups["Walls_Impassable"], groups["Floors_Walkable"], groups["Ground_Triggers"]
    print("   overlaps W&F", len(W & F), "W&T", len(W & T), "F&T", len(F & T), "union", len(W | F | T), "hors bornes",
          sum(1 for (x, y) in (W | F | T) if not (0 <= x < 24 and 0 <= y < 54)))
    out[name] = {k: sorted([list(c) for c in v]) for k, v in groups.items()}
Path("refs/sanctuary_scenes_bycell.json").write_text(json.dumps(out), encoding="utf-8")
print("-> refs/sanctuary_scenes_bycell.json")
