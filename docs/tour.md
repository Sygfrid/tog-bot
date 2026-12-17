# 🗼 Bot « Gravissez la Tour ! » — *Tower of God: New World*

Bot d'automatisation du **minijeu de plateforme** « Gravissez la Tour ! » : il joue des
parties en boucle — écran titre → jeu → chute → écran de résultats → il relit le score,
relance une partie et recommence.

> ⚠️ Tu dois être **sur l'écran du minijeu** (titre ou résultats) avant de lancer le bot :
> il sait cliquer « Lancer la partie » et « Redémarrer » tout seul. Ne touche ni clavier ni
> souris pendant un run.

---

## Sommaire

1. [Ce que fait le bot](#ce-que-fait-le-bot)
2. [Comment il joue](#comment-il-joue)
3. [Lancement et options](#lancement-et-options)
4. [Outils](#outils)
5. [Fichiers](#fichiers)
6. [Dépannage](#dépannage)
7. [Détails techniques](#détails-techniques)

---

## Ce que fait le bot

- **Boucle complète** : il détecte l'écran courant (titre / jeu / résultats), lance une
  partie, joue, lit le score final (« Résultats »), redémarre et enchaîne les runs.
- **Joue vraiment** : il suit le personnage, choisit le moment d'inverser sa direction
  pour atterrir sur les plateformes les plus hautes, évite les bords (zone de mort) et
  les pièges.
- **Vise les bonus** quand ils sont atteignables : **banane > trampoline > fusée**.
- **Évite les pièges** : les plateformes à **piques** ne sont jamais visées (et les dalles
  situées sous une rangée de pointes sont dépriorisées).
- **Relit le score** à chaque fin de partie (OCR des « Résultats ») et l'affiche dans la
  GUI ; l'état est partagé en temps réel (`refs/tower_state.json`).
- **Auto-stop** optionnel : `--max-minutes N` arrête le bot proprement après N minutes.

---

## Comment il joue

Le minijeu est simple côté mécanique : le personnage **saute tout seul** en continu et
glisse horizontalement à vitesse constante. **Chaque clic inverse sa direction.** Le bot
ne choisit donc que le **moment** d'inverser.

1. **Suivi du personnage** : le bot repère le perso par sa **tête marron** (couleur unique
   au personnage) et son corps « brique ». Il calcule sa position et sa vitesse
   horizontale frame par frame (~8-10 images/seconde).
2. **Détection des plateformes** : au-dessus du personnage, il classe les dalles détectées :
   - **grises** = sûres, ce sont les cibles ;
   - **à piques** = pièges, jamais visées ;
   - **micro-plateformes** (petites dalles) = aussi des cibles valides ;
   - **bonus** : trampolines (violet), fusées (rouge), bananes (or) — détectés par leur
     couleur et visés en priorité selon l'ordre *banane > trampoline > fusée*.
3. **Choix de la cible** : parmi les plateformes au-dessus du perso et à portée, il garde
   la « meilleure » (hauteur + proximité + bonus), avec un léger biais vers le **centre**
   de l'écran (les bords = mort). La cible est tenue ~0,6 s pour éviter le zigzag.
4. **Décision de clic** (par ordre de priorité) :
   - **bord** : le perso va vers (ou arrive à) un bord → inversion pour revenir au centre ;
   - **trou** : aucune plateforme sous sa colonne et il s'en éloigne → inversion vers la
     plateforme la plus proche ;
   - **éloigné de la cible** : il s'en éloigne trop → inversion.
   Un **cooldown** entre les clics et un **verrou anti-annulation** évitent les clics
   qui s'annulent mutuellement (un clic = un demi-tour ; cliquer deux fois vite = rester
   pareil).
5. **Événements spéciaux** : les écrans de transition (fondu au noir entre deux runs)
   suspendent la jeu pour ne pas « voir » des pertes fantômes ; un watchdog signale un
   écran de jeu figé (aucun personnage détecté depuis ~1 min).

---

## Lancement et options

**Depuis la GUI** : menu → onglet **Minijeux** → carte « Gravissez la Tour ! » →
**Lancer**. Le bouton **Arrêter** écrit `refs/stop_tower.txt` ; le bot s'arrête proprement.

**En ligne de commande** :

```powershell
python src/tower.py                    # joue en boucle (titre -> jeu -> resultats -> relance)
python src/tower.py --no-input         # observation seule : aucune entree envoyee (debug/perception)
python src/tower.py --max-minutes 10   # auto-stop interne apres 10 minutes
```

Comme pour le Sanctuaire : sans droits admin, le bot passe par l'agent élevé optionnel
(`tools/admin_agent.py`, voir le README).

---

## Outils

| Outil | Rôle |
|---|---|
| `tools/tower_watch.py` | **viewer « perception » en direct** : fenetre qui affiche la capture du jeu avec les détections du bot (personnage, plateformes, bonus, cible) par-dessus. Lecture seule — n'envoie aucune entrée. Pratique pour voir *ce que le bot voit*. |
| `tools/tower_calib.py` | calibration des templates du minijeu (captures de l'écran titre / des résultats) : `shot`, `crop`, etc. |

---

## Fichiers

| Fichier | Rôle |
|---|---|
| `refs/tower_state.json` | état partagé avec la GUI (phase, runs, dernier score) |
| `refs/tower.log` | journal des sessions (démarrages, flips, scores, fps) |
| `refs/stop_tower.txt` | écrit par le bouton **Arrêter** → arrêt propre |
| `refs/templates_tower/*.png` | templates d'écran (titre, résultats, redémarrer) |
| `refs/tower_calib/` | captures de calibration (régénérées, ignorées par git) |

---

## Dépannage

| Symptôme | Cause probable / solution |
|---|---|
| Le bot ne trouve pas l'écran du minijeu | Le jeu n'est pas sur l'écran du minijeu (titre ou résultats) : navigue jusqu'à cet écran puis relance. |
| `bouton restart introuvable : attente passive` | Le bouton « Redémarrer » n'est pas encore détectable (animation) : le bot attend passivement après 3 clics de secours ; attends ou clique toi-même. |
| Le personnage n'est jamais détecté | Le jeu doit être **dans le minijeu, en partie** (personnage visible) ; vérifie que la fenêtre fait bien 558×992 à 100 %. Regarde `tools/tower_watch.py` pour voir ce que le bot perçoit. |
| Le bot clique dans le vide / sembler hésiter | Transitions noires ou écrans de chargement : normal que la jeu soit suspendu pendant les fades. S'il reste figé > 1 min, le watchdog loggue « jeu figé probable ». |
| Les fps sont bas (< 5) | Autre application qui capte le GPU/CPU, ou fenêtre du jeu masquée : mets le jeu visible et ferme les lourds. |
| Le score lu est faux | L'OCR des « Résultats » lit les chiffres affichés ; si l'animation n'est pas finie, la relecture se fait après 1 s. Relance si besoin. |
| Rien ne se passe au lancement | Le jeu n'est pas au premier plan / pas `tog.exe` ; ou UAC refusé (le bot a besoin d'envoyer des clics). |

---

## Détails techniques

- **Fenêtre** : capture de `tog.exe` en 558×992 ; zone utile (ROI) x ∈ [15, 543],
  y ∈ [165, 885].
- **Détection du personnage** : masques de couleur (tête marron + corps brique) avec des
  règles de continuité (le blob le plus proche de la position précédente est retenu ; les
  sauts impossibles sont rejetés comme des leurres).
- **Détection des plateformes/bonus** : masques HSV par couleur (gris froid, piques,
  violet trampoline, rouge fusée, or banane), à pleine résolution puis classés.
- **Cibles** : fenêtre « au-dessus du perso, à portée » (hauteur 10-230 px, |dx| ≤ 200 px),
  coût = hauteur + proximité + biais centre − bonus de priorité ; hystérésis 0,6 s.
- **Clics** : cooldowns (bord 0,80 s, trou 0,60 s), verrou anti-annulation par côté,
  zone de mort x < 135 / x > 423 avec retour forcé au centre.
- **Performance** : ~8-10 images/seconde de jeu (passe « coarse » demi-résolution pour la
  détection d'écran, boosts throttlés à 1 frame sur 2).
- **Phases** : détection d'écran par templates (titre / résultats / redémarrer) avec une
  passe rapide demi-résolution puis confirmation pleine résolution.
