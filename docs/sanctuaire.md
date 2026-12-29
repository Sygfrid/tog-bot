# 🌿 Bot Sanctuaire — *Tower of God: New World*

Bot d'automatisation du mode **Sanctuaire** (client PC) : il parcourt toutes les **cases
herbes** de la carte, résout les combats/coffres, recharge l'endurance avec les potions et
s'arrête quand tous les compteurs du bas sont pleins.

La carte est **fixe** (toujours la même) et connue à l'avance : le bot n'utilise pas de
reconnaissance visuelle des murs, seulement le clavier (ZQSD), des captures d'écran,
quelques templates d'interface et de l'OCR pour lire le HUD.

> ⚠️ Tu dois être **déjà dans le mode Sanctuaire, sur la carte** (pas dans un menu, pas
> dans un combat) avant de lancer le bot. Le bot ne choisit pas la difficulté et ne se
> connecte pas au jeu.

---

## Sommaire

1. [Ce que fait le bot](#ce-que-fait-le-bot)
2. [L'interface en détail](#linterface-en-détail)
3. [Comment le bot travaille pendant un run](#comment-le-bot-travaille-pendant-un-run)
4. [Fin de run, arrêt et reprise](#fin-de-run-arrêt-et-reprise)
5. [Options en ligne de commande](#options-en-ligne-de-commande)
6. [Dépannage](#dépannage)
7. [Détails techniques](#détails-techniques)

---

## Ce que fait le bot

- **Itinéraire automatique** : à chaque pas, il calcule le plus court chemin (BFS sur les
  cases marchables) vers la **case herbe encore à faire la plus proche**.
- **Déplacement au clavier** (`z` haut, `s` bas, `q` gauche, `d` droite — clavier AZERTY) :
  un appui = une case. Chaque déplacement est vérifié en lisant la **distance affichée en
  haut à gauche du jeu** (`NN M`), comparée à la distance attendue sur la carte.
- **Rencontres** : popups « Appuyez pour fermer », écran de combat (« Résultats rapides »),
  écran « Victoire » (flèche retour), écran « Passer > », dialogue « Voulez-vous quitter
  le Sanctuaire ? » (clic « Annuler »)… tout est géré automatiquement.
- **Endurance** : quand elle tombe à 0, il recharge avec les potions via **bouton `+` →
  « Tout » → « Utiliser »** puis ferme le popup.
- **Boss en dernier** : la case de l'**Administrateur** (position **configurable** — elle
  change selon les patches ; défaut actuel (14,11)) n'est ni ciblée ni traversée tant qu'il
  reste d'autres herbes ; elle n'est visitée qu'à la fin.
- **Arrêt automatique** quand les **5 compteurs du bas sont pleins** (ex. `50/50 · 45/45 ·
  1/1 · 20/20 · 3/3`) ou quand **toutes les cases vertes** ont été parcourues.
- **Interface interactive** : carte en temps réel, position du bot, cases vertes/brunes
  cliquables, correction manuelle de la position, itinéraire prévu.
- **Temporisations humanisées** : les attentes et les durées d'appui clavier sont tirées
  au hasard à chaque action (jamais deux runs identiques au milliseconde).

---

## L'interface en détail

### Le menu (à l'ouverture)

Écran d'accueil sombre avec un onglet par bot : **Sanctuaire** (actif, avec résumé de
l'état : herbes restantes, compteurs, endurance) et **Minijeux** (bot
« Gravissez la Tour ! », voir [docs/tour.md](tour.md)).

### La carte (à gauche)

| Couleur / marque | Signification |
|---|---|
| Bleu nuit | Mur (non praticable) |
| Beige clair | Sol praticable sans herbe |
| **Vert** | Case herbe **à faire** (cible du bot) |
| **Brun** | Case herbe **passée / éteinte** (le bot ne la cible plus) |
| **Point rouge** | Position actuelle du bot |
| **Contour jaune + « B »** | Case de l'**Administrateur** (boss, position configurable), traitée **en dernier** |
| **Points bleus + cadre bleu** | Itinéraire prévu par le bot (BFS) et prochaine cible |
| Numéros autour | Coordonnées : `x` = colonne (0→23), `y` = ligne écran (0→53, vers le bas) |

### Le panneau (à droite)

- **Position** : coordonnées du bot sur la carte.
- **Distance administrateur** : dernière distance lue en haut à gauche du jeu (`NN M`) et
  distance **attendue** pour cette position. Les deux doivent être égales.
- **Endurance / Potions**, **Compteurs** (les 5 compteurs du bas du jeu), **Herbes
  restantes / 420** et nombre de pas.
- **Prochaine cible** : case herbe visée et mention `(BOSS - en dernier)` le cas échéant.
- **Avertissement rouge** : `⚠ Position/distance incohérentes` → le bot s'arrête. La
  recherche (BFS) est validée : ce n'est **pas** un bug du programme — c'est la position du
  **boss** (elle change selon les patches) ou du **perso** qui est fausse. Corrige avec
  **« Changer emplacement »** (perso) ou le widget **« Boss »** (Administrateur), puis relance.
- **Bot : EN COURS / arrêté** + les ~10 dernières lignes du journal (`refs/bot.log`).

### Les boutons

- **Lancer** : démarre le bot (`src/sanctuary.py --resume`) dans le dossier du bot.
- **Arrêter** : écrit `refs/stop.txt` ; le bot s'arrête proprement après le pas en cours.
- **Changer emplacement** : passe en mode placement ; clique ensuite la case du sol où se
  trouve réellement le personnage. La position est corrigée et la distance relue.
- **Déplacer le boss** : change la position de l'**Administrateur** (liste déroulante des
  emplacements mémorisés + champs x/y libres). Utile après un patch où l'admin a changé de
  place : sans ça, les distances affichées ne correspondent plus et le bot s'arrête. La
  position est validée (sol praticable), écrite dans l'état et prise en compte immédiatement
  (même pendant un run : le bot se resynchronise).
- **Tout en vert** : remet **toutes** les cases herbes en vert (disponibles) ; les cases
  passées (brunes) redeviennent des cibles du bot.
- **Tout en marron** : marque **toutes** les herbes passées (brunes) ; plus aucune case
  herbe ciblée, le bot va directement au boss.
  Ces deux boutons demandent confirmation et sont refusés tant que le bot tourne.
- **Force (compteurs pleins)** : case à cocher — le bot continue vers les cases vertes
  restantes même quand les 5 compteurs sont pleins (pratique pour aller finir la case du
  boss une fois les compteurs au maximum).
- **← Menu** : ferme la fenêtre Sanctuaire et revient au menu de sélection des bots
  (impossible tant que le bot tourne : clique d'abord « Arrêter »).

### Les clics sur la carte

- **Clic gauche sur une case herbe** : vert → brun (considérée faite) ou brun → vert
  (remise dans les cibles). Modifiable **même pendant un run** : le bot se synchronise
  immédiatement (il relit l'état modifié).
- En mode **Changer emplacement** : un clic sur n'importe quelle case praticable (sol ou
  herbe) définit la position du personnage.

---

## Comment le bot travaille pendant un run

1. **Carte fixe** : la grille 24×54 est chargée au démarrage (`refs/`). Les coordonnées
   écran : `z` = y−1, `s` = y+1, `q` = x−1, `d` = x+1.
2. **Cibles** : les **420 cases herbes** (identiques pour les 3 difficultés). Les cibles
   restantes sont celles encore vertes dans `refs/bot2_state.json`.
3. **Pas suivant** : un **BFS** (parcours en largeur, 4 directions) sur les cases
   marchables depuis la position donne la case herbe restante la plus proche **en nombre
   de pas** (les murs sont contournés, les herbes déjà passées restent praticables). Le
   bot avance d'**une case** vers elle, puis recalcule. La case du **boss** (Administrateur,
   position configurable) est exclue des cibles et des cases traversées tant qu'il reste une autre herbe.
4. **Appui clavier + vérification** : le bot envoie la touche (ZQSD), attend que le
   déplacement se produise et relit la **distance** en haut à gauche du jeu. Cette
   distance est le **nombre de pas (BFS) jusqu'à l'Administrateur** (case du boss) : elle vaut
   exactement la distance attendue sur la carte, ce qui permet de vérifier chaque pas
   (delta ±1 = une case, ±2 = deux cases parcourues d'un coup, 0 = appui perdu → nouvel
   essai). Si la distance lue ne correspond pas → arrêt de sécurité. **Ce n'est pas un bug de
   recherche (le BFS est validé) : c'est la position du boss (il change selon les patches) ou
   du perso qui est enregistrée de travers** → corrige via « Boss » ou « Changer emplacement ».
5. **Événements** : quand un combat/popup/coffre apparaît, il est résolu (clic « Appuyez
   pour fermer », « Résultats rapides », flèche retour de l'écran Victoire, « Passer > »,
   dialogue de sortie → « Annuler »). Après un combat, le perso reste en général sur sa
   case, mais peut **avancer sur la case cible** : le bot tranche en comparant la distance
   lue à celle attendue pour « reste sur place » ou « avance sur la cible ».
6. **Endurance** : à 0, le bot ouvre `+`, clique « Tout », puis « Utiliser », ferme le
   popup et relit endurance/potions.
7. **HUD** : endurance, potions et compteurs sont relus périodiquement (et après chaque
   combat) pour mettre à jour l'état affiché par la GUI.

---

## Fin de run, arrêt et reprise

- **`TOUS LES COMPTEURS SONT PLEINS !`** : les 5 compteurs sont au maximum → le bot
  s'arrête (comportement normal). S'il reste des cibles (ex. le boss), coche **Force**
  dans la GUI ou utilise `--force` (ci-dessous).
- **`TOUTES LES CASES VERTES PARCOURUES`** : plus aucune cible verte → arrêt.
- **`ARRET demande via refs/stop.txt`** : bouton **Arrêter** (ou arrêt manuel).
- **`INCOHERENCE position/distance`** / `ATTENTION: distance X incompatible` : arrêt de
  sécurité, état sauvegardé. La recherche (BFS) n'est pas en cause : c'est la position du
  **boss** (change selon les patches) ou du **perso** qui est fausse. Corrige avec **« Boss »**
  ou **Changer emplacement** (ou clique les cases vertes/brunes) puis relance.
- **`ARRET SUR ERREUR: popup rencontre bloqué`** : un popup n'a pas réagi ; regarde les
  captures `refs/unknown/encounter_*.png` et le journal, ferme le popup à la main puis
  relance (**Lancer** reprend au dernier état sauvegardé).

**Reprise** : chaque pas sauvegarde `refs/bot2_state.json` (position, cibles restantes,
compteurs, endurance, potions, distance). Fermer/rouvrir la GUI ou cliquer **Lancer**
reprend exactement à cet état.

**Repartir de zéro** : ferme la GUI, supprime `refs/bot2_state.json`, relance la GUI :
tout est vert et la position est (10, 51). (Ou, ligne de commande : `--reset-state`.)

---

## Options en ligne de commande

Pour un usage avancé (terminal **administrateur** de préférence ; sans admin, le bot tente
de passer par `tools/admin_agent.py`, voir le README) :

```powershell
python src/sanctuary.py --resume                 # reprend l'état sauvegardé (ce que fait le bouton Lancer)
python src/sanctuary.py --resume --force         # continue même si les compteurs sont pleins (ex. finir le boss)
python src/sanctuary.py --resume --max-steps 50  # limite le nombre de pas
python src/sanctuary.py --resume --max-minutes 10
python src/sanctuary.py --resume --boss 14 11    # force la position de l'Administrateur (sinon : champ "boss" du state)
python src/sanctuary.py --start 10 51            # nouvelle partie depuis (x, y) (état neuf, sans --resume)
python src/sanctuary.py --reset-state            # supprime l'état avant de démarrer
python src/sanctuary.py --selftest               # affiche les compteurs de carte (420 herbes, 746 marchables) et quitte
```

L'interface graphique lance toujours `python src/sanctuary.py --resume` (plus `--force` si
la case « Force » est cochée) : elle utilise donc l'état courant.

> ⚠️ `--start` déclare la position du personnage : si la **distance lue en jeu** ne
> correspond pas à la position déclarée, le bot refuse de démarrer (garde-fou). Indique la
> case où le personnage se trouve **réellement**.

---

## Dépannage

| Symptôme | Cause probable / solution |
|---|---|
| Le bot ne bouge pas / rien ne se passe | La fenêtre du jeu n'est pas au premier plan ou n'est pas `tog.exe` : clique dans le jeu puis relance. Vérifie que le jeu est sur la carte. |
| `Le bot s'arrête avec ATTENTION: distance X incompatible…` | Position du perso ou du **boss** ≠ réalité (la recherche BFS est validée, ce n'est pas un bug) : clique **Changer emplacement** (perso) ou **Déplacer le boss** (Administrateur, il change selon les patches). |
| Le bot s'arrête sur `INCOHERENCE position/distance` | Même chose : un pas n'a pas été vérifié ; corrige l'emplacement (ou le boss) et relance (état sauvegardé). |
| `AUCUNE cible atteignable` | Les cases vertes restantes sont inaccessibles (mur/erreur de position) : corrige l'emplacement ou éteins-les. |
| `popup rencontre bloqué` | Le popup n'a pas réagi aux clics (tentatives Espace / clic centre / Entrée / Échap incluses) : ferme-le à la main, regarde `refs/unknown/`, relance. |
| `ECRAN INCONNU` | Écran non prévu : capture dans `refs/unknown/unknown_*.png`, le bot tente un clic sur un bouton texte ou au centre ; complète au besoin. |
| Rien ne s'ouvre après le `.bat` | `pythonw` absent du `PATH` : installe Python avec l'option « Add python.exe to PATH », ou lance `python src/tog_gui.py` en ligne de commande. |
| Les touches ne répondent pas dans le jeu | Refuse l'UAC → relance et accepte l'invite ; ou le jeu n'a pas le focus (le bot le refocalise à chaque touche). |
| `ModuleNotFoundError` | `pip install -r src/requirements.txt` dans le même Python que celui qui lance le bot. |
| Le bot ne trouve pas la fenêtre du jeu | Le processus doit s'appeler `tog.exe` (lanceur Netmarble). Sinon adapte `find_window(None, "tog.exe")` dans `tools/tog_state.py`. |

**Réglages utiles** (dans `src/togbase.py` / `src/sanctuary.py`) :
- `SETTLE` (0,80 s) : temps d'attente après un appui clavier avant de lire le HUD ;
- `HOLD_LO` / `HOLD_HI` (0,08–0,12 s) : bande de durée d'appui clavier aléatoire ; si des
  retries « pas non effectue » augmentent, monte `HOLD_LO` ;
- `THR` (0,70) : seuil de correspondance des templates.

---

## Détails techniques

- **Carte** : grille `24 × 54` avec **746 cases marchables** (420 herbes + 326 sols) et
  550 murs, chargée depuis `refs/` au démarrage.
- **Distance du HUD** : le nombre `NN M` en haut à gauche du jeu est le **nombre de pas du
  plus court chemin (BFS)** jusqu'à l'**Administrateur** (case du boss, position configurable
  selon les patches — champ `boss` de l'état, `--boss x y`, widget « Boss » de la GUI) — ce
  n'est pas la distance de Manhattan (elles coïncident en terrain dégagé mais diffèrent près
  des murs). Le bot précalcule cette table et s'en sert pour vérifier chaque pas et la
  cohérence de la position ; une divergence = position du boss/perso erronée, pas un bug de
  recherche.
- **Vitesse** : ~2,5 s par pas en marche normale (capture, appui + attente, vérifications
  et lectures OCR). Un run complet de ~420 pas prend ~17–20 min hors combats.
- **Fichiers** : état `refs/bot2_state.json`, journal `refs/bot.log`, arrêt `refs/stop.txt`,
  templates `refs/templates/`.
