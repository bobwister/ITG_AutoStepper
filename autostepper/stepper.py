"""Choose the arrows: a foot-aware beam search over the placed rhythm.

Each hypothesis tracks where both feet are, which foot moved last and the recent
arrows. A step is scored on:

* flow: feet alternate; repeating a foot is either a deliberate technique or only
  acceptable when the rhythm is slow enough to reset (the same thresholds the
  engine uses, see ``parity.py``);
* style: how often stepartists of this level play this arrow after the previous
  ones, learned from the reference packs;
* music: repeated notes favour repeated arrows, pitch movement favours matching
  movement on the pad, and repeated passages replay their earlier patterns;
* technique budgets: crossovers, footswitches... get cheaper while under the
  requested rate and pricier above it, so tech lands where it fits best, not at
  random intervals.
"""
from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

L, D, U, R = 0, 1, 2, 3
ARROWS = "LDUR"
POSITION = ((0.0, 1.0), (1.0, 0.0), (1.0, 2.0), (2.0, 1.0))
LEFT_FOOT, RIGHT_FOOT, BOTH = 0, 1, 2

STYLE_PATH = Path(__file__).parent / "models" / "style.json"
BAND_LIMITS = ((1, 4), (5, 6), (7, 8), (9, 10), (11, 12), (13, 14), (15, 30))

# Technique keys used across the generator, as in the game's statistics.
TECH_KEYS = ("crossovers", "footswitches", "sideswitches", "jacks", "brackets", "doublesteps")

_DISTANCE = [[math.hypot(POSITION[a][0] - POSITION[b][0], POSITION[a][1] - POSITION[b][1])
              for b in range(4)] for a in range(4)]


@dataclass
class RowPlan:
    """A row chosen by the placement stage, before arrows are known."""
    row: int
    second: float
    count: int = 1              # 1 single, 2 jump, 3 hand
    hold_rows: int = 0          # > 0: hold or roll length, in rows
    roll: bool = False
    accent: float = 0.0         # musical strength, 0..1
    pitch_move: float = 0.0     # pitch change since previous row: -1 (down) .. +1 (up)
    same_note: float = 0.0      # 0..1, sounds like the previous row's note
    target: Optional[str] = None  # arrows to replay from an earlier, similar passage
    in_stream: bool = False
    bracket: bool = False       # adjacent jump hit by one foot, inside a fast passage


@dataclass
class TechTargets:
    """Requested techniques per 100 steps. Zero forbids the technique."""
    crossovers: float = 0.0
    footswitches: float = 0.0
    sideswitches: float = 0.0
    jacks: float = 0.0
    brackets: float = 0.0
    doublesteps: float = 0.0


class StyleModel:
    """Conditional arrow probabilities for one difficulty band, with backoff."""

    _cache: dict[str, "StyleModel"] = {}

    def __init__(self, band_data: dict) -> None:
        grams = band_data["grams"]
        self.jump_types = {key: value for key, value in band_data["jump_types"].items()}
        self.hold_arrows = band_data["hold_arrows"]
        self.logp: dict[str, list[float]] = {}

        totals = [float(grams.get(a, 0)) + 1.0 for a in ARROWS]
        scale = sum(totals)
        order0 = [t / scale for t in totals]
        self.logp[""] = [math.log(p) for p in order0]

        def fill(context: str, parent: list[float]) -> list[float]:
            counts = [float(grams.get(context + a, 0)) for a in ARROWS]
            total = sum(counts)
            strength = 12.0  # backoff pseudo-counts
            probabilities = [(counts[i] + strength * parent[i]) / (total + strength) for i in range(4)]
            self.logp[context] = [math.log(max(p, 1e-6)) for p in probabilities]
            return probabilities

        # The longest context of a 4-gram is 3 arrows.
        for a in ARROWS:
            pa = fill(a, order0)
            for b in ARROWS:
                pb = fill(b + a, pa)
                for c in ARROWS:
                    fill(c + b + a, pb)

    @classmethod
    def for_meter(cls, meter: int) -> "StyleModel":
        data = load_style()
        for low, high in BAND_LIMITS:
            if low <= meter <= high:
                band = f"{low}-{high}"
                break
        else:
            band = "15-30"
        if band not in data["bands"]:
            band = next(iter(data["bands"]))
        if band not in cls._cache:
            cls._cache[band] = cls(data["bands"][band])
        return cls._cache[band]


_style: Optional[dict] = None


def load_style() -> dict:
    global _style
    if _style is None:
        _style = json.loads(STYLE_PATH.read_text(encoding="utf-8"))
    return _style


def mirror_arrows(text: str) -> str:
    table = {"L": "R", "R": "L", "D": "D", "U": "U"}
    return "".join(table[ch] for ch in text)


class _Hyp:
    __slots__ = ("cost", "left", "right", "last_foot", "history", "hold_left", "hold_right",
                 "second", "tech", "steps", "parent", "emit")

    def __init__(self) -> None:
        self.cost = 0.0
        self.left = -1            # column under the left foot, -1 unknown
        self.right = -1
        self.last_foot = BOTH     # who moved last
        self.history = ""         # most recent arrows, newest last
        self.hold_left = -1       # row where a hold on this foot ends, -1 free
        self.hold_right = -1
        self.second = -10.0
        self.tech = (0, 0, 0, 0, 0, 0)
        self.steps = 0
        self.parent: Optional[_Hyp] = None
        self.emit = ""

    def clone(self) -> "_Hyp":
        other = _Hyp()
        other.cost = self.cost
        other.left, other.right = self.left, self.right
        other.last_foot = self.last_foot
        other.history = self.history
        other.hold_left, other.hold_right = self.hold_left, self.hold_right
        other.second = self.second
        other.tech = self.tech
        other.steps = self.steps
        other.parent = self
        return other


TECH_BASE = {           # base cost of a technique, in the same units as -log(probability)
    "crossovers": 2.2, "footswitches": 2.4, "sideswitches": 3.6,
    "jacks": 3.0, "brackets": 0.5, "doublesteps": 3.6,
}
_TECH_INDEX = {key: i for i, key in enumerate(TECH_KEYS)}


class Stepper:
    def __init__(self, meter: int, targets: TechTargets, seed: int = 0, beam: int = 72,
                 variety: float = 0.7) -> None:
        self.meter = meter
        self.style = StyleModel.for_meter(meter)
        self.targets = targets
        self.rng = random.Random(seed)
        self.beam = beam
        self.variety = variety + (0.4 if meter <= 8 else 0.0)
        self.style_weight = 0.85
        total_jump = sum(self.style.jump_types.values()) or 1.0
        self.jump_log = {key: math.log(max(value / total_jump, 1e-4)) for key, value in self.style.jump_types.items()}

    # -- budgets ---------------------------------------------------------------
    def _tech_cost(self, hyp: _Hyp, key: str) -> float:
        """Cost of one more use of a technique, given what was used so far."""
        target = getattr(self.targets, key)
        if target <= 0.0:
            return 60.0
        used = hyp.tech[_TECH_INDEX[key]]
        # Rate over at least 50 steps, so early uses don't all land at the start.
        ratio = (100.0 * used / max(hyp.steps, 50)) / target
        base = TECH_BASE[key]
        if ratio < 1.0:
            # Under budget: a reward, stronger when much of the technique is asked for.
            return base * (ratio - 0.85) * 1.4 * (1.0 + target / 4.0)
        return base * (0.2 + (ratio - 1.0) * 2.5 + max(ratio - 2.0, 0.0) ** 2 * 3.0)

    @staticmethod
    def _add_tech(hyp: _Hyp, key: str) -> None:
        index = _TECH_INDEX[key]
        tech = list(hyp.tech)
        tech[index] += 1
        hyp.tech = tuple(tech)

    # -- single steps -----------------------------------------------------------
    def _single_candidates(self, hyp: _Hyp, plan: RowPlan, gap: float):
        """Yield (column, foot, cost, techniques used) for a one-note row."""
        left_held = hyp.hold_left >= plan.row
        right_held = hyp.hold_right >= plan.row
        for column in range(4):
            if left_held and hyp.left == column or right_held and hyp.right == column:
                continue
            for foot in (LEFT_FOOT, RIGHT_FOOT):
                if foot == LEFT_FOOT and left_held or foot == RIGHT_FOOT and right_held:
                    continue
                yield from self._score_step(hyp, plan, gap, column, foot, left_held or right_held)

    def _score_step(self, hyp: _Hyp, plan: RowPlan, gap: float, column: int, foot: int, other_held: bool):
        mine = hyp.left if foot == LEFT_FOOT else hyp.right
        other = hyp.right if foot == LEFT_FOOT else hyp.left
        same_foot = hyp.last_foot == foot and not other_held
        cost = 0.0
        tech: list[str] = []
        previous_arrow = hyp.history[-1] if hyp.history else ""
        repeats_arrow = previous_arrow == ARROWS[column]

        # A hold's end frees the foot silently: alternation doesn't apply.
        if same_foot:
            if column == mine:
                # Jack: same foot, same panel.
                if gap < 0.18:
                    cost += self._tech_cost(hyp, "jacks")
                    tech.append("jacks")
                elif gap < 0.32:
                    cost += 0.5 * self._tech_cost(hyp, "jacks")
                else:
                    cost += 0.4  # slow repeated note, harmless
            else:
                # Doublestep. Deliberate when fast, tolerated once the rhythm breathes.
                if gap < 0.235:
                    # Only as an accent that underlines the rhythm, never mid-stream. A budget
                    # left to spend is no reason for one: at this speed it always costs.
                    cost += max(self._tech_cost(hyp, "doublesteps"), 0.0) * 1.6 + 4.0
                    cost += 30.0 if plan.in_stream else 3.0 * (1.0 - plan.accent)
                    tech.append("doublesteps")
                elif gap < 0.45:
                    cost += self._tech_cost(hyp, "doublesteps") * 0.7
                    if gap < 0.3:
                        tech.append("doublesteps")
                else:
                    # The engine, and players, read a slow walk as alternating, so a
                    # repeated foot on a low level would show up as a crossover.
                    if self.targets.crossovers <= 0.0:
                        cost += 30.0
                    else:
                        cost += 7.0 if self.meter <= 8 else 3.0
        elif column == other and repeats_arrow and hyp.last_foot != BOTH:
            # The other foot takes over the panel it just left: footswitch.
            key = "footswitches" if column in (U, D) else "sideswitches"
            cost += self._tech_cost(hyp, key)
            if gap < 0.3:
                tech.append(key)
        elif column == other and not other_held:
            cost += 1.5  # stepping onto the other foot's panel without a reason

        if hyp.last_foot == BOTH and column == other and hyp.left >= 0:
            cost += 0.3

        # Crossovers: left foot on the right arrow, or the reverse.
        crossed = (foot == LEFT_FOOT and column == R) or (foot == RIGHT_FOOT and column == L)
        if crossed:
            cost += self._tech_cost(hyp, "crossovers")
            tech.append("crossovers")
            if gap >= 0.5:
                cost += 1.5  # slow crossovers feel silly, walking is free at that speed

        # Hips stay towards the screen. Entering a crossover is priced above;
        # walking out of one takes a step or two, so a short stay costs little.
        if mine >= 0 and other >= 0:
            now_left = column if foot == LEFT_FOOT else other
            now_right = other if foot == LEFT_FOOT else column
            if POSITION[now_left][0] > POSITION[now_right][0]:
                was_crossed = hyp.left >= 0 and hyp.right >= 0 and POSITION[hyp.left][0] > POSITION[hyp.right][0]
                if was_crossed:
                    cost += 8.0 if column in (L, R) and other in (L, R) else 0.8
                elif not crossed:
                    cost += 6.0

        # Distance: big moves are harder at speed.
        if mine >= 0:
            cost += 0.05 * _DISTANCE[mine][column] / max(gap, 0.06)

        # Style. A technique under budget is a deliberate move, not a rare accident.
        style_cost = -self.style.logp[hyp.history[-3:]][column]
        cost += self.style_weight * style_cost * (0.4 if tech else 1.0)

        # Music: repeated notes favour repeated arrows, and new notes want new ones.
        if repeats_arrow:
            cost += (1.2 if tech else 2.4) * (1.0 - plan.same_note)
        elif plan.same_note > 0.75 and gap < 0.3:
            cost += 0.4

        # Pitch contour: going up in pitch moves up (or right) on the pad.
        if previous_arrow and abs(plan.pitch_move) > 0.25:
            before = POSITION[ARROWS.index(previous_arrow)]
            direction = (POSITION[column][1] - before[1]) + 0.5 * (POSITION[column][0] - before[0])
            cost -= 0.35 * plan.pitch_move * direction

        # Strong beats like clear, grounded positions.
        if plan.accent > 0.7 and column in (L, R):
            cost -= 0.15

        # Phrase memory: replay the arrow chosen for the same music earlier.
        if plan.target:
            cost += 0.0 if plan.target == ARROWS[column] else 2.6

        # Trills: two feet that never leave their panels aren't a pattern.
        history = hyp.history
        if not plan.target and len(history) >= 3 and history[-1] == history[-3] and history[-2] == ARROWS[column] != history[-1]:
            # Low levels walk on quarter notes, where a short back-and-forth is natural.
            scale = 0.5 if self.meter <= 8 else 1.0
            cost += 1.2 * scale
            if len(history) >= 5 and history[-3] == history[-5] and history[-2] == history[-4]:
                cost += 1.6 * scale

        # Anti-monotony over the recent past.
        recent = hyp.history[-12:]
        if len(recent) >= 8:
            share = recent.count(ARROWS[column]) / len(recent)
            if share > 0.42:
                cost += 5.0 * (share - 0.42)
            if len(set(recent[-8:])) <= 2 and ARROWS[column] in recent[-8:] and not plan.target:
                cost += 1.0  # long trill

        # Small seeded noise so regenerated charts differ, and ties aren't deterministic.
        cost += self.rng.random() * self.variety
        yield column, foot, cost, tech

    # -- jumps ------------------------------------------------------------------
    def _jump_candidates(self, hyp: _Hyp, plan: RowPlan, gap: float):
        left_held = hyp.hold_left >= plan.row
        right_held = hyp.hold_right >= plan.row
        pairs = (("LR", L, R), ("LD", L, D), ("LU", L, U), ("DR", D, R), ("UR", U, R), ("DU", D, U), ("UD", U, D))
        for name, left_column, right_column in pairs:
            # "UD" is the same row as "DU" with feet swapped.
            type_name = "DU" if name == "UD" else name
            cost = -self.jump_log.get(type_name, math.log(1e-4)) * 0.8
            if left_held and hyp.left != left_column or right_held and hyp.right != right_column:
                continue
            if hyp.left >= 0:
                cost += 0.05 * _DISTANCE[hyp.left][left_column] / max(gap, 0.08)
            if hyp.right >= 0:
                cost += 0.05 * _DISTANCE[hyp.right][right_column] / max(gap, 0.08)
            if plan.target:
                sorted_target = "".join(sorted(plan.target, key=ARROWS.index))
                sorted_pair = "".join(sorted(name, key=ARROWS.index))
                cost += 0.0 if sorted_target == sorted_pair else 2.0
            is_bracket = name in ("LD", "LU", "DR", "UR") and gap < 0.25
            tech: list[str] = []
            if is_bracket:
                # In fast passages adjacent jumps are hit with one foot.
                brackets = self._tech_cost(hyp, "brackets")
                cost += brackets
                tech.append("brackets")
            cost += self.rng.random() * self.variety
            yield name, left_column, right_column, cost, tech

    # -- search -----------------------------------------------------------------
    def run(self, plans: list[RowPlan]) -> list[str]:
        """Return the arrow letters of each row, e.g. ``["L", "DU", ...]``."""
        beam: list[_Hyp] = [_Hyp()]
        for plan in plans:
            candidates: dict[tuple, _Hyp] = {}
            for hyp in beam:
                gap = plan.second - hyp.second
                if plan.bracket:
                    self._expand_bracket(hyp, plan, gap, candidates)
                elif plan.count >= 2:
                    self._expand_jump(hyp, plan, gap, candidates)
                else:
                    self._expand_single(hyp, plan, gap, candidates)
            if not candidates:
                # Holds left no legal move: release them and carry on.
                for hyp in beam:
                    free = hyp.clone()
                    free.hold_left = free.hold_right = -1
                    free.parent = hyp.parent
                    gap = plan.second - free.second
                    if plan.count >= 2:
                        self._expand_jump(free, plan, gap, candidates)
                    else:
                        self._expand_single(free, plan, gap, candidates)
            ordered = sorted(candidates.values(), key=lambda h: h.cost)
            beam = ordered[:self.beam]
        best = min(beam, key=lambda h: h.cost)
        output: list[str] = []
        node: Optional[_Hyp] = best
        while node is not None and node.parent is not None:
            output.append(node.emit)
            node = node.parent
        output.reverse()
        return output

    @staticmethod
    def _keep(candidates: dict[tuple, _Hyp], hyp: _Hyp) -> None:
        key = (hyp.left, hyp.right, hyp.last_foot, hyp.history[-3:],
               hyp.hold_left >= 0, hyp.hold_right >= 0)
        existing = candidates.get(key)
        if existing is None or hyp.cost < existing.cost:
            candidates[key] = hyp

    def _expand_single(self, hyp: _Hyp, plan: RowPlan, gap: float, candidates: dict[tuple, _Hyp]) -> None:
        for column, foot, cost, tech in self._single_candidates(hyp, plan, gap):
            next_hyp = hyp.clone()
            next_hyp.cost += cost
            for key in tech:
                self._add_tech(next_hyp, key)
            if foot == LEFT_FOOT:
                next_hyp.left = column
                if plan.hold_rows:
                    next_hyp.hold_left = plan.row + plan.hold_rows
            else:
                next_hyp.right = column
                if plan.hold_rows:
                    next_hyp.hold_right = plan.row + plan.hold_rows
            if next_hyp.hold_left >= 0 and next_hyp.hold_left < plan.row:
                next_hyp.hold_left = -1
            if next_hyp.hold_right >= 0 and next_hyp.hold_right < plan.row:
                next_hyp.hold_right = -1
            next_hyp.last_foot = foot
            next_hyp.history = (hyp.history + ARROWS[column])[-16:]
            next_hyp.second = plan.second
            next_hyp.steps = hyp.steps + 1
            next_hyp.emit = ARROWS[column]
            self._keep(candidates, next_hyp)

    def _expand_bracket(self, hyp: _Hyp, plan: RowPlan, gap: float, candidates: dict[tuple, _Hyp]) -> None:
        """One foot hits two adjacent arrows, and the walk carries on."""
        feet = (LEFT_FOOT, RIGHT_FOOT) if hyp.last_foot == BOTH else (1 - hyp.last_foot,)
        for foot in feet:
            if (hyp.hold_left >= plan.row and foot == LEFT_FOOT) or (hyp.hold_right >= plan.row and foot == RIGHT_FOOT):
                continue
            side = L if foot == LEFT_FOOT else R
            other = hyp.right if foot == LEFT_FOOT else hyp.left
            for center in (D, U):
                if other == center or other == side:
                    continue  # the other foot is in the way: not bracketable
                pair = "".join(sorted(ARROWS[side] + ARROWS[center], key=ARROWS.index))
                next_hyp = hyp.clone()
                mine = hyp.left if foot == LEFT_FOOT else hyp.right
                cost = self._tech_cost(hyp, "brackets")
                cost -= self.jump_log.get(pair, math.log(1e-4)) * 0.4
                if mine >= 0:
                    cost += 0.05 * _DISTANCE[mine][side] / max(gap, 0.08)
                if plan.target:
                    wanted = "".join(sorted(plan.target, key=ARROWS.index))
                    cost += 0.0 if wanted == pair else 1.6
                cost += self.rng.random() * self.variety
                next_hyp.cost += cost
                self._add_tech(next_hyp, "brackets")
                if foot == LEFT_FOOT:
                    next_hyp.left = side
                else:
                    next_hyp.right = side
                next_hyp.last_foot = foot
                next_hyp.history = (hyp.history + ARROWS[center])[-16:]
                next_hyp.second = plan.second
                next_hyp.steps = hyp.steps + 1
                next_hyp.emit = pair
                self._keep(candidates, next_hyp)
        if not any(c.parent is hyp for c in candidates.values()):
            self._expand_jump(hyp, plan, gap, candidates)

    def _expand_jump(self, hyp: _Hyp, plan: RowPlan, gap: float, candidates: dict[tuple, _Hyp]) -> None:
        for name, left_column, right_column, cost, tech in self._jump_candidates(hyp, plan, gap):
            next_hyp = hyp.clone()
            next_hyp.cost += cost
            for key in tech:
                self._add_tech(next_hyp, key)
            next_hyp.left = left_column
            next_hyp.right = right_column
            if plan.hold_rows:
                next_hyp.hold_left = plan.row + plan.hold_rows
                next_hyp.hold_right = plan.row + plan.hold_rows
            # After a jump, either foot can lead.
            next_hyp.last_foot = BOTH
            next_hyp.history = ""
            next_hyp.second = plan.second
            next_hyp.steps = hyp.steps + 1
            emit = name
            if plan.count >= 3:
                # A hand adds the arrow nearest to the pair, hit with a bracket.
                extras = [a for a in "LDUR" if a not in name]
                emit = name + self.rng.choice(extras)
            next_hyp.emit = emit
            self._keep(candidates, next_hyp)


def arrows_to_line(arrows: str, hold: bool, roll: bool) -> str:
    """Build a chart row from arrow letters."""
    head = "4" if roll else "2" if hold else "1"
    return "".join(head if letter in arrows else "0" for letter in ARROWS)
