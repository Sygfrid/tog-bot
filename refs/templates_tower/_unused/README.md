# Templates non utilises par le code (deplaces 2026-12-17)

- tower_title.png / tower_minijeu.png : jamais references (la phase titre utilise tower_launch.png).
- perso_accroupi.png / perso_etire.png : supersedes par le suivi tete marron v3 (detect_char).
  perso_etire.png = LA FUSEE (confirme user) — conserve comme reference visuelle.

Le loader (_load_templates) ne lit que refs/templates_tower/*.png (sans recursion) :
ce-ci est donc inerte. Remettre un template = le deplacer vers le dossier parent.
