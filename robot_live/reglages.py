# Réglages du robot danseur en direct : ceux du panneau « Style du robot 3D » de l'éditeur d'AutoStepper.
#
# Il suffit d'enregistrer ce fichier : le robot prend les nouveaux réglages aussitôt, même en pleine chanson, sans
# relancer robot_live. Une valeur mal écrite est signalée dans la fenêtre du robot, qui garde les réglages d'avant.
# Les trois premiers réglages sont des nombres, ou "AUTO" (pour l'anticipation, "DÉFAUT") comme le bouton du même
# nom dans l'éditeur. Le dernier, la vue, est un mot.

# Optimisation hauteur pieds, de 0 à 100 % : plus elle est élevée, plus les pieds restent bas.
#   0 : genoux levés, 20 cm       100 : les pieds frôlent le pad
#   "AUTO" : selon la chart, plus elle est dure et technique, plus les pieds restent bas.
OPTIMISATION_HAUTEUR_PIEDS = 40

# Jeu au centre, de 0 à 100 %.
#   0 : pied au milieu de la flèche       100 : pied sur le panneau du centre, son bord à 1 cm sur la flèche
#   "AUTO" : selon la chart, plus elle est dure et technique, plus le robot joue au centre.
JEU_AU_CENTRE = 70

# Anticipation, de 50 à 400 millisecondes : combien de temps avant la note le pied part de Gauche vers Bas.
# Plus elle est grande, plus il part tôt ; les autres trajets suivent en proportion.
#   "DÉFAUT" : 191 ms
ANTICIPATION = 400

# Vue : d'où l'on voit le robot, quand le jeu ne la choisit pas (le simulateur). L'option Robot danseur du thème,
# Tech-Back ou Tech-Face, l'emporte sur ce réglage.
#   "BACK"  : de dos, sur le pad peint, comme dans l'éditeur (par défaut)
#   "FRONT" : de face, sur le même pad peint et dans la même pièce que de dos : le robot regarde la caméra, il joue
#             la flèche Droite à gauche de l'image (à sa droite à lui) et la flèche Haut au premier plan
VUE = "BACK"
