"""What ITGmania 1.2.1 itself defines, for the reading of the game.

The pad and its feet, the weights of ``StepParityCost.h``, the cutoffs of ``TechCounts.cpp``, and the
engine's arithmetic: it computes the seconds of the notes (``TimingData``), every cost and every path total
in C floats, and keeps the first of two paths that cost the same. Many paths cost almost the same, so the
last bit decides which one it keeps: ``engine_seconds`` and ``engine_action_cost`` reproduce that
arithmetic operation by operation (see docs/ANALYSE.md, "Fidélité au jeu, au bit près").

``parity`` builds on this: the search for the cheapest path, our corrections, and the counts.
"""
from __future__ import annotations

import math
import struct
from typing import TYPE_CHECKING, Optional

from .simfile import ROWS_PER_BEAT, Timing

if TYPE_CHECKING:
    from .parity import Row, State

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


_FLOAT32 = struct.Struct("f")


def f32(value: float) -> float:
    """``value`` rounded to a C ``float``, the precision the engine computes its seconds and costs in."""
    return _FLOAT32.unpack(_FLOAT32.pack(value))[0]


def f32_div(a: float, b: float) -> float:
    """``a / b`` in C floats, infinite for a gap of zero as in C rather than an error."""
    if b == 0:
        return math.nan if a == 0 else math.copysign(math.inf, a)
    return f32(a / b)


# The engine's thresholds are float constants: a gap one float step away from one of them must fall on the same side.
F_JACK_THRESHOLD = f32(JACK_THRESHOLD)
F_SLOW_BRACKET_THRESHOLD = f32(SLOW_BRACKET_THRESHOLD)
F_SLOW_FOOTSWITCH_THRESHOLD = f32(SLOW_FOOTSWITCH_THRESHOLD)
F_SLOW_FOOTSWITCH_IGNORE = f32(SLOW_FOOTSWITCH_IGNORE)
F_INVERSE_JACK_THRESHOLD = f32(1.0 / F_JACK_THRESHOLD)
F_JACK_CUTOFF = f32(JACK_CUTOFF)
F_FOOTSWITCH_CUTOFF = f32(FOOTSWITCH_CUTOFF)
F_DOUBLESTEP_CUTOFF = f32(DOUBLESTEP_CUTOFF)

# The game's ``GlobalOffsetSeconds`` shifts the seconds the engine computes, and so their rounding. The song cache
# matches best without it (see docs/ANALYSE.md).
GAME_GLOBAL_OFFSET = 0.0


def column_distance(a: int, b: int) -> float:
    if a == INVALID or b == INVALID:
        return 0.0
    return math.hypot(COLUMNS[a][0] - COLUMNS[b][0], COLUMNS[a][1] - COLUMNS[b][1])


def facing_penalty(value: float) -> float:
    return (-min(value, 0.0)) ** 1.8 * 100.0


def axis_difference(left: int, right: int, axis: int) -> float:
    if left == right:
        return 0.0
    delta = COLUMNS[right][axis] - COLUMNS[left][axis]
    delta /= column_distance(left, right)
    negative = delta <= 0
    delta = delta ** 4
    return -delta if negative else delta


DIST = [[column_distance(a, b) for b in range(N)] for a in range(N)]
FACE_X = [[max(0.0, facing_penalty(axis_difference(a, b, 0))) for b in range(N)] for a in range(N)]
FACE_Y = [[max(0.0, facing_penalty(axis_difference(a, b, 1))) for b in range(N)] for a in range(N)]


def _f_axis_difference(left: int, right: int, axis: int) -> float:
    """``StageLayout::getXDifference`` / ``getYDifference`` in C floats."""
    if left == right:
        return 0.0
    dx = COLUMNS[right][0] - COLUMNS[left][0]
    dy = COLUMNS[right][1] - COLUMNS[left][1]
    delta = f32((dx, dy)[axis] / f32(math.sqrt(dx * dx + dy * dy)))
    negative = delta <= 0
    delta = f32(delta ** 4)  # std::pow(float, int) computes in double
    return -delta if negative else delta


def _f_facing_penalty(value: float) -> float:
    """``facing_penalty`` in C floats: ``pow(base, 1.8)`` computes in double."""
    return max(0.0, f32(math.pow(-min(value, 0.0), 1.8) * 100))


# StageLayout's tables, as the engine stores them, and the facing costs they give.
_F_DIST = [[f32(DIST[a][b]) for b in range(N)] for a in range(N)]
_F_FACING_X = [[f32(_f_facing_penalty(_f_axis_difference(a, b, 0)) * FACING) for b in range(N)] for a in range(N)]
_F_FACING_Y = [[f32(_f_facing_penalty(_f_axis_difference(a, b, 1)) * FACING) for b in range(N)] for a in range(N)]


def bracketable(a: int, b: int) -> bool:
    return DIST[a][b] ** 2 <= 2.0 + 1e-6


def average(a: int, b: int) -> tuple[float, float]:
    if a == INVALID and b == INVALID:
        return (0.0, 0.0)
    if a == INVALID:
        return COLUMNS[b]
    if b == INVALID:
        return COLUMNS[a]
    return ((COLUMNS[a][0] + COLUMNS[b][0]) / 2.0, (COLUMNS[a][1] + COLUMNS[b][1]) / 2.0)


def did_jack(initial: State, result: State, heel: int, toe: int, moved: bool, jumped: bool,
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


_engine_terms_cache: dict[tuple, tuple] = {}
_engine_cost_cache: dict[tuple, float] = {}
ENGINE_COST_CACHE_SIZE = 200_000  # one entry per gap too: the server would otherwise keep every gap of every chart


def _engine_terms(initial: State, result: State, placement: tuple[int, ...], row: Row) -> tuple:
    """The terms of ``StepParityCost::getActionCost`` that don't depend on the time, in its order, as C floats.

    Returns ``(head, bracket_taps, middle, slow_bracket, tail_before, footswitch, tail_after, jack, moves)``:
    ``head`` the mine and hold switch costs, ``bracket_taps`` per foot ``None``, ``False`` for a tap at the
    fixed cost or ``True`` for one divided by the time, ``middle`` the bracket jack and double step costs,
    ``tail_before`` the twisted foot, facing and spin costs, ``tail_after`` the sideswitch and missed footswitch
    costs, ``moves`` the distance of each foot that moved and whether it brackets.
    """
    f = f32
    lh, lt, rh, rt = (result.hitting[foot] for foot in FEET)
    moved_left = result.moved[LEFT_HEEL] or result.moved[LEFT_TOE]
    moved_right = result.moved[RIGHT_HEEL] or result.moved[RIGHT_TOE]
    left_active = (initial.moved[LEFT_HEEL] and not initial.holding[LEFT_HEEL]) or (
        initial.moved[LEFT_TOE] and not initial.holding[LEFT_TOE])
    right_active = (initial.moved[RIGHT_HEEL] and not initial.holding[RIGHT_HEEL]) or (
        initial.moved[RIGHT_TOE] and not initial.holding[RIGHT_TOE])
    did_jump = left_active and right_active
    jacked_left = did_jack(initial, result, lh, lt, moved_left, did_jump, LEFT_HEEL, LEFT_TOE)
    jacked_right = did_jack(initial, result, rh, rt, moved_right, did_jump, RIGHT_HEEL, RIGHT_TOE)

    def add(costs: list[float]) -> float:
        total = 0.0
        for cost in costs:
            total = f(total + cost)
        return total

    # calcMineCost
    mine = MINE if row.mine_mask and any(result.combined[i] != NONE and row.mine_mask & (1 << i) for i in range(N)) else 0
    # calcHoldSwitchCost
    hold_switches = []
    for c in range(N):
        if not row.hold_mask & (1 << c):
            continue
        now, before = result.combined[c], initial.combined[c]
        if (now in (LEFT_HEEL, LEFT_TOE) and before not in (LEFT_HEEL, LEFT_TOE)) or (
                now in (RIGHT_HEEL, RIGHT_TOE) and before not in (RIGHT_HEEL, RIGHT_TOE)):
            previous_foot = initial.where[now]
            hold_switches.append(f(HOLDSWITCH * (1.0 if previous_foot == INVALID else _F_DIST[c][previous_foot])))
    head = add([mine, add(hold_switches)])
    # calcBracketTapCost
    bracket_taps = []
    if row.hold_mask:
        for heel, toe, heel_part, toe_part in ((lh, lt, LEFT_HEEL, LEFT_TOE), (rh, rt, RIGHT_HEEL, RIGHT_TOE)):
            tapped = heel != INVALID and toe != INVALID and (
                bool(row.hold_mask & (1 << heel)) != bool(row.hold_mask & (1 << toe)))
            if tapped:
                bracket_taps.append(initial.moved[heel_part] or initial.moved[toe_part])
    # calcBracketJackCost and calcDoublestepCost
    middle = []
    if moved_left != moved_right and result.holding_mask == 0 and not did_jump:
        bracket_jack = 0.0
        if jacked_left and result.moved[LEFT_HEEL] and result.moved[LEFT_TOE]:
            bracket_jack += BRACKETJACK
        if jacked_right and result.moved[RIGHT_HEEL] and result.moved[RIGHT_TOE]:
            bracket_jack += BRACKETJACK
        doublestepped = ((moved_left and not jacked_left and left_active)
                         or (moved_right and not jacked_right and right_active)) and not row.previous_hold_active
        middle = [bracket_jack, DOUBLESTEP if doublestepped else 0.0]
    slow_bracket = moved_left != moved_right and row.note_count >= 2
    # calcTwistedFootCost
    left_pos, right_pos = average(lh, lt), average(rh, rt)
    twisted = 0.0
    if not right_pos[0] < left_pos[0] and (
            (rh != INVALID and rt != INVALID and COLUMNS[rt][1] < COLUMNS[rh][1])
            or (lh != INVALID and lt != INVALID and COLUMNS[lt][1] < COLUMNS[lh][1])):
        twisted = TWISTED_FOOT
    # calcFacingCosts
    end_lh, end_lt, end_rh, end_rt = (result.where[foot] for foot in FEET)
    end_lt = end_lh if end_lt == INVALID else end_lt
    end_rt = end_rh if end_rt == INVALID else end_rt

    def table(values, a: int, b: int) -> float:
        return 0.0 if a == INVALID or b == INVALID else values[a][b]
    facing = add([table(_F_FACING_X, end_lh, end_rh), table(_F_FACING_X, end_lt, end_rt),
                  table(_F_FACING_Y, end_lh, end_lt), table(_F_FACING_Y, end_rh, end_rt)])
    # calcSpinCosts
    prev_left = average(initial.where[LEFT_HEEL], initial.where[LEFT_TOE])
    prev_right = average(initial.where[RIGHT_HEEL], initial.where[RIGHT_TOE])
    now_left, now_right = average(end_lh, end_lt), average(end_rh, end_rt)
    spin = 0.0
    if now_right[0] < now_left[0] and prev_right[0] < prev_left[0]:
        if now_right[1] < now_left[1] and prev_right[1] > prev_left[1]:
            spin += SPIN
        if now_right[1] > now_left[1] and prev_right[1] < prev_left[1]:
            spin += SPIN
    tail_before = [twisted, facing, spin]
    # calcFootswitchCost: whether there is one, the time decides what it costs
    footswitch = not row.mine_mask and any(
        initial.combined[i] != NONE and placement[i] != NONE and initial.combined[i] != placement[i]
        and initial.combined[i] != OTHER_PART[placement[i]] for i in range(N))
    # calcSideswitchCost and calcMissedFootswitchCost
    sideswitch = 0.0
    for c in SIDE_ARROWS:
        before, now = initial.combined[c], placement[c]
        if before != now and now != NONE and before != NONE and not result.moved[before]:
            sideswitch += SIDESWITCH
    missed = MISSED_FOOTSWITCH if (jacked_left or jacked_right) and row.mine_mask else 0.0
    tail_after = [sideswitch, missed]
    # calcJackCost
    jack = moved_left != moved_right and (jacked_left or jacked_right)
    # calcBigMovementsQuicklyCost
    moves = []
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
        distance = _F_DIST[start][end] if end != INVALID else 0.0
        if distance:
            moves.append((f(distance * DISTANCE), bracketing))
    return head, tuple(bracket_taps), middle, slow_bracket, tail_before, footswitch, tail_after, jack, tuple(moves)


def engine_action_cost(initial: State, result: State, placement: tuple[int, ...], row: Row, elapsed: float) -> float:
    """``StepParityCost::getActionCost``, operation by operation in C floats, for ``elapsed`` a C float too.

    The engine keeps the first of two paths that cost exactly the same, and many cost almost the same: the last
    bit of each cost decides which one it keeps.
    """
    key = (initial.index, result.index, placement, row.hold_mask, row.mine_mask, row.note_count >= 2,
           row.previous_hold_active)
    cached = _engine_cost_cache.get((key, elapsed))
    if cached is not None:
        return cached
    terms = _engine_terms_cache.get(key)
    if terms is None:
        terms = _engine_terms(initial, result, placement, row)
        _engine_terms_cache[key] = terms
    head, bracket_taps, middle, slow_bracket, tail_before, footswitch, tail_after, jack, moves = terms
    f = f32
    cost = head
    if bracket_taps:
        taps = 0.0
        for over_time in bracket_taps:
            taps = f(taps + (f(BRACKETTAP * f32_div(1.0, elapsed)) if over_time else BRACKETTAP))
        cost = f(cost + taps)
    for value in middle:
        cost = f(cost + value)
    if slow_bracket and elapsed > F_SLOW_BRACKET_THRESHOLD:
        cost = f(cost + f(f(elapsed - F_SLOW_BRACKET_THRESHOLD) * SLOW_BRACKET))
    for value in tail_before:
        cost = f(cost + value)
    if footswitch and F_SLOW_FOOTSWITCH_THRESHOLD <= elapsed < F_SLOW_FOOTSWITCH_IGNORE:
        scaled = f(elapsed - F_SLOW_FOOTSWITCH_THRESHOLD)
        cost = f(cost + f(f(scaled / f(F_SLOW_FOOTSWITCH_THRESHOLD + scaled)) * FOOTSWITCH))
    for value in tail_after:
        cost = f(cost + value)
    if jack and elapsed < F_JACK_THRESHOLD:
        cost = f(cost + f(f(f(1.0 / f(F_JACK_THRESHOLD - elapsed)) - F_INVERSE_JACK_THRESHOLD) * JACK))
    if moves:
        movement = 0.0
        for distance, bracketing in moves:
            value = f32_div(distance, elapsed)
            if bracketing:
                value = f(value * 0.2)  # a double constant: the product is computed in double
            movement = f(movement + value)
        cost = f(cost + movement)
    if len(_engine_cost_cache) > ENGINE_COST_CACHE_SIZE:
        _engine_cost_cache.clear()
    _engine_cost_cache[(key, elapsed)] = cost
    return cost


def _lrint(value: float) -> int:
    """C ``lrint``: to the nearest integer, halves to even."""
    return round(value)


def engine_seconds(timing: Timing, note_rows: list[int], global_offset: float = 0.0) -> Optional[list[float]]:
    """The second of each note row as ``TimingData::GetElapsedTimeFromBeat`` computes it in ITGmania 1.2.1,
    in C floats.

    The engine compares the costs of paths that are almost equal, and its rounding decides between them:
    its seconds must be its own to the last bit. ``global_offset`` is the game's ``GlobalOffsetSeconds``,
    which shifts every second and so changes that rounding. ``None`` when the timing has what the game's
    loader rewrites first (negative BPMs or stops), which this doesn't reproduce.
    """
    f = f32
    if any(bpm <= 0 for _, bpm in timing.bpms) or any(s < 0 for _, s in timing.stops + timing.delays):
        return None

    def row_of(beat: float) -> int:
        return _lrint(f(f(beat) * ROWS_PER_BEAT))

    def beat_of(row: int) -> float:
        return f(row / ROWS_PER_BEAT)

    # TimingData keeps one segment per row: the last one written wins.
    def by_row(pairs, convert):
        segments: dict[int, float] = {}
        for beat, value in pairs:
            segments[row_of(beat)] = convert(value)
        return sorted(segments.items())

    bpms = by_row(timing.bpms, lambda bpm: f(f(bpm) / 60.0))   # BPMSegment::SetBPM keeps the BPS
    stops = by_row(timing.stops, f)
    delays = by_row(timing.delays, f)
    warps = by_row(timing.warps, f)                            # (row, length in beats)
    offset = f(timing.offset)
    global_shift = f(global_offset)

    def bpm_at(row: int) -> float:
        """``GetBPMAtRow(row) / 60.0f``: the BPS through ``GetBPM``, which multiplies it back by 60."""
        bps = bpms[0][1]
        for segment_row, value in bpms:
            if segment_row <= row:
                bps = value
            else:
                break
        return f(f(bps * 60.0) / 60.0)

    WARP, WARP_DEST, BPM, STOP, DELAY, MARKER, NOT_FOUND = range(7)

    class Start:
        __slots__ = ("bpm", "warp", "stop", "delay", "last_row", "last_time", "warp_destination", "is_warping")

        def __init__(self) -> None:
            self.bpm = self.warp = self.stop = self.delay = self.last_row = 0
            self.last_time = 0.0
            self.warp_destination = 0.0
            self.is_warping = False

    def find_event(start: Start, marker: Optional[int]) -> tuple[int, int]:
        event_row, event_type = 2 ** 31 - 1, NOT_FOUND
        if start.is_warping and row_of(start.warp_destination) < event_row:
            event_row, event_type = row_of(start.warp_destination), WARP_DEST
        if start.bpm < len(bpms) and bpms[start.bpm][0] < event_row:
            event_row, event_type = bpms[start.bpm][0], BPM
        if start.delay < len(delays) and delays[start.delay][0] < event_row:
            event_row, event_type = delays[start.delay][0], DELAY
        if marker is not None and marker < event_row:
            event_row, event_type = marker, MARKER
        if start.stop < len(stops) and stops[start.stop][0] < event_row:
            event_row, event_type = stops[start.stop][0], STOP
        if start.warp < len(warps) and warps[start.warp][0] < event_row:
            event_row, event_type = warps[start.warp][0], WARP
        return event_row, event_type

    def apply(start: Start, event_row: int, event_type: int, bps: float) -> float:
        if event_type == WARP_DEST:
            start.is_warping = False
        elif event_type == BPM:
            bps = bpms[start.bpm][1]
            start.bpm += 1
        elif event_type == STOP:
            start.last_time = f(start.last_time + stops[start.stop][1])
            start.stop += 1
        elif event_type == DELAY:
            start.last_time = f(start.last_time + delays[start.delay][1])
            start.delay += 1
        elif event_type == WARP:
            start.is_warping = True
            row, length = warps[start.warp]
            warp_sum = f(length + beat_of(row))
            if warp_sum > start.warp_destination:
                start.warp_destination = warp_sum
            start.warp += 1
        start.last_row = event_row
        return bps

    # TimingData::GetElapsedTimeFromBeatNoOffset of ITGmania 1.2.1: every note walks the events from row 0,
    # starting at minus the offset (its lookup tables only ever hold that start). The walks are the same up to
    # each note, so one walk serves the notes in order, each one stopping at its marker.
    start = Start()
    start.last_time = f(-offset - 0.0)  # minus m_fBeat0GroupOffsetInSeconds
    bps = bpm_at(start.last_row)
    seconds = []
    for note_row in sorted(set(note_rows)):
        marker = row_of(beat_of(note_row))
        while True:  # TimingData::GetElapsedTimeInternal
            event_row, event_type = find_event(start, marker)
            step = 0.0 if start.is_warping else f(beat_of(event_row - start.last_row) / bps)
            if event_type == MARKER:
                seconds.append((note_row, f(f(start.last_time + step) - global_shift)))
                break
            start.last_time = f(start.last_time + step)
            bps = apply(start, event_row, event_type, bps)
    by_note_row = dict(seconds)
    return [by_note_row[row] for row in note_rows]


def set_engine_seconds(rows: list[Row], timing: Timing) -> None:
    """Fill ``engine_second``, or round ``second`` to a float where ``engine_seconds`` can't follow the game."""
    seconds = engine_seconds(timing, [row.row for row in rows], GAME_GLOBAL_OFFSET)
    for i, row in enumerate(rows):
        row.engine_second = seconds[i] if seconds is not None else f32(row.second)
