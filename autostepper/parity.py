"""Foot assignment and technique counts, ported from ITGMania.

Faithful Python port of ``StepParityGenerator``, ``StepParityCost`` and
``TechCounts`` from the engine (dance-single layout). The engine finds the
cheapest path through every possible foot state, which tells us which foot hits
each arrow. Crossovers, footswitches, sideswitches, jacks, brackets and
doublesteps are all derived from that path.

Validated against the ``#TECHCOUNTS`` the game writes to its song cache
(see ``tools/validate_parity.py``).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from .simfile import Chart, ROWS_PER_BEAT, Timing

NONE, LEFT_HEEL, LEFT_TOE, RIGHT_HEEL, RIGHT_TOE = 0, 1, 2, 3, 4
FEET = (LEFT_HEEL, LEFT_TOE, RIGHT_HEEL, RIGHT_TOE)
OTHER_PART = (NONE, LEFT_TOE, LEFT_HEEL, RIGHT_TOE, RIGHT_HEEL)
FOOT_MASK = (0, 1, 2, 4, 8)
INVALID = -1

# Weights from StepParityCost.h
DOUBLESTEP = 850.0
BRACKETJACK = 20.0
JACK = 30.0
SLOW_BRACKET = 300.0
TWISTED_FOOT = 100000.0
BRACKETTAP = 400.0
HOLDSWITCH = 55.0
MINE = 10000.0
FOOTSWITCH = 325.0
MISSED_FOOTSWITCH = 500.0
FACING = 2.0
DISTANCE = 6.0
SPIN = 1000.0
SIDESWITCH = 130.0
JACK_THRESHOLD = 0.1
SLOW_BRACKET_THRESHOLD = 0.15
SLOW_FOOTSWITCH_THRESHOLD = 0.2
SLOW_FOOTSWITCH_IGNORE = 0.4

# Cutoffs from TechCounts.cpp
JACK_CUTOFF = 0.176
FOOTSWITCH_CUTOFF = 0.3
DOUBLESTEP_CUTOFF = 0.235

# dance-single: Left, Down, Up, Right
COLUMNS = ((0.0, 1.0), (1.0, 0.0), (1.0, 2.0), (2.0, 1.0))
UP_ARROWS = (2,)
DOWN_ARROWS = (1,)
SIDE_ARROWS = (0, 3)
N = 4


def _distance(a: int, b: int) -> float:
    if a == INVALID or b == INVALID:
        return 0.0
    return math.hypot(COLUMNS[a][0] - COLUMNS[b][0], COLUMNS[a][1] - COLUMNS[b][1])


def _facing_penalty(value: float) -> float:
    return (-min(value, 0.0)) ** 1.8 * 100.0


def _axis_difference(left: int, right: int, axis: int) -> float:
    if left == right:
        return 0.0
    delta = COLUMNS[right][axis] - COLUMNS[left][axis]
    delta /= _distance(left, right)
    negative = delta <= 0
    delta = delta ** 4
    return -delta if negative else delta


_DIST = [[_distance(a, b) for b in range(N)] for a in range(N)]
_FACE_X = [[max(0.0, _facing_penalty(_axis_difference(a, b, 0))) for b in range(N)] for a in range(N)]
_FACE_Y = [[max(0.0, _facing_penalty(_axis_difference(a, b, 1))) for b in range(N)] for a in range(N)]


def _bracketable(a: int, b: int) -> bool:
    return _DIST[a][b] ** 2 <= 2.0 + 1e-6


def _average(a: int, b: int) -> tuple[float, float]:
    if a == INVALID and b == INVALID:
        return (0.0, 0.0)
    if a == INVALID:
        return COLUMNS[b]
    if b == INVALID:
        return COLUMNS[a]
    return ((COLUMNS[a][0] + COLUMNS[b][0]) / 2.0, (COLUMNS[a][1] + COLUMNS[b][1]) / 2.0)


def _permute(mask: int, columns: list[int], column: int) -> list[tuple[int, ...]]:
    if column >= N:
        where = {foot: INVALID for foot in FEET}
        for i, foot in enumerate(columns):
            if foot != NONE:
                where[foot] = i
        for heel, toe in ((LEFT_HEEL, LEFT_TOE), (RIGHT_HEEL, RIGHT_TOE)):
            if where[heel] == INVALID and where[toe] != INVALID:
                return []
            if where[heel] != INVALID and where[toe] != INVALID and not _bracketable(where[heel], where[toe]):
                return []
        return [tuple(columns)]
    if mask & (1 << column):
        found: list[tuple[int, ...]] = []
        for foot in FEET:
            if foot in columns:
                continue
            attempt = list(columns)
            attempt[column] = foot
            found.extend(_permute(mask, attempt, column + 1))
        return found
    return _permute(mask, columns, column + 1)


PERMUTATIONS: dict[int, list[tuple[int, ...]]] = {0: []}
for _mask in range(1, 16):
    _placements = _permute(_mask, [NONE] * N, 0)
    if _placements:
        PERMUTATIONS[_mask] = _placements


class State:
    """A player position after a row. Instances are interned by ``key``."""

    __slots__ = (
        "combined", "moved_mask", "holding_mask", "where", "hitting",
        "moved", "holding", "key", "index",
    )

    def __init__(self) -> None:
        self.combined = (NONE, NONE, NONE, NONE)
        self.moved_mask = 0
        self.holding_mask = 0
        self.where = [INVALID] * 5
        self.hitting = [INVALID] * 5
        self.moved = [False] * 5
        self.holding = [False] * 5
        self.key: tuple = (self.combined, 0, 0)
        self.index = -1


@dataclass
class Row:
    second: float
    beat: float
    row: int
    note_mask: int = 0
    hold_mask: int = 0
    mine_mask: int = 0
    note_count: int = 0          # non-empty notes on this row, lifts included
    previous_hold_active: bool = False
    columns: tuple[int, ...] = (NONE, NONE, NONE, NONE)
    where: list[int] = field(default_factory=lambda: [INVALID] * 5)
    parity_notes: int = 0


# Interning caches shared across charts: the state space is small and finite.
_states: dict[tuple, State] = {}
_state_list: list[State] = []
_result_cache: dict[tuple[int, tuple[int, ...], int], State] = {}
_cost_cache: dict[tuple, tuple[float, float, bool, bool, bool, float]] = {}


def _intern(state: State) -> State:
    existing = _states.get(state.key)
    if existing is not None:
        return existing
    state.index = len(_state_list)
    _states[state.key] = state
    _state_list.append(state)
    return state


_INITIAL = _intern(State())


def _result_state(initial: State, placement: tuple[int, ...], hold_mask: int) -> State:
    cache_key = (initial.index, placement, hold_mask)
    cached = _result_cache.get(cache_key)
    if cached is not None:
        return cached

    result = State()
    moved_mask = holding_mask = 0
    for i in range(N):
        foot = placement[i]
        if foot == NONE:
            continue
        result.hitting[foot] = i
        if not hold_mask & (1 << i):
            result.moved[foot] = True
        elif initial.combined[i] != foot:
            result.moved[foot] = True
    for i in range(N):
        foot = placement[i]
        if foot == NONE:
            continue
        bit = 1 << i
        if hold_mask & bit:
            result.holding[foot] = True
            holding_mask |= FOOT_MASK[foot]
        if not hold_mask & bit or initial.combined[i] != foot:
            moved_mask |= FOOT_MASK[foot]

    combined = [NONE] * N
    for i in range(N):
        if placement[i] != NONE:
            combined[i] = placement[i]
            continue
        previous = initial.combined[i]
        if previous in (LEFT_HEEL, RIGHT_HEEL):
            if not result.moved[previous]:
                combined[i] = previous
        elif previous == LEFT_TOE:
            if not result.moved[LEFT_TOE] and not result.moved[LEFT_HEEL]:
                combined[i] = previous
        elif previous == RIGHT_TOE:
            if not result.moved[RIGHT_TOE] and not result.moved[RIGHT_HEEL]:
                combined[i] = previous
    for i in range(N):
        if combined[i] != NONE:
            result.where[combined[i]] = i

    result.combined = tuple(combined)
    result.moved_mask = moved_mask
    result.holding_mask = holding_mask
    result.key = (result.combined, moved_mask, holding_mask)
    result = _intern(result)
    _result_cache[cache_key] = result
    return result


def _did_jack(initial: State, result: State, heel: int, toe: int, moved: bool, jumped: bool,
              heel_part: int, toe_part: int) -> bool:
    if jumped or not moved:
        return False
    active = (initial.moved[heel_part] and not initial.holding[heel_part]) or (
        initial.moved[toe_part] and not initial.holding[toe_part])
    if heel > INVALID and initial.combined[heel] == heel_part and not result.holding[heel_part] and active:
        return True
    if toe > INVALID and initial.combined[toe] == toe_part and not result.holding[toe_part] and active:
        return True
    return False


def _cost_terms(initial: State, result: State, placement: tuple[int, ...], row: Row):
    """Pre-compute cost pieces that don't depend on elapsed time.

    Returns ``(static, bracket_tap_over_time, slow_bracket, footswitch, jack, distance)``.
    """
    lh, lt, rh, rt = (result.hitting[f] for f in FEET)
    moved_left = result.moved[LEFT_HEEL] or result.moved[LEFT_TOE]
    moved_right = result.moved[RIGHT_HEEL] or result.moved[RIGHT_TOE]
    left_active = (initial.moved[LEFT_HEEL] and not initial.holding[LEFT_HEEL]) or (
        initial.moved[LEFT_TOE] and not initial.holding[LEFT_TOE])
    right_active = (initial.moved[RIGHT_HEEL] and not initial.holding[RIGHT_HEEL]) or (
        initial.moved[RIGHT_TOE] and not initial.holding[RIGHT_TOE])
    did_jump = left_active and right_active
    jacked_left = _did_jack(initial, result, lh, lt, moved_left, did_jump, LEFT_HEEL, LEFT_TOE)
    jacked_right = _did_jack(initial, result, rh, rt, moved_right, did_jump, RIGHT_HEEL, RIGHT_TOE)

    static = 0.0
    tap_over_time = 0.0

    # Mine
    if row.mine_mask:
        for i in range(N):
            if result.combined[i] != NONE and row.mine_mask & (1 << i):
                static += MINE
                break

    # Hold switch
    if row.hold_mask:
        for c in range(N):
            if not row.hold_mask & (1 << c):
                continue
            now, before = result.combined[c], initial.combined[c]
            if (now in (LEFT_HEEL, LEFT_TOE) and before not in (LEFT_HEEL, LEFT_TOE)) or (
                now in (RIGHT_HEEL, RIGHT_TOE) and before not in (RIGHT_HEEL, RIGHT_TOE)
            ):
                previous_foot = initial.where[now]
                static += HOLDSWITCH * (1.0 if previous_foot == INVALID else _DIST[c][previous_foot])

        # Bracket tap
        for heel, toe, heel_part, toe_part in ((lh, lt, LEFT_HEEL, LEFT_TOE), (rh, rt, RIGHT_HEEL, RIGHT_TOE)):
            if heel == INVALID or toe == INVALID:
                continue
            count = 0
            if row.hold_mask & (1 << heel) and not row.hold_mask & (1 << toe):
                count += 1
            if row.hold_mask & (1 << toe) and not row.hold_mask & (1 << heel):
                count += 1
            if count:
                if initial.moved[heel_part] or initial.moved[toe_part]:
                    tap_over_time += BRACKETTAP * count
                else:
                    static += BRACKETTAP * count

    # Bracket jack and doublestep
    if moved_left != moved_right and result.holding_mask == 0 and not did_jump:
        if jacked_left and result.moved[LEFT_HEEL] and result.moved[LEFT_TOE]:
            static += BRACKETJACK
        if jacked_right and result.moved[RIGHT_HEEL] and result.moved[RIGHT_TOE]:
            static += BRACKETJACK
        doublestepped = (moved_left and not jacked_left and left_active) or (
            moved_right and not jacked_right and right_active)
        if doublestepped and not row.previous_hold_active:
            static += DOUBLESTEP

    slow_bracket = moved_left != moved_right and row.note_count >= 2

    # Twisted foot
    left_pos = _average(lh, lt)
    right_pos = _average(rh, rt)
    crossed = right_pos[0] < left_pos[0]
    right_backwards = rh != INVALID and rt != INVALID and COLUMNS[rt][1] < COLUMNS[rh][1]
    left_backwards = lh != INVALID and lt != INVALID and COLUMNS[lt][1] < COLUMNS[lh][1]
    if not crossed and (right_backwards or left_backwards):
        static += TWISTED_FOOT

    # Facing
    end_lh, end_lt, end_rh, end_rt = (result.where[f] for f in FEET)
    if end_lt == INVALID:
        end_lt = end_lh
    if end_rt == INVALID:
        end_rt = end_rh
    if end_lh != INVALID and end_rh != INVALID:
        static += _FACE_X[end_lh][end_rh] * FACING
    if end_lt != INVALID and end_rt != INVALID:
        static += _FACE_X[end_lt][end_rt] * FACING
    if end_lh != INVALID and end_lt != INVALID:
        static += _FACE_Y[end_lh][end_lt] * FACING
    if end_rh != INVALID and end_rt != INVALID:
        static += _FACE_Y[end_rh][end_rt] * FACING

    # Spin
    prev_left = _average(initial.where[LEFT_HEEL], initial.where[LEFT_TOE])
    prev_right = _average(initial.where[RIGHT_HEEL], initial.where[RIGHT_TOE])
    now_left = _average(end_lh, end_lt)
    now_right = _average(end_rh, end_rt)
    if now_right[0] < now_left[0] and prev_right[0] < prev_left[0]:
        if now_right[1] < now_left[1] and prev_right[1] > prev_left[1]:
            static += SPIN
        if now_right[1] > now_left[1] and prev_right[1] < prev_left[1]:
            static += SPIN

    # Footswitch (time dependent, ignored when a mine is nearby)
    footswitch = False
    if not row.mine_mask:
        for i in range(N):
            before, now = initial.combined[i], placement[i]
            if before == NONE or now == NONE:
                continue
            if before != now and before != OTHER_PART[now]:
                footswitch = True
                break

    # Sideswitch
    for c in SIDE_ARROWS:
        before, now = initial.combined[c], placement[c]
        if before != now and now != NONE and before != NONE and not result.moved[before]:
            static += SIDESWITCH

    # Missed footswitch
    if (jacked_left or jacked_right) and row.mine_mask:
        static += MISSED_FOOTSWITCH

    jack = moved_left != moved_right and (jacked_left or jacked_right)

    # Big movements
    distance = 0.0
    for foot in FEET:
        if not result.moved_mask & FOOT_MASK[foot]:
            continue
        start = initial.where[foot]
        if start == INVALID:
            continue
        end = result.hitting[foot]
        other = result.hitting[OTHER_PART[foot]]
        bracketing = other != INVALID
        if bracketing and other == start:
            continue
        # A foot flagged as moved always hits a column here, except when the
        # mask comes from a part with no note, which the engine reads as -1.
        dist = _DIST[start][end] if end != INVALID else 0.0
        distance += dist * DISTANCE * (0.2 if bracketing else 1.0)

    return static, tap_over_time, slow_bracket, footswitch, jack, distance


def _action_cost(initial: State, result: State, placement: tuple[int, ...], row: Row, elapsed: float) -> float:
    key = (initial.index, result.index, placement, row.hold_mask, row.mine_mask,
           row.note_count >= 2, row.previous_hold_active)
    terms = _cost_cache.get(key)
    if terms is None:
        terms = _cost_terms(initial, result, placement, row)
        _cost_cache[key] = terms
    static, tap_over_time, slow_bracket, footswitch, jack, distance = terms
    cost = static
    if elapsed > 0:
        cost += (tap_over_time + distance) / elapsed
    if slow_bracket and elapsed > SLOW_BRACKET_THRESHOLD:
        cost += (elapsed - SLOW_BRACKET_THRESHOLD) * SLOW_BRACKET
    if footswitch and SLOW_FOOTSWITCH_THRESHOLD <= elapsed < SLOW_FOOTSWITCH_IGNORE:
        scaled = elapsed - SLOW_FOOTSWITCH_THRESHOLD
        cost += (scaled / (SLOW_FOOTSWITCH_THRESHOLD + scaled)) * FOOTSWITCH
    if jack and elapsed < JACK_THRESHOLD:
        cost += (1.0 / (JACK_THRESHOLD - elapsed) - 1.0 / JACK_THRESHOLD) * JACK
    return cost


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------
def build_rows(chart: Chart, timing: Timing) -> list[Row]:
    """Group a chart's notes into judged rows, like ``StepParityGenerator::CreateRows``."""
    rows: list[Row] = []
    active: list[Optional[tuple[int, int]]] = [None] * N  # (head row, tail row)
    pending_mines = 0
    hold_tails: dict[tuple[int, int], int] = {}

    ordered = chart.sorted_rows()
    # Resolve hold durations up front.
    open_heads: dict[int, int] = {}
    for row_index, line in ordered:
        for c, ch in enumerate(line[:N]):
            if ch in "24":
                open_heads[c] = row_index
            elif ch == "3" and c in open_heads:
                hold_tails[(open_heads.pop(c), c)] = row_index

    last_second: Optional[float] = None
    current: Optional[Row] = None
    previous_active_end = -1

    def finish(row: Row) -> None:
        rows.append(row)

    for row_index, line in ordered:
        fake_row = timing.is_fake_row(row_index)
        has_note = False
        mine_here = 0
        for c, ch in enumerate(line[:N]):
            if ch == "M":
                mine_here |= 1 << c
            elif ch in "124L" and not fake_row:
                has_note = True
        if not has_note:
            # A mine-only (or tail-only) row attaches to the next row with notes.
            pending_mines |= mine_here
            continue

        second = timing.row_to_sec(row_index)
        beat = row_index / ROWS_PER_BEAT
        if second != last_second:
            if current is not None:
                finish(current)
            current = Row(second=second, beat=beat, row=row_index, mine_mask=pending_mines | mine_here)
            pending_mines = 0
            last_second = second
            for c in range(N):
                if active[c] is not None and row_index > active[c][1]:
                    active[c] = None
        else:
            current.mine_mask |= mine_here

        for c, ch in enumerate(line[:N]):
            if ch in "124L":
                current.note_count += 1
                if ch in "124":
                    current.note_mask |= 1 << c
                if ch in "24":
                    tail = hold_tails.get((row_index, c), row_index)
                    active[c] = (row_index, tail)
        for c in range(N):
            if active[c] is not None and active[c][0] < row_index:
                current.hold_mask |= 1 << c

    if current is not None:
        finish(current)

    # "previous_hold_active": a hold visible on the previous row still extends
    # past it, which the engine reads as forgiving a doublestep.
    tails_by_col: dict[int, list[tuple[int, int]]] = {}
    for (head, c), tail in hold_tails.items():
        tails_by_col.setdefault(c, []).append((head, tail))
    for i in range(1, len(rows)):
        prev = rows[i - 1]
        if not prev.hold_mask:
            continue
        for c in range(N):
            if prev.hold_mask & (1 << c):
                for head, tail in tails_by_col.get(c, ()):
                    if head < prev.row <= tail and tail > prev.row:
                        rows[i].previous_hold_active = True
                        break
    return rows


# ---------------------------------------------------------------------------
# Graph search
# ---------------------------------------------------------------------------
def assign_feet(rows: list[Row]) -> bool:
    """Run the engine's cheapest-path search. Fills ``columns`` and ``where``."""
    if not rows:
        return False
    # Each entry: {state index: (total cost, previous state index)}
    history: list[dict[int, tuple[float, int]]] = []
    previous_nodes: list[tuple[State, float]] = [(_INITIAL, 0.0)]
    previous_second = rows[0].second - 1.0
    placements_of: list[dict[int, tuple[int, ...]]] = []

    for row in rows:
        key = row.note_mask | row.hold_mask
        permutations = PERMUTATIONS.get(key)
        if permutations is None:
            permutations = PERMUTATIONS.get(row.note_mask, [])
        elapsed = row.second - previous_second
        best: dict[int, tuple[float, int]] = {}
        placed: dict[int, tuple[int, ...]] = {}
        for initial, total in previous_nodes:
            for placement in permutations:
                result = _result_state(initial, placement, row.hold_mask)
                candidate = total + _action_cost(initial, result, placement, row, elapsed)
                existing = best.get(result.index)
                if existing is None or candidate < existing[0]:
                    best[result.index] = (candidate, initial.index)
                    placed[result.index] = placement
        if not best:
            return False
        history.append(best)
        placements_of.append(placed)
        previous_nodes = [(_state_list[i], v[0]) for i, v in best.items()]
        previous_second = row.second

    state_index = min(history[-1], key=lambda i: history[-1][i][0])
    for i in range(len(rows) - 1, -1, -1):
        state = _state_list[state_index]
        row = rows[i]
        row.columns = tuple(state.combined)
        row.where = [INVALID] * 5
        count = 0
        for c in range(N):
            if row.note_mask & (1 << c):
                row.where[state.combined[c]] = c
                count += 1
        row.parity_notes = count
        state_index = history[i][state_index][1]
    return True


def _is_footswitch(c: int, current: Row, previous: Row, elapsed: float) -> bool:
    # Only columns with a note on both rows count.
    if not current.note_mask & (1 << c) or not previous.note_mask & (1 << c):
        return False
    now, before = current.columns[c], previous.columns[c]
    if now == NONE or before == NONE:
        return False
    return before != now and OTHER_PART[before] != now and elapsed < FOOTSWITCH_CUTOFF


def tech_counts(rows: list[Row]) -> tuple[dict[str, int], list[list[str]]]:
    """Port of ``TechCounts::CalculateTechCountsFromRows``.

    Returns the totals and, per row, the list of techniques it contains.
    """
    counts = dict.fromkeys(
        ("crossovers", "full_crossovers", "half_crossovers", "footswitches", "up_footswitches",
         "down_footswitches", "sideswitches", "jacks", "brackets", "doublesteps"), 0)
    annotations: list[list[str]] = []
    for i, row in enumerate(rows):
        tech: list[str] = []
        if row.parity_notes >= 2:
            if row.where[LEFT_HEEL] != INVALID and row.where[LEFT_TOE] != INVALID:
                counts["brackets"] += 1
                tech.append("BR")
            if row.where[RIGHT_HEEL] != INVALID and row.where[RIGHT_TOE] != INVALID:
                counts["brackets"] += 1
                tech.append("BR")
        if i == 0:
            annotations.append(tech)
            continue
        previous = rows[i - 1]
        elapsed = row.second - previous.second

        if row.parity_notes == 1 and previous.parity_notes == 1:
            for foot in FEET:
                now, before = row.where[foot], previous.where[foot]
                if now == INVALID or before == INVALID:
                    continue
                if now == before:
                    if elapsed < JACK_CUTOFF:
                        counts["jacks"] += 1
                        tech.append("JK")
                elif elapsed < DOUBLESTEP_CUTOFF:
                    counts["doublesteps"] += 1
                    tech.append("DS")

        for c in UP_ARROWS:
            if _is_footswitch(c, row, previous, elapsed):
                counts["up_footswitches"] += 1
                counts["footswitches"] += 1
                tech.append("FS")
        for c in DOWN_ARROWS:
            if _is_footswitch(c, row, previous, elapsed):
                counts["down_footswitches"] += 1
                counts["footswitches"] += 1
                tech.append("FS")
        for c in SIDE_ARROWS:
            if _is_footswitch(c, row, previous, elapsed):
                counts["sideswitches"] += 1
                tech.append("SS")

        lh, lt, rh, rt = (row.where[f] for f in FEET)
        plh, plt, prh, prt = (previous.where[f] for f in FEET)
        before2 = rows[i - 2] if i > 1 else None
        if rh != INVALID and plh != INVALID and prh == INVALID:
            left_pos = _average(plh, plt)
            right_pos = _average(rh, rt)
            if right_pos[0] < left_pos[0]:
                if before2 is not None:
                    earlier = before2.where[RIGHT_HEEL]
                    if earlier != INVALID and earlier != rh:
                        if COLUMNS[earlier][0] > left_pos[0]:
                            counts["full_crossovers"] += 1
                        else:
                            counts["half_crossovers"] += 1
                        counts["crossovers"] += 1
                        tech.append("XO")
                else:
                    counts["half_crossovers"] += 1
                    counts["crossovers"] += 1
                    tech.append("XO")
        elif lh != INVALID and prh != INVALID and plh == INVALID:
            left_pos = _average(lh, lt)
            right_pos = _average(prh, prt)
            if right_pos[0] < left_pos[0]:
                if before2 is not None:
                    earlier = before2.where[LEFT_HEEL]
                    if earlier != INVALID and earlier != lh:
                        if right_pos[0] > COLUMNS[earlier][0]:
                            counts["full_crossovers"] += 1
                        else:
                            counts["half_crossovers"] += 1
                        counts["crossovers"] += 1
                        tech.append("XO")
                else:
                    counts["half_crossovers"] += 1
                    counts["crossovers"] += 1
                    tech.append("XO")
        annotations.append(tech)
    return counts, annotations


def analyze(chart: Chart, timing: Timing) -> tuple[dict[str, int], list[Row], list[list[str]]]:
    """Return ``(tech counts, rows with feet assigned, per-row annotations)``."""
    rows = build_rows(chart, timing)
    if not assign_feet(rows):
        empty = dict.fromkeys(
            ("crossovers", "full_crossovers", "half_crossovers", "footswitches", "up_footswitches",
             "down_footswitches", "sideswitches", "jacks", "brackets", "doublesteps"), 0)
        return empty, rows, [[] for _ in rows]
    counts, annotations = tech_counts(rows)
    return counts, rows, annotations
