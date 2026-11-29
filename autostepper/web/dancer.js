// How the 3D robot dances: from where each foot stands (padMotion's steps) to its pose at any second.
//
// Everything here is a function of the song's second alone: playing, paused or scrolling, a moment
// always looks the same, and a foot is on its key exactly while the key is lit. Between two keys it
// flies. Off the pad for long (a mine, a footswitch, a silence), it goes to rest on the centre panel,
// which lights nothing. The body turns with the line of the feet (a crossover turns it), and its weight
// goes to the foot on the ground. A foot left behind as the body goes on rises on its toes, before the hips
// come down for it. The body follows the feet smoothly at every pace: in a stream, it moves less than they do.
//
// Robot metres, seen from behind: x to the right, z toward the camera, y up. Down is the nearest key.
// An angle about y turns toward the left as it grows (counterclockwise from above): 0 faces the screen.
//
// Its style, `{ lift, centre }`, each from 0 to 1, is how a player plays: how high the feet rise, from
// grazing the pad (0) to knees up (1), and how far in the keys are played, from the middle of the foot on
// the middle of the key (0) to the foot on the centre panel, its edge on the key by a centimetre (1).

// Panel pitch, centre to centre. The painted pad is about 1.8 times larger than life next to the robot,
// as in the drawing it replaces: a pad to life scale would leave its head out of the picture.
export const PANEL = 0.5;
export const PANEL_CENTRES = [[-1, 0], [0, 1], [0, -1], [1, 0]]; // left, down, up, right
// The lit part of a painted key, in panel pitches (tools/pip_camera.py): its inner edge is this far from the centre.
const KEY_EDGE = PANEL * (1 - 0.957 / 2);
// Played as far in as can be, the sole is on its key by this much, in metres.
const KEY_OVERLAP = 0.01;
// A sole, when the model gives none (robot3d.js's MODELS give theirs): long and wide, in metres. Its corners are
// rounded off by a third of its width: the toes are rounder, the heel squarer.
const SOLE = { length: 0.292, width: 0.134 };
const SOLE_ROUNDING = 1 / 3;
// A style when none is given: about how the robot played before it had one.
export const STYLE = { lift: 0.85, centre: 0.35 };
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
// Seconds around a moment over which the body (its turn, hips, weight, and the stride its arms swing with) is averaged,
// and their shares: a sample every 10 ms, weighed by a bell that comes down to nothing 0.15 s either side. Centred on
// it: the weight starts to move before a landing and is halfway there on the note, not after it. A bell and many
// samples, so that a foot setting off or landing comes into it, and goes out of it, with no weight: the body follows
// without a jolt, at every pace. Steps coming faster than it comes and goes move the body less: in a stream, as a
// player's, it no longer goes all the way to each foot.
const WINDOW = (() => {
  const reach = 0.15;
  const step = 0.01;
  const samples = [];
  for (let offset = step - reach; offset < reach - step / 2; offset += step) {
    samples.push([offset, 1 + Math.cos(Math.PI * offset / reach)]);
  }
  const total = samples.reduce((sum, [, weight]) => sum + weight, 0);
  return samples.map(([offset, weight]) => [offset, weight / total]);
})();
// Share of the body's weight on a foot in the air: the hips lean toward the foot on the ground.
const AIR_WEIGHT = 0.2;
// How long a foot about to land, or just gone, still holds the hips down, in seconds: its load goes, and comes
// back, gradually.
const LOAD_RAMP = 0.07;
// The hips sink this much as a foot lands, from a little before to a little after: deepest on the note. Landings close
// together (a stream) overlap: the hips stay down meanwhile, no lower.
const LANDING_DIP = 0.015;
const DIP_BEFORE = 0.04;
const DIP_AFTER = 0.12;
// A foot in the air lets the hips be this much higher than its leg reaches, the more it is in the air: the height the
// body would like, averaged over WINDOW. The legs still reach every foot, on the ground or in the air (see poseAt).
const AIR_SLACK = 0.25;
// Where one limit to the hips' height takes over from another (one leg, the other, the height the body would like),
// they blend over this many metres: no corner, and a little lower.
const HIPS_SOFT = 0.004;
// A foot its leg can't reach otherwise rises on its toes, its heel up by this much at most (radians), about the tip of
// its sole: as a player's foot left behind does, the body gone on toward the next arrow. The hips come down for it
// only beyond that. It rises from flat gradually, over about TIPTOE_SOFT metres of the leg's shortfall.
const TIPTOE = 0.25;
const TIPTOE_SOFT = 0.002;
// Share of its flight a foot takes to be over its key: it then comes down on it, the press on the note.
const OVER_KEY = 0.85;
// How high a foot rises on a long way (`far` metres or more), in metres: from `graze` to `high` with the style's
// lift. In place (a jack), `jack` of that. A quick flight, shorter than `quick` seconds, down to `quickest` of it.
const LIFT = { graze: 0.012, high: 0.2, jack: 0.55, far: 0.6, quick: 0.1, quickest: 0.6 };
// The heel rises as the foot lifts, at most this much (radians) from grazing to knees up: never the toes into the pad.
const TILT = { graze: 0.1, high: 0.35, toes: 0.8 };
// A foot giving up its key to the other one (FS, SS, KS) is this high at least, in metres, as the other one lands
// there, whatever the style, if it is still within `SWITCH_NEAR` metres of where it stood: the key is plainly free.
// Its flight is then at its highest at that moment, between `earliest` and `latest` of it: early in a long flight,
// it rises quickly, then comes down slowly to its next key; late, coming back onto the same key, the other way.
const SWITCH_CLEARANCE = 0.06;
const SWITCH_NEAR = 0.2;
const SWITCH_PEAK = { earliest: 0.02, latest: 0.75 };

const side = (foot) => (foot === "l" ? -1 : 1);
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
const mix = (from, to, share) => from + (to - from) * share;
const smoothstep = (edge0, edge1, value) => {
  const x = clamp((value - edge0) / (edge1 - edge0), 0, 1);
  return x * x * (3 - 2 * x);
};
const wrap = (angle) => Math.atan2(Math.sin(angle), Math.cos(angle));
// The height of a flight along it, from 0 to 1 and back to 0: at its highest at `peak` (of the flight), halfway by default.
const arcOf = (s, peak = 0.5) => Math.sin(Math.PI / 2 * (s < peak ? s / peak : 1 + (s - peak) / (1 - peak)));
// How much of its way a flight has done along it: over its key at OVER_KEY of it.
const wayOf = (s) => smoothstep(0, OVER_KEY, s);
// The angle about y of a direction on the floor: 0 toward the screen (-z), growing toward the left.
const yawOf = (dx, dz) => Math.atan2(-dx, -dz);

/**
 * How far the sole of a foot reaches from its middle toward a direction on the floor (`dx`, `dz`, of length 1),
 * the foot pointing to `yaw`: a rectangle with rounded corners.
 */
export function soleReach(yaw, dx, dz, sole = SOLE) {
  const along = Math.abs(-Math.sin(yaw) * dx - Math.cos(yaw) * dz);
  const across = Math.abs(Math.cos(yaw) * dx - Math.sin(yaw) * dz);
  const round = sole.width * SOLE_ROUNDING;
  return (sole.length / 2 - round) * along + (sole.width / 2 - round) * across + round;
}

/** How far into the lit part of its key (one of PANEL_CENTRES) the sole of a foot standing at `x`, `z` reaches, in metres. */
export function depthOnKey(foot, col, sole = SOLE) {
  const [dx, dz] = PANEL_CENTRES[col];
  return foot.x * dx + foot.z * dz + soleReach(foot.yaw, dx, dz, sole) - KEY_EDGE;
}

/** Where on the floor a foot stands on these keys: `{ x, z, yaw }`, yaw null when it is the body's to give. */
export function spotOf(cols, foot) {
  if (cols.length === 1) {
    // Placed on its key with the style, once the way it points is known: see placeOnKey.
    const [x, z] = PANEL_CENTRES[cols[0]];
    return { x: x * PANEL, z: z * PANEL, yaw: null };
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
  return { x: x * PANEL, z: z * PANEL, yaw: null };
}

/**
 * A foot on one key, placed with the style's `centre`, for the way it points: from the middle of the key to
 * as far in as its sole allows, on it by KEY_OVERLAP. Sharing its key with the other foot (`share`, the side
 * of the foot), each keeps to its own side: across Up and Down; along Left and Right, the foot of the key's
 * side further out, so that the other one is still on the key.
 */
function placeOnKey(spot, centre, sole) {
  const [dx, dz] = PANEL_CENTRES[spot.cols[0]];
  const inmost = KEY_EDGE + KEY_OVERLAP - soleReach(spot.yaw, dx, dz, sole);
  let along = mix(PANEL, inmost, centre);
  let across = 0;
  if (spot.share && dx === 0) across = spot.share * SHARE;
  else if (spot.share === dx) along = Math.max(along + SHARE, inmost + 2 * SHARE);
  else if (spot.share) along = Math.max(along - SHARE, inmost);
  spot.x = dx * along + across;
  spot.z = dz * along;
}

const restSpot = (foot) => ({ x: REST[foot][0], z: REST[foot][1], yaw: -side(foot) * SPLAY, rest: true });

/**
 * Each foot's path: segments covering all time, in order. `{ from, to, a }` stands on `a`;
 * `{ from, to, a, b }` flies from `a` to `b`, `lift` metres high, its heel up by `tilt` at most, at their highest
 * at `peak` of the flight (halfway when not given: see SWITCH_CLEARANCE), or turns
 * on the ground with `pivot`. Steps are padMotion's: `{ l: [{ cols, down, up }], r }`. `style`: see the top
 * of this file; `sole`: the size of the model's soles, `{ length, width }` in metres.
 */
export function planDance(steps, style = STYLE, sole = SOLE) {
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
  const onKeys = [];
  const turning = { l: [], r: [] };
  for (const foot of ["l", "r"]) {
    const other = plan[foot === "l" ? "r" : "l"];
    for (const segment of plan[foot]) {
      if (segment.b) continue;
      const spot = segment.a;
      if (spot.yaw === null) {
        turning[foot].push(segment);
        spot.yaw = -side(foot) * SPLAY;
      }
      if (spot.cols?.length !== 1) continue;
      onKeys.push(spot);
      const col = spot.cols[0];
      for (let i = indexAt(other, segment.from - SHARE_WINDOW); i < other.length && other[i].from < segment.to + SHARE_WINDOW; i++) {
        if (other[i].b || !other[i].a.cols?.includes(col)) continue;
        spot.share = side(foot);
        break;
      }
    }
  }
  // Where the body's turn decides: a foot on one key points where the body faces at its landing. Where it
  // stands on its key depends on the way it points, and the turn on where the feet stand: twice over is enough.
  for (let pass = 0; pass < 3; pass++) {
    for (const spot of onKeys) placeOnKey(spot, style.centre, sole);
    if (pass === 2) break;
    for (const foot of ["l", "r"]) {
      const other = plan[foot === "l" ? "r" : "l"];
      for (const segment of turning[foot]) {
        const here = segment.a;
        const there = footAt(other, segment.from);
        const [left, right] = foot === "l" ? [here, there] : [there, here];
        here.yaw = FOOT_TURN * turnOf(left, right) - side(foot) * SPLAY;
      }
    }
  }
  // How high each flight goes, now that its way is known.
  const top = mix(LIFT.graze, LIFT.high, style.lift);
  const tilt = mix(TILT.graze, TILT.high, style.lift);
  for (const foot of ["l", "r"]) {
    const other = plan[foot === "l" ? "r" : "l"];
    for (const segment of plan[foot]) {
      if (!segment.b || segment.pivot) continue;
      const distance = Math.hypot(segment.b.x - segment.a.x, segment.b.z - segment.a.z);
      const quick = clamp((segment.to - segment.from) / LIFT.quick, LIFT.quickest, 1);
      segment.lift = top * mix(LIFT.jack, 1, Math.min(1, distance / LIFT.far)) * quick;
      // Off a key the other foot lands on meanwhile: SWITCH_CLEARANCE high at least as it does, if still near.
      let landing = null;
      for (let i = indexAt(other, segment.from); i < other.length && other[i].from < segment.to && !landing; i++) {
        const there = other[i];
        if (!there.b && there.from > segment.from && there.a.cols?.some((col) => segment.a.cols?.includes(col))) landing = there;
      }
      if (landing) {
        const at = (landing.from - segment.from) / (segment.to - segment.from);
        if (distance * wayOf(at) < SWITCH_NEAR && segment.lift * arcOf(at) < SWITCH_CLEARANCE) {
          segment.peak = clamp(at, SWITCH_PEAK.earliest, SWITCH_PEAK.latest);
          segment.lift = Math.max(segment.lift, SWITCH_CLEARANCE / arcOf(at, segment.peak));
        }
      }
      // The heel up turns the toes down about the middle of the sole: no lower than the pad.
      segment.tilt = Math.min(tilt * clamp(0.3 + distance / 0.3, 0, 1), TILT.toes * segment.lift / (sole.length / 2));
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
  const eased = wayOf(s);
  const arc = segment.pivot ? 0 : arcOf(s, segment.peak);
  const fromYaw = a.yaw ?? 0;
  const toYaw = b.yaw ?? 0;
  return {
    x: a.x + (b.x - a.x) * eased,
    z: a.z + (b.z - a.z) * eased,
    y: (segment.lift ?? 0) * arc,
    yaw: fromYaw + wrap(toYaw - fromYaw) * eased,
    pitch: (segment.tilt ?? 0) * arc,
    load: segment.pivot ? 1 : 1 - smoothstep(0, LOAD_RAMP, Math.min(second - segment.from, segment.to - second)),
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

// The body's weight on each foot, from AIR_WEIGHT in the air to 1 on the ground.
const loadsOf = (feet) => [feet.l, feet.r].map((foot) => AIR_WEIGHT + (1 - AIR_WEIGHT) * foot.load);

// Lower than both `a` and `b`, by up to `soft` * log 2 where they are equal: rounded where one takes over.
function softMin(a, b, soft) {
  const low = Math.min(a, b);
  return low - soft * Math.log(Math.exp((low - a) / soft) + Math.exp((low - b) / soft));
}

// How high the hips (`hips`, turned by `turn`) can be for this leg (`foot`) to reach its foot (`pose`): `slack` more
// the more it is in the air.
function legRoom(body, hips, turn, foot, pose, slack) {
  const joint = rotateY(body.hip[foot], turn);
  const ankle = ankleOf(body, pose);
  const across = Math.hypot(hips.x + joint[0] - ankle[0], hips.z + joint[2] - ankle[2]);
  const up = Math.sqrt(Math.max(0, body.reach ** 2 - across ** 2));
  return ankle[1] + up - joint[1] + (1 - pose.load) * slack;
}

/**
 * The hips' height for these feet: as high as the legs allow, at most `body.height`, rounded where one limit takes over
 * from another (HIPS_SOFT). A foot in the air allows `slack` more, the more it is in the air; up on its toes
 * (`tiptoe`), as much as TIPTOE allows. `body` gives the legs: see robot3d.js.
 */
function hipsHeight(body, hips, turn, feet, slack = AIR_SLACK, tiptoe = false) {
  let height = body.height;
  for (const foot of ["l", "r"]) {
    let room = legRoom(body, hips, turn, foot, feet[foot], slack);
    if (tiptoe) room = Math.max(room, legRoom(body, hips, turn, foot, { ...feet[foot], tiptoe: TIPTOE }, slack));
    height = softMin(height, room, HIPS_SOFT);
  }
  return height;
}

/**
 * How far up on its toes a foot (`foot`, at `pose`) is for its leg to reach it, the hips at `hips`: as little as
 * will do, from none gradually (TIPTOE_SOFT). None when its toes would take it further away (a leg reaching forward).
 */
function tiptoeOf(body, hips, turn, foot, pose) {
  const room = (tiptoe) => legRoom(body, hips, turn, foot, { ...pose, tiptoe }, 0);
  const flat = room(0);
  if (room(TIPTOE) <= flat) return 0;
  // The height it lacks flat, rounded off from none, and never less: softplus.
  const short = (hips.y - flat) / TIPTOE_SOFT;
  const lacking = TIPTOE_SOFT * (short > 30 ? short : Math.log1p(Math.exp(short)));
  if (lacking < 1e-4) return 0;
  let low = 0;
  let high = TIPTOE;
  for (let i = 0; i < 12; i++) {
    const middle = (low + high) / 2;
    if (room(middle) - flat >= lacking) high = middle;
    else low = middle;
  }
  return high;
}

const rotateY = ([x, y, z], angle) => [x * Math.cos(angle) + z * Math.sin(angle), y, -x * Math.sin(angle) + z * Math.cos(angle)];
const rotateX = ([x, y, z], angle) => [x, y * Math.cos(angle) - z * Math.sin(angle), y * Math.sin(angle) + z * Math.cos(angle)];

/**
 * Where the ankle of a foot is: above and behind the middle of its sole, turned and tilted with it. Up on its toes
 * (`tiptoe`, radians, see poseAt), its heel is up about the tip of the sole, which stays where it was.
 */
export function ankleOf(body, foot) {
  let local = body.ankle;
  if (foot.tiptoe) {
    const tip = -(body.sole?.length ?? SOLE.length) / 2;
    const [x, y, z] = rotateX([local[0], local[1], local[2] - tip], -foot.tiptoe);
    local = [x, y, z + tip];
  }
  const [x, y, z] = rotateY(rotateX(local, -foot.pitch), foot.yaw);
  return [foot.x + x, foot.y + y, foot.z + z];
}

// How deep a landing at `landing` has the hips at `second`, from 0 to 1: going down from DIP_BEFORE it, deepest on it,
// back up DIP_AFTER after it, without a jolt either way.
function dipOf(landing, second) {
  if (second <= landing) return smoothstep(landing - DIP_BEFORE, landing, second);
  return 1 - smoothstep(landing, landing + DIP_AFTER, second);
}

/**
 * The robot at this second: both feet (see `footAt`, and `tiptoe`, how far up on its toes, see TIPTOE), the hips
 * (`x`, `y`, `z` of the hips bone), the body's `turn`, `weight`, from -1 all on the left foot to 1 all on the right
 * one, and what the arms swing and balance with: `stride`, where the right foot is from the left one (`x`, `z`), and
 * `air`, from 0 both feet on the ground to 1 one of them well in the air. All but the feet are averaged over WINDOW.
 */
export function poseAt(plan, second, body) {
  const feet = { l: footAt(plan.l, second), r: footAt(plan.r, second) };
  let turn = 0;
  let weight = 0;
  let air = 0;
  let height = 0;
  const hips = { x: 0, z: 0 };
  const stride = { x: 0, z: 0 };
  const reference = turnOf(feet.l, feet.r);
  for (const [offset, share] of WINDOW) {
    const near = { l: footAt(plan.l, second + offset), r: footAt(plan.r, second + offset) };
    const [wl, wr] = loadsOf(near);
    const momentTurn = reference + wrap(turnOf(near.l, near.r) - reference);
    const centre = { x: (wl * near.l.x + wr * near.r.x) / (wl + wr), z: (wl * near.l.z + wr * near.r.z) / (wl + wr) };
    turn += share * momentTurn;
    weight += share * (wr - wl) / (wl + wr);
    air += share * (1 - Math.min(near.l.load, near.r.load));
    hips.x += share * centre.x;
    hips.z += share * centre.z;
    stride.x += share * (near.r.x - near.l.x);
    stride.z += share * (near.r.z - near.l.z);
    height += share * hipsHeight(body, centre, momentTurn, near);
  }
  // As a foot lands the hips sink a little, and come back up. Landings close together keep them down, no lower.
  let up = 1;
  for (const foot of ["l", "r"]) {
    const path = plan[foot];
    for (let i = Math.max(0, indexAt(path, second - DIP_AFTER) - 1); i < path.length && path[i].from < second + DIP_BEFORE; i++) {
      const { b, pivot, to } = path[i];
      if (b && !pivot && Number.isFinite(to) && to > second - DIP_AFTER && to < second + DIP_BEFORE) up *= 1 - dipOf(to, second);
    }
  }
  // A foot on the ground stays on it, and one in the air keeps to its way: the hips come down as far as the legs need,
  // each foot up on its toes first, as far as TIPTOE.
  const tiptoes = { l: { ...feet.l, tiptoe: TIPTOE }, r: { ...feet.r, tiptoe: TIPTOE } };
  hips.y = softMin(height - LANDING_DIP * (1 - up), hipsHeight(body, hips, turn, tiptoes, 0, true), HIPS_SOFT);
  for (const foot of ["l", "r"]) feet[foot].tiptoe = tiptoeOf(body, hips, turn, foot, feet[foot]);
  return { feet, hips, turn, weight, stride, air };
}
