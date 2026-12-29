# AGENTS.md — Bots Tower of God: New World

Deux bots Python Windows (GUI customtkinter) : **Sanctuaire** (carte fixe 24×54, 420 cases
herbes, clavier ZQSD, OCR/templates HUD+combats) et **Minijeu « Gravissez la Tour ! »**
(plateforme : le perso saute seul, chaque clic inverse sa direction ; suivi par tête
marron, détection plateformes/bonus). Documentation utilisateur : `README.md` + `docs/`.

## Structure

- `src/tog_gui.py` : interface (menu Sanctuaire/Minijeux, cartes interactives, relance UAC).
  Sanctuaire : `refs/bot2_state.json` (champ `rev`). Minijeu : `refs/tower_state.json`.
- `src/sanctuary.py` : logique du bot Sanctuaire — `BOSS` = Administrateur, **configurable**
  (champ `boss` du state, `--boss x y`, défaut `(14, 11)` ; il change selon les patches),
  toujours en dernier,
  `TARGETS` = 420 cases herbes (`refs/sanctuary_scenes_bycell.json`), `find_path()` = BFS,
  `move_verified()`, `refill_tout()`, `run2()` (boucle principale, option `--force`).
- `src/tower.py` : logique du bot minijeu — `detect_char()` (suivi tête marron v3),
  `detect_platforms()` (gris= cible / pique= piège / micro), `detect_boosts()` (trampoline/
  fusée/banane), `play_step()` (cible + décision de flip), `run()` (boucle titre→jeu→
  résultats→relance). Options `--no-input`, `--max-minutes`.
- `src/togbase.py` : socle — capture de la fenêtre `tog.exe` (558×992), templates, OCR
  RapidOCR, HUD, `resolve_combat()`, `handle_unknown()`, temporisations humanisées
  (`jit()`, `hold_jit()`).
- `tools/` : runtime — `tog_state.py`, `capture_window.py`, `focus_window.py`,
  `admin_agent.py`/`admin_client.py` (agent élevé optionnel), `bot_status.py`,
  `tower_watch.py` (viewer perception minijeu), `tower_calib.py`, `scene_tree6.py`.
  Boîte RE documentée dans `NOTES.md` (calib, ocr_image, scan_bundles, etc.).
- `refs/` : `templates/` + `templates_tower/` (suivis), `sanctuary_textassets/…_01.bin`,
  `sanctuary_scenes_bycell.json`, et fichiers générés (`*state.json`, `*.log`, `stop*.txt`,
  `unknown/`, `tower_calib/`) **ignorés par git**.

## Invariants importants

- La distance `NN M` en haut à gauche du jeu = **nombre de pas BFS** jusqu'à l'Administrateur
  (`BOSS`, configurable — pas Manhattan), via `sanctuary.dist_boss`. Toute position doit
  vérifier `dist_boss(pos) == distance lue`. **Si la distance ne correspond pas, ce n'est pas
  un bug de recherche (BFS validé 7/7 le 28/12/2026) : c'est la position du boss (elle change
  selon les patches → `--boss x y` / champ `boss` / widget « Boss » de la GUI) ou du perso qui
  est fausse.**
- Le perso reste généralement sur sa case après un combat mais **peut avancer sur la case
  cible** : trancher avec la distance (`stay_d` vs `adv_d`).
- Ne jamais casser `pyautogui` pause / focus fenêtre (`_ensure_focus`) ni les zones ROI de
  `match()` (templates à position fixe).
- Dépendances lourdes : demander avant d'en ajouter (cf. `src/requirements.txt`).

### Minijeu (tower.py)

- Le perso **saute tout seul** ; **chaque clic inverse sa direction** (toggle). Le bot ne
  choisit que le MOMENT d'inverser (bord / trou / éloigné), avec cooldowns + verrou
  anti-annulation (2 clics rapides = même direction).
- Suivi du perso par la **tête marron** (couleur unique au perso) — `detect_char()`.
  Les templates perso (`perso_*.png`) sont en `_unused/` (l'arbitre v2 « confirmait » des
  fusées). Ne pas réintroduire de template dans `detect_char`.
- Plateformes : **gris = cible**, **piques = piège JAMAIS visé** (exclusion radicale),
  micro-plateformes = cibles valides, **brown/marron = décor** (non détecté : teinte ≈ tête
  du perso). Bonus visés par priorité : **banane > trampoline > fusée** (`KIND_BONUS`).
- Zone de mort x < 135 / x > 423 : retour forcé au centre. Cible tenue ~0,6 s (anti-zigzag).
- Fenêtre 558×992, ROI x ∈ [15,543], y ∈ [165,885].

## Vérifications

```powershell
python -c "import ast; [ast.parse(open(f,encoding='utf-8').read()) for f in ('src/togbase.py','src/sanctuary.py','src/tog_gui.py','src/tower.py')]"
python src/sanctuary.py --selftest     # doit afficher: grass sets D1/D2/D3 = 420, union 420, walkable 746
python tools/bot_status.py       # résumé de l'état courant + dernières lignes utiles du log
```

## Règles

- **Ne jamais lancer le bot, ni envoyer de vraies touches/clics (pyautogui, `admin_client`) sans
  l'accord explicite de l'utilisateur** : cela pilote son jeu en cours et consomme son endurance.
- Le bot tourne en administrateur (UAC) pour envoyer les entrées au jeu ; l'agent admin
  (`tools/admin_agent.py`, port 50557) est optionnel et peut être arrêté.
- Ne pas exposer logs, captures ni identifiants (`refs/bot2_state.json`, `refs/*.log`,
  `refs/unknown/`, `refs/admin_token.txt`).
- Répondre en français, de façon concise.
