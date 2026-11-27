# Profil Physics — spécification de l'essai

## Objectif et périmètre

Ajouter un quatrième profil, `Physics`, à côté de Tech, Double step et Engine.
Ce profil expérimental cherche une séquence d'appuis réalisable de moindre coût
physique relatif. Il ne remplace pas le profil de référence, la notation des charts
ou le port fidèle du moteur ITGmania.

Le nouveau décideur tient dans **environ 500 lignes physiques de Python**, lignes
vides et commentaires compris. Le parsing, les contraintes, la géométrie, le coût,
la recherche et l'export de ses trajectoires sont comptés dans ce budget. Les
adaptateurs UI, la documentation et les tests sont comptés séparément. C'est un ordre
de grandeur, pas une limite stricte : le test ne signale qu'un dépassement de 600 lignes.

Aucune lecture Tech, aucun tag, aucune description et aucune fréquence de technique
de la chart ne participe à la décision. Les techniques sont des annotations de la
solution, jamais des entrées du coût. Les anciennes règles restent dans les trois
profils existants, sans servir de solution de secours à Physics.

## Modèle réduit

Le modèle est géométrique et mécanique simplifié : deux pieds avec zones talon et
pointe, un bassin et deux jambes à deux segments. Les paramètres correspondent à
un mannequin générique compatible avec le robot affiché. Les distances du rendu
ne constituent pas des mesures biomécaniques d'un joueur réel.

Chaque pied conserve sa pose et l'historique de ses mouvements. Une nouvelle note
ne réinitialise jamais la position du pied inactif. Des déplacements sans note
sont possibles pour libérer une touche, éviter une mine ou reprendre un appui.
Les pauses donnent du temps pour bouger ; elles ne téléportent pas les pieds.

Les trajectoires ont une durée positive, une vitesse et une accélération bornées.
Une frappe répétée comporte un déchargement et une remise en pression. Un pivot
sur un contact conservé est autorisé seulement si sa géométrie reste compatible.
Le centre du bassin et les genoux sont reconstruits de manière déterministe ;
les branches de la cinématique inverse ne sont pas échangées pour sauver un pas.

Le premier prototype utilise un modèle réduit d'appui et de vol, pas une simulation
de tous les muscles ni une mesure d'énergie en joules. Il doit exposer cette limite.
Les configurations acceptées restent soumises aux contraintes géométriques strictes.

## Coût

Pour une trajectoire complète P réalisable :

    J(P) = mouvement(P) + posture(P) + pression(P)

Le déplacement utilise des profils polynomiaux lisses. Pour une translation de
distance d en durée T, sa composante d'accélération varie comme d²/T³. Les rotations
et le soulèvement interviennent également. Une composante exponentielle augmente
le coût lorsque la demande normalisée d'accélération ou de remise en charge augmente.
Les capacités sont bornées avant l'évaluation de l'exponentielle.

La durée disponible est calculée **par pied** à partir de son dernier appui et de
ses obligations de contact. Alterner peut donner presque deux intervalles à chaque
pied ; un hold ou un obstacle peut réduire ce gain. Il n'existe pas de prix DS/FS/XO.

L'effort postural est intégré sur le temps. Il augmente avec l'adduction des
jambes, la rotation et l'écart à une position confortable ; les limites articulaires
sont des interdictions séparées. À départ neutre et tempo égal, Haut-Gauche-Haut-Gauche
doit coûter moins cher en D-G-D-G qu'en G-D-G-D. Le crossover reste autorisé et peut
gagner sur une séquence où il économise suffisamment de mouvements.

Un bracket active deux contacts avec une seule chaussure. Le supplément de force
est un paramètre de souplesse de semelle et de relief du tapis, commun à toutes les
charts. Une approximation de départ est F_deux = F_une + k_semelle × déformation.
Le coût de pression croît avec le carré de la force et avec la rapidité de remise
en charge. Un bracket peut gagner par l'économie de mouvements malgré ce supplément.

## Contraintes strictes

- Les pieds et les jambes ne s'interpénètrent pas, pendant les trajets comme aux notes.
  Un croisement de projections 2D ne suffit pas à rejeter un crossover : les volumes
  peuvent passer devant ou derrière l'autre jambe.
- Le contrôle temporel des collisions utilise des bornes conservatrices entre les
  évaluations. Un mouvement non certifié est rejeté, jamais accepté par pénalité.
- Les portées, les flexions, les orientations et les capacités de mouvement sont bornées.
- Aucun talon ne joue Haut, aucune pointe ne joue Bas ; les orientations dos à l'écran
  sont exclues. Gauche et Droite acceptent talon, pointe ou semelle entière.
- Une chaussure peut toucher deux panneaux adjacents, jamais deux panneaux opposés.
- Un pied qui cède un panneau le libère avant la nouvelle frappe. Une mine impose
  l'absence de contact pendant sa fenêtre ; un lift impose le relâchement.
- Les holds et rolls sont résolus jusqu'à leurs queues, même sans autre note après.
  Les reprises de contact sans note sont exportées. Les fenêtres de maintien et de
  répétition sont des paramètres de jeu, pas des préférences de style.
- Les phases de vol sont limitées ; aucun pied ne peut rester indéfiniment en l'air.

## Recherche et résultat

Une recherche en faisceau conserve plusieurs histoires d'appuis et minimise le coût
cumulé sur la chart entière. C'est une approximation de l'optimum global ; la largeur
du faisceau et la famille de trajectoires limitent la complétude. Les échecs doivent
être décrits comme « aucune trajectoire trouvée dans ce modèle », pas comme une
preuve que la chart est injouable pour un humain.

Les nouveaux mouvements vérifient également leurs chevauchements temporels avec
les mouvements déjà planifiés de l'autre pied. Les états conservent les temps de
contact et les positions des deux pieds. Les égalités sont départagées de façon
déterministe, avec symétrie gauche/droite hors solutions parfaitement symétriques.

L'API retourne les pieds, les techniques, le coût et les trajectoires retenues.
Physics ne décide que du pied sur chaque note et des techniques qui en découlent :
le pad et le robot jouent ces pieds comme sous les autres profils, avec les mêmes
réglages de hauteur, de centrage et d'anticipation. Les trajectoires exportées ne
pilotent pas l'affichage. Changer de profil invalide les demandes précédentes ;
un échec Physics ne doit pas afficher discrètement les pieds d'un autre profil.

Le choix Physics est mémorisé comme les trois choix existants. Le rapport sauvegardé
de la chart conserve sa lecture de référence. Les erreurs API sont explicites et
ne modifient ni la chart ni sa notation.

## Validation

- Exécuter les 329 tests existants de `tests/test_parity.py` sans modifier leurs attentes.
  Ils protègent les profils existants ; Physics est évalué séparément, sans imiter
  les intentions de style que certains tests imposent au profil Tech.
- Vérifier la préférence non croisée, l'alternance lorsque la cadence le justifie,
  l'effet distance/durée, le coût de pression des brackets et la symétrie miroir.
- Vérifier les collisions pendant le mouvement, la conservation des pieds inactifs,
  les capacités, les contacts talon/pointe, les mines, holds, rolls et lifts.
- Vérifier une séquence dont le meilleur début dépend des notes suivantes.
- Vérifier l'API et le sélecteur, la persistance, le retour aux autres profils et
  l'identité des trajectoires évaluées/affichées, y compris à la fin des holds.
- Mesurer les performances sur des charts réelles et le nombre de lignes du décideur.

Les coefficients sont des hypothèses de modèle à documenter, pas des constantes
physiologiques mesurées. Une future comparaison avec des vidéos ou des mesures de
joueurs servira à les calibrer sans introduire d'exceptions de séquences.

## Paramètres et limites de la version implémentée

Le décideur est `autostepper/physics.py`. La largeur du faisceau est de 12 états.
Les dimensions des mannequins v1/v2/v3 proviennent de leurs squelettes (v3 : celui de
v1, semelles de 0,344 × 0,174 m) ; le pied
est entouré d'une capsule conservatrice. Le bassin est calculé au milieu des pieds,
avec une orientation continue bornée et une hauteur limitée par la portée des jambes.
Les genoux suivent la même branche de cinématique inverse que le robot affiché.

Une recherche courte anticipe aussi les deux prochaines frappes pour déplacer un
pied qui cède sa touche directement vers son prochain appui. Le pied peut rester
levé pendant que l'autre fournit l'appui. Les vols simultanés sont limités à 220 ms.
Une obligation d'appui mémorise son propre temps : une trajectoire ajoutée plus tard
ne peut pas effacer rétroactivement un contact requis sous un hold.

Le maintien d'un hold tolère des coupures de 250 ms au plus ; des événements
intermédiaires, espacés de 180 ms au plus, en assurent les reprises. Les rolls
reçoivent des frappes supplémentaires espacées de 200 ms au plus et sont vérifiés
avec une fenêtre maximale de 350 ms. Mines et lifts utilisent une fenêtre réduite
de 35 ms de chaque côté ; le lift exige en plus un contact avant son relâchement.
Ce sont les fenêtres de cet essai, pas une reproduction de tous les réglages de
jugement configurables d'ITGmania.

Le coût de mouvement utilise la distance 3D, l'orientation, la hauteur de vol et
la durée réellement disponible. La demande de pression d'un bracket est fixée à
1,65 fois celle d'une frappe simple ; son carré intervient dans l'effort d'une
frappe, et un supplément est intégré pendant le maintien de cette posture.
La pression est un indicateur normalisé de demande, pas une force issue d'une
résolution dynamique complète de tous les contacts. Les couples musculaires,
la fatigue à long terme et la traction sur une barre ne sont pas simulés.

La famille contient des vols, des reprises et des transferts de pression à géométrie
inchangée : un talon peut relâcher puis frapper pendant que la pointe conserve son
appui, et inversement. Les contacts conservés sont exportés explicitement dans
`keep`, contrôlés dans les fenêtres de maintien et affichés par le pad. Les pivots
complexes qui déplacent le pied autour d'un point ancré restent hors de cette famille.

Les contrôles rapides servent à élaguer. Seuls les finalistes qui passent ensuite
la vérification temporelle conservatrice sont exportés. Elle subdivise les trajets
jusqu'à ce que la marge aux capsules et aux limites articulaires dépasse la borne
de variation entre évaluations ; un intervalle non certifié est rejeté. Le résultat
est mis en cache pour huit couples chart/timing/mannequin, avec copie à la lecture.
Les métadonnées de style et les paramètres Double step n'entrent pas dans cette clé.

`autostepper/web/physics-dance.js` est l'adaptateur d'affichage des polynômes exportés.
Les réglages décoratifs sont masqués pour Physics. Une demande en cours ou en échec
efface les pieds précédents, affiche son état et ne conserve pas une lecture Tech
sous une étiquette Physics. Un échec de recherche donne une réponse API 422 explicite.

## Vérifications de cette livraison

- Décideur : **499 lignes**, commentaires et lignes vides compris ; un test impose
  la limite stricte de 500 lignes.
- Les 329 tests historiques de parité passent sans changement de leurs attentes.
- 37 tests Physics couvrent coûts, croisements, symétrie, anticipation, collisions
  entre notes, contacts, mines, lifts, holds, rolls, cache et correspondance Python/JS.
- Les 32 tests d'ouverture/API passent, dont deux nouveaux contrôles du profil Physics.
  La suite globale a également été exécutée avec succès.
- Contrôle dans Edge : quatre boutons lisibles, choix mémorisé, changement de profil,
  réglages décoratifs masqués et robot v2 suivant le plan ; écart de cheville inférieur
  à 0,001 mm sur le scénario de vérification. Les calculs des deux mannequins sont
  comparés entre Python et JavaScript dans les tests.
- Exquisite, Medium 7 : 329 lignes de notes résolues, appuis et trajets vérifiés.
  Mesure sur la première version : 36,93 s au premier calcul, 0,024 s en cache.
  Ces durées dépendent de la machine et ne constituent pas un engagement de performance.

L'inspiration pour les profils lisses vient du modèle de mouvement à jerk minimal
de [Flash et Hogan (1985)](https://bpb-us-e1.wpmucdn.com/sites.mit.edu/dist/5/1384/files/2025/02/1985-the-coordination-of-arm-movements-an-experimentally-confirmed-mathematical-model.pdf).
Les principes de planification avec contacts sont exposés dans les notes du
[MIT, Planning and Control through Contact](https://underactuated.csail.mit.edu/contact.html).
Ces références ne valident pas les coefficients du présent modèle pour la danse.

## Correction du blocage sur Levitation Minneapolis

La recherche ne traite plus une fin de hold comme l'obligation de quitter une pose
de bracket : le pied peut conserver un contact supplémentaire inoffensif, puis
décharger seulement la partie qui doit frapper ou éviter une mine. Chaque frappe
garde un temps de contact positif ; le contact conservé ne se relâche pas pendant
le transfert de pression. Les contrôles de collision et les bornes de mouvement
restent appliqués aux trajectoires retenues.

Le solveur explore des placements à 2 cm du bord intérieur des touches ainsi que
des placements plus profonds. Leur calcul utilise la longueur et la largeur de la
semelle du mannequin sélectionné ; une semelle doit effectivement couvrir chaque
panneau chargé. Le talon/pointe exporté tient compte de cette géométrie même si
un seul des deux contacts est chargé.

Les secondes sont regroupées à la microseconde pour éviter de transformer un
événement de maintenance d'un hold situé à un milliardième de seconde d'une note
en une frappe supplémentaire. L'anticipation porte sur les prochaines frappes,
sans consommer cet horizon avec les simples échéances de maintien. Le classement
du faisceau utilise en plus une estimation optimiste du coût de la prochaine frappe :
un pied déjà en préparation ne disparaît plus du faisceau parce que son déplacement
futur est déjà facturé. Cette estimation ne remplace pas les contrôles géométriques
des candidats retenus ni leur validation finale.

Le passage réel des lignes 3432 à 3732 de Levitation est un test de régression de
l'API : chaque flèche jouée reçoit bien `l` ou `r`, donc son étiquette G/D dans
l'éditeur, et les techniques sont présentes après l'ancienne erreur à 29,089 s.

Validation sur la chart complète : 860 lignes de notes résolues pour les deux
mannequins. L'API v1 a renvoyé 964 attributions G/D et 196 lignes de techniques.
Les calculs complets ont pris environ 196 s (v2) et 238 s (v1) dans cette session.
Le premier calcul reste donc long sur cette chart ; les résultats sont ensuite
mémorisés. Un clic sur le profil déjà sélectionné, ou l'activation 3D du même
mannequin, ne déclenche pas de demande supplémentaire.

Les 501 tests de la suite passaient à cette étape. Le contrôle dans Edge sur le passage signalé
confirme le dessin des deux glyphes G et D sur le canvas, les labels après la fin
du hold et une seule demande Physics malgré un double clic et l'activation 3D.

## Correction du blocage sur GENESIS

Le passage à 287,696 s a révélé une limite de la famille de mouvements : une
frappe simple n'explorait pas les orientations diagonales et un transfert
talon/pointe conservait un appui seulement si un hold l'imposait. Une frappe
simple peut maintenant utiliser une orientation diagonale compatible avec sa
semelle. Le pied peut aussi conserver un appui facultatif pendant le transfert
de pression, sauf si une mine ou l'autre pied doit occuper ce panneau. Une nouvelle
frappe exige toujours son propre relâchement préalable et un temps de contact
positif. Le choix inclut aussi le déplacement vers une nouvelle orientation,
afin de ne pas figer définitivement une géométrie de bracket.

Ces possibilités s'appliquent à toutes les charts, sans reconnaissance de motif
ni intention d'auteur. Le passage de GENESIS est reproduit dans les tests pour
les deux mannequins. Les contacts restent distincts de la surface géométrique
couverte par la chaussure ; cette surface détermine le talon/pointe exporté.

Pour contenir le coût du calcul, les candidats sont classés avant de vérifier
leurs collisions ; seuls ceux qui passent ce contrôle entrent dans le faisceau.
La certification conservatrice de la trajectoire complète reste obligatoire.
La vérification locale tronque l'historique déjà vérifié en conservant le début
de tout vol encore en cours. Un cache borné réutilise les reconstructions de
squelette strictement identiques, sans arrondir leurs coordonnées.

L'interface affiche un compteur de durée pendant la recherche. En cas d'échec,
le message reste visible sous les profils après la disparition du toast ; un
clic sur Physics permet alors de relancer le calcul. Le contrôle Edge sur le
passage de GENESIS confirme le dessin de G et D, l'avancement du compteur,
la persistance de l'erreur et cette relance. Un double clic ou l'activation du
même mannequin 3D ne déclenche pas de calcul supplémentaire.

La suite complète après cette correction passe : **508 tests**, dont les
329 tests historiques de parité et les 37 tests Physics. Le décideur contient
499 lignes physiques, commentaires et lignes vides compris.

La chart complète GENESIS, Challenge 14, a ensuite été calculée pour les deux
mannequins, jusqu'à sa dernière note et avec certification finale des trajectoires :
3 407 lignes de notes et 3 660 attributions de pieds pour chaque mannequin.
L'API retourne 465 lignes de techniques en v1 et 438 en v2. Le passage précédemment
bloquant reçoit bien un pied droit sur Haut à la ligne 30576.

Ces vérifications complètes ont pris 942 s (v1) et 956 s (v2), avec plusieurs
calculs et tests exécutés en parallèle. Ces mesures reflètent cette charge de
travail, pas le temps garanti d'une lecture isolée. Le premier calcul reste
coûteux ; le compteur mesure le temps écoulé, sans estimer le temps restant.

Levitation Minneapolis a également été recalculée en entier avec ce moteur :
860 lignes et 964 attributions pour chacun des mannequins, avec certification
finale. Les annotations physiques donnent maintenant 185 lignes de techniques
en v1 et 188 en v2 ; elles peuvent évoluer avec la trajectoire optimisée.

## Correction du blocage sur Last Man Standing

Le saut suivi de deux mines à 13,746 s révélait un départ trop précoce des deux
pieds : le solveur utilisait la durée maximale de déplacement même pour lever
simplement un pied, puis rejetait le vol simultané trop long. Les dégagements
explorent maintenant une levée sur 100 ms ou un retour au centre sur 180 ms.
Le centre fournit aussi un appui sans panneau chargé entre une rangée de quatre
mines et une note éloignée. Ces durées restent soumises aux bornes de vitesse,
d'accélération et de vol simultané ; les collisions sont toujours vérifiées.

Les rolls superposés révélaient un second blocage à 58,871 s : chaque événement
imposait de maintenir tous les rolls comme des holds. Leurs frappes décalées
devenaient alors artificiellement impossibles à préparer. Seuls les holds
imposent cet appui intermédiaire ; chaque roll garde ses propres frappes
supplémentaires et la vérification finale de sa fenêtre maximale de 350 ms.

Sept tests supplémentaires couvrent les trois passages pour les mannequins v1/v2
et distinguent le maintien d'un hold des frappes d'un roll. Les 44 tests Physics
passent, avec les contrôles de contacts et l'identité des trajectoires Python/JS.
Le décideur reste à 499 lignes.

La suite complète passe : **527 tests**. La difficulté Challenge 11 complète
résout ses 666 lignes de notes jusqu'à 120,9335 s avec les deux mannequins,
certification finale comprise, sans modifier le simfile d'origine.
Les quatre autres difficultés dance-single passent aussi en entier en v1/v2 :
369 lignes en Hard, 235 en Medium, 153 en Easy et 77 en Beginner. Les dix
calculs incluent la certification finale et l'attribution d'un pied à chaque note.

## Accélération du calcul

La recherche donne exactement le même résultat qu'avant ; seul son coût change.
Sur les 48 charts dance-single de `_example` (24 premières mesures, mannequins v2
et v3), plans, coûts, attributions de pieds et échecs sont identiques au bit près.

- **Intégrales de posture groupées.** Les candidats d'un événement passent par un
  seul appel à la cinématique inverse (`retiming`, `track`), au lieu de deux appels
  par candidat. Les candidats identiques issus du même parent (environ la moitié)
  ne sont évalués qu'une fois : ils ont le même coût.
- **Collisions groupées.** Hors certification, les intervalles d'un chemin sont
  vérifiés en un seul appel. La certification finale fait d'abord `SHALLOW` tours
  de bissection sur tout le chemin (une collision précoce se trouve n'importe où),
  puis termine par groupes de `CHUNK` intervalles dans l'ordre. Le résultat ne
  dépend pas de l'ordre : chaque intervalle garde ses 22 tours et sa limite de
  32 768 sous-intervalles.

Mesures sur un seul processus, comme dans l'application : SPIDER Challenge 12
entière (77 mesures, v3) passe de 192 s à 34 s, et ses 24 premières mesures de 21 s à 7 s ; Up Up Up Challenge 11 en v3, qui échoue à la
certification, de 97 s à 19 s ; Spiral Tones Challenge 11 en v3, qui échoue aussi,
de 130 s à 66 s.

Le décideur compte maintenant **520 lignes** (500 avant ce changement), dans l'ordre
de grandeur du budget.

Dans le serveur, une chanson ouverte sous Physics s'affiche tout de suite : ses
charts sont cherchées ensuite, une à une, dans un thread à part, et la file des
autres chansons n'attend plus. La chart ouverte dans l'éditeur passe en priorité :
la recherche en arrière-plan ne commence aucune autre chart tant que l'éditeur
attend une lecture.
