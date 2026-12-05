# OLED Dash

Tableau de bord pour l'écran OLED 128×40 du SteelSeries Apex Pro TKL. L'appli passe par SteelSeries GG (API GameSense), donc GG doit être lancé.

## Menus

| Menu | Contenu |
|------|---------|
| **RÉSUMÉ** | CPU, GPU et RAM sur un seul écran : usage en %, barre, température (ou RAM utilisée). |
| **RAM** | Mémoire utilisée, puis les apps qui en prennent le plus (comme le Gestionnaire des tâches). Tu peux en terminer une. |
| **CPU** | Usage, fréquence réelle et température, avec une courbe sur environ 1 min 30 et l'usage de chaque cœur. Température **min/max** depuis le lancement (Entrée = remise à zéro). |
| **GPU** | Usage, consommation, température, VRAM, fréquence et une courbe d'usage. |
| **SON** | Le mélangeur de volume Windows : volume général et volume de chaque app, avec coupure du son. |
| **VEILLE** | Animations anti-marquage : bille qui rebondit, horloge qui se déplace, pluie ou écran noir. |

## Raccourcis (Ctrl+Alt maintenus)

| Touche | Action |
|--------|--------|
| ← / → | Menu précédent / suivant |
| ↑ / ↓ | Se déplacer dans la liste. Sur VEILLE : changer d'animation. |
| Entrée | RAM : terminer l'app (l'écran demande de confirmer avec Entrée). SON : couper ou remettre le son. |
| Échap / Retour arrière | Annuler |
| Molette de la souris ou du clavier | Volume de l'app sélectionnée, 2 % par cran. Ouvre le menu SON si besoin. |
| Page préc. / Page suiv. | Volume par pas de 5 % |
| Clic de la molette du clavier | Couper ou remettre le son de l'app sélectionnée |

### Mode commandes (Ctrl+Alt+Fin)

**Ctrl+Alt+Fin** active le mode commandes. Les touches ci-dessus marchent alors **sans Ctrl+Alt** : flèches, Entrée, Échap, Page préc./suiv., molette du clavier et **molette de la souris**. **Ctrl+Alt+Fin** à nouveau pour en sortir.

- Les touches **5** et **6** de la rangée du haut (`(` et `-` en AZERTY) font aussi menu précédent / suivant, mais seulement dans ce mode. AltGr+5 `[` et AltGr+6 `|` ne sont jamais bloqués.
- Le titre du menu (RAM, CPU…) passe en surbrillance tant que le mode est actif.
- Pendant ce mode, ces touches ne vont plus aux autres applis. Les combinaisons avec Maj, Ctrl ou Windows (Maj+flèche, Ctrl+flèche…) restent libres.
- Pendant ce mode, la molette de la souris ne fait plus défiler les pages : elle règle le volume.
- Les boutons latéraux de la souris changent de menu (avant = suivant, arrière = précédent) au lieu d'agir sur les applis.
- **Clic gauche = ↑, clic droit = ↓, clic molette = Entrée.** Tu ne peux donc plus cliquer nulle part tant que le mode est actif : Ctrl+Alt+Fin pour en sortir.
- Le mode repasse tout seul en mode normal après **8 s sans commande** (`control_mode_timeout_s`, 0 = jamais).

Les autres applis ne voient pas ces combinaisons. Attention : sur un clavier AZERTY, **AltGr compte comme Ctrl+Alt**, donc AltGr+flèches déclenche aussi les menus.

## Anti-marquage (burn-in)

- La veille démarre après 2 min sans toucher le PC. L'écran devient noir après 20 min.
- Sur les autres menus, l'image se décale d'1 pixel chaque minute.
- Dès que tu touches au clavier ou à la souris, l'écran se rallume.

## Installation

```
python -m pip install -r requirements.txt
```

Ensuite, clic droit sur `installer.ps1` → **Exécuter avec PowerShell**, puis accepte la demande d'administrateur. Le script :
- crée une tâche planifiée qui lance OLED Dash à chaque ouverture de session, **en administrateur** (c'est obligatoire pour lire la température CPU via le BIOS Lenovo) ;
- démarre l'appli tout de suite.

L'icône dans la zone de notification sert à changer d'écran, ouvrir le dossier ou **quitter**. `desinstaller.ps1` retire le lancement automatique.

Pour lancer l'appli à la main sans droits admin (la température CPU sera alors absente) :

```
pythonw oled_dash.py
```

## Réglages (`config.json`, créé à la première fermeture)

| Clé | Défaut | Rôle |
|-----|--------|------|
| `saver_after_s` | 120 | Délai avant la veille, en secondes |
| `blank_after_min` | 20 | Délai avant l'écran noir, en minutes |
| `saver_style` | `bille` | `bille`, `horloge`, `pluie` ou `noir` |
| `volume_step_wheel` | 2 | % de volume par cran de molette |
| `volume_step_keys` | 5 | % de volume par Page préc. / Page suiv. |
| `pixel_shift` | true | Décalage d'1 pixel chaque minute |
| `control_mode_timeout_s` | 8 | Retour au mode normal après X s sans commande (0 = jamais) |

Relance l'appli après avoir modifié le fichier.

## Bon à savoir

- **Légèreté** : chaque menu ne lit ses données que quand il est affiché. Une image n'est envoyée à GG que si elle a changé.
- **GPU** : la carte n'est interrogée que sur le menu GPU. Comme ça, le GPU NVIDIA du portable peut se mettre en veille le reste du temps.
- **Protections** : les processus système sont cachés de la liste RAM. Explorateur Windows et SteelSeries GG sont marqués « Protege » et ne peuvent pas être terminés.
- **GG** : GG peut afficher ses propres infos par-dessus pendant une seconde, par exemple quand tu changes le volume général.
- **Journal** : les erreurs sont écrites dans `oled_dash.log`.
