// The techniques the analysis labels: their color, their name and what they mean, shown when hovering a label.

/** In the order of the counters: the key of the analysis's totals, and the label. */
export const TECH_LABELS = [
  ["crossovers", "XO"], ["footswitches", "FS"], ["sideswitches", "SS"], ["jacks", "JA"], ["brackets", "BR"],
  ["bracket_taps", "BT"], ["doublesteps", "DS"], ["kickswitches", "KS"], ["holdswitches", "HS"],
];

export const TECH_COLORS = {
  XO: "#ff5fd2", FS: "#ffd60a", SS: "#ff8c1a", JA: "#ff5a6e", BR: "#3ddc84", BT: "#2ec4b6", DS: "#7fb3ff",
  KS: "#c08cff", HS: "#9be15d",
};

const TECH_NAMES = {
  XO: "Crossover", FS: "Footswitch", SS: "Sideswitch", JA: "Jack", BR: "Bracket", BT: "Bracket tap",
  DS: "Double step", KS: "Kick switch", HS: "Hold switch (wadat)",
};

const TECH_DEFINITIONS = {
  XO: "Un pied passe de l'autre côté de l'autre pied pour atteindre sa flèche : le pied droit à gauche du pied gauche, ou l'inverse. Complet quand il vient de l'autre bout du pad (Droite, Bas, Gauche commencé du pied droit), demi sinon.",
  FS: "La même flèche Haut ou Bas change de pied d'une note à la suivante, à la croche ou plus vite, pour garder l'alternance des pieds.",
  SS: "Un footswitch sur Gauche ou Droite : le pied de l'autre côté vient prendre la flèche, en croisant devant ou derrière.",
  JA: "Le même pied frappe la même flèche plusieurs fois de suite, à moins de 0,18 s d'écart.",
  BR: "Un seul pied frappe deux flèches voisines à la fois, du talon et de la pointe : Gauche ou Droite avec Haut ou Bas.",
  BT: "Une partie du pied tient un hold pendant que l'autre frappe une flèche voisine : la pointe tape en gardant le talon sur le hold, ou l'inverse. Pas sur la ligne où le hold finit : il est terminé, et la note est un pas comme un autre.",
  DS: "Le même pied joue deux notes de suite sur deux flèches différentes, sans alterner, à moins de 0,30 s d'écart.",
  KS: "Un pied vient frapper la flèche où se tient l'autre pied, et lui prend sa place : celle que l'autre tenait juste avant (fin de hold), ou en double step, comme quand une mine fait lever le pied. Pas si l'autre pied a joué une note en finissant son hold : il a déjà quitté la flèche.",
  HS: "Sous un long hold, le pied qui le tient le lâche un instant pour jouer une note, puis l'autre pied revient sur le hold à sa place, une double croche plus tard : les pieds continuent d'alterner. Le pas de retour, sans note, est marqué sur le hold.",
};

/** The text shown when hovering a technique's label: its name, then what it means. */
export function techTitle(tag) {
  return TECH_NAMES[tag] ? `${tag} · ${TECH_NAMES[tag]}\n${TECH_DEFINITIONS[tag]}` : tag;
}
