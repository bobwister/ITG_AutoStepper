"""Foot assignment and technique counts, ported from ITGMania.

Python port of ``StepParityGenerator``, ``StepParityCost`` and ``TechCounts``
from the engine (dance-single layout). The engine finds the cheapest path through
every possible foot state, which tells us which foot hits each arrow. Crossovers,
footswitches, sideswitches, jacks, brackets and doublesteps are all derived from
that path. So are kick switches, which the engine doesn't count (``_is_kickswitch``).

``analyze(..., engine=True)`` is the faithful port of ITGmania 1.2.1, validated against the
``#TECHCOUNTS`` the game writes to its song cache (see ``tools/validate_parity.py``).
It reproduces the engine's float arithmetic, which ``itgmania`` holds with everything else the game
defines: many paths cost almost the same, and the last bit decides which one the engine keeps.
The rating model is trained on those numbers.

By default ``analyze`` corrects these errors of the engine's cost model, because
what it answers is "how is this played":

* A bracket is only ever played by the foot on its side: Left+Down and Left+Up
  by the left foot, Up+Right and Down+Right by the right foot. The engine prices
  the crossed version at a few points, so it uses it to rescue a wrong parity.
* After a bracket, the jump on the two other arrows is a bracket of the other foot,
  at any tempo. So is an adjacent jump on the other side that shares an arrow with it,
  as long as that arrow can be a footswitch. The engine charges a sideswitch when that
  foot then goes from its toe to its heel on a side arrow, and its cost for slow
  brackets prefers a jump. The notes that then repeat an Up or Down arrow of a bracket
  alternate, since the other foot is free (``_mark_bracket_runs``).
* In a fast stream, two or three notes in a row on Up or Down keep the feet
  alternating: they are footswitches, unless that would throw the player into a
  crossover. The engine only penalizes such a jack under 0.1 s (16ths above
  150 BPM). Above that the jack is free while the footswitch pays for its
  movement, so it reads every repeat as a jack.

  Sequences of jacks are the exception. A burst on Left or Right is played with
  one foot, and it makes jacks of the runs around it, even across a short silence:
  ``D D D L L L`` is two jacks, whatever the tempo (``_mark_jack_chains``). When
  the walk reaches the burst with the foot of the other side, it is played in
  sideswitches instead, and makes jacks of nothing, as long as a single note brings that
  foot: after a jump, the burst goes to the foot of its side. So is a burst of three notes
  in a chart written for sideswitches, one whose walk already has plenty of them: ``R R R``
  goes ``D G D`` there, unless it is slow (``JA_BPM_MAX``), the next row takes the opposite
  side arrow at its pace, or a pair jacked earlier in the stream set a logic of jacks. In
  such a chart, ``[LU] L [LU]`` with Up held is two brackets around a sideswitch. A sequence
  that opens on a bracket of its first arrow alternates too, since charts almost never ask
  for a jack of a bracket.
* A longer run on Up or Down is decided by the side arrows around it, not the tempo:
  all footswitches when alternating lands right, all jacks when only a jack does. Jacks
  are free for the engine above 0.1 s and footswitches nearly free, so it mixes them to fix
  its parity with a single change of foot, which nobody plays (``_mark_long_runs``). A jump
  next to such a run that holds its arrow is a bracket.
* Other notes than the row itself can make a bracket of a jump (``_mark_wanted_brackets``):
  its opposite jump within footswitch range, a bracket that a rule wants right before it on the same side, or
  a note on another arrow a stream's gap later, which the foot on the jump couldn't reach. Two adjacent jumps in a
  row on the same side arrow, one on Up and one on Down, are jumps when no rule wants brackets: brackets would only
  move one foot from one pair of arrows to the other.
* After a bracket or on one that the notes around it call for, a foot staying on its arrow
  with its other part isn't a double step. The engine reads it as one, so after ``[DR]`` the
  next ``R`` goes to the left foot, but not after ``[UR]``.
* A tap, then a bracket of the same foot on that arrow and another, is a double step whatever
  the parts, the speed or the rules that want the bracket: ``R [DR]`` with the right foot repeats
  a note inside a bracket, which nobody plays when a jump will do. Away from charts written for
  brackets, two opposite jumps in footswitch range after such a tap are plain jumps, both of them
  (``_tapped_by_its_foot``). In a chart written for brackets, they stay brackets, and the walk
  takes turns before them, even through a crossover: ``R [DR]`` becomes ``R`` with the left foot,
  then a BR+SS. A hold head isn't a tap: the foot already stands on the arrow.
* Adjacent jumps between two jumps on Left and Right, with no single note among them, are plain jumps:
  ``[L R] [U R] [L R]`` (``_mark_framed_jumps``). Read on the notes, before the first walk, so that the brackets the
  engine puts there to save a move don't make a chart one written for brackets. Such a chart brackets them still.
* A bracket that takes an arrow from the other foot, only for its foot to play the next note
  too, is a plain jump: ``R [LU] L``. The engine favors it because the foot knocked off its
  arrow has no position, so its next move is free.
* Away from charts written for brackets, an adjacent jump right before or after a jump of both feet that shares an
  arrow with it, in footswitch range, is a plain jump: ``[U R] [D U]``, ``[D U] [L D]``. The foot on the shared arrow
  stays, the other one moves, where a bracket would change feet on that arrow then or a step later
  (``_mark_shared_jumps``). After a jump on Up and Down, a single note on one of them is played by the foot that
  landed there: the jump takes its feet from it (``_land_jumps``). Giving the knocked-off foot its position back
  instead made every footswitch dearer: 7 400 fewer over the library, 85 on DABADABADABADABA alone.
* On quarter notes, Up or Down doesn't change feet: the engine stops charging a slow
  footswitch at 0.4 s. A change of foot on an arrow counts as FS or SS up to that gap.
* Slower than a stream, from 0.15 s to 0.4 s, a repeat on Up or Down is a jack when jacking lands the
  feet right: ``L U U U U D R`` in 8ths at 174 BPM is ``G D D D D G D``. The engine charges neither under
  0.2 s, and mixes them for the distance a footswitch saves (``_mark_slow_runs``). When alternating lands
  right too, a chart written for footswitches leaves it to the costs.
* A foot resting on an arrow lifts for a mine passing there while the other foot plays (``_lift_cost``). The
  engine charges 10 000 for any foot resting on a mined arrow, so it keeps that foot off it by double steps,
  crossovers or footswitches. After a single note of that foot, the lift costs ``LIFTED_MINE``: less than the
  double step a mine would force, more than rearranging the stream around the double step a mine marks where
  taking turns would cross the feet. After a jump it is free. A foot that sat out the row before is asked to take
  the note, a footswitch, unless that note is a side arrow of the other foot's side: it then lifts for free.
* A mine on the row of a jack asks for a switch, as the engine charges it, except for a jack of a side arrow by
  the foot of its side, with no mine on that arrow nor on the empty opposite one, in a single note or a jump,
  no hold on the row: ``L [L R]`` with a mine on Down. Not when the other foot of the jump hits again the arrow it
  held until then. In a chart written for sideswitches, mines keep calling for them: neither exemption holds there.
* From 0.15 s to 0.2 s, a footswitch the engine doesn't charge costs ``STAYING_FOOT``, which only settles ties:
  ``[LD] D [DU]`` keeps the right foot on Down.
* The engine charges no double step when a hold is involved, since the free foot often plays alone under it. But a
  foot that holds an arrow and plays again right after its own step, with its other part or by taking the other
  foot's hold, does make one: ``R``-hold then ``D``-hold goes to the left foot. A foot holding an arrow never takes
  another hold from the other foot (``HELD_HOLDSWITCH``): with four arrows held, each foot brackets two. Nor does a foot
  take the other foot's hold while its other part hits a note: it steps back onto a hold by a step of its own.
* The engine charges a double step the same at any speed: in a stream, under ``FAST_GAP``, its price grows with the
  speed, so that the double step goes where the notes are slower, and a little up to ``FOOTSWITCH_CUTOFF``
  (``TIGHT_DOUBLESTEP``), so that it goes on a quarter rather than an 8th. Nor do the feet swap arrows on the row where
  a hold ends, the holding foot leaving for the arrow of the other one as it comes onto the hold: the first one just
  lets go.
* Up is never hit with a heel, nor Down with a toe: the player's back would be to the screen. In a jump, that is a
  jump with the feet crossed on Up or Down (``BACKWARD_JUMP``), ``[U R]`` with the left foot on Right, which the engine
  prices like any crossed position; crossed on Left and Right, it stays possible. Between two steps, it is a spin,
  which the engine charges 1 000 and the corrected reading never plays (``FORBIDDEN_SPIN``): a style figure of easy
  charts, which a profile for it could allow again.
* In a chart written for brackets, the foot holding a side arrow taps Up or Down with its other part when it's its
  turn: such a tap costs what any bracket does, and a hold switch costs a double step, unless it uncrosses the feet.
  The free foot going to Up or Down right after its own step, which the holding foot could have tapped, pays its move
  twice, and any double step of the free foot there loses a tie with taking turns. When the notes under the hold take
  turns between one arrow beside it and the others up to its end, the free foot playing that arrow pays a full double
  step (``_mark_beside_turns``), and so does the holding foot playing a note on the row where the hold ends, right
  after its turn: it is the free foot's. A part tapping again the arrow it just tapped beside the hold is a jack of that
  part, not a new bracket tap. The part tapping beside the hold rolls back onto it for nothing. A tap that starts a hold
  on the row where the held one ends is the other foot's, unless the tapping part stayed on that arrow since its last
  tap: it starts the hold without moving. Such a tap is
  labelled BT, a bracket tap, apart from the brackets, but not on the row where the hold ends: it is over there, and
  the note is a step like any other. Nor is the other foot then taking that arrow a kick switch, when the foot that
  held it hit a note as it ended: that foot already left it. A part that taps again the arrow it held until then, while its
  other part still holds one, is a jack, which a mine asks to switch: the free foot comes onto it, a kick switch.
* No foot brackets with its toe below its heel, a heel on Up or a toe on Down, even during the search: the engine
  weighs each part on its own, and its check for a twisted foot misses one whenever the right foot hits nothing on the
  row, so a twisted left foot hid jacks from it, and kept brackets the right foot couldn't. Double steps and jacks are
  counted per foot, whichever part hits. A bracket tap right after a jump costs the engine's fixed price: both feet
  just landed, neither taps in a hurry. Nor does a part tapping again the arrow it just tapped: that's a jack of it.
* Under a long hold, two single notes alone in a stream's gap are a pair the feet take turns on: the free foot plays
  the first, the foot on the hold lets go of it for the second, and the free foot steps back onto the hold a gap later,
  a hold switch (HS), labelled on that step back, with a crossover when it lands beyond the other foot. The engine
  lets the free foot play both, a double step it doesn't charge under a hold (``_mark_hold_switches``). When the hold
  ends before the step back, the foot just lets go of it for the note. In a stream, a part hitting again the arrow it
  held, right after its other part tapped beside the hold, is a double step, and so labelled. The free foot's second
  step in a row under the other foot's hold is labelled XO when it crosses the feet, which the game misses.
* A roll is tapped all along, so no foot plays two notes in a row under it: the other foot taps the roll between them,
  a step with no note, and a stream's gap is too short for that (``ROLL_DOUBLESTEP``). The foot on the roll taps it a
  step after each note of the other foot, so it plays a note right after only once the other one has taken the roll
  from it, a footswitch with no note (``_roll_cost``). A roll doesn't force a crossover as a hold does, since it can
  change feet, and pins no foot, so the runs touching it are streams like any other. The taps are placed after the
  search (``_mark_roll_ghosts``) and drawn on the roll: they are steps, so no footswitch, jack or double step is counted
  across them. A roll left longer than a press keeps it (``ROLL_WINDOW``) is tapped again by the foot on it
  (``_keep_rolls_alive``). The engine lets the free foot play every note under a roll, double steps it doesn't
  charge under a hold.
* A foot taking a hold on the row where it ends, with nothing else to do, as the other foot leaves it for a note right
  after its own step, hides that double step from the engine, which sees both feet move. When the take gets the feet
  out of a crossover, it costs that double step (``phantom_take``).
* The engine forgives a double step right after a hold, which leaves the free foot playing alone. Not after a hold over
  a single note of the free foot, over before the next one: the foot that held it has its turn again, and the free foot
  playing twice is a double step, faster than quarters (``hold_turn``). Unless that note is on the arrow of the hold,
  ended within a stream's gap, a kick switch, or on the side arrow opposite it, which the foot that held it would cross
  the pad to reach. In a chain of such holds, the feet take turns as on taps, crossing over where the turns bring them
  (Funk Factory, In The Groove 2, Expert 9). So does a take of a hold that goes on past its row, the foot that just
  started it leaving it to the other one to play the next note across the pad, or onto the arrow the other one left
  (``taken_doublestep``): a hold shorter than a stream's gap is a tap, which its foot leaves a little early.
* Two crossovers in a row can swap the feet, the right one on Left and the left one on Right, which the engine prices
  like any crossed position. The first foot crossed behind the second one if that one stood on Up, in front of it on
  Down, so the second one's leg is in the way of the arrow it left: a note there next is never the first foot's
  (``SWAPPED_SIDES``). Only the other arrow of Up and Down untangles the feet on the next note: any other note keeps
  them swapped, dearer than a double step (``SWAPPED_STANCE``). Unless the second foot crossed onto a hold that goes
  on past that note, and the first one only presses again its own arrow: nothing else could play it, and Up or Down
  untangles the feet on the note after (Funk Factory m20).
* A double step onto the arrow the other foot stands on makes that foot leave it: a kick switch (KS), not a DS. A
  crossover after two notes of the other foot in a row counts from the last step of the crossing foot: the game looks
  two rows back only, and misses it.
* The engine charges a double step the same whatever the way of the foot. Across the pad, Up to Down or Left to Right,
  it is longer than to the arrow next to it: a foot letting go of a hold as it ends to double step across the pad costs
  ``ACROSS_DOUBLESTEP`` more, so that another foot's double step to the next arrow goes first.

That corrected reading is the reference, the one of a player who plays all the technique.
``analyze(..., profile=DoubleStepProfile(...))`` reads the chart for a player who avoids
crossovers and sideswitches at the slower speeds, and jacks some bursts the reference plays in
sideswitches. ``engine=True`` ignores profiles. ``analyze_as_the_game`` is the reading of the
ENGINE profile: the faithful port, counted as the game counts.
"""
from __future__ import annotations

import itertools
import math
import threading
from dataclasses import dataclass, field, replace
from typing import Optional

from .itgmania import (
    # The pad and its feet
    NONE, LEFT_HEEL, LEFT_TOE, RIGHT_HEEL, RIGHT_TOE, FEET, OTHER_PART, FOOT_MASK, INVALID,
    COLUMNS, UP_ARROWS, DOWN_ARROWS, SIDE_ARROWS, N, DIST, FACE_X, FACE_Y, average, bracketable, did_jack,
    # Weights from StepParityCost.h and cutoffs from TechCounts.cpp
    DOUBLESTEP, BRACKETJACK, JACK, SLOW_BRACKET, TWISTED_FOOT, BRACKETTAP, HOLDSWITCH, MINE, FOOTSWITCH,
    MISSED_FOOTSWITCH, FACING, DISTANCE, SPIN, SIDESWITCH, JACK_THRESHOLD, SLOW_BRACKET_THRESHOLD,
    SLOW_FOOTSWITCH_THRESHOLD, SLOW_FOOTSWITCH_IGNORE, JACK_CUTOFF, FOOTSWITCH_CUTOFF, DOUBLESTEP_CUTOFF,
    # The engine's float arithmetic, for the reading of the game
    f32, F_JACK_CUTOFF, F_FOOTSWITCH_CUTOFF, F_DOUBLESTEP_CUTOFF, engine_action_cost, set_engine_seconds,
)
from .simfile import Chart, ROWS_PER_BEAT, Timing

# Not from the engine, measured on the charts tagged KS (see docs/ANALYSE.md). Just under
# 0.4 s, a quarter note at 150 BPM, so that rounding doesn't decide that case.
KICKSWITCH_CUTOFF = 0.39

# Not from the engine either: a player counts a change of foot on an arrow as a footswitch on 8ths and faster
# (dotted 8ths too), not on quarter notes. That is also where the engine stops charging for one.
SWITCH_LABEL_CUTOFF = 0.4

COUNT_KEYS = ("crossovers", "full_crossovers", "half_crossovers", "footswitches", "up_footswitches",
              "down_footswitches", "sideswitches", "kickswitches", "jacks", "brackets", "bracket_taps", "doublesteps",
              "holdswitches")

# Corrections applied on top of the engine's costs (see the module docstring).
FAST_GAP = 0.15             # under this gap a repeat is part of a stream: 16ths above 100 BPM
MAX_RUN = 3                 # longer runs of single notes on one arrow are real jacks
STREAM_JACK = 15.0          # divided by the gap, like the engine's distance cost
FAST_CROSSOVER = 80.0       # keeps a repeat a jack when a footswitch would cross the feet
FAST_JUMP = 60.0            # adjacent arrows in a stream: both feet can't land there in time
SIDE_BURST = 3              # this many notes in a row on Left or Right are played with one foot
SIDESWITCH_CHART = 0.5      # sideswitches per 100 rows in the walk: a chart written for them, so its bursts of three alternate too
CHART_SIDESWITCHES = 3      # and at least this many: in a short chart, one or two don't make a style
FOOTSWITCH_CHART = 0.5      # footswitches under FAST_GAP per 100 rows in the walk: a chart written for them, so its slow repeats may alternate
CHART_FOOTSWITCHES = 3      # and at least this many
BRACKET_CHART = 0.45       # share of the adjacent jumps the walk reads as brackets: a chart written for them, so they are brackets at any speed
CHART_BRACKETS = 8          # and at least this many: a few brackets in a stream don't make a style
JA_BPM_MAX = 120.0          # at this speed or slower, even there a burst of three is a jack: nothing calls for the sideswitches
JACK_SWITCH = 15.0          # divided by the gap: changing feet inside a sequence of jacks
OPPOSITE_BRACKET = 100000.0  # after a bracket, an adjacent jump on the other side is a bracket: no exception
JACK_SILENCE = 0.4          # a shorter silence doesn't interrupt a sequence of jacks
BURST_SWITCH = 300.0        # more than a sideswitch: a burst reached with the wrong foot alternates
CROSSED_START = 1000.0      # more than a double step: nobody starts a chart with crossed feet
CROSSED_BURST = 1000.0      # nor crosses them for a burst that the walk doesn't bring the other foot to
LONG_SILENCE = 1.0          # from this rest on, the feet are free again: see ``_search_feet``
NEW_START_GAP = 1.0         # the time the engine counts before the first row
UNWANTED_BRACKET_SWITCH = 200.0  # a bracket that took an arrow from the other foot, then the same foot again: a jump does it simply
STAYING_FOOT = 1.0           # a slow footswitch the engine doesn't charge: only settles ties, in favor of the foot staying put
CROSSING_LIFT = -1.0         # marks the lift where the switch would cross the feet: free, but for charts written for sideswitches
LIFTED_MINE = 600.0          # a foot lifting for a mine after its step: under a double step, which the mine would otherwise force, but
                            # enough that a double step a mine marks stays cheaper than rearranging the stream around it
HOLD_RELEASE = 0.0          # how close to its tail the foot can leave a hold: on its row only. The game allows 0.32 s, but
                            # that much lets the search escape brackets and jumps (see docs/ANALYSE.md)
HELD_HOLDSWITCH = 100000.0   # a foot holding an arrow can't take another hold from the other foot: never
BACKWARD_JUMP = 100000.0     # a crossed jump on Up or Down, back to the screen: a heel on Up or a toe on Down, never
FORBIDDEN_SPIN = 100000.0    # a spin, the same back to the screen between two steps: a style figure of easy charts, never
ROLL_DOUBLESTEP = 100000.0   # a double step under a roll, which a foot can't play without dropping it: never
SWAPPED_SIDES = 100000.0     # the feet swapping sides in two steps before a note that would pass a leg through the
                             # other one: never
SWAPPED_STANCE = 2 * DOUBLESTEP  # and before a note that keeps them so, not the one that untangles them: dearer than a
                                 # double step, which players take instead down to 16ths at 150 BPM
ACROSS_DOUBLESTEP = 100.0     # a double step across the pad, Up to Down or Left to Right, letting go of a hold: dearer
                             # than one to the next arrow by more than the few dozen points the engine's distances
                             # put between them, less than the crossovers it barely charges would take its place for
TIGHT_DOUBLESTEP = 100.0      # times (FOOTSWITCH_CUTOFF / gap - 1): a double step faster than FOOTSWITCH_CUTOFF, an 8th
                             # above 100 BPM, costs more the less time it has, 50 for an 8th at 150 BPM, where the engine
                             # charges it the same at any speed
ROLL_CROSSOVER = DOUBLESTEP  # the free foot crossing over under a roll, which had the time to change feet instead: as
                             # dear as a double step, the price the engine puts on the turns a crossover keeps
ROLL_SWITCH = DOUBLESTEP     # the foot on a roll tapping beside it the arrow the free foot stands on, which that foot
                             # could play again after a tap of the roll: a bracket tap and a footswitch for nothing
HOLD_TURN_CUTOFF = 0.39      # under a quarter note at 150 BPM: after a hold over a single note of the free foot, the
                             # feet take turns, and that foot playing again is a double step (see _action_cost)
ROLL_TAP = 0.2               # the longest wait from a note to a tap of the roll right after it: a 16th down to 75 BPM
ROLL_WINDOW = 0.35           # seconds a roll lives after a press in ITGmania (TimingWindowSecondsRoll): from a press to
                             # the next one or to its tail, it drops past that
GAP_DECIMALS = 6           # at exactly 150 BPM a 16th lasts 0.09999999999999 s or 0.10000000000001 s: a jack costs a fortune or nothing
PAIR_TOLERANCE = 1e-4       # seconds: two gaps rounded to the microsecond can miss twice a third one by that much

# Player profiles (see ``DoubleStepProfile``).
AVOIDED_TECH = 1000000.0      # above every other cost: this player doesn't do that if there is any other way
OFF_SIDE_DOUBLESTEP = 400.0   # alternating until a side arrow forbids it puts the double step on that arrow, in place of the crossover
SIXTEENTH_BEATS = 0.25        # the note value the speeds of a profile are expressed in
SPEED_DECIMALS = 1            # the gaps are rounded to the microsecond: 16ths at 200 BPM must not read 199.99

SINGLE_NOTE_MASKS = tuple(1 << c for c in range(N))
SWAP_PRESSED_AGAIN = 1 << (N + 1)  # in ``swapped_sides``: the foot keeping the feet swapped pressed its arrow again
SIDE_NOTE_MASKS = tuple(1 << c for c in SIDE_ARROWS)
UP_DOWN_MASKS = (1 << DOWN_ARROWS[0], 1 << UP_ARROWS[0])
# Left and Right, alone or in an adjacent jump, and the foot of their side.
SIDE_FOOT = {0b0001: LEFT_HEEL, 0b0011: LEFT_HEEL, 0b0101: LEFT_HEEL, 0b1000: RIGHT_HEEL, 0b1010: RIGHT_HEEL, 0b1100: RIGHT_HEEL}
OPPOSITE_JUMP = {0b0011: 0b1100, 0b1100: 0b0011, 0b0101: 0b1010, 0b1010: 0b0101}
JUMP_FOOT = {mask: foot for mask, foot in SIDE_FOOT.items() if mask in OPPOSITE_JUMP}
OPPOSITE_SIDE = {SIDE_NOTE_MASKS[0]: SIDE_NOTE_MASKS[1], SIDE_NOTE_MASKS[1]: SIDE_NOTE_MASKS[0]}

def _speed(gap: float) -> float:
    """The BPM at which two notes ``gap`` seconds apart would be 16ths: 16ths at 200 BPM, 32nds at 100 BPM
    and 8ths at 400 BPM are the same speed."""
    return round(60.0 * SIXTEENTH_BEATS / gap, SPEED_DECIMALS)


def _jacks_burst(gap: float, ja_bpm_max: Optional[float]) -> bool:
    """Whether a burst at this pace is slow enough to be a jack rather than two sideswitches."""
    return ja_bpm_max is not None and gap > 0 and _speed(gap) <= ja_bpm_max


@dataclass(frozen=True)
class DoubleStepProfile:
    """A player who plays double steps instead of crossovers and sideswitches at the slower speeds.

    Speeds are those of ``_speed``. The player avoids the technique at ``ds_bpm_min`` and slower, and
    jacks a burst of three that the reference reading plays in two sideswitches at ``ja_bpm_max`` and
    slower. ``None`` is no limit: the technique at any speed, or no burst jacked for its speed.
    """
    ds_bpm_min: Optional[float] = 120.0
    ja_bpm_max: Optional[float] = JA_BPM_MAX

    def avoids(self, gap: float) -> bool:
        """Whether this player avoids the technique on a note ``gap`` seconds after the one before."""
        return self.ds_bpm_min is not None and gap > 0 and _speed(gap) <= self.ds_bpm_min


def _permute(mask: int, columns: list[int], column: int) -> list[tuple[int, ...]]:
    if column >= N:
        where = {foot: INVALID for foot in FEET}
        for i, foot in enumerate(columns):
            if foot != NONE:
                where[foot] = i
        for heel, toe in ((LEFT_HEEL, LEFT_TOE), (RIGHT_HEEL, RIGHT_TOE)):
            if where[heel] == INVALID and where[toe] != INVALID:
                return []
            if where[heel] != INVALID and where[toe] != INVALID and not bracketable(where[heel], where[toe]):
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


def _wrong_side_bracket(placement: tuple[int, ...]) -> bool:
    """True when one foot brackets an arrow of the other foot's side."""
    left_parts = [c for c, foot in enumerate(placement) if foot in (LEFT_HEEL, LEFT_TOE)]
    right_parts = [c for c, foot in enumerate(placement) if foot in (RIGHT_HEEL, RIGHT_TOE)]
    return (len(left_parts) == 2 and 3 in left_parts) or (len(right_parts) == 2 and 0 in right_parts)


def _twisted_foot(placement: tuple[int, ...]) -> bool:
    """True when a foot brackets with its toe below its heel: a heel on Up or a toe on Down."""
    for heel, toe in ((LEFT_HEEL, LEFT_TOE), (RIGHT_HEEL, RIGHT_TOE)):
        if heel in placement and toe in placement and COLUMNS[placement.index(toe)][1] < COLUMNS[placement.index(heel)][1]:
            return True
    return False


ENGINE_PERMUTATIONS: dict[int, list[tuple[int, ...]]] = {0: []}
for _mask in range(1, 16):
    _placements = _permute(_mask, [NONE] * N, 0)
    if _placements:
        ENGINE_PERMUTATIONS[_mask] = _placements

PERMUTATIONS: dict[int, list[tuple[int, ...]]] = {
    _mask: [placement for placement in _placements if not _wrong_side_bracket(placement) and not _twisted_foot(placement)]
    for _mask, _placements in ENGINE_PERMUTATIONS.items()
}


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
    engine_second: float = 0.0   # ``second`` as the engine computes it, in C floats: see ``itgmania.engine_seconds``
    note_mask: int = 0
    hold_mask: int = 0
    release_mask: int = 0        # holds of hold_mask whose tail is close enough for the foot to leave them here
    mine_mask: int = 0
    mine_lines: tuple = ()       # the mines of mine_mask, one mask per chart row they lie on
    head_mask: int = 0           # the notes of note_mask that start a hold or a roll
    note_count: int = 0          # non-empty notes on this row, lifts included
    previous_hold_active: bool = False
    hold_turn: bool = False      # the holds of previous_hold_active covered a single note of the free foot, and the foot
                                 # that held them has its turn again: see build_rows
    columns: tuple[int, ...] = (NONE, NONE, NONE, NONE)
    where: list[int] = field(default_factory=lambda: [INVALID] * 5)
    parity_notes: int = 0
    stream_repeat: bool = False  # repeats the Up or Down arrow of the row before, inside a fast stream
    jack_chain: bool = False     # repeats the arrow of the row before, inside a sequence of jacks
    slow_jack: bool = False      # repeats the Up or Down arrow of the row before in a slow run, which a jack lands right
    side_switch: bool = False    # repeats the arrow of the row before, in a burst reached with the wrong foot
    crossing_foot: int = NONE    # on a hold head: the foot that would cross the feet by jacking onto it
    alternates: bool = False     # repeats an Up or Down arrow with the other foot: after a bracket, or in a long run
    bracket_wanted: bool = False # adjacent jump that the notes around it make a bracket of the foot of its side
    jumps_wanted: bool = False   # adjacent jump next to another one on the same side arrow: both are plain jumps
    shared_jump: bool = False    # adjacent jump next to a jump of both feet sharing an arrow: see _mark_shared_jumps
    shared_after: bool = False   # such a jump right after that jump of both feet
    jump_repeat: bool = False    # single Up or Down right after a jump on Up and Down: the foot that landed there plays it
    stays_on_bracket: bool = False  # note on the Left or Right of the bracket right before it
    repeated_mask: int = 0       # the Up or Down of the single note before, repeated alone or in a jump on Up and Down
    own_side_wanted: bool = False  # first note of a burst on Left or Right that nothing makes the other foot play
    other_foot_wanted: bool = False  # Left or Right under a hold that the foot of its side keeps: see _mark_held_brackets
    after_plain_jump: bool = False  # single note right after an adjacent jump that nothing makes a bracket, nor a mine a footswitch
    after_jump: bool = False     # the row before has notes on two arrows or more
    after_tap: bool = False      # the row before is a single note, neither a hold head nor under a hold
    rest: float = 0.0            # seconds since the last note or hold tail, zero under a hold
    previous_gap: float = 0.0    # seconds from the row before the previous one to the previous one, 0 on the first two
    after_mines: bool = False    # comes after a line of mines on all four arrows
    new_start: bool = False      # the feet are free: first row, single note after a long silence, or row after_mines
    avoids_tech: bool = False    # the player's profile rules out crossovers and sideswitches at this speed
    bracket_style: bool = False  # the chart is written for brackets: see _leans_on_brackets
    walk_read: bool = False      # the walk that decides the chart's style is read: see assign_feet
    mines_lift: bool = False     # a mine beside a jack of a side arrow by its own foot asks for no switch: see _action_cost
    hold_tail: float = math.inf  # when the holds of hold_mask end, in seconds: the earliest of their tails
    head_tail: float = math.inf  # when the holds and rolls of head_mask end, in seconds: the earliest of their tails
    kept_plain: bool = False     # in a chart written for brackets, a plain jump after a shared one: _mark_wanted_brackets
    hold_pair: bool = False      # second note of a pair under a hold, which the feet take turns on: see _mark_hold_switches
    pair_opening: bool = False   # first note of such a pair: the free foot plays it, and the hold stays with its foot
    bracket_turns: bool = False  # on the second note of such a pair: the notes take turns on it and the others up to
                                 # the hold's end, so the foot that brackets it there keeps its hold (_turns_on_a_bracket)
    lone_return: bool = False    # on the second note of such a pair, alone: the note after it is on the first one's arrow
    beside_turn: bool = False    # a note beside a hold whose notes take turns on that arrow and others from its head to
                                 # its end: the holding foot's turn (_mark_beside_turns)
    beside_tail: bool = False    # the row where such a hold ends, after the holding foot's turn: the free foot's turn
    beside_paired: bool = False  # on such a note, when its hold had pairs read as hold switches before (_mark_beside_turns)
    beside_toe: bool = False     # under such a hold: its toe may keep it between the turns (_with_toes_on_holds)
    beside_kept: bool = False    # the tail row of such a hold, after a turn of the foot the walk gave it
    ghost_row: int = -1          # on such a note, the chart row where the other foot steps back onto the hold, a hold
                                 # switch; -1 when the hold ends before, or elsewhere
    ghost_tech: list[str] = field(default_factory=list)  # the techniques of that step back, once it is read: HS, XO
    step_back: tuple = ()        # on the row after such a note: (held arrow, arrow of that note, arrow the free foot left
                                 # to step back), the mines there that the step back explains (see _action_cost)
    roll_col: int = -1           # under a roll, from the row after its head to its tail: its column. -1 elsewhere, and
                                 # where another hold or roll is active too (see _mark_rolls)
    roll_unit: int = 0           # the chart rows from a note to a tap of the roll right after it: a step of its stream
    roll_slot: float = 0.0       # and its seconds
    roll_room_after: bool = False  # a tap of the roll fits after this row, before the next one and the roll's end
    roll_end_col: int = -1       # first row after a roll that went on a step at least past its last note: its column
    roll_end_slot: float = 0.0   # and the step of that roll, in seconds
    twin_roll: tuple = ()        # on the head of a roll that starts while another one goes on, no note under the two
                                 # up to the end of both: (its column, its tail row, the other one's column and tail,
                                 # (column, tail) of any third one going on the same way)
    roll_heads: tuple = ()       # on a row starting rolls: (its column, its tail row) for each
    roll_ghosts: list = field(default_factory=list)  # the taps on the roll around this row, once it is read:
                                                    # (chart row, column, foot as a heel, techniques)
    roll_let_go: bool = False    # the foot on the roll lets go of it for this note, the other one stepping back onto it
    next_mask: int = 0           # the notes of the row after, 0 on the last row
    next_gap: float = math.inf   # seconds to the row after, infinite on the last row
    relay_mask: int = 0          # holds the foot on them may let go of for this note, the other foot taking them
    relay_take: int = 0          # back on the next note, in a bracket with it: see _mark_hold_relays
    next_hold_mask: int = 0      # the holds of the row after: those of hold_mask still held there
    held_past_next: int = 0      # the holds and rolls starting on this row that go on past the row after
    short_hold_mask: int = 0     # the holds of hold_mask shorter than a stream's gap, head to tail


# Interning caches shared across charts: the state space is small and finite.
_states: dict[tuple, State] = {}
_state_list: list[State] = []
_result_cache: dict[tuple[int, tuple[int, ...], int], State] = {}
_cost_cache: dict[tuple, tuple[float, float, bool, bool, bool, float]] = {}
_intern_lock = threading.Lock()  # the server reads charts from several threads, and an index must stay unique


def _intern(state: State) -> State:
    existing = _states.get(state.key)
    if existing is not None:
        return existing
    with _intern_lock:
        existing = _states.get(state.key)
        if existing is not None:
            return existing
        state.index = len(_state_list)
        _state_list.append(state)
        _states[state.key] = state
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


def _opposite_bracket(initial: State, placement: tuple[int, ...], hold_mask: int) -> Optional[tuple[bool, bool]]:
    """On an adjacent jump on the other side of a bracket: whether the other foot brackets it,
    and whether the jump shares an arrow with that bracket.

    None on any other row. Only the notes count: a hold can go on under the jump.
    """
    arrows = [c for c in range(N) if placement[c] != NONE and not hold_mask & (1 << c)]
    if len(arrows) != 2 or not bracketable(*arrows):
        return None
    for heel, toe, other_heel, other_toe, other_side in ((LEFT_HEEL, LEFT_TOE, RIGHT_HEEL, RIGHT_TOE, SIDE_ARROWS[1]),
                                                         (RIGHT_HEEL, RIGHT_TOE, LEFT_HEEL, LEFT_TOE, SIDE_ARROWS[0])):
        if initial.moved[heel] and initial.moved[toe] and other_side in arrows:
            return (all(placement[c] in (other_heel, other_toe) for c in arrows),
                    initial.where[heel] in arrows or initial.where[toe] in arrows)
    return None


def _takes_turns(row: Row, elapsed: float) -> bool:
    """Whether, in a chart written for brackets, the feet take turns on the brackets ``elapsed`` seconds apart.

    The jump that shares an arrow with the bracket before it is then a bracket of the other foot, which takes
    that arrow from the first one: a bracket and a footswitch, even on quarter notes. Not from a long silence
    on, where the feet are free again.
    """
    return row.bracket_style and elapsed < LONG_SILENCE


def _turn_of_brackets(first: Optional[Row], second: Row) -> bool:
    """Whether ``second`` is an adjacent jump sharing an arrow with the one of the other side right before it, which
    the feet take turns on in a chart written for brackets (``_takes_turns``), if ``first`` is read as a bracket.
    """
    return (first is not None and first.note_mask in JUMP_FOOT and second.note_mask in JUMP_FOOT
            and JUMP_FOOT[first.note_mask] != JUMP_FOOT[second.note_mask] and bool(first.note_mask & second.note_mask)
            and _takes_turns(second, _gap(first, second)))


def _one_foot_hits_the_notes(placement: tuple[int, ...], note_mask: int) -> bool:
    """Whether the same foot hits all the notes of the row."""
    feet = {placement[c] in (LEFT_HEEL, LEFT_TOE) for c in range(N) if note_mask & (1 << c)}
    return len(feet) == 1


def _taps_where_it_rests(initial: State, placement: tuple[int, ...], hold_mask: int) -> bool:
    """Whether the foot on a hold taps beside it with its other part, which stood on that arrow already.

    The hold started in a bracket, or that part tapped there last: from Right held under the right heel, the toe that
    rests on Up taps it again. At measure 47 of Godspeed (ITL Online 2026 Unlocks, Challenge 12 FX BT+, 139 BPM), the
    hold of Right starts in a bracket with Up, and under it Left, Up, Down, Up, Down, Up: the feet take turns, the
    right toe tapping Up beside the hold, with no hold switch, kick switch or double step.
    """
    for c in range(N):
        part = placement[c]
        if part == NONE or hold_mask & (1 << c) or initial.where[part] != c:
            continue
        other = OTHER_PART[part]
        if other in placement and hold_mask & (1 << placement.index(other)):
            return True
    return False


def _brackets_opposite_a_hold(placement: tuple[int, ...], hold_mask: int) -> bool:
    """Whether the free foot brackets an adjacent jump opposite a held side arrow."""
    arrows = [c for c in range(N) if placement[c] != NONE and not hold_mask & (1 << c)]
    if len(arrows) != 2 or not bracketable(*arrows):
        return False
    for side, parts, free_parts in ((SIDE_ARROWS[0], (LEFT_HEEL, LEFT_TOE), (RIGHT_HEEL, RIGHT_TOE)),
                                    (SIDE_ARROWS[1], (RIGHT_HEEL, RIGHT_TOE), (LEFT_HEEL, LEFT_TOE))):
        if hold_mask & (1 << side) and placement[side] in parts and all(placement[c] in free_parts for c in arrows):
            return True
    return False


def other_parts_of(heel_part: int) -> tuple[int, int]:
    """The parts of the other foot than the one whose heel is ``heel_part``."""
    return (RIGHT_HEEL, RIGHT_TOE) if heel_part == LEFT_HEEL else (LEFT_HEEL, LEFT_TOE)


def _lift_cost(initial: State, result: State, part: int) -> Optional[float]:
    """What a mine costs the foot of this part, resting on its arrow, when it just lifts: None when it doesn't.

    It holds nothing, the other foot alone plays this row, and the feet are crossed neither before nor after. When
    the foot played the row before, the feet take turns and the mine only asks it to leave the panel after its step,
    for ``LIFTED_MINE``, or for nothing after a jump, where no double step is at stake. When it sat out that row, the mine asks it to take the note instead, a footswitch, unless
    that note is a side arrow of the other foot's side, which it could only reach by crossing the feet: lifting is
    then all there is to do, and costs nothing, except in a chart written for sideswitches, where crossing over is the
    point (``CROSSING_LIFT``, see ``_action_cost``). When taking turns would cross the feet, the mine marks a double
    step (see docs/ANALYSE.md).
    """
    left = part in (LEFT_HEEL, LEFT_TOE)
    feet = (LEFT_HEEL, LEFT_TOE) if left else (RIGHT_HEEL, RIGHT_TOE)
    others = (RIGHT_HEEL, RIGHT_TOE) if left else (LEFT_HEEL, LEFT_TOE)
    if (any(result.moved[f] or result.holding[f] for f in feet) or not any(result.moved[f] for f in others)
            or _crossed(initial) or _crossed(result)):
        return None
    if any(initial.moved[f] and not initial.holding[f] for f in feet):
        # After a jump, both feet played: no double step is at stake, the foot just lifts.
        return 0.0 if any(initial.moved[f] and not initial.holding[f] for f in others) else LIFTED_MINE
    own_side = SIDE_ARROWS[1] if left else SIDE_ARROWS[0]
    return CROSSING_LIFT if any(result.hitting[f] == own_side for f in others) else None


def _cost_terms(initial: State, result: State, placement: tuple[int, ...], row: Row):
    """Pre-compute cost pieces that don't depend on elapsed time.

    Returns ``(static, bracket_tap_over_time, slow_bracket, footswitch, jack, distance,
    entered_crossover, adjacent_jump, same_foot_sideswitches, displaced_spins, opposite_bracket,
    lifted_mine, shares_bracket_arrow, own_side_note, part_swap_doublestep, profile_cost, bracket_foot_again,
    switched_mask, feet_placed, missed_elsewhere, crossing_lift, holding_foot_takes_hold, holding_doublestep,
    crossing_doublestep, free_doublestep, kept_tap_static, kept_tap_over_time, held_jack, hold_switched, rolled,
    backward_jump, real_spins, plain_doublestep, tap_then_bracket)``,
    ``hold_switched`` only when the switch doesn't uncross the feet, ``rolled`` the share of ``distance`` of a part
    rolling onto the hold its other part keeps. ``opposite_bracket`` is None
    away from a jump opposite a bracket, else whether the other foot brackets it (see ``_opposite_bracket``).
    ``feet_placed`` is whether both feet stand somewhere before the row, none of them knocked off its arrow by a
    footswitch. ``kept_tap_static`` and ``kept_tap_over_time`` are the share of the bracket tap costs under holds that go
    on past this row, or that end here under a tap.
    """
    lh, lt, rh, rt = (result.hitting[f] for f in FEET)
    moved_left = result.moved[LEFT_HEEL] or result.moved[LEFT_TOE]
    moved_right = result.moved[RIGHT_HEEL] or result.moved[RIGHT_TOE]
    left_active = (initial.moved[LEFT_HEEL] and not initial.holding[LEFT_HEEL]) or (
        initial.moved[LEFT_TOE] and not initial.holding[LEFT_TOE])
    right_active = (initial.moved[RIGHT_HEEL] and not initial.holding[RIGHT_HEEL]) or (
        initial.moved[RIGHT_TOE] and not initial.holding[RIGHT_TOE])
    did_jump = left_active and right_active
    jacked_left = did_jack(initial, result, lh, lt, moved_left, did_jump, LEFT_HEEL, LEFT_TOE)
    jacked_right = did_jack(initial, result, rh, rt, moved_right, did_jump, RIGHT_HEEL, RIGHT_TOE)

    static = 0.0
    tap_over_time = 0.0

    opposite_bracket, shares_bracket_arrow = _opposite_bracket(initial, placement, row.hold_mask) or (None, False)

    # Mine. The engine also charges it under the foot leaving a bracket, and under a foot that played the row
    # before and stays put while the other one plays this row: both simply lift.
    lifted_mine: Optional[float] = None  # what the mine costs in place of the engine's, when the foot lifts
    crossing_lift = False                # a foot lifts where the switch would cross the feet
    line_lift = False                    # and the other foot leaves an arrow mined on the same row as its own
    if row.mine_mask:
        mined = [i for i in range(N) if result.combined[i] != NONE and row.mine_mask & (1 << i)]
        if mined:
            if opposite_bracket:
                lifted_mine = 0.0
            else:
                lifts = [_lift_cost(initial, result, result.combined[i]) for i in mined]
                if all(cost is not None for cost in lifts):
                    lifted_mine = max(lifts)
                    crossing_lift = CROSSING_LIFT in lifts
                    # A line of mines under both feet, on one row, tells both to go: it singles out neither of them to
                    # cross over (see ``_action_cost``).
                    line_lift = crossing_lift and any(
                        initial.where[f] != INVALID and result.where[f] != initial.where[f]
                        and any(line & (1 << i) and line & (1 << initial.where[f]) for line in row.mine_lines)
                        for i in mined for f in ((RIGHT_HEEL, RIGHT_TOE) if _is_left(result.combined[i])
                                                 else (LEFT_HEEL, LEFT_TOE)))
                else:
                    static += MINE

    # Hold switch
    hold_switched = holding_foot_takes_hold = False
    tail_swap = None  # the feet swapping arrows where a hold ends: (its column, the taker played the row before)
    arrows_swapped = False  # the foot taking a hold left the arrow that the foot giving it goes to
    kept_tap_static = kept_tap_over_time = 0.0  # the part of the bracket taps under a hold the foot keeps
    kept_jack_static = 0.0  # the part of kept_tap_static that a part tapping again its arrow beside the hold makes
    kept_swing_static = kept_swing_over_time = 0.0  # the part of both that a foot swinging from Up to Down makes
    swing_stands = False  # and the free foot stands on the arrow of that note
    if row.hold_mask:
        for c in range(N):
            if not row.hold_mask & (1 << c):
                continue
            now, before = result.combined[c], initial.combined[c]
            if (now in (LEFT_HEEL, LEFT_TOE) and before not in (LEFT_HEEL, LEFT_TOE)) or (
                now in (RIGHT_HEEL, RIGHT_TOE) and before not in (RIGHT_HEEL, RIGHT_TOE)
            ):
                previous_foot = initial.where[now]
                static += HOLDSWITCH * (1.0 if previous_foot == INVALID else DIST[c][previous_foot])
                hold_switched = True
                # The foot taking the hold keeps holding another arrow: it would have to slide onto this one.
                parts = (LEFT_HEEL, LEFT_TOE) if now in (LEFT_HEEL, LEFT_TOE) else (RIGHT_HEEL, RIGHT_TOE)
                holding_foot_takes_hold = holding_foot_takes_hold or any(
                    d != c and row.hold_mask & (1 << d) and result.combined[d] in parts and initial.combined[d] in parts
                    for d in range(N))
                # Nor do the feet swap arrows on the row where the hold ends: the foot holding it leaves for the arrow
                # the other one stood on, which comes onto the hold just as it is over. The first one just lets go.
                others = (RIGHT_HEEL, RIGHT_TOE) if now in (LEFT_HEEL, LEFT_TOE) else (LEFT_HEEL, LEFT_TOE)
                came_from = {initial.where[f] for f in parts} - {INVALID}
                went_to = {result.hitting[f] for f in others} - {INVALID}
                # A roll is the exception: the other foot takes it by a tap before this note (see _action_cost).
                if row.release_mask & (1 << c) and came_from & went_to:
                    tail_swap = (c, any(initial.moved[f] and not initial.holding[f] for f in parts))
                arrows_swapped = arrows_swapped or bool(came_from & went_to)
                # Nor does a foot take the hold while its other part hits a note: it would land on both at once, one of
                # them still pressed by the other foot. A foot steps back onto a hold by a step of its own (a hold
                # switch), not inside a bracket: at measure 55 of Levitation Minneapolis, the right foot hitting Down
                # took Right held by the left one, a bracket tap that hid the switch to come onto Right.
                # Unless nobody holds it any more: the other foot let go of it for the note before (a relay).
                holding_foot_takes_hold = holding_foot_takes_hold or (any(
                    d != c and placement[d] in parts and not row.hold_mask & (1 << d) for d in range(N))
                    and not (row.relay_take & (1 << c) and before == NONE))

        # Bracket tap
        for heel, toe, heel_part, toe_part in ((lh, lt, LEFT_HEEL, LEFT_TOE), (rh, rt, RIGHT_HEEL, RIGHT_TOE)):
            if heel == INVALID or toe == INVALID:
                continue
            count = 0
            retap = False  # the tapping part hits again the arrow it tapped on the row before: it doesn't move
            resting = False  # the tapping part still stands on the arrow it taps, since its last tap there
            if row.hold_mask & (1 << heel) and not row.hold_mask & (1 << toe):
                count += 1
                retap = initial.where[toe_part] == toe and initial.moved[toe_part] and not initial.holding[toe_part]
                resting = initial.where[toe_part] == toe
            if row.hold_mask & (1 << toe) and not row.hold_mask & (1 << heel):
                count += 1
                retap = initial.where[heel_part] == heel and initial.moved[heel_part] and not initial.holding[heel_part]
                resting = initial.where[heel_part] == heel
            if count:
                # Under a hold that goes on past this row, the foot keeps it: on its turn, the tap is a bracket like
                # any other. So is a tap where it ends, but not a new hold, which the other foot takes in turn, unless
                # the tapping part already stands on it: at measure 37 of Temporal Veil, the right toe that tapped Up
                # beside the held Right starts the hold of Up on the row where Right ends, without moving.
                # Nor a part tapping again the arrow it just tapped beside the hold: a jack of that part, the bracket
                # paid on its first tap (Red Hot Chili Samba, ITL Online 2025 Unlocks, m14: Down held by the left foot,
                # Left, Left; ENDYMION, DDR Ace, Hard 18, m102 and m106: Left three times beside Down then Up held by
                # the left foot, the last one where the hold ends). Right after the hold's head, only while the hold
                # goes on, on a row with no head: at measure 43 of Retrograde (Eventual Ascension 5, Hard 11), [U R]
                # with Right held, then Up, the right toe taps it again. Not where the hold ends: the note there is the
                # bracket's own, played again (YARDIE, ITL Online 2025, m13: [L D] with Left held, then Down as Left
                # ends, then Down: a jump, then the right foot on Down), nor a new hold or roll (Mermaid Island, Tachyon
                # Alpha, m3). Only a single note: in a jump, the foot lands with the other one (Waluigi Pinball,
                # Tech-Bit Adventures 5, Challenge 11, m30: [L D R] where Up held by the left foot ends, after its
                # Left). Nor after the second note of a pair under the hold, where the free foot steps back onto it, a
                # hold switch: the foot that tapped beside it let go of it (Paradial Resonator m57).
                turn = not (left_active if heel_part == LEFT_HEEL else right_active)
                tapped = (1 << toe) if row.hold_mask & (1 << heel) else (1 << heel)
                held_on = bool(row.hold_mask & ~row.release_mask & ((1 << heel) | (1 << toe)))
                jack_beside = (not turn and retap and row.note_mask == tapped and not row.step_back
                               and (row.previous_hold_active or held_on and not row.head_mask))
                its_turn = turn or jack_beside
                kept_hold = its_turn and bool(row.hold_mask & ~row.release_mask & ((1 << heel) | (1 << toe))
                                              or not row.head_mask & ((1 << heel) | (1 << toe)) or resting)
                # A foot that crosses from Up to Down or back to tap, pivoting on its hold, keeps no bracket when the
                # free foot has the time to play the note, or stands on its arrow already (see _action_cost).
                swings = any({initial.where[part], tapped.bit_length() - 1} == {UP_ARROWS[0], DOWN_ARROWS[0]}
                             for part in (heel_part, toe_part))
                if swings and any(initial.where[f] == tapped.bit_length() - 1 for f in other_parts_of(heel_part)):
                    swing_stands = True
                # Nor does it start beside it, when the free foot had the time to, a hold that ends before its own: at
                # measure 87 of mathematical good-bye (DDR A3, Hard 17, 182 BPM), Right held by the right foot to beat
                # 4, the left one's hold of Left, then Down held from beat 2.50 to 3: the left foot takes it, no bracket
                # tap. Not a hold ending with the foot's own, which it keeps in a bracket: at measure 155 of Black
                # Dragon (Custom, Challenge 13), Left held by the left foot, Down held to the same tail, a bracket tap.
                # Nor a hold of Left or Right, which the free foot would cross the other one to take: at measure 7 of
                # EMBRYOGLYPH (ITL Online 2024, Challenge 12), Up held by the right foot, Right held by its heel.
                swings = swings or bool(row.head_mask & tapped & (UP_DOWN_MASKS[0] | UP_DOWN_MASKS[1])
                                        and round(row.hold_tail - row.head_tail, GAP_DECIMALS) > 0)
                # Right after its own step, the foot taps in a hurry, as the engine charges it. Not after a jump, where
                # both feet just landed on notes, nor when the part taps again the arrow it just tapped, a jack of
                # that part: 0.29 s after the first tap, the engine charges it 1 389, more than a double step.
                other_parts = (RIGHT_HEEL, RIGHT_TOE) if heel_part == LEFT_HEEL else (LEFT_HEEL, LEFT_TOE)
                landed = row.after_jump and any(initial.moved[f] for f in other_parts)
                if (initial.moved[heel_part] or initial.moved[toe_part]) and not landed and not retap:
                    tap_over_time += BRACKETTAP * count
                    kept_tap_over_time += BRACKETTAP * count if kept_hold else 0.0
                    kept_swing_over_time += BRACKETTAP * count if kept_hold and swings else 0.0
                else:
                    static += BRACKETTAP * count
                    kept_tap_static += BRACKETTAP * count if kept_hold else 0.0
                    kept_jack_static += BRACKETTAP * count if kept_hold and jack_beside else 0.0
                    kept_swing_static += BRACKETTAP * count if kept_hold and swings else 0.0

    # Bracket jack and doublestep
    part_swap_doublestep = False
    off_side_doublestep = False
    plain_doublestep = turn_doublestep = False
    across_doublestep = False  # the double step takes the foot across the pad, Up to Down or Left to Right
    if moved_left != moved_right and result.holding_mask == 0 and not did_jump:
        if jacked_left and result.moved[LEFT_HEEL] and result.moved[LEFT_TOE]:
            static += BRACKETJACK
        if jacked_right and result.moved[RIGHT_HEEL] and result.moved[RIGHT_TOE]:
            static += BRACKETJACK
        doublestepped = (moved_left and not jacked_left and left_active) or (
            moved_right and not jacked_right and right_active)
        # A hold forgives the double step when a foot still holds it. Not when the foot let go of it for the note
        # before, which it plays again now: nobody holds anything any more (see ``_mark_hold_switches``).
        forgiven = bool(row.previous_hold_active and initial.holding_mask)
        # Not either when that hold covered a single note of this foot and is over: the foot that held it has its turn
        # again, and this one plays twice in a row (``row.hold_turn``, see ``_action_cost``).
        turn_doublestep = doublestepped and forgiven and (row.hold_turn or row.beside_tail) and not (
            (lh != INVALID and initial.combined[lh] == LEFT_TOE) or (lt != INVALID and initial.combined[lt] == LEFT_HEEL)
            or (rh != INVALID and initial.combined[rh] == RIGHT_TOE)
            or (rt != INVALID and initial.combined[rt] == RIGHT_HEEL))
        if doublestepped and not forgiven:
            # The engine doesn't see a jack when a foot stays on its arrow with its other part.
            if ((lh != INVALID and initial.combined[lh] == LEFT_TOE) or (lt != INVALID and initial.combined[lt] == LEFT_HEEL)
                    or (rh != INVALID and initial.combined[rh] == RIGHT_TOE)
                    or (rt != INVALID and initial.combined[rt] == RIGHT_HEEL)):
                part_swap_doublestep = True
            else:
                static += DOUBLESTEP
                plain_doublestep = True
                off_side_doublestep = placement[SIDE_ARROWS[0]] == NONE and placement[SIDE_ARROWS[1]] == NONE
                parts = (LEFT_HEEL, LEFT_TOE) if moved_left else (RIGHT_HEEL, RIGHT_TOE)
                starts = [initial.where[f] for f in parts if initial.where[f] != INVALID]
                ends = [result.hitting[f] for f in parts if result.hitting[f] != INVALID]
                # Only from a hold the foot lets go of as it ends: elsewhere, the crossovers the engine barely charges
                # would take the place of such double steps.
                released = any(row.release_mask & (1 << col) and not row.hold_mask & (1 << col)
                               and initial.combined[col] in parts for col in range(N))
                across_doublestep = released and bool(starts and ends) and min(
                    DIST[start][end] for start in starts for end in ends) > math.sqrt(2.0) + 1e-6

    # A foot crossing over to the side arrow of the other side while the other foot has just played the other side
    # arrow: the feet swap sides in two steps. The first foot passed behind this one if this one stood on Up, in front
    # of it if on Down, so it can't reach the arrow this one leaves without its leg going through the other one:
    # ``swapped_sides`` is that arrow, as a mask, with ``1 << N`` set for the swap, and ``SWAP_PRESSED_AGAIN`` when this
    # foot only pressed again the side arrow it stood on (see ``_action_cost``). Not a foot left on a side arrow long
    # before.
    swapped_sides = 0
    if moved_left != moved_right and not did_jump:
        movers, others = ((LEFT_HEEL, LEFT_TOE), (RIGHT_HEEL, RIGHT_TOE)) if moved_left else (
            (RIGHT_HEEL, RIGHT_TOE), (LEFT_HEEL, LEFT_TOE))
        far, near = (SIDE_ARROWS[1], SIDE_ARROWS[0]) if moved_left else (SIDE_ARROWS[0], SIDE_ARROWS[1])
        if (any(result.hitting[f] == far for f in movers)
                and any(initial.moved[f] and initial.where[f] == near and result.combined[near] == f for f in others)):
            started = {initial.where[f] for f in movers if initial.where[f] != INVALID}
            swapped_sides = (1 << N) | sum(1 << c for c in started if c != far) | (
                SWAP_PRESSED_AGAIN if started == {far} else 0)

    # A bracket right after a tap of its foot on one of its arrows, no hold anywhere: ``R [DR]`` with the right foot.
    # The foot repeats its note inside the bracket, which nobody plays when anything else will do: see ``_action_cost``.
    tap_then_bracket = False
    if row.after_tap and moved_left != moved_right and not row.hold_mask and not result.holding_mask:
        parts, others = ((LEFT_HEEL, LEFT_TOE), (RIGHT_HEEL, RIGHT_TOE)) if moved_left else (
            (RIGHT_HEEL, RIGHT_TOE), (LEFT_HEEL, LEFT_TOE))
        tapped = [initial.where[f] for f in parts if initial.moved[f]]
        tap_then_bracket = (result.hitting[parts[0]] != INVALID and result.hitting[parts[1]] != INVALID
                            and len(tapped) == 1 and not any(initial.moved[f] for f in others)
                            and tapped[0] in (result.hitting[parts[0]], result.hitting[parts[1]]))

    # The engine charges no double step when a hold is involved. On a single note, a foot that played the row before
    # and moves again, to the note or onto a hold the other foot leaves, makes one when it holds an arrow that goes on
    # past this row (``holding_doublestep``). When the other foot holds a side arrow and the free one goes to Up or Down,
    # which the holding foot could have tapped in turn, it has half the time taking turns would give it: the length of
    # its move (``crossing_doublestep``) is charged once more, see ``_action_cost``. Any double step of the free foot
    # there loses a tie with taking turns (``free_doublestep``).
    holding_doublestep = free_doublestep = False
    crossing_doublestep = 0.0
    if row.note_count == 1 and not did_jump and (result.holding_mask or row.previous_hold_active):
        kept = row.hold_mask & ~row.release_mask
        for parts, others, jacked, active in (
                ((LEFT_HEEL, LEFT_TOE), (RIGHT_HEEL, RIGHT_TOE), jacked_left, left_active),
                ((RIGHT_HEEL, RIGHT_TOE), (LEFT_HEEL, LEFT_TOE), jacked_right, right_active)):
            # Changing parts on the arrow it holds isn't a move.
            moves = any(placement[c] in parts and (not row.hold_mask & (1 << c) or initial.combined[c] not in parts)
                        for c in range(N))
            if not moves or not active or jacked:
                continue
            if any(result.combined[c] in parts and kept & (1 << c) for c in range(N)):
                holding_doublestep = True
            elif any(result.combined[c] in others and kept & (1 << c) for c in SIDE_ARROWS):
                free_doublestep = True
                starts = [initial.where[f] for f in parts if initial.where[f] != INVALID]
                ends = [result.hitting[f] for f in parts if result.hitting[f] in UP_ARROWS + DOWN_ARROWS]
                if starts and ends:
                    crossing_doublestep = min(DIST[start][end] for start in starts for end in ends)

    slow_bracket = moved_left != moved_right and row.note_count >= 2

    # Twisted foot
    left_pos = average(lh, lt)
    right_pos = average(rh, rt)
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
        static += FACE_X[end_lh][end_rh] * FACING
    if end_lt != INVALID and end_rt != INVALID:
        static += FACE_X[end_lt][end_rt] * FACING
    if end_lh != INVALID and end_lt != INVALID:
        static += FACE_Y[end_lh][end_lt] * FACING
    if end_rh != INVALID and end_rt != INVALID:
        static += FACE_Y[end_rh][end_rt] * FACING

    # Spin. A foot displaced by a footswitch has no position, which the engine reads as the
    # corner (0, 0). That can look like a spin, on one side of the pad only.
    prev_left = average(initial.where[LEFT_HEEL], initial.where[LEFT_TOE])
    prev_right = average(initial.where[RIGHT_HEEL], initial.where[RIGHT_TOE])
    now_left = average(end_lh, end_lt)
    now_right = average(end_rh, end_rt)
    spins = 0
    if now_right[0] < now_left[0] and prev_right[0] < prev_left[0]:
        if now_right[1] < now_left[1] and prev_right[1] > prev_left[1]:
            spins += 1
        if now_right[1] > now_left[1] and prev_right[1] < prev_left[1]:
            spins += 1
    displaced_spins = spins if (0.0, 0.0) in (prev_left, prev_right, now_left, now_right) else 0
    static += (spins - displaced_spins) * SPIN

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
    # The arrows the other foot takes from the one standing there.
    switched_mask = 0
    for c in range(N):
        before, now = initial.combined[c], placement[c]
        if before != NONE and now != NONE and (before in (LEFT_HEEL, LEFT_TOE)) != (now in (LEFT_HEEL, LEFT_TOE)):
            switched_mask |= 1 << c

    # The foot of a bracket that knocked the other foot off its arrow plays again: the switch gained nothing.
    bracket_foot_again = (
        (initial.moved[LEFT_HEEL] and initial.moved[LEFT_TOE] and initial.where[RIGHT_HEEL] == INVALID
         and moved_left and not moved_right)
        or (initial.moved[RIGHT_HEEL] and initial.moved[RIGHT_TOE] and initial.where[LEFT_HEEL] == INVALID
            and moved_right and not moved_left))

    # Sideswitch. The engine also charges the same foot going from its toe to its heel.
    same_foot_sideswitches = 0
    for c in SIDE_ARROWS:
        before, now = initial.combined[c], placement[c]
        if before != now and now != NONE and before != NONE and not result.moved[before]:
            if before == OTHER_PART[now]:
                same_foot_sideswitches += 1
            else:
                static += SIDESWITCH

    # Missed footswitch. A mine with a jack asks the other foot to take the note, unless that would cross the feet:
    # a jack of a side arrow by the foot of its side, with no mine on that arrow, nor on the opposite one while no
    # foot stands there, which calls for the sideswitch. The engine charges it for a mine anywhere. In a jump too: the
    # foot jacking its side arrow alone, ``[L R]`` after ``L`` with a mine on Down, has no reason to switch, unless the
    # other foot hits again the arrow it held until then, a jack a mine asks to switch as well (see ``held_jack``).
    missed_elsewhere = False
    missed_static = False  # charged here, in ``static``
    if (jacked_left or jacked_right) and row.mine_mask:
        alone = not (moved_left and moved_right and any(
            placement[c] != NONE and initial.combined[c] == placement[c] and initial.holding[placement[c]] for c in range(N)))
        for jacked, parts, side, opposite in ((jacked_left, (LEFT_HEEL, LEFT_TOE), SIDE_ARROWS[0], SIDE_ARROWS[1]),
                                              (jacked_right, (RIGHT_HEEL, RIGHT_TOE), SIDE_ARROWS[1], SIDE_ARROWS[0])):
            if jacked and ([c for c in range(N) if placement[c] in parts] != [side] or row.mine_mask & (1 << side)
                           or (row.mine_mask & (1 << opposite) and result.combined[opposite] == NONE)):
                alone = False
        if alone and not row.hold_mask:
            missed_elsewhere = True
        else:
            static += MISSED_FOOTSWITCH
            missed_static = True

    # A part tapping the arrow it held until this row is a jack too, which a mine asks to switch. The engine doesn't
    # see it: that foot was holding, not playing.
    held_jack = bool(row.mine_mask) and row.note_count == 1 and not jacked_left and not jacked_right and any(
        placement[c] != NONE and not row.hold_mask & (1 << c) and initial.combined[c] == placement[c]
        and initial.holding[placement[c]] and result.holding[OTHER_PART[placement[c]]] for c in UP_ARROWS + DOWN_ARROWS)

    # Under a hold, on a single note: the foot hitting it played the row before while the other foot keeps its hold
    # (``free_foot_again``), or it held an arrow the other foot takes from it (``released_for_note``): the hold switch
    # a pair under a hold calls for, where the first is a double step in a stream (see ``_mark_hold_switches``).
    free_foot_again = released_for_note = False
    if row.note_count == 1 and not did_jump and row.hold_mask:
        for parts, others, jacked, active in (
                ((LEFT_HEEL, LEFT_TOE), (RIGHT_HEEL, RIGHT_TOE), jacked_left, left_active),
                ((RIGHT_HEEL, RIGHT_TOE), (LEFT_HEEL, LEFT_TOE), jacked_right, right_active)):
            if not any(placement[c] in parts and row.note_mask & (1 << c) for c in range(N)):
                continue
            taken = [c for c in range(N) if row.hold_mask & (1 << c) and result.combined[c] in others]
            if (active and not jacked and not any(result.holding[f] for f in parts)
                    and any(initial.combined[c] in others for c in taken)):
                free_foot_again = True
            if any(initial.combined[c] in parts for c in taken):
                released_for_note = True

    # A part hitting again the arrow it held until this row, right after its other part tapped beside the hold: the foot
    # plays two notes in a row, a double step in a stream (see ``_action_cost``). The engine sees a jack of that part,
    # which it didn't lift until then.
    held_retap = False
    if row.note_count == 1 and not did_jump:
        for c in range(N):
            part, before = placement[c], initial.combined[c]
            if part == NONE or before == NONE or row.hold_mask & (1 << c):
                continue
            if ((before in (LEFT_HEEL, LEFT_TOE)) == (part in (LEFT_HEEL, LEFT_TOE)) and initial.holding[before]
                    and initial.moved[OTHER_PART[before]] and not initial.holding[OTHER_PART[before]]):
                held_retap = True

    jack = moved_left != moved_right and (jacked_left or jacked_right)
    own_side_note = placement.count(NONE) == N - 1 and (
        placement[SIDE_ARROWS[0]] in (LEFT_HEEL, LEFT_TOE) or placement[SIDE_ARROWS[1]] in (RIGHT_HEEL, RIGHT_TOE))

    # Big movements
    distance = rolled = 0.0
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
        # A part rolling onto the hold its other part keeps doesn't move: the foot never left that arrow. Only in a
        # chart written for brackets, see ``_action_cost``.
        rolling = end != INVALID and row.hold_mask & (1 << end) and initial.where[OTHER_PART[foot]] == end
        # A foot flagged as moved always hits a column here, except when the
        # mask comes from a part with no note, which the engine reads as -1.
        dist = DIST[start][end] if end != INVALID else 0.0
        distance += dist * DISTANCE * (0.2 if bracketing else 1.0)
        if rolling:
            rolled += dist * DISTANCE * (0.2 if bracketing else 1.0)

    # A foot displaced by a footswitch has no position yet, so it can't be crossed.
    # Under a hold the crossover is forced: the alternative is to switch feet on the hold.
    was_crossed = (initial.where[LEFT_HEEL] != INVALID and initial.where[RIGHT_HEEL] != INVALID
                   and prev_right[0] < prev_left[0])
    entered_crossover = (not row.hold_mask and moved_left != moved_right and end_lh != INVALID and end_rh != INVALID
                         and now_right[0] < now_left[0] and not was_crossed)
    # The same under a hold, which a roll doesn't force: its foot can give it to the other one (see _roll_cost).
    crossed_under_hold = (bool(row.hold_mask) and moved_left != moved_right and end_lh != INVALID
                          and end_rh != INVALID and now_right[0] < now_left[0] and not was_crossed)
    # A foot taking a hold on the row where it ends, with no note of its own there, as the foot that held it plays a
    # note right after its own step: nobody needs to hold anything any more, and the take only hides that foot's
    # double step from the engine, which sees both feet move (see _action_cost). Only when it uncrosses the feet.
    # Taking a hold that goes on past this row hides the double step the same way (``taken_doublestep``, see
    # _action_cost): 1 when the foot giving the hold goes to the next arrow, 2 across the pad, from its arrow to the
    # opposite one, 3 when the feet swap arrows, the foot giving the hold going to the arrow the one taking it left. Not
    # from a hold shorter than a stream's gap, which its foot plays as a tap, letting go of it a little early as the game
    # allows: at measure 85 of Go Back (ITL Online 2025 Unlocks, 174 BPM), a 32nd past the next 16th.
    phantom_take = False
    taken_doublestep = 0
    uncrossing = _crossed(initial) and not _crossed(result)
    for c in range(N):
        if not row.hold_mask & (1 << c):
            continue
        now, before = result.combined[c], initial.combined[c]
        if now == NONE or before == NONE or _is_left(now) == _is_left(before):
            continue
        takers = (LEFT_HEEL, LEFT_TOE) if _is_left(now) else (RIGHT_HEEL, RIGHT_TOE)
        leavers = (LEFT_HEEL, LEFT_TOE) if _is_left(before) else (RIGHT_HEEL, RIGHT_TOE)
        notes = [placement[d] for d in range(N) if row.note_mask & (1 << d)]
        if (not any(part in takers for part in notes) and any(part in leavers for part in notes)
                and any(initial.moved[f] and not initial.holding[f] for f in leavers)):
            if row.release_mask & (1 << c):
                phantom_take = phantom_take or uncrossing
                # It hides the double step a hold over a single note no longer forgives (``turn_doublestep``).
                turn_doublestep = turn_doublestep or (row.hold_turn and bool(initial.holding_mask))
            elif not row.short_hold_mask & (1 << c):
                across = any(placement[d] in leavers and row.note_mask & (1 << d) and DIST[c][d] > math.sqrt(2.0) + 1e-6
                             for d in range(N))
                taken_doublestep = max(taken_doublestep, 3 if arrows_swapped else 2 if across else 1)
    adjacent_jump = (not row.hold_mask and lh != INVALID and rh != INVALID and lt == INVALID and rt == INVALID
                     and bracketable(lh, rh))

    # What a profile adds to the costs. A jump leaving a crossover changes the feet on its arrows as much
    # as a crossover or a sideswitch would, and is counted as one. Changing feet on a hold costs more than
    # what it would avoid: it's never a way out, and when a hold really forces a crossover, the crossover
    # is what the player does.
    ends_crossed = end_lh != INVALID and end_rh != INVALID and now_right[0] < now_left[0]
    wrong_side = (placement[SIDE_ARROWS[0]] in (RIGHT_HEEL, RIGHT_TOE)
                  or placement[SIDE_ARROWS[1]] in (LEFT_HEEL, LEFT_TOE))
    side_switched = any(placement[c] != NONE and initial.combined[c] not in (NONE, placement[c], OTHER_PART[placement[c]])
                        for c in SIDE_ARROWS)
    jumped_out = was_crossed and moved_left and moved_right
    # A jump with the feet crossed turns the player's back to the screen: on Up it would land a heel, on Down a toe.
    # [U R] with the left foot on Right and the right one on Up: nobody jumps that way. Crossed on Left and Right, it
    # touches neither, and stays possible.
    note_feet = [(c, placement[c]) for c in range(N) if placement[c] != NONE and not row.hold_mask & (1 << c)]
    left_x = [COLUMNS[c][0] for c, foot in note_feet if foot in (LEFT_HEEL, LEFT_TOE)]
    right_x = [COLUMNS[c][0] for c, foot in note_feet if foot in (RIGHT_HEEL, RIGHT_TOE)]
    backward_jump = (bool(left_x) and bool(right_x) and sum(right_x) / len(right_x) < sum(left_x) / len(left_x)
                     and any(c in UP_ARROWS + DOWN_ARROWS for c, _ in note_feet))
    real_spins = spins - displaced_spins
    profile_cost = (AVOIDED_TECH * int(ends_crossed or wrong_side or side_switched or jumped_out)
                    + OFF_SIDE_DOUBLESTEP * int(off_side_doublestep))

    return (static, tap_over_time, slow_bracket, footswitch, jack, distance, entered_crossover, adjacent_jump,
            same_foot_sideswitches, displaced_spins, opposite_bracket, lifted_mine,
            shares_bracket_arrow, own_side_note, part_swap_doublestep, profile_cost, bracket_foot_again, switched_mask,
            all(initial.where[heel] != INVALID or initial.where[toe] != INVALID
                for heel, toe in ((LEFT_HEEL, LEFT_TOE), (RIGHT_HEEL, RIGHT_TOE))), missed_elsewhere, crossing_lift,
            holding_foot_takes_hold, holding_doublestep, crossing_doublestep, free_doublestep, kept_tap_static,
            kept_tap_over_time, held_jack, hold_switched and not (_crossed(initial) and not _crossed(result)), rolled,
            backward_jump, real_spins, plain_doublestep, tap_then_bracket, hold_switched, free_foot_again,
            released_for_note, held_retap, crossed_under_hold, phantom_take, across_doublestep, swapped_sides,
            missed_static, line_lift, taken_doublestep, turn_doublestep, tail_swap, kept_jack_static,
            kept_swing_static, kept_swing_over_time, swing_stands)


def _holding_foot_brackets(initial: State, row: Row) -> bool:
    """Whether the foot on the hold of ``row`` can tap its note beside it: a bracket on that foot's side of the pad."""
    held, beside = row.hold_mask.bit_length() - 1, row.note_mask.bit_length() - 1
    part = initial.combined[held]
    if part == NONE or not bracketable(held, beside):
        return False
    return (SIDE_ARROWS[0] if _is_left(part) else SIDE_ARROWS[1]) in (held, beside)


def _free_foot_plays(initial: State, placement: tuple[int, ...], row: Row) -> bool:
    """Whether the single note of ``row``, beside a hold, is played by the foot that doesn't hold it."""
    held = row.hold_mask.bit_length() - 1
    holder = initial.combined[held]
    note = row.note_mask.bit_length() - 1
    return holder != NONE and placement[note] != NONE and _is_left(placement[note]) != _is_left(holder)


def _is_left(part: int) -> bool:
    return part in (LEFT_HEEL, LEFT_TOE)


def _roll_cost(initial: State, placement: tuple[int, ...], row: Row, elapsed: float) -> float:
    """What this reading of a row under a roll costs on top of the others: ``ROLL_DOUBLESTEP`` for a double step.

    Under a roll, the steps of the feet take turns, the taps of the roll that have no note included (see
    ``_mark_rolls``). The foot that played the row before is the one that moved without holding, and the foot on the
    roll the one standing on its arrow. When the free foot played it:

    * the free foot plays again once the foot on the roll has tapped it, a stream's gap after (``FAST_GAP``) at least;
    * sooner, the foot on the roll plays: its turn. It taps beside the roll, or lets go of it on its tail row, or for
      the free foot to step back onto it a step after this note, a hold switch;
    * later, when a step of the roll's stream (``roll_slot``) fits twice in the gap, the foot on the roll taps it a step
      after that note, as it does after every note of the free foot: every tap that keeps the roll alive is a step. It
      plays within a double step of that tap (``FOOTSWITCH_CUTOFF``) only once the free foot has taken the roll from
      it, a step before this note: at measure 33 of MIND, the right foot takes the roll from the left one before the
      Left that ends it, and at measure 73 of GOCHA GOCHA Ensemble, a player keeps the Down of beat 3.75 for the free
      foot rather than have the foot on the roll tap it beside its roll, a bracket tap and a footswitch. When the step
      doesn't fit twice, the foot on the roll plays as on its turn: at measure 30 of Hopes And Dreams (Tech-Bit
      Adventures 4, 180 BPM), the left foot on the roll taps Left beside it in 8ths, as the right foot plays Up and
      Right. Nor does it then take the arrow the free foot stands on, which that foot can play again after a tap of the
      roll (``ROLL_SWITCH``).

    When the foot on the roll played it, its head or a tap beside it, that foot plays again within a double step only
    once the other one has taken the roll, a stream's gap after at least. Letting go of the roll on its tail row for
    the note drops nothing: it is a double step like any other, which the other costs settle, as in the rolls of 12ths
    at measure 131 of Neon Angel (VIP) (Wister MEGAPACK 2, 174 BPM). Slower, a foot playing twice is no double step, and
    nothing is asked. A crossover of the free foot under a roll costs ``ROLL_CROSSOVER`` on top (see ``_action_cost``):
    unlike a hold, a roll doesn't force it, since it can change feet, as long as there is the time for that, a stream's
    gap. At measure 33 of MIND, the Left that ends the roll is the left foot's. In the rolls of 12ths of measure 118 of
    tau (extended) (ITL Online 2026, 155 BPM), each ending on the next note, the crossovers stay.
    """
    c = row.roll_col
    played_left = any(initial.moved[f] and not initial.holding[f] for f in (LEFT_HEEL, LEFT_TOE))
    played_right = any(initial.moved[f] and not initial.holding[f] for f in (RIGHT_HEEL, RIGHT_TOE))
    hitting = {_is_left(placement[col]) for col in range(N) if row.note_mask & (1 << col)}
    before = initial.combined[c]
    if played_left == played_right or len(hitting) != 1 or before == NONE:
        # A jump before or now, or nobody on the roll: nothing to take turns from.
        return 0.0
    left = hitting.pop()
    holder = _is_left(placement[c]) if row.hold_mask & (1 << c) else None  # None: it lets go of it on its tail row
    room = elapsed >= FAST_GAP
    if played_left != _is_left(before):
        # The free foot played the row before.
        if left == played_left:
            return 0.0 if room else ROLL_DOUBLESTEP
        if _steps(row, elapsed) >= 2:
            # The foot on the roll taps it a step after that note. Within a double step of that tap, it plays only once
            # the free foot has taken the roll, a step before this note.
            if elapsed - row.roll_slot < FOOTSWITCH_CUTOFF:
                return 0.0 if holder == played_left and _steps(row, elapsed) >= 3 else ROLL_DOUBLESTEP
        elif not (holder in (None, left) or (holder == played_left and row.roll_room_after)):
            # Its turn: it taps beside the roll, lets go of it on its tail row, or for the free foot to step back.
            return ROLL_DOUBLESTEP
        taken = any(row.note_mask & (1 << col) and initial.combined[col] != NONE
                    and _is_left(initial.combined[col]) == played_left for col in range(N))
        return ROLL_SWITCH if room and taken and holder != played_left else 0.0
    # The foot on the roll played it. Letting go of the roll as it ends drops nothing: a double step like any other.
    # The other foot taking it on that row with no time for a tap before only hides that double step.
    if left != played_left or elapsed >= FOOTSWITCH_CUTOFF or holder is None:
        return 0.0
    return 0.0 if room and holder != left else ROLL_DOUBLESTEP


def _steps(row: Row, gap: float) -> float:
    """How many steps of the roll's stream (``roll_slot``) a gap of ``gap`` seconds holds."""
    return gap / row.roll_slot + PAIR_TOLERANCE if row.roll_slot > 0 else 0.0


def _tap_after(row: Row, gap: float) -> float:
    """How long after a note the foot on the roll taps it, before a note ``gap`` seconds later: a step of the roll's
    stream, or halfway when the step doesn't fit."""
    return row.roll_slot if _steps(row, gap) >= 2 else gap / 2




def _action_cost(initial: State, result: State, placement: tuple[int, ...], row: Row, elapsed: float,
                 engine: bool = False) -> float:
    key = (initial.index, result.index, placement, row.note_mask, row.hold_mask, row.mine_mask,
           round(row.hold_tail - row.head_tail, GAP_DECIMALS) > 0,
           row.note_count, row.previous_hold_active, row.hold_turn, row.beside_tail, bool(row.step_back), row.next_mask, row.short_hold_mask, row.release_mask, row.head_mask, row.after_jump, row.after_tap,
           row.mine_lines)
    terms = _cost_cache.get(key)
    if terms is None:
        terms = _cost_terms(initial, result, placement, row)
        _cost_cache[key] = terms
    (static, tap_over_time, slow_bracket, footswitch, jack, distance, entered_crossover, adjacent_jump,
     same_foot_sideswitches, displaced_spins, opposite_bracket, lifted_mine, shares_bracket_arrow,
     own_side_note, part_swap_doublestep, profile_cost, bracket_foot_again, switched_mask, feet_placed,
     missed_elsewhere, crossing_lift, holding_foot_takes_hold, holding_doublestep, crossing_doublestep, free_doublestep,
     kept_tap_static, kept_tap_over_time, held_jack, hold_switched, rolled, backward_jump, real_spins,
     plain_doublestep, tap_then_bracket, any_hold_switch, free_foot_again, released_for_note, held_retap,
     crossed_under_hold, phantom_take, across_doublestep, swapped_sides, missed_static, line_lift,
     taken_doublestep, turn_doublestep, tail_swap, kept_jack_static, kept_swing_static, kept_swing_over_time,
     swing_stands) = terms
    # A shared arrow makes it a bracket and a footswitch, which only exists under the cutoff, except in a
    # chart written for brackets, where the feet take turns on them at any speed.
    opposite_rule = opposite_bracket is not None and (
        not shares_bracket_arrow or elapsed < FOOTSWITCH_CUTOFF or _takes_turns(row, elapsed))
    # The hold switch that a pair under a hold calls for: the foot holding it plays the note, the other one steps back
    # onto the hold (see ``_mark_hold_switches``). Neither a profile nor a chart written for brackets avoids it. Nor do
    # they avoid a roll changing feet: that is how the feet take turns under it (see ``_roll_cost``).
    wanted_switch = not engine and ((row.ghost_row >= 0 and released_for_note
                                     and not (row.lone_return and _holding_foot_brackets(initial, row)))
                                    or row.roll_col >= 0)
    cost = static
    if not engine and row.roll_col >= 0:
        cost += _roll_cost(initial, placement, row, elapsed)
        if crossed_under_hold and elapsed >= FAST_GAP:
            # With time for the roll to change feet first: forced, as under a hold, only without it.
            cost += ROLL_CROSSOVER
    if (phantom_take and not engine and elapsed < FOOTSWITCH_CUTOFF
            and not (row.roll_col >= 0 and row.release_mask & (1 << row.roll_col))):
        # The double step that a take on the hold's last row hides, as the label shows it, when the take is a way out of
        # a crossover, which it would make free. At measure 47 of Transfer Orbit (Maxx Simz #3, 132 BPM), the search
        # crossed the feet on four notes in a row, then got out that way. Elsewhere in a chain of holds in 8ths, the
        # take stands for a double step the other way out of which is a crossover, under a hold where the engine charges
        # none: at measure 57 of Truth Be Known (Wister MEGAPACK), charging it read crossovers instead. A roll's own
        # rules settle a take of it (see _roll_cost).
        cost += DOUBLESTEP
    if taken_doublestep and not engine and row.roll_col < 0 and (elapsed < HOLD_TURN_CUTOFF or taken_doublestep == 3):
        # The same take of a hold that goes on: the foot that just started it leaves it to the other one, only to play
        # the next note too. At measure 20 of Funk Factory (In The Groove 2, Expert 9, 130 BPM), the left foot on the head
        # of Up, the right one taking that hold as the left one goes to Down: a double step, with a hold switch. Not on
        # quarter notes, where a crossover would take its place (Hands Up, In The Groove 3, Easy 4, 150 BPM), unless the
        # feet swap arrows: at measure 23 of Funk Factory, the left foot leaving Right for the hold of Down as the right
        # one goes to Right, rather than press Right again.
        cost += DOUBLESTEP
    if row.avoids_tech:
        cost += profile_cost + 2 * AVOIDED_TECH * int(any_hold_switch and not wanted_switch)
    if not engine and row.hold_pair and elapsed > 0:
        # The free foot playing both notes of a pair under a hold: a double step in a stream.
        if free_foot_again:
            cost += DOUBLESTEP * FAST_GAP / elapsed
    if not engine and row.pair_opening and any_hold_switch and not wanted_switch:
        # On the first note of the pair, the hold stays with its foot: the switch comes with the second one. Taking the
        # hold earlier, with a bracket of the free foot on that note, would only put the double step after the pair.
        cost += OPPOSITE_BRACKET
    if held_retap and not engine and 0 < elapsed < FAST_GAP:
        # In a stream, the foot has no time to hit again the arrow it held, right after tapping beside it: a double
        # step. Slower, its other part simply stays on that arrow, as after a bracket.
        cost += DOUBLESTEP * FAST_GAP / elapsed
    if not engine:
        if holding_foot_takes_hold:
            cost += HELD_HOLDSWITCH
        if row.relay_take and any(row.relay_take & (1 << c) and initial.combined[c] == NONE
                                  and OTHER_PART[placement[c]] not in placement for c in range(N)):
            # A hold let go of for the note before is taken back in a bracket with this note, by the other foot, or
            # never: alone, the foot would leave its hold only to double step (ELEVATOR OPERATOR, kiwi, m29).
            cost += HELD_HOLDSWITCH
        elif tail_swap is not None:
            # On a roll, the feet don't swap arrows as it ends when the foot taking it played the note before, alone and
            # holding nothing: the foot on the roll taps it a step after that note, and the other one takes it a step
            # before this one, by a tap of its own (as _mark_roll_ghosts places them), when there is the time for both
            # and the foot on the roll plays this note within a double step of its tap (see _roll_cost). At measure 49
            # of MIND (Maxx Simz #3, Challenge 12, 125 BPM), Up rolled to the [D R] of beat 3.50, which the right foot
            # brackets: the left foot, which bracketed [L D] at 2.75, takes the roll at 3.25, after a tap of the right
            # foot at 3.00. Not after two rolls started at once, where the taps take turns between them, nor slower,
            # where the free foot plays the note itself: at measure 240 of Soldiers of The Wasteland (Dragonforce, 200
            # BPM), two beats after the left foot's Down, the right foot keeps Right rolled to its end.
            column, played_before = tail_swap
            if (column != row.roll_col or not played_before or elapsed < 1.5 * FAST_GAP
                    or elapsed - row.roll_slot >= FOOTSWITCH_CUTOFF):
                cost += HELD_HOLDSWITCH
        if backward_jump:
            cost += BACKWARD_JUMP
        cost += real_spins * (FORBIDDEN_SPIN - SPIN)
        if held_jack:
            cost += MISSED_FOOTSWITCH
        if holding_doublestep and not wanted_switch:
            # Not the free foot stepping back onto the hold: it does so a gap after the note, a step of its own.
            cost += DOUBLESTEP
        if row.bracket_style:
            # A chart written for brackets brackets under its holds too: the foot holding a side arrow taps Up or Down
            # with its other part when it's its turn, at the cost of any bracket, rather than leave the free foot to
            # cross the pad from one to the other, or give its hold to the other foot, unless that uncrosses the feet.
            # The part it taps with rolls back onto the hold for nothing: the foot never left it. Not on a pair under a
            # hold, which the feet take turns on through the hold: there a tap beside it costs what the engine says.
            # Unless that part never left the arrow it taps, and the notes take turns on it up to the hold's end: the
            # foot is a bracket there already, and keeps it.
            # Nor on the take of a hold the other foot let go of for the note before (``_mark_hold_relays``): the foot
            # brackets that hold with this note, its turn, and no double step hides behind that hold switch.
            relay = any(row.relay_take & (1 << c) and initial.combined[c] == NONE and placement[c] != NONE
                        for c in range(N))
            pair = row.hold_pair and not relay and not (
                row.bracket_turns and _taps_where_it_rests(initial, placement, row.hold_mask))
            cost += (DOUBLESTEP * int(hold_switched and not wanted_switch and not relay) + STAYING_FOOT * int(free_doublestep)
                     - (0.0 if pair else kept_tap_static))
            if not pair and elapsed < FAST_GAP:
                # A jack of the tapping part in a stream is no bracket kept: it pays as any tap (SMD, Hard-Boiled Eggs 2).
                cost += kept_jack_static
            if not pair and (elapsed >= FOOTSWITCH_CUTOFF
                             or (swing_stands and elapsed >= FAST_GAP
                                 and (row.previous_gap >= FOOTSWITCH_CUTOFF or row.note_mask not in SINGLE_NOTE_MASKS))):
                # Nor is a foot swinging from Up to Down or back on its hold, when the free foot had the time to play
                # the note: at measure 156 of Black Dragon (Custom, Challenge 13), Right held by the right heel, its
                # toe on Up, then Down a quarter note after the left foot's Left. The left foot plays it, a double step
                # on quarter notes, rather than the right foot going from a bracket on Up and Right to one on Down and
                # Right without letting go of the hold. In 8ths, the holding foot taps it (Godspeed m19), unless the
                # free foot stands on that arrow, having come onto it slower than a footswitch: it plays it again
                # (Black Dragon m156 4.50). Not in a run where the feet take turns: at measures 78 and 79 of Matt
                # Silver (Jorts Remix) (High Chance of Stamtech, Easy 10, 146 BPM), 8ths under Right held by the right
                # heel, its toe taps Up, Down and Up at its turns, the left foot Down and Left at its own: no double step.
                # A jump is the free foot's still, a bracket of its arrows (SOLAR ECLIPSE, ITL Online 2026 Unlocks,
                # Challenge 13, m69: [L D] where Right held by the right heel ends, its toe on Up, after Down).
                cost += kept_swing_static
                tap_over_time += kept_swing_over_time
            if free_doublestep and row.beside_turn:
                # The holding foot's turn beside its hold: the free foot playing it double steps (_mark_beside_turns).
                cost += DOUBLESTEP
            tap_over_time -= (0.0 if pair else kept_tap_over_time) - DISTANCE * crossing_doublestep + rolled
        elif row.beside_paired and _free_foot_plays(initial, placement, row):
            # Elsewhere too, whatever arrow the foot holds: at measure 25 of Clumsy Communication (ITG Tag Tournament
            # 2024, Challenge 10), Down held by the right foot from its head on Left's tail, Left, Right, Up, Right,
            # Left, Right: the right toe taps each Right beside the hold (BT), the left foot plays the rest. Only on
            # the holds the walk gives to the foot that brackets that arrow (see ``_mark_beside_holders``).
            cost += DOUBLESTEP
    if tap_then_bracket and not engine:
        # A tap, then a bracket of the same foot on that arrow and another: a double step, whatever the parts, the speed
        # or the rules that want the bracket. Repeating a note inside a bracket is much harder than a jump, or than
        # taking turns earlier, even through a crossover.
        cost += DOUBLESTEP
    elif part_swap_doublestep:
        if engine or not (row.bracket_wanted or row.stays_on_bracket):
            cost += DOUBLESTEP
        elif row.bracket_wanted:
            cost += BRACKETJACK
    if not engine and initial is _INITIAL and (
        placement[SIDE_ARROWS[0]] in (RIGHT_HEEL, RIGHT_TOE) or placement[SIDE_ARROWS[1]] in (LEFT_HEEL, LEFT_TOE)
    ):
        cost += CROSSED_START
    if engine:
        cost += same_foot_sideswitches * SIDESWITCH + displaced_spins * SPIN + (MINE if lifted_mine is not None else 0.0)
    elif lifted_mine is not None:
        # A line of mines under both feet, on one row, tells both to go: it singles out neither of them to cross over,
        # even in a chart written for sideswitches. At the end of measure 37 of TECHNOPHOBIA, mines on Down and Up under
        # both feet, then Left: the left foot leaves Down for it, the right one just lifts off Up. Mines on those arrows
        # one after the other still say which foot goes first (In The Groove, Zodiac, m39). Not in the walk that
        # decides the chart's style, whose mines all ask for the switch: that walk stays the one the tags validated.
        asks_switch = crossing_lift and not row.mines_lift and not (line_lift and row.walk_read)
        cost += MINE if asks_switch else max(lifted_mine, 0.0)
    elif opposite_rule and opposite_bracket is False:
        cost += OPPOSITE_BRACKET
    if missed_static and not engine and row.step_back:
        # The mines on the arrow the free foot left to step back onto the hold are what told it to go: at measure 34 of
        # TECHNOPHOBIA, a mine on Left at the step back of the left foot onto Down. They ask nothing more of the note
        # after it, the foot that played the pair's second note playing again. Charging the engine's missed footswitch
        # there, the search kept the hold with the foot that plays the pair, a bracket tap, to have its toe hand that
        # arrow to its heel on the hold's tail row, where the engine sees no jack.
        held, played, left_arrow = row.step_back
        if (not row.mine_mask & ~(1 << left_arrow) and initial.combined[held] != NONE
                and initial.combined[played] != NONE
                and _is_left(initial.combined[held]) != _is_left(initial.combined[played])):
            cost -= MISSED_FOOTSWITCH
    if missed_elsewhere and (engine or not row.mines_lift):
        # In a chart written for sideswitches, such a mine still calls for one, as the engine reads it.
        cost += MISSED_FOOTSWITCH
    if jack and row.alternates and not engine:
        cost += STREAM_JACK / elapsed
    if row.bracket_wanted and not engine and not _one_foot_hits_the_notes(placement, row.note_mask):
        cost += OPPOSITE_BRACKET
    if (row.jumps_wanted and not engine and (not row.bracket_style or row.kept_plain)
            and _one_foot_hits_the_notes(placement, row.note_mask)):
        cost += OPPOSITE_BRACKET
    if (missed_static and row.shared_jump and not engine and not row.bracket_style
            and not _one_foot_hits_the_notes(placement, row.note_mask)):
        # On a jump that a jump of both feet makes plain, mines on its other arrows don't ask the foot jacking its arrow
        # to switch: the switch would be the bracket that rule rules out (see _mark_shared_jumps).
        cost -= MISSED_FOOTSWITCH
    if (row.shared_after and row.bracket_style and not engine and elapsed >= FAST_GAP
            and _one_foot_hits_the_notes(placement, row.note_mask)):
        # A chart written for brackets brackets such a jump, unless the bracket takes the shared arrow from the other
        # foot, which just landed there in the jump of both feet: a BR+FS where a plain jump does. At measure 235 of
        # Revolution Deathsquad (Cosmic Apocalypse, Challenge 15, 200 BPM), [D U] then [L U] a triplet's 8th later:
        # the left foot plays Left, the right one Up again. Not in a stream, where that jack is dearer than a bracket
        # switch: at measure 27 of Prey (DDR Ace, Challenge 18, 210 BPM), the same in 8ths is a BR+FS.
        bracketing_left = any(placement[c] in (LEFT_HEEL, LEFT_TOE) for c in range(N) if row.note_mask & (1 << c))
        if any(row.note_mask & (1 << c) and initial.combined[c] != NONE
               and _is_left(initial.combined[c]) != bracketing_left for c in range(N)):
            cost += UNWANTED_BRACKET_SWITCH
    if bracket_foot_again and row.after_plain_jump and not engine:
        cost += UNWANTED_BRACKET_SWITCH
    if row.own_side_wanted and not engine and (placement[SIDE_ARROWS[0]] in (RIGHT_HEEL, RIGHT_TOE)
                                               or placement[SIDE_ARROWS[1]] in (LEFT_HEEL, LEFT_TOE)):
        cost += CROSSED_BURST
    if row.other_foot_wanted and not engine and (placement[SIDE_ARROWS[0]] in (LEFT_HEEL, LEFT_TOE)
                                                 or placement[SIDE_ARROWS[1]] in (RIGHT_HEEL, RIGHT_TOE)):
        cost += OPPOSITE_BRACKET
    if footswitch and row.slow_jack and not engine and elapsed > 0:
        cost += JACK_SWITCH / elapsed
    if not engine and 0 < elapsed < FAST_GAP:
        if jack and (row.stream_repeat or (row.crossing_foot and result.moved[row.crossing_foot])):
            cost += STREAM_JACK / elapsed
        if footswitch and row.jack_chain:
            cost += JACK_SWITCH / elapsed
        if jack and row.side_switch:
            cost += BURST_SWITCH
        if entered_crossover:
            cost += FAST_CROSSOVER
        if adjacent_jump:
            cost += FAST_JUMP
    if elapsed > 0:
        cost += (tap_over_time + distance) / elapsed
    if swapped_sides and not engine:
        # The feet swapped sides (see ``_cost_terms``). On the next note, the other foot steps onto the other arrow of
        # Up and Down and untangles them: at measure 25 of Oh Delia (AFRODELIA, 230 BPM), at measure 131 of Neon Angel
        # (VIP) (Wister MEGAPACK 2, 174 BPM). It can't onto the arrow this foot left, its leg would go through this
        # one: at measure 189 of Mastering the Way of a Cat (ITL Online 2026, Challenge 14), the right foot on Up, the
        # left foot crossed behind it to Right, then the right foot crossed in front to Left, and the left foot can't
        # come back to Up. The chart asks for a kick switch there, at each mine (``SWAPPED_SIDES``). Any other next note
        # keeps the feet swapped, which costs more than a double step (``SWAPPED_STANCE``): at measure 120 of Gargoyle
        # Full Song (Wister MEGAPACK 2, 150 BPM), a player double steps on a quarter rather than stay so for a measure.
        # When this foot starts a hold there that goes on past the next note, the other foot playing again the side arrow
        # it stands on is all there is to do, and doesn't move: the swap is judged on that note, which finds the feet
        # still swapped. At measure 20 of Funk Factory (In The Groove 2, Expert 9, 130 BPM), the left foot on its hold of
        # Right, the right one from Up to its hold of Left, the left foot pressing Right again, and the right one back
        # to Up. Not when this foot is free by then: at Gargoyle's measure 120, the feet would stay swapped for a measure.
        # On that note, the foot pressing again the arrow it stands on leaves no arrow behind: Up and Down both untangle
        # the feet then. Not a foot that crossed the pad from the other side arrow, which nothing untangles on the next
        # note (Butterfly, Tech-Bit Adventures 5, Easy 4, No Tech).
        untangling = (UP_DOWN_MASKS[0] | UP_DOWN_MASKS[1]) & ~swapped_sides
        staying = sum(1 << c for c in SIDE_ARROWS if not row.note_mask & (1 << c))
        pinned = bool(row.held_past_next & row.note_mask & (SIDE_NOTE_MASKS[0] | SIDE_NOTE_MASKS[1]))
        pressed_again = bool(swapped_sides & SWAP_PRESSED_AGAIN) and row.next_mask in UP_DOWN_MASKS
        if swapped_sides & row.next_mask:
            cost += SWAPPED_SIDES
        elif not (row.next_mask == staying and pinned) and row.next_mask != untangling and not pressed_again:
            cost += SWAPPED_STANCE
    if across_doublestep and not engine and elapsed < FOOTSWITCH_CUTOFF:
        # The longer the way of a double step, the harder it is: across the pad, Up to Down or Left to Right, the foot
        # goes sqrt(2) times as far as to the arrow next to it, a side arrow from Up or Down (``ACROSS_DOUBLESTEP``).
        # At measure 46 of Transfer Orbit (Maxx Simz #3, 132 BPM), a player keeps the left foot on its hold of Down to
        # its end and has the right foot double step from Up to Right, rather than the left foot let go of its hold to
        # double step from Down to Up. Only for a foot letting go of a hold as it ends: elsewhere, even with the feet
        # kept from swapping, the crossovers that the engine barely charges took the place of double steps, as at
        # measure 54 of Heartbreak Armageddon (Custom, Challenge 14), four crossovers for a double step from Up to Down.
        cost += ACROSS_DOUBLESTEP
    if plain_doublestep and not engine and 0 < elapsed < FAST_GAP:
        # The engine charges a double step the same at any speed. In a stream it gets hard: its price grows with the
        # speed, so that the double step goes where the notes are slower, as in an 8th rather than a 16th.
        cost += DOUBLESTEP * (FAST_GAP / elapsed - 1.0)
    if plain_doublestep and not engine and 0 < elapsed < FOOTSWITCH_CUTOFF:
        # Slower too, the more time the foot has, the easier: at measure 119 of Gargoyle Full Song (Wister MEGAPACK 2,
        # 150 BPM), a player keeps alternating through the 8ths and double steps on the quarter after them.
        cost += TIGHT_DOUBLESTEP * (FOOTSWITCH_CUTOFF / elapsed - 1.0)
    if turn_doublestep and not engine and 0 < elapsed < HOLD_TURN_CUTOFF and (row.hold_turn or row.bracket_style
                                                                          or row.beside_kept):
        # The engine forgives a double step right after a hold, which leaves the free foot playing alone. Not when the
        # free foot played a single note under it and the hold is over: the foot that held it is free for its turn. At
        # measures 19 to 27 of Funk Factory (In The Groove 2, Expert 9, 130 BPM), a chain of short holds in 8ths and
        # dotted 8ths, which the feet take turns on, crossing over: the double steps the engine found there were free.
        # Not on quarter notes, where playing twice in a row is just walking, and a crossover would take its place
        # (Toxicity, YASD Worldtour pack, Easy 2, 80 BPM). In a chart written for brackets, the same goes for the row
        # where a hold ends after its foot's turn beside it (``row.beside_tail``, see ``_mark_beside_turns``), and
        # elsewhere on the holds of ``_mark_beside_holders`` (``beside_kept``): at measure 10 of Rainbow Road
        # (Tech-Bit Adventures 4, Challenge 11), Down with the left foot as Right ends, after the right toe's Up.
        cost += DOUBLESTEP + TIGHT_DOUBLESTEP * max(FOOTSWITCH_CUTOFF / elapsed - 1.0, 0.0)
        if elapsed < FAST_GAP:
            cost += DOUBLESTEP * (FAST_GAP / elapsed - 1.0)
    # In a chart written for brackets, the bracket the rule of opposite jumps imposes pays neither for being slow nor
    # for its footswitch: it is played whatever the cost, which would only fall back on the bracket before it, and the
    # walk would then avoid that one, even crossing the feet. Not when the bracket before knocked a foot off its arrow,
    # a single note's: that bracket would then cost nothing.
    imposed = not engine and row.bracket_style and opposite_rule and opposite_bracket and feet_placed
    # The engine reads a bracket's pace from the wait before it. After a rest, the notes after it set the pace: at
    # measure 21 of APT. (jesusclub Remix) (Egg Scramble, Challenge 10 BR+ FS, 149 BPM), Right, a quarter note later
    # [L U], then Down Up Down Left in 8ths, a bracket of the left foot, as the same figure after an 8th elsewhere in
    # the chart. The foot has no more time for it than in a stream: it is slow only when the notes around it both are.
    after_rest = not engine and row.bracket_style and elapsed >= FOOTSWITCH_CUTOFF
    pace = min(elapsed, row.next_gap) if after_rest else elapsed
    if slow_bracket and pace > SLOW_BRACKET_THRESHOLD and (engine or not (
            _brackets_opposite_a_hold(placement, row.hold_mask) or imposed)):
        cost += (pace - SLOW_BRACKET_THRESHOLD) * SLOW_BRACKET
    if (footswitch and not engine and FAST_GAP <= elapsed < SLOW_FOOTSWITCH_THRESHOLD and not imposed
            and not row.alternates):
        # The engine charges nothing there, so at equal cost it may switch feet for nothing: the foot stays.
        cost += STAYING_FOOT
    if footswitch and SLOW_FOOTSWITCH_THRESHOLD <= elapsed < SLOW_FOOTSWITCH_IGNORE:
        scaled = elapsed - SLOW_FOOTSWITCH_THRESHOLD
        cost += 0.0 if imposed else (scaled / (SLOW_FOOTSWITCH_THRESHOLD + scaled)) * FOOTSWITCH
    elif switched_mask & row.repeated_mask and not engine and elapsed >= SLOW_FOOTSWITCH_IGNORE:
        # The engine stops charging there, so that on quarter notes Up or Down changes feet for nothing. It
        # doesn't: the cost stays where it was.
        cost += SLOW_FOOTSWITCH_THRESHOLD / SLOW_FOOTSWITCH_IGNORE * FOOTSWITCH
    if jack and elapsed < JACK_THRESHOLD and (engine or not (row.jack_chain or own_side_note)):
        cost += (1.0 / (JACK_THRESHOLD - elapsed) - 1.0 / JACK_THRESHOLD) * JACK
    return cost


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------
def build_rows(chart: Chart, timing: Timing, engine: bool = False) -> list[Row]:
    """Group a chart's notes into judged rows, like ``StepParityGenerator::CreateRows``.

    The notes the game doesn't judge are left out: fakes, and the notes a warp skips over (``is_fake_row``), all
    on the same second, which no foot plays. ``engine``: as the game's step parity, which leaves out only the
    #FAKES segments and reads a warp's notes as steps (its #TECHCOUNTS count them)."""
    is_fake_row = timing.in_fake_segment if engine else timing.is_fake_row
    rows: list[Row] = []
    active: list[Optional[tuple[int, int]]] = [None] * N  # (head row, tail row)
    pending_mines = 0
    pending_lines: list[int] = []
    hold_tails: dict[tuple[int, int], int] = {}

    ordered = chart.sorted_rows()
    # Resolve hold durations up front.
    open_heads: dict[int, int] = {}
    roll_heads: set[tuple[int, int]] = set()
    rolls: list[tuple[int, int, int]] = []  # (head row, tail row, column) of each roll
    for row_index, line in ordered:
        for c, ch in enumerate(line[:N]):
            if ch in "24":
                open_heads[c] = row_index
                if ch == "4" and not is_fake_row(row_index):
                    roll_heads.add((row_index, c))
            elif ch == "3" and c in open_heads:
                head = open_heads.pop(c)
                hold_tails[(head, c)] = row_index
                if (head, c) in roll_heads:
                    rolls.append((head, row_index, c))

    last_second: Optional[float] = None
    current: Optional[Row] = None
    previous_active_end = -1
    busy_until = -math.inf  # the last note or hold tail so far
    pending_mine_line = False

    def finish(row: Row) -> None:
        rows.append(row)

    for row_index, line in ordered:
        fake_row = is_fake_row(row_index)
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
            if mine_here:
                pending_lines.append(mine_here)
            pending_mine_line = pending_mine_line or mine_here == (1 << N) - 1
            continue

        second = timing.row_to_sec(row_index)
        beat = row_index / ROWS_PER_BEAT
        if second != last_second:
            if current is not None:
                finish(current)
            current = Row(second=second, beat=beat, row=row_index, mine_mask=pending_mines | mine_here,
                          rest=max(round(second - busy_until, GAP_DECIMALS), 0.0), after_mines=pending_mine_line,
                          mine_lines=tuple(pending_lines) + ((mine_here,) if mine_here else ()))
            busy_until = max(busy_until, second)
            pending_mines = 0
            pending_lines = []
            pending_mine_line = False
            last_second = second
            for c in range(N):
                if active[c] is not None and row_index > active[c][1]:
                    active[c] = None
        else:
            current.mine_mask |= mine_here
            if mine_here:
                current.mine_lines += (mine_here,)

        for c, ch in enumerate(line[:N]):
            if ch in "124L":
                current.note_count += 1
                if ch in "124":
                    current.note_mask |= 1 << c
                if ch in "24":
                    current.head_mask |= 1 << c
                    tail = hold_tails.get((row_index, c), row_index)
                    active[c] = (row_index, tail)
                    busy_until = max(busy_until, timing.row_to_sec(tail))
                    if tail > row_index:
                        current.head_tail = min(current.head_tail, timing.row_to_sec(tail))
        for c in range(N):
            if active[c] is not None and active[c][0] < row_index:
                current.hold_mask |= 1 << c
                tail_second = timing.row_to_sec(active[c][1])
                current.hold_tail = min(current.hold_tail, tail_second)
                if round(tail_second - second, GAP_DECIMALS) <= HOLD_RELEASE:
                    current.release_mask |= 1 << c
                if round(tail_second - timing.row_to_sec(active[c][0]), GAP_DECIMALS) < FAST_GAP:
                    current.short_hold_mask |= 1 << c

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
        spans = []
        for c in range(N):
            if prev.hold_mask & (1 << c):
                for head, tail in tails_by_col.get(c, ()):
                    if head < prev.row <= tail and tail > prev.row:
                        rows[i].previous_hold_active = True
                        spans.append((c, head, tail))
                        break
        # Those holds all started on the row before the previous one and are over before this one: the free foot
        # played a single note under them, and the foot that held them is free again for its turn (see _cost_terms).
        # Not for a note on the arrow of such a hold that ended within a stream's gap of it: the foot that held it
        # would lift and press it again in a hurry, so the other one takes it, a kick switch (Chemical Plant Zone m25,
        # FTW m13, both tagged KS+). Nor for a side arrow opposite such a hold: its foot would cross the pad and the
        # other foot, where a double step goes to the next arrow (Gargoyle Full Song m124, Wister MEGAPACK 2).
        row = rows[i]
        if i >= 2 and spans and all(head == rows[i - 2].row and tail < row.row for _, head, tail in spans):
            kicked = any(row.note_mask & (1 << c) and round(row.second - timing.row_to_sec(tail), GAP_DECIMALS) < FAST_GAP
                         for c, _, tail in spans)
            across = any(row.note_mask & OPPOSITE_SIDE.get(1 << c, 0) for c, _, _ in spans)
            row.hold_turn = not kicked and not across
    for before, previous, row in zip(rows, rows[1:], rows[2:]):
        row.previous_gap = previous.second - before.second
    for previous, row in zip(rows, rows[1:]):
        row.after_tap = previous.note_mask in SINGLE_NOTE_MASKS and not previous.head_mask and not previous.hold_mask
        previous.next_mask = row.note_mask
        previous.next_gap = row.second - previous.second
        previous.next_hold_mask = row.hold_mask
        previous.held_past_next = sum(1 << c for c in range(N) if previous.head_mask & (1 << c)
                                      and hold_tails.get((previous.row, c), previous.row) > row.row)
    for previous, row in zip(rows, rows[1:]):
        # Not in a jump with a side arrow: that arrow takes the foot of its side, which settles the other one.
        if previous.note_mask in UP_DOWN_MASKS and row.note_mask in (previous.note_mask, UP_DOWN_MASKS[0] | UP_DOWN_MASKS[1]):
            row.repeated_mask = previous.note_mask
    _mark_rolls(rows, rolls)
    _mark_stream_repeats(rows)
    return rows


def _gap(earlier: Row, later: Row) -> float:
    """The time between two rows, free of float noise."""
    return round(later.second - earlier.second, GAP_DECIMALS)


def _run_end(rows: list[Row], start: int) -> int:
    """Where the series of rows with the same notes as ``rows[start]`` stops, in a fast stream."""
    end = start + 1
    while (end < len(rows) and rows[end].note_mask == rows[start].note_mask
           and _gap(rows[end - 1], rows[end]) < FAST_GAP):
        end += 1
    return end


def _hit_by_the_wrong_foot(row: Row) -> bool:
    """Whether the foot of the other side hits this single note on Left or Right."""
    left_foot = row.where[LEFT_HEEL] != INVALID or row.where[LEFT_TOE] != INVALID
    return left_foot == (row.note_mask == SIDE_NOTE_MASKS[1])


def _is_bracket(row: Row) -> bool:
    """Whether the feet of a reading play this row with one foot on two arrows."""
    return row.parity_notes >= 2 and any(row.where[heel] != INVALID and row.where[toe] != INVALID
                                         for heel, toe in ((LEFT_HEEL, LEFT_TOE), (RIGHT_HEEL, RIGHT_TOE)))


def _repeats_a_bracket(rows: list[Row], index: int) -> bool:
    """Whether this note repeats an Up or Down arrow of the bracket right before it.

    Only as long as it's close enough to be a footswitch at all. It needs the feet of a
    first reading: after a jump played with both feet, it's a note like any other.
    """
    if not index:
        return False
    bracket, row = rows[index - 1], rows[index]
    return (row.note_mask in (1 << DOWN_ARROWS[0], 1 << UP_ARROWS[0])
            and bool(bracket.note_mask & row.note_mask)
            and not row.hold_mask
            and 0 < _gap(bracket, row) < FOOTSWITCH_CUTOFF
            and _is_bracket(bracket))


def _same_foot(first: Row, second: Row) -> bool:
    """Whether a reading hits these two single notes with the same foot."""
    return (first.where[LEFT_HEEL] != INVALID or first.where[LEFT_TOE] != INVALID) == (
        second.where[LEFT_HEEL] != INVALID or second.where[LEFT_TOE] != INVALID)


def _jacks_before(rows: list[Row]) -> list[bool]:
    """Per row: whether a pair on Left or Right came earlier in the same stream, jacked by the foot of its side.

    That puts the stream in a logic of jacks, which its later bursts keep to. A silence of
    ``JACK_SILENCE`` or a new start ends the stream. A pair reached with the wrong foot, or with
    a mine on its second note, doesn't count: the walk or the mine makes it a sideswitch. It needs
    the feet of a first reading.
    """
    found = [False] * len(rows)
    jacked = False
    position = 0
    while position < len(rows):
        if position and (rows[position].new_start or _gap(rows[position - 1], rows[position]) >= JACK_SILENCE):
            jacked = False
        end = _run_end(rows, position)
        for index in range(position, end):
            found[index] = jacked
        first = rows[position]
        if (end - position == 2 and first.note_mask in SIDE_NOTE_MASKS and not first.hold_mask and not rows[end - 1].hold_mask
                and not rows[end - 1].mine_mask and not _hit_by_the_wrong_foot(first) and _same_foot(first, rows[end - 1])):
            jacked = True
        position = end
    return found


def _pairs_take_turns(rows: list[Row], runs: list[tuple[int, int]]) -> bool:
    """Whether a chain is three pairs in a stream of single notes, on a side arrow, on Up or Down, then on the other
    side arrow, one side pair of which the reading jacks, at least two of them played with both feet.

    ``L L U U R R`` in 16ths: a chart written for sideswitches keeps the feet taking turns through them, the side pairs
    in sideswitches, as the Up or Down one in footswitches. The engine jacks a side pair, which it charges nothing above
    0.1 s, to save a crossover: at measure 104 of Dream War (Stamina RPG 8, Challenge 15, 138 BPM),
    ``L L U U R R D U L L D D R R U L``, a player alternates all along, XO and SS on each side pair, where the engine
    jacked the second Right and the second Left. Not a longer chain of pairs, a figure of its own: changing feet on
    every pair there only moves the jacks elsewhere (Heartbreak Armageddon, Fury of The Storm). Nor right after a jump
    on the first side arrow, a burst of three then (Comet skater, DDR A3). It needs the feet of a first reading.
    """
    return (len(runs) == 3 and all(end - start == 2 for start, end in runs)
            and rows[runs[0][0]].note_mask in SIDE_NOTE_MASKS and rows[runs[1][0]].note_mask in UP_DOWN_MASKS
            and rows[runs[2][0]].note_mask == OPPOSITE_SIDE[rows[runs[0][0]].note_mask]
            and any(_same_foot(rows[start], rows[end - 1]) for start, end in (runs[0], runs[2]))
            and all(0 <= i < len(rows) and rows[i].note_mask in SINGLE_NOTE_MASKS and not rows[i].new_start
                    and _gap(rows[min(i, j)], rows[max(i, j)]) < FAST_GAP
                    for i, j in ((runs[0][0] - 1, runs[0][0]), (runs[2][1], runs[2][1] - 1)))
            and all(end == start for (_, end), (start, _) in zip(runs, runs[1:]))
            and all(_gap(rows[end - 1], rows[end]) < FAST_GAP for _, end in runs[:-1])
            and 2 * sum(not _same_foot(rows[start], rows[end - 1]) for start, end in runs) > len(runs))


def _mark_jack_chains(rows: list[Row], sideswitching: bool = False, ja_bpm_max: Optional[float] = JA_BPM_MAX,
                      footswitching: bool = False) -> bool:
    """Flag the notes that repeat an arrow inside a sequence of jacks, or in sideswitches.

    A chain is a series of runs with no other note between them, like ``D D D L L L``,
    and a silence under ``JACK_SILENCE`` doesn't interrupt it. A burst on Left or
    Right is played with one foot, which makes jacks of the whole chain.
    So does a run longer than ``MAX_RUN`` with other runs around it, as long as jacks
    suit it (``_long_run_makes_jacks``). Alone on Up or Down, such a run is settled by
    ``_mark_long_runs``, and a run under a hold isn't part of any chain because the hold
    pins a foot.

    The exceptions need the feet of a first reading, made without these flags. When
    the walk reaches a burst with the foot of the other side, that foot can't settle
    on the arrow: the burst alternates in sideswitches, and counts for nothing in
    its chain. Only a single note before the burst makes it the walk's: after a jump both feet
    are free, and the burst goes to the foot of its side. In a chart written for sideswitches (``sideswitching``, see
    ``_leans_on_sideswitches``), a burst of exactly ``SIDE_BURST`` notes does too, from the
    foot of its side: two sideswitches bring that foot back on the arrow, so the walk goes on
    as after a jack, and changing feet is more precise than a jack at that speed. A longer
    burst stays a jack: an even one would end on the wrong foot, and no chart tagged SS has
    an odd one reached with the foot of its side. That burst stays a jack too at ``ja_bpm_max``
    or slower, when the next row takes the opposite side arrow at the burst's own pace (players
    leave a sideswitch by Up or Down, by uncrossing), and when a pair jacked earlier in the stream
    set a logic of jacks (``_jacks_before``). And a chain that opens on a bracket is a
    series of footswitches: its first note would otherwise be a jack of that bracket, which
    charts almost never ask.

    Returns whether it flagged anything, which calls for a second reading.
    """
    chain: list[tuple[int, int]] = []
    flagged = False
    jacks_before = _jacks_before(rows) if sideswitching else []

    def is_burst(start: int, end: int) -> bool:
        return rows[start].note_mask in SIDE_NOTE_MASKS and end - start >= SIDE_BURST

    def leaves_to_the_other_side(start: int, end: int) -> bool:
        return (end < len(rows) and not rows[end].new_start and bool(rows[end].note_mask & OPPOSITE_SIDE[rows[start].note_mask])
                and _gap(rows[end - 1], rows[end]) <= _gap(rows[start], rows[start + 1]))

    def in_double_sideswitch(start: int, end: int) -> bool:
        return (sideswitching and end - start == SIDE_BURST and not _jacks_burst(_gap(rows[start], rows[start + 1]), ja_bpm_max)
                and not leaves_to_the_other_side(start, end) and not jacks_before[start])

    def walked_into(start: int) -> bool:
        # Only a single note before it makes the walk bring that foot: after a jump, both feet are free.
        return start > 0 and not rows[start].new_start and rows[start - 1].note_mask in SINGLE_NOTE_MASKS

    def in_sideswitches(start: int, end: int) -> bool:
        if not is_burst(start, end):
            return False
        if _hit_by_the_wrong_foot(rows[start]) and not walked_into(start):
            rows[start].own_side_wanted = True
            return False
        return _hit_by_the_wrong_foot(rows[start]) or in_double_sideswitch(start, end)

    def close_chain() -> None:
        nonlocal flagged
        runs = []
        for start, end in chain:
            if in_sideswitches(start, end):
                for row in rows[start + 1:end]:
                    row.side_switch = True
                flagged = True
            else:
                runs.append((start, end))
        burst = any(is_burst(start, end) for start, end in runs)
        long_run = any(end - start > MAX_RUN for start, end in runs)
        chained = long_run and len(runs) > 1
        # A pair on Left or Right in the chain is a jack of its foot, which keeps the chain one of jacks.
        switching = footswitching and all(rows[start].note_mask in UP_DOWN_MASKS for start, end in runs)
        if burst or (chained and _long_run_makes_jacks(rows, runs, switching)):
            footswitches = _repeats_a_bracket(rows, runs[0][0])
            for start, end in runs:
                for row in rows[start:end]:
                    if footswitches:
                        row.alternates = row.note_mask in (1 << DOWN_ARROWS[0], 1 << UP_ARROWS[0])
                    elif row is not rows[start]:
                        row.jack_chain = True
            flagged = True
        elif (chained and switching and None in _feet_around(rows, runs[0][0], runs[-1][1])
              and not any(row.mine_mask for start, end in runs for row in rows[start + 1:end])):
            # With an open end, the chart's style made it no sequence of jacks: a series of footswitches, every run of it.
            for start, end in runs:
                for row in rows[start:end]:
                    row.alternates = row.note_mask in UP_DOWN_MASKS
            flagged = True
        elif sideswitching and _pairs_take_turns(rows, runs):
            # Three pairs that mostly change feet: both side pairs change feet, the jacked one, and the other one so
            # that the jack doesn't move there. Each is then left as a burst in sideswitches is (see tech_counts).
            for start, end in (runs[0], runs[2]):
                rows[end - 1].side_switch = True
            flagged = True
        chain.clear()

    position = 0
    while position < len(rows):
        end = _run_end(rows, position)
        is_run = (end - position >= 2 and rows[position].note_mask in SINGLE_NOTE_MASKS
                  and not any(row.hold_mask for row in rows[position:end]))
        if not is_run or (chain and (rows[position].after_mines or _gap(rows[chain[-1][1] - 1], rows[position]) >= JACK_SILENCE)):
            close_chain()
        if is_run:
            chain.append((position, end))
        position = end
    close_chain()
    return flagged


def _mark_bracket_runs(rows: list[Row]) -> bool:
    """Flag the notes that repeat an Up or Down arrow of a bracket, right after it.

    The other foot is free, so ``[LD] D D D`` alternates from its first note, as long
    as the notes are close enough to be footswitches at all. Its length doesn't matter:
    the first note would otherwise be a jack of the bracket, which charts almost never ask.

    Returns whether it flagged anything, which calls for a second reading.
    """
    flagged = False
    for i in range(1, len(rows)):
        if not _repeats_a_bracket(rows, i):
            continue
        end = i + 1
        while (end < len(rows) and rows[end].note_mask == rows[i].note_mask and not rows[end].hold_mask
               and 0 < _gap(rows[end - 1], rows[end]) < FOOTSWITCH_CUTOFF):
            end += 1
        for row in rows[i:end]:
            row.alternates = True
        flagged = True
    return flagged


def _starts_over(row: Row) -> bool:
    """Whether what comes before this row says nothing about its feet."""
    return row.after_mines or row.rest >= LONG_SILENCE


def _walked_foot(rows: list[Row], index: int, step: int) -> Optional[int]:
    """The foot the walk puts on a row, going away from a run: LEFT_HEEL, RIGHT_HEEL or None.

    Left and Right belong to the foot of their side, alone or in an adjacent jump, and single
    notes on Up or Down alternate from there, except for a slow repeat, which stays on its foot.
    Another long run, another kind of jump, a note under a hold or a new start leaves it open, and so does
    a gap under a roll with time for a tap of it, which may change the foot (``_mark_rolls``).
    """
    flips = repeats = 0
    while 0 <= index < len(rows):
        row = rows[index]
        if row.note_mask in SIDE_FOOT:
            foot = SIDE_FOOT[row.note_mask]
            return foot if flips % 2 == 0 else (RIGHT_HEEL if foot == LEFT_HEEL else LEFT_HEEL)
        following = index + step
        if (row.note_mask not in UP_DOWN_MASKS or row.hold_mask or not 0 <= following < len(rows)
                or _starts_over(rows[max(index, following)])):
            return None
        repeat = rows[following].note_mask == row.note_mask
        repeats = repeats + 1 if repeat else 0
        if repeats >= MAX_RUN:
            return None
        later = rows[max(index, following)]
        gap = _gap(rows[min(index, following)], later)
        if later.roll_col >= 0 and gap >= FAST_GAP:
            # Under a roll, a tap of it may come between: either foot may play next (see _mark_rolls).
            return None
        if not repeat or gap < FAST_GAP:
            flips += 1
        index = following
    return None


def _feet_around(rows: list[Row], start: int, end: int) -> tuple[Optional[int], Optional[int]]:
    """The feet the walk puts on the rows before and after ``rows[start:end]``, where it settles them."""
    before = _walked_foot(rows, start - 1, -1) if start and not _starts_over(rows[start]) else None
    after = _walked_foot(rows, end, 1) if end < len(rows) and not _starts_over(rows[end]) else None
    return before, after


def _long_run_makes_jacks(rows: list[Row], runs: list[tuple[int, int]], footswitching: bool = False) -> bool:
    """Whether a sequence with no burst is one of jacks, each run taking the foot that didn't play the one before.

    Not when that leaves the feet wrong at either end. Nor when a mine lies on a repeat, which
    asks for a footswitch: a foot staying on its arrow would have to lift over it. With an open end,
    jacks and footswitches both land right, so the chart's style decides, as in ``_mark_slow_runs``:
    jacks, except in a chart written for footswitches (``footswitching``), where a chain of runs on Up and Down
    alternates, every run of it: ``L D D D D U U U U`` before a silence (GOCHA GOCHA Ensemble, Challenge 13,
    measure 12, as a player plays it). A pair on Left or Right in the chain is jacked by its foot, which keeps
    the chain one of jacks (Boogie Woogie Splatter Show, Challenge 14, measures 15 to 17).
    """
    if any(row.mine_mask for start, end in runs for row in rows[start + 1:end]):
        return False
    before, after = _feet_around(rows, runs[0][0], runs[-1][1])
    if before is None or after is None:
        return not footswitching
    return (before == after) == (len(runs) % 2 == 1)


def _mark_long_runs(rows: list[Row]) -> bool:
    """Decide the runs longer than ``MAX_RUN`` on Up or Down from the side arrows around them.

    What matters is whether the feet land right at both ends, not the tempo. With an even
    number of notes between opposite sides, only alternating does, and between arrows of the
    same side, only a jack, unless a mine lies on a repeat, which asks for a footswitch. With
    an odd number, both do on the same side, where alternating is what charts mean, and
    neither does between opposite sides, which stays with the costs. A run with one open end
    can do both too and alternates as long as it touches a stream. Alone between rests, it
    stays with the costs, like a shorter run. A sequence of jacks has already settled its own runs.

    A jump next to the run that holds its arrow is a bracket: the other foot has the run.

    Returns whether it flagged anything, which calls for a second reading.
    """
    flagged = False
    start = 0
    while start < len(rows):
        if rows[start].note_mask not in UP_DOWN_MASKS:
            start += 1
            continue
        end = _run_end(rows, start)
        run = rows[start:end]
        before_index, start = start - 1, end
        if len(run) <= MAX_RUN or any(row.hold_mask or row.jack_chain for row in run[1:]):
            continue
        before, after = _feet_around(rows, before_index + 1, end)
        neighbors = [rows[i] for i in (before_index, end) if 0 <= i < len(rows)]
        even = len(run) % 2 == 0
        if before is None and after is None:
            continue
        if before is None or after is None:
            if not ((before_index >= 0 and _gap(rows[before_index], run[0]) < FAST_GAP)
                    or (end < len(rows) and _gap(run[-1], rows[end]) < FAST_GAP)):
                continue
            for row in run:
                row.alternates = True
        elif (before != after) == even or (before == after and any(row.mine_mask for row in run[1:])):
            for row in run:
                row.alternates = True
        elif before == after:
            for row in run:
                row.alternates = False
            for row in run[1:]:
                row.jack_chain = True
        else:
            continue
        for neighbor in neighbors:
            if neighbor.note_mask in SIDE_FOOT and neighbor.note_count == 2 and neighbor.note_mask & run[0].note_mask:
                neighbor.bracket_wanted = True
        flagged = True
    return flagged


def _mark_slow_runs(rows: list[Row], footswitching: bool = False) -> bool:
    """Flag the slow repeats on Up or Down that are jacks, when jacking them lands the feet right.

    A slow repeat is a note on the Up or Down arrow of the note before, ``FAST_GAP`` or more after it, as 16ths
    at 100 BPM or 8ths at 174 BPM. A jack is almost free at that speed. The engine charges a footswitch nothing
    under 0.2 s either, and only weighs the distance that changing feet saves: the foot knocked off its arrow
    has no position, so its next move is free. It mixes the two then, ``L U U U U D`` read ``G D G G D G``.

    What decides is the whole series of single notes on Up and Down around the repeats, between the side arrows
    that settle the feet (``_feet_around``). Jacked, each slow repeat keeps its foot and every other note
    alternates. Alternated, every note does. With an odd number of slow repeats, only one of the two lands the
    feet right: the jack is the reading when it is that one, since it then makes no double step. With an even
    number, both or neither do: ``R U U D D L`` goes ``D G G D D G`` as well as ``D G D G D G``. Both is then the
    chart's style: jacks, except in a chart written for footswitches (``footswitching``), where the costs decide.
    So do they when only alternating lands right, when an end is unknown, when a mine lies on a repeat, which asks
    for a footswitch, and around a fast repeat, which the rules of streams settle. A repeat from
    ``SLOW_FOOTSWITCH_IGNORE`` on keeps its foot already (see ``_action_cost``): it counts, but isn't flagged.

    Returns whether it flagged anything, which calls for a second reading.
    """
    def chained(index: int) -> bool:
        row = rows[index]
        return row.note_mask in UP_DOWN_MASKS and not row.hold_mask

    def fast_repeat(index: int) -> bool:
        return (0 < index < len(rows) and rows[index].note_mask == rows[index - 1].note_mask
                and _gap(rows[index - 1], rows[index]) < FAST_GAP)

    flagged = False
    start = 0
    while start < len(rows):
        if not chained(start):
            start += 1
            continue
        end = start + 1
        while end < len(rows) and chained(end) and not _starts_over(rows[end]):
            end += 1
        series = range(start + 1, end)
        repeats = [i for i in series if rows[i].note_mask == rows[i - 1].note_mask]
        slow = [i for i in repeats if _gap(rows[i - 1], rows[i]) < SLOW_FOOTSWITCH_IGNORE]
        before, after = _feet_around(rows, start, end)
        jack_lands_right = before is not None and after is not None and (before == after) == ((end - start - 1 - len(repeats)) % 2 == 0)
        if (slow and jack_lands_right and not (footswitching and len(repeats) % 2 == 0)
                and not any(fast_repeat(i) for i in (start, end, *series))
                and not any(rows[i].mine_mask or rows[i].alternates or rows[i].jack_chain for i in repeats)):
            for i in slow:
                rows[i].slow_jack = True
            flagged = True
        start = end
    return flagged


def _bracket_lands_right(rows: list[Row], index: int) -> bool:
    """Whether a bracket on this jump leaves the walk right at the next Left or Right.

    The feet alternate from the bracket. If that puts the wrong foot on the arrow, only a
    pair on it can correct that, in a sideswitch. Otherwise the bracket only moves the
    double step further on, while a jump, which moves both feet, spares it. In a chart written
    for brackets, a repeat of Up or Down on the way, within a footswitch's gap, corrects it too,
    in a footswitch: at measure 13 of Bunny House (EUROCUP 2026 - HIGH, Challenge 12, BR+ FS+,
    132 BPM), Left, [D R], then Up a 16th later, Up an 8th after it and Left: a bracket of the
    right foot, Up with the left one, Up again with the right one and Left with the left one.
    """
    after = _walked_foot(rows, index + 1, 1)
    if after is None or after != JUMP_FOOT[rows[index].note_mask]:
        return True
    arrow = index + 1
    while arrow < len(rows) and rows[arrow].note_mask in UP_DOWN_MASKS:
        if (rows[index].bracket_style and arrow > index + 1 and rows[arrow].note_mask == rows[arrow - 1].note_mask
                and not rows[arrow].new_start and _gap(rows[arrow - 1], rows[arrow]) < FOOTSWITCH_CUTOFF):
            return True
        arrow += 1
    return (arrow + 1 < len(rows) and rows[arrow].note_mask in SIDE_NOTE_MASKS
            and rows[arrow + 1].note_mask == rows[arrow].note_mask and _gap(rows[arrow], rows[arrow + 1]) < FAST_GAP)


def _tapped_by_its_foot(before: Optional[Row], jump: Row) -> bool:
    """Whether the row before an adjacent jump is a tap, by the foot of the jump's side, on one of its arrows.

    A bracket would repeat that note: ``R [DR]``, the right foot on Right. Not when the other foot crossed over to
    play it: the bracket then takes its arrow back, a BR+SS. No hold on either row, nor a hold head.
    """
    if (before is None or not jump.after_tap or jump.new_start or not before.note_mask & jump.note_mask
            or jump.hold_mask):
        return False
    left_played = before.where[LEFT_HEEL] != INVALID or before.where[LEFT_TOE] != INVALID
    return left_played == (JUMP_FOOT[jump.note_mask] == LEFT_HEEL)


def _mark_wanted_brackets(rows: list[Row]) -> bool:
    """Flag the adjacent jumps that their neighbours make brackets of the foot of their side.

    Two opposite jumps close enough for a footswitch are both brackets: the feet take turns. Not after a
    tap of the first one's foot on one of its arrows, away from charts written for brackets: a bracket would
    repeat that tap, so both are plain jumps (``jumps_wanted``).
    Further apart, the first one still is when the second is read as a bracket and the other
    foot played last, since the feet keep taking turns. A jump right after a bracket that a rule
    wants on the same side is one too, even if that foot has to come back. Not after a jump read as a
    bracket only because the engine spares the other foot a move: two jumps in a row on the same side
    arrow, one on Up and one on Down, are then plain jumps (``jumps_wanted``). And so is a jump with a note on
    another arrow a stream's gap later, because a foot that just landed on a jump can't leave
    in time: the other foot has to be free. Not when the foot of that bracket has just played,
    which would be a double step, nor when the bracket wouldn't spare one further on
    (``_bracket_lands_right``): the jump then fixes the walk. A jump followed a stream's gap later
    by its Up or Down arrow, then by its side arrow, is a bracket too when the other foot played
    last: ``R [LD] D L`` is a bracket, a footswitch on Down and the left foot again, in turns, where
    a jump would make both feet land and leave at once. And a jump that repeats the bracket right
    before it, with a single note of the other foot between them on another arrow, is the same
    bracket again: that foot never left its arrows, as long as the bracket lands right. Neither of
    these two with mines on the jump, which ask the other foot to leave its arrow. All this needs
    the feet of a first reading.

    Returns whether it flagged anything, which calls for a second reading.
    """
    flagged = False

    def is_jump(row: Row) -> bool:
        return row.note_mask in JUMP_FOOT and row.note_count == 2

    def want(row: Row) -> None:
        nonlocal flagged
        if row.jumps_wanted and not row.bracket_style:
            return
        flagged = flagged or not _is_bracket(row)
        row.bracket_wanted = True

    def run_stops(at: int) -> bool:
        """Whether the run of jumps stops before ``rows[at]``: a single note there, or the end of a footswitch's gap."""
        return (at >= len(rows) or rows[at].note_count < 2 or rows[at].new_start
                or _gap(rows[at - 1], rows[at]) >= FOOTSWITCH_CUTOFF)

    for index, (first, second) in enumerate(zip(rows, rows[1:])):
        if not is_jump(first) or second.new_start:
            continue
        gap = _gap(first, second)
        before = rows[index - 1] if index else None
        other_foot_played = (before is not None and before.parity_notes == 1 and not first.new_start
                             and (before.where[LEFT_HEEL] != INVALID) == (JUMP_FOOT[first.note_mask] == RIGHT_HEEL))
        if second.note_mask == OPPOSITE_JUMP[first.note_mask]:
            if gap < FOOTSWITCH_CUTOFF and not first.bracket_style and _tapped_by_its_foot(before, first):
                # ``R [DR] [LU]``: a bracket would repeat the tap, so the first is a jump, and its opposite one too.
                for row in (first, second):
                    flagged = flagged or _is_bracket(row)
                    row.jumps_wanted = True
            elif (gap < FOOTSWITCH_CUTOFF and first.shared_after
                  and (not first.bracket_style or _gap(before, first) >= FAST_GAP)
                  and not (index >= 2 and rows[index - 2].note_count >= 2 and not before.new_start
                           and _gap(rows[index - 2], before) < FOOTSWITCH_CUTOFF)
                  and not run_stops(index + 2) and run_stops(index + 3)):
                # Right after a jump of both feet sharing an arrow with it, the first is a plain jump, even in a chart
                # written for brackets (see ``_mark_shared_jumps``): the feet don't take turns on it and its opposite
                # one. At measure 70 of Superluminal Tachyon Explosion (Tachyon Beta, Challenge 16, 160 BPM), [D U] then
                # [L U] [D R] [U R] in 8ths, plain jumps, where taking turns bracketed [D R], or had the feet swap on
                # [D U] (FS+KS) to bracket [L U] too. In a chart written for brackets, the jump that follows the second
                # on the same side arrow stays plain too, as in any other chart (see below): [U R] after [D R]. Only in
                # such a run of jumps out of single notes and back to them, one jump after the second. In a longer one,
                # the feet take turns through it (Cry For Eternity, Dragonforce 2013 (2024), Hard 15, 200 BPM, m67;
                # Bloomin' feeling, Custom, Challenge 12, m55). With single notes right after the second, its foot
                # brackets it to play on: at measure 88 of Beyond Abilities v2 (Custom, Hard 11, 224 BPM), [U R] then
                # [L D] held by the left foot, then Down; at measure 15 of Apetenodytes Disco Type04 (SHARPNELSTREAMZ
                # v2, Challenge 16, 205 BPM), [L R] [D R] [L U], then Right and Up.
                second.kept_plain = first.bracket_style
            elif gap < FOOTSWITCH_CUTOFF:
                want(first)
                want(second)
            elif other_foot_played and _is_bracket(second) and not _starts_over(second):
                want(first)
        if (gap < FAST_GAP and second.note_mask in SINGLE_NOTE_MASKS and not second.note_mask & first.note_mask
                and other_foot_played and _bracket_lands_right(rows, index)):
            want(first)
        third = rows[index + 2] if index + 2 < len(rows) else None
        side = first.note_mask & (SIDE_NOTE_MASKS[0] | SIDE_NOTE_MASKS[1])
        if (gap < FAST_GAP and other_foot_played and second.note_mask == first.note_mask & ~side and not first.mine_mask
                and third is not None and third.note_mask == side and not third.new_start and _gap(second, third) < FAST_GAP):
            want(first)
    for before, jump, after in zip(rows, rows[1:], rows[2:]):
        # In a chart written for brackets, a note on Up or Down, then right away an adjacent jump on that arrow: the
        # foot of the jump's side brackets it, taking that arrow from the other one, a BR+FS. At measure 27 of
        # Spellbound (ITL Online 2026 Unlocks, Challenge 12 BXF SS+, 130 BPM), Down then [D R] on beat 2, and Down
        # then [L D] on beat 4, the same figure on the other side, which a plain jump read as a jack of Down. Not when
        # that arrow starts a hold: the foot on it stays and holds it, a plain jump (ENDYMION, DDR Ace, Hard 18, m105).
        # And only when a single note on another arrow follows, which the other foot plays in turn: at m143 of
        # ENDYMION, the same jump comes again, and the bracket only led to a crossover and a sideswitch.
        if (is_jump(jump) and jump.bracket_style and not jump.new_start and before.note_mask in UP_DOWN_MASKS
                and before.note_mask & jump.note_mask & ~jump.head_mask and before.parity_notes == 1
                and _gap(before, jump) < FAST_GAP and after.note_mask in SINGLE_NOTE_MASKS
                and not after.note_mask & jump.note_mask and not after.new_start
                and (before.where[LEFT_HEEL] != INVALID or before.where[LEFT_TOE] != INVALID)
                == (JUMP_FOOT[jump.note_mask] == RIGHT_HEEL)):
            want(jump)
    for index, (first, middle, second) in enumerate(zip(rows, rows[1:], rows[2:]), start=2):
        if (is_jump(second) and second.note_mask == first.note_mask and _is_bracket(first) and not second.mine_mask
                and middle.note_mask in SINGLE_NOTE_MASKS and not middle.note_mask & first.note_mask
                and not middle.new_start and not _starts_over(second)
                and (middle.where[LEFT_HEEL] != INVALID or middle.where[LEFT_TOE] != INVALID)
                == (JUMP_FOOT[first.note_mask] == RIGHT_HEEL) and _bracket_lands_right(rows, index)):
            want(second)
    # In a chart written for brackets, the same adjacent jump several times in a row, each within a footswitch's gap, read
    # as a plain jump and then as a bracket: a bracket from the first one on, or the foot of the jump's side takes the
    # other arrow from the foot that just landed there, a BR+FS for nothing. At measure 1 of Samba Do Brasil (Wister
    # MEGAPACK 2, Challenge 10, 130 BPM), [L D] twice in 8ths to open the chart, as [D R] twice a measure later, already
    # two brackets. Not when the other foot is on one of its arrows before, which only moves the switch to the first one
    # (I (SX 14), ECFA 2021, Challenge 14, m49), nor after a tap of its own foot there, which a bracket would repeat.
    start = 0
    while start < len(rows):
        end = start + 1
        if is_jump(rows[start]) and rows[start].bracket_style:
            while (end < len(rows) and rows[end].note_mask == rows[start].note_mask and not rows[end].new_start
                   and _gap(rows[end - 1], rows[end]) < FOOTSWITCH_CUTOFF):
                end += 1
            run = rows[start:end]
            before = rows[start - 1] if start else None
            side_foot = JUMP_FOOT[run[0].note_mask]
            taken = before is not None and any(
                run[0].note_mask & (1 << c) and before.columns[c] != NONE
                and _is_left(before.columns[c]) != _is_left(side_foot) for c in range(N))
            if (not taken and not _tapped_by_its_foot(before, run[0])
                    and any(not _is_bracket(first) and _is_bracket(second) for first, second in zip(run, run[1:]))):
                for row in run:
                    want(row)
        start = end
    for first, second in zip(rows, rows[1:]):
        if (is_jump(first) and is_jump(second) and not second.new_start and _gap(first, second) < FOOTSWITCH_CUTOFF
                and JUMP_FOOT[first.note_mask] == JUMP_FOOT[second.note_mask]
                and first.bracket_wanted):
            want(second)
    # Two adjacent jumps in a row on the same side arrow, one on Up and one on Down: unless a rule wants brackets, they are
    # jumps. Brackets would only move the same foot from one pair of arrows to the other.
    for first, second in zip(rows, rows[1:]):
        if (is_jump(first) and is_jump(second) and not second.new_start and _gap(first, second) < FOOTSWITCH_CUTOFF
                and first.note_mask != second.note_mask and JUMP_FOOT[first.note_mask] == JUMP_FOOT[second.note_mask]
                and not first.bracket_wanted and not second.bracket_wanted):
            for row in (first, second):
                flagged = flagged or _is_bracket(row)
                row.jumps_wanted = True
            second.kept_plain = second.kept_plain or first.kept_plain
    for first, second in zip(rows, rows[1:]):
        if (second.note_mask in SIDE_NOTE_MASKS and second.note_mask & first.note_mask and not second.new_start
                and (first.bracket_wanted or _is_bracket(first))):
            second.stays_on_bracket = True
            flagged = True
    return flagged


def _mark_held_brackets(rows: list[Row]) -> bool:
    """In a chart written for sideswitches, flag the jumps of ``[L U] L [L U]`` when the first one holds U.

    The jump is a bracket of the foot of its side, which keeps U held, so the Left under the hold is the
    other foot's sideswitch, and the second jump a bracket of the first foot again. Elsewhere this is a
    jump: the other foot holds U, and the foot of its side taps Left under it, which is simpler. Nothing in
    the notes tells them apart: the chart's style does, and only for this figure.

    The same goes when the first reading already makes the first jump a bracket and the Left between them the
    other foot's sideswitch, hold or not: the second jump is that bracket again, which takes the Left back
    (measures 37 and 38 of SPIDER). It needs the feet of a first reading.

    Returns whether it flagged anything, which calls for a second reading.
    """
    flagged = False
    for first, tap, second in zip(rows, rows[1:], rows[2:]):
        if first.note_mask not in JUMP_FOOT or first.note_count != 2 or second.note_mask != first.note_mask:
            continue
        side = first.note_mask & (SIDE_NOTE_MASKS[0] | SIDE_NOTE_MASKS[1])
        held = first.note_mask & ~side
        if tap.note_mask != side or second.note_count != 2 or second.hold_mask & held:
            continue
        if tap.hold_mask & held:
            first.bracket_wanted = second.bracket_wanted = tap.other_foot_wanted = True
            flagged = True
        elif (_is_bracket(first) and not tap.new_start and not second.new_start
              and (tap.where[LEFT_HEEL] != INVALID or tap.where[LEFT_TOE] != INVALID) == (JUMP_FOOT[first.note_mask] == RIGHT_HEEL)):
            flagged = flagged or not _is_bracket(second)
            second.bracket_wanted = True
    return flagged


def _pinning(row: Row) -> int:
    """The holds of the row that pin a foot: not a roll, which the feet take turns on (see ``_mark_rolls``)."""
    return row.hold_mask & ~(1 << row.roll_col) if row.roll_col >= 0 else row.hold_mask


def _mark_stream_repeats(rows: list[Row]) -> None:
    """Flag the notes that repeat an Up or Down arrow inside a fast stream.

    A run is a series of single notes on one arrow, and its first note repeats the
    row before when a jump or bracket holds that arrow: ``[UR] U U U`` is a run of
    three whose notes all repeat. A run longer than ``MAX_RUN`` is settled by
    ``_mark_long_runs``. One inside a sequence of jacks or isolated between two rests is
    a jack: the player has the time to stay on the panel. Holds pin a foot, so they settle the matter
    themselves: a run next to one is left to the engine's costs, unless it ends on a
    hold head with a side arrow under the hold. That arrow goes to the foot of its
    side, so a jack of that foot onto the head would cross the feet. A roll, which the feet take turns on,
    pins no foot (``_pinning``): at measure 73 of GOCHA GOCHA Ensemble, Down with the left foot as a roll
    of Right ends, then a roll of Down a 16th later is a footswitch, not a jack.
    """
    for row in rows:
        row.stream_repeat = False
        row.crossing_foot = NONE
    start = 0
    while start < len(rows):
        mask = rows[start].note_mask
        if mask not in (1 << DOWN_ARROWS[0], 1 << UP_ARROWS[0]):
            start += 1
            continue
        end = _run_end(rows, start)
        run = rows[start:end]
        before = rows[start - 1] if start and _gap(rows[start - 1], run[0]) < FAST_GAP else None
        after = rows[end] if end < len(rows) else None
        start = end

        if len(run) > MAX_RUN or any(_pinning(row) or row.jack_chain for row in run):
            continue
        if after is not None and _pinning(after):
            if after.note_mask in SIDE_NOTE_MASKS:
                run[-1].crossing_foot = LEFT_HEEL if after.note_mask == SIDE_NOTE_MASKS[0] else RIGHT_HEEL
            continue
        if before is None and (after is None or _gap(run[-1], after) >= FAST_GAP):
            continue
        for row in run[1:]:
            row.stream_repeat = True
        if before is not None and before.note_mask & mask and not before.hold_mask:
            run[0].stream_repeat = True


# ---------------------------------------------------------------------------
# Graph search
# ---------------------------------------------------------------------------
def assign_feet(rows: list[Row], engine: bool = False, profile: Optional[DoubleStepProfile] = None) -> bool:
    """Decide which foot hits each note. Fills ``columns`` and ``where``.

    ``engine=True`` uses the engine's costs as they are, without our corrections.
    Otherwise the sequences of jacks and the notes after a bracket depend on how the
    walk reaches them, so a first search reads the walk and a second one applies them.

    A ``profile`` rules out what its player avoids in both searches, so that the walk the
    second one relies on is already this player's. How much the chart asks for sideswitches
    or brackets is the chart's, whoever plays it: that comes from the reference walk, read first.
    In a chart written for brackets, the walk is read again as such before the flags. Elsewhere, it is read again
    when it bracketed a jump next to a jump of both feet sharing an arrow with it (``_mark_shared_jumps``).
    """
    if not engine:
        for row in rows:
            row.new_start = row.after_mines or (row.rest >= LONG_SILENCE and row.note_mask in SINGLE_NOTE_MASKS)
        _mark_framed_jumps(rows)
        _mark_jump_repeats(rows)
        _mark_hold_switches(rows)
        _mark_hold_relays(rows)
        _mark_beside_turns(rows)
    if not _search_feet(rows, engine):
        return False
    if engine:
        return True
    sideswitching = _leans_on_sideswitches(rows)
    footswitching = _leans_on_footswitches(rows)
    mines_lift = not sideswitching and any(row.mine_mask for row in rows)
    for row in rows:
        row.mines_lift = mines_lift
        row.walk_read = True
    # Who holds each hold beside which notes take turns, from this walk: before a profile moves the feet (see
    # ``_mark_beside_holders``). Its flags only act outside a chart written for brackets.
    beside_held = _mark_beside_holders(rows)
    if _leans_on_brackets(rows):
        for row in rows:
            row.bracket_style = True
        _mark_shared_jumps(rows)  # brackets still, unless one takes the shared arrow from the other foot (_action_cost)
        if profile is None:
            _search_feet(rows, engine)
    elif _mark_shared_jumps(rows) and profile is None:
        _search_feet(rows, engine)
    if profile is not None:
        for previous, row in zip(rows, rows[1:]):
            row.avoids_tech = not row.new_start and profile.avoids(_gap(previous, row))
        _search_feet(rows, engine)
    ja_bpm_max = profile.ja_bpm_max if profile is not None else JA_BPM_MAX
    # Lines of mines on several arrows lift both feet only once the style is read (see ``_action_cost``).
    mine_lines = not mines_lift and any(line & (line - 1) for row in rows for line in row.mine_lines)
    # Each of these can flag something, so all of them must run.
    marks = [mine_lines, _mark_jack_chains(rows, sideswitching, ja_bpm_max, footswitching), _mark_bracket_runs(rows), _mark_long_runs(rows),
             _mark_slow_runs(rows, footswitching), mines_lift, _mark_wanted_brackets(rows), sideswitching and _mark_held_brackets(rows),
             not rows[0].bracket_style and beside_held]
    if any(marks):
        _mark_stream_repeats(rows)
        if not _search_feet(rows, engine):
            return False
    _land_jumps(rows)
    _untwist(rows)
    return True


def _mark_framed_jumps(rows: list[Row]) -> None:
    """Flag as plain jumps the adjacent jumps between two jumps on Left and Right, with no single note among them.

    ``[L R] [U R] [L R]``: the foot of the side arrow stays, the other one goes to Up and back, in jumps. So does
    ``[L R] [L U] [U R] [L R]``. The engine brackets them to save a move, which the charts tagged for brackets don't
    ask for: the figure is in 6 % of them and in 10 % of the charts without a tag. Read on the notes only, so before
    the first walk, whose brackets tell whether a chart is written for them. A chart that is goes on bracketing
    them (``jumps_wanted`` only holds away from such charts).
    """
    sides = SIDE_NOTE_MASKS[0] | SIDE_NOTE_MASKS[1]
    def frame(row: Row) -> bool:
        return row.note_mask == sides and row.note_count == 2 and not row.new_start
    i = 0
    while i < len(rows):
        if not frame(rows[i]):
            i += 1
            continue
        j = i + 1
        while j < len(rows) and rows[j].note_mask in JUMP_FOOT and rows[j].note_count == 2 and not rows[j].new_start:
            j += 1
        if j > i + 1 and j < len(rows) and frame(rows[j]):
            for row in rows[i + 1:j]:
                row.jumps_wanted = True
        i = j if j > i + 1 else i + 1


def _mark_jump_repeats(rows: list[Row]) -> None:
    """Flag a single note on Up or Down right after a jump on Up and Down, with no hold nor mine on either row.

    The jump puts each foot where its next note is (``_land_jumps``). Read on the notes.
    """
    up_down = UP_DOWN_MASKS[0] | UP_DOWN_MASKS[1]
    for jump, row in zip(rows, rows[1:]):
        if (jump.note_mask == up_down and jump.note_count == 2 and not jump.hold_mask and not jump.head_mask
                and row.note_mask in UP_DOWN_MASKS and row.note_count == 1 and not row.hold_mask
                and not row.mine_mask and not row.new_start):
            row.jump_repeat = True


def _mark_shared_jumps(rows: list[Row]) -> bool:
    """Flag as plain jumps the adjacent jumps right before or after a jump of both feet sharing an arrow with them.

    ``[U R] [D U]``, ``[D U] [L D]``, ``U [U R] [L R]``, in footswitch range, on Left and Right or on Up and Down: the
    foot on the shared arrow stays there, the other one moves. A bracket takes that arrow from one foot to give it back
    to the other, a BR+FS, or puts the wrong foot on the arrow of the note after it, a footswitch a step later. The
    engine favors it for the 0.2 of its distance a bracket pays, and the free move of the foot it knocks off its arrow.
    As read by a player: Truth Be Known (Wister MEGAPACK, Challenge 11, 148 BPM) m26 to m39, Soldiers of the Wasteland
    (Dragonforce 2013 (2024), Hard 15, 200 BPM) m144. Only away from charts written for brackets, which take turns on
    such brackets (``jumps_wanted`` only holds away from them), unless the bracket takes the shared arrow from the
    other foot (Revolution Deathsquad, Cosmic Apocalypse, Challenge 15, m235: see ``_action_cost``). Read on the notes,
    after the first walk has told those charts apart: read before it, the rule took 0x1311 (ITL Online 2026, BXF) and
    121 other charts out of them. Mines on
    the other arrows of a jump don't ask its foot jacking its arrow to switch, as the engine charges it: at measure 45 of
    Moskau (Wister MEGAPACK, Challenge 10), ``[L D]`` with mines on Up and Right is a plain jump, the right foot jacking
    Down, which nothing crosses. That charge had the search cross the feet in the measure before rather than pay it.
    Not with a mine on an arrow of the jumps, from a row before them: that one does ask a foot to leave its arrow.

    Returns whether a jump it flagged is a bracket in the walk, which then has to be read again.
    """
    sides = SIDE_NOTE_MASKS[0] | SIDE_NOTE_MASKS[1]
    up_down = UP_DOWN_MASKS[0] | UP_DOWN_MASKS[1]
    bracketed = False
    for first, second in zip(rows, rows[1:]):
        if second.new_start or not first.note_mask & second.note_mask or _gap(first, second) >= FOOTSWITCH_CUTOFF:
            continue
        if first.mine_mask & first.note_mask or second.mine_mask & second.note_mask:
            continue
        for jump, other in ((first, second), (second, first)):
            if (jump.note_mask in JUMP_FOOT and jump.note_count == 2
                    and other.note_mask in (sides, up_down) and other.note_count == 2):
                jump.jumps_wanted = jump.shared_jump = True
                jump.shared_after = jump.shared_after or jump is second
                bracketed = bracketed or _is_bracket(jump)
    return bracketed


def _mark_rolls(rows: list[Row], rolls: list[tuple[int, int, int]]) -> None:
    """Flag the rows under each roll: ``roll_col``, from the row after its head to its tail, and its step.

    A roll is tapped all along, so no foot plays two notes in a row under it: the other foot taps the roll between
    them, or the roll would drop. A player reads it at measures 70 and 71 of GOCHA GOCHA Ensemble (ITL Online 2026,
    Challenge 13): Right rolled by the right foot, Left with the left one, the right foot taps the roll a 16th later,
    and Down with the left foot, no double step. The foot on the roll plays a note only once the other one has taken the
    roll from it, a footswitch with no note: at measure 33 of MIND (Maxx Simz #3, Challenge 12), under Down rolled,
    [U R] [L U] [U R] three 16ths apart are brackets of the right foot, the left one and the right one. Before each,
    the foot on the roll taps it a 16th after the bracket before, then the other one takes it (see ``_roll_cost``).

    The step is the largest number of rows that the gaps from the head to the last note under the roll are whole
    numbers of, halved down to ``ROLL_TAP``: how long after a note a tap of the roll comes, or how long before the next
    one. Read on the notes, not at all where another hold or roll goes on at the same time, which keeps both feet busy.
    """
    for row in rows:
        row.roll_col, row.roll_unit, row.roll_slot, row.roll_room_after = -1, 0, 0.0, False
        row.roll_end_col, row.roll_end_slot = -1, 0.0
        row.twin_roll = ()
        row.roll_heads = ()
    index = {row.row: i for i, row in enumerate(rows)}
    for head, tail, c in rolls:
        if head in index:
            rows[index[head]].roll_heads += ((c, tail),)
    for head, tail, c in rolls:
        # Two rolls at once, one per foot, with no note under them up to the end of both: the feet take turns tapping
        # them (see _tap_twin_rolls). Marked on the head of the second one, whichever started first. With a note
        # before the end of the other one, the roll left goes on under it, as any roll.
        i = index.get(head)
        if i is None:
            continue
        twins = []
        for other_head, other_tail, other in rolls:
            if other == c or not other_head <= head < other_tail or (other_head == head and other < c):
                continue
            # Notes that only start holds or rolls keep the stream going: at measure 3 of Mermaid Island (Tachyon
            # Alpha, Easy 16), Down rolled, Up rolled, then Left rolled while Up goes on: a 16th stream throughout.
            under = itertools.takewhile(lambda row: row.row < max(tail, other_tail), rows[i + 1:])
            if all(not row.note_mask & ~row.head_mask for row in under):
                twins.append((other, other_tail))
        if twins:
            # With a third roll going on, the others are kept too: a foot may hold two of them in a bracket.
            other, other_tail = twins[-1]
            rows[i].twin_roll = (c, tail, other, other_tail, tuple(twins[:-1]))
    claimed = [0] * len(rows)
    spans = []
    for head, tail, c in rolls:
        first = index.get(head)
        if first is None:
            continue
        span = []
        while first + len(span) + 1 < len(rows) and rows[first + len(span) + 1].row <= tail:
            span.append(first + len(span) + 1)
        if span:
            spans.append((first, span, tail, c))
            for i in span:
                claimed[i] += 1
    for first, span, tail, c in spans:
        chain = [first] + span
        unit = math.gcd(*(rows[b].row - rows[a].row for a, b in zip(chain, chain[1:])))
        slot = (rows[span[-1]].second - rows[first].second) * unit / (rows[span[-1]].row - rows[first].row)
        while slot >= ROLL_TAP and unit % 2 == 0:
            unit, slot = unit // 2, slot / 2
        for position, i in enumerate(span):
            if claimed[i] != 1 or rows[i].hold_mask & ~(1 << c):
                continue
            row = rows[i]
            row.roll_col, row.roll_unit, row.roll_slot = c, unit, slot
            following = rows[span[position + 1]].row if position + 1 < len(span) else tail + unit
            row.roll_room_after = following - row.row >= 2 * unit and tail - row.row >= unit
        last = span[-1]
        if rows[last].roll_col == c and tail - rows[last].row >= unit and last + 1 < len(rows):
            # The roll goes on a step past its last note: the foot on it taps it there, before the next row.
            after = rows[last + 1]
            after.roll_end_col, after.roll_end_slot = c, slot


def _mark_hold_relays(rows: list[Row]) -> None:
    """Flag the notes the foot on a hold may let go of it for, the other foot taking it back on the next note.

    Under a hold, a single note the foot holding it can't tap beside it (Up or Down when it holds the other one, or the
    side arrow across), then a stream's gap later a single note beside the hold: the foot on the hold leaves it for the
    first note, and the other foot takes it back in a bracket with the second, well within the game's hold window. At
    measure 146 of Tunnel Vision (High Chance of Stamtech, Medium 11 BT+, 163 BPM), Down held by the right heel from
    the bracket [D R]: Left, then Up with the right foot, which lets go of Down, then Left with the left foot, which
    brackets it with Down, a BR+FS. ``relay_mask`` is set on the first note, ``relay_take`` on the second. Only in
    charts written for brackets (see ``_search_feet``).
    """
    for row in rows:
        row.relay_mask = row.relay_take = 0
    heads: dict[int, Row] = {}
    for first, second in zip(rows, rows[1:]):
        for c in range(N):
            if first.head_mask & (1 << c):
                heads[c] = first
        held = first.hold_mask & second.hold_mask
        if (held not in SINGLE_NOTE_MASKS or first.note_count != 1 or second.note_count != 1 or second.new_start
                or first.note_mask not in SINGLE_NOTE_MASKS or second.note_mask not in SINGLE_NOTE_MASKS
                or first.head_mask or second.head_mask or not 0 < _gap(first, second) < FAST_GAP
                or round(second.hold_tail - second.second, GAP_DECIMALS) <= 0):
            continue
        column, first_arrow, second_arrow = (m.bit_length() - 1 for m in (held, first.note_mask, second.note_mask))
        head = heads.get(column)
        # The hold started in a bracket, and the take is the bracket on the other side of the held arrow: the feet
        # take turns on brackets. Not a hold started alone (Escape, ITL Online 2026, Challenge 12, m49), nor one
        # taken back in the same bracket (Shakkiiin!!, ITL Online 2026 Unlocks, Challenge 13, m80).
        if (head is None or head.note_count != 2 or head.note_mask not in JUMP_FOOT or not head.note_mask & held
                or JUMP_FOOT.get(held | second.note_mask) in (None, JUMP_FOOT[head.note_mask])):
            continue
        if not bracketable(column, first_arrow) and bracketable(column, second_arrow):
            first.relay_mask = held
            second.relay_take = held


def _mark_hold_switches(rows: list[Row]) -> None:
    """Flag the notes under a long hold that the foot holding it plays, the other foot stepping back onto the hold.

    Under a hold, two single notes a stream's gap apart (``FAST_GAP``), on two other arrows, are a pair the feet take
    turns on, as in any stream: the free foot plays the first one, the foot on the hold lets go of it for the second,
    and the free foot steps back onto the hold a gap later, before the next note and before the hold ends. That is
    a hold switch (HS, also called a wadat). On TECHNOPHOBIA (ITL Online 2026 Unlocks), measures 58 to 61, Up held
    from beat 1 under Left, Down, then Right, Down, then Left, Down in 16ths: three hold switches per hold, the feet
    alternating without a double step, and the mines on Left and Right at each step back tell the foot to leave its
    arrow for the hold. With the free foot playing every note, the engine read double steps in 16ths, free under a hold.

    When the hold ends before the step back, the foot holding it just lets go of it for the second note: the game's
    hold window covers the rest, and nobody steps back. That release may uncross the feet, which the step back of the
    pair before may have crossed: on Paradial Resonator (ITL Online 2026), measure 61, Right held, Up, Down, the left
    foot steps back onto Right (HS and XO), Down, then Up with the left foot, which lets go of Right, then Right.

    A pair stands alone, its note before slower than a stream or two of its gaps earlier: swung 16ths too (Gang-Plank
    Galleon, Tech-Bit Adventures 4, 1.5 then 0.8 of a 16th), but not a run of three notes or more, where the foot
    holding the arrow already plays every other one, tapping beside its hold. On Left or Right, the step back crosses the
    feet, or uncrosses them: the pair is a hold switch only when another pair of the same hold follows it, which
    brings them back. Alone, its second note is a tap beside the hold, as at measure 51 of Levitation Minneapolis,
    where the rest of the hold goes on in bracket taps. A player confirmed that this is what sets the two apart.

    A pair alone whose next note is on its first note's arrow again, the last before the hold ends, has the step back
    serve nothing (``lone_return``): the free foot would leave that arrow only to have the other foot go there, and the
    notes after the hold would come to the wrong foot. When the foot on the hold can bracket the second note, the hold
    switch is no longer the one the pair asks for, and the foot taps that note beside its hold. At measure 59 of Samba
    Do Brasil (Wister MEGAPACK 2 FINAL, Challenge 10), Down held by the right foot, Up, Right, Up, then Right held as
    Down ends: a bracket tap of the right toe, no hold switch, and no double step onto Right. Not when that note comes
    on the hold's tail row: the foot back on the hold lets go of it there, and the other one is free to play it. At
    measure 57 of Chronos (walk with you remix) (ITL Online 2026, Challenge 12), Down held, Up, Right, Up, Left, then Up
    as Down ends: two hold switches, the left foot on that Up, then Right and Left in turn.

    Read on the notes, before the first walk. ``hold_pair`` is set on the second note of the pair, ``pair_opening`` on
    the first, and ``ghost_row`` on the second too when there is a step back: its chart row, one gap after that note.
    The search then charges the free foot playing that note as a double step in a stream, and the holding foot tapping
    it beside its hold as any bracket tap, even in a chart written for brackets (see ``_action_cost``), unless that
    foot brackets the note's arrow already and the notes take turns on it up to the hold's end (``bracket_turns``).
    """
    for row in rows:
        row.ghost_row = -1
        row.hold_pair = row.pair_opening = row.bracket_turns = row.lone_return = False
        row.step_back = ()
    pairs: dict[int, bool] = {}  # second note of each pair: whether the foot steps back onto the hold after it
    for i in range(1, len(rows)):
        first, second = rows[i - 1], rows[i]
        held = second.hold_mask
        if (second.new_start or held not in SINGLE_NOTE_MASKS or first.hold_mask != held or second.head_mask
                or first.note_count != 1 or second.note_count != 1 or first.note_mask not in SINGLE_NOTE_MASKS
                or second.note_mask not in SINGLE_NOTE_MASKS or first.note_mask == second.note_mask
                or second.roll_col >= 0):
            # Under a roll, its own taps take turns already (see _mark_rolls).
            continue
        gap = _gap(first, second)
        if not 0 < gap < FAST_GAP:
            continue
        if i > 1:
            # The note before is out of the pair's stream: slower than a stream, or two of its gaps earlier.
            before = _gap(rows[i - 2], first)
            if before < FAST_GAP and before < 2 * gap - PAIR_TOLERANCE:
                continue
        if round(second.hold_tail - second.second, GAP_DECIMALS) <= gap:
            pairs[i] = False
        elif i + 1 == len(rows) or _gap(second, rows[i + 1]) >= 2 * gap - PAIR_TOLERANCE:
            pairs[i] = True
    for i, steps_back in pairs.items():
        first, second = rows[i - 1], rows[i]
        if steps_back and second.hold_mask in SIDE_NOTE_MASKS and not (i + 2 in pairs
                                                                      and rows[i + 2].hold_mask == second.hold_mask):
            continue
        second.hold_pair = first.pair_opening = True
        second.bracket_turns = _turns_on_a_bracket(rows, i)
        second.lone_return = (steps_back and i + 2 not in pairs and i + 1 < len(rows)
                              and rows[i + 1].note_mask == first.note_mask
                              and round(second.hold_tail - rows[i + 1].second, GAP_DECIMALS) > 0
                              and (i + 2 == len(rows)
                                   or round(rows[i + 2].second - second.hold_tail, GAP_DECIMALS) >= 0))
        if steps_back:
            second.ghost_row = 2 * second.row - first.row
            if i + 1 < len(rows):
                rows[i + 1].step_back = (second.hold_mask.bit_length() - 1, second.note_mask.bit_length() - 1,
                                         first.note_mask.bit_length() - 1)
        else:
            # The hold ends before the step back: the foot holding it may let go of it for the note.
            second.release_mask |= second.hold_mask


def _turns_on_a_bracket(rows: list[Row], index: int) -> bool:
    """Whether the notes under the hold of the pair whose second note is ``rows[index]`` take turns, from the pair's
    first note to the hold's end, between that note's arrow, beside the hold, and the others.

    The foot on the hold can bracket that arrow each time, and the other foot plays the rest: nothing calls for a hold
    switch. Under Right held at measure 47 of Godspeed (ITL Online 2026 Unlocks), Down, Up, Down, Up as the hold ends.
    Not under Down held at measure 29 of ELEVATOR OPERATOR (kiwi), where Up, Left, Up, Left come after the pair on
    Up and Right: out of reach of the foot on Down, they need the hold switch, or the free foot double steps.
    """
    held, beside = rows[index].hold_mask, rows[index].note_mask
    if not bracketable(held.bit_length() - 1, beside.bit_length() - 1):
        return False
    for k, row in enumerate(rows[index - 1:]):
        if not row.hold_mask & held or row.head_mask & held:
            break
        if row.note_count != 1 or row.note_mask not in SINGLE_NOTE_MASKS or (row.note_mask == beside) != (k % 2 == 1):
            return False
    return True


def _beside_figures(rows: list[Row]):
    """Each hold whose notes take turns between other arrows and one arrow beside it: (head row, the rows under it,
    the row where it ends or None, that arrow's mask). See ``_mark_beside_turns``."""
    for i, head in enumerate(rows):
        held = head.head_mask
        if held not in SINGLE_NOTE_MASKS:
            continue
        under = []
        tail = None
        for row in rows[i + 1:]:
            # The hold ends on its tail's row, not on a note shortly before it that its foot could let go of it for.
            ends = row.release_mask & held and round(row.hold_tail - row.second, GAP_DECIMALS) <= 0
            if not row.hold_mask & held or row.head_mask or ends:
                tail = row if row.release_mask & held else None
                break
            under.append(row)
        if len(under) < 4 or any(row.note_count != 1 or row.note_mask not in SINGLE_NOTE_MASKS for row in under):
            continue
        beside = under[1].note_mask
        if not bracketable(held.bit_length() - 1, beside.bit_length() - 1):
            continue
        if all((row.note_mask == beside) == (k % 2 == 1) for k, row in enumerate(under)):
            yield head, under, tail, beside


def _mark_beside_turns(rows: list[Row]) -> None:
    """Flag the notes beside a hold that the foot holding it plays in turn (``beside_turn``).

    From the row after the hold's head to the one before its tail, single notes take turns between other arrows and
    one arrow the holding foot brackets beside its hold, the other arrows first: the free foot plays those, the holding
    foot taps the bracket arrow with its other part. At measure 19 of Godspeed (ITL Online 2026 Unlocks, Challenge 12),
    Left held from a bracket with Up, Right, Down, Right, Down, Right, Down, then Up on the hold's tail row: the left
    foot taps every Down, the right one plays Right and the Up after. The engine forgives the free foot's double step
    under a hold, so the search had the right foot kick switch onto the last Down, leaving the Up to the left toe and
    the Left after it to the left heel, a double step of its own. In a chart written for brackets, the free foot
    playing such a note pays a double step (see ``_action_cost``). Elsewhere, see ``_mark_beside_holders``.

    The pairs under such a hold are no hold switches (see ``_mark_hold_switches``): the holding foot plays the note of
    each on that arrow, its turn. Their marks are cleared.
    """
    for row in rows:
        row.beside_turn = row.beside_tail = row.beside_paired = row.beside_toe = row.beside_kept = False
    for head, under, tail, beside in _beside_figures(rows):
        for row in under[1::2]:
            row.beside_turn = True
        if tail is not None and len(under) % 2 == 0:
            tail.beside_tail = True
        for row in under + ([tail] if tail is not None else []):
            row.hold_pair = row.pair_opening = row.bracket_turns = row.lone_return = False
            row.ghost_row = -1
            row.step_back = ()


def _mark_beside_holders(rows: list[Row]) -> bool:
    """After the first walk, the reference one: the holds of ``_mark_beside_turns`` that the walk gives to the foot that
    brackets their arrow. Return whether there is any. The flags act outside a chart written for brackets only.

    On those, the free foot playing a turn pays a double step (``beside_paired``), so does the free foot playing the
    note of the hold's tail row after a turn (``beside_kept``), and the toe may keep the hold between the turns
    (``beside_toe``), as it may in a chart written for brackets: the engine puts a foot alone on a hold back on its
    heel, and its next turn would cost a move off the hold. At measures 25 to 28 of Clumsy Communication (ITG Tag
    Tournament 2024, Challenge 10, 100 BPM), Down, Up, Down, then Up held, the side arrow beside them at each turn of
    the holding foot: only bracket taps. In 16ths at measures 10 to 12 of Rainbow Road (Tech-Bit Adventures 4,
    Challenge 11). The pairs among those notes, read as hold switches, gave the free foot double steps and crossovers.

    Not on a hold the walk gives to the other foot, which can't bracket that arrow: there the notes before decide, and
    the free foot simply plays the notes beside it. Charging it there, the search crossed the feet measures earlier to
    bring the bracket foot onto the hold: at measure 19 of The Island (MaxNRG remix) (Favorites, Hard 14), the right
    foot plays Right again at beat 3.50, and holds the Down of measure 21, Up and Left taking turns beside it.

    Read on the reference walk, not on the one of a profile: a profile that rules out a crossover the reference walk
    makes on a turn (the left foot on Right at measure 23 beat 1.50 of Clumsy Communication, before these flags) moves
    the hold to the other foot, and that walk would no longer show the bracket foot on it. A player who avoids
    crossovers reads the bracket taps all the same.
    """
    found = False
    for head, under, tail, beside in _beside_figures(rows):
        held = head.head_mask.bit_length() - 1
        part = under[1].columns[held]
        if part == NONE:
            continue
        side = SIDE_ARROWS[0] if _is_left(part) else SIDE_ARROWS[1]
        if side not in (held, beside.bit_length() - 1):
            continue
        found = True
        for row in under[1::2]:
            row.beside_paired = True
        for row in under:
            row.beside_toe = True
        if tail is not None and tail.beside_tail:
            tail.beside_kept = True
    return found


def _land_jumps(rows: list[Row]) -> None:
    """Have a jump on Up and Down put each foot on the arrow of its next note there (``jump_repeat``).

    Both feet move on such a jump, and either can land on either arrow, so the note after it decides: the foot that
    plays it lands there, then jacks it. The search lets the other foot take it, a footswitch the engine charges almost
    nothing for in 8ths, since the foot it knocks off the arrow then moves for free: at measure 30 of Truth Be Known
    (Wister MEGAPACK, Challenge 11, 148 BPM), ``[L R] [D U] D R`` put the right foot on Down, then the left one took
    it, where a player lands the left foot on Down. Which foot plays the note stays as the search found it, as it
    settles the notes after it: a rule in the search moved the change of foot further on instead, and crossed the feet
    there (Hold Me, ITL Online 2026, m58). Only when landing that way doesn't put a foot on an arrow where the other
    one stood on the row before, its note or a part resting there: ``U [D U] D`` with the left foot on both single
    notes changes feet on Up or on Down either way, and after Down with the right foot then Right with the left one
    crossing over, the left foot doesn't come down onto Down where the right one stands (Condor, DDR 2013, m26).
    """
    swapped = {LEFT_HEEL: RIGHT_HEEL, RIGHT_HEEL: LEFT_HEEL, LEFT_TOE: RIGHT_TOE, RIGHT_TOE: LEFT_TOE, NONE: NONE}
    for i in range(1, len(rows)):
        jump, row = rows[i - 1], rows[i]
        if not row.jump_repeat:
            continue
        c = row.note_mask.bit_length() - 1
        if NONE in (jump.columns[c], row.columns[c]) or _is_left(jump.columns[c]) == _is_left(row.columns[c]):
            continue
        landed = tuple(swapped[part] for part in jump.columns)
        before = rows[i - 2] if i > 1 and not jump.new_start else None
        if before is not None and any(before.columns[d] != NONE and _is_left(before.columns[d]) != _is_left(landed[d])
                                      for d in UP_ARROWS + DOWN_ARROWS):
            continue
        jump.columns = landed
        jump.where = [INVALID] * 5
        for d in range(N):
            if jump.note_mask & (1 << d):
                jump.where[landed[d]] = d


def _untwist(rows: list[Row]) -> None:
    """Put the heel and the toe of each foot the right way round: the toe toward Up, as a player stands.

    The engine weighs each part on its own: its moves, its jacks. A foot on the same two arrows then costs more or
    less depending on which part is where, and the search may keep a heel on Left with the toe on Down. Which foot plays
    each arrow stays as the search found it: only the names of its parts change.
    """
    for row in rows:
        columns = list(row.columns)
        for heel, toe in ((LEFT_HEEL, LEFT_TOE), (RIGHT_HEEL, RIGHT_TOE)):
            if heel in columns and toe in columns:
                h, t = columns.index(heel), columns.index(toe)
                if COLUMNS[t][1] < COLUMNS[h][1]:
                    columns[h], columns[t] = toe, heel
        if tuple(columns) != row.columns:
            row.columns = tuple(columns)
            row.where = [INVALID] * 5
            for c in range(N):
                if row.note_mask & (1 << c):
                    row.where[columns[c]] = c


def _leans_on_sideswitches(rows: list[Row]) -> bool:
    """Whether the walk alone already puts ``SIDESWITCH_CHART`` sideswitches or more in every 100 rows.

    That is where the authors who tag their charts SS write them, and where the others almost
    never do (see docs/ANALYSE.md). It is the whole chart's, a long silence included. It needs
    a reading made without the flags of a second one.
    """
    sideswitches = tech_counts(rows)[0]["sideswitches"]
    return sideswitches >= CHART_SIDESWITCHES and sideswitches * 100 >= SIDESWITCH_CHART * len(rows)


def _leans_on_footswitches(rows: list[Row]) -> bool:
    """Whether the walk alone already puts ``FOOTSWITCH_CHART`` footswitches or more in every 100 rows, in streams.

    Only the footswitches under ``FAST_GAP`` count: slower ones are as free as a jack for the engine, which picks
    either by the distance it saves, so they say nothing of the chart. These follow the tags (see docs/ANALYSE.md).
    It needs a reading made without the flags of a second one.
    """
    annotations = tech_counts(rows)[1]
    fast = sum(tech.count("FS") for i, tech in enumerate(annotations)
               if i and not rows[i].new_start and _gap(rows[i - 1], rows[i]) < FAST_GAP)
    return fast >= CHART_FOOTSWITCHES and fast * 100 >= FOOTSWITCH_CHART * len(rows)


def _leans_on_brackets(rows: list[Row]) -> bool:
    """Whether the walk alone already reads ``BRACKET_CHART`` of the adjacent jumps or more as brackets.

    That is where the authors who tag their charts BR or BXF write them, and where the others almost
    never do (see docs/ANALYSE.md). A hold on one of the arrows doesn't matter. It needs a reading made
    without the flags of a second one.
    """
    jumps = [row for row in rows if row.note_mask in JUMP_FOOT]
    brackets = sum(_is_bracket(row) for row in jumps)
    return brackets >= CHART_BRACKETS and brackets >= BRACKET_CHART * len(jumps)


def _same_foot_moves(first: State, second: State) -> bool:
    """Whether a foot moves in both states, so that they don't alternate."""
    return any((first.moved[heel] or first.moved[toe]) and (second.moved[heel] or second.moved[toe])
               for heel, toe in ((LEFT_HEEL, LEFT_TOE), (RIGHT_HEEL, RIGHT_TOE)))


def _crossed(state: State) -> bool:
    """Whether the right foot stands left of the left foot."""
    if state.where[LEFT_HEEL] == INVALID or state.where[RIGHT_HEEL] == INVALID:
        return False
    return (average(state.where[RIGHT_HEEL], state.where[RIGHT_TOE])[0]
            < average(state.where[LEFT_HEEL], state.where[LEFT_TOE])[0])


def _leaves_its_holds(initial: State, placement: tuple[int, ...], released: int) -> bool:
    """Whether the foot hitting this single note is the one that held every released arrow, coming from them.

    Not when its other part already stands on the note's arrow: that's a jack of a bracket, not a release.
    """
    column = next(c for c in range(N) if placement[c] != NONE)
    hitting = placement[column] in (LEFT_HEEL, LEFT_TOE)
    if initial.combined[column] != NONE and (initial.combined[column] in (LEFT_HEEL, LEFT_TOE)) == hitting:
        return False
    return all(initial.combined[c] != NONE and (initial.combined[c] in (LEFT_HEEL, LEFT_TOE)) == hitting
               for c in range(N) if released & (1 << c))


def _held_by_its_toe(initial: State, placement: tuple[int, ...], row: Row) -> tuple[int, ...]:
    """The placement, with each hold that a toe holds kept by that toe while its foot plays nothing else.

    The engine places a foot alone on a hold with its heel: after ``[L U]`` with Up held, the left heel would leave
    Left for Up on the next row, and tap Left again in a hurry, as if it had just stepped. It never left Left: the toe
    holds Up and the heel rests beside it, a bracket still. At measure 49 of Godspeed (ITL Online 2026 Unlocks,
    Challenge 12 FX BT+), the left foot holds Up that way and its heel taps Left in turn, with no double step.
    Only when the heel's arrow comes next under that hold: elsewhere the engine's reading stays. The engine still
    charges that move of the heel onto the hold, and our corrections rely on it: without it, a bracket holding with its
    toe would cost less than the plain jump, and the free foot would double step under the hold for nothing.
    """
    kept = None
    for c in range(N):
        heel = placement[c]
        if not row.hold_mask & (1 << c) or heel not in (LEFT_HEEL, RIGHT_HEEL):
            continue
        toe = OTHER_PART[heel]
        rest = initial.where[heel]
        if (initial.combined[c] == toe and rest not in (INVALID, c) and placement[rest] == NONE and toe not in placement
                and row.next_mask & (1 << rest) and row.next_hold_mask & (1 << c)):
            kept = kept or list(placement)
            kept[c] = toe
    return tuple(kept) if kept else placement


def _with_toes_on_holds(initial: State, permutations: list[tuple[int, ...]], row: Row) -> list[tuple[int, ...]]:
    """The placements of a row, and next to each one the same with its holds kept by their toes (``_held_by_its_toe``).

    Both stay: the search keeps the toe on the hold where it costs less, as when its heel taps beside it again. In a
    chart written for brackets only, like the bracket taps it makes cheaper (see ``_action_cost``): elsewhere a tap
    beside a hold costs what the engine says, and keeping the toe there only moved brackets and double steps around.
    """
    kept = [_held_by_its_toe(initial, placement, row) for placement in permutations]
    return permutations + [placement for placement, original in zip(kept, permutations) if placement is not original]


def _permutations_of(table: dict[int, list[tuple[int, ...]]], row: Row) -> list[tuple[int, ...]]:
    permutations = table.get(row.note_mask | row.hold_mask)
    return permutations if permutations is not None else table.get(row.note_mask, [])


def _search_feet(rows: list[Row], engine: bool) -> bool:
    """Run the cheapest-path search.

    A single note after a long silence starts over from no foot at all, like the first row
    of a chart: Left and Right go to the foot of their side, and the notes after Up or Down
    choose its foot. Nothing ties it to the feet before the silence, so what comes before
    simply ends on its cheapest state, or when several cost the same, the one the next foot
    alternates with. A jump keeps its reading, since both feet move anyway, unless a line of
    mines came before it: such a line starts over whatever follows.

    The foot on a hold may leave it for a single note within ``HOLD_RELEASE`` of its tail, which the
    engine doesn't allow: the game still counts the hold, so a hold ending on the row of the next note
    of its foot doesn't pin that foot. Not to cross the feet, nor to uncross them: a release isn't a way
    out of a crossover the feet got into.
    """
    if not rows:
        return False
    table = ENGINE_PERMUTATIONS if engine else PERMUTATIONS
    # Each entry: {state index: (total cost, previous state index)}
    history: list[dict[int, tuple[float, int]]] = []
    previous_nodes: list[tuple[State, float]] = [(_INITIAL, 0.0)]
    previous_second = rows[0].second - NEW_START_GAP
    if engine:
        # The engine's seconds and costs are C floats: on paths that cost almost the same, their rounding
        # decides which one it keeps, so its float arithmetic is reproduced here.
        previous_second = f32(rows[0].engine_second - NEW_START_GAP)
    placements_of: list[dict[int, tuple[int, ...]]] = []

    previous: Optional[Row] = None
    before: Optional[Row] = None
    for row in rows:
        # A bracket that takes an arrow from the other foot only to play the next note with the same foot gains
        # nothing, unless a rule wants that bracket or a mine asks for the footswitch: ``R [LU] L`` is a jump.
        # Nor when the chart's style has the feet take turns on that bracket and the one before it.
        row.after_jump = previous is not None and bin(previous.note_mask).count("1") >= 2 and not row.new_start
        row.after_plain_jump = (previous is not None and row.note_mask in SINGLE_NOTE_MASKS and not row.new_start
                                and previous.note_mask in JUMP_FOOT and previous.note_count == 2
                                and not previous.bracket_wanted and not previous.mine_mask
                                and not _turn_of_brackets(before, previous))
        before, previous = previous, row
        variants = [(row, _permutations_of(table, row), 0)]
        releasable = row.release_mask | (row.relay_mask if row.bracket_style else 0)
        if not engine and releasable and row.note_mask in SINGLE_NOTE_MASKS:
            # The foot on a hold ending here can leave it for this note, or keep it: each choice is a row of its own.
            # So can the foot on a hold the other one takes back on the next note (``_mark_hold_relays``).
            subset = releasable
            while subset:
                released = replace(row, hold_mask=row.hold_mask & ~subset)
                variants.append((released, _permutations_of(table, released), subset))
                subset = (subset - 1) & releasable
        second = row.engine_second if engine else row.second
        elapsed = f32(second - previous_second) if engine else round(second - previous_second, GAP_DECIMALS)
        best: dict[int, tuple[float, int]] = {}
        placed: dict[int, tuple[int, ...]] = {}
        nodes = previous_nodes
        endings: list[State] = []
        if row.new_start:
            elapsed = NEW_START_GAP
            # Every path goes through here, so the total can start again, which keeps float noise
            # from the notes before out of the ties after.
            lowest = min(total for _, total in previous_nodes)
            endings = [state for state, total in previous_nodes if total - lowest < 1e-6]
            nodes = [(_INITIAL, 0.0)]
        for initial, total in nodes:
            for variant, permutations, released in variants:
                if not engine and variant.hold_mask and (variant.bracket_style or variant.beside_toe):
                    permutations = _with_toes_on_holds(initial, permutations, variant)
                for placement in permutations:
                    if released and not _leaves_its_holds(initial, placement, released):
                        continue
                    result = _result_state(initial, placement, variant.hold_mask)
                    # On a pair under a hold, letting go of it may uncross the feet that its step back crossed.
                    if released and (_crossed(result) or (_crossed(initial) and not row.hold_pair)):
                        continue
                    if engine:
                        candidate = f32(total + engine_action_cost(initial, result, placement, variant, elapsed))
                    else:
                        candidate = total + _action_cost(initial, result, placement, variant, elapsed, engine)
                    existing = best.get(result.index)
                    if existing is None or candidate < existing[0]:
                        origin = min(endings, key=lambda end: _same_foot_moves(end, result)) if endings else initial
                        best[result.index] = (candidate, origin.index)
                        placed[result.index] = placement
        if not best:
            return False
        history.append(best)
        placements_of.append(placed)
        previous_nodes = [(_state_list[i], v[0]) for i, v in best.items()]
        previous_second = second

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


def _foot_changed(c: int, current: Row, previous: Row) -> bool:
    now, before = current.columns[c], previous.columns[c]
    if now == NONE or before == NONE:
        return False
    return before != now and OTHER_PART[before] != now


def _is_footswitch(c: int, current: Row, previous: Row, elapsed: float, cutoff: float = FOOTSWITCH_CUTOFF) -> bool:
    # Only columns with a note on both rows count.
    if not current.note_mask & (1 << c) or not previous.note_mask & (1 << c):
        return False
    return elapsed < cutoff and _foot_changed(c, current, previous)


def _is_kickswitch(c: int, current: Row, previous: Row, elapsed: float, engine: bool = True) -> bool:
    """A note on an arrow the other foot was still holding on the row before.

    The hold pinned that foot on the arrow, so this foot has to take its place.
    The arrow has no note on the row before, which is why it isn't a footswitch.
    Outside the engine's reading, not when the hold ended on the row before, where the foot that held it hit a note:
    the hold over, that foot left the arrow for the note, and nobody stands there any more. At measure 31 of Hopes And
    Dreams (Tech-Bit Adventures 4, Challenge 12), the right foot steps onto Down after the left one hit Left as its roll
    there ended. 11 % of these are in the charts tagged KS, against 80 % of the other kick switches. A foot that only
    held its hold to its end still stands on the arrow: the other foot taking it is a kick switch (CYBERDREAM m26).
    """
    if not current.note_mask & (1 << c) or not previous.hold_mask & (1 << c):
        return False
    if not engine and previous.release_mask & (1 << c):
        holder = previous.columns[c]
        parts = (LEFT_HEEL, LEFT_TOE) if holder in (LEFT_HEEL, LEFT_TOE) else (RIGHT_HEEL, RIGHT_TOE)
        if any(previous.where[part] != INVALID for part in parts):
            return False
    return elapsed < KICKSWITCH_CUTOFF and _foot_changed(c, current, previous)


def _both_feet_hit(row: Row) -> bool:
    """Whether both feet hit notes on this row: a jump, a bracket of one foot included."""
    return (any(row.where[f] != INVALID for f in (LEFT_HEEL, LEFT_TOE))
            and any(row.where[f] != INVALID for f in (RIGHT_HEEL, RIGHT_TOE)))


def _mean_x(row: Row, parts: tuple[int, int]) -> Optional[float]:
    """Where a foot stands across the pad after the row, holds and resting parts included: None when nowhere."""
    xs = [COLUMNS[c][0] for c in range(N) if row.columns[c] in parts]
    return sum(xs) / len(xs) if xs else None


def _crossing_after_jump(row: Row, previous: Row) -> str:
    """The kind of crossover of a single foot's step right after a jump of both feet, while the other foot holds an
    arrow of that jump, or "" when it isn't one. Without the hold, the game's count stands."""
    left, right = (LEFT_HEEL, LEFT_TOE), (RIGHT_HEEL, RIGHT_TOE)
    def hits(r: Row, parts: tuple[int, int]) -> bool:
        return any(r.where[f] != INVALID for f in parts)
    if not (hits(previous, left) and hits(previous, right)) or hits(row, left) == hits(row, right):
        return ""
    holding = right if hits(row, left) else left
    if not any(row.hold_mask & (1 << c) and row.columns[c] in holding for c in range(N)):
        return ""
    xs = [_mean_x(row, left), _mean_x(row, right), _mean_x(previous, left), _mean_x(previous, right)]
    if None in xs:
        return ""
    left_now, right_now, left_before, right_before = xs
    if right_now >= left_now or right_before < left_before:
        return ""
    full = right_before > left_now if hits(row, right) else left_before < right_now
    return "full_crossovers" if full else "half_crossovers"


def _crossing_under_hold(row: Row, previous: Row) -> str:
    """The kind of crossover of a foot's second step in a row, while the other foot keeps holding an arrow, or "".

    The game counts a crossover only after a step of the other foot, and this one is a double step: the free foot
    under a hold, on Left then Right while the right foot holds Up. It crosses the feet all the same."""
    left, right = (LEFT_HEEL, LEFT_TOE), (RIGHT_HEEL, RIGHT_TOE)
    def hits(r: Row, parts: tuple[int, int]) -> bool:
        return any(r.where[f] != INVALID for f in parts)
    if row.parity_notes != 1 or previous.parity_notes != 1 or hits(row, left) != hits(previous, left):
        return ""
    holding = right if hits(row, left) else left
    if not any(row.hold_mask & previous.hold_mask & (1 << c) and row.columns[c] in holding
               and previous.columns[c] in holding for c in range(N)):
        return ""
    xs = [_mean_x(row, left), _mean_x(row, right), _mean_x(previous, left), _mean_x(previous, right)]
    if None in xs:
        return ""
    left_now, right_now, left_before, right_before = xs
    if right_now >= left_now or right_before < left_before:
        return ""
    full = right_before > left_now if hits(row, right) else left_before < right_now
    return "full_crossovers" if full else "half_crossovers"


def _hold_switch(row: Row, previous: Row) -> tuple[int, int]:
    """On a note that a pair under a hold makes a hold switch (``ghost_row``): the held arrow and the foot that steps
    back onto it, as a heel, when the foot that held it plays the note. ``(INVALID, NONE)`` otherwise."""
    if row.ghost_row < 0:
        return INVALID, NONE
    held = next(c for c in range(N) if row.hold_mask & (1 << c))
    before, now = previous.columns[held], row.columns[held]
    if NONE in (before, now) or (before in (LEFT_HEEL, LEFT_TOE)) == (now in (LEFT_HEEL, LEFT_TOE)):
        return INVALID, NONE
    gone = (LEFT_HEEL, LEFT_TOE) if before in (LEFT_HEEL, LEFT_TOE) else (RIGHT_HEEL, RIGHT_TOE)
    if not any(row.where[f] != INVALID for f in gone):
        return INVALID, NONE
    return held, RIGHT_HEEL if gone[0] == LEFT_HEEL else LEFT_HEEL


def _feet_of_notes(row: Row) -> set[bool]:
    """The feet hitting the notes of a reading's row, as ``_is_left``."""
    return {_is_left(row.columns[c]) for c in range(N) if row.note_mask & (1 << c) and row.columns[c] != NONE}


def _mark_roll_ghosts(rows: list[Row]) -> None:
    """Place the taps on each roll that a reading makes, which have no note: ``roll_ghosts`` (see ``_roll_cost``).

    The foot on the roll taps it a step after each note of the other foot that this foot follows with a note of its own,
    as long as the roll goes on: every press that keeps the roll alive is a step. When the roll changes feet between
    two notes, the other foot takes it a step before the note, a footswitch with no note (SS on Left or Right), after a
    tap of the foot on it a step after the note before, if that one was the other foot's and the take comes within a
    double step of it. With no time for that, the foot on the roll lets go of it for the note (``roll_let_go``), and
    the other one steps back onto it a step after: a hold switch (HS). A step of the roll's stream that doesn't fit
    between the notes is halved, or the taps share the gap evenly. When the roll goes on past its last note, the foot on
    it taps it a step after that note, if the other foot played it (``roll_end_col``). Each tap is kept on the row of a
    note next to it.
    """
    for row in rows:
        row.roll_ghosts = []
        row.roll_let_go = False
    holder: Optional[bool] = None  # the foot on the roll, as _is_left: None when no foot is on it
    for i, (previous, row) in enumerate(zip(rows, rows[1:])):
        c = row.roll_col
        before, hitting = _feet_of_notes(previous), _feet_of_notes(row)
        gap, rows_between = _gap(previous, row), row.row - previous.row

        def tap(seconds: float, foot: bool, column: int) -> None:
            """A tap of ``foot`` on the roll, ``seconds`` after the note before."""
            nonlocal holder
            tech = [] if holder == foot else ["HS"] if holder is None else ["SS" if column in SIDE_ARROWS else "FS"]
            at = previous.row + round(rows_between * seconds / gap) if gap > 0 else previous.row
            row.roll_ghosts.append((at, column, LEFT_HEEL if foot else RIGHT_HEEL, tech))
            holder = foot

        if previous.twin_roll:
            # Two rolls at once with no note under them: their own taps fill the gap.
            _tap_twin_rolls(previous, row, _twin_taps_together(rows, i))
            holder = None
            continue
        end = row.roll_end_col
        if end >= 0 and previous.roll_col == end and holder is not None and len(before) == 1 and holder not in before:
            # The roll went on past the note before, the other foot's: the foot on it taps it a step after that note.
            tap(row.roll_end_slot, holder, end)
        if c < 0:
            continue
        if previous.roll_col != c:
            # The row before is the roll's head.
            holder = _is_left(previous.columns[c]) if previous.columns[c] != NONE else None
        now = _is_left(row.columns[c]) if row.hold_mask & (1 << c) and row.columns[c] != NONE else None
        if len(before) != 1 or len(hitting) != 1 or holder is None:
            holder = now
            continue
        (played,), (left,) = before, hitting

        if now is not None and now != holder and now != left:
            # The roll changes feet before the note: the other foot takes it a step before, or right after the note.
            # When that foot played the note before, the foot on the roll taps it first, a step after that note.
            retap = played == now
            if gap >= (1.5 if retap else 1.0) * FAST_GAP:
                if retap:
                    fits = _steps(row, gap) >= 3
                    tap(row.roll_slot if fits else gap / 3, holder, c)
                    tap(gap - row.roll_slot if fits else 2 * gap / 3, now, c)
                else:
                    tap(gap - _tap_after(row, gap), now, c)
            else:
                row.roll_let_go = True
                holder = None
                tap(gap + row.roll_slot, now, c)
        elif played == left and played != holder and gap >= FAST_GAP:
            tap(_tap_after(row, gap), holder, c)
        holder = now
    if rows and rows[-1].twin_roll:
        _tap_twin_rolls(rows[-1], rows[-1], _twin_taps_together(rows, len(rows) - 1))
    _keep_rolls_alive(rows)


def _twin_taps_together(rows: list[Row], i: int) -> bool:
    """Whether the feet tap the rolls of ``rows[i]``'s ``twin_roll`` together, on every 16th, rather than in turns.

    Taking turns in 16ths, each foot presses its own roll every 8th: when an 8th is longer than ``ROLL_WINDOW``, the
    rolls would drop, so both feet tap theirs on every 16th, jumps. At measure 39 of Last Man Standing (In The Groove
    Rebirth, Challenge 11, 64 BPM), Right rolled by the right foot, Left rolled by the left one a dotted 8th later, Up
    rolled on the next 8th: the right foot taps Right in 16ths, then both feet together once the left one comes in, and
    the right foot brackets Up with Right. The 8th is timed from the row before the head to the head: a stop under the
    rolls is not their pace (Y2Z, In The Groove 3, Edit 11, m51), and Last Man Standing goes back to 128 BPM on the
    rolls' tails.
    """
    if i == 0:
        return False
    head, before = rows[i], rows[i - 1]
    eighth = (head.second - before.second) / (head.row - before.row) * ROWS_PER_BEAT / 2
    return round(eighth - ROLL_WINDOW, GAP_DECIMALS) > 0


def _keep_rolls_alive(rows: list[Row]) -> None:
    """Add the taps a roll needs when it would drop between two presses: longer than ``ROLL_WINDOW`` with no press.

    The foot that pressed it last taps it again, at even steps, halving the gap until each one fits in the window, as
    long as it plays no note before the next press. At measure 5 of Esperanza (In The Groove 3, Expert 9, 147 BPM), as
    numbered by the editor, Up rolled by the left foot for a beat, its tail on a note of the right foot, no note under
    it: one press would drop it, 0.41 s, so the left foot taps it again an 8th after its head. The same at measure 6,
    with the right foot. Each tap is kept on the next row.
    """
    taps_on: dict[int, list[tuple[int, bool]]] = {}
    for row in rows:
        for at, column, part, _ in row.roll_ghosts:
            taps_on.setdefault(column, []).append((at, _is_left(part)))
    for taps in taps_on.values():
        taps.sort()

    def second_at(at: int, i: int) -> float:
        """The time of a chart row, from the rows around it, looked for from ``rows[i]`` on."""
        while i + 1 < len(rows) and rows[i + 1].row <= at:
            i += 1
        a, b = rows[i], rows[min(i + 1, len(rows) - 1)]
        if b.row == a.row:
            return a.second
        return a.second + (b.second - a.second) * (at - a.row) / (b.row - a.row)

    for start, head in enumerate(rows):
        for c, tail in head.roll_heads:
            if head.columns[c] == NONE:
                continue
            presses = [(head.row, _is_left(head.columns[c]))]
            presses += [(at, foot) for at, foot in taps_on.get(c, ()) if head.row < at < tail]
            ends = [at for at, _ in presses[1:]] + [tail]
            for (at, foot), until in zip(presses, ends):
                gap = second_at(until, start) - second_at(at, start)
                if round(gap - ROLL_WINDOW, GAP_DECIMALS) <= 0:
                    continue
                between = itertools.takewhile(lambda row: row.row < until, rows[start + 1:])
                if any(row.row > at and foot in _feet_of_notes(row) for row in between):
                    continue
                pieces = 2
                while round(gap / pieces - ROLL_WINDOW, GAP_DECIMALS) > 0:
                    pieces *= 2
                for k in range(1, pieces):
                    tap = at + round((until - at) * k / pieces)
                    after = next((row for row in rows[start + 1:] if row.row > tap), rows[-1])
                    after.roll_ghosts.append((tap, c, LEFT_HEEL if foot else RIGHT_HEEL, []))
    for row in rows:
        row.roll_ghosts.sort(key=lambda ghost: ghost[0])


def _tap_twin_rolls(head: Row, after: Row, together: bool = False) -> None:
    """The taps of two rolls at once, one per foot, with no note under them (``twin_roll``), kept on ``after``.

    The feet take turns in 16ths, each on its own roll, from the head of the second roll: a stream with no note, or
    both tap on every 16th, ``together``, when an 8th is too long for a roll (see ``_twin_taps_together``). At
    measure 60 of GOCHA GOCHA Ensemble (ITL Online 2026, Challenge 13), Right rolled, Left rolled a 16th later, both to
    the same tail: right, left, right, left... as a player plays it. The foot of the roll that started first taps first,
    or the right one on a jump. Once a roll is over, its foot skips its turns, and the other one goes on tapping its own
    roll at its turns, up to its end or the next note: the note after it is the other foot's step of the stream, no
    double step.
    """
    own, own_tail, other, other_tail, more = head.twin_roll
    if head.columns[own] == NONE:
        return
    mate, mate_tail = -1, -1
    # With a third roll, the foot of the new roll may hold another one in a bracket, and the other foot the third: the
    # bracket taps both its arrows at its turns, the other foot its own roll at the others. At measure 113 of Cry For
    # Eternity (Dragonforce 2013 (2024), Hard 15), Right and Down rolled by the right foot and the left one, taking
    # turns in 16ths, then Up rolled by the right toe: the right foot taps Up and Right together, the left one Down.
    held = [(column, tail) for column, tail in ((other, other_tail),) + more if head.columns[column] != NONE]
    same = [(column, tail) for column, tail in held if _is_left(head.columns[column]) == _is_left(head.columns[own])]
    apart = [(column, tail) for column, tail in held if _is_left(head.columns[column]) != _is_left(head.columns[own])]
    if same and apart:
        (mate, mate_tail), (other, other_tail) = same[0], apart[0]
    feet = {own: head.columns[own], other: head.columns[other]}
    # When the foot of the new roll held the other one, the other foot takes that one on its first turn, a footswitch
    # with no note (Mermaid Island m4: Left rolled by the left foot, which held Up rolled; the right foot takes Up).
    # Not two rolls started together in one foot's bracket (Kiss Me, Wister MEGAPACK 2, m87).
    take = feet[other] == NONE or _is_left(feet[own]) == _is_left(feet[other])
    if take and head.head_mask & (1 << other):
        return
    if take:
        feet[other] = LEFT_HEEL if not _is_left(feet[own]) else RIGHT_HEEL
    tails = {own: own_tail, other: other_tail}
    own_tail = max(own_tail, mate_tail)
    first_head = not head.head_mask & (1 << other)  # the other roll started before this row
    turn = other if first_head or not _is_left(feet[other]) else own
    step = ROWS_PER_BEAT // 4
    at = head.row + step
    end = min(max(own_tail, other_tail), after.row if after is not head else math.inf)
    # Each turn of the stream is a foot's on a roll: (roll, foot). A roll handed over moves to the other turn.
    slots = {own: own, other: other}
    if mate >= 0 and (turn == other or together) and head.row < mate_tail:
        # The new roll comes on the turn of the foot that holds the other one with it: it presses both, a bracket.
        head.roll_ghosts.append((head.row, mate, LEFT_HEEL if _is_left(feet[own]) else RIGHT_HEEL, []))
    next_feet = _feet_of_notes(after) if after is not head else set()
    if take and turn == other and at + step >= end and next_feet == {_is_left(feet[other])} and not together:
        # The take would be that foot's only step before its own note, a double step: it leaves the roll where it is
        # (Chromatic Blitz, Tachyon Alpha, Challenge 14, m18).
        return
    taps = []
    while at < end:
        for foot_turn in (turn, own if turn == other else other) if together else (turn,):
            column = slots[foot_turn]
            part = LEFT_HEEL if _is_left(feet[column]) else RIGHT_HEEL
            if at < tails[column]:
                tech = []
                if take and column == other:
                    tech = ["SS" if other in SIDE_ARROWS else "FS"]
                    take = False
                taps.append((at, column, part, tech))
                if column == own and at < mate_tail:
                    taps.append((at, mate, part, []))
            else:
                # This foot's roll is over. When the next note is the other foot's, which holds a roll that goes on
                # past it, this one takes that roll at its turn, a footswitch with no note, and the other one is free
                # for its note: at measure 56 of Hands Up (In The Groove 3, Medium 7), Down rolled by the left foot,
                # Right by the right one until 3.00, then Up rolled at 3.50: the right foot takes Down.
                partner = own if foot_turn == other else other
                kept = slots[partner]
                if (at < tails[kept] and tails[kept] > end and next_feet == {_is_left(feet[kept])}
                        and _is_left(feet[kept]) != _is_left(part)):
                    taps.append((at, kept, part, ["SS" if kept in SIDE_ARROWS else "FS"]))
                    feet[kept] = part
                    slots[foot_turn], slots[partner] = kept, column
        turn = own if turn == other else other
        at += step
    if taps and after is not head and after.row > head.row and not together:
        # The next note is the foot's that tapped last, a double step from that tap: the player leaves it out, that
        # roll tapped two steps before it ends, or not at all when it is that short. The next note follows the other
        # foot's tap, or an earlier one of its own. Not when the foot stands on the note's arrow already, in a bracket
        # with its roll: at measure 3 of Mermaid Island, the left foot on Left held and Up rolled taps Up, then Left
        # rolled with the heel that held Left, a double step in place.
        last, column, part, _ = taps[-1]
        since = (after.second - head.second) * (after.row - last) / (after.row - head.row)
        stands = any(after.note_mask & (1 << col) and head.columns[col] != NONE
                     and _is_left(head.columns[col]) == _is_left(part) for col in range(N))
        if (_feet_of_notes(after) == {_is_left(part)} and not after.note_mask & (1 << column)
                and since < FOOTSWITCH_CUTOFF and not stands):
            taps.pop()
    after.roll_ghosts.extend(taps)


def tech_counts(rows: list[Row], footswitch_cutoff: float = FOOTSWITCH_CUTOFF,
                as_the_game: bool = False, engine: bool = False) -> tuple[dict[str, int], list[list[str]]]:
    """Port of ``TechCounts::CalculateTechCountsFromRows``, plus the kick switches.

    ``footswitch_cutoff`` is the gap under which a change of foot on an arrow counts as a footswitch or a
    sideswitch: the engine's, or ``SWITCH_LABEL_CUTOFF`` for the corrected reading.
    ``as_the_game`` counts exactly as the game does: no kick switches, and the crossover that starts a
    sideswitch counts as one too.
    ``engine`` measures the gaps between rows with the engine's seconds, in C floats.
    Returns the totals and, per row, the list of techniques it contains.
    """
    counts = dict.fromkeys(COUNT_KEYS, 0)
    annotations: list[list[str]] = []
    jack_cutoff, doublestep_cutoff = (F_JACK_CUTOFF, F_DOUBLESTEP_CUTOFF) if engine else (JACK_CUTOFF, DOUBLESTEP_CUTOFF)
    if not engine and footswitch_cutoff >= SWITCH_LABEL_CUTOFF:
        # A player counts a double step up to the engine's footswitch cutoff: 8ths at 125 BPM, 0.24 s, are one. The
        # charts tagged No Tech have none between the engine's cutoff and this one, and theirs start above it.
        doublestep_cutoff = FOOTSWITCH_CUTOFF
    if engine and footswitch_cutoff == FOOTSWITCH_CUTOFF:
        footswitch_cutoff = F_FOOTSWITCH_CUTOFF
    if not engine:
        _mark_roll_ghosts(rows)
    for i, row in enumerate(rows):
        tech: list[str] = []
        if not engine and footswitch_cutoff >= SWITCH_LABEL_CUTOFF:
            # The taps on a roll, with no note: counted with the others, not in the walks that tell a chart's style.
            for _, column, _, ghost in row.roll_ghosts:
                for name in ghost:
                    if name == "FS":
                        counts["up_footswitches" if column in UP_ARROWS else "down_footswitches"] += 1
                    counts[{"FS": "footswitches", "SS": "sideswitches", "HS": "holdswitches"}[name]] += 1
        # ITGmania 1.2.1 starts its count at the second row: a bracket on the first one isn't counted.
        if row.parity_notes >= 2 and not (engine and i == 0):
            if row.where[LEFT_HEEL] != INVALID and row.where[LEFT_TOE] != INVALID:
                counts["brackets"] += 1
                tech.append("BR")
            if row.where[RIGHT_HEEL] != INVALID and row.where[RIGHT_TOE] != INVALID:
                counts["brackets"] += 1
                tech.append("BR")
        relayed = 0
        if not engine and row.relay_take and i:
            # The take of a hold the other foot let go of for the note before, in a bracket with this note: a BR, and
            # a footswitch on the held arrow, which changes feet (``_mark_hold_relays``).
            for c in range(N):
                part = row.columns[c]
                if (row.relay_take & (1 << c) and part != NONE and rows[i - 1].columns[c] == NONE
                        and row.where[OTHER_PART[part]] != INVALID):
                    relayed |= 1 << c
                    counts["brackets"] += 1
                    counts["footswitches"] += 1
                    counts["up_footswitches" if c in UP_ARROWS else "down_footswitches"] += 1
                    tech += ["BR", "FS"]
        # The holds that end on this row. A note shortly before the tail, which the foot could let go of its hold for,
        # is still beside the hold when the foot keeps it (Rainbow Road, Tech-Bit Adventures 4, Challenge 11, m10 3.75).
        ending = row.release_mask if round(row.hold_tail - row.second, GAP_DECIMALS) <= 0 else 0
        if not engine and row.hold_mask & ~ending & ~relayed:
            # A bracket tap: a foot holds an arrow with its heel and hits a note with its toe, or the other way round.
            # Not on the row where the hold ends: it is over, so the note is a step like any other. At measure 30 of
            # Hopes And Dreams (Tech-Bit Adventures 4), Left with the toe of the foot whose roll of Down ends there.
            for heel, toe in ((LEFT_HEEL, LEFT_TOE), (RIGHT_HEEL, RIGHT_TOE)):
                for part in (heel, toe):
                    other = OTHER_PART[part]
                    if (row.where[part] != INVALID and row.where[other] == INVALID
                            and any(row.hold_mask & ~ending & ~relayed & (1 << c) and row.columns[c] == other
                                    for c in range(N))):
                        if any(at == row.row and row.columns[c] == other for at, c, _, _ in row.roll_ghosts):
                            # The foot presses its roll again with the note: a bracket (Cry For Eternity m113).
                            counts["brackets"] += 1
                            tech.append("BR")
                        else:
                            counts["bracket_taps"] += 1
                            tech.append("BT")
        row.ghost_tech = []
        if i == 0 or row.new_start:
            annotations.append(tech)
            continue
        previous = rows[i - 1]
        elapsed = f32(row.engine_second - previous.engine_second) if engine else row.second - previous.second

        # A hold switch: the foot holding the arrow plays this note, and the other one steps back onto the hold a
        # gap later (``_mark_hold_switches``). Labelled on that step back, with the crossover it may make.
        held, stepping_back = (INVALID, NONE) if engine else _hold_switch(row, previous)
        if held != INVALID:
            counts["holdswitches"] += 1
            row.ghost_tech.append("HS")
            own = (LEFT_HEEL, LEFT_TOE) if stepping_back == LEFT_HEEL else (RIGHT_HEEL, RIGHT_TOE)
            gone_x = [COLUMNS[c][0] for c in range(N) if row.note_mask & (1 << c)]
            before_x = [COLUMNS[c][0] for c in range(N) if previous.note_mask & (1 << c) and previous.columns[c] in own]
            back_x = COLUMNS[held][0]
            crossed = back_x > gone_x[0] if stepping_back == LEFT_HEEL else back_x < gone_x[0]
            if crossed:
                was_crossed = bool(before_x) and (before_x[0] > COLUMNS[held][0] if stepping_back == LEFT_HEEL
                                                  else before_x[0] < COLUMNS[held][0])
                if not was_crossed:
                    full = bool(before_x) and (before_x[0] < gone_x[0] if stepping_back == LEFT_HEEL
                                               else before_x[0] > gone_x[0])
                    kind = "full_crossovers" if full else "half_crossovers"
                    counts[kind] += 1
                    counts["crossovers"] += 1
                    row.ghost_tech.append("XO")
        # The foot that let go of its hold for the note before plays this one: the other foot stepped back onto the
        # hold between them, so the feet took turns.
        released_before = NONE if engine else _hold_switch(previous, rows[i - 2] if i > 1 else previous)[1]
        # Taps on a roll between the two rows are steps too (see _mark_roll_ghosts): the row before isn't the step
        # before of either foot, so no footswitch, jack or double step from it. A foot playing right after its own tap
        # does make a double step. The walks that tell a chart's style keep the count of the rows.
        ghosts = sorted(g for g in row.roll_ghosts if g[0] < row.row) if not engine else []
        tapped = bool(ghosts) and footswitch_cutoff >= SWITCH_LABEL_CUTOFF
        kicked = set()  # the arrows of the kick switches the double steps already make
        if tapped:
            at, column, ghost_foot, _ = ghosts[-1]
            since = elapsed * (row.row - at) / (row.row - previous.row) if row.row > previous.row else elapsed
            # Not after both feet tapped together, a jump (Last Man Standing m39: see _twin_taps_together).
            alone = all(_is_left(other_foot) == _is_left(ghost_foot) for when, _, other_foot, _ in ghosts if when == at)
            if (_feet_of_notes(row) == {_is_left(ghost_foot)} and not row.note_mask & (1 << column)
                    and since < doublestep_cutoff and alone):
                counts["doublesteps"] += 1
                tech.append("DS")
        elif row.parity_notes == 1 and previous.parity_notes == 1:
            # The engine compares each part of a foot. The corrected reading compares the foot, whichever part hits:
            # its heel and toe are only named by their place (see ``_untwist``).
            pairs = ([(row.where[part], previous.where[part], part) for part in FEET] if engine else
                     [(max(row.where[heel], row.where[toe]), max(previous.where[heel], previous.where[toe]), heel)
                      for heel, toe in ((LEFT_HEEL, LEFT_TOE), (RIGHT_HEEL, RIGHT_TOE))])
            for now, before, foot in pairs:
                if now == INVALID or before == INVALID:
                    continue
                if now == before:
                    if elapsed < jack_cutoff:
                        counts["jacks"] += 1
                        tech.append("JA")
                elif released_before != NONE and released_before != foot:
                    continue
                elif any(at < row.row and _is_left(ghost_foot) != _is_left(foot)
                         for at, _, ghost_foot, _ in row.roll_ghosts):
                    # The other foot tapped the roll between the two notes: the feet took turns.
                    continue
                elif (not engine and previous.columns[now] in (foot, OTHER_PART[foot])
                      and not (previous.hold_mask & (1 << now) and elapsed < FAST_GAP)):
                    # The foot never left that arrow: its other part stood there, holding it or tapping beside it. Not
                    # in a stream when it held it while the other part tapped: the foot plays two notes in a row.
                    continue
                elif elapsed < doublestep_cutoff or (row.avoids_tech and not row.hold_mask and not previous.hold_mask
                                                     and not row.previous_hold_active):
                    # At the speeds a profile avoids, this is what stands in place of a crossover, however slow.
                    # Not around a hold, which leaves the free foot playing alone anyway.
                    if not engine and previous.columns[now] != NONE and _is_left(previous.columns[now]) != _is_left(foot):
                        # Onto the arrow the other foot stands on, which leaves it for this one: a double step and a
                        # footswitch, which players call a kick switch. At measure 189 of Mastering the Way of a Cat
                        # (ITL Online 2026, Challenge 14), the mine on Down lifts the left foot, which then takes Up
                        # from the right one; at measure 34 of Comin' Back, the right foot takes Down from the left.
                        counts["kickswitches"] += 1
                        tech.append("KS")
                        kicked.add(now)
                    else:
                        counts["doublesteps"] += 1
                        tech.append("DS")

        # In a chart written for brackets, two brackets that take turns on an arrow are a BR+FS at any speed.
        between_brackets = _takes_turns(row, elapsed) and _is_bracket(row) and _is_bracket(previous)
        cutoff = math.inf if between_brackets else footswitch_cutoff
        # A player doesn't count a change of foot on Up or Down between two jumps of both feet as a footswitch:
        # ``[L U] [U R]`` in jumps. The walks that tell a chart's style keep the engine's count.
        jumps = (not engine and footswitch_cutoff >= SWITCH_LABEL_CUTOFF
                 and _both_feet_hit(row) and _both_feet_hit(previous)) or tapped
        for c in UP_ARROWS:
            if not jumps and _is_footswitch(c, row, previous, elapsed, cutoff):
                counts["up_footswitches"] += 1
                counts["footswitches"] += 1
                tech.append("FS")
        for c in DOWN_ARROWS:
            if not jumps and _is_footswitch(c, row, previous, elapsed, cutoff):
                counts["down_footswitches"] += 1
                counts["footswitches"] += 1
                tech.append("FS")
        for c in SIDE_ARROWS:
            if not tapped and _is_footswitch(c, row, previous, elapsed, cutoff):
                counts["sideswitches"] += 1
                tech.append("SS")
        for c in range(N):
            if not as_the_game and c not in kicked and _is_kickswitch(c, row, previous, elapsed, engine):
                counts["kickswitches"] += 1
                tech.append("KS")

        kind = ""
        lh, lt, rh, rt = (row.where[f] for f in FEET)
        plh, plt, prh, prt = (previous.where[f] for f in FEET)
        before2 = rows[i - 2] if i > 1 and not previous.new_start else None

        def earlier_step(heel: int, toe: int) -> int:
            """Where the foot stepping now last stepped before the row before, or INVALID. The game looks two rows
            back only, so it misses the crossover after two notes of the other foot in a row: at measure 121 of
            Gargoyle Full Song (Wister MEGAPACK 2), the left foot's Right after the right foot played Up twice. The
            corrected reading looks back to the foot's last step, its toe alone included (m49 of Axem Rangers)."""
            where = before2.where[heel]
            if engine or where != INVALID:
                return where
            for j in range(i - 2, -1, -1):
                for part in (heel, toe):
                    if rows[j].where[part] != INVALID:
                        return rows[j].where[part]
                if rows[j].new_start:
                    break
            return INVALID

        if previous.side_switch:
            # Leaving a burst in sideswitches uncrosses the feet: its first note was the crossover.
            annotations.append(tech)
            continue
        if rh != INVALID and plh != INVALID and prh == INVALID:
            left_pos = average(plh, plt)
            right_pos = average(rh, rt)
            if right_pos[0] < left_pos[0]:
                if before2 is not None:
                    earlier = earlier_step(RIGHT_HEEL, RIGHT_TOE)
                    if earlier != INVALID and earlier != rh:
                        if COLUMNS[earlier][0] > left_pos[0]:
                            counts["full_crossovers"] += 1
                            kind = "full_crossovers"
                        else:
                            counts["half_crossovers"] += 1
                            kind = "half_crossovers"
                        counts["crossovers"] += 1
                        tech.append("XO")
                else:
                    counts["half_crossovers"] += 1
                    kind = "half_crossovers"
                    counts["crossovers"] += 1
                    tech.append("XO")
        elif lh != INVALID and prh != INVALID and plh == INVALID:
            left_pos = average(lh, lt)
            right_pos = average(prh, prt)
            if right_pos[0] < left_pos[0]:
                if before2 is not None:
                    earlier = earlier_step(LEFT_HEEL, LEFT_TOE)
                    if earlier != INVALID and earlier != lh:
                        if right_pos[0] > COLUMNS[earlier][0]:
                            counts["full_crossovers"] += 1
                            kind = "full_crossovers"
                        else:
                            counts["half_crossovers"] += 1
                            kind = "half_crossovers"
                        counts["crossovers"] += 1
                        tech.append("XO")
                else:
                    counts["half_crossovers"] += 1
                    kind = "half_crossovers"
                    counts["crossovers"] += 1
                    tech.append("XO")
        if not engine and not kind:
            # The game counts a crossover only after a step of the other foot alone. Right after a jump, a foot that
            # lands beyond the other one crosses the feet too: ``[U R]`` with Up held, then Left with the right foot.
            # So does the free foot's second step in a row under the other foot's hold.
            kind = _crossing_after_jump(row, previous) or _crossing_under_hold(row, previous)
            if kind:
                counts[kind] += 1
                counts["crossovers"] += 1
                tech.append("XO")
        if "KS" in tech and "DS" in tech and not engine:
            # A kick switch is a double step onto the arrow the other foot rests on: the DS is part of it.
            tech.remove("DS")
            counts["doublesteps"] -= 1
        if "SS" in tech and "XO" in tech and not as_the_game:
            # Players call it a sideswitch: the crossover is how the sideswitch starts, not a second technique.
            # So it is not counted either: the sequence is one SS, not one SS and one XO.
            tech = [name for name in tech if name != "XO"]
            counts["crossovers"] -= 1
            counts[kind] -= 1
        annotations.append(tech)
    return counts, annotations


def analyze(chart: Chart, timing: Timing, engine: bool = False,
            profile: Optional[DoubleStepProfile] = None) -> tuple[dict[str, int], list[Row], list[list[str]]]:
    """Return ``(tech counts, rows with feet assigned, per-row annotations)``.

    ``engine=True`` gives the game's own numbers instead of the corrected reading.
    ``profile`` reads the chart for a player who avoids some of the technique.
    """
    rows = build_rows(chart, timing, engine)
    if engine:
        set_engine_seconds(rows, timing)
    if not assign_feet(rows, engine, profile):
        return dict.fromkeys(COUNT_KEYS, 0), rows, [[] for _ in rows]
    counts, annotations = tech_counts(rows, FOOTSWITCH_CUTOFF if engine else SWITCH_LABEL_CUTOFF, engine=engine)
    return counts, rows, annotations


def analyze_as_the_game(chart: Chart, timing: Timing) -> tuple[dict[str, int], list[Row], list[list[str]]]:
    """``analyze`` as ITGmania itself reads the chart: its feet, its costs and its counts, with none of ours.

    ``analyze(engine=True)`` already has the game's feet, but still adds the kick switches and counts the
    crossover that starts a sideswitch as part of it. The rating model is trained on those numbers, so they stay.
    """
    rows = build_rows(chart, timing, engine=True)
    set_engine_seconds(rows, timing)
    if not assign_feet(rows, engine=True):
        return dict.fromkeys(COUNT_KEYS, 0), rows, [[] for _ in rows]
    counts, annotations = tech_counts(rows, FOOTSWITCH_CUTOFF, as_the_game=True, engine=True)
    return counts, rows, annotations

