# Bot Sanctuaire — *Tower of God: New World*

Bot d'automatisation du mode **Sanctuaire** (client PC) avec **interface graphique** :
il parcourt toutes les **cases herbes** de la carte, résout les combats/coffres, recharge
l'endurance avec les potions et s'arrête quand tous les compteurs du bas sont pleins.
La carte est **fixe** (toujours la même) et connue à l'avance : le bot n'utilise pas de
reconnaissance visuelle des murs, seulement le clavier (ZQSD), des captures d'écran,
quelques templates d'interface et de l'OCR pour lire le HUD.

> ⚠️ **Avertissement** — Ce bot est un projet personnel non officiel, sans lien avec
> Netmarble. Il pilote le jeu comme le ferait un joueur (capture d'écran + clavier/souris
> simulés, aucune injection mémoire ni contournement d'anti-cheat), mais l'automatisation
> peut être contraire aux conditions d'utilisation du jeu : **utilise-le à tes risques**.
> Le bot ne choisit pas la difficulté et ne se connecte pas au jeu : tu dois être
> **déjà dans le mode Sanctuaire, sur la carte**, avant de le lancer.

---

## Sommaire

1. [Ce que fait le bot](#ce-que-fait-le-bot)
2. [Prérequis](#prérequis)
3. [Installation](#installation)
4. [Démarrage rapide](#démarrage-rapide)
5. [L'interface en détail](#linterface-en-détail)
6. [Comment le bot travaille pendant un run](#comment-le-bot-travaille-pendant-un-run)
7. [Fin de run, arrêt et reprise](#fin-de-run-arrêt-et-reprise)
8. [Options en ligne de commande](#options-en-ligne-de-commande)
9. [Fichiers et dossiers](#fichiers-et-dossiers)
10. [Dépannage](#dépannage)
11. [Détails techniques (carte, itinéraire, distance)](#détails-techniques-carte-itinéraire-distance)
12. [Régénérer les données de carte (développeurs)](#régénérer-les-données-de-carte-développeurs)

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
- **Boss en dernier** : la case du boss **(4,5)** (l'Administrateur) n'est ni ciblée ni
  traversée tant qu'il reste d'autres herbes ; elle n'est visitée qu'à la fin.
- **Arrêt automatique** quand les **5 compteurs du bas sont pleins** (ex. `50/50 · 45/45 ·
  1/1 · 20/20 · 3/3`) ou quand **toutes les cases vertes** ont été parcourues.
- **Interface interactive** : carte en temps réel, position du bot, cases vertes/brunes
  cliquables, correction manuelle de la position, itinéraire prévu.

---

## Prérequis

- **Windows 10/11** (le bot utilise l'API Windows pour trouver/focaliser la fenêtre du jeu).
- **Python 3.10+** (testé avec Python 3.11, 64 bits) avec `python` et `pythonw` dans le `PATH`.
- Le jeu **Tower of God: New World** (client PC, processus `tog.exe`) installé et lancé.
- Le jeu doit être **dans le mode Sanctuaire, sur la carte** (pas dans un menu, pas dans un
  combat), avec les conditions suivantes :
  - fenêtre du jeu en **558 × 992** (zone cliente, réglage par défaut) et **mise à l'échelle
    Windows à 100 %** (les coordonnées et les templates sont calibrés pour cette taille) ;
  - clavier **AZERTY** (touches ZQSD). Sur un autre clavier, adapte `KEYS` dans `src/togbase.py` ;
  - une **résolution d'écran** suffisante pour afficher la fenêtre du jeu et celle du bot.
- **Droits administrateur** : la fenêtre du bot se relance d'elle-même en administrateur
  (accepte l'invite **UAC**) pour pouvoir envoyer les clics et les touches au jeu.
- **Ne touche ni à la souris ni au clavier** pendant un run : le bot pilote le jeu et remet
  la fenêtre du jeu au premier plan à chaque touche.

---

## Installation

```powershell
# 1. Récupère le dossier du bot (clone git ou copie du dossier)
cd E:\Bot\TOG

# 2. Installe les dépendances Python
pip install -r src/requirements.txt
```

Les dépendances sont : `opencv-python`, `numpy`, `mss`, `pyautogui`, `pillow`,
`rapidocr-onnxruntime` (OCR, modèles inclus dans le paquet) et `customtkinter`
(interface moderne, thème sombre). `tkinter` est fourni avec Python.

Les données nécessaires sont déjà dans le dépôt :
`refs/templates/*.png` (boutons/popups du jeu), `refs/sanctuary_textassets/…_01.bin`
(carte marchable 24×54) et `refs/sanctuary_scenes_bycell.json` (les 420 cases herbes).

---

## Démarrage rapide

1. Lance le jeu, entre dans le **Sanctuaire** et choisis ta difficulté **manuellement**.
   Attends d'être sur la carte, personnage posé sur une case (pas en combat, pas de popup).
2. Double-clique sur **`Lancer_Bot_Sanctuaire.bat`** (ou lance `python src/tog_gui.py`).
   Accepte l'**UAC** : le **menu de sélection des bots** s'ouvre (carte **Sanctuaire** +
   « autres bots bientôt »). Clique **« Lancer le bot Sanctuaire »** : la fenêtre
   **« Bot Sanctuaire - Tower of God: New World »** (thème sombre) s'ouvre.
3. **Vérifie le point rouge** sur la carte : il doit être sur la case où se trouve ton
   personnage. S'il est décalé : clique **« Changer emplacement »** puis clique la case
   exacte du personnage sur la carte (la distance affichée est alors relue et vérifiée).
4. Ajuste éventuellement les cases herbes : **clic gauche** sur une case herbe =
   bascule **vert (à faire) ↔ brun (passée)**. Les cases vertes sont les cibles du bot.
5. Clique **« Lancer »**. Le bot se déplace tout seul, résout les événements et met la
   carte à jour en temps réel. **« Arrêter »** demande un arrêt propre (à la fin du pas en
   cours). L'état est sauvegardé : un nouveau clic sur **« Lancer »** reprend où il en était.

> À la **première ouverture** (sans `refs/bot2_state.json`), la carte est créée avec
> **toutes les cases herbes vertes** et la position au point de départ **(10, 51)**.

---

## L'interface en détail

### Le menu (à l'ouverture)

Écran d'accueil sombre avec une carte par bot : **Sanctuaire** (active, avec résumé de
l'état : herbes restantes, compteurs, endurance) et une carte **« Autres bots — bientôt »**
désactivée. Le bouton **« Lancer le bot Sanctuaire »** ouvre la fenêtre de la carte.

### La carte (à gauche)

| Couleur / marque | Signification |
|---|---|
| Bleu nuit | Mur (non praticable) |
| Beige clair | Sol praticable sans herbe |
| **Vert** | Case herbe **à faire** (cible du bot) |
| **Brun** | Case herbe **passée / éteinte** (le bot ne la cible plus) |
| **Point rouge** | Position actuelle du bot |
| **Contour jaune + « B »** | Case du **boss (4,5)**, traitée **en dernier** |
| **Points bleus + cadre bleu** | Itinéraire prévu par le bot (BFS) et prochaine cible |
| Numéros autour | Coordonnées : `x` = colonne (0→23), `y` = ligne écran (0→53, vers le bas) |

### Le panneau (à droite)

- **Position** : coordonnées du bot sur la carte.
- **Distance administrateur** : dernière distance lue en haut à gauche du jeu (`NN M`) et
  distance **attendue** pour cette position. Les deux doivent être égales.
- **Endurance / Potions**, **Compteurs** (les 5 compteurs du bas du jeu), **Herbes
  restantes / 420** et nombre de pas.
- **Prochaine cible** : case herbe visée et mention `(BOSS - en dernier)` le cas échéant.
- **Avertissement rouge** : `⚠ Position/distance incohérentes` → le bot s'arrête ; corrige
  la position avec **« Changer emplacement »** puis relance.
- **Bot : EN COURS / arrêté** + les ~10 dernières lignes du journal (`refs/bot.log`).

### Les boutons

- **Lancer** : démarre le bot (`src/sanctuary.py --resume`) dans le dossier du bot.
- **Arrêter** : écrit `refs/stop.txt` ; le bot s'arrête proprement après le pas en cours.
- **Changer emplacement** : passe en mode placement ; clique ensuite la case du sol où se
  trouve réellement le personnage. La position est corrigée et la distance relue.
- **Tout en vert** : remet **toutes** les cases herbes en vert (disponibles) ; les cases
  passées (brunes) redeviennent des cibles du bot.
- **Tout en marron** : marque **toutes** les herbes passées (brunes) ; plus aucune case
  herbe ciblée, le bot va directement au boss (4,5).
  Ces deux boutons demandent confirmation et sont refusés tant que le bot tourne.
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

1. **Carte fixe** : la grille 24×54 vient des fichiers du jeu (JSON `walkable` +
   scènes Unity) et est affichée **retournée verticalement** (x = colonne vers la droite,
   y = ligne vers le bas ; `z` = y−1, `s` = y+1, `q` = x−1, `d` = x+1).
2. **Cibles** : les **420 cases herbes** (identiques pour les 3 difficultés). Les cibles
   restantes sont celles encore vertes dans `refs/bot2_state.json`.
3. **Pas suivant** : un **BFS** (parcours en largeur, 4 directions) sur les cases
   marchables depuis la position donne la case herbe restante la plus proche **en nombre
   de pas** (les murs sont contournés, les herbes déjà passées restent praticables). Le
   bot avance d'**une case** vers elle, puis recalcule. La case du **boss (4,5)** est
   exclue des cibles et des cases traversées tant qu'il reste une autre herbe.
4. **Appui clavier + vérification** : le bot envoie la touche (ZQSD), attend que le
   déplacement se produise et relit la **distance** en haut à gauche du jeu. Cette
   distance est le **nombre de pas (BFS) jusqu'à la case du boss (4,5)** : elle vaut
   exactement `dist_boss(position)` sur la carte, ce qui permet de vérifier chaque pas
   (delta ±1 = une case, ±2 = deux cases parcourues d'un coup, 0 = appui perdu → nouvel
   essai). Si la distance lue ne correspond pas à la position → arrêt de sécurité.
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
  s'arrête (comportement normal). S'il reste des cibles (ex. le boss), voir `--force`
  ci-dessous.
- **`TOUTES LES CASES VERTES PARCOURUES`** : plus aucune cible verte → arrêt.
- **`ARRET demande via refs/stop.txt`** : bouton **Arrêter** (ou arrêt manuel).
- **`INCOHERENCE position/distance`** / **`ANOMALIE`** / **`PAS BLOQUE inattendu`** :
  arrêt de sécurité, état sauvegardé. Vérifie la position dans le jeu, corrige avec
  **Changer emplacement** (ou clique les cases vertes/brunes) puis relance.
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
de passer par `tools/admin_agent.py`, voir plus bas) :

```powershell
python src/sanctuary.py --resume                 # reprend l'état sauvegardé (ce que fait le bouton Lancer)
python src/sanctuary.py --resume --force         # continue même si les compteurs sont pleins (ex. finir le boss)
python src/sanctuary.py --resume --max-steps 50  # limite le nombre de pas
python src/sanctuary.py --resume --max-minutes 10
python src/sanctuary.py --start 10 51            # nouvelle partie depuis (x, y) (état neuf, sans --resume)
python src/sanctuary.py --reset-state            # supprime l'état avant de démarrer
python src/sanctuary.py --selftest               # affiche les compteurs de carte (420 herbes, 746 marchables) et quitte
```

L'interface graphique lance toujours `python src/sanctuary.py --resume` : elle utilise donc
l'état courant (position, cases vertes/brunes, compteurs).

---

## Fichiers et dossiers

```
E:\Bot\TOG\
├─ Lancer_Bot_Sanctuaire.bat   Raccourci de lancement (lance src/tog_gui.py avec pythonw)
├─ README.md                   Ce document
├─ AGENTS.md                   Instructions projet pour les agents de développement
├─ src/                        Code du bot
│  ├─ tog_gui.py               Interface graphique (customtkinter) : menu + carte + relance UAC
│  ├─ sanctuary.py               Bot Sanctuaire : carte fixe, BFS, déplacements, combats, recharge
│  ├─ togbase.py               Socle : capture/OCR HUD, templates, résolution des combats/popups
│  └─ requirements.txt         Dépendances Python
├─ refs/
│  ├─ templates/*.png          Templates d'interface (boutons, popups, titres…)
│  ├─ sanctuary_textassets/
│  │  └─ …__Sanctuary_Map_Client_01.bin   JSON "walkable" de la carte 24×54
│  ├─ sanctuary_scenes_bycell.json        Les 420 cellules herbes (par difficulté)
│  ├─ bot2_state.json          (généré) état sauvegardé du bot
│  ├─ bot.log                  (généré) journal complet
│  ├─ stop.txt                 (généré) demande d'arrêt
│  └─ unknown/                 (généré) captures des écrans non reconnus / diagnostics
├─ tools/
│  ├─ tog_state.py             Capture de la fenêtre du jeu, OCR, lecture du HUD
│  ├─ capture_window.py        Capture de la zone cliente d'une fenêtre (mss)
│  ├─ focus_window.py          Mise au premier plan de la fenêtre du jeu
│  ├─ admin_agent.py / admin_client.py   (optionnel) agent élevé pour piloter sans être admin
│  ├─ bot_status.py            Résumé rapide de l'état (ligne de commande)
│  ├─ draw_fixed_map_flip.py   Génère l'image de la carte retournée
│  ├─ scene_tree6.py           Ré-extrait les herbes depuis les bundles Unity du jeu
│  └─ localize2.py             Outil de localisation par sondes (développement)
├─ legacy/                     Anciens prototypes non utilisés
└─ maps/                       (généré) images de la carte
```

`refs/bot2_state.json`, les journaux, captures et `refs/admin_token.txt` sont générés
localement et ne doivent **pas** être partagés (ils contiennent ton avancement et des
captures d'écran).

---

## Dépannage

| Symptôme | Cause probable / solution |
|---|---|
| Le bot ne bouge pas / rien ne se passe | La fenêtre du jeu n'est pas au premier plan ou n'est pas `tog.exe` : clique dans le jeu puis relance. Vérifie que le jeu est sur la carte. |
| `Le bot s'arrête avec ATTENTION: distance X incompatible…` | Position enregistrée ≠ position réelle : clique **Changer emplacement** puis la case du perso. |
| Le bot s'arrête sur `INCOHERENCE position/distance` | Même chose : un pas n'a pas été vérifié ; corrige l'emplacement et relance (état sauvegardé). |
| `AUCUNE cible atteignable` | Les cases vertes restantes sont inaccessibles (mur/erreur de position) : corrige l'emplacement ou éteins-les. |
| `popup rencontre bloqué` | Le popup n'a pas réagi aux clics (tentatives Espace / clic centre / Entrée / Échap incluses) : ferme-le à la main, regarde `refs/unknown/`, relance. |
| `ECRAN INCONNU` | Écran non prévu : capture dans `refs/unknown/unknown_*.png`, le bot tente un clic sur un bouton texte ou au centre ; complète au besoin. |
| Rien ne s'ouvre après le `.bat` | `pythonw` absent du `PATH` : installe Python avec l'option « Add python.exe to PATH », ou lance `python src/tog_gui.py` en ligne de commande. |
| Les touches ne répondent pas dans le jeu | Refuse l'UAC → relance et accepte l'invite ; ou le jeu n'a pas le focus (le bot le refocalise à chaque touche). |
| La fenêtre du bot dit « Position/distance incohérentes » | Tu viens de déplacer le personnage sans corriger l'emplacement, ou le jeu n'est pas sur la carte. |
| `ModuleNotFoundError` | `pip install -r src/requirements.txt` dans le même Python que celui qui lance le bot. |
| Le bot ne trouve pas la fenêtre du jeu | Le processus doit s'appeler `tog.exe` (lanceur Netmarble). Sinon adapte `find_window(None, "tog.exe")` dans `tools/tog_state.py`. |

**Utilisation sans droits admin (optionnel, développé pour le débogage)** : lance
`tools/admin_agent.py` en administrateur (il crée `refs/admin_token.txt` et
`refs/admin_agent_ready.txt`, port 50557) ; `src/togbase.py` bascule alors automatiquement sur
cet agent élevé quand il n'est pas admin. Pour un usage normal, l'interface graphique se
relance d'elle-même en admin, rien d'autre n'est à faire.

**Réglages utiles** (dans `src/togbase.py` / `src/sanctuary.py`) :
- `SETTLE` (0,80 s) : temps d'attente après un appui clavier avant de lire le HUD ;
- `THR` (0,70) : seuil de correspondance des templates ;
- `SLEEP`/pauses dans `refs` : voir les constantes en tête de `src/togbase.py`.

---

## Détails techniques (carte, itinéraire, distance)

- **Carte** : grille `24 × 54` issue du JSON client `walkable` (746 cases marchables :
  420 herbes + 326 sols ; 550 murs). Elle est affichée **retournée verticalement** :
  `base_id(x, y) = (53 − y) × 24 + x + 1`.
- **Herbes** : cellules `Ground_Triggers` des scènes Unity des 3 difficultés, identifiées
  par leur **position monde** (420 cases identiques pour D1/D2/D3 — l'extraction par nom
  d'objet perdait 11 cases à cause de doublons de noms ; corrigé dans
  `refs/sanctuary_scenes_bycell.json`).
- **Case du boss** : `(4, 5)` (l'Administrateur). Cible et traversée interdites tant que
  d'autres herbes restent vertes ; visitée en dernier. Si les compteurs se remplissent
  avant, elle reste la seule cible et le bot s'arrête ; `--force` permet d'aller la finir.
- **Distance du HUD** : le nombre `NN M` en haut à gauche du jeu est le **nombre de pas du
  plus court chemin (BFS)** jusqu'à la case (4,5) — ce n'est pas la distance de Manhattan
  (elles coïncident en terrain dégagé mais diffèrent près des murs). Le bot précalcule
  cette table (`_DIST_FROM_BOSS`) et s'en sert pour vérifier chaque pas et la cohérence de
  la position (GUI : distance attendue).
- **Après combat** : le perso reste sur sa case dans la majorité des cas, mais peut
  avancer sur la case cible (observé sur la case du boss) ; le bot compare la distance lue
  à `dist_boss(position)` et `dist_boss(cible)` pour trancher.
- **Vitesse** : ~2,4 s par pas en marche normale (capture 20 ms, appui + 0,80 s
  d'attente, ~0,15 s de vérifications d'écran par zones (ROI), 2 lectures OCR de la
  distance à ~0,4 s). Un run complet de ~420 pas prend ~17–20 min hors combats.

---

## Régénérer les données de carte (développeurs)

`refs/sanctuary_scenes_bycell.json` est généré depuis les bundles Unity du jeu par
`tools/scene_tree6.py` (nécessite `pip install UnityPy` et le chemin du bundle, à adapter
en tête du script : `…\TowerOfGod\tog_Data\bundles\b6dad81e…ab`). Le script parcourt les
scènes `BuildPlayer-Sanctuary_Map01_D1/D2/D3`, récupère les objets `Cell_*` sous
`SanctuaryMapRoot` (groupes `Ground_Triggers`, `Floors_Walkable`, `Walls_Impassable`) et
convertit leur position monde en case `(x, y)` :

```
x = round(px + 11.5)        y = 53 − round(pz + 26.5)
```

Le JSON `walkable` (`refs/sanctuary_textassets/…_01.bin`) est le fichier client
`Sanctuary_Map_Client_01` (clés 1..1296, `{"walkable": bool}`).

`tools/draw_fixed_map_flip.py` régénère l'image PNG de la carte retournée (cases herbes
en vert) si besoin.

---

*Projet personnel — partagé tel quel, sans garantie. Vérifie la licence avant diffusion
publique.*
