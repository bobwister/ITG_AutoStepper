// Where the robot's feet are, and so which keys of the pad are lit.
//
// A foot stays down on its key until it leaves for its next arrow, or lifts to let a mine pass.
// When the other foot takes one of its keys (a footswitch), it lifts off the pad: out of a bracket,
// its other key goes off too. In a silence, the player goes back to rest: both feet lift.

// A silence is more than one beat with no arrow, counted from the last arrow or the end of the last
// hold: one arrow per beat isn't one. The feet lift as soon as that beat is over. In rows, to follow the tempo.
const SILENCE_ROWS = 48;
// Seconds off a key before landing on it again (a jack, a footswitch): such a note wouldn't show otherwise.
const RELANDING = 0.06;
// Seconds a foot is in the air between leaving a key and landing on its next one (at most half the time it was down).
const LIFT = 0.08;
// Seconds off a key before a mine reaches it.
const MINE_CLEARANCE = 0.1;
// A note the analysis has no foot for (not analysed yet, just added) moves a foot of its own.
const UNKNOWN_FOOT = "?";

/**
 * When each key is down: for each column, its [start, end] in seconds, in order.
 * `feet` gives, per row, one character per column (l, r or -). `secondOf` converts a row.
 */
export function padSpans(sortedRows, rows, holds, feet, secondOf) {
  const spans = [[], [], [], []];
  const downSince = [null, null, null, null];
  const holdEnd = [-Infinity, -Infinity, -Infinity, -Infinity];
  const standing = { l: new Set(), r: new Set(), [UNKNOWN_FOOT]: new Set() };
  const tails = new Map(holds.map((hold) => [`${hold.head}:${hold.col}`, hold.tail]));
  const noteRows = sortedRows.filter((row) => /[124]/.test(rows.get(row)));
  let notesPlayed = 0;
  let busyUntilRow = -Infinity;
  let restAt = Infinity;

  // A hold keeps its key down to its end, whatever the foot does meanwhile.
  const release = (col, second) => {
    spans[col].push([downSince[col], Math.max(second, holdEnd[col])]);
    downSince[col] = null;
  };
  const goBackToRest = () => {
    for (const keys of Object.values(standing)) {
      for (const col of keys) release(col, restAt);
      keys.clear();
    }
    restAt = Infinity;
  };

  for (const row of sortedRows) {
    const line = rows.get(row);
    const second = secondOf(row);

    for (let col = 0; col < 4; col++) {
      if (line[col] !== "M" || downSince[col] === null || holdEnd[col] >= second) continue;
      // Halfway if the foot has only just landed: it does land, and is still gone in time.
      release(col, Math.min(restAt, Math.max(second - MINE_CLEARANCE, (downSince[col] + second) / 2)));
      for (const keys of Object.values(standing)) keys.delete(col);
    }
    if (second >= restAt) goBackToRest();

    const landing = { l: [], r: [], [UNKNOWN_FOOT]: [] };
    for (let col = 0; col < 4; col++) {
      if (!"124".includes(line[col])) continue;
      const foot = feet?.[row]?.[col];
      landing[foot in standing ? foot : UNKNOWN_FOOT].push(col);
    }
    for (const [foot, cols] of Object.entries(landing)) {
      if (!cols.length) continue;
      for (const col of standing[foot]) {
        if (cols.includes(col)) continue;
        // The foot lifts a little before landing on its next arrow, to travel there.
        release(col, second - Math.min(LIFT, (second - downSince[col]) / 2));
        standing[foot].delete(col);
      }
      for (const col of cols) {
        for (const [other, keys] of Object.entries(standing)) {
          if (other === foot || !keys.has(col)) continue;
          keys.delete(col);
          // The other foot gives up its key, so it has lifted: off its other key too, as off this one.
          // Not for a note the analysis has no foot for yet, which may be that very foot.
          if (foot === UNKNOWN_FOOT || other === UNKNOWN_FOOT) continue;
          for (const left of keys) release(left, second - Math.min(RELANDING, (second - downSince[left]) / 2));
          keys.clear();
        }
        if (downSince[col] !== null) release(col, second - Math.min(RELANDING, (second - downSince[col]) / 2));
        standing[foot].add(col);
        downSince[col] = second;
        const tail = tails.get(`${row}:${col}`);
        if (tail !== undefined) {
          holdEnd[col] = secondOf(tail);
          busyUntilRow = Math.max(busyUntilRow, tail);
        }
      }
    }

    if (noteRows[notesPlayed] === row) {
      notesPlayed++;
      busyUntilRow = Math.max(busyUntilRow, row);
      const next = noteRows[notesPlayed];
      // After the very last note too: the end of the chart is a silence like any other.
      const silence = next === undefined || next - busyUntilRow > SILENCE_ROWS;
      restAt = silence ? secondOf(busyUntilRow + SILENCE_ROWS) : Infinity;
    }
  }
  goBackToRest();
  return spans;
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
