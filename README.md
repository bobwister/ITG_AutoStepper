# ITG AutoStepper

Génère des stepcharts pour [ITGMania](https://www.itgmania.com/) à partir de fichiers audio, hors ligne : déposez un `.ogg`, choisissez les difficultés, et récupérez un `.ssc` prêt à jouer. Une prévisualisation et un éditeur intégrés permettent de relire et corriger la chart sans lancer le jeu.

## Lancer

```
pip install -r requirements.txt
python -m autostepper
```

Ou double-cliquez sur `AutoStepper.bat`. L'application s'ouvre dans sa propre fenêtre (Edge ou Chrome en mode application) et s'arrête quand vous la fermez. Tout reste sur votre machine.

## Utilisation

1. **Déposez un ou plusieurs fichiers** `.ogg` (ou `.mp3`, `.wav`). L'analyse détecte BPM, offset, silences et sections.
2. **Réglez les difficultés.** Pour chacune : niveau fixe ou `AUTO`, et sliders Stream, Speed et Tech, chacun fixe ou `AUTO`. Sous chaque slider, une estimation indique ce que le réglage donnera sur cette chanson.
3. **Cliquez sur Génération.** Chaque chart affiche son niveau estimé, sa densité, son breakdown de stream et ses compteurs XO, FS, SS, JK, BR, DS. Le bouton « Autre version » en propose une variante.
4. **Prévisualisez et éditez** si besoin, puis cliquez sur **Enregistrer les .ssc**. Le bouton « Songs ITGMania » choisit directement le pack `AutoStepper` du jeu.

### Analyser une chart existante

Cliquez sur **Analyser une chart existante** et choisissez un `.ssc` ou un `.sm` : son audio est retrouvé dans le même dossier. Vous pouvez aussi déposer le dossier de la chanson, ou le fichier avec son audio.

La chanson rejoint la liste de gauche, en magenta. Chaque chart dance-single y apparaît comme une chart générée : bilan, niveau estimé par le modèle face au niveau annoncé, techniques, et dans l'éditeur les pieds G/D et les techniques sur les notes, recalculés à chaque modification. La génération ne s'applique pas à ces chansons.

- **Sans audio**, tout reste disponible sauf la musique : la lecture défile avec les claps seuls.
- **Le fichier d'origine n'est jamais modifié** tant que vous n'enregistrez pas. Le bouton **Enregistrer les .ssc** n'écrit que les chansons modifiées, dans le dossier de sortie. Les balises, les charts des autres modes de jeu (doubles…) et les charts non modifiées sont conservées telles quelles. Si un `.ssc` existe déjà à cet endroit, sa première version est gardée à côté en `.ssc.old`. Les images (bannière, fond) ne sont pas copiées.

### Éditeur

| Action | Commande |
|---|---|
| Lecture / pause | `Espace` |
| Poser ou retirer une note au repère | `1 2 3 4` ou `Q S D F`, ou clic |
| Dessiner un hold ou un roll | glisser verticalement |
| Effacer | clic droit |
| Avancer d'un pas de grille / d'une mesure | molette ou `↑ ↓` / `PgUp PgDn` |
| Sélectionner une zone | `Maj` + glisser, puis miroir, copier, coller, supprimer |
| Annuler / rétablir | `Ctrl+Z` / `Ctrl+Y` |
| Vitesse de défilement | `Ctrl` + molette |

Les pieds déduits par l'algorithme du moteur (G/D) et les techniques détectées s'affichent sur les notes et se recalculent à chaque modification.

La synchro se corrige dans le panneau de gauche. Changer l'offset garde les notes ; changer le BPM (boutons `÷2` et `×2` compris) retire les charts et demande de relancer la génération. Sur une chart existante, offset et BPM gardent les notes sur leurs lignes. Une chart qui a sa propre synchro dans le fichier ne se règle pas ici.

## Comment ça marche

| Étape | Module | Principe |
|---|---|---|
| Analyse audio | `audio.py` | Flux spectral multi-bande à 5,8 ms. BPM par périodogramme des onsets, phase par peigne replié sur le temps, temps fort par kick/snare, nouveauté et début de chanson. |
| Lecture de la grille | `features.py` | 46 descripteurs pour chaque position de 16e et de 12e : énergie par bande, mesures voisines, activité par subdivision, tenue. |
| Placement | `generate.py` | Un modèle appris dit où les stepartists posent leurs pas selon le niveau. S'y ajoutent les limites du niveau, le plan de stream, et les mêmes rythmes sur les passages qui se répètent. |
| Niveau | `rating.py` | Boucle fermée : on place, on note, on ajuste la densité jusqu'au niveau demandé. |
| Flèches | `stepper.py` | Recherche par faisceau qui suit les deux pieds : alternance, enchaînements appris par niveau, budgets de techniques, notes répétées et contour mélodique, passages répétés rejoués ou mis en miroir. |
| Analyse moteur | `parity.py`, `metrics.py` | Portages de `StepParityGenerator` et `TechCounts` du moteur, et du parseur du thème Simply Love. |

L'analyse du format, des notions et du corpus est détaillée dans [docs/ANALYSE.md](docs/ANALYSE.md).

## Résultats mesurés

Sur les 500 chansons d'ITL Online 2026 et Unlocks pour la synchro, et sur 40 chansons exclues de l'entraînement pour la génération (52 charts, même niveau que la chart humaine) :

| Mesure | Résultat |
|---|---|
| Notes humaines tombant sur la grille détectée à 15 ms près | 97,3 % en moyenne, médiane 100 % |
| BPM exact (401 chansons à BPM constant) | 88,5 %, 10,7 % d'erreurs ×2 ou ÷2 |
| Erreur de phase quand le BPM est juste | médiane +1,3 ms, 94 % sous 10 ms |
| Temps fort correct | 70 % |
| Placement par rapport à l'humain (F1, timing humain) | 0,79 (0,72 avec le timing détecté) |
| Écart au niveau demandé, selon le modèle de notation | 0,19 niveau en moyenne, toutes les charts à ±1 |
| Modèle de notation, validation croisée sur des notes humaines | erreur de 0,43 niveau, 92 % à ±1 |
| Portage du moteur, sur 400 charts du cache du jeu | 88 % identiques sur tous les compteurs, écart moyen ≤ 0,12 |

Le modèle de notation est aussi celui qui guide la génération : ces « 0,19 niveau » montrent que la boucle fermée converge, pas qu'un joueur noterait la chart ainsi.

Temps typique : environ 3 s d'analyse, puis 0,5 à 4 s par chart.

## Limites connues

- **Pas encore jugé à l'oreille ni aux pieds.** Les mesures comparent la génération aux charts humaines, mais je n'ai ni joué ces charts ni chargé les `.ssc` dans ITGMania. Le format reprend les mêmes balises que le fichier d'exemple.
- **Une chanson sur dix a un BPM doublé ou divisé par deux**, souvent les morceaux entre 86 et 122 BPM. La chart reste dans le bon tempo réel et les boutons `÷2` et `×2` corrigent l'affichage.
- **Le temps fort se trompe dans 30 % des cas.** Les notes restent justes, mais les barres de mesure sont décalées.
- **Les changements de tempo sont peu détectés** : 13 chansons sur 99 à timing variable, ce qui inclut les stops et les petites variations. Les notes y restent à 92,7 % sur la grille. Les stops ne sont pas générés.
- **Le niveau a un plafond selon le BPM.** Sur un morceau à 140 BPM, la note plafonne vers 13 même si l'on demande 17 ; la carte de résultat le signale en orange.
- **Les bursts en 24es et 32es sont rares** : ils ne se déclenchent que si l'audio les joue clairement.
- **Seul `dance-single` est généré et analysé.** Les autres modes d'un fichier ouvert sont conservés à l'enregistrement, mais ni affichés ni notés.
- **Sur une chart existante, l'aperçu ignore les effets visuels** (`#SPEEDS`, `#SCROLLS`, `#ATTACKS`) : le défilement reste régulier. Warps, stops et delays sont bien pris en compte.

## Réentraîner les modèles

Les modèles dans `autostepper/models/` dépendent de la version de scikit-learn : en cas d'erreur au chargement, ou pour changer de packs de référence (chemins en tête des scripts) :

```
python tools/build_style.py        # patterns et statistiques par niveau
python tools/build_dataset.py      # descripteurs audio, cache dans data/cache
python tools/train_models.py       # placement, sauts, holds, notation, niveau auto
```

Évaluer :

```
python tools/validate_parity.py    # portage du moteur contre le cache du jeu
python tools/eval_tempo.py         # BPM et offset
python tools/train_models.py --holdout && python tools/eval_generator.py
python -m pytest tests             # tests automatiques
python tools/ui_check.py --out <dossier>   # parcours complet dans Edge, avec captures
```
