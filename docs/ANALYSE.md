# Analyse préalable : format, notions, moteur et corpus

Ce document rassemble ce qui a servi à concevoir la génération : structure d'une stepchart, définitions exactes tirées du moteur et du thème, et tendances mesurées sur les packs de référence.

## 1. Structure d'un fichier `.ssc`

Un fichier est une suite de balises `#NOM:valeur;`, d'abord pour la chanson, puis un bloc par chart.

**Chanson.** `#MUSIC` (fichier audio), `#OFFSET` (le temps 0 tombe à `-offset` secondes), `#BPMS` (`temps=bpm,temps=bpm`), `#STOPS`, `#DELAYS`, `#WARPS`, `#SAMPLESTART`, `#SAMPLELENGTH`, métadonnées et images.

**Chart.** Chaque bloc commence par `#NOTEDATA:;` et contient `#STEPSTYPE`, `#DESCRIPTION`, `#DIFFICULTY`, `#METER`, `#RADARVALUES`, `#CREDIT`, puis `#NOTES`.

**Notes.** Les mesures sont séparées par `,`. Chaque mesure contient 4, 8, 12, 16, 24, 32, 48, 64 ou 192 lignes réparties régulièrement. Chaque ligne a un caractère par flèche, dans l'ordre Gauche, Bas, Haut, Droite.

| Caractère | Signification |
|---|---|
| `0` | vide |
| `1` | note |
| `2` / `4` | début de hold / de roll |
| `3` | fin de hold ou de roll |
| `M` | mine |
| `F` / `L` / `K` | fausse note / lift / keysound |

Le moteur raisonne en 48 lignes par temps, soit 192 par mesure. Une 16e tombe donc toutes les 12 lignes et une 12e (triolet) toutes les 16.

`#RADARVALUES` contient 14 valeurs par joueur. Leurs formules, dans `NoteDataUtil::CalculateRadarValues`, sont reproduites et vérifiées sur le fichier d'exemple :

| Valeur | Formule |
|---|---|
| Stream | notes / durée / 7 |
| Voltage | (max de notes sur 8 temps / 8) × temps par seconde / 10 |
| Air | sauts / durée |
| Freeze | holds / durée |
| Chaos | lignes en 12e ou plus fin / durée × 0,5 |

Les six emplacements de difficulté du moteur sont Beginner, Easy, Medium, Hard, Challenge (affiché Expert) et Edit. Couleurs du thème, dans `SL_Init.lua` :

| Débutant | Facile | Medium | Hard | Expert | Edit |
|---|---|---|---|---|---|
| `#a355b8` | `#1ec51d` | `#d6db41` | `#ba3049` | `#2691c5` | `#F7F7F7` |

## 2. Densité et stream

- **NPS par mesure** : lignes contenant une note, divisées par la durée de la mesure. C'est le graphe de densité du jeu ; le pic de NPS en est le maximum.
- **Mesure de stream** : au moins 16 lignes avec note dans la mesure. Le thème essaie aussi 32, 24 et 20 sur un BPM constant, pour détecter les streams exprimés dans un autre tempo.
- **Breakdown** : `20-30/16|8` signifie 20 mesures de stream, une pause de 4 mesures au plus (`-`), 30 mesures, une pause de 5 à 31 mesures (`/`), 16 mesures, une pause de 32 mesures ou plus (`|`), puis 8 mesures.
- **Total stream** : mesures de stream sur le total des mesures de stream et de pause.

## 3. Techniques : ce que le moteur compte vraiment

Le moteur (`StepParityGenerator`) cherche le chemin de moindre coût à travers tous les placements possibles des pieds, chaque pied ayant un talon et une pointe. Ce choix décide quel pied frappe chaque note ; `TechCounts` en déduit les techniques.

| Technique | Définition du moteur |
|---|---|
| **XO** crossover | Le pied droit passe à gauche du pied gauche, ou l'inverse, juste après un pas de l'autre pied. *Complet* si ce pied venait de l'autre côté (D-B-G commencé du pied droit), sinon *demi* (H-B-G). |
| **FS** footswitch | La même flèche Haut ou Bas change de pied en moins de 0,30 s. |
| **SS** sideswitch | Pareil sur Gauche ou Droite. |
| **JK** jack | Même pied, même flèche, en moins de 0,176 s. |
| **DS** double step | Même pied sur deux flèches différentes en moins de 0,235 s. Le comptage ignore les holds : le pied libre sous un hold en produit donc. |
| **BR** bracket | Deux flèches frappées par un seul pied, talon et pointe. Seules les flèches adjacentes le permettent. |

Coûts du moteur : double step 850, footswitch jusqu'à 325 sur rythme lent, sideswitch 130, spin 1000, pied tordu 100 000, distance 6 × distance / temps écoulé. Ces valeurs montrent pourquoi une chart bien écrite alterne ses pieds : le double step y est très cher.

**Le thème calcule autrement.** Les XO, FS, SS, JK et BR de l'écran de sélection de Simply Love viennent de `GetTechniques` dans `SL-ChartParser.lua`, une heuristique plus simple qui suppose l'alternance. Les valeurs diffèrent nettement sur le corpus ITL : XO 22,9 au thème contre 10,8 au moteur, JK 19,3 contre 5,1. L'outil affiche les deux, le thème entre parenthèses.

**L'autogen du jeu n'analyse pas l'audio.** `LoadTransformedSlidingWindow` et `LoadOverlapped` ne font que convertir une chart existante vers un autre nombre de colonnes. Il n'y a donc rien à y reprendre pour lire la musique, et toute la partie musicale de ce projet est nouvelle.

**Autres patterns**, d'après la terminologie de la communauté :

- *Stream* : suite continue de notes simples sans jack.
- *Jumpstream* : stream avec des sauts réguliers.
- *Trill* : va-et-vient entre deux flèches.
- *Staircase* : G-B-H-D en escalier.
- *Gallop* : jacks courts au rythme de galop.

Les descriptions de charts ITL utilisent aussi des étiquettes, parfois suivies de `+` ou `-` : FS, DS, XO, BR, BU (burst), JA (jacks), SS, KS, RH, JU, SJ, `BXF`, `No Tech`. Leur sens exact n'est pas documenté dans le moteur ni dans le thème.

## 4. Tendances du corpus

590 charts `dance-single` : ITL Online 2026 et Unlocks pour les niveaux 7 et plus (toutes à l'emplacement Challenge, quel que soit leur niveau), Maxx Simz #2 et #3 pour les niveaux 1 à 5. Le corpus n'a pas de chart de niveau 6 exploitable : ce niveau est interpolé. Valeurs médianes par chart, part des notes pour les subdivisions, techniques en moyenne pour 100 pas.

| Niveau | Charts | NPS moyen | NPS pic | Mesures de stream | Sauts | Holds/min | Mines/min | Noires | Croches | Doubles | XO | FS | BR | DS |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 21 | 0.9 | 1.1 | 0 % | 0.9 % | 2 | 0 | 100 % | 0 % | 0 % | 0.0 | 0.0 | 0.0 | 0.0 |
| 2 | 13 | 1.2 | 1.6 | 0 % | 2.9 % | 2 | 0 | 100 % | 0 % | 0 % | 0.2 | 0.0 | 0.0 | 0.0 |
| 3 | 3 | 1.3 | 2.0 | 0 % | 2.5 % | 5 | 0 | 100 % | 0 % | 0 % | 0.0 | 0.0 | 0.0 | 0.0 |
| 4 | 23 | 2.0 | 2.1 | 0 % | 2.3 % | 8 | 0 | 97 % | 2 % | 1 % | 0.0 | 0.0 | 0.0 | 0.0 |
| 5 | 9 | 2.5 | 3.2 | 0 % | 0.0 % | 8 | 0 | 85 % | 15 % | 0 % | 0.0 | 0.0 | 0.0 | 0.0 |
| 7 | 60 | 3.7 | 4.3 | 0 % | 2.0 % | 16 | 0 | 53 % | 40 % | 5 % | 0.4 | 0.3 | 0.2 | 0.4 |
| 8 | 41 | 3.9 | 5.4 | 0 % | 3.6 % | 22 | 0 | 49 % | 38 % | 10 % | 1.5 | 0.9 | 0.5 | 0.8 |
| 9 | 73 | 4.5 | 6.5 | 0 % | 3.3 % | 29 | 0 | 43 % | 36 % | 18 % | 1.3 | 0.8 | 0.9 | 0.9 |
| 10 | 84 | 5.1 | 8.4 | 0 % | 2.7 % | 31 | 1 | 39 % | 33 % | 24 % | 1.4 | 1.6 | 2.0 | 1.5 |
| 11 | 95 | 5.8 | 9.1 | 3 % | 4.6 % | 30 | 4 | 35 % | 30 % | 29 % | 1.5 | 2.5 | 2.2 | 1.6 |
| 12 | 76 | 6.7 | 10.0 | 9 % | 5.6 % | 29 | 7 | 32 % | 29 % | 35 % | 1.1 | 4.4 | 3.4 | 2.5 |
| 13 | 49 | 7.2 | 11.6 | 19 % | 3.5 % | 34 | 4 | 33 % | 28 % | 33 % | 1.4 | 2.8 | 3.7 | 1.8 |
| 14 | 24 | 8.1 | 12.4 | 24 % | 3.8 % | 26 | 4 | 32 % | 28 % | 35 % | 1.9 | 3.9 | 3.7 | 1.3 |
| 15 | 12 | 8.2 | 13.1 | 20 % | 2.2 % | 32 | 5 | 33 % | 30 % | 34 % | 1.8 | 4.9 | 3.3 | 0.9 |
| 16 | 5 | 9.1 | 14.1 | 39 % | 1.6 % | 21 | 8 | 31 % | 27 % | 40 % | 2.5 | 3.9 | 2.5 | 0.3 |
| 17 | 2 | 10.1 | 12.6 | 66 % | 2.2 % | 3 | 1 | 28 % | 27 % | 43 % | 1.0 | 3.0 | 1.9 | 0.0 |

Les niveaux 1, 3, 5, 16 et 17 reposent sur peu de charts : leurs lignes sont à lire avec prudence.

Ce que ces données ont changé dans la génération :

- **Le niveau est d'abord une question de densité, pas de stream.** Sous le niveau 11, presque aucune mesure n'est un stream. La difficulté vient de la densité de la rythmique.
- **Les subdivisions montent par paliers.** Noires seules jusqu'au niveau 4, croches à partir du 5, doubles en quantité à partir du 9. Les limites de génération sont exprimées en temps (écart minimal, NPS maximal), pour rester valables à tout BPM.
- **L'alternance est quasi absolue à vitesse élevée**, ce qui confirme votre observation. Le même pied revient dans 0,2 % des cas entre 0,05 et 0,10 s d'écart, 2,2 % entre 0,10 et 0,15 s, et 8 à 15 % de 0,15 à 0,35 s.
- **La tech reste ciblée.** Quelques techniques pour 100 pas seulement, très variables selon la chart : la moyenne dépasse nettement la médiane. Le réglage Auto vise donc entre les deux.
- **Le style de saut évolue.** Les sauts Gauche + Droite passent de 66 % aux niveaux 1 à 4 à 18 % aux niveaux 11-12, au profit des sauts adjacents, souvent en bracket.
- **Les holds raccourcissent avec le niveau.** La médiane passe d'environ 1 temps à 0,5-0,75 temps, avec beaucoup de holds aux niveaux moyens.
- **Les enchaînements les plus fréquents** sont les rotations à quatre flèches (`LDUR`, `RDUL`, `LUDR`, `RUDL`), puis les motifs gauche-droite suivis de bas-haut (`LRDU`, `RLUD`) et les triangles (`DRLD`). Les sens miroir comptent ensemble, car le corpus est symétrisé.

## 5. Sources

Sources principales :

- Moteur : [`StepParityCost.cpp`](https://github.com/itgmania/itgmania/blob/release/src/StepParityCost.cpp), [`StepParityGenerator.cpp`](https://github.com/itgmania/itgmania/blob/release/src/StepParityGenerator.cpp), [`TechCounts.cpp`](https://github.com/itgmania/itgmania/blob/release/src/TechCounts.cpp), [`NoteDataUtil.cpp`](https://github.com/itgmania/itgmania/blob/release/src/NoteDataUtil.cpp). Ces fichiers viennent de la branche `release` du dépôt ITGMania, pas exactement de votre version 1.2.0 ; le cache de votre jeu confirme les résultats (88 % de correspondance exacte).
- Thème : `SL-ChartParser.lua`, `SL-ChartParserHelpers.lua` et `SL_Init.lua` de votre installation.
- Cache du jeu : `%APPDATA%\ITGmania\Cache\Songs`, qui contient les compteurs calculés par le moteur, utilisés comme vérité de référence.

Communauté et recherche :

- [Stepmania Terminology](https://louise500.wordpress.com/2012/03/18/stepmania-terminology-4-2/)
- [Techniques, Rhythmic Footsteps](https://rhythmickeystrokes.wordpress.com/tag/techniques/)
- [Dance Dance Convolution](https://arxiv.org/pdf/1703.06891), pour la séparation entre placement et choix des flèches

Les discussions communautaires ont peu pesé : plusieurs glossaires ont refusé l'accès automatisé, et les usages actuels ont surtout été déduits des charts elles-mêmes.
