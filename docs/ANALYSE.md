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
| **JA** jack | Même pied, même flèche, en moins de 0,176 s. |
| **DS** double step | Même pied sur deux flèches différentes en moins de 0,235 s. Le comptage ignore les holds : le pied libre sous un hold en produit donc. |
| **BR** bracket | Deux flèches frappées par un seul pied, talon et pointe. Seules les flèches adjacentes le permettent. |

Coûts du moteur : double step 850, footswitch jusqu'à 325 sur rythme lent, sideswitch 130, spin 1000, pied tordu 100 000, distance 6 × distance / temps écoulé. Ces valeurs montrent pourquoi une chart bien écrite alterne ses pieds : le double step y est très cher.

**Erreurs du moteur, corrigées à l'affichage.** `parity.analyze` les corrige par défaut. `engine=True` rend les chiffres exacts du jeu, qui restent ceux de `tools/validate_parity.py`, du modèle de notation et de `style.json`.

- *Bracket du mauvais côté.* Gauche + Bas et Haut + Gauche se jouent toujours du pied gauche, Haut + Droite et Bas + Droite du pied droit. Le moteur autorise l'inverse pour quelques points, et s'en sert pour rattraper une alternance perdue : 873 brackets impossibles dans 310 des 2 311 charts taguées de la bibliothèque. Ce placement est maintenant interdit.
- *Saut opposé à un bracket.* Après un bracket, le saut sur les deux autres flèches se joue toujours en bracket de l'autre pied : après Gauche + Haut du pied gauche, Bas + Droite se joue du pied droit. Cette lecture vient d'un joueur, à la mesure 37 d'`Up Up Up` et à la mesure 49 de `Spiral Tones`. Le moteur s'en écarte pour trois raisons. Il facture un sideswitch quand le pied droit repasse de la pointe au talon sur Droite, alors que c'est le même pied. Il compte 10 000 points de mine sous le pied qui quitte le bracket, alors que ce pied peut se lever. Et son coût de bracket lent, qui augmente au-delà de 0,15 s, préfère souvent un saut. Les deux premiers frais ne sont plus comptés, et une lecture qui enfreint la règle coûte 100 000 points, ce qui l'exclut. La règle vaut aussi quand le pied du premier bracket garde un hold. Sur les 2 382 charts taguées, ces suites passent de 5 642 brackets, 1 539 sauts et 211 croisements à 8 767 brackets, sans saut ni croisement. Entre un coût de 1 000 et de 100 000, 3 lignes changent.
- *Sauts opposés rapprochés.* À moins de 0,30 s, deux sauts opposés se jouent tous les deux en bracket, même sans bracket avant eux et même sur une chart sans tag de bracket : à la mesure 61 de `Ska Cha Cha` (`JU+ DS`), en 8th, `[BD] [GH]` se joue `D G`, et le `[GB]` qui suit sur le même côté se rejoue du pied gauche. À la mesure 69 de `Throw Handz`, `[HD] [GB] [BD]` à 0,1 s donne trois brackets. Ces lectures viennent d'un joueur. Les sauts opposés changent 303 passages dans 153 charts, avec 458 brackets de plus, et la suite sur le même côté 98 passages dans 39 charts. Au-delà de 0,30 s, le premier saut n'est un bracket que si le second en est un et que l'autre pied vient de jouer, car les pieds continuent d'alterner : à la mesure 30 de `Bowser Road` (Hard 13), après le pied gauche sur Bas, `[HD]` se joue du pied droit et `[GB]` du pied gauche, à 0,44 s. Ce cas change 88 passages dans 58 charts, avec 93 brackets de plus. Il reste 176 suites saut + bracket au-delà de 0,30 s.
- *Saut suivi d'une note.* Un saut adjacent suivi à moins de 0,15 s d'une note sur une autre flèche se joue en bracket, si la note d'avant vient de l'autre pied, car un pied qui vient de se poser n'a pas le temps de repartir. À la mesure 70 de `Resurrection`, `G [HD] B G G D` se joue `G D G D G D` : bracket du pied droit, pied gauche sur Bas, crossover sur Gauche puis sideswitch, en miroir de la mesure 69. Cette lecture vient d'un joueur. Les tags l'appuient, mesurés sur les notes seules. Aucune des 368 charts `No Tech` ne contient ce motif, qui revient 22,8 fois pour 1 000 lignes sur les `BR+` et 5,4 fois sur les charts sans tag de bracket. Et la figure entière, saut, note puis paire sur la flèche de l'autre côté, est réservée aux sideswitches : 47 de ses 51 occurrences sont sur des charts `SS`, dans 14 de ces 274 charts contre 2 des 2 037 autres. Quand la note d'avant vient du même pied, un bracket serait un double step : le saut reste un saut et rattrape la marche. Il le reste aussi quand le bracket ne ferait que repousser ce double step, c'est-à-dire quand, en alternant depuis lui, la prochaine flèche de côté tombe sur le mauvais pied sans paire derrière pour la rattraper en sideswitch. Un joueur l'explique à la mesure 115 de `One Winged Angel` (`JU+`), où `G [HD] B G` se joue `G`, saut, `D`, `G`. Il précise que cette chart, très inconfortable, ne se prête pas à toutes ces règles : à sa mesure 168, les sauts sous hold ne suivent pas sa lecture, et on la laisse ainsi. La règle change 408 passages dans 152 charts, avec 337 brackets, 51 crossovers et 26 sideswitches de plus. Ce garde-fou en a retiré 29 et 13.
- *Le pied qui reste sur sa flèche.* Le moteur compte un double step quand un pied reste sur sa flèche en passant de la pointe au talon ou l'inverse : `[BD] D` et `D [BD]`, mais pas `[HD] D`. Pour une note sur Gauche ou Droite juste après un bracket, ou sur un bracket que les notes autour imposent, ce double step n'est plus compté. Un joueur le confirme pour `D D D [BD]` à la mesure 61 de `Ska Cha Cha` et pour `[GB] G` à la mesure 26 de `Seagull`, où le Droite qui suit attend le pied droit. Cela change 161 passages dans 60 charts, avec 50 crossovers et 55 sideswitches de moins, et 58 double steps de plus. Le coût reste ailleurs : retiré partout, il transformait des sauts simples en brackets, environ 1 000 de plus sur les charts sans tag de bracket. Sur Haut et Bas, il reste aussi, car `[HD] H H` à 0,33 s se lit mieux en FS, comme à la mesure 9 de `greater than one`.
- *Saut opposé à un hold.* Un saut adjacent opposé à une flèche de côté tenue se joue en bracket du pied libre, même si le hold finit sur cette ligne : à la mesure 6 de `Blueprint Overdrive` (Hard), `[GB]` se joue du pied gauche, deux fois de suite, puis le pied droit prend le Haut. Cette lecture vient d'un joueur. Le coût de bracket lent du moteur, qui augmente avec l'attente, n'a pas de sens ici puisque l'autre pied est occupé : il est retiré, sans rien imposer. En plein stream, le saut reste donc un saut si le bracket jetterait la suite dans les crossovers, comme à la mesure 103 de `System`, où le pied gauche vient de frapper. Le motif suit les tags, mesuré sur les notes seules : aucune des 368 charts `No Tech` n'en contient, contre 338 des 767 charts `BR`. Sur 3 160 cas, 10 restent en saut, contre 22 avant. La règle change 46 passages dans 29 charts, avec 7 crossovers de moins et 4 brackets de plus.
- *Bracket et footswitch.* Un saut adjacent de l'autre côté qui partage une flèche avec le bracket (`[GH] [HD]`, `[BD] [GB]`) se joue aussi en bracket de l'autre pied, et la flèche commune change de pied : à la mesure 36 de `Triforce`, le joueur lit `[GB] [HD] [GH] [BD] [GB] [HD]` en six brackets, dont deux BR+FS. Ce pattern suit les tags, mesuré sur les notes seules : il apparaît dans 2,5 % des charts `No Tech`, 11 % des charts sans tag de bracket, 24 % des `BR`, 45 % des `BR+`, 57 % des `BXF` et 60 % des `BRFS`. La règle s'arrête à 0,30 s, le seuil du footswitch : au-delà, un BR+FS n'existe pas, et l'imposer poussait la lecture à croiser les pieds pour l'éviter.
- *Le BR+FS qui ne sert à rien.* À l'inverse, un saut adjacent ne se joue pas en BR+FS quand le pied du bracket rejoue aussitôt la note suivante. À la mesure 13 de `Gokusai Tensou` (`ITL Online 2025 Unlocks`, Expert 13, `XO JA`), `D B H [HG] G` se lisait `D G D`, bracket du pied gauche qui prend le Haut au pied droit, puis `G` : un joueur la lit `D G D`, saut, `G`. Le bracket ne gagnait rien, puisque le pied gauche rejoue derrière lui, et « pied droit, saut, pied gauche » se joue naturellement. Le moteur le préférait pour 111 points : le pied délogé par le footswitch n'a plus de position, donc son pas suivant ne coûte rien, et un pied qui se met en bracket ne paie que 20 % de sa distance. Ce choix coûte maintenant 200 points de plus, sauf si une règle veut ce bracket ou si une mine sur le saut demande le footswitch. Quand c'est l'autre pied qui joue ensuite, le bracket garde sa raison d'être : à la mesure 37 de `greater than one` (`B+XF+`), `[BD]` reste un BR+FS, et la mesure 139 d'`Into Dark` ne change pas. Rendre sa position au pied délogé ne suffisait pas : le bracket gardait 23 points d'avance à `Gokusai Tensou`, et toutes les séries de footswitches devenaient plus chères que des jacks.

  Les tags appuient cette lecture, mesurés sur les notes seules. La figure `H [HG] G`, dans les deux sens et sur Bas, à moins de 0,3 s, n'est pas une figure de bracket : on la trouve dans 12 % des charts sans tag de bracket comme des `BR`, 10 % des `BR+` et 11 % des `BXF` ou `BRFS`, et elle est même trois fois plus fréquente sans tag de bracket (0,66 pour 1 000 lignes contre 0,23), à l'opposé de la figure de `Triforce`. La règle change 626 passages dans 271 charts, avec 594 brackets et 559 FS de moins, 2 double steps de plus et 3 crossovers de moins. Les BR+FS passent de 1 222 à 863 sur les charts sans tag de bracket, de 32 à 23 sur les `No Tech`, de 2 455 à 2 299 sur les `BR` et de 2 298 à 2 245 sur les `BXF` ou `BRFS`.
- *Notes après un bracket.* Les notes sur Haut ou Bas qui répètent une flèche d'un bracket alternent sous 0,30 s, quel que soit leur nombre : la première serait sinon un jack du bracket, ce qu'une chart ne demande presque jamais. `[GB] B B B` à la mesure 49 de `Spiral Tones`, à 0,207 s, se joue `G D G D`. Ce début décide aussi de la suite : à la mesure 131 d'`Into Dark`, `[BD] B B B H H H H B B B B H H H H B B B B H H D` à 0,086 s est une suite de FS sans aucun JA, et l'alternance tombe juste sur le Droite final. Ces deux lectures viennent d'un joueur. Les tags ne tranchent pas cette forme : elle est rare, et on la trouve aussi sur des charts `JA`, après un saut à deux pieds. La règle ne vise donc que ce qui suit une ligne lue en bracket, d'où une seconde passe. Elle change 182 lignes dans 26 charts.

  Ensemble, toutes les corrections de cette page changent 1,04 % des lignes, dans 1 283 des 2 311 charts taguées. Les brackets passent de 2,99 à 3,40 pour 100 lignes et les FS de 3,58 à 3,91. Les charts `No Tech` ne gagnent que 7 brackets et 7 FS, et les sauts adjacents lus croisés baissent de 946 à 496.
- *Footswitch lu comme un jack.* Le moteur ne pénalise un jack que sous 0,1 s, soit les 16es au-dessus de 150 BPM. Au-delà, le jack est gratuit alors que le footswitch paie son déplacement. Sur `DABADABADABADABA` (`FS+`, 140 BPM, 0,107 s entre les notes), le jeu compte 37 FS et 135 JA, le thème 152 et 13. Deux ou trois notes de suite sur Haut ou Bas, à moins de 0,15 s dans un stream, coûtent maintenant 15 / temps écoulé par jack, ce qui donne ici 205 FS et 0 JA : la chart alterne sans rupture jusqu'à la mesure 75.

Un run se compte sur les notes simples : `[HD] H H H` est un triple, dont la première note répète le Haut du bracket. Restent des jacks : les répétitions qui croiseraient les pieds en footswitch (`G B H H D`), les runs isolés entre deux silences et ceux voisins d'un hold. Les runs de quatre notes ou plus ont leur propre règle, décrite plus bas. Une exception vient d'un joueur, à la mesure 12 d'`Up Up Up` : quand le run finit sur une tête de hold et qu'une flèche de côté tombe sous ce hold, cette flèche revient au pied de son côté, et un jack de ce pied sur la tête croiserait les pieds. `B B(hold) G` s'y joue `G D G` et non `G G D`. Les 5 cas de ce genre, sur 448 dans les charts taguées, étaient tous sur des charts `FS` ou `FS+`. Sur Gauche et Droite, le moteur décide seul, hors des séquences de jacks décrites plus bas. Un saut sur flèches adjacentes en plein stream préfère aussi le bracket, car le pied qui vient de frapper n'a pas le temps de s'y replacer.

Effet de toutes les corrections sur les 2 311 charts taguées, en totaux : la part de FS parmi FS + JA passe de 0,87 à 0,94 sur les charts `FS+`, les charts `No Tech` bougent à peine (0,18 à 0,19), les jacks des charts `JA` passent de 1,91 à 1,77 pour 100 lignes, et les double steps restent à 1,23. Les crossovers baissent de 2,8 % (22 914 à 22 282). Sur les 1 216 triples lus en footswitch, 4 seulement sont suivis d'un crossover : la règle ne reporte pas le problème sur la suite. Sur l'ensemble du corpus, les moyennes bougent de 0,01 au plus quand le coût du jack varie de 15 à 30 ou celui du crossover de 80 à 300. Le seuil compte davantage : à 0,176 s, la part de FS des charts `No Tech` passe de 0,17 à 0,25.

La règle des triples vient de la lecture d'un joueur sur `DABADABADABADABA`, et le corpus ne la démontre pas : jack ou footswitch, le pied qui suit un triple est le même, donc la parité ne tranche pas, et ces triples alternent parce que la règle le leur impose.

**Les séquences de jacks font exception**, et cette lecture vient aussi d'un joueur. Trois notes ou plus sur Gauche ou Droite se jouent du même pied, à toute vitesse, sauf dans les deux cas décrits plus bas. Les séries qui touchent une telle rafale se lisent alors en jacks, de proche en proche. Une série de quatre notes ou plus les entraîne de la même façon, si les pieds retombent juste aux deux bouts et qu'aucune mine ne tombe sur une répétition, car une mine demande un footswitch. `B B B G G G` à la mesure 38 de `Voice 2 Voice` se joue `D D D G G G`, et `B B B B H H H H D D D D` à la mesure 29 de `Tropical Boost` se joue `D D D D G G G G D D D D`. Une note seule arrête la séquence, mais pas un silence de moins de 0,4 s : aux mesures 54 et 55 de `Revolution` (`Stamina RPG 8`), `H H H` se joue `G G G` à cause des `D D D D` qui suivent une croche plus loin. Une séquence ouverte par un bracket sur sa première flèche n'est pas une séquence de jacks : elle alterne, comme à la mesure 131 d'`Into Dark`.

Une rafale abordée par le mauvais pied fait elle-même exception. Quand la marche arrive sur Droite avec le pied gauche, ou sur Gauche avec le pied droit, ce pied ne peut pas s'y installer : la rafale alterne en sideswitches et n'entraîne rien autour d'elle. `H H H B D H G G G H D` à la mesure 65 de `Everlasting Eternity` se joue `D G D G D G D G D G D` : la marche amène le pied droit en crossover sur Gauche, les trois Gauche se jouent `D G D`, et le pied gauche décroise sur le Haut suivant. Cette sortie ne compte pas comme un second crossover. La lecture se fait donc en deux passes : la première lit la marche sans les séquences de jacks, la seconde les applique. Seule une note simple juste avant la rafale fait de ce pied celui de la marche. Après un saut, les deux pieds sont libres, et la rafale revient au pied de son côté : à la mesure 74 de `Heat Death` (`Eventual Ascension 4`, Expert 11), après `[BH]`, la première lecture croisait le pied gauche sur les trois Droite pour garder le pied droit sur le roll du Haut qui suit, pour 1,7 point d'avance sur 28 000. Dans les charts taguées, les 21 rafales abordées par le mauvais pied viennent toutes après une note simple.

Les tags des auteurs vont dans ce sens, mesurés sur les notes seules, sans passer par la lecture corrigée. Un triple entre dans une telle séquence dans 13 cas sur 25 sur les charts `JA+` et 3 sur 31 sur les charts `JA` sans `FS`, contre 0 sur 439 sur les `FS+`, 1 sur 689 sur les `FS` sans `JA` et 0 sur 449 sur les charts sans aucun des deux tags. Ces comptes ne changent plus entre 0,4 et 2 s de silence. Deux triples qui se touchent sans rafale (`B B B H H H`) ne tranchent rien : on en trouve sur les `FS+` comme sur les `JA+`, ils restent donc en alternance.

Les rafales abordées par le mauvais pied suivent aussi les tags : sur les 199 rafales des charts taguées, 21 le sont, toutes sur des charts `SS`, qui comptent 45 rafales, contre 0 sur les 84 des `JA+` et les 36 des `FS+`. Le moteur n'en fait alterner que 13 jusqu'au bout, et laisse les autres en jack croisé ou en un seul sideswitch.

**Sur une chart écrite pour les sideswitches**, une rafale de trois notes alterne aussi quand le bon pied l'aborde : `D G D` sur Droite, soit deux SS. Cette lecture vient d'un joueur, à la mesure 24 de `SPIDER` (`ITL Online 2026 Unlocks`, Expert 12, `BR+ FS+ SS+`, 130 BPM) : les Droite en croches restent au pied droit, et les trois 16es se jouent `D G D`. Le joueur précise que ce choix est rare et vient du style de la chart, très orientée SS. Sur des notes rapides, alterner les pieds est plus précis qu'un jack. Sur des croches, ce serait une difficulté inutile. La chart compte comme écrite pour les SS quand sa marche, lue sans les règles des séquences, en a au moins 0,5 pour 100 lignes, et au moins 3 en tout. Après ses deux sideswitches, le pied de son côté est revenu sur la flèche, donc la suite ne change pas. Une rafale de quatre finirait sur le mauvais pied, et aucune chart taguée `SS` n'a de rafale plus longue abordée par le bon pied : celles-là restent des jacks. Un profil qui évite les sideswitches à cette vitesse garde aussi le jack.

Le seuil suit les tags, mesuré sur cette marche et pas sur la lecture corrigée. 27 des 29 charts `SS+` et 121 des 245 charts `SS` le dépassent, contre 15 des 2 180 autres charts taguées (0,7 %), et aucune de ces 15 n'a de rafale de trois abordée par le bon pied. La première chart sans tag `SS` touchée apparaîtrait sous 0,37 : `Gokusai Tensou` (`ITL Online 2025 Unlocks`, `JA`). Sur les 23 rafales de ce genre des charts `SS`, la règle en change 15, dans 5 charts : 30 JA deviennent des SS, et aucune autre technique ne change. Les 8 autres restent des jacks, sur des charts qui comptent moins de sideswitches, comme `Vintage Circuit` (0,41). Les trois exceptions ci-dessus ramènent ensuite 13 des 15 rafales au jack. Avant celle de la mesure 74 de `Heat Death`, les holds sur Bas passaient de `G D G D` à `G D G G` : un joueur les lit `G G G G` (voir les répétitions lentes plus bas).

Même sur une telle chart, la rafale de trois reste un jack dans trois cas, d'après la lecture d'un joueur :

- *À 120 BPM ou moins*, en 16es ou à la même vitesse. La rafale est alors assez lente pour qu'un jack suffise, et seul un joueur très technique la jouerait en double SS. C'est le `JA BPM Max` du profil *Tech*, fixé pour que les rafales de `Heat Death` (mesures 28 et 74) et de `Vintage Circuit` (`ECFA 2021 (14s DLC)`, Expert 14, mesure 98), en 12es à 150 BPM soit 112,5, restent des jacks, et que celle de `SPIDER`, en 16es à 130 BPM, passe en double SS. Le profil *Double step* le règle (voir plus bas).
- *Quand la ligne suivante prend la flèche de côté opposée*, seule ou dans un saut, à l'écart de la rafale ou plus vite. On sort d'un sideswitch par le Haut ou le Bas, en décroisant, presque jamais vers la flèche d'en face. `D D D G G G D` aux mesures 81, 89 et 146 de `Decadent Affliction` (`ITL Online 2026 Unlocks`, Expert 14) se joue en jacks, comme `G G G D` à la mesure 64 de `Truth In Uncertainty` (`High Chance of Stamtech`, Challenge 19) et `D D D [GB]` à la mesure 28 de `Heat Death`. Une croche plus loin, le pied a le temps de sortir : à la mesure 60 de `SPIDER`, les trois Droite en 16es suivies d'une Gauche à la croche restent `D G D`.
- *Quand une paire jouée en jack est passée avant elle dans le même stream*, abordée par le bon pied et sans mine. Le stream est alors dans une logique de jacks, et ses rafales la suivent tant que l'alternance des pieds le permet. À la mesure 37 d'`Everlasting Eternity` (`ITL Online 2025 Unlocks`, Expert 16, `BXF BU SS`), la paire `D D` fait des jacks des rafales des mesures 37, 41, 47 et 51, qui reprennent la même figure. Un silence de 0,4 s termine le stream. Le joueur précise que le double SS n'y est pas faux, mais que la logique majoritaire de la chart fait pencher vers le jack, et qu'une chart orientée footswitch et sideswitch aurait pu trancher dans l'autre sens.

Ces trois cas changent 13 rafales dans 4 charts, avec 26 SS qui deviennent des JA, et rien d'autre. Parmi les charts taguées, seule `SPIDER` garde des rafales en double SS, aux mesures 24 et 60. Abaisser le seuil de 0,5 SS pour 100 lignes devient inutile : `Vintage Circuit` est un jack par sa vitesse, et les rafales de `Gokusai Tensou` sortent vers la flèche opposée ou suivent une paire en jack.

**La figure de la mesure 61 de `SPIDER`.** `[GH]` dont le Haut est tenu, Gauche sous ce hold, puis `[GH]` à nouveau : sur une chart écrite pour les sideswitches, le premier saut est un bracket du pied gauche, opposé à la Droite qui le précède, et la Gauche sous le hold est un SS du pied droit, puisque le pied gauche tient le Haut. Le second saut est un bracket et un SS du pied gauche, et `[HD]` qui suit un BR+FS du pied droit, puis la même chose en miroir. Le joueur précise que ce n'est pas évident, et que seul le style de la chart, très orientée SS, permet de le deviner. Ailleurs, c'est un saut : l'autre pied tient le Haut, et le pied de son côté tape la Gauche dessous. Les notes seules ne départagent pas les deux lectures : un saut dont une flèche tenue encadre une note sur l'autre se trouve dans 4,0 % des charts `SS` et 4,8 % des autres. La figure complète, avec le même saut des deux côtés, n'existe que dans `SPIDER` (3 fois) et `Fuego` (`EUROCUP 2026 - HIGH`, `BU JA SJ`), qui n'est pas écrite pour les sideswitches. La règle ne change donc que `SPIDER`.

**Les longues séries sur Haut ou Bas.** Sur une série de quatre notes ou plus, ce qui sépare JA et FS n'est pas le tempo mais ce qui l'entoure : une flèche de côté au début et à la fin oblige à alterner ou non. Cette lecture vient d'un joueur, sur `Throw Handz` (Expert 11). Le moteur ne pénalise le jack que sous 0,1 s et le footswitch presque jamais, donc il mélange les deux pour rattraper sa parité d'un seul changement de pied, ce que personne ne joue : 263 séries sur 776 étaient ainsi lues dans les charts taguées, hors séries touchant un hold, surtout entre 0,1 et 0,125 s, soit 120 à 150 BPM. Il en reste 7.

Les deux bouts se lisent depuis la flèche de côté la plus proche, seule ou dans un saut adjacent, en alternant à travers les notes simples et les séries courtes. Une répétition lente, à 0,15 s ou plus, reste sur son pied : à la mesure 18 de `Smash` (`Tech-Bit Adventures 3`, Expert), `D B H H`, avec 0,6 s entre les deux Haut, finit du pied droit, donc les six Bas partent du pied gauche, alternent et retombent sur `[GB]` en BR+FS. Ils décident ainsi, à n'importe quel tempo sous 0,15 s entre les notes :

| Série de n notes | Ce qui retombe juste | Lecture | Séries |
|---|---|---|---|
| n pair, côtés opposés | l'alternance seule | FS | 671 |
| n pair, même côté | le jack seul | JA, ou FS si une mine tombe sur une répétition | 23 |
| n impair, même côté | les deux | FS | 74 |
| n impair, côtés opposés | aucun | coûts du moteur | 5 |
| un seul bout connu | les deux | FS si elle touche un stream, sinon coûts du moteur | 76 |
| aucun bout connu | les deux | coûts du moteur | 3 |

Les tags confirment la première ligne, mesurée sur les notes seules. Si les auteurs n'y pensaient pas, les séries paires tomberaient à égalité entre côtés opposés et même côté. On en compte 255 contre 6 sur les charts `FS+`, 201 contre 1 sur les `FS` ou `BXF` sans `JA`, et 3 contre 6 sur les `JA+`, où l'alternance ne guide plus l'écriture. La lecture reste indépendante des tags, car un tag dit l'intention de l'auteur, pas ce que la chart impose. Un joueur valide ainsi le FS sur deux charts `JA+` : à la mesure 43 de `Tropical Boost`, rien n'oblige au jack, et à la mesure 68 de `Preserved Valkyria`, un jack laisserait le pied droit sur les Bas juste avant `D D`, ce qui obligerait à un crossover puis un sideswitch. À la mesure 27 de `Rip & Tear`, les mines disent aussi de jouer en FS. La règle change 646 lignes dans 128 charts, avec 1 156 FS de plus, 1 145 JA de moins et 3 crossovers de moins.

Un saut adjacent qui contient la flèche de la série, juste avant ou juste après, se joue en bracket, car l'autre pied a la série : à la mesure 66 de `Throw Handz`, `[GB]`, à 0,7 s de la note précédente, se joue du pied gauche, puis les huit Bas partent du pied droit et le pied droit reprend `[BD]` en BR+FS.

Un joueur confirme aussi l'alternance de ces séries après un bracket aux mesures 41 et 45 de `Resurrection` et à la mesure 139 d'`Into Dark`.

**L'arrondi des écarts.** À 150 BPM pile, une double croche dure 0,09999999999999 s ou 0,10000000000001 s selon sa place dans la chart. Juste sous la limite de 0,1 s, un jack coûtait des milliards de points, et rien juste au-dessus : `FS FS FS JA FS FS JA` venait de là. La lecture corrigée arrondit donc les écarts à la microseconde, ce qui change 352 passages dans 163 charts. `engine=True` n'arrondit pas.

**Après un long silence.** Une note seule qui suit au moins 1 s de silence, sans hold en cours, repart comme au début d'une chart : Gauche revient au pied gauche, Droite au pied droit, et Haut ou Bas prend le pied que demandent les notes suivantes. Cette lecture vient d'un joueur. Le moteur facture un double step quelle que soit la durée du repos, donc il continue d'alterner à travers le silence : `B G D` aux mesures 54 à 57 de `Dire Dire Docks` (Beginner, `No Tech`, 1,8 puis 3,7 s de silence) se lisait `G D G`, avec deux crossovers, et se lit `D G D`. Sur 4 339 premières notes sur Gauche ou Droite après 1 s de repos, 34 étaient lues du mauvais pied, et 0 maintenant. La règle change 527 passages dans 169 charts, avec 30 crossovers, 9 double steps et 5 sideswitches de moins, dont 15 crossovers sur les charts `No Tech`. Un seul passage gagne un crossover.

La limite de 1 s est un choix, que le joueur n'a pas contesté, et le corpus ne la démontre pas : le taux de mauvais pied reste sous 1 % de part et d'autre, sans seuil net. Un hold prolonge l'activité, donc le silence se compte depuis sa fin. Un saut garde sa lecture, puisque les deux pieds bougent de toute façon : à la mesure 43 d'`UFO-mie`, `[HD]` reste le bracket opposé à celui de la mesure précédente, 1,4 s plus tôt.

**La ligne de quatre mines.** Une ligne de mines sur les quatre flèches remet aussi tout à zéro, comme un début de chart, qu'une note ou un saut la suive. Cette lecture vient d'un joueur : à la mesure 27 de `Gourmet Race`, après la ligne de mines de la fin de la mesure 26, Droite revient au pied droit au lieu du pied gauche en crossover. Il en existe 371 dans 141 charts taguées, dont 2 sur des charts `No Tech`. La règle change 55 passages dans 34 charts, avec 20 crossovers et 7 double steps de moins. Quatre mines réparties sur plusieurs lignes ne comptent pas.

**Le spin fantôme.** Un pied délogé par un switch n'a plus de position, et le moteur le place dans le coin (0, 0). Cela peut simuler un spin à 1 000 points, par exemple à la sortie d'une rafale sur Droite et pas sur Gauche. La lecture corrigée ne paie plus ce coût, ce qui change la lecture de 92 des 2 311 charts taguées. Une chart et son miroir devraient se lire pareil, pieds inversés : les lignes qui diffèrent passent de 5 089 à 4 046, sur 1,7 million. `engine=True` garde ce coût, car le jeu le compte.

**Les paires sur Gauche ou Droite.** Le moteur pénalise tout jack sous 0,1 s, jusqu'à 7 200 points à 0,096 s. Il lit donc en sideswitch presque toutes les paires rapides, même abordées par le bon pied : 91 sur 94, contre 72 sur 13 719 au-dessus de 0,1 s. Ce sideswitch met le mauvais pied sur la flèche et casse la suite. À la mesure 86 de `Double Helix`, `B D G D D H [BD]` se joue `G D G D D G [DD]` : en sideswitch, le pied gauche finirait sur Droite et le pied droit sur Haut, sans pied libre pour le bracket Bas + Droite. Un jack du pied de son côté n'est donc plus pénalisé, à aucune vitesse, et seules 3 paires rapides sur 193 restent en sideswitch. La lecture de 62 des 2 311 charts taguées change, avec 236 SS et 184 XO de moins, et 215 JA de plus. Abordées par le mauvais pied, les paires restent des sideswitches : 2 372 des 2 472 sont sur des charts `SS`. Le bon pied ne fait pas pour autant un jack, et un joueur lit deux cas en sideswitch. Une mine entre les deux notes en impose un : chaque `D D` de `D D H D D B D D H`, à la mesure 54 de `All Hail`, a une mine sur Gauche, et l'extrait se lit en jacks sans elles. Le moteur pénalise un jack sur une ligne avec mine, et les auteurs s'en servent bien ainsi : 35 % des paires latérales contiennent une mine sur les charts `SS`, et 49 % sur les `SS+`, contre 0,7 % sur les autres, alors que les mines occupent 3,2 % et 2,3 % de leurs lignes. La suite de la marche peut aussi imposer le sideswitch, sans mine : c'est le `G G` de la mesure 9 de `Neon Angel (VIP)`.

**Le premier pied.** Le premier pied ne coûte rien au moteur : il peut démarrer croisé pour s'éviter un sideswitch plus loin. `Neon Angel (VIP)` commençait ainsi du pied droit sur Gauche, ce qui transformait son premier `D D` en jack. Une chart démarre maintenant du pied de son côté sur Gauche ou Droite. Sur les 1 963 charts taguées qui commencent ainsi, 8 démarraient croisées, et 0 maintenant. `engine=True` garde la lecture du jeu.

**Le hold lâché à sa fin.** Le moteur garde un hold tenu jusqu'à la ligne de sa fin incluse : le pied qui le tient ne peut pas jouer de note sur cette ligne. Le jeu, lui, tolère qu'on lâche un hold un court instant (`TimingWindowSecondsHold`, 0,32 s dans `Preferences.ini` de cette installation d'ITGmania). À la mesure 28 de `SPIDER`, `B` tenu, `D`, puis `G` sur la ligne où le Bas finit, se lisait `G D D` avec un DS, le pied droit allant sur Gauche pendant que le gauche finissait son hold. Un joueur lit une simple alternance `G D G` tout au long de la mesure : les holds n'y sont qu'un accent de la voix. Sur une note seule qui tombe sur la ligne de fin d'un hold, le pied qui le tient peut donc le lâcher pour la jouer, si ce pied vient de ce hold et non d'un bracket dont l'autre partie est déjà sur la note, et sans croiser ni décroiser les pieds. Les coûts décident du reste. La tolérance entière de 0,32 s changeait 891 charts avec 239 crossovers de plus, et faisait échouer dix tests, dont la lecture de `Blueprint Overdrive` validée par un joueur. Sur la seule ligne de fin mais sans ces conditions, c'était 773 charts et 217 crossovers de plus : le pied qui tient s'en servait pour échapper aux brackets, et pour sauter les pieds croisés avant de décroiser en lâchant. Telle quelle, la règle change 1 639 passages dans 487 charts, avec 973 double steps, 133 brackets et 70 crossovers de moins, 63 FS et 51 JA de plus. `engine=True` ne lâche aucun hold.

**Les répétitions lentes sur Haut ou Bas.** Le moteur facture un footswitch lent entre 0,2 et 0,4 s, puis plus rien à partir de 0,4 s, une noire à 150 BPM. Sur des noires, la même flèche changeait donc de pied pour rien : les quatre holds sur Bas de la mesure 73 de `Heat Death`, espacés d'une noire, se lisaient `G D G D`. Un joueur les lit `G G G G` : on change de pied en 8es ou plus vite, pas en noires, et il n'y a là aucun intérêt à alterner. Quand une note seule sur Haut ou Bas suit une note seule sur la même flèche, ou un saut sur Haut et Bas, le coût du footswitch reste à sa valeur de 0,4 s au-delà. Un saut avec une flèche de côté n'est pas concerné : cette flèche décide du pied, et garder le Bas sur le sien obligeait à sauter les pieds croisés, comme à la mesure 54 de `Love Ya`. Un saut à la suite garde aussi ses deux pieds, car les brackets de `Resurrection` (mesure 45) et de `Throw Handz` (mesure 66) prennent bien le Bas à l'autre pied une noire plus tard, d'après un joueur. La règle change 482 passages dans 216 charts sans presque rien changer aux techniques, plus 27 charts pour les sauts sur Haut et Bas, comme `U U U` à 0,41 s dans `Rock It`, lu `G G G` au lieu de `G D G`.

**Les étiquettes FS et SS.** Le moteur ne compte un footswitch ou un sideswitch que sous 0,3 s. Un joueur compte comme tel tout changement de pied sur une flèche en 8es ou plus vite, croches pointées comprises, et pas en noires : la Gauche sous le hold de la mesure 61 de `SPIDER`, une croche pointée après le saut, soit 0,346 s à 130 BPM, est un SS. La lecture corrigée étiquette donc FS et SS sous 0,4 s, là où le moteur cesse aussi de facturer un footswitch. Cela ajoute 1 084 FS (+1,6 %) et 130 SS (+4 %) dans les charts taguées, dont 3 de chaque sur les `No Tech`. `engine=True` garde 0,3 s, et la marche qui décide si une chart est écrite pour les sideswitches aussi, pour que son seuil reste celui que les tags ont validé.

**Le kick switch, absent du moteur.** Une note tombe sur une flèche que l'autre pied tenait encore à la ligne précédente : le hold a bloqué ce pied, et celui qui arrive doit prendre sa place. Exemple à la mesure 18 de `The Girl Who Glitched` : pied gauche sur un hold Bas, pied droit sur Droite, puis pied droit sur Bas. Le moteur n'y compte qu'un double step : la flèche n'a pas de note à la ligne précédente, donc ce n'est pas un footswitch. `parity.analyze` ajoute l'étiquette KS à côté du DS éventuel ; 31 % des KS des charts taguées `KS` n'ont pas de DS, surtout parce que l'écart dépasse 0,235 s.

Cette lecture vient d'un joueur, qui valide aussi la mesure 25 de `Chemical Plant Zone`, et les auteurs de charts la confirment. Sous 0,39 s entre les deux lignes, 100 des 111 charts taguées `KS` en contiennent au moins un (90 %), contre 54 des 2 271 autres charts taguées (2,4 %), avec 2,40 KS contre 0,01 pour 100 lignes. Le taux plafonne à 90 % dès 0,38 s, alors que les autres charts montent à 3,0 % à 0,50 s. Le seuil reste juste sous 0,4 s, une noire à 150 BPM, pour que l'arrondi ne décide pas de ce cas.

Les 11 charts taguées restantes n'ont aucun changement de pied après un hold : le moteur y garde le même pied sur la flèche (`Up Up Up`, `Purrr`). Cette lecture peut être juste : le joueur confirme qu'il n'y a pas de KS aux mesures 10 et 37 d'`Up Up Up`, dont le tag `KS+` peut être une erreur de l'auteur. Le KS n'entre ni dans le modèle de notation ni dans `style.json`, et le générateur ne cherche pas à en écrire.

**Les profils de joueur.** Tout ce qui précède décrit le profil *Tech* : le joueur joue toute la technique. C'est la lecture de référence, et le profil par défaut. Le profil *Double step* lit la chart pour un joueur qui remplace les crossovers et les sideswitches par des double steps, et certains double SS par des jacks, selon la vitesse. Il change les pieds G/D, les étiquettes et les compteurs de l'éditeur, ainsi que le pad du robot. Il ne change ni le modèle de notation, ni `style.json`, ni le générateur, ni les compteurs des cartes de résultats, qui gardent la référence. Le profil *Engine* montre la lecture du jeu lui-même (`parity.analyze_as_the_game`) : les pieds de `engine=True`, comptés comme le jeu les compte, donc sans KS, et avec le XO qui ouvre un sideswitch compté en plus du SS. `engine=True` garde ces deux ajouts, sur lesquels le modèle de notation est entraîné.

La vitesse d'une note est celle de 16es au même écart de la note d'avant, soit 15 / écart en secondes. Des 16es à 200 BPM, des 32es à 100 BPM et des 8es à 400 BPM vont donc à la même vitesse. Le profil a deux réglages, à la demande d'un joueur :

- `DS BPM Min` : à cette vitesse ou moins, le joueur remplace les XO et les SS par des double steps, et au-dessus il les joue. Avec 100, en 16es à 100 BPM ou moins, ou en 8es à 200 BPM ou moins. Vide, il les joue à toute vitesse. Il remplace l'ancien couple `BPM min` et `BPM max` : au-dessus du minimum, plus rien n'est évité.
- `JA BPM Max` : à cette vitesse ou moins, une rafale de trois que la chart fait jouer en double SS devient un jack. Le profil *Tech* le fixe à 120, comme dit plus haut. Vide, aucune rafale ne devient un jack pour sa vitesse.

Les deux valent 120 par défaut. Sans `DS BPM Min` et avec un `JA BPM Max` de 120, on retrouve la lecture de référence. Le navigateur reprend l'ancien `BPM min` enregistré comme `DS BPM Min`.

La lecture reste le chemin de moindre coût. À une vitesse évitée, finir les pieds croisés, frapper une flèche de côté avec le pied de l'autre côté ou changer de pied sur une flèche de côté coûte 1 000 000 de points, donc n'arrive que si rien d'autre n'est possible. Le joueur alterne jusqu'à la flèche de côté qui l'en empêche, et le DS tombe sur cette flèche, à la place du XO : `G H B G` se joue `G D G G`, et non `G D D G`. Pour cela, un DS sur Haut ou Bas coûte 400 points de plus. Sans cette règle, `D B G H D` se lisait `D G G G D`, avec trois pas de suite du pied gauche, alors qu'un joueur lit `D G G D D`.

Un sideswitch ne devient pas lui-même un DS : la paire reste sur le pied de son côté, ce qui en fait un jack, et le DS tombe sur la note d'avant. À la mesure 70 de `Resurrection` (`ITL Online 2025 Unlocks`, Expert 13, 16es à 145 BPM), si cette vitesse est évitée, `B G G D`, lu `G D G D` avec XO et SS, se lit `G G G D` avec DS et JA, et les pieds suivants ne changent pas.

Le seuil de 0,235 s du moteur ne s'applique plus au DS à une vitesse évitée, car un XO remplacé doit rester visible, même lent : à la mesure 50 de `Beyond` (`9guys1pack`, Easy 4), à 0,435 s entre les notes, `D H G H` passe de `D G D G` avec XO à `D G G D` avec DS. Le pied libre autour d'un hold reste exclu : il joue seul de toute façon, et le compter ajoutait près de 3 500 DS sur l'échantillon ci-dessous.

Un hold ne change jamais de pied pour éviter un XO : ce changement coûte deux fois plus que le XO évité. La tête du hold prend plutôt le pied qui libère l'autre, quitte à faire un DS : `D B(hold) G` passe de `D G D` à `D D G`. Quand plusieurs holds s'enchaînent, éviter le XO peut demander de frapper une note avec le pied qui tient un hold (1 500 points, plus qu'un DS). Cette lecture n'a pas encore été jugée par un joueur.

Mesures sur 1 411 charts, soit une chanson sur dix de la bibliothèque (1,1 million de lignes) :

| Réglage | XO | SS | JA | DS | KS | Lignes dont un pied change |
|---|---:|---:|---:|---:|---:|---:|
| Tech | 9 366 | 1 330 | 6 214 | 3 977 | 231 | |
| DS 120, JA 120 (par défaut) | 2 193 | 316 | 6 394 | 13 627 | 240 | 21 245 |
| DS 120, JA vide | 2 193 | 316 | 6 392 | 13 627 | 240 | 21 246 |
| DS vide, JA vide | 9 366 | 1 336 | 6 206 | 3 977 | 231 | 4 |
| Toute vitesse | 0 | 0 | 6 762 | 16 321 | 235 | 25 211 |

Les XO se jouent donc surtout lentement. Le `JA BPM Max` ne compte presque pas tant qu'il ne dépasse pas le `DS BPM Min` : une rafale assez lente pour devenir un jack est déjà une vitesse où le joueur évite les SS. Sans aucun des deux réglages, 4 lignes changent par rapport à *Tech* sur 1,1 million, avec 6 SS de plus : les rafales à 120 BPM ou moins que *Tech* joue en jacks. Le calcul prend 0,06 s par chart en moyenne pour *Tech* et 0,09 s avec un profil, qui lit la chart deux fois. La règle vient de la description d'un joueur, pas des charts, et les tags ne peuvent pas la confirmer, puisqu'ils décrivent la chart et non la façon de l'éviter.

**Le thème calcule autrement.** Les XO, FS, SS, JA et BR de l'écran de sélection de Simply Love viennent de `GetTechniques` dans `SL-ChartParser.lua`, une heuristique plus simple qui suppose l'alternance. Les valeurs diffèrent nettement sur le corpus ITL : XO 22,9 au thème contre 10,8 au moteur, JA 19,3 contre 5,1. L'outil affiche les deux, le thème entre parenthèses.

**L'autogen du jeu n'analyse pas l'audio.** `LoadTransformedSlidingWindow` et `LoadOverlapped` ne font que convertir une chart existante vers un autre nombre de colonnes. Il n'y a donc rien à y reprendre pour lire la musique, et toute la partie musicale de ce projet est nouvelle.

**Autres patterns**, d'après la terminologie de la communauté :

- *Stream* : suite continue de notes simples sans jack.
- *Jumpstream* : stream avec des sauts réguliers.
- *Trill* : va-et-vient entre deux flèches.
- *Staircase* : G-B-H-D en escalier.
- *Gallop* : jacks courts au rythme de galop.

Les descriptions de charts ITL utilisent aussi des étiquettes, parfois suivies de `+` ou `-` : FS, DS, XO, BR, BU (burst), JA (jacks), SS, KS, RH, JU, SJ, `BXF`, `No Tech`. Leur sens exact n'est pas documenté dans le moteur ni dans le thème ; pour KS, voir plus haut.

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

## 5. Ce que les voix disent des charts humaines

Après séparation des voix (`layers.py`), chaque attaque est calée sur la grille. Une position est « jouée » si une voix y attaque avec une force d'au moins 0,25 sur 1. Mesures sur tout le corpus, charley exclu sauf mention contraire, attaques sur 12 positions par temps :

| Niveau | Notes | Sur une attaque | Sur le charley seul | Sans aucune attaque | Sans attaque, dans les mesures de 16 notes ou plus | Corrélation notes / attaques |
|---|---:|---:|---:|---:|---:|---:|
| 1-4 | 9 444 | 92,6 % | 1,7 % | 5,7 % | | 0,31 |
| 5-8 | 44 216 | 91,1 % | 3,1 % | 5,8 % | | 0,36 |
| 9-10 | 83 979 | 86,9 % | 3,7 % | 9,4 % | 13,8 % | 0,40 |
| 11-12 | 123 933 | 86,5 % | 3,2 % | 10,3 % | 14,1 % | 0,48 |
| 13-14 | 78 454 | 84,4 % | 3,2 % | 12,5 % | 17,0 % | 0,53 |
| 15+ | 41 827 | 79,6 % | 3,6 % | 16,8 % | 19,9 % | 0,53 |

À partir du niveau 11, le nombre de positions de 16e attaquées suit bien la densité d'une mesure (corrélation 0,51 à l'intérieur d'une chart) :

| Positions de 16e attaquées (force ≥ 0,35) | 4 | 6 | 8 | 10 | 12 | 14 | 16 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Notes écrites en moyenne | 5,2 | 7,9 | 9,5 | 10,7 | 11,7 | 12,7 | 14,2 |
| Mesures à 15 notes ou plus | 5 % | 12 % | 18 % | 19 % | 26 % | 33 % | 65 % |

Ce que ces données ont changé :

- **Une mesure tient ce qu'elle joue.** Les humains écrivent en moyenne 1 à 2 notes de plus que les attaques quand la mesure joue peu, et moins qu'elles quand elle joue beaucoup. Ils remplissent peu : même dans leurs mesures de 16 notes ou plus, 80 à 86 % des notes tombent sur quelque chose. Le budget de notes d'une mesure est donc plafonné par ses attaques, avec une marge qui augmente seulement si le niveau le demande. C'est ce qui évite le mur de 16es.
- **Le charley n'est pas une raison de streamer.** Peu de notes humaines reposent sur lui seul (environ 3 %). Un charley en 16es est la texture du morceau, pas un rythme à marcher.
- **Coller à un humain précis n'est pas la bonne cible.** Deux charts humaines d'une même chanson, à deux niveaux différents, ne corrèlent qu'à 0,49 sur le nombre de notes par mesure (375 paires). Sur des chansons qu'il n'a pas vues, le modèle de densité retenu atteint 0,53, et aucun jeu de descripteurs testé n'a dépassé 0,55. Le critère utile est le lien entre les notes et la musique.
- **Un modèle resserre les écarts.** Il prédit une moyenne, donc des densités trop proches d'une mesure à l'autre. Le générateur élargit ces écarts de 50 % autour de la densité habituelle du morceau, ce qui ramène la variation entre mesures au niveau humain (0,29 contre 0,31).
- **Les « 24es » humaines ne sont pas toujours des 24es.** Dans *PURE SILVER*, 225 notes sont sur les positions 14 et 38 d'un temps : ce sont des 16es swinguées, à 2 positions de la grille, et non des 24es.

Limites de ces chiffres : les voix sont détectées, pas connues, et la force d'attaque dépend du mix. Les seuils sont calés sur ce corpus d'ITL et de Maxx Simz.

## 6. Sources

Sources principales :

- Moteur : [`StepParityCost.cpp`](https://github.com/itgmania/itgmania/blob/release/src/StepParityCost.cpp), [`StepParityGenerator.cpp`](https://github.com/itgmania/itgmania/blob/release/src/StepParityGenerator.cpp), [`TechCounts.cpp`](https://github.com/itgmania/itgmania/blob/release/src/TechCounts.cpp), [`NoteDataUtil.cpp`](https://github.com/itgmania/itgmania/blob/release/src/NoteDataUtil.cpp). Ces fichiers viennent de la branche `release` du dépôt ITGMania, pas exactement de votre version 1.2.0 ; le cache de votre jeu confirme les résultats (88 % de correspondance exacte).
- Thème : `SL-ChartParser.lua`, `SL-ChartParserHelpers.lua` et `SL_Init.lua` de votre installation.
- Cache du jeu : `%APPDATA%\ITGmania\Cache\Songs`, qui contient les compteurs calculés par le moteur, utilisés comme vérité de référence.

Communauté et recherche :

- [Stepmania Terminology](https://louise500.wordpress.com/2012/03/18/stepmania-terminology-4-2/)
- [Techniques, Rhythmic Footsteps](https://rhythmickeystrokes.wordpress.com/tag/techniques/)
- [Dance Dance Convolution](https://arxiv.org/pdf/1703.06891), pour la séparation entre placement et choix des flèches
- D. Fitzgerald, *Harmonic/Percussive Separation using Median Filtering*, DAFx 2010, pour la séparation du spectrogramme
- J. Salamon et E. Gómez, *Melody Extraction from Polyphonic Music Signals using Pitch Contour Characteristics*, IEEE TASLP 2012, pour la salience par sommation d'harmoniques

Les discussions communautaires ont peu pesé : plusieurs glossaires ont refusé l'accès automatisé, et les usages actuels ont surtout été déduits des charts elles-mêmes.
