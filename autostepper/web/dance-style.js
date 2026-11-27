// The style AUTO gives the 3D robot for a chart (dancer.js's style, in percent): the editor's (app.js) and the
// live robot's (robot_live), one and the same.
//
// In percent, the higher the more a seasoned player's way: how low it keeps its feet, from knees up to grazing the
// pad, and how far in it plays the keys, from the middle of the foot on the middle of the key to the edge of the foot
// on it by a centimetre.

// Techniques a player meets nearer the centre of the pad: they count toward how technical a chart is.
const CENTRED_TECH = ["crossovers", "footswitches", "sideswitches", "brackets", "bracket_taps"];
// AUTO plays a chart as hard as this (the model's rating) and as technical as this (CENTRED_TECH per step) as low and
// as far in as can be. In between, in proportion from level 3 and no technique: Temporal Veil (ITL Online 2026
// Unlocks, Expert 13: rated 12.99, 17.7 techniques per 100 steps) gets 75 % and 75 %.
const HARDEST = 16.3;
const MOST_TECHNICAL = 0.236;

/**
 * The style AUTO gives this chart (its data in the song): the harder (the model's rating, else its level) and
 * the more technical (CENTRED_TECH per step), the lower the feet and the further in. Null until the chart is read.
 */
export function autoDanceStyle(data) {
  const report = data?.report;
  if (!report?.stats || !report.tech) return null;
  const level = Number.isFinite(report.rated) ? report.rated : data.meter;
  const tech = CENTRED_TECH.reduce((sum, key) => sum + (report.tech[key] || 0), 0) / Math.max(1, report.stats.steps);
  const hard = Math.min(1, Math.max(0, (level - 3) / (HARDEST - 3)));
  const technical = Math.min(1, tech / MOST_TECHNICAL);
  return {
    low: Math.round(100 * (0.8 * hard + 0.2 * technical)),
    centre: Math.round(100 * (0.6 * hard + 0.4 * technical)),
    level,
    techPer100: Math.round(100 * tech),
  };
}
