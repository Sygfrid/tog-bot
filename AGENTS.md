# AGENTS.md — Bot Sanctuaire (Tower of God: New World)

Bot Python Windows (GUI tkinter) qui automatise le mode Sanctuaire : carte fixe 24×54,
420 cases herbes, déplacement clavier ZQSD, OCR/templates pour le HUD et les combats.

## Structure

- `src/tog_gui.py` : interface (carte interactive, Lancer/Arrêter, Changer emplacement, relance UAC).
  Lit/écrit `refs/bot2_state.json` (champ `rev` pour la synchro GUI ↔ bot).
- `src/sanctuary.py` : logique du bot — `BOSS = (4, 5)` (toujours en dernier), `TARGETS` = 420 cases
  herbes (`refs/sanctuary_scenes_bycell.json`), `find_path()` = BFS, `move_verified()`,
  `refill_tout()`, `run2()` (boucle principale, option `--force`).
- `src/togbase.py` : socle — capture de la fenêtre `tog.exe` (558×992), templates (`refs/templates/`),
  OCR RapidOCR, lecture du HUD, `resolve_combat()`, `handle_unknown()`.
- `tools/` : `tog_state.py` (capture/OCR/HUD), `capture_window.py`, `focus_window.py`,
  `admin_agent.py`/`admin_client.py` (agent élevé optionnel), `bot_status.py`.
- `refs/` : `templates/*.png`, `sanctuary_textassets/…_01.bin` (walkable JSON),
  `sanctuary_scenes_bycell.json` (herbes), et fichiers générés (`bot2_state.json`, `bot.log`,
  `stop.txt`, `unknown/`) **ignorés par git**.

## Invariants importants

- La distance `NN M` en haut à gauche du jeu = **nombre de pas BFS** jusqu'à (4,5), pas Manhattan
  (`sanctuary.dist_boss`). Toute position doit vérifier `dist_boss(pos) == distance lue`.
- Le perso reste généralement sur sa case après un combat mais **peut avancer sur la case
  cible** : trancher avec la distance (`stay_d` vs `adv_d`).
- Ne jamais casser `pyautogui` pause / focus fenêtre (`_ensure_focus`) ni les zones ROI de
  `match()` (templates à position fixe).
- Dépendances lourdes : demander avant d'en ajouter (cf. `src/requirements.txt`).

## Vérifications

```powershell
python -c "import ast; [ast.parse(open(f,encoding='utf-8').read()) for f in ('src/togbase.py','src/sanctuary.py','src/tog_gui.py')]"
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
