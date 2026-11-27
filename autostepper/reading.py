"""What a chart's reading gives the pad and the robot: the foot on each note, and the steps with no note.

The feet and techniques of a player profile (``parity``, or ``physics``), in the form the interface reads:
the editor's pad and robot (``server``), and the live robot that follows the game (``robot_live``).
"""
from __future__ import annotations

import bisect
from typing import Optional

from . import parity, physics
from .simfile import Chart, Timing


def reading_dict(chart: Chart, timing: Timing, profile: Optional[parity.DoubleStepProfile] = None,
                  as_the_game: bool = False, physical: bool = False, physics_model: str = "v2") -> dict:
    """What depends on the player: the foot on each note, and the techniques that makes.

    ``as_the_game`` is the reading of ITGmania itself, with none of our corrections (the ENGINE profile)."""
    trajectory = None
    if physical:
        counts, rows, annotations, trajectory = physics.analyze(chart, timing, physics_model)
    elif as_the_game:
        counts, rows, annotations = parity.analyze_as_the_game(chart, timing)
    else:
        counts, rows, annotations = parity.analyze(chart, timing, profile=profile)
    feet = {}
    tech_rows = {}
    hold_switches = []
    for row, notes in zip(rows, annotations):
        feet[row.row] = _feet_of(row)
        if notes:
            tech_rows[row.row] = notes
        if row.ghost_tech:
            # The step back onto the hold, which has no note: its chart row, the held arrow, the foot and its techniques.
            held = next(c for c in range(4) if row.hold_mask & (1 << c))
            foot = "l" if row.columns[held] in (parity.LEFT_HEEL, parity.LEFT_TOE) else "r"
            hold_switches.append([row.ghost_row, held, foot, row.ghost_tech])
        for at, col, part, ghost in row.roll_ghosts:
            # A tap on a roll, which has no note either: the foot on it again, or the other one taking it (FS, SS, HS).
            hold_switches.append([at, col, _foot_of_part(part), ghost])
    hold_switches += _bracketed_hold_taps(rows, chart, hold_switches)
    hold_switches.sort(key=lambda step: step[0])
    return {
        **({"physics": trajectory} if physical else {}),
        "tech": {key: counts[key] for key in
                 ("crossovers", "full_crossovers", "half_crossovers", "footswitches", "sideswitches",
                  "kickswitches", "jacks", "brackets", "bracket_taps", "doublesteps", "holdswitches")},
        "feet": feet,
        "tech_rows": tech_rows,
        "hold_switches": hold_switches,
        "holds_let_go": _holds_let_go(rows, chart),
    }


def _bracketed_hold_taps(rows: list[parity.Row], chart: Chart, taps: list[list]) -> list[list]:
    """The same taps on the hold that the foot tapping a roll brackets with it: ``[row, held column, foot, []]``.

    A foot in a bracket on a hold and a roll presses both again at each tap of the roll: at measure 4 of Mermaid Island
    (Tachyon Alpha, Easy 16), Down held and Right rolled by the right foot from 2.75, its taps of Right are shown on
    Down as well."""
    heads: dict[int, int] = {}
    spans = []
    for at in sorted(chart.rows):
        for col, note in enumerate(chart.rows[at][:4]):
            if note in "24":
                heads[col] = (at, note)
            elif note == "3" and col in heads:
                head, kind = heads.pop(col)
                if kind == "2":
                    spans.append((head, at, col))
    starts = [row.row for row in rows]
    shown = []
    for at, col, foot, _ in taps:
        if not foot:
            continue
        before = rows[max(0, bisect.bisect_right(starts, at) - 1)]
        for head, tail, held in spans:
            if (held != col and head < at < tail and parity.bracketable(col, held)
                    and _foot_of_part(before.columns[held]) == foot):
                shown.append([at, held, foot, []])
    return shown


def _foot_of_part(part: int) -> str:
    """l or r for a heel or a toe, empty for no part."""
    return "l" if part in (parity.LEFT_HEEL, parity.LEFT_TOE) else "r" if part in (parity.RIGHT_HEEL, parity.RIGHT_TOE) else ""


def _holds_let_go(rows: list[parity.Row], chart: Chart) -> list[list[int]]:
    """The notes that the foot on a hold plays by letting go of it before its end: ``[row, held column]``, in order.

    A foot tapping beside its hold keeps it, as in a bracket tap. Not in a hold switch (HS): there it lets go of it
    for the note, and the other foot steps back onto the hold a gap later (``hold_switches``), or nobody does, the
    hold ending before (``parity._mark_hold_switches``). On Paradial Resonator (ITL Online 2026), measure 61, Right
    held by the right foot, Up, then Down with the right foot alone, the left foot stepping back onto Right; Down,
    then Up with the left foot alone, Right ending a 16th later. Read on the reading: the held arrow's part of the
    row before is the foot that plays this note, and on this row nobody holds it, or the other foot steps back onto
    it after the note. Not when the other foot takes the hold on the note's row (a footswitch out of a bracket),
    nor on the hold's tail row, where any foot leaves its hold for its next note."""
    tails = {(row, col) for row, line in chart.rows.items() for col, note in enumerate(line[:4]) if note == "3"}
    let_go = []
    for previous, row in zip(rows, rows[1:]):
        for col in range(4):
            foot = _foot_of_part(previous.columns[col])
            if not row.hold_mask & (1 << col) or not foot or (row.row, col) in tails:
                continue
            steps_back = row.ghost_row >= 0 or (row.roll_let_go and col == row.roll_col)
            if not (row.columns[col] == parity.NONE or (steps_back and _foot_of_part(row.columns[col]) != foot)):
                continue
            if any(row.note_mask & (1 << note) and _foot_of_part(row.columns[note]) == foot for note in range(4)):
                let_go.append([row.row, col])
    return let_go


def _feet_of(row: parity.Row) -> str:
    """One character per column: l/r for the foot on a note of this row."""
    return "".join((_foot_of_part(row.columns[column]) or "-") if row.note_mask & (1 << column) else "-"
                   for column in range(4))
