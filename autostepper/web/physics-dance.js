// Display adapter for physics.py's polynomials. It makes no foot or timing decisions.
const smooth = (u) => u ** 3 * (10 + u * (-15 + 6 * u));

function footAt(path, second) {
  let low = 0, high = path.length - 1;
  while (low < high) {
    const mid = (low + high + 1) >> 1;
    if (path[mid].from <= second) low = mid;
    else high = mid - 1;
  }
  const move = path[low];
  const u = Math.max(0, Math.min(1, (second - move.from) / (move.to - move.from)));
  const s = smooth(u);
  const [x, z, yaw, baseY] = move.a.map((a, i) => a + (move.b[i] - a) * s);
  return { x, z, yaw, y: baseY + 64 * move.lift * u ** 3 * (1 - u) ** 3, pitch: 0,
    load: baseY > 0 || (u > 0 && u < 1 && move.lift) ? 0 : 1,
    keys: second >= move.to ? move.cols : move.keep || [] };
}

export function physicsPoseAt(plan, second) {
  const feet = { l: footAt(plan.l, second), r: footAt(plan.r, second) };
  const [thigh, shin, hip, ankleY, ahead, hipY, rootHeight] = plan.body;
  const hips = { x: (feet.l.x + feet.r.x) / 2, z: (feet.l.z + feet.r.z) / 2 };
  const turn = .5 * Math.atan2(-(feet.r.z - feet.l.z), Math.max(.1, feet.r.x - feet.l.x));
  let height = rootHeight - hipY;
  for (const [foot, sign] of [[feet.l, -1], [feet.r, 1]]) {
    const hx = hips.x + sign * hip * Math.cos(turn);
    const hz = hips.z - sign * hip * Math.sin(turn);
    const ax = foot.x + ahead * Math.sin(foot.yaw);
    const az = foot.z + ahead * Math.cos(foot.yaw);
    height = Math.min(height, foot.y + ankleY + Math.sqrt(Math.max(0, (.94 * (thigh + shin)) ** 2 - (hx - ax) ** 2 - (hz - az) ** 2)));
  }
  hips.y = height + hipY;
  return { feet, hips, turn, weight: (feet.r.load - feet.l.load) / Math.max(1, feet.l.load + feet.r.load) };
}

export function physicsMotion(plan) {
  const spans = [[], [], [], []], steps = { l: [], r: [] };
  for (const foot of ["l", "r"]) {
    const path = plan[foot];
    path.forEach((move, i) => {
      for (const [down, up, cols] of [[move.from, move.to, move.keep || []], [move.to, path[i + 1]?.from ?? Infinity, move.cols]]) {
        if (up <= down || !cols.length) continue;
        steps[foot].push({ cols, down, up });
        for (const col of cols) spans[col].push([down, up]);
      }
    });
  }
  for (const list of spans) list.sort((a, b) => a[0] - b[0]);
  return { spans, steps };
}
