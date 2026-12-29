# Bots pour *Tower of God: New World*

Deux bots d'automatisation pour le client PC de **Tower of God: New World**, avec une
**interface graphique** commune (menu de sélection, thème sombre) :

| Bot | Minijeu / mode | Documentation |
|---|---|---|
| 🌿 **Sanctuaire** | parcours automatique des 420 cases herbes de la carte | [docs/sanctuaire.md](docs/sanctuaire.md) |
| 🗼 **Gravissez la Tour !** | jeu de plateforme : le bot vise les plateformes et enchaîne les runs | [docs/climb_the_tower.md](docs/tour.md) |

Les deux bots partagent le même socle (`src/togbase.py`) : capture de la fenêtre du jeu
(`tog.exe`), templates OpenCV, OCR RapidOCR pour le HUD, envoi clavier/souris (en admin ou
via un agent élevé optionnel). La carte est **fixe et connue à l'avance** : aucun
reconnaissance visuelle des murs, seulement du clavier, des captures et de l'OCR.

> ⚠️ **Avertissement** — Ce projet est personnel et non officiel, sans lien avec Netmarble.
> Il pilote le jeu comme le ferait un joueur (capture d'écran + clavier/souris simulés,
> aucune injection mémoire ni contournement d'anti-cheat), mais l'automatisation peut être
> contraire aux conditions d'utilisation du jeu : **utilise-le à tes risques**.
> Tu dois être **dans le bon mode** (carte du Sanctuaire, ou écran du minijeu) avant de
> lancer le bot correspondant, et ne pas toucher clavier/souris pendant un run.

---

## Sommaire

1. [Prérequis](#prérequis)
2. [Installation](#installation)
3. [Démarrage rapide](#démarrage-rapide)
4. [Les deux bots en bref](#les-deux-bots-en-bref)
5. [Outils partagés](#outils-partagés)
6. [Licence](#licence)

---

## Prérequis

- **Windows 10/11** (le bot utilise l'API Windows pour trouver/focaliser la fenêtre du jeu).
- **Python 3.10+** (testé avec Python 3.11, 64 bits) avec `python` et `pythonw` dans le `PATH`.
- Le jeu **Tower of God: New World** (client PC, processus `tog.exe`) installé et lancé.
- Fenêtre du jeu en **558 × 992** (zone cliente, réglage par défaut) et **mise à l'échelle
  Windows à 100 %** — les coordonnées et les templates sont calibrés pour cette taille.
- **Droits administrateur** : la GUI se relance d'elle-même en administrateur (accepte
  l'invite **UAC**) pour envoyer clics et touches au jeu. Sans admin, un agent élevé
  optionnel prend le relais (voir [Outils partagés](#outils-partagés)).
- Pour le Sanctuaire : clavier **AZERTY** (touches ZQSD) et minimum **120** énergies.

## Installation

```powershell
git clone https://github.com/Sygfrid/tog-bot.git
cd tog-bot
pip install -r src/requirements.txt
```

Dépendances : `opencv-python`, `numpy`, `mss`, `pyautogui`, `pillow`,
`rapidocr-onnxruntime` (OCR) et `customtkinter` (interface). `tkinter` est fourni avec
Python. Les données nécessaires (templates, carte) sont déjà dans le dépôt, dans `refs/`.

## Démarrage rapide

1. Lance le jeu et place-toi dans le mode voulu :
   - **Sanctuaire** : sur la carte, personnage posé sur une case (pas en combat/popup) ;
   - **Gravissez la Tour !** : sur l'écran du minijeu (titre ou résultats, le bot sait
     relancer une partie tout seul).
2. Double-clique sur **`Lancer_Bot_Sanctuaire.bat`** (ou `python src/tog_gui.py`) et
   accepte l'**UAC**. Le menu s'ouvre avec deux onglets : **Sanctuaire** et **Minijeux**.
3. Choisis ton bot, vérifie que la position affichée correspond à la réalité (Sanctuaire),
   puis clique **Lancer**. **Arrêter** demande un arrêt propre.
4. Chaque bot sauvegarde son état : relancer reprend où il en était.

## Les deux bots en bref

### 🌿 Sanctuaire

Le bot parcourt toutes les **cases herbes** de la carte fixe (24×54) : itinéraire BFS vers
la case restante la plus proche, déplacement clavier vérifié pas à pas via la distance
affichée en haut à gauche du jeu, résolution automatique des combats/popups, recharge d'endurance aux
potions (avoir au minimum 90 potions + 30 énergies), **Administrateur (boss, position
configurable) en dernier**, arrêt quand les 5 compteurs du bas sont pleins.
→ [docs/sanctuaire.md](docs/sanctuaire.md)

### 🗼 Gravissez la Tour !

Le minijeu de plateforme où le personnage **saute tout seul** et glisse horizontalement :
**chaque clic du bot inverse sa direction**. Le bot suit le personnage (tête marron),
détecte les plateformes au-dessus (les **grises** sont sûres, les **piques** sont des
pièges), **vise les bonus** (banane, trampoline, fusée) quand ils sont atteignables,
évite les bords (zone de mort) et **relit les résultats pour relancer une partie en
boucle**. → [docs/tour.md](docs/tour.md)

## Outils partagés

| Outil | Rôle |
|---|---|
| `tools/admin_agent.py` | agent élevé optionnel (port 50557) : permet aux bots d'envoyer des entrées **sans droits admin** (développement/débogage) |
| `tools/admin_client.py` | client de cet agent (utilisé automatiquement par `togbase`) |
| `tools/bot_status.py` | résumé de l'état courant + dernières lignes utiles du journal |
| `tools/capture_window.py` / `focus_window.py` | capture et focalisation de la fenêtre `tog.exe` |
| `tools/tower_watch.py` | viewer « perception » du bot minijeu, en direct et en lecture seule |
| `tools/tower_calib.py` | calibration des templates du minijeu |

## Licence

- **Code** : distribué sous licence **CC BY-NC 4.0** (voir [LICENSE](LICENSE)) — tu peux
  le partager et le modifier, à condition de **créditer l'auteur** et de **ne pas en faire
  un usage commercial**.
- **Assets du jeu** : les templates (`refs/templates*/`) et les données de carte extraites
  du client appartiennent à **Netmarble** (Tower of God: New World). Ils sont fournis « tels
  quels », pour un usage personnel/éducatif, et **ne sont pas couverts par cette licence**.
- Projet **non officiel**, sans lien avec Netmarble ; partagé **sans garantie**.
