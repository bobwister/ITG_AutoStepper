// How the 3D robot dances: from where each foot stands (padMotion's steps) to its pose at any second.
//
// Everything here is a function of the song's second alone: playing, paused or scrolling, a moment
// always looks the same, and a foot is on its key exactly while the key is lit. Between two keys it
// flies. Off the pad for long (a mine, a footswitch, a silence), it goes to rest on the centre panel,
// which lights nothing. The body turns with the line of the feet (a crossover turns it), and its weight
// goes to the foot on the ground.
//
// Robot metres, seen from behind: x to the right, z toward the camera, y up. Down is the nearest key.
// An angle about y turns toward the left as it grows (counterclockwise from above): 0 faces the screen.

// Panel pitch, centre to centre. The painted pad is about 1.8 times larger than life next to the robot,
// as in the drawing it replaces: a pad to life scale would leave its head out of the picture.
export const PANEL = 0.5;
// A foot lands on the inner part of a key, as players do: this far from the centre, in panel pitches.
const REACH = 0.74;
const PANEL_CENTRES = [[-1, 0], [0, 1], [0, -1], [1, 0]]; // left, down, up, right
// Both feet on the centre panel, which lights nothing, the toes a little out.
const REST = { l: [-0.13, 0.03], r: [0.13, 0.03] };
const SPLAY = 0.15;
// Off the pad longer than this, a foot rests on the centre panel meanwhile, and takes this long to go there or back.
const PARK_AFTER = 0.6;
const PARK_TRAVEL = 0.22;
// Shortest flight, taken from the time on the previous spot if need be, but never more than half of it:
// a foot changing keys in place still moves, and still lands on its key.
const MIN_FLIGHT = 0.03;
// Two feet taking turns on one key within this many seconds (a footswitch, a sideswitch) share it, each
// this far toward its own side: they would stand on each other otherwise.
const SHARE_WINDOW = 0.3;
const SHARE = 0.07;
// The body turns with the line of the feet, by this much of its angle, and at most this far (radians).
const TURN = 0.5;
const MAX_TURN = 0.95;
// A foot on one key points where the body faces, by this much: the rest is the toes turned out.
const FOOT_TURN = 0.6;
// Seconds around a moment over which the body's turn and weight are averaged, and their weights. Centred
// on it: the weight starts to move before a landing and is halfway there on the note, not after it.
const WINDOW = [[-0.1, 1], [-0.06, 2], [-0.02, 3], [0.02, 3], [0.06, 2], [0.1, 1]];
// Share of the body's weight on a foot in the air: the hips lean toward the foot on the ground.
const AIR_WEIGHT = 0.2;
// How long a foot about to land, or just gone, still holds the hips down, in seconds.
const LOAD_RAMP = 0.07;
// The hips sink this much as a foot lands, from a little before to a little after: deepest on the note.
const LANDING_DIP = 0.015;
const DIP_BEFORE = 0.04;
const DIP_AFTER = 0.12;
// Share of its flight a foot takes to be over its key: it then comes down on it, the press on the note.
const OVER_KEY = 0.85;
// How high a foot rises, in metres: more for a longer way, less for a quick one.
const LIFT = { least: 0.1, perMetre: 0.12, most: 0.19, quick: 0.1, quickest: 0.6 };

const side = (foot) => (foot === "l" ? -1 : 1);
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
const smoothstep = (edge0, edge1, value) => {
  const x = clamp((value - edge0) / (edge1 - edge0), 0, 1);
  return x * x * (3 - 2 * x);
};
const wrap = (angle) => Math.atan2(Math.sin(angle), Math.cos(angle));
// The angle about y of a direction on the floor: 0 toward the screen (-z), growing toward the left.
const yawOf = (dx, dz) => Math.atan2(-dx, -dz);

/** Where on the floor a foot stands on these keys: `{ x, z, yaw }`, yaw null when it is the body's to give. */
export function spotOf(cols, foot) {
  if (cols.length === 1) {
    const [x, z] = PANEL_CENTRES[cols[0]];
    return { x: x * PANEL * REACH, z: z * PANEL * REACH, yaw: null };
  }
  const centres = cols.map((col) => PANEL_CENTRES[col]);
  const sides = centres.filter(([x]) => x !== 0);
  const middles = centres.filter(([x]) => x === 0);
  if (cols.length === 2 && sides.length === 1) {
    // A bracket: on the corner the two keys share, heel on the nearer one, toes on the further one.
    const [heel, toe] = centres[0][1] > centres[1][1] ? centres : [centres[1], centres[0]];
    return { x: sides[0][0] * PANEL / 2, z: middles[0][1] * PANEL / 2, yaw: yawOf(toe[0] - heel[0], toe[1] - heel[1]) };
  }
  // Not one foot's to play (Left and Right, or more): between them.
  const x = centres.reduce((sum, [cx]) => sum + cx, 0) / centres.length;
  const z = centres.reduce((sum, [, cz]) => sum + cz, 0) / centres.length;
  return { x: x * PANEL * REACH, z: z * PANEL * REACH, yaw: null };
}

const restSpot = (foot) => ({ x: REST[foot][0], z: REST[foot][1], yaw: -side(foot) * SPLAY, rest: true });

/**
 * Each foot's path: segments covering all time, in order. `{ from, to, a }` stands on `a`;
 * `{ from, to, a, b }` flies from `a` to `b`, or turns on the ground with `pivot`. Steps are padMotion's:
 * `{ l: [{ cols, down, up }], r }`.
 */
export function planDance(steps) {
  const plan = {};
  for (const foot of ["l", "r"]) {
    const path = [];
    const rest = restSpot(foot);
    let spot = rest;
    let free = -Infinity;
    const travel = (to, next, at) => {
      if (free === -Infinity) {
        path.push({ from: -Infinity, to: at - PARK_TRAVEL, a: rest });
        path.push({ from: at - PARK_TRAVEL, to: at, a: rest, b: next });
        return;
      }
      const gap = at - free;
      if (gap > PARK_AFTER) {
        path.push({ from: free, to: free + PARK_TRAVEL, a: spot, b: rest });
        if (to === Infinity) {
          path.push({ from: free + PARK_TRAVEL, to: Infinity, a: rest });
          return;
        }
        path.push({ from: free + PARK_TRAVEL, to: at - PARK_TRAVEL, a: rest });
        path.push({ from: at - PARK_TRAVEL, to: at, a: rest, b: next });
        return;
      }
      let start = free;
      if (gap < MIN_FLIGHT && path.length) {
        const before = path[path.length - 1];
        start = Math.max((before.from + before.to) / 2, at - MIN_FLIGHT);
        path[path.length - 1].to = start;
      }
      // Steps that touch: the foot turns on the key it keeps (a hold), without lifting.
      path.push({ from: start, to: at, a: spot, b: next, pivot: gap <= 0 });
    };
    for (const step of steps?.[foot] || []) {
      const next = { ...spotOf(step.cols, foot), cols: step.cols };
      travel(step.down, next, step.down);
      path.push({ from: step.down, to: step.up, a: next });
      spot = next;
      free = step.up;
    }
    if (free === -Infinity) path.push({ from: -Infinity, to: Infinity, a: rest });
    else travel(Infinity, rest, free + PARK_AFTER + 1);
    plan[foot] = path.filter((segment) => segment.to > segment.from);
  }
  for (const foot of ["l", "r"]) {
    const other = plan[foot === "l" ? "r" : "l"];
    for (const segment of plan[foot]) {
      if (segment.b || segment.a.cols?.length !== 1) continue;
      const col = segment.a.cols[0];
      for (let i = indexAt(other, segment.from - SHARE_WINDOW); i < other.length && other[i].from < segment.to + SHARE_WINDOW; i++) {
        if (other[i].b || !other[i].a.cols?.includes(col)) continue;
        segment.a.x += side(foot) * SHARE;
        break;
      }
    }
  }
  // Where the body's turn decides: a foot on one key points where the body faces at its landing.
  for (const foot of ["l", "r"]) {
    const other = plan[foot === "l" ? "r" : "l"];
    for (const segment of plan[foot]) {
      if (segment.b || segment.a.yaw !== null) continue;
      const here = segment.a;
      const there = footAt(other, segment.from);
      const [left, right] = foot === "l" ? [here, there] : [there, here];
      here.yaw = FOOT_TURN * turnOf(left, right) - side(foot) * SPLAY;
    }
  }
  return plan;
}

function indexAt(path, second) {
  let low = 0;
  let high = path.length - 1;
  while (low < high) {
    const middle = (low + high + 1) >> 1;
    if (path[middle].from <= second) low = middle;
    else high = middle - 1;
  }
  return low;
}

const segmentAt = (path, second) => path[indexAt(path, second)];

/**
 * A foot at this second: on the floor at `x`, `z`, lifted by `y`, pointing to `yaw`, heel raised by `pitch`
 * (radians), with `load` from 0 in the air to 1 on the ground.
 */
export function footAt(path, second) {
  const segment = segmentAt(path, second);
  const { a, b } = segment;
  if (!b) return { x: a.x, z: a.z, y: 0, yaw: a.yaw ?? 0, pitch: 0, load: 1, keys: a.cols || [] };
  const length = segment.to - segment.from;
  const s = clamp((second - segment.from) / length, 0, 1);
  const across = Math.min(1, s / OVER_KEY);
  const eased = across * across * (3 - 2 * across);
  const distance = Math.hypot(b.x - a.x, b.z - a.z);
  const lift = clamp(LIFT.least + LIFT.perMetre * distance, LIFT.least, LIFT.most) * clamp(length / LIFT.quick, LIFT.quickest, 1);
  const arc = segment.pivot ? 0 : Math.sin(Math.PI * s);
  const fromYaw = a.yaw ?? 0;
  const toYaw = b.yaw ?? 0;
  return {
    x: a.x + (b.x - a.x) * eased,
    z: a.z + (b.z - a.z) * eased,
    y: lift * arc,
    yaw: fromYaw + wrap(toYaw - fromYaw) * eased,
    pitch: 0.35 * arc * clamp(0.3 + distance / 0.3, 0, 1),
    load: segment.pivot ? 1 : clamp(1 - Math.min(second - segment.from, segment.to - second) / LOAD_RAMP, 0, 1),
    keys: [],
  };
}

/** How far the body turns for these feet: with their line, toward the side of the foot in front. */
export function turnOf(left, right) {
  const dx = right.x - left.x;
  const dz = right.z - left.z;
  const spread = Math.hypot(dx, dz);
  // Feet side by side face the screen; crossed, the body turns toward the foot that crossed.
  const raw = Math.atan2(-dz, dx);
  return clamp(TURN * raw, -MAX_TURN, MAX_TURN) * smoothstep(0.08, 0.25, spread);
}

function centreOf(left, right) {
  const wl = AIR_WEIGHT + (1 - AIR_WEIGHT) * left.load;
  const wr = AIR_WEIGHT + (1 - AIR_WEIGHT) * right.load;
  return { x: (wl * left.x + wr * right.x) / (wl + wr), z: (wl * left.z + wr * right.z) / (wl + wr) };
}

/**
 * The hips' height for these feet: as high as the legs allow a foot on the ground, at most `body.height`.
 * A foot in the air allows more, the more it is in the air. `body` gives the legs: see robot3d.js.
 */
function hipsHeight(body, hips, turn, feet, hard = false) {
  let height = body.height;
  for (const foot of ["l", "r"]) {
    const pose = feet[foot];
    if (hard && pose.load < 1) continue;
    const joint = rotateY(body.hip[foot], turn);
    const ankle = ankleOf(body, pose);
    const across = Math.hypot(hips.x + joint[0] - ankle[0], hips.z + joint[2] - ankle[2]);
    const up = Math.sqrt(Math.max(0, body.reach ** 2 - across ** 2));
    height = Math.min(height, ankle[1] + up - joint[1] + (1 - pose.load) * 0.25);
  }
  return height;
}

const rotateY = ([x, y, z], angle) => [x * Math.cos(angle) + z * Math.sin(angle), y, -x * Math.sin(angle) + z * Math.cos(angle)];
const rotateX = ([x, y, z], angle) => [x, y * Math.cos(angle) - z * Math.sin(angle), y * Math.sin(angle) + z * Math.cos(angle)];

/** Where the ankle of a foot is: above and behind the middle of its sole, turned and tilted with it. */
export function ankleOf(body, foot) {
  const [x, y, z] = rotateY(rotateX(body.ankle, -foot.pitch), foot.yaw);
  return [foot.x + x, foot.y + y, foot.z + z];
}

/**
 * The robot at this second: both feet (see `footAt`), the hips (`x`, `y`, `z` of the hips bone),
 * the body's `turn`, and `weight`, from -1 all on the left foot to 1 all on the right one.
 */
export function poseAt(plan, second, body) {
  const feet = { l: footAt(plan.l, second), r: footAt(plan.r, second) };
  let turn = 0;
  let total = 0;
  const hips = { x: 0, z: 0 };
  let height = 0;
  const reference = turnOf(feet.l, feet.r);
  for (const [offset, weight] of WINDOW) {
    const at = second + offset;
    const near = offset === 0 ? feet : { l: footAt(plan.l, at), r: footAt(plan.r, at) };
    const momentTurn = reference + wrap(turnOf(near.l, near.r) - reference);
    const centre = centreOf(near.l, near.r);
    turn += weight * momentTurn;
    hips.x += weight * centre.x;
    hips.z += weight * centre.z;
    height += weight * hipsHeight(body, centre, momentTurn, near);
    total += weight;
  }
  turn /= total;
  hips.x /= total;
  hips.z /= total;
  // As a foot lands the hips sink a little, and come back up: from its last landing, or toward its next one.
  let dip = 0;
  for (const foot of ["l", "r"]) {
    const segment = segmentAt(plan[foot], second);
    if (segment.pivot) continue;
    const landing = segment.b ? segment.to : segment.from;
    const along = (second - landing + DIP_BEFORE) / (DIP_BEFORE + DIP_AFTER);
    if (Number.isFinite(landing) && along > 0 && along < 1) dip += LANDING_DIP * Math.sin(Math.PI * along ** 0.6);
  }
  // A foot on the ground stays on it: the hips come down as far as it needs.
  hips.y = Math.min(height / total - dip, hipsHeight(body, hips, turn, feet, true));
  const wl = AIR_WEIGHT + (1 - AIR_WEIGHT) * feet.l.load;
  const wr = AIR_WEIGHT + (1 - AIR_WEIGHT) * feet.r.load;
  return { feet, hips, turn, weight: (wr - wl) / (wl + wr) };
}
