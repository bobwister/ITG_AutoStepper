# ITG AutoStepper

Génère des stepcharts pour [ITGMania](https://www.itgmania.com/) à partir de fichiers audio, hors ligne : déposez un `.ogg`, choisissez les difficultés, et récupérez un `.ssc` prêt à jouer. Une prévisualisation et un éditeur intégrés permettent de relire et corriger la chart sans lancer le jeu.

## Lancer

```
pip install -r requirements.txt
python -m autostepper
```

Ou double-cliquez sur `AutoStepper.bat`. L'application s'ouvre dans sa propre fenêtre (Edge ou Chrome en mode application) et s'arrête quand vous la fermez. Tout reste sur votre machine.

## Utilisation

1. **Déposez un ou plusieurs fichiers** `.ogg` (ou `.mp3`, `.wav`). L'analyse détecte BPM, offset, silences et sections, et sépare les voix de la musique : mélodie, basse, caisse claire, kick et charley s'affichent mesure par mesure sous la forme d'onde, les creux assombris.
2. **Réglez les difficultés.** Pour chacune : niveau fixe ou `AUTO`, et sliders Stream, Speed, Tech et Voix (ce que les pieds suivent, des percussions à la mélodie), chacun fixe ou `AUTO`. Sous chaque slider, une estimation indique ce que le réglage donnera sur cette chanson.
3. **Cliquez sur Génération.** Chaque chart affiche son niveau estimé, sa densité, son breakdown de stream, ses compteurs XO, FS, SS, JA, BR, BT, DS, KS, HS (leur définition s'affiche au survol) et la part de ses pas sur les percussions, la mélodie et la basse. Le bouton « Autre version » en propose une variante.
4. **Prévisualisez et éditez** si besoin, puis cliquez sur **Enregistrer les .ssc**. Le bouton « Songs ITGMania » choisit directement le pack `AutoStepper` du jeu.

### Analyser une chart existante

Cliquez sur **Analyser une chart existante** et choisissez un `.ssc` ou un `.sm` : son audio est retrouvé dans le même dossier. Vous pouvez aussi déposer le dossier de la chanson, ou le fichier avec son audio.

La chanson rejoint la liste de gauche, en magenta. Chaque chart dance-single y apparaît comme une chart générée : bilan, niveau estimé par le modèle face au niveau annoncé, techniques, et dans l'éditeur les pieds G/D et les techniques sur les notes, recalculés à chaque modification.

- **Les voix de la musique** arrivent quelques secondes après les charts : leur séparation prend une dizaine de secondes par chanson, et l'éditeur s'ouvre sans les attendre. Une chart qui a sa propre synchro voit les voix à leur place sur ses temps.
- **Ajouter des difficultés** : le panneau **Ajouter** génère celles qui manquent au fichier, par exemple un Hard à côté d'un Expert. Elles sont écrites d'après la musique, pas en simplifiant les charts existantes, et sur le BPM et l'offset du fichier. Celles du fichier sont verrouillées et jamais remplacées. En `AUTO`, le niveau se déduit des charts du fichier (avec un Expert 13, un Hard vise 11). Les charts ajoutées portent la mention « ajoutée », et le bouton « Autre version » n'existe que pour elles. **Génération** ne traite alors que la chanson sélectionnée.
- **Synchro du fichier et du spectrogramme** : quelques secondes après l'ouverture, un encadré compare le BPM et l'offset du fichier à ceux détectés dans l'audio, et signale les écarts en orange. Rien n'est corrigé tout seul. Un BPM lu au double ou à la moitié est le même tempo, donc pas une alerte. L'offset se compare au temps près, et un écart de 15 ms ou moins est dans la marge de la détection. Avec un autre BPM, les offsets ne se comparent pas. Le panneau **Synchro** de l'éditeur reprend ces valeurs, là où la synchro se corrige à la main.
- **Sans audio**, tout reste disponible sauf la musique, ses voix, la génération et la comparaison de synchro : la lecture défile avec les claps seuls.
- **Le fichier d'origine n'est jamais modifié** tant que vous n'enregistrez pas. Le bouton **Enregistrer les .ssc** n'écrit que les chansons modifiées, dans le dossier de sortie. Les balises, les charts des autres modes de jeu (doubles…) et les charts non modifiées sont conservées telles quelles. Si un `.ssc` existe déjà à cet endroit, sa première version est gardée à côté en `.ssc.old`. Les images (bannière, fond) ne sont pas copiées.

### Bibliothèque de chansons

Le panneau **Bibliothèque**, à gauche (bouton du même nom dans l'en-tête pour l'afficher ou le masquer), liste le contenu d'un dossier `Songs` de référence : packs et chansons. Choisissez-le avec **Choisir le dossier SONGS…**, avec **Songs ITGMania**, ou en saisissant son chemin. Il est retenu et relu à chaque démarrage ; le bouton ⟳ le relit à la demande.

- **Parcourir** : les packs se déplient d'un clic. Chaque chanson affiche son artiste et le niveau de ses charts dance-single.
- **Rechercher** : la recherche porte sur le titre, le sous-titre, l'artiste, leurs translittérations, le pack et le nom du dossier, sans tenir compte des accents ni de la casse. Plusieurs mots se cumulent.
- **Trier et filtrer** : par pack, titre, artiste, niveau le plus haut ou le plus bas, ou date de modification ; un filtre isole un pack.
- **Ouvrir** : le bouton **Ouvrir** (ou un double-clic) amène la chanson dans la **Zone de travail**, au milieu, où elle se comporte comme une chart existante. Vous pouvez aussi **glisser-déposer** la chanson de la bibliothèque vers la Zone de travail. Une chanson déjà ouverte est simplement sélectionnée. Elle reste marquée « Ouverte » dans la bibliothèque.

La bibliothèque ne lit que l'en-tête des fichiers et ne modifie rien dans le dossier de référence : une chanson ouverte est copiée comme n'importe quel fichier, et seul **Enregistrer les .ssc** écrit, dans le dossier de sortie. La zone de travail ne contient que ce que vous y amenez ou y déposez.

### Éditeur

| Action | Commande |
|---|---|
| Lecture / pause | `Espace` |
| Poser ou retirer une note au repère | `1 2 3 4` ou `Q S D F` (un simple clic ne pose rien) |
| Dessiner un hold ou un roll | glisser verticalement |
| Effacer | clic droit |
| Avancer d'un pas de grille / d'une mesure | molette ou `↑ ↓` / `PgUp PgDn` |
| Sélectionner une zone | `Maj` + glisser, puis miroir, copier, coller, supprimer |
| Annuler / rétablir | `Ctrl+Z` / `Ctrl+Y` |
| Vitesse de défilement | `Ctrl` + molette |

Le haut de l'éditeur indique le fichier d'origine et son dossier, avec une icône qui copie ce chemin dans le presse-papier et un bouton pour l'afficher dans l'Explorateur, et le bouton **Retour** ramène à la sélection des chansons. Le chemin est connu pour tout fichier choisi avec **Analyser une chart existante** ou en cliquant sur la zone de dépôt. Il reste inconnu pour un fichier glissé dans la fenêtre : un navigateur ne le donne pas.

Les pieds déduits par l'algorithme du moteur, corrigé sur deux points (voir [l'analyse](docs/ANALYSE.md#3-techniques--ce-que-le-moteur-compte-vraiment)), et les techniques détectées s'affichent sur les notes et se recalculent à chaque modification. Un hold switch (HS) s'affiche sur le hold, là où l'autre pied revient le tenir, sans note : sa lettre G ou D en pointillés, puis l'étiquette HS, avec XO quand ce retour croise les pieds. Les taps d'un roll s'affichent de même, car un roll se tape tout du long et les pieds alternent dessous : le pied sur le roll qui le retape après chaque note de l'autre pied, jusqu'à sa fin, sans étiquette, ou l'autre pied qui le lui prend pour libérer le premier, avec FS (SS sur Gauche ou Droite). Ces taps sont des pas : aucun FS, JA ni DS ne se compte à travers eux. Survoler une étiquette de technique, à côté des notes ou dans les compteurs du panneau et des cartes de résultats, affiche sa définition. À gauche des flèches, cinq colonnes montrent les attaques de chaque voix : mélodie, basse, caisse claire, kick, charley. On voit ainsi si une note tombe sur quelque chose et ce que l'outil a entendu. La case « Voix de la musique » les masque. Elle reste grisée tant que la séparation est en cours, ou si la chanson n'a pas d'audio lisible.

Le slider **Vitesse** joue la musique de 50 à 200 %. La case « Claps sur les notes » ajoute un clap sur chaque note, assez fort pour s'entendre sur un morceau masterisé.

L'en-tête du panneau du robot propose trois profils de joueur, qui changent les pieds G/D, les techniques affichées, leurs compteurs et le pad du robot. Le titre des techniques, à gauche, rappelle le profil choisi, même quand le robot est masqué. **Tech**, le profil par défaut, joue toute la technique telle qu'analysée : c'est le marquage de référence. **Double step** remplace les crossovers et les sideswitches par des double steps en 16th à `BPM max` ou plus, et à `BPM min` ou moins. Les autres rythmes comptent à vitesse égale : des 32nd à 100 BPM valent des 16th à 200 BPM, et des 8th à 200 BPM valent des 16th à 100 BPM. Un champ vide retire la limite de ce côté. **Engine** joue exactement comme l'analyse le moteur d'ITGmania, sans aucune de nos corrections : ce sont les pieds et les chiffres des `#TECHCOUNTS` du jeu, sans kick switch puisque le jeu ne les compte pas. Le choix est conservé. Les compteurs des cartes de résultats et le modèle de notation gardent le marquage de référence (voir [l'analyse](docs/ANALYSE.md#3-techniques--ce-que-le-moteur-compte-vraiment)).

Sous les profils, le **pas à pas** fait jouer le robot d'un pas à l'autre : **Pas suivant ▶** joue son mouvement jusqu'au prochain pas de la chart, **◀ Pas précédent** le rejoue à rebours jusqu'au pas d'avant. Un pas est une ligne de flèches (un saut compte pour un), ou un pas sans note : le retour d'un pied sur un hold switch, ou un tap de roll. Le mouvement dure ce qu'il durerait en lecture, au BPM de la chanson et à la vitesse choisie, sans la musique, et les flèches défilent avec lui jusqu'à ce que le pas soit sur les récepteurs. Un clic pendant le mouvement enchaîne sur le pas d'après. Lecture, molette ou saut de mesure l'interrompent là où il en est.

À droite des flèches, un encart montre un robot sur un pad de danse. Les quatre touches du pad suivent ses pieds, d'après l'analyse G/D : une touche reste allumée tant qu'un pied y est posé, jusqu'à ce qu'il parte vers sa prochaine flèche ou qu'il se lève pour éviter une mine. Quand l'autre pied prend sa place (FS, SS, KS), il se lève entièrement : sorti d'un bracket, ses deux touches s'éteignent, comme le Droite de `[BD]` quand le pied gauche prend le Bas de `[GB]`. Il se lève dès que l'autre pied part vers sa touche, et au moins 0,15 s avant la note : l'autre pied arrive sur une touche libre, sans double contact. Sur un hold, il y reste jusqu'à sa fin (KS). Sur un hold switch (HS), le pied qui tient le hold le lâche pour sa note, et l'autre pied vient se poser sur la touche au moment du retour, sans note. Entre les deux, aucun pied n'est sur la touche, et elle s'éteint : le jeu compte encore le hold tenu, mais le pad montre les appuis du robot. Il joue sa note seul, même quand il pourrait garder le hold en bracket, et ne le lâche qu'une fois l'autre pied posé sur la note d'avant. Quand le hold finit avant le retour, le pied qui le tient le lâche de même pour sa note : à la mesure 61 de `Paradial Resonator`, Droite tenue, le pied droit joue le Bas seul, le pied gauche revient sur la Droite, puis joue le Haut seul, une double croche avant la fin du hold. À grande vitesse, il garde quand même sa touche la moitié du temps qui sépare ses deux notes, pour que la sienne se voie : les deux pieds se relaient alors sur la touche, côte à côte. Sur un roll, quand l'autre pied le prend au pied qui le tenait (un tap avec FS ou SS), il se pose sur la touche à ce moment, et le premier la quitte : la touche reste allumée, d'un pied à l'autre. Quand le pied sur le roll le retape, il se lève et s'y repose, comme sur un jack, et la touche s'éteint un instant : sur deux rolls à la fois, à la mesure 60 de `GOCHA GOCHA Ensemble`, les deux pieds se relaient ainsi en doubles croches. Hors hold switch, un hold garde sa touche allumée au moins jusqu'à sa fin. Un silence est une pause où le joueur revient au repos : plus de deux temps sans nouvelle flèche, et assez longue pour y rester au moins 0,75 s une fois les pieds levés, un temps après la dernière flèche. Les deux pieds se lèvent alors. Plus courte, les pieds restent sur leurs touches : sur Temporal Veil (mesure 11), le pied droit reste sur Droite pendant la Gauche du temps 4, pour sauter des deux pieds sur le saut qui suit. La croix de l'encart ou la case « Robot danseur » le masque, et ce choix est conservé. Si la fenêtre manque de place, il rétrécit puis disparaît au profit des flèches, qui se rapprochent d'abord du bord gauche : la position (mesure, temps, durée) passe alors sur deux lignes. Étroit, ses textes passent sur deux lignes plutôt que d'être coupés, et son titre devient « Robot » : rien n'est tronqué dans une fenêtre de 1280 px de large. Le fond de l'application et les images de l'encart sont découpés dans la planche `_assets` par `tools/cut_assets.py`.

Le bouton **3D** de l'encart, expérimental, remplace l'image fixe du robot par le modèle riggé de `_assets/robot_itg`, qui danse la chart. Le bouton **3D v3** fait danser à sa place celui de `_assets/robot_itg_v3`, sur le même squelette, aux semelles plus grandes : on passe de l'un à l'autre sans revoir l'image fixe, le robot affiché dansant le temps que l'autre se charge (3,8 Mo), puis reprenant la même pose dans le nouveau. Chaque pied se pose sur sa touche quand elle s'allume et la quitte quand elle s'éteint. Sur un bracket, il est à cheval sur les deux touches, talon sur la plus proche et pointe sur l'autre : `[GB]` pointe vers l'avant gauche, `[GH]` vers l'avant droit. Un pied qui tape une touche en tenant un hold est en bracket sur les deux jusqu'à la fin du hold. Il se lève du hold pour se poser sur les deux touches, et celle du hold s'éteint le temps du trajet. Entre deux touches, le pied vole, plus haut pour un long trajet, moins quand il est très rapide. Il part d'autant plus tôt que le trajet est long, comme un joueur : 0,19 s avant la note de Gauche à Bas, 0,22 s de Haut à Bas ou de Gauche à Droite (à l'anticipation par défaut, voir le style), mais jamais plus tôt qu'à mi-chemin du temps passé sur sa touche, qui reste visible en stream. Le bouton de réglages de l'encart, en 3D, ouvre le **style** du robot. Ses deux premiers réglages vont dans le même sens : plus haut, plus le jeu est optimisé. **Optimisation hauteur pieds** va des genoux levés (20 cm, à 0 %) au pied qui frôle le pad (1 cm, à 100 %), mais toujours 6 cm au moins pour libérer une touche à l'autre pied (FS, SS, KS) : à l'instant où l'autre s'y pose, le pied qui la quitte est à son plus haut. **Jeu au centre** va du milieu du pied au milieu de la flèche jusqu'au jeu le plus central, où le pied reste sur la dalle centrale et ne mord sur la flèche que d'1 cm : la pointe pour Haut, le talon pour Bas, le bord extérieur pour Gauche et Droite. Chacun se règle à la main ou en `AUTO`, par défaut : plus la chart est dure (sa note par le modèle) et technique (XO, FS, SS, BR et BT par pas), plus le robot joue au centre et moins il lève les pieds. `AUTO` est calé sur Temporal Veil (ITL Online 2026 Unlocks, Expert 13, notée 12,99, 18 techniques pour 100 pas) : 75 % et 75 %. Il atteint 100 % sur une chart notée 16,3 avec 24 techniques pour 100 pas. **Anticipation** dit combien de temps avant la note le pied quitte sa touche, de 50 à 400 ms pour aller de Gauche à Bas, les autres trajets en proportion : plus loin, plus tôt. `DÉFAUT` le remet à 191 ms. Il ne dépend pas encore de la chart. Toucher un slider le passe à la main, à partir de la valeur affichée. Le style est conservé. Il arrive au-dessus de sa touche un peu avant la note, puis s'y pose. Levé plus de 0,6 s (une mine, un footswitch, un silence), il se repose sur la dalle centrale, qui n'allume rien. Deux pieds qui se relaient sur une même touche (FS, SS) s'y partagent la place. Le corps tourne avec la ligne des pieds : un crossover le fait pivoter, du côté du pied qui croise. Le poids passe sur le pied au sol, le bassin descend autant que les jambes l'exigent, et la tête reste tournée vers l'écran. La pose ne dépend que de l'instant de la chanson : en lecture, à l'arrêt ou en faisant défiler, un même instant donne la même pose. Le poids commence à passer sur le pied avant qu'il se pose, et le bassin s'affaisse au plus bas sur la note. En lecture, le robot et les touches du pad ont 20 ms d'avance sur la musique (`PAD_LEAD` dans `playfield.js`) : on voit le pied appuyer sur la note, pas juste après. À l'arrêt, ils montrent exactement l'instant du repère. Le pad peint est environ 1,8 fois plus grand que nature face au robot, comme sur l'image fixe : à l'échelle réelle, la tête sortirait de l'encart. Le choix 2D, 3D ou 3D v3 est conservé. Three.js (licence MIT) est livré avec l'application, qui reste utilisable hors ligne. La caméra 3D est calée sur le pad peint par `tools/pip_camera.py`.

La synchro se corrige dans le panneau de gauche. Changer l'offset garde les notes ; changer le BPM (boutons `÷2` et `×2` compris) retire les charts et demande de relancer la génération. Sur une chart existante, offset et BPM gardent les notes sur leurs lignes. Une chart qui a sa propre synchro dans le fichier ne se règle pas ici.

## Robot danseur en direct

Le robot 3D de l'éditeur peut danser la chart que joue ITGmania, au moment où le jeu en est, dans sa propre fenêtre ou dans OBS.

```
python -m robot_live              # ou RobotLive.bat
python -m robot_live --simulator  # avec le simulateur
```

Le serveur écoute sur le port 8766 (`--port` pour un autre) et ouvre le robot dans une fenêtre Edge. Le jeu s'y connecte en WebSocket sur `ws://127.0.0.1:8766/ws/game`. Le serveur lit la chart avec le profil **Tech**, comme l'éditeur (`autostepper/reading.py`), et la transmet aux pages du robot. Celles-ci calculent la danse elles-mêmes avec `pad.js` et `dancer.js`, puisque la pose ne dépend que de la seconde de la chanson. Une chart déjà lue revient tout de suite (un restart, la même chart rejouée).

| Message du jeu | Quand | Champs |
|---|---|---|
| `chart` | au début de chaque chanson | `player` (`P1`, `P2`), `simfile` (le texte du fichier), `kind` (`ssc` ou `sm`), `steps_type`, `difficulty` (`Challenge` ou `Difficulty_Challenge`), et pour une Edit `description` ou `meter`. En option, `view` (`back`, `front` ou `top`) : d'où l'on voit le robot, choisi dans le jeu, qui l'emporte sur `VUE` |
| `clock` | tout du long, à chaque image du jeu | `music` (la seconde de la chanson où en sont les flèches), `engine` (l'horloge du jeu, `GetTimeSinceStart`), `rate`, `paused` |
| `stop` | en quittant la chanson | `player` : le robot se repose. Le serveur l'envoie aussi aux pages quand le jeu se déconnecte en pleine chanson |

Un message `chart` peut aussi arriver en binaire : une ligne de JSON sans `simfile`, puis les octets du fichier tels qu'ils sont sur le disque. C'est ce que fait le thème, car un simfile n'est pas toujours en UTF-8 (beaucoup d'anciens sont en Windows-1252), alors qu'un message texte doit l'être.

La page recale son horloge sur celle du jeu. Des messages reçus dans les 4 dernières secondes, elle garde celui qui est arrivé le plus vite, les autres ayant été retardés en route (une image du jeu, le réseau). Puis elle dessine le robot à chaque image, quel que soit le rythme des messages. `tools/live_check.py` le mesure avec des messages retardés de 0 à 40 ms : moins de 1,5 ms d'écart avec la musique, en lecture, à 1,5×, après un saut, et à l'arrêt en pause.

- **Fenêtre** : `http://127.0.0.1:8766/robot`. Elle reste animée même cachée sous le jeu, pour une capture de fenêtre.
- **OBS** : une source *Navigateur* sur `http://127.0.0.1:8766/robot?bg=transparent`, en 368 × 514 ou un multiple : seuls le pad et le robot apparaissent. `bg=00ff00` les pose sur une couleur unie. **Seulement pendant les chansons** : `http://127.0.0.1:8766/robot?idle=hide`. Hors d'une chanson, la source est entièrement transparente. La pièce, le pad et le robot apparaissent en fondu quand la chart arrive, au lancement de la chanson, et disparaissent quand le jeu la quitte, à la fin, sur un abandon ou un échec, le robot gardant sa dernière pose. Ils disparaissent aussi si le jeu se ferme ou si le serveur s'arrête. Avec `bg=transparent` en plus, la pièce ne s'affiche pas. Comme rien n'est visible hors des chansons, une chart illisible n'est signalée que dans la console. OBS charge la page au démarrage : si robot_live est lancé après OBS, il faut actualiser la source (son bouton *Actualiser*). Le serveur demande au navigateur de revérifier chaque fichier à chaque chargement (`Cache-Control: no-cache`) : après une mise à jour de robot_live, actualiser la source suffit.
- **Depuis un autre PC du réseau** (un navigateur, ou OBS sur le PC de stream) : lancer `RobotLive.bat`, qui ajoute `--reseau` de lui-même (ou `python -m robot_live --reseau`), puis ouvrir là-bas l'adresse que la console affiche, `http://<adresse de ce PC>:8766/robot` ou `http://<nom de ce PC>:8766/robot`, avec les mêmes réglages d'adresse. Rien à installer sur l'autre PC : il dessine le robot lui-même, et ne reçoit que la chart et l'horloge. Il peut seulement regarder : la connexion du jeu et le simulateur (qui lit des fichiers du disque) restent réservés au PC du robot. Il faut que le pare-feu de Windows laisse Python accepter des connexions sur ce réseau (il le demande au premier lancement), et que la box donne toujours la même adresse à ce PC (une réservation dans la box), sinon passer par son nom. `tools/live_check.py --reseau` vérifie le tout par l'adresse réseau de ce PC. Si personne ne regarde le robot sur ce PC, `RobotLiveNoWindow.bat` fait la même chose sans ouvrir sa fenêtre (`--no-window`) : le serveur tourne alors jusqu'à Ctrl+C ou la fermeture de la console. Pour qu'il se lance tout seul à chaque ouverture de session Windows (console réduite dans la barre des tâches), lancer une fois `RobotLiveDemarrage.bat` sur ce PC ; le relancer le désactive.
- **Autres réglages de l'adresse** : `player=P2` (par défaut, le premier joueur dont une chart arrive), `model=v1` (le v3 par défaut), `lead=20` (millisecondes d'avance du robot sur la musique, négatif pour du retard : de quoi le caler sur la capture du jeu), `hud=0` (sans la légende).

**Le style du robot** se règle dans `robot_live/reglages.py`, avec les curseurs du panneau « Style du robot 3D » de l'éditeur : `OPTIMISATION_HAUTEUR_PIEDS` et `JEU_AU_CENTRE` (de 0 à 100 %, ou `"AUTO"` : selon la chart), `ANTICIPATION` (de 50 à 400 ms, ou `"DÉFAUT"` : 191 ms). Il règle aussi d'où l'on voit le robot, avec `VUE` : `"BACK"` (de dos, par défaut, sur le pad peint, comme dans l'éditeur), `"FRONT"` (de face, sur le même pad peint et dans la même pièce que de dos : le robot regarde la caméra, il joue la flèche Droite à gauche de l'image, à sa droite à lui, et la flèche Haut au premier plan ; les flèches peintes se lisent alors de face). Le jeu peut aussi choisir la vue, avec l'option du thème (ci-dessous) : elle l'emporte alors sur `VUE`, et le robot la garde entre deux chansons, jusqu'à la chart suivante. `VUE` sert donc au simulateur, qui n'en choisit pas. Il suffit d'enregistrer le fichier : le robot change aussitôt, même en pleine chanson, et la console le confirme. Une valeur mal écrite est signalée dans la fenêtre du robot et dans la console, et le robot garde ses réglages d'avant. Le fichier est lu sans être exécuté. `--reglages` en donne un autre.

**Dans ITGmania**, avec le thème Simply Love modifié (`Simply-Love-SM5-itgmania-release_wister`) : option *Robot danseur* → *Tech-Back* (de dos) ou *Tech-Face* (de face) dans les Aesthetic Modifiers (ScreenPlayerOptions4), pour chaque joueur. Il faut autoriser le jeu à joindre le robot, une fois, dans son `Save\Preferences.ini`, jeu fermé. Ce fichier est d'ordinaire dans `%APPDATA%\ITGmania`. Si le dossier du jeu contient un fichier `Portable.ini`, même vide, le jeu garde `Save` et `Cache` dans son propre dossier : par exemple `C:\Jeux\ITGmania_1.2.0\Save\Preferences.ini`. Il faut y mettre `HttpEnabled=1` et `127.0.0.1` ajouté à `HttpAllowHosts`, sans espace après la virgule (`HttpAllowHosts=*.groovestats.com,127.0.0.1`). Le thème garde la connexion d'un écran à l'autre (`Scripts/SL-DancingRobot.lua`), et le robot peut être lancé avant ou après le jeu. La seconde envoyée est celle où les flèches arrivent sur les récepteurs : `GetMusicSecondsVisible()` plus le décalage global du jeu (multiplié par la vitesse).

Le **simulateur** (`/simulator`) tient la place du jeu : il joue une chanson de `_example` ou n'importe quel `.ssc` ou `.sm` du disque, avec sa musique, et envoie au serveur exactement les messages du jeu. Lecture, pause, ±5 s, vitesse, changement de chart ou de joueur, « Quitter la chanson », et une gigue réseau simulée.

Limites actuelles : dance-single seulement. Le robot danse la chart telle qu'elle est écrite : Mirror, Left, Right et Shuffle ne sont pas encore pris en compte. Une chart longue jamais lue met quelques secondes à arriver (sa lecture, et sa note par le modèle, que suit le style `AUTO`) : le jeu pourra l'envoyer dès qu'elle est choisie.

## Comment ça marche

| Étape | Module | Principe |
|---|---|---|
| Analyse audio | `audio.py` | Flux spectral multi-bande à 5,8 ms. BPM par périodogramme des onsets, phase par peigne replié sur le temps, temps fort par kick/snare, nouveauté et début de chanson. |
| Séparation des voix | `layers.py` | Séparation harmonique/percussive du spectrogramme par filtres médians. Kick, caisse claire et charley viennent de la partie percussive, basse et mélodie de la partie harmonique. La mélodie est suivie note par note : hauteur, début et durée. |
| Partition | `score.py` | Chaque attaque de chaque voix est calée sur une grille de 12 positions par temps (noires à 32es). Une attaque n'allume qu'une position : une suite de 24es se lit en 24es, pas en 16es floues. |
| Lecture de la grille | `features.py` | 86 descripteurs par position candidate et 87 par mesure : ce que joue chaque voix, sa présence, l'écart avec le reste de la chanson, la note de mélodie, la famille rythmique du passage. |
| Placement | `generate.py` | La musique décide, dans cet ordre. Un modèle donne le nombre de notes de chaque mesure, plafonné par ce qu'elle joue. Chaque temps est lu comme droit, en triolets, en 24es ou en 32es. Un autre modèle classe les positions, et une mesure qui joue comme une précédente reprend son rythme. |
| Niveau | `rating.py` | Boucle fermée : on place, on note, on ajuste la densité. La marge augmente pour toutes les mesures, mais les creux restent des creux : un niveau que la musique ne porte pas sort plus bas, et la carte le signale. |
| Flèches | `stepper.py` | Recherche par faisceau qui suit les deux pieds : alternance, enchaînements appris par niveau, budgets de techniques, notes répétées et contour mélodique, passages répétés rejoués ou mis en miroir. |
| Synchro d'un fichier ouvert | `sync.py` | Compare le BPM du fichier à celui de l'audio, puis mesure l'écart d'offset sur la grille du fichier, dans son plus long passage à BPM constant. |
| Bibliothèque | `library.py` | Parcourt le dossier `Songs` : un dossier avec un `.ssc` (de préférence) ou un `.sm` est une chanson, le dossier au-dessus est son pack. Lit l'en-tête seulement, en tâche de fond. |
| Robot 3D | `pad.js`, `dancer.js`, `robot3d.js` | Les appuis de chaque pied sortent de la même passe que l'éclairage des touches. La pose s'en déduit à chaque instant, et les jambes suivent par cinématique inverse à deux os sur le squelette du modèle. Les longueurs et positions des os sont lues dans chaque modèle ; seule la place de la semelle sous la cheville est mesurée sur le maillage (`MODELS` dans `robot3d.js`). |
| Analyse moteur | `parity.py`, `metrics.py` | Portages de `StepParityGenerator` et `TechCounts` du moteur, et du parseur du thème Simply Love. L'affichage corrige deux erreurs du moteur ; la notation et la validation gardent ses chiffres exacts. |

L'analyse du format, des notions et du corpus est détaillée dans [docs/ANALYSE.md](docs/ANALYSE.md).

Le sélecteur du robot propose un quatrième profil **Physics**, expérimental : il
cherche des trajectoires selon le déplacement, la cadence, la posture et la pression
des brackets, sans lire les intentions de style de la chart. Il ne change que les
pieds et les techniques : le pad et le robot 3D les jouent comme sous les autres
profils, avec les mêmes réglages de hauteur, de centrage et d'anticipation. Quand
Physics est le profil choisi, une chart ouverte s'affiche tout de suite et ses pieds
sont cherchés en arrière-plan, pour le robot choisi ; la chart ouverte dans l'éditeur
passe en priorité. Le calcul peut prendre plusieurs dizaines de secondes par chart
longue. Lu autrement (autre robot, notes
modifiées), un compteur indique le temps de calcul écoulé ; les lectures récentes
sont gardées, et une même chart demandée deux fois n'est calculée qu'une fois. Une recherche sans solution affiche
une erreur persistante sous le sélecteur ; recliquer Physics permet de réessayer.
Les hypothèses et limites du modèle réduit sont
décrites dans [docs/PHYSICS.md](docs/PHYSICS.md).

## Résultats mesurés

### La chart suit-elle la musique ?

Sur 40 chansons exclues de l'entraînement (52 charts), avec le timing humain, face à la version précédente du générateur. Les trois premières colonnes demandent le même niveau que la chart humaine. Les deux dernières prennent les 14 charts humaines de niveau 12 ou plus et demandent deux niveaux de plus : c'est là que l'ancienne version noyait tout sous les 16es.

| Mesure | Avant | Maintenant | Humain | Avant, 12+ demandé +2 | Maintenant, 12+ demandé +2 |
|---|---:|---:|---:|---:|---:|
| Notes par mesure corrélées aux attaques de la mesure | 0,43 | **0,64** | 0,39 | 0,35 | **0,81** |
| Densité des creux face au reste | 0,63 | **0,45** | 0,61 | 0,73 | **0,35** |
| Mesures dans un mur (4 mesures ou plus à 15 notes ou plus) | 6,4 % | **3,4 %** | 3,8 % | 62 % | **30 %** |
| Longueur moyenne d'un stream, en mesures | 1,38 | **0,35** | 0,87 | 7,6 | **2,4** |
| Relief : variation de la densité entre mesures (CV) | 0,27 | **0,29** | 0,31 | 0,16 | **0,30** |
| Notes sur une attaque de percussion, basse ou mélodie | 85 % | **90 %** | 85 % | 77 % | **86 %** |
| Notes où rien ne joue | 11 % | **6 %** | 11 % | 19 % | **11 %** |
| Notes sur des 24es, 32es ou plus fines | 0,01 % | **0,35 %** | 1,68 % | 0,12 % | **3,2 %** |
| Écart au niveau demandé | 0,21 | 0,22 | | 0,66 | 0,68 |

La version précédente tourne avec ses modèles livrés, qui connaissaient ces chansons : la comparaison l'avantage. Les réglages de contraste et de mémoire rythmique ont été ajustés sur ces mêmes 40 chansons, donc ces gains sont un peu optimistes.

### Le reste

| Mesure | Résultat |
|---|---|
| Notes humaines tombant sur la grille détectée à 15 ms près | 97,3 % en moyenne, médiane 100 % |
| BPM exact (401 chansons à BPM constant) | 88,5 %, 10,7 % d'erreurs ×2 ou ÷2 |
| Erreur de phase quand le BPM est juste | médiane +1,3 ms, 94 % sous 10 ms |
| Temps fort correct | 70 % |
| Placement par rapport à l'humain (F1, timing humain) | 0,77 (0,70 avec le timing détecté), contre 0,79 et 0,72 avant |
| Écart au niveau demandé, selon le modèle de notation | 0,22 niveau en moyenne (0,26 avec le timing détecté) |
| Modèle de notation, validation croisée sur des notes humaines | erreur de 0,43 niveau, 92 % à ±1 |
| Portage du moteur (ITGmania 1.2.1), sur 2 233 charts du cache du jeu | 99,0 % identiques sur tous les compteurs, écart moyen ≤ 0,011 |

Le modèle de notation est aussi celui qui guide la génération : ces « 0,22 niveau » montrent que la boucle fermée converge, pas qu'un joueur noterait la chart ainsi.

Coller à un humain précis n'est pas un objectif en soi : deux charts humaines d'une même chanson ne corrèlent qu'à 0,49 sur le nombre de notes par mesure (375 paires), et le générateur est à 0,49. Le léger recul du F1 vient de là : le générateur suit les attaques de plus près que les humains.

Temps typique : environ 15 s d'analyse pour un morceau de 2 min 30, puis 0,5 à 2,5 s par chart.

## Limites connues

- **Pas encore jugé à l'oreille ni aux pieds.** Les mesures comparent la génération aux charts humaines et aux voix détectées, mais je n'ai ni écouté ces morceaux, ni joué ces charts, ni chargé les `.ssc` dans ITGMania. Le format reprend les mêmes balises que le fichier d'exemple.
- **La séparation des voix reste une estimation.** Elle se fait sans modèle de séparation de sources : dans un mix dense, une voix peut déborder sur une autre, et le suivi de mélodie ne suit qu'une ligne, parfois la mauvaise. Les colonnes de voix de l'éditeur montrent ce que l'outil a entendu.
- **Le rythme est plus varié que chez les humains** : 4,8 bits contre 4,2 pour le motif d'une mesure. Un humain reprend davantage les mêmes motifs, et cela peut se sentir.
- **Trop de crossovers** : 1,5 pour 100 pas contre 0,7 chez l'humain, à niveau égal.
- **Une chanson sur dix a un BPM doublé ou divisé par deux**, souvent les morceaux entre 86 et 122 BPM. La chart reste dans le bon tempo réel et les boutons `÷2` et `×2` corrigent l'affichage.
- **Le temps fort se trompe dans 30 % des cas.** Les notes restent justes, mais les barres de mesure sont décalées.
- **Les changements de tempo sont peu détectés** : 13 chansons sur 99 à timing variable, ce qui inclut les stops et les petites variations. Les notes y restent à 92,7 % sur la grille. Les stops ne sont pas générés.
- **Le niveau a un plafond selon la musique et le BPM.** Un niveau que la musique ne porte pas sort plus bas plutôt que noyé sous les 16es : sur *Exquisite* (140 BPM), la note plafonne vers 12, même si l'on demande 16. La carte de résultat signale un écart de plus d'un niveau en orange, et monter Stream au-dessus de 50 % force la densité, au prix du relief.
- **Les 24es et 32es restent sous-représentés** : 0,35 % des notes contre 1,68 % chez l'humain, à niveau égal. Une suite clairement jouée est bien écrite, mais les passages moins nets retombent sur une valeur plus simple. Les 16es swinguées, placées entre deux positions de la grille, sont jouées sur la position la plus proche.
- **Seul `dance-single` est généré et analysé.** Les autres modes d'un fichier ouvert sont conservés à l'enregistrement, mais ni affichés ni notés.
- **Une difficulté ajoutée suit la synchro de la chanson**, pas celle qu'une chart du fichier aurait en propre. Une synchro faite d'effets de BPM extrêmes est refusée, avec un message.
- **Sur une chart existante, l'aperçu ignore les effets visuels** (`#SPEEDS`, `#SCROLLS`, `#ATTACKS`) : le défilement reste régulier. Warps, stops et delays sont bien pris en compte.

## Réentraîner les modèles

Les modèles dans `autostepper/models/` dépendent de la version de scikit-learn : en cas d'erreur au chargement, ou pour changer de packs de référence (chemins en tête des scripts) :

```
python tools/build_style.py        # patterns et statistiques par niveau
python tools/build_dataset.py      # descripteurs audio, cache dans data/cache
python tools/train_models.py       # densité, placement, sauts, holds, notation, niveau auto
```

Évaluer :

```
python tools/validate_parity.py --pack "" --songs <dossier Songs> --cache <dossier Cache\Songs>   # portage du moteur contre le cache du jeu
python tools/eval_tempo.py         # BPM et offset
python tools/train_models.py --holdout && python tools/eval_generator.py && python tools/eval_musicality.py
python -m pytest tests             # tests automatiques
python tools/ui_check.py --out <dossier>   # parcours complet dans Edge, avec captures
python tools/robot_check.py               # le robot 3D sur chaque chart de _example : pieds sur les touches allumées (--model v2 : le modèle v2)
python tools/live_check.py                # le robot en direct dans Edge : sa synchro avec le jeu mesurée, ses pages en images
```

Par défaut, `validate_parity.py` lit le cache de l'installation portable `C:\Jeux\ITGmania_1.2.0\Cache\Songs`, celle qui contient un `Portable.ini`. Il ouvre les chansons dans `C:\Jeux\ITGmania\Songs`, le dossier que cette installation déclare dans `AdditionalSongFoldersWritable`. Sans `Portable.ini`, le cache est dans `%APPDATA%\ITGmania\Cache\Songs`, et il faut le donner avec `--cache`.
