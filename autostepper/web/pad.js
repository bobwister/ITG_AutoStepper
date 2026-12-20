// Where the robot's feet are, and so which keys of the pad are lit.
//
// A foot stays down on its key until it leaves for its next arrow, or lifts to let a mine pass.
// When the other foot takes one of its keys (a footswitch), it lifts off the pad: out of a bracket,
// its other key goes off too. In a silence, the player goes back to rest: both feet lift.

// A silence is a break a player rests in: more than two beats with no arrow, counted from the last arrow or
// the end of the last hold, and long enough to stand at rest a while once the feet have lifted, one beat
// after. Shorter, the feet stay on their keys: weight on both, ready to jump or step from there. In rows, to
// follow the tempo, but the rest itself in seconds: at speed, two beats are no time to go anywhere.
const SILENCE_ROWS = 96;
const LINGER_ROWS = 48;
const REST_LEAST = 0.75;
// Seconds off a key before landing on it again (a jack): such a note wouldn't show otherwise.
const RELANDING = 0.06;
// A foot giving up its key to the other one (FS, SS, KS) lifts off it as the other one sets off for it, and at
// least this many seconds before it lands (at most half the time it was down): the other one comes onto a free
// key, not onto the foot still pressing it.
const SWITCH_LEAD = 0.15;
// Seconds a foot is in the air between leaving its keys and landing on its next ones (at most half the time it
// was down): `least`, and `perPanel` more for each panel pitch of the way. A player sets off earlier for a key
// across the pad than for the next one: Left to Down takes about 0.19 s, Up to Down 0.22 s. Those are at the
// default anticipation: see padMotion.
const FLIGHT = { least: 0.12, perPanel: 0.05 };
// Where each key is, in panel pitches: left, down, up, right.
const KEY_AT = [[-1, 0], [0, 1], [0, -1], [1, 0]];
// How early a foot sets off from Left for Down, in seconds, unless told otherwise (padMotion's `anticipation`):
// every flight of FLIGHT is in proportion.
export const ANTICIPATION = FLIGHT.least + FLIGHT.perPanel * Math.SQRT2;
// Seconds off a key before a mine reaches it.
const MINE_CLEARANCE = 0.1;
// A foot leaving its hold for its next arrow as the hold ends lets go of it this close to its end.
const HOLD_LET_GO = 0.03;
// A foot can be off a hold it comes back to this long at most, in seconds: the game drops a hold after 0.32.
const HOLD_OFF_MOST = 0.3;
// A note the analysis has no foot for (not analysed yet, just added) moves a foot of its own.
const UNKNOWN_FOOT = "?";

/**
 * When each key is down, and where each foot stands: `{ spans, steps }`.
 *
 * `spans`: for each column, its [start, end] in seconds, in order.
 * `steps`: for each foot (`l`, `r`), each time it stands on the pad, in order: `{ cols, down, up }`.
 * A foot tapping an arrow next to the one it holds stands on both, as on a bracket: it lifts off its hold to land
 * on the two, and the key of the hold is off meanwhile. Sent further by the
 * analysis, it lets go of the hold, whose key stays lit to its end all the same. Between two steps, the
 * foot is in the air, unless one ends as the next starts: then it turns from one to the other without
 * lifting (on a hold, off a bracket's key for a mine). A note the analysis has no foot for moves no foot.
 *
 * `feet` gives, per row, one character per column (l, r or -). `secondOf` converts a row.
 * `stepsBack` lists the hold switches, `[row, col, foot]`: on that row, which has no note, the foot steps back onto
 * the held key `col`, which the other foot let go of for a note. The key is off in between, no foot on it. It also
 * lists the taps of the rolls: one by the foot already on the roll lifts it and lands it there again.
 * `holdsLetGo` lists the notes that the foot on a hold plays by letting go of it, `[row, col]`, where it could have kept
 * it beside its note: in a hold switch, the note before the other foot steps back onto the hold, or before the hold
 * ends. It plays that note alone, and keeps its hold until the note before has landed, the other foot's: the hold is
 * never left with both feet in the air. The key goes off as it lifts, though the game counts the hold held meanwhile:
 * the pad shows where the feet are.
 * `anticipation`: how early, in seconds, a foot sets off from Left for Down (ANTICIPATION by default), every other
 * way in proportion. Never before half the time it was down all the same.
 */
export function padMotion(sortedRows, rows, holds, feet, secondOf, stepsBack = [], holdsLetGo = [],
  anticipation = ANTICIPATION) {
  const spans = [[], [], [], []];
  const downSince = [null, null, null, null];
  const holdEnd = [-Infinity, -Infinity, -Infinity, -Infinity];
  const holder = [null, null, null, null];
  const standing = { l: new Set(), r: new Set(), [UNKNOWN_FOOT]: new Set() };
  const steps = { l: [], r: [] };
  const placed = { l: null, r: null };
  const tails = new Map(holds.map((hold) => [`${hold.head}:${hold.col}`, hold.tail]));
  const noteRows = sortedRows.filter((row) => /[124]/.test(rows.get(row)));
  let notesPlayed = 0;
  let busyUntilRow = -Infinity;
  let restAt = Infinity;

  // A hold keeps its key down to its end, whatever the foot does meanwhile, unless it lets go of it in a hold switch.
  const release = (col, second) => {
    spans[col].push([downSince[col], Math.max(second, holdEnd[col])]);
    downSince[col] = null;
  };
  // The second a key that has been down since `downSince` is let go of, to be taken again at `second`.
  const offBefore = (col, second, gap) => second - Math.min(gap, (second - downSince[col]) / 2);
  // How long a foot flies from the middle of keys `from` to that of keys `to`.
  const middle = (cols) => [0, 1].map((axis) => cols.reduce((sum, col) => sum + KEY_AT[col][axis], 0) / cols.length);
  const flightTime = (from, to) => {
    const [[fx, fz], [tx, tz]] = [middle(from), middle(to)];
    return (FLIGHT.least + FLIGHT.perPanel * Math.hypot(tx - fx, tz - fz)) * anticipation / ANTICIPATION;
  };
  // Where a foot stands: its keys, and those it still holds after tapping elsewhere. One foot covers one
  // key, or two across a corner: Left or Right with Up or Down. A hold out of its reach is let go of for good.
  const footing = (foot, second) => {
    const cols = new Set(standing[foot]);
    for (let col = 0; col < 4; col++) {
      if (holder[col] !== foot || holdEnd[col] <= second || cols.has(col)) continue;
      const sides = [...cols, col].filter((key) => key === 0 || key === 3).length;
      if (cols.size === 0 || (cols.size === 1 && sides === 1)) cols.add(col);
      else holder[col] = null;
    }
    return [...cols].sort();
  };
  // The foot leaves where it stood at `up`, and stands on `cols` from `down` on.
  const move = (foot, up, cols = [], down = up) => {
    if (!(foot in placed)) return;
    // Still on the same keys (a hold that keeps it there): no new step.
    if (down === up && placed[foot] && cols.join() === placed[foot].cols.join()) return;
    if (placed[foot] && up > placed[foot].down) steps[foot].push({ ...placed[foot], up });
    placed[foot] = cols.length ? { cols, down } : null;
  };
  // From where the foot stood to `place`, landing at `second`: off each key at its time in `leaving`. Not for a foot
  // keeping a hold there: see `relandOnHold`.
  const settle = (foot, leaving, place, second) => {
    let on = placed[foot]?.cols || [];
    // Back on a key it left (the arrow next to its hold tapped again, or the Left of a bracket [L D] in the next
    // bracket [L U]): the foot lifts off all its keys and lands, rather than turn onto the one it strikes again.
    if ([...leaving.keys()].some((col) => place.includes(col))) {
      return move(foot, Math.min(...leaving.values()), place, second);
    }
    for (const [col, at] of [...leaving].sort((a, b) => a[1] - b[1])) {
      on = on.filter((key) => key !== col);
      if (!on.length) return move(foot, at, place, second);
      move(foot, at, on, at);
    }
    move(foot, second, place, second);
  };
  // A foot strikes a key beside the hold it keeps (`kept`, its keys there): it can't turn onto the two, it has to lift to
  // stand on both, as a player does. Every key it was on goes off as it lifts, that of the hold too, until it lands: the
  // pad shows where the feet are. At measure 25 of Samba Do Brasil (Wister MEGAPACK 2, Challenge 10), beat 3.75: Up held
  // by the left foot, which taps Left. It lifts as early as its way asks, in place an instant before.
  const relandOnHold = (foot, kept, leaving, place, second) => {
    const { cols: from, down } = placed[foot];
    const flight = Math.min(from.join() === place.join() ? RELANDING : flightTime(from, place), HOLD_OFF_MOST);
    // Not before the end, or nearly, of another hold it was on.
    const ended = from.filter((col) => holdEnd[col] > down && holdEnd[col] <= second).map((col) => holdEnd[col] - HOLD_LET_GO);
    const lift = Math.max(second - flight, (down + second) / 2, ...ended);
    for (const col of leaving.keys()) {
      const span = spans[col][spans[col].length - 1];
      if (span && span[0] < lift && holdEnd[col] <= second) span[1] = Math.max(lift, holdEnd[col]);
    }
    // The hold's own key has been given its span up to the hold's end (`release`): off from the lift to the landing.
    for (const col of kept) {
      const span = spans[col][spans[col].length - 1];
      if (span && span[0] < lift && span[1] > lift) span[1] = lift;
      spans[col].push([second, holdEnd[col]]);
    }
    move(foot, lift, place, second);
  };
  // A foot that only held a key is off it once the hold is over, as the key goes off. Before the notes of
  // a row (`before`), only for holds over before it: the foot may leave from there for one of those notes.
  const endHolds = (second, before = false, feet = Object.keys(placed)) => {
    for (const foot of feet) {
      for (;;) {
        const ended = (placed[foot]?.cols || []).filter((col) => !standing[foot].has(col)
          && (before ? holdEnd[col] < second : holdEnd[col] <= second));
        if (!ended.length) break;
        const at = Math.min(...ended.map((col) => holdEnd[col]));
        move(foot, at, footing(foot, at), at);
      }
    }
  };
  const goBackToRest = () => {
    endHolds(restAt);
    for (const keys of Object.values(standing)) {
      for (const col of keys) release(col, restAt);
      keys.clear();
    }
    for (const foot of Object.keys(placed)) move(foot, restAt);
    restAt = Infinity;
  };

  const backAt = new Map();
  for (const [row, col, foot] of stepsBack || []) {
    if (!backAt.has(row)) backAt.set(row, []);
    backAt.get(row).push([col, foot]);
  }
  const allRows = backAt.size ? [...new Set([...sortedRows, ...backAt.keys()])].sort((a, b) => a - b) : sortedRows;
  const letGoAt = new Map();
  for (const [row, col] of holdsLetGo || []) {
    if (!letGoAt.has(row)) letGoAt.set(row, []);
    letGoAt.get(row).push(col);
  }

  for (const row of allRows) {
    const line = rows.get(row) ?? "0000";
    const second = secondOf(row);
    endHolds(second, true);

    for (let col = 0; col < 4; col++) {
      if (line[col] !== "M" || downSince[col] === null || holdEnd[col] >= second) continue;
      // Halfway if the foot has only just landed: it does land, and is still gone in time.
      const off = Math.min(restAt, Math.max(second - MINE_CLEARANCE, (downSince[col] + second) / 2));
      release(col, off);
      for (const [foot, keys] of Object.entries(standing)) {
        // Out of a bracket, the foot stays on its other key.
        if (keys.delete(col)) move(foot, off, footing(foot, off), off);
      }
    }
    if (second >= restAt) goBackToRest();

    const landing = { l: [], r: [], [UNKNOWN_FOOT]: [] };
    for (let col = 0; col < 4; col++) {
      if (!"124".includes(line[col])) continue;
      const foot = feet?.[row]?.[col];
      landing[foot in standing ? foot : UNKNOWN_FOOT].push(col);
    }
    const backOn = new Set();
    // Taps of a roll by the foot already on it: it lifts and lands on it again, as on a jack. The key goes off
    // meanwhile (the pad shows where the feet are), and the roll goes on under that foot.
    const retapping = new Set();
    for (const [col, foot] of backAt.get(row) || []) {
      if (!(foot in placed) || holdEnd[col] <= second) continue;
      if (holder[col] === foot && (standing[foot].has(col) || placed[foot]?.cols.includes(col))) {
        landing[foot].push(col);
        retapping.add(col);
        continue;
      }
      if (standing[foot].has(col)) continue;
      landing[foot].push(col);
      backOn.add(col);
    }
    // Holds whose foot lets go of them for its note on this row (holdsLetGo), the hold going on without it: not
    // before the note before has landed.
    const lettingGo = new Set();
    for (const col of letGoAt.get(row) || []) {
      if (holdEnd[col] <= second || !landing[holder[col]]?.length || holder[col] === UNKNOWN_FOOT) continue;
      holder[col] = null;
      lettingGo.add(col);
    }
    const noteBefore = notesPlayed ? secondOf(noteRows[notesPlayed - 1]) : -Infinity;
    for (const [foot, cols] of Object.entries(landing)) {
      if (!cols.length) continue;
      // When the foot is off each key it stood on: it lifts a little before landing on its next arrow,
      // to travel there. Not before the end of its hold, or nearly: the key stays lit up to there.
      const leaving = new Map();
      const offs = new Map();
      // Back on keys it already stands on (the Left of its bracket [L D], tapped again): the whole foot lifts as off a
      // jack, all its keys at once, rather than turn onto that key a flight earlier.
      // Not after a note of the other foot alone, though: the feet take turns, and this one lifts as early as for any step
      // (the anticipation), not a jack's instant before. APT (Egg Scramble, Challenge 10), measure 38: the bracket [L U]
      // at 2.5, Down by the right foot at 3, [L U] again at 3.5. Unless it holds a hold there, which it keeps: Right held
      // by the right foot, Up tapped beside it after a Left (Godspeed (SX), Challenge, measure 4).
      const inPlace = cols.every((col) => standing[foot].has(col));
      const before = notesPlayed ? feet?.[noteRows[notesPlayed - 1]] : null;
      const holding = holder.some((who, col) => who === foot && holdEnd[col] >= second);
      const alternating = foot !== UNKNOWN_FOOT && !holding && !!before && !before.includes(foot) && /[lr]/.test(before);
      const flight = !standing[foot].size ? 0 : inPlace && !alternating ? RELANDING
        : flightTime(placed[foot]?.cols ?? [...standing[foot]], cols);
      // Striking one of its keys again, the whole foot lifts (see `settle`): not before the end of a hold it is on, or
      // nearly, though it lifts as early as for any step. SPIDER (SX), Challenge 12, at 9.2 s: [U R], Right held to the
      // Left at 9.23 s, then Right again.
      const strikesAgain = cols.some((col) => standing[foot].has(col));
      const heldUntil = Math.max(-Infinity, ...holder.flatMap((who, col) => (who === foot && holdEnd[col] <= second
        && standing[foot].has(col) ? [holdEnd[col] - HOLD_LET_GO] : [])));
      for (const col of standing[foot]) {
        if (cols.includes(col)) continue;
        // Not before it last changed footing (off a bracket's key for a mine, off a hold at its end): it leaves from there.
        let off = Math.max(offBefore(col, second, flight), placed[foot]?.down ?? -Infinity, strikesAgain ? heldUntil : -Infinity);
        if (lettingGo.has(col)) off = Math.max(off, noteBefore);
        offs.set(col, off);
        if (holder[col] === foot && holdEnd[col] > off && holdEnd[col] <= second) off = Math.max(off, holdEnd[col] - HOLD_LET_GO);
        release(col, off);
        // Still holding it: unless out of reach of its next keys (see `footing`), it stays on it.
        if (!(holder[col] === foot && holdEnd[col] > second)) leaving.set(col, off);
        standing[foot].delete(col);
      }
      // When this foot sets off for its keys: SWITCH_LEAD before landing, when it comes from the air.
      const setOff = Math.min(second - SWITCH_LEAD, ...(leaving.size ? leaving : offs).values());
      for (const col of cols) {
        let given = null;
        for (const [other, keys] of Object.entries(standing)) {
          // A roll the other foot is on, which this one takes with no note (a footswitch on the roll): that foot gives
          // it up as on any footswitch, even when it only stood on it as its hold (footing). At measure 33 of MIND
          // (Maxx Simz #3, Challenge 12), the right foot taking Down at 3.25 from the left one, which lifts off it.
          const takenRoll = backOn.has(col) && holder[col] === other;
          if (other === foot || !(keys.has(col) || takenRoll)) continue;
          if (takenRoll) holder[col] = foot;
          keys.delete(col);
          // Not for a note the analysis has no foot for yet, which may be that very foot: only that key changes.
          if (foot === UNKNOWN_FOOT || other === UNKNOWN_FOOT) {
            const off = offBefore(col, second, RELANDING);
            move(other, off, footing(other, off), off);
            continue;
          }
          // The other foot gives up its key, so it has lifted, as this one sets off (see SWITCH_LEAD): off its other
          // key too, as off this one. Not before it last changed footing. Still on a hold (footing): to its end, if
          // that is before this note (a kick switch: on this key, the other one lands as it can).
          const since = placed[other]?.down ?? -Infinity;
          const otherLifted = Math.max(Math.min(...[col, ...keys].map((key) => offBefore(key, second, second - setOff))), since);
          for (const left of keys) release(left, otherLifted);
          keys.clear();
          given = otherLifted;
          move(other, otherLifted, footing(other, otherLifted), otherLifted);
          endHolds(second, false, [other]);
        }
        if (backOn.has(col)) {
          // Back onto a held key: it stays lit with its hold, which goes on under this foot. Taken from the other foot,
          // it goes off as that foot lifts, until this one lands: the pad shows where the feet are.
          if (given !== null && downSince[col] !== null) {
            spans[col].push([downSince[col], given]);
            downSince[col] = null;
          }
          standing[foot].add(col);
          if (downSince[col] === null) downSince[col] = second;
          holder[col] = foot;
          continue;
        }
        if (downSince[col] !== null) {
          // Its own key, struck again on the way to other keys (Left held, then the bracket [L D]): it sets off as for
          // any step there, not a jack's instant before, and not before it last changed footing, nor before the end of its
          // hold there, or nearly. APT (Egg Scramble, Challenge 10), measure 38, beat 2.5.
          let off = given;
          if (off === null && standing[foot].has(col)) {
            off = Math.max(offBefore(col, second, flight), placed[foot]?.down ?? -Infinity, heldUntil);
          } else if (off === null) {
            off = offBefore(col, second, RELANDING);
          }
          // Struck again with keys it leaves for others: off it as the whole foot lifts (see `settle`), not just before.
          if (given === null && standing[foot].has(col) && leaving.size) off = Math.min(off, ...leaving.values());
          if (standing[foot].has(col) || retapping.has(col)) leaving.set(col, off);
          if (retapping.has(col)) {
            // Off its own roll for an instant, not to the roll's end as `release` would keep it.
            spans[col].push([downSince[col], off]);
            downSince[col] = null;
          } else {
            release(col, off);
          }
        }
        standing[foot].add(col);
        downSince[col] = second;
        const tail = tails.get(`${row}:${col}`);
        if (tail !== undefined) {
          holdEnd[col] = secondOf(tail);
          holder[col] = foot;
          busyUntilRow = Math.max(busyUntilRow, tail);
        }
      }
      const place = footing(foot, second);
      const lifted = Math.min(...(leaving.size ? leaving : offs).values(), second);
      for (const col of placed[foot]?.cols || []) {
        if (leaving.has(col) || place.includes(col)) continue;
        // A key it only held: off at the end of the hold, or as it leaves if it can't keep it.
        leaving.set(col, holdEnd[col] <= second ? Math.min(second, Math.max(lifted, holdEnd[col] - HOLD_LET_GO))
          : offs.get(col) ?? (lettingGo.has(col) ? Math.max(lifted, noteBefore) : lifted));
      }
      // A hold it lets go of for this note (holdsLetGo): its key goes off as the foot lifts, until the other foot
      // steps back onto it, if it does. The game counts the hold held meanwhile, but the pad shows where the feet are.
      for (const [col, at] of leaving) {
        if (!lettingGo.has(col) || place.includes(col) || downSince[col] !== null) continue;
        const span = spans[col][spans[col].length - 1];
        if (span && span[1] > at) span[1] = Math.max(span[0], at);
      }
      const kept = place.filter((col) => !cols.includes(col) && placed[foot]?.cols.includes(col));
      if (kept.length) relandOnHold(foot, kept, leaving, place, second);
      else settle(foot, leaving, place, second);
    }

    endHolds(second);

    if (noteRows[notesPlayed] === row) {
      notesPlayed++;
      busyUntilRow = Math.max(busyUntilRow, row);
      const next = noteRows[notesPlayed];
      // After the very last note too: the end of the chart is a silence like any other.
      const lifted = secondOf(busyUntilRow + LINGER_ROWS);
      const silence = next === undefined || (next - busyUntilRow > SILENCE_ROWS && secondOf(next) - lifted >= REST_LEAST);
      restAt = silence ? lifted : Infinity;
    }
  }
  goBackToRest();
  return { spans, steps };
}

/** When each key is down: for each column, its [start, end] in seconds, in order (see `padMotion`). */
export function padSpans(sortedRows, rows, holds, feet, secondOf) {
  return padMotion(sortedRows, rows, holds, feet, secondOf).spans;
}

/** Whether a key is down at this second, from its spans. */
export function isDown(spans, second) {
  let low = 0;
  let high = spans.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (spans[middle][0] <= second) low = middle + 1;
    else high = middle;
  }
  return low > 0 && second < spans[low - 1][1];
}
