"""Foot assignment and technique counts on small, hand-checked patterns."""
import random

import pytest

from autostepper import metrics, parity, simfile


def chart_from(arrows: str, rows_per_step: int = 12, start: int = 192) -> simfile.Chart:
    """Build a chart from letters: one step every 16th by default. '.' skips a slot."""
    index = {"L": "1000", "D": "0100", "U": "0010", "R": "0001"}
    chart = simfile.Chart()
    row = start
    for token in arrows.split():
        if token != ".":
            line = ["0"] * 4
            for letter in token:
                position = index[letter].index("1")
                line[position] = "1"
            chart.rows[row] = "".join(line)
        row += rows_per_step
    return chart


TIMING = simfile.Timing(offset=0.0, bpms=[(0.0, 150.0)])


def counts_of(arrows: str, rows_per_step: int = 12) -> dict:
    chart = chart_from(arrows, rows_per_step)
    counts, rows, _ = parity.analyze(chart, TIMING)
    return counts


def test_simple_walk_has_no_technique():
    counts = counts_of("L D U R L R D U L U D R")
    assert counts["crossovers"] == 0
    assert counts["footswitches"] == 0
    assert counts["doublesteps"] == 0


def test_full_crossover_is_detected():
    # L D R with alternating feet: the left foot crosses over to the right arrow.
    counts = counts_of("L D R D L D R D L")
    assert counts["crossovers"] >= 1
    assert counts["doublesteps"] == 0


def test_footswitch_on_the_up_arrow():
    # The up arrow repeats within a walk that forces a change of foot.
    counts = counts_of("L D R U U L D R U U L D")
    assert counts["footswitches"] + counts["jacks"] >= 1


def test_bracket_in_a_fast_passage():
    # An adjacent jump inside fast steps is hit by one foot.
    counts = counts_of("L D R LU R D L DR L D R LD R")
    assert counts["brackets"] >= 1


def test_foot_placements_cover_every_note():
    chart = chart_from("L D LR U R")
    _, rows, _ = parity.analyze(chart, TIMING)
    assert [row.parity_notes for row in rows] == [1, 1, 2, 1, 1]
    jump = rows[2]
    assert jump.columns[0] in (parity.LEFT_HEEL, parity.LEFT_TOE)
    assert jump.columns[3] in (parity.RIGHT_HEEL, parity.RIGHT_TOE)


def test_empty_chart_is_harmless():
    counts, rows, annotations = parity.analyze(simfile.Chart(), TIMING)
    assert rows == [] and annotations == []
    assert all(value == 0 for value in counts.values())


def test_stream_breakdown_like_the_theme():
    # 8 measures of 16ths, a 4 measure break, 16 measures of 16ths: "8-16".
    per_measure = [16] * 8 + [0] * 4 + [16] * 16
    assert metrics.breakdown_text(per_measure, True, 150.0) == "8-16"


def test_breakdown_uses_slash_for_medium_breaks():
    per_measure = [16] * 8 + [0] * 8 + [16] * 8
    assert metrics.breakdown_text(per_measure, True, 150.0) == "8/8"


def test_theme_counts_crossovers_on_a_candle_free_walk():
    chart = chart_from("L D R D L D R D L")
    techniques = metrics.theme_techniques(chart)
    assert techniques["crossovers"] >= 1
    assert techniques["jacks"] == 0


# 16ths at 140 BPM are 0.107 s apart: just above the 0.1 s where the engine starts
# penalizing a jack, which is where its reading goes wrong.
TIMING_140 = simfile.Timing(offset=0.0, bpms=[(0.0, 140.0)])
TIMING_90 = simfile.Timing(offset=0.0, bpms=[(0.0, 90.0)])

# Measures 44-45 of DABADABADABADABA, a chart tagged FS+.
FOOTSWITCH_STREAM = "L D U U D D U U LD D U U D D U U D D U U L D U U LD D U U L"
FOOTSWITCH_FEET = "G D G D G D G D G D G D G D G D G D G D G D G D G D G D G".split()


def feet_of(chart: simfile.Chart, timing=TIMING_140, engine: bool = False, profile=None) -> list[str]:
    """One entry per row: the feet hitting its notes, "G", "D" or "GD" for a jump."""
    _, rows, _ = parity.analyze(chart, timing, engine=engine, profile=profile)
    feet = []
    for row in rows:
        hit = {row.columns[c] in (parity.LEFT_HEEL, parity.LEFT_TOE) for c in range(4) if row.note_mask & (1 << c)}
        feet.append("".join(name for name, is_left in (("G", True), ("D", False)) if is_left in hit))
    return feet


def mirrored(arrows: str) -> str:
    return arrows.translate(str.maketrans("LR", "RL"))


def swapped(feet: list[str]) -> list[str]:
    return ["".join(sorted(f.translate(str.maketrans("GD", "DG")), reverse=True)) for f in feet]


def test_footswitch_stream_alternates_up_to_the_bracket():
    assert feet_of(chart_from(FOOTSWITCH_STREAM)) == FOOTSWITCH_FEET


def test_footswitch_stream_is_read_the_same_when_mirrored():
    assert feet_of(chart_from(mirrored(FOOTSWITCH_STREAM))) == swapped(FOOTSWITCH_FEET)


def test_footswitch_stream_counts_footswitches_and_brackets():
    counts, _, _ = parity.analyze(chart_from(FOOTSWITCH_STREAM), TIMING_140)
    assert counts["jacks"] == 0
    assert counts["footswitches"] == 12
    assert counts["brackets"] == 2


def test_engine_mode_keeps_the_games_reading():
    # What the game itself does: jacks, and the bracket on the wrong foot.
    chart = chart_from("L D U U D D U U LD")
    assert feet_of(chart, engine=True) == "G D G G D D G G D".split()
    assert feet_of(chart) == "G D G D G D G D G".split()


def test_every_row_shape_can_still_be_placed_without_wrong_side_brackets():
    assert set(parity.PERMUTATIONS) == set(parity.ENGINE_PERMUTATIONS)
    for mask, placements in parity.PERMUTATIONS.items():
        assert placements or mask == 0
        assert not any(parity._wrong_side_bracket(placement) for placement in placements)
    assert any(parity._wrong_side_bracket(p) for p in parity.ENGINE_PERMUTATIONS[0b0011])


def test_brackets_are_never_played_by_the_foot_of_the_other_side():
    chart = chart_from("U D LD U D LU D U DR U D UR D U D LD U LU U DR U UR D")
    _, rows, _ = parity.analyze(chart, TIMING_140)
    feet = feet_of(chart)
    for row, foot in zip(rows, feet):
        if foot in ("G", "D") and row.note_mask in (0b0011, 0b0101):  # Left+Down, Left+Up
            assert foot == "G"
        if foot in ("G", "D") and row.note_mask in (0b1010, 0b1100):  # Down+Right, Up+Right
            assert foot == "D"


def test_pair_stays_a_jack_when_a_footswitch_would_cross_the_feet():
    assert feet_of(chart_from("D R U U R")) == "G D G G D".split()
    counts, _, _ = parity.analyze(chart_from("L D U U R D U L"), TIMING_140)
    assert counts["jacks"] == 1
    assert counts["footswitches"] == 0
    assert counts["crossovers"] == 0


def test_pair_is_a_footswitch_when_the_walk_needs_it():
    counts, _, _ = parity.analyze(chart_from("L D U U L D R"), TIMING_140)
    assert counts["footswitches"] == 1
    assert counts["jacks"] == 0
    assert counts["doublesteps"] == 0


def test_triples_around_a_bracket_alternate():
    # Measures 60 to 67 of DABADABADABADABA: every hit changes foot, brackets included.
    for arrows in ("R D D D UR U U U R", "L D D D LU U U U L", "R U U U DR D D U R", "L U U U LD D D U L"):
        counts, _, _ = parity.analyze(chart_from(arrows), TIMING_140)
        feet = feet_of(chart_from(arrows))
        first, second = feet[0], "D" if feet[0] == "G" else "G"
        assert feet == [first, second] * 4 + [first], arrows
        assert counts["footswitches"] >= 4 and counts["jacks"] == 0, arrows


def test_triple_is_footswitched_in_a_walk():
    counts, _, _ = parity.analyze(chart_from("L D U U U R D U L"), TIMING_140)
    assert counts["footswitches"] == 2
    assert counts["jacks"] == 0


def test_triple_splits_rather_than_crossing_the_feet():
    # Alternating all the way would land the Left arrow on the right foot. The walk
    # before the triple pins the feet: at the very start of a chart they are free.
    counts, _, _ = parity.analyze(chart_from("R L R L D U U U L D U R"), TIMING_140)
    assert counts["crossovers"] == 0
    assert counts["doublesteps"] == 0
    assert counts["footswitches"] == 1
    assert counts["jacks"] == 1


def test_repeats_under_a_hold_are_left_to_the_engine():
    # The right foot is pinned on its hold, which ends before the next note.
    chart = simfile.Chart()
    for row, line in ((192, "0002"), (204, "0010"), (216, "0010"), (222, "0003"), (228, "0100"), (240, "1000")):
        chart.rows[row] = line
    _, rows, _ = parity.analyze(chart, TIMING_140)
    assert not any(row.stream_repeat for row in rows)


def test_four_notes_on_an_arrow_stay_a_jack():
    counts, _, _ = parity.analyze(chart_from("L D U U U U R D U L"), TIMING_140)
    assert counts["jacks"] == 3
    assert counts["footswitches"] == 0


TIMING_170 = simfile.Timing(offset=0.0, bpms=[(0.0, 170.0)])  # 16ths 0.088 s apart: the engine won't jack them


def test_triple_touching_a_burst_on_a_side_arrow_is_a_jack():
    # Measure 38 of Voice 2 Voice: Left Left Left is a jack, so the sequence is one.
    arrows = "L U L D D D L L L R"
    counts, _, _ = parity.analyze(chart_from(arrows), TIMING_140)
    assert feet_of(chart_from(arrows)) == "G D G D D D G G G D".split()
    assert counts["jacks"] == 4
    assert counts["footswitches"] == 0
    assert feet_of(chart_from(mirrored(arrows))) == swapped("G D G D D D G G G D".split())
    _, rows, _ = parity.analyze(chart_from(arrows), TIMING_140)
    assert not any(row.stream_repeat for row in rows)


def test_jacks_spread_through_the_runs_that_touch_each_other():
    # Measures 29 and 30 of Tropical Boost: the Right burst settles all of them.
    arrows = "R L D D D D U U U U R R R R L L"
    assert feet_of(chart_from(arrows)) == "D G D D D D G G G G D D D D G G".split()


def test_burst_on_a_side_arrow_stays_a_jack_at_any_speed():
    arrows = "L D L R R R R L"
    assert feet_of(chart_from(arrows), TIMING_170) == "G D G D D D D G".split()
    counts, _, _ = parity.analyze(chart_from(arrows), TIMING_170, engine=True)
    assert counts["sideswitches"] > 0


def test_burst_reached_with_the_wrong_foot_is_played_in_sideswitches():
    # The walk lands on Right with the left foot, so the feet alternate from there.
    arrows = "L R D U R R R R L"
    counts, _, _ = parity.analyze(chart_from(arrows), TIMING_140)
    assert feet_of(chart_from(arrows)) == "G D G D G D G D G".split()
    assert counts["sideswitches"] == 3
    assert counts["jacks"] == 0
    assert feet_of(chart_from(mirrored(arrows))) == swapped("G D G D G D G D G".split())
    # Measure 33 of BURN, a chart tagged SS+.
    assert feet_of(chart_from("R U R L U D L L L D R")) == "D G D G D G D G D G D".split()


def test_sideswitches_start_on_a_crossover_and_end_by_uncrossing():
    # Measure 65 of Everlasting Eternity, as read by a player: two footswitches on Up, then
    # the walk crosses onto Left with the right foot. The left foot uncrosses on the next Up.
    arrows = "R L U U U D R U L L L U R"
    _, rows, annotations = parity.analyze(chart_from(arrows), TIMING_140)
    assert feet_of(chart_from(arrows)) == "D G D G D G D G D G D G D".split()
    assert [i for i, tech in enumerate(annotations) if "FS" in tech] == [3, 4]
    assert [i for i, tech in enumerate(annotations) if "XO" in tech] == [8]
    assert [i for i, tech in enumerate(annotations) if "SS" in tech] == [9, 10]
    assert not any("JA" in tech for tech in annotations)
    # The same on Right. There, the engine sees a spin in the foot left without a position.
    _, _, annotations = parity.analyze(chart_from(mirrored(arrows)), TIMING_140)
    assert feet_of(chart_from(mirrored(arrows))) == "G D G D G D G D G D G D G".split()
    assert [i for i, tech in enumerate(annotations) if "XO" in tech] == [8]
    assert [i for i, tech in enumerate(annotations) if "SS" in tech] == [9, 10]


TIMING_130 = simfile.Timing(offset=0.0, bpms=[(0.0, 130.0)])
# Pairs reached with the wrong foot: the walk alone makes sideswitches of them, four in these 24 rows.
SIDESWITCH_WALK = "L R D U R R L D U L L R " * 2
WALKED = len(SIDESWITCH_WALK.split())
# Measure 24 of SPIDER (ITL Online 2026 Unlocks, Expert 12, tagged SS+): Right in 8ths, then three 16ths.
SPIDER_24 = "R . R . R . R R R . R . L . D"
# A rest between them, or the walk's last Right and the measure's first one would be a pair jacked by
# the right foot, which puts the stream in a logic of jacks.
REST = ". . . . "


def test_burst_of_three_alternates_in_a_chart_written_for_sideswitches():
    # As read by a player: the three 16ths are a double sideswitch, the 8ths around them stay on the right foot.
    chart = chart_from(SIDESWITCH_WALK + REST + SPIDER_24)
    _, rows, annotations = parity.analyze(chart, TIMING_130)
    assert feet_of(chart, TIMING_130)[WALKED:] == "D D D D G D D G D".split()
    assert [" ".join(tech) for tech in annotations[WALKED:]] == ["", "", "", "", "SS", "SS", "", "", ""]
    assert not any(row.jack_chain for row in rows)
    mirror = chart_from(mirrored(SIDESWITCH_WALK + REST + SPIDER_24))
    assert feet_of(mirror, TIMING_130) == swapped(feet_of(chart, TIMING_130))


def test_burst_of_three_stays_a_jack_in_a_chart_without_sideswitches():
    _, _, annotations = parity.analyze(chart_from(SPIDER_24), TIMING_130)
    assert feet_of(chart_from(SPIDER_24), TIMING_130) == "D D D D D D D G D".split()
    assert [" ".join(tech) for tech in annotations] == ["", "", "", "", "JA", "JA", "", "", ""]


def test_longer_bursts_stay_jacks_in_a_chart_written_for_sideswitches():
    # Four would end on the wrong foot. Five could alternate, but no chart tagged SS asks for it.
    for burst in ("R . R . R R R R . R . L . D", "R . R . R R R R R . R . L . D"):
        chart = chart_from(SIDESWITCH_WALK + REST + burst)
        assert set(feet_of(chart, TIMING_130)[WALKED:-2]) == {"D"}, burst


def test_burst_of_three_stays_a_jack_at_a_speed_the_profile_avoids():
    chart = chart_from(SIDESWITCH_WALK + REST + SPIDER_24)
    # 16ths at 130 BPM: avoided at a DS BPM min of 140, played above 120.
    assert feet_of(chart, TIMING_130, profile=parity.DoubleStepProfile(140, None))[WALKED:] == "D D D D D D D G D".split()
    assert feet_of(chart, TIMING_130, profile=parity.DoubleStepProfile(120, None))[WALKED:] == "D D D D G D D G D".split()


def test_burst_of_three_is_a_jack_up_to_the_ja_bpm_max_of_the_profile():
    chart = chart_from(SIDESWITCH_WALK + REST + SPIDER_24)
    assert feet_of(chart, TIMING_130, profile=parity.DoubleStepProfile(None, 130))[WALKED:] == "D D D D D D D G D".split()
    assert feet_of(chart, TIMING_130, profile=parity.DoubleStepProfile(None, 129))[WALKED:] == "D D D D G D D G D".split()


def test_burst_in_sideswitches_makes_no_jacks_of_the_run_touching_it():
    chart = chart_from("L R D U R R R D D R")
    _, rows, _ = parity.analyze(chart, TIMING_140)
    assert not any(row.jack_chain for row in rows)
    assert feet_of(chart) == "G D G D G D G D G D".split()


TIMING_156 = simfile.Timing(offset=0.0, bpms=[(0.0, 156.0)])  # 16ths 0.096 s apart: the engine hates that jack


def test_pair_on_a_side_arrow_stays_a_jack_under_the_engine_threshold():
    # Measure 86 of Double Helix, as read by a player. A sideswitch would put the left foot on
    # Right, then the right foot on Up, with nothing left to play the Down+Right bracket.
    arrows = "D R L R R U DR L D L R"
    feet = "G D G D D G D G D G D".split()
    assert feet_of(chart_from(arrows), TIMING_156) == feet
    assert feet_of(chart_from(mirrored(arrows)), TIMING_156) == swapped(feet)
    counts, _, _ = parity.analyze(chart_from(arrows), TIMING_156)
    assert counts["sideswitches"] == 0 and counts["crossovers"] == 0 and counts["doublesteps"] == 0
    # What the game reads there.
    counts, _, _ = parity.analyze(chart_from(arrows), TIMING_156, engine=True)
    assert counts["sideswitches"] == 1
    # Measure 170 of the same chart: no bracket, and a jack is still the plain walk.
    assert feet_of(chart_from("D R L R R U R U D L U"), TIMING_156) == "G D G D D G D G D G D".split()


def test_pair_reached_with_the_wrong_foot_stays_a_sideswitch_under_the_engine_threshold():
    arrows = "L R D U R R L"
    counts, _, _ = parity.analyze(chart_from(arrows), TIMING_156)
    assert feet_of(chart_from(arrows), TIMING_156) == "G D G D G D G".split()
    assert counts["sideswitches"] == 1
    # Here nothing after the pair forces the switch: only the wrong foot on the arrow does.
    arrows = "L R D U R R U D"
    assert feet_of(chart_from(arrows), TIMING_156) == "G D G D G D G D".split()
    assert feet_of(chart_from(mirrored(arrows)), TIMING_156) == "D G D G D G D G".split()


TIMING_87 = simfile.Timing(offset=0.0, bpms=[(0.0, 87.0)])  # 16ths 0.172 s apart
TIMING_146 = simfile.Timing(offset=0.0, bpms=[(0.0, 146.0)])  # 16ths 0.103 s apart


def test_a_chart_starts_with_the_foot_of_its_side():
    # The start of Neon Angel, as read by a player: the left foot crosses onto the first Right
    # and the right foot replaces it. The Left of the next pair starts on its own foot, and is
    # still a sideswitch. Starting on the right foot would turn the first pair into a jack.
    arrows = "L D R R D U L L D U L D"
    feet = "G D G D G D G D G D G D".split()
    _, _, annotations = parity.analyze(chart_from(arrows), TIMING_87)
    assert feet_of(chart_from(arrows), TIMING_87) == feet
    assert [i for i, tech in enumerate(annotations) if "XO" in tech] == [2, 8]
    assert [i for i, tech in enumerate(annotations) if "SS" in tech] == [3, 7]
    assert feet_of(chart_from(mirrored(arrows)), TIMING_87) == swapped(feet)
    assert feet_of(chart_from(arrows), TIMING_87, engine=True)[0] == "D"


def test_series_of_sideswitches_keeps_alternating_from_the_right_foot():
    # Measure 54 of All Hail, a series of sideswitches as read by a player. Some pairs start on
    # the foot of their side: that doesn't make them jacks.
    # The lines of the chart. The mine on the other side, between the two notes of each pair,
    # is what tells a sideswitch from a jack.
    lines = ((192, "0010"), (204, "0100"), (216, "0001"), (222, "M000"), (228, "0001"), (240, "0010"), (252, "0001"),
             (258, "M000"), (264, "0001"), (276, "0100"), (288, "0001"), (294, "M000"), (300, "0001"), (312, "0010"),
             (324, "0001"), (330, "M000"), (336, "0001"), (348, "0100"), (360, "1000"), (384, "0010"), (396, "0100"),
             (408, "1000"), (414, "000M"), (420, "1000"))
    chart = simfile.Chart()
    chart.rows = dict(lines)
    _, _, annotations = parity.analyze(chart, TIMING_145)
    assert feet_of(chart, TIMING_145) == "G D G D G D G D G D G D G D G D G D G".split()
    assert [i for i, tech in enumerate(annotations) if "SS" in tech] == [3, 6, 9, 12, 18]
    assert not any("JA" in tech for tech in annotations)

    without_mines = simfile.Chart()
    without_mines.rows = {row: line for row, line in lines if "M" not in line}
    _, _, annotations = parity.analyze(without_mines, TIMING_145)
    assert [i for i, tech in enumerate(annotations) if "JA" in tech][:3] == [3, 6, 9]


def test_pair_on_a_side_arrow_does_not_make_a_sequence_of_jacks():
    chart = chart_from("L D U U U R R L")
    _, rows, _ = parity.analyze(chart, TIMING_140)
    assert not any(row.jack_chain for row in rows)
    assert feet_of(chart) == "G D G D G D D G".split()


def test_long_run_touching_another_run_makes_a_sequence_of_jacks():
    # No burst on a side arrow here: the four notes on Up are enough.
    assert feet_of(chart_from("L R U U U U D D D L")) == "G D G G G G D D D G".split()
    # Under 0.1 s too, where the engine would alternate them.
    assert feet_of(chart_from("L R U U U U D D D L"), TIMING_170) == "G D G G G G D D D G".split()


def test_a_note_between_two_runs_breaks_the_chain():
    arrows = "R U R D D D R L L L"
    assert feet_of(chart_from(arrows)) == "D G D G D G D G G G".split()
    # Even in 32nds, where the two runs are close enough to touch without that note.
    _, rows, _ = parity.analyze(chart_from(arrows, 6), TIMING_140)
    assert [row.jack_chain for row in rows[3:]] == [False, False, False, False, False, True, True]


def test_a_short_silence_does_not_interrupt_the_chain():
    # Measures 54 and 55 of Revolution: an 8th of silence between the triple and the burst.
    assert feet_of(chart_from("L U L D U U U . R R R R L")) == "G D G D G G G D D D D G".split()


def test_jacks_spread_across_the_silences_of_a_sequence():
    # Measures 8 and 9 of Chaotic Sunbird: Left, Right, then two triples, with a beat of silence.
    arrows = "L L L L . . R R R R . . D D D U U U LR"
    assert feet_of(chart_from(arrows)) == "G G G G D D D D G G G D D D GD".split()


def test_a_long_silence_interrupts_the_chain():
    assert feet_of(chart_from("L U L D U U U . . . . R R R R L")) == "G D G D G D G D D D D G".split()


def test_long_run_alone_between_rests_is_left_to_the_engine():
    chart = chart_from(". . . . . . . . . . . . U U U U")
    _, rows, _ = parity.analyze(chart, TIMING_170)
    assert not any(row.jack_chain or row.alternates for row in rows)
    assert feet_of(chart, TIMING_170) == feet_of(chart, TIMING_170, engine=True)


def test_a_burst_under_a_hold_is_not_a_sequence_of_jacks():
    # The right foot is pinned on its hold, which is enough to settle the reading.
    chart = simfile.Chart()
    for row, line in ((192, "0002"), (204, "1000"), (216, "1000"), (228, "1000"), (240, "0003"), (252, "0100")):
        chart.rows[row] = line
    _, rows, _ = parity.analyze(chart, TIMING_140)
    assert not any(row.jack_chain for row in rows)


def test_jacks_are_labelled_ja():
    _, _, annotations = parity.analyze(chart_from("L D U U U U R D U L"), TIMING_140)
    assert "JA" in annotations[3]


def test_a_bracket_does_not_count_in_the_length_of_a_run():
    # The Up of the bracket makes four notes on Up, but the run itself is three.
    chart = chart_from("D U R UR U U U R")
    _, rows, _ = parity.analyze(chart, TIMING_140)
    assert [row.stream_repeat for row in rows[4:7]] == [True, True, True]
    # Without a bracket, four single notes are a jack run: nothing is flagged.
    _, rows, _ = parity.analyze(chart_from("D U R U U U U R"), TIMING_140)
    assert not any(row.stream_repeat for row in rows)


def test_isolated_triple_stays_a_jack():
    counts, _, _ = parity.analyze(chart_from("L . . . U U U . . . L . . . R"), TIMING_140)
    assert counts["jacks"] == 2
    assert counts["footswitches"] == 0


def test_isolated_pair_stays_a_jack():
    # Between two rests the player has the time to stay on the panel.
    counts, _, _ = parity.analyze(chart_from("L . . . U U . . . L . . . R"), TIMING_140)
    assert counts["jacks"] == 1
    assert counts["footswitches"] == 0


def test_slow_pairs_are_left_to_the_engine():
    # 16ths at 90 BPM are 0.167 s apart: above the threshold of the correction.
    chart = chart_from("L D U U D D U U L D R")
    assert feet_of(chart, TIMING_90) == feet_of(chart, TIMING_90, engine=True)


def test_slow_run_that_a_jack_lands_right_is_a_jack():
    # Measure 35 of What Is Light Where Is Laughter (Wister MEGAPACK), 8ths at 174 BPM: the four Up arrows are a jack.
    # The engine read them G D G G D G D, mixing footswitches and a jack to spare the distance of the next move.
    chart = chart_from("L U U U U D R", 24)
    assert feet_of(chart, TIMING_174, engine=True) == "G D G G D G D".split()
    assert feet_of(chart, TIMING_174) == "G D D D D G D".split()
    assert feet_of(chart_from("R D D D D U L", 24), TIMING_174) == "D G G G G D G".split()
    assert feet_of(chart_from("L U U U U L", 24), TIMING_174) == "G D D D D G".split()


def test_slow_runs_that_only_alternating_lands_right_are_left_to_the_costs():
    chart = chart_from("L U U R", 24)
    _, rows, _ = parity.analyze(chart, TIMING_174)
    assert not any(row.slow_jack for row in rows)
    assert feet_of(chart, TIMING_174) == "G D G D".split()


def test_slow_runs_that_both_readings_land_right_are_jacks_unless_the_chart_is_written_for_footswitches():
    # R U U D D L goes D G G D D G as well as D G D G D G: the style of the chart decides.
    tail = " . . . . R . U . U . D . D . L"
    _, rows, _ = parity.analyze(chart_from("L D U R L D U R L D U R L D U R" + tail), TIMING_140)
    assert [row.slow_jack for row in rows[-6:]] == [False, False, True, False, True, False]
    assert feet_of(chart_from("L D U R L D U R L D U R L D U R" + tail))[-6:] == "D G G D D G".split()
    _, rows, _ = parity.analyze(chart_from(FOOTSWITCH_STREAM + tail), TIMING_140)
    assert not any(row.slow_jack for row in rows)


def chart_of_lines(lines, rows_per_step: int = 24) -> simfile.Chart:
    chart = simfile.Chart()
    for index, line in enumerate(lines):
        chart.rows[192 + rows_per_step * index] = line
    return chart


def test_a_foot_lifts_for_a_mine_on_the_arrow_it_just_played():
    # Measures 21 and 22 of What Is Light Where Is Laughter (Hard), 8ths at 174 BPM: each mine falls on the arrow
    # just played, and the feet simply take turns. The engine kept the foot off every mined arrow, in five DS.
    chart = chart_of_lines(["0001", "0010", "0010", "01M0", "1M00", "M001", "010M", "0M10", "1000"])
    assert feet_of(chart, TIMING_174, engine=True) == "D G D D D D D D G".split()
    counts, _, _ = parity.analyze(chart, TIMING_174)
    assert counts["doublesteps"] == 0
    assert feet_of(chart, TIMING_174) == "D G G D G D G D G".split()


def test_a_mine_still_marks_the_double_step_that_spares_a_crossover():
    # Left, Down, then Right with a mine on Down: taking turns would cross the feet, the mine says to double step.
    chart = chart_of_lines(["0001", "1000", "0100", "0M01", "1000"])
    assert feet_of(chart, TIMING_174) == "D G D D G".split()


def test_a_foot_stays_put_rather_than_switching_for_nothing():
    # Measure 23 of What Is Light Where Is Laughter (Hard): [LD] D [DU], each time one foot stays where it was.
    # Both readings cost the same to the engine, which kept the footswitch it found first.
    chart = chart_of_lines([], 24)
    chart.rows = {192: "1000", 216: "0100", 240: "1001", 288: "1100", 312: "0100", 336: "0110", 384: "0001", 408: "1000"}
    assert feet_of(chart, TIMING_174, engine=True)[4] == "G"
    counts, _, _ = parity.analyze(chart, TIMING_174)
    assert counts["footswitches"] == 0
    assert feet_of(chart, TIMING_174) == "G D GD GD D GD D G".split()


# Measures 86 and 87 of What Is Light Where Is Laughter (Hard), after a plain walk long enough that the chart isn't one
# written for sideswitches. The mines fall where no foot stands, or under a foot that can only lift.
PLAIN_WALK = {192 + 24 * i: "1000 0100 0001 0010".split()[i % 4] for i in range(640)}
MEASURES_86_87 = ((96, "1000"), (120, "0100"), (144, "0200"), (192, "0310"), (216, "0001"), (240, "0M01"), (264, "1000"),
                  (288, "100M"), (312, "0100"), (336, "1000"), (360, "1M00"), (384, "0010"), (408, "1000"))


def test_a_mine_does_not_turn_a_jack_of_a_side_arrow_by_its_own_foot_into_a_sideswitch():
    # The player: Up with the left foot, two Right in a jack of the right foot, then two Left in a jack of the left foot.
    # The engine charges a jack for a mine anywhere on its row, and crossed the feet into three sideswitches.
    chart = simfile.Chart(rows={**PLAIN_WALK, **{192 + 24 * 640 + row: line for row, line in MEASURES_86_87}})
    _, _, engine_annotations = parity.analyze(chart, TIMING_174, engine=True)
    assert sum("SS" in tech for tech in engine_annotations[640:]) == 3
    _, _, annotations = parity.analyze(chart, TIMING_174)
    assert not any({"SS", "XO", "FS"} & set(tech) for tech in annotations[640:])
    assert feet_of(chart, TIMING_174)[640:] == "G D D G D D G G D G G D G".split()


def test_a_foot_lifts_for_a_mine_after_a_jump():
    # Measure 17 of the same chart: [LR] with a mine on Up, then Right with a mine on Left. The left foot lifts.
    chart = chart_of_lines(["0010", "00M0", "1001", "M001", "1000", "0001", "0001", "1000"])
    assert "SS" in sum(parity.analyze(chart, TIMING_174, engine=True)[2], [])
    assert feet_of(chart, TIMING_174)[1:4] == "GD D G".split()
    counts, _, _ = parity.analyze(chart, TIMING_174)
    assert counts["sideswitches"] == counts["crossovers"] == 0


def test_adjacent_jump_in_a_stream_is_a_bracket():
    assert feet_of(chart_from("R D D D UR U U U R"))[4] == "D"
    assert feet_of(chart_from("L D D D LU U U U L"))[4] == "G"


@pytest.mark.parametrize("head", ["0200", "0400"])
def test_pair_ending_on_a_hold_head_is_not_forced_into_a_footswitch(head):
    # The foot on the head must stay there, so the next arrow belongs to the other foot.
    chart = simfile.Chart()
    for row, line in ((192, "0001"), (204, "1000"), (216, "0100"), (228, head), (252, "1300"), (264, "0010")):
        chart.rows[row] = line
    _, rows, _ = parity.analyze(chart, TIMING_140)
    if head == "0200":
        # A hold pins its foot: the pair is left to the engine's costs. A roll pins none, the feet take turns on it,
        # and a footswitch onto its head would have the left foot play Left right after, a double step under it.
        assert not any(row.stream_repeat for row in rows)
    assert feet_of(chart)[3:5] == ["D", "G"]


def test_crossover_forced_by_a_hold_is_not_penalized():
    # Left foot on the Up hold: the Left arrow can only be crossed over by the right foot.
    # Penalizing that would flip the whole walk just to avoid it.
    chart = simfile.Chart()
    for row, line in ((192, "1000"), (204, "0100"), (216, "0020"), (228, "1000"), (240, "0030"), (252, "0100")):
        chart.rows[row] = line
    assert feet_of(chart)[:4] == ["G", "D", "G", "D"]
    chart = simfile.Chart()
    for row, line in ((192, "0001"), (204, "0020"), (216, "1000"), (228, "0030"), (240, "0010")):
        chart.rows[row] = line
    assert feet_of(chart) == ["D", "G", "D", "G"]


# The end of measure 11 of Up Up Up and measure 12, as a player reads them.
TIMING_128 = simfile.Timing(offset=0.0, bpms=[(0.0, 128.0)])
HOLD_HEADS = ((168, "1000"), (180, "0010"), (192, "0100"), (204, "0200"), (216, "1000"), (240, "0010"), (264, "0310"),
              (288, "0100"), (300, "0200"), (312, "0001"), (336, "0010"), (360, "0310"), (384, "0100"), (396, "0100"),
              (408, "1000"))
HOLD_HEADS_FEET = "G D G D G G G D G D D D G D G".split()


def mirrored_lines(lines):
    return ((row, line[3] + line[1:3] + line[0]) for row, line in lines)


def test_pair_on_a_hold_head_is_a_footswitch_when_a_jack_would_cross_the_feet():
    # Down, Down, Left: if the left foot kept the Down hold, the right foot would cross over to Left.
    chart = chart_of(HOLD_HEADS)
    counts, _, _ = parity.analyze(chart, TIMING_128)
    assert feet_of(chart, TIMING_128) == HOLD_HEADS_FEET
    assert counts["footswitches"] == 3
    assert counts["jacks"] == 0
    assert counts["doublesteps"] == 2


def test_pair_on_a_hold_head_is_read_the_same_when_mirrored():
    assert feet_of(chart_of(mirrored_lines(HOLD_HEADS)), TIMING_128) == swapped(HOLD_HEADS_FEET)


# Measure 37 of Up Up Up: Left+Up with the left foot, then Down+Right with the right foot.
OPPOSITE_BRACKETS = ((192, "0100"), (204, "0200"), (216, "1000"), (240, "1310"), (264, "0101"), (288, "0010"), (312, "0001"))


def test_bracket_then_opposite_jump_is_a_bracket_of_the_other_foot():
    chart = chart_of(OPPOSITE_BRACKETS)
    counts, _, annotations = parity.analyze(chart, TIMING_128)
    assert feet_of(chart, TIMING_128) == "G D G G D G D".split()
    assert annotations[3] == annotations[4] == ["BR"]
    assert counts["kickswitches"] == 0


def test_engine_mode_keeps_paying_a_sideswitch_from_toe_to_heel():
    assert feet_of(chart_of(OPPOSITE_BRACKETS), TIMING_128, engine=True)[4] == "GD"


def test_opposite_jump_is_a_bracket_even_when_slow():
    # The hold pins one foot, so the first jump can only be a bracket of the other one.
    for held, bracket, opposite, first, second in ((1, "1310", "0101", "G", "D"), (2, "1130", "0011", "G", "D"),
                                                   (1, "0311", "1100", "D", "G"), (2, "0131", "1010", "D", "G")):
        head = "".join("2" if c == held else "0" for c in range(4))
        chart = chart_of(((192, head), (216, bracket), (240, opposite)))
        assert feet_of(chart, TIMING_90)[1:] == [first, second], bracket


def test_opposite_jumps_stay_jumps_when_nothing_starts_a_bracket():
    assert set(feet_of(chart_from("LU DR LU DR", 48), TIMING_90)) == {"GD"}


# Measure 49 of Spiral Tones (Challenge) and the notes before it, as a player reads them.
TIMING_145 = simfile.Timing(offset=0.0, bpms=[(0.0, 145.0)])
BRACKET_RUNS = ((120, "0001"), (144, "0010"), (156, "0M00"), (168, "0010"), (192, "110M"), (216, "0100"), (240, "0200"),
                (288, "0311"), (336, "11M0"), (360, "0100"), (384, "0100"), (408, "0100"), (432, "2000"), (456, "3002"),
                (480, "1M13"))
BRACKET_RUNS_FEET = "D G D G D G D G D G D G D G".split()


def test_notes_after_a_bracket_alternate_even_at_8ths():
    chart = chart_of(BRACKET_RUNS)
    _, _, annotations = parity.analyze(chart, TIMING_145)
    assert feet_of(chart, TIMING_145) == BRACKET_RUNS_FEET
    assert annotations[3:11] == [["BR"], ["FS"], ["FS"], ["BR"], ["BR"], ["FS"], ["FS"], ["FS"]]


def test_notes_after_a_bracket_are_read_the_same_when_mirrored():
    chart = chart_of(mirrored_lines(BRACKET_RUNS))
    assert feet_of(chart, TIMING_145) == swapped(BRACKET_RUNS_FEET)


def test_opposite_bracket_beats_a_mine_under_the_resting_foot():
    # Right foot on Up+Right, mine on Up: it can lift, so the left foot still brackets Left+Down.
    chart = chart_of(((192, "0200"), (240, "0311"), (288, "11M0")))
    assert feet_of(chart, TIMING_145)[1:] == ["D", "G"]


# Measure 36 of Triforce, as a player reads it: every jump is a bracket.
OVERLAPPING_BRACKETS = ((192, "0001"), (216, "1100"), (240, "0011"), (264, "1010"), (288, "0101"), (312, "1100"), (336, "0011"))


def test_bracket_sharing_an_arrow_with_the_one_before_is_a_bracket_and_a_footswitch():
    chart = chart_of(OVERLAPPING_BRACKETS)
    _, _, annotations = parity.analyze(chart, TIMING)
    assert feet_of(chart, TIMING) == "D G D G D G D".split()
    assert annotations[1:] == [["BR"], ["BR"], ["BR", "FS"], ["BR"], ["BR", "FS"], ["BR"]]


def test_bracket_sharing_an_arrow_is_read_the_same_when_mirrored():
    chart = chart_of(mirrored_lines(OVERLAPPING_BRACKETS))
    assert feet_of(chart, TIMING) == swapped("D G D G D G D".split())


def test_slow_jump_sharing_an_arrow_is_not_forced_into_a_bracket():
    # Too slow for a footswitch: the left foot stays on Up and the right foot takes Right.
    chart = chart_of(((192, "0200"), (240, "1310"), (288, "0011")))
    assert feet_of(chart, TIMING_90)[2] == "GD"


# Measures 17 to 20 of Exquisite (Challenge 10, BXF BT SS), 140 BPM, as read by a player, in a chart written for
# brackets: every jump is one, and the feet take turns on them even when they share an arrow a dotted 8th or a
# quarter note apart, which makes a bracket and a footswitch. The [DR] of measure 18 is a bracket too: the right
# foot is on Right and the left one on Up, so a jump would send the left foot across the pad.
EXQUISITE_17_TO_20 = ((144, "1000"), (156, "0001"), (168, "0100"), (180, "0010"), (192, "2100"), (228, "3000"), (240, "0001"), (252, "0010"), (264, "0001"), (276, "0100"), (288, "0011"),
                      (324, "1100"), (360, "0102"), (384, "0010"), (396, "0003"), (432, "0001"), (456, "0010"), (480, "0101"),
                      (528, "1010"), (576, "0012"), (612, "0003"), (624, "1000"), (636, "0100"), (648, "0010"), (660, "0001"),
                      (672, "1100"), (708, "0011"), (744, "2010"), (768, "0100"), (780, "3000"), (804, "0010"), (840, "0001"),
                      (864, "1100"), (912, "0011"))
# Opposite jumps in 16ths, all brackets, then a rest: before the excerpt, they make it a chart written for brackets.
BRACKET_WALK = "R LD UR LU DR LD UR LU DR"


def test_brackets_take_turns_at_any_speed_in_a_chart_written_for_them():
    chart = walk_then(EXQUISITE_17_TO_20, BRACKET_WALK)
    _, rows, annotations = parity.analyze(chart, TIMING_140)
    assert all(row.bracket_style for row in rows)
    start = [row.row for row in rows].index(144 + 384)
    assert feet_of(chart)[start:] == "G D".split() * 15
    tech = {row.row - 384: annotations[i] for i, row in enumerate(rows) if row.row >= 576}
    assert tech[360] == tech[576] == tech[744] == ["BR", "FS"]   # a dotted 8th, a quarter note, a dotted 8th
    assert tech[480] == tech[528] == ["BR"]
    assert sum(row.note_count == 2 and not parity._is_bracket(row) for row in rows[start:]) == 0


def test_brackets_take_turns_at_any_speed_in_a_chart_written_for_them_when_mirrored():
    chart = walk_then(mirrored_lines(EXQUISITE_17_TO_20), mirrored(BRACKET_WALK))
    start = [row.row for row in parity.analyze(chart, TIMING_140)[1]].index(144 + 384)
    assert feet_of(chart)[start:] == "D G".split() * 15


def test_brackets_sharing_an_arrow_slowly_stay_jumps_in_a_chart_not_written_for_brackets():
    # Slow opposite jumps first, read as jumps: the excerpt's brackets alone don't make a style.
    chart = walk_then(EXQUISITE_17_TO_20, "LU . . . DR . . . LU . . . DR . . . LU . . . DR . . . LU . . . DR")
    _, rows, annotations = parity.analyze(chart, TIMING_140)
    assert not any(row.bracket_style for row in rows)
    tech = {row.row - 384: annotations[i] for i, row in enumerate(rows) if row.row >= 576}
    assert tech[360] == tech[744] == []


def test_a_chart_is_written_for_brackets_from_45_percent_of_its_jumps_and_enough_of_them():
    def walk(brackets: int, jumps: int) -> list:
        rows = []
        for n in range(jumps):
            row = parity.Row(0.2 * n, 0.0, 0, note_mask=0b0011, note_count=2, parity_notes=2)
            row.where[parity.LEFT_HEEL], row.where[parity.LEFT_TOE if n < brackets else parity.RIGHT_HEEL] = 1, 0
            rows.append(row)
        return rows
    assert parity._leans_on_brackets(walk(9, 20))
    assert not parity._leans_on_brackets(walk(9, 21))
    assert not parity._leans_on_brackets(walk(7, 8))


def test_a_bracket_does_not_take_the_arrow_of_a_single_note_to_free_the_next_one():
    # In a chart written for brackets, R U [UR] [LD]: the left foot stays on Up for the jump, rather than the right foot
    # taking Up in a bracket only so that the opposite bracket after it costs nothing.
    walk = " . . . . . . . R . U . UR . . . LD . . . R"
    chart = chart_from(BRACKET_WALK + walk)
    _, rows, annotations = parity.analyze(chart, TIMING_140)
    assert all(row.bracket_style for row in rows)
    assert feet_of(chart)[-3:-1] == ["GD", "GD"] and annotations[-3] == []
    assert feet_of(chart_from(mirrored(BRACKET_WALK + walk)))[-3:-1] == ["GD", "GD"]


def test_opposite_jump_is_a_bracket_after_a_four_panel_row_with_a_switched_hold():
    # Measures 42 and 43 of UFO-mie: Up+Right held, Left+Down on top, then the same again.
    chart = chart_of(((192, "0022"), (216, "2233"), (240, "3300"), (384, "0022"), (408, "2233"), (432, "3300")))
    _, rows, _ = parity.analyze(chart, TIMING_140)
    assert feet_of(chart)[2] == "D"


def test_opposite_jump_is_a_bracket_while_the_foot_of_the_first_one_keeps_a_hold():
    # Right foot on Down (held) and Right, then Left+Up with the left foot, under the hold.
    lines = ((168, "1000"), (192, "0201"), (240, "1010"), (264, "0300"))
    assert feet_of(chart_of(lines), TIMING_145) == ["G", "D", "G"]
    assert feet_of(chart_of(mirrored_lines(lines)), TIMING_145) == ["D", "G", "D"]


def test_adjacent_jumps_in_a_row_on_the_same_side_are_jumps():
    # Left+Up then Left+Down, as at measure 119 of All Of Your Love (Wister MEGAPACK), read by its author: brackets would
    # only move the left foot from one pair of arrows to the other. Two plain jumps.
    chart = chart_of(((192, "0001"), (216, "1010"), (240, "1100"), (264, "0001")))
    assert feet_of(chart, TIMING) == "D GD GD D".split()
    assert feet_of(chart_of(mirrored_lines(((192, "0001"), (216, "1010"), (240, "1100"), (264, "0001")))), TIMING) == "G GD GD G".split()


def _bracket_then_notes(first_where: dict, count: int, gap: float = 0.2) -> list:
    bracket = parity.Row(0.0, 0.0, 0, note_mask=0b0011, parity_notes=2)
    for foot, column in first_where.items():
        bracket.where[foot] = column
    return [bracket] + [parity.Row(gap * (n + 1), 0.0, 0, note_mask=0b0010) for n in range(count)]


BRACKET_WHERE = {parity.LEFT_HEEL: 1, parity.LEFT_TOE: 0}


def test_notes_after_a_bracket_are_flagged_but_not_after_a_two_feet_jump():
    rows = _bracket_then_notes(BRACKET_WHERE, 3)
    assert parity._mark_bracket_runs(rows)
    assert [row.alternates for row in rows] == [False, True, True, True]
    rows = _bracket_then_notes({parity.LEFT_HEEL: 0, parity.RIGHT_HEEL: 1}, 3)
    assert not parity._mark_bracket_runs(rows)


def test_notes_after_a_bracket_stop_being_flagged_when_too_slow():
    assert not parity._mark_bracket_runs(_bracket_then_notes(BRACKET_WHERE, 3, gap=parity.FOOTSWITCH_CUTOFF))


def test_notes_after_a_bracket_are_flagged_whatever_their_number():
    rows = _bracket_then_notes(BRACKET_WHERE, parity.MAX_RUN + 4)
    assert parity._mark_bracket_runs(rows)
    assert all(row.alternates for row in rows[1:])


def test_a_bracket_opens_a_series_of_footswitches_before_a_burst():
    # The first Up can't be a jack of the bracket, and the feet land right for the burst on Right.
    chart = chart_from("L UR U U U R R R")
    _, rows, annotations = parity.analyze(chart, TIMING_140)
    assert not any(row.jack_chain for row in rows)
    assert feet_of(chart) == "G D G D G D D D".split()


# Measures 131-132 of Into Dark, a chart tagged BxF+, in 16ths: a bracket, runs of Down and Up, then Right.
TIMING_174 = simfile.Timing(offset=0.0, bpms=[(0.0, 174.0)])
BRACKET_SERIES = tuple((192 + 12 * n, line) for n, line in enumerate(
    ("1000 0101 0100 0100 0100 0010 0010 0010 0010 0100 0100 0100 0100 "
     "0010 0010 0010 0010 0100 0100 0100 0100 0010 0010 0001").split()))
BRACKET_SERIES_FEET = "G D G D G D G D G D G D G D G D G D G D G D G D".split()


def test_a_series_opened_by_a_bracket_is_all_footswitches():
    chart = chart_of(BRACKET_SERIES)
    counts, rows, annotations = parity.analyze(chart, TIMING_174)
    assert feet_of(chart, TIMING_174) == BRACKET_SERIES_FEET
    assert not any(row.jack_chain for row in rows)
    assert not any("JA" in tech for tech in annotations)


def test_a_series_opened_by_a_bracket_mirrored():
    chart = chart_of(mirrored_lines(BRACKET_SERIES))
    assert feet_of(chart, TIMING_174) == swapped(BRACKET_SERIES_FEET)


# Measure 18 of The Girl Who Glitched, a chart tagged KS, and the note before it.
TIMING_155 = simfile.Timing(offset=0.0, bpms=[(0.0, 155.0)])
KICK_SWITCHES = ((168, "1000"), (192, "0100"), (216, "0200"), (228, "0001"), (240, "0300"), (252, "0100"),
                 (264, "1000"), (288, "0010"), (312, "0020"), (324, "0001"), (336, "0030"), (348, "0010"), (360, "1000"))


def chart_of(lines) -> simfile.Chart:
    chart = simfile.Chart()
    chart.rows.update(lines)
    return chart


def test_taking_the_place_of_the_foot_on_a_hold_is_a_kick_switch():
    # Left foot on the Down hold, right foot on Right, then right foot on Down.
    chart = chart_of(KICK_SWITCHES)
    counts, rows, annotations = parity.analyze(chart, TIMING_155)
    assert feet_of(chart, TIMING_155) == "G D G D D G D G D D G".split()
    assert [row.row for row, tech in zip(rows, annotations) if "KS" in tech] == [252, 348]
    assert annotations[4] == ["KS"]  # a double step onto the arrow the other foot rests on: the KS says it all
    assert annotations[2] == ["FS"]  # a tap followed by a hold head stays a plain footswitch
    assert counts["kickswitches"] == 2
    assert counts["doublesteps"] == 0


def test_the_engine_reading_keeps_the_double_step_of_a_kick_switch():
    # The rating model is trained on the counts of engine=True.
    counts, _, annotations = parity.analyze(chart_of(KICK_SWITCHES), TIMING_155, engine=True)
    assert annotations[4] == ["DS", "KS"]
    assert counts["doublesteps"] == 2


def test_kick_switch_is_read_the_same_when_mirrored():
    chart = chart_of((row, line[3] + line[1:3] + line[0]) for row, line in KICK_SWITCHES)
    counts, rows, annotations = parity.analyze(chart, TIMING_155)
    assert feet_of(chart, TIMING_155) == swapped("G D G D D G D G D D G".split())
    assert [row.row for row, tech in zip(rows, annotations) if "KS" in tech] == [252, 348]


def test_kick_switch_on_up_with_a_mine_on_the_tail_row():
    # Measure 25 of Chemical Plant Zone, which a player confirmed: right foot on the Up hold,
    # left foot on Left, then left foot on Up. A mine sits on the row of each tail.
    timing = simfile.Timing(offset=0.0, bpms=[(0.0, 128.0)])
    chart = chart_of(((168, "1000"), (192, "0020"), (216, "1000"), (228, "0M30"), (240, "0010"), (252, "0001"),
                      (264, "1000"), (276, "0010"), (288, "0020"), (312, "0001"), (324, "0M30"), (336, "0010"),
                      (348, "1000")))
    _, rows, annotations = parity.analyze(chart, timing)
    assert feet_of(chart, timing) == "G D G G D G D G D D G".split()
    assert [row.row for row, tech in zip(rows, annotations) if "KS" in tech] == [240, 336]
    assert annotations[3] == annotations[9] == ["KS"]


# Measures 46 to 52 of Levitation Minneapolis (Challenge 13, B+XF BT+ KS+), 145 BPM, as read by a player, in a chart
# written for brackets. [U R] with Right held is a bracket of the right foot, which keeps Right with its heel or its toe
# until measure 48. Under that hold, the feet keep taking turns: the left foot plays Left and the Up or Down of its
# turn, the right foot taps the Up or Down of its own with its other part, a bracket tap (BT), rather than the left foot
# crossing the pad alone. A mine on Left tells the left foot to leave it for the arrow the right foot just held: a double
# step and a kick switch, written KS. Measures 49 and 50 are the same around a Left hold, and in measure 51, under Right
# held again, L D D U L goes left, right (BT), left (FS), right (BT), left: the footswitch keeps the stream on its feet.
LEVITATION_46_TO_52 = ((0, "0001"), (12, "0010"), (24, "0101"), (36, "1000"), (48, "0001"), (60, "1100"),
                       (72, "0001"), (84, "0010"), (96, "0101"), (108, "1000"), (120, "0001"), (132, "0100"),
                       (144, "0010"), (168, "1000"), (180, "0012"), (216, "0100"), (240, "0020"), (264, "1000"),
                       (276, "0030"), (282, "M000"), (288, "0010"), (312, "0100"), (324, "1000"), (336, "0100"),
                       (360, "0010"), (384, "0200"), (408, "1000"), (420, "0300"), (426, "M000"), (432, "0100"),
                       (456, "0010"), (468, "0103"), (480, "0001"), (504, "1000"), (528, "0001"), (540, "0010"),
                       (552, "0100"), (564, "2010"), (612, "0100"), (624, "0010"), (648, "0100"), (672, "0020"),
                       (696, "0001"), (708, "0030"), (714, "000M"), (720, "0010"), (744, "0100"), (756, "0010"),
                       (780, "0100"), (792, "0010"), (816, "0200"), (840, "0001"), (852, "0300"), (858, "000M"),
                       (864, "0100"), (876, "0010"), (888, "0001"), (900, "3010"), (912, "0100"), (936, "1000"),
                       (948, "0102"), (972, "0010"), (984, "0100"), (1008, "1000"), (1020, "0100"), (1032, "0100"),
                       (1044, "0010"), (1056, "1000"), (1080, "0010"), (1092, "0100"), (1104, "0010"),
                       (1116, "1000"), (1128, "0010"), (1152, "1000"), (1164, "0010"), (1176, "0010"),
                       (1188, "0100"), (1200, "1000"), (1224, "0100"), (1236, "0010"), (1248, "0100"),
                       (1260, "1003"))
LEVITATION_FEET = ("G D G D G G D G D G D G G D G D G D G D G D G D G D D G D G D G D D G D G D G D G D G D G "
                   "D G D G D G D G D G D G D G D G").split()
# No BT at 900, where Left ends as the toe of the foot holding it taps Up: the hold is over, as a player reads it.
LEVITATION_TECH = {180: ["BR"], 240: ["BT"], 288: ["KS"], 312: ["BT"], 336: ["BT"], 384: ["BT"], 432: ["KS"],
                   456: ["BT"], 564: ["BR"], 624: ["BT"], 672: ["BT"], 720: ["KS"], 744: ["BT"], 780: ["BT"],
                   816: ["BT"], 864: ["KS"], 876: ["BT"], 948: ["BR"], 984: ["BT"], 1020: ["BT"],
                   1032: ["FS"], 1044: ["BT"], 1080: ["BT"], 1104: ["BT"], 1128: ["BT"], 1164: ["BT"], 1176: ["FS"],
                   1188: ["BT"], 1224: ["BT"], 1248: ["BT"]}


def test_the_foot_holding_a_side_arrow_brackets_under_it_in_a_chart_written_for_brackets():
    chart = walk_then(LEVITATION_46_TO_52, BRACKET_WALK)
    _, rows, annotations = parity.analyze(chart, TIMING_145)
    assert all(row.bracket_style for row in rows)
    start = [row.row for row in rows].index(168 + 384)
    assert feet_of(chart, TIMING_145)[start:] == LEVITATION_FEET
    assert {row.row - 384: annotations[i] for i, row in enumerate(rows[start:], start) if annotations[i]} == LEVITATION_TECH


def test_the_foot_holding_a_side_arrow_brackets_under_it_when_mirrored():
    chart = walk_then(mirrored_lines(LEVITATION_46_TO_52), mirrored(BRACKET_WALK))
    _, rows, annotations = parity.analyze(chart, TIMING_145)
    start = [row.row for row in rows].index(168 + 384)
    assert feet_of(chart, TIMING_145)[start:] == swapped(LEVITATION_FEET)
    assert {row.row - 384: annotations[i] for i, row in enumerate(rows[start:], start) if annotations[i]} == LEVITATION_TECH


# Measures 18 and 19 of Levitation Minneapolis, Right held from measure 18: the player who avoids crossovers and
# sideswitches still taps beside the hold. The DOUBLE STEP profile only replaces those, so it reads this as TECH does.
LEVITATION_18_TO_19 = ((132, "0010"), (144, "0100"), (168, "1000"), (180, "0102"), (216, "0010"), (240, "0200"),
                       (264, "1000"), (276, "0300"), (282, "M000"), (288, "0100"), (312, "0010"), (324, "1000"),
                       (336, "0010"), (360, "0100"), (384, "0020"), (408, "1000"), (420, "0030"), (426, "M000"),
                       (432, "0010"), (456, "0100"), (468, "0013"))


def test_the_double_step_profile_keeps_the_bracket_taps():
    chart = walk_then(LEVITATION_18_TO_19, BRACKET_WALK)
    _, rows, tech = parity.analyze(chart, TIMING_145)
    _, _, profiled = parity.analyze(chart, TIMING_145, profile=parity.DoubleStepProfile())
    assert profiled == tech
    assert [tech[i] for i, row in enumerate(rows) if row.row - 384 in (384, 408, 432)] == [["BT"], [], ["KS"]]
    assert feet_of(chart, TIMING_145, profile=parity.DoubleStepProfile()) == feet_of(chart, TIMING_145)


# Measures 30 to 32 of Levitation Minneapolis. In m31, the left foot brackets [L U] held, and after a mine on Down,
# [L U R] with Up and Right held goes to the right foot, which brackets [U R] and takes Up from the left one (BR, FS),
# while the left foot taps Left: the feet take turns, as in m35, its mirror. The left foot came to [L U] from Up, which
# it played with its heel: keeping that heel on Up and the toe on Left, the search then saw no jack in the left foot
# bracketing [L U] again with its heel on Left, so the mine asked for nothing. No foot ever brackets that way round.
LEVITATION_30_TO_32 = ((0, "0010"), (12, "1000"), (36, "1000"), (48, "0101"), (72, "1000"), (84, "0010"), (96, "1100"),
                       (108, "0001"), (120, "1000"), (132, "0001"), (144, "0010"), (156, "0100"), (168, "0010"),
                       (180, "0101"), (204, "2020"), (228, "3030"), (234, "0M00"), (240, "1022"), (264, "0133"),
                       (276, "0010"), (300, "1000"), (312, "0010"), (324, "1000"), (336, "0100"), (360, "0010"),
                       (372, "0100"), (384, "0010"), (396, "0001"), (420, "0100"), (432, "0010"), (456, "1000"),
                       (468, "0010"), (480, "1000"), (492, "0001"), (504, "0010"), (516, "0001"), (528, "0100"),
                       (540, "0010"), (564, "1100"))


@pytest.mark.parametrize("profile", [None, parity.DoubleStepProfile()])
def test_a_foot_never_brackets_with_its_heel_on_up(profile):
    for lines, walk, feet in ((LEVITATION_30_TO_32, BRACKET_WALK, ["G", "GD", "G"]),
                              (mirrored_lines(LEVITATION_30_TO_32), mirrored(BRACKET_WALK), ["D", "GD", "D"])):
        chart = walk_then(lines, walk)
        _, rows, annotations = parity.analyze(chart, TIMING_145, profile=profile)
        bracket = next(i for i, row in enumerate(rows) if row.row == 204 + 384)
        assert [annotations[i] for i in range(bracket, bracket + 2)] == [["BR"], ["BR", "FS"]]
        assert feet_of(chart, TIMING_145, profile=profile)[bracket:bracket + 3] == feet
        # Nor during the search: a twisted foot would weigh its jacks and moves differently.
        assert not any(parity._twisted_foot(placement) for placement in
                       (placement for placements in parity.PERMUTATIONS.values() for placement in placements))


# Measures 23 and 24 of Girls On the Dance Floor (Wister MEGAPACK, Challenge), 170.4 BPM, as read by its author: [L D]
# held is a plain jump, the left foot keeping Left, then Up held is a bracket tap of the left foot, its toe beside the
# heel that holds Left, and Right goes to the right foot without a double step. Not a bracket of the left foot right
# after its Left, nor the feet crossing to spare it: a jump, where both feet just landed, doesn't make the tap hasty.
GIRLS_ON_THE_DANCE_FLOOR_23_TO_24 = ((0, "0010"), (24, "10M0"), (48, "0200"), (72, "0310"), (96, "0002"), (120, "1003"),
                                     (144, "M010"), (168, "01M0"), (192, "0002"), (240, "1003"), (264, "2200"),
                                     (312, "0020"), (324, "3330"), (336, "0002"), (360, "0013"), (372, "0001"))
TIMING_170 = simfile.Timing(offset=0.0, bpms=[(0.0, 170.4)])


def test_a_bracket_tap_right_after_a_jump_is_not_hasty():
    for lines, feet in ((GIRLS_ON_THE_DANCE_FLOOR_23_TO_24, "D G D G D G D G D G GD G D".split()),
                        (mirrored_lines(GIRLS_ON_THE_DANCE_FLOOR_23_TO_24), "G D G D G D G D G D GD D G".split())):
        chart = chart_of(lines)
        _, rows, annotations = parity.analyze(chart, TIMING_170)
        assert feet_of(chart, TIMING_170)[:13] == feet
        assert [annotations[i] for i in range(10, 13)] == [[], ["BT"], []]
        assert not any("XO" in tech or "SS" in tech for tech in annotations)


# Measures 212 and 213 of We Can Bounce (Club Fantastic Season 2, Challenge), 195 BPM, in a chart written for brackets:
# under Left held, Down is a bracket tap of the left foot rather than a double step of the right one, as a player reads
# it. The toe keeps Left and the heel taps Down: never a toe on Down.
WE_CAN_BOUNCE_212_TO_213 = ((0, "0023"), (24, "0001"), (48, "1030"), (72, "0010"), (80, "0100"), (88, "0010"),
                            (96, "0001"), (120, "0200"), (144, "1000"), (168, "0302"), (192, "0100"), (216, "2003"),
                            (240, "0001"), (264, "3100"), (272, "0010"), (280, "0100"), (288, "2000"), (312, "0001"),
                            (336, "0100"), (360, "3001"), (384, "2000"), (408, "0100"), (432, "3001"))
TIMING_195 = simfile.Timing(offset=0.0, bpms=[(0.0, 195.0)])


def test_a_bracket_tap_on_down_under_a_held_side_arrow_keeps_the_toe_on_it():
    for lines, walk, side_toe, down_heel in (
            (WE_CAN_BOUNCE_212_TO_213, BRACKET_WALK, parity.LEFT_TOE, parity.LEFT_HEEL),
            (mirrored_lines(WE_CAN_BOUNCE_212_TO_213), mirrored(BRACKET_WALK), parity.RIGHT_TOE, parity.RIGHT_HEEL)):
        chart = walk_then(lines, walk)
        _, rows, annotations = parity.analyze(chart, TIMING_195)
        tap = next(i for i, row in enumerate(rows) if row.row == 336 + 384)
        assert annotations[tap] == ["BT"]
        side = 0 if side_toe == parity.LEFT_TOE else 3
        assert rows[tap].columns[side] == side_toe and rows[tap].columns[1] == down_heel


# Measures 22 and 23 of Levitation Minneapolis: [U R] after Right, with a mine on Down. The engine could land the left
# foot on Right and the right foot on Up, feet crossed: a heel on Up, the back to the screen, just before a Left of the
# left foot. Nobody jumps that way: the right foot brackets Up and Right, taking Up from the left foot (BR, KS), in every
# profile.
LEVITATION_22_TO_23 = ((12, "0010"), (24, "0100"), (48, "0020"), (72, "0001"), (84, "0030"), (90, "000M"), (96, "0010"),
                       (108, "0100"), (120, "0001"), (132, "3100"), (144, "0010"), (180, "1000"), (192, "0100"),
                       (204, "0020"), (216, "0001"), (228, "0030"), (234, "0M00"), (240, "0011"), (252, "1000"),
                       (264, "0002"), (276, "0100"), (300, "1003"), (312, "0100"), (324, "0020"))


@pytest.mark.parametrize("profile", [None, parity.DoubleStepProfile()])
def test_a_jump_never_hits_up_with_a_heel(profile):
    for lines, walk, feet in ((LEVITATION_22_TO_23, BRACKET_WALK, ["D", "G"]),
                              (mirrored_lines(LEVITATION_22_TO_23), mirrored(BRACKET_WALK), ["G", "D"])):
        chart = walk_then(lines, walk)
        _, rows, annotations = parity.analyze(chart, TIMING_145, profile=profile)
        jump = next(i for i, row in enumerate(rows) if row.row == 240 + 384)
        assert feet_of(chart, TIMING_145, profile=profile)[jump:jump + 2] == feet
        assert annotations[jump] == ["BR", "KS"]


# Measures 38 to 40 of My Name Is Skrillex (Wister MEGAPACK, Challenge 11), 117 BPM, as read by its author. From the
# Down hold of the right foot, measure 39 beat 2.50: Up with the left foot, which already stood there, while the right
# one ends its hold, Right, Left, Up in turns, then Right again with the right foot, a double step in an 8th, the left
# foot lifting for the mine on Left. Then in turns again up to the Up of measure 40 beat 1.75, and the double step on
# the Left in an 8th. The engine let the feet swap arrows as the hold ended and crossed them twice; and since it charges
# a double step the same at any speed, it put the one of measure 40 in a 16th, Down to Up with the right foot.
SKRILLEX_38_TO_40 = ((0, "0M00"), (12, "0001"), (24, "0100"), (36, "0010"), (48, "0M00"), (60, "1000"), (72, "0001"),
                     (84, "0010"), (96, "000M"), (108, "0100"), (120, "1000"), (132, "0100"), (144, "M000"),
                     (156, "0010"), (168, "0001"), (174, "1000"), (180, "0001"), (192, "M000"), (204, "0100"),
                     (216, "0010"), (228, "1000"), (240, "0001"), (252, "0010"), (264, "0200"), (276, "M000"),
                     (288, "0310"), (300, "0001"), (312, "1000"), (324, "0010"), (336, "M000"), (348, "0001"),
                     (360, "0100"), (372, "0001"), (384, "0M00"), (396, "1000"), (408, "0100"), (420, "0010"),
                     (432, "0M00"), (444, "1000"), (456, "0010"), (468, "1000"), (480, "00M0"), (492, "0001"),
                     (504, "0100"), (516, "0010"), (528, "0M00"), (540, "1000"), (552, "0100"), (564, "0010"),
                     (570, "0100"), (576, "0010"), (588, "0001"), (600, "1000"), (612, "0010"), (624, "0100"),
                     (636, "0001"), (648, "0020"), (672, "0M31"), (684, "1000"), (696, "0100"), (708, "0010"),
                     (720, "0M00"), (732, "0001"), (744, "1000"), (756, "0001"))
SKRILLEX_FEET = "G D G D D G D G D G G D G".split()  # from measure 39 beat 3, Up


def test_double_steps_go_where_the_notes_are_slower_and_feet_do_not_swap_arrows_as_a_hold_ends():
    for lines, feet in ((SKRILLEX_38_TO_40, SKRILLEX_FEET), (mirrored_lines(SKRILLEX_38_TO_40), swapped(SKRILLEX_FEET))):
        chart = chart_of((row + 192, line) for row, line in lines)
        _, rows, annotations = parity.analyze(chart, TIMING_117)
        start = [row.row for row in rows].index(288 + 192)
        assert feet_of(chart, TIMING_117)[start:start + len(feet)] == feet
        assert not any("XO" in tech for tech in annotations[start:start + len(feet)])


# Measures 95 and 96 of Jump (Wister MEGAPACK 2, Expert 12), 169 BPM, as read by its author: Right held by the right
# foot, Down held by the left one, then Left and Up held on top, all four at once. The right foot, which just played,
# doesn't take Down with its other part while the left one is free, and neither foot takes the hold of the other: each
# foot puts its toe on the new arrow next to the one its heel holds, two bracket taps, where the game once meant hands.
TIMING_169 = simfile.Timing(offset=0.0, bpms=[(0.0, 169.0)])
TIMING_117 = simfile.Timing(offset=0.0, bpms=[(0.0, 117.0)])
JUMP_95_TO_96 = ((240, "0310"), (252, "1000"), (264, "0010"), (276, "0100"), (288, "0001"), (300, "0010"), (312, "0100"),
                 (324, "1000"), (336, "0010"), (348, "1000"), (360, "0001"), (372, "0010"), (384, "0001"), (396, "0010"),
                 (408, "0001"), (420, "0100"), (432, "0010"), (444, "1000"), (456, "0002"), (504, "0200"), (552, "2020"),
                 (588, "3333"))


def test_four_held_arrows_are_two_brackets_one_per_foot():
    chart = chart_of(JUMP_95_TO_96)
    _, rows, annotations = parity.analyze(chart, TIMING_169)
    assert feet_of(chart, TIMING_169)[-3:] == ["D", "G", "GD"]
    assert rows[-1].columns == (parity.LEFT_TOE, parity.LEFT_HEEL, parity.RIGHT_TOE, parity.RIGHT_HEEL)
    assert annotations[-1] == ["BT", "BT"]


def test_bracket_taps_are_labelled_for_the_player_profiles_never_for_the_engine():
    chart = chart_of(JUMP_95_TO_96)
    counts, _, annotations = parity.analyze(chart, TIMING_169, profile=parity.DoubleStepProfile())
    assert annotations[-1] == ["BT", "BT"] and counts["bracket_taps"] == 2
    counts, _, annotations = parity.analyze_as_the_game(chart, TIMING_169)
    assert not any("BT" in tech for tech in annotations) and counts["bracket_taps"] == 0


def test_four_held_arrows_are_two_brackets_one_per_foot_when_mirrored():
    chart = chart_of(mirrored_lines(JUMP_95_TO_96))
    _, rows, annotations = parity.analyze(chart, TIMING_169)
    assert feet_of(chart, TIMING_169)[-3:] == ["G", "D", "GD"]
    assert rows[-1].columns == (parity.LEFT_HEEL, parity.RIGHT_HEEL, parity.LEFT_TOE, parity.RIGHT_TOE)
    assert annotations[-1] == ["BT", "BT"]


def test_the_foot_that_held_the_arrow_can_hit_it_again():
    chart = chart_of(((192, "0200"), (204, "0001"), (216, "0300"), (228, "0100"), (240, "0001"), (252, "0100")))
    counts, _, _ = parity.analyze(chart, TIMING_155)
    assert feet_of(chart, TIMING_155) == "G D G D G".split()
    assert counts["kickswitches"] == 0
    assert counts["doublesteps"] == 0


def test_kick_switch_needs_a_hold_on_the_row_before_and_a_short_gap():
    left, right = parity.LEFT_HEEL, parity.RIGHT_HEEL
    held = parity.Row(0.0, 0.0, 0, note_mask=0b1000, hold_mask=0b0010, columns=(0, left, 0, right))
    tapped = parity.Row(0.0, 0.0, 0, note_mask=0b1010, columns=(0, left, 0, right))
    taken = parity.Row(0.2, 1.0, 48, note_mask=0b0010, columns=(0, right, 0, 0))
    kept = parity.Row(0.2, 1.0, 48, note_mask=0b0010, columns=(0, left, 0, 0))
    assert parity._is_kickswitch(1, taken, held, 0.2)
    assert parity._is_kickswitch(1, taken, held, 60.0 / 180.0)  # a quarter note at 180 BPM, too slow for a doublestep
    assert not parity._is_kickswitch(1, taken, held, 60.0 / 150.0)
    assert not parity._is_kickswitch(1, kept, held, 0.2)
    assert not parity._is_kickswitch(1, taken, tapped, 0.2)


# Measures 5 and 6 of Blueprint Overdrive (Hard), as read by a player: the right foot is on the
# hold, so the left foot brackets the jump, then the same jump again, and the right foot takes Up.
TIMING_180 = simfile.Timing(offset=0.0, bpms=[(0.0, 180.0)])
HELD_JUMP = ((192, "0002"), (384, "1103"), (420, "1100"), (444, "0020"), (480, "1030"), (504, "0010"), (528, "0100"),
             (552, "0001"))
HELD_JUMP_FEET = "D G G D G D G D".split()


def test_jump_opposite_a_held_arrow_is_a_bracket_of_the_free_foot():
    chart = chart_of(HELD_JUMP)
    _, _, annotations = parity.analyze(chart, TIMING_180)
    assert feet_of(chart, TIMING_180) == HELD_JUMP_FEET
    assert annotations[1] == annotations[2] == ["BR"]


def test_jump_opposite_a_held_arrow_is_read_the_same_when_mirrored():
    assert feet_of(chart_of(mirrored_lines(HELD_JUMP)), TIMING_180) == swapped(HELD_JUMP_FEET)


def test_jump_opposite_a_held_arrow_stays_a_bracket_however_long_the_hold():
    # The cost of a slow bracket grows with the gap, but this foot had nothing else to do.
    for beats in (2, 4, 8, 16):
        for jump in ("1103", "1013"):
            lines = ((192, "0002"), (192 + 48 * beats, jump), (192 + 48 * beats + 48, "0001"))
            assert feet_of(chart_of(lines), TIMING_180) == ["D", "G", "D"], (beats, jump)


def test_jump_opposite_a_hold_that_goes_on_is_a_bracket_too():
    lines = ((192, "0002"), (288, "1100"), (336, "0003"))
    assert feet_of(chart_of(lines), TIMING_180) == ["D", "G"]


def test_engine_mode_keeps_its_cost_for_the_slow_bracket_opposite_a_held_arrow():
    # With a slow bracket to pay on the jump, the engine pays less by starting the hold crossed.
    chart = chart_of(((192, "0002"), (288, "1103"), (336, "0001")))
    assert feet_of(chart, TIMING_180, engine=True) == ["G", "G", "D"]


# Measure 103 of System, in 16ths at 170 BPM. The left foot has just hit Up, and the notes after the
# jump alternate from the right foot's release: a bracket would throw them into crossovers.
HELD_JUMP_IN_A_STREAM = ((180, "0002"), (192, "0010"), (216, "1103"), (240, "0010"), (252, "0100"), (264, "1000"),
                         (276, "0002"), (288, "1000"), (312, "0013"), (336, "0100"), (348, "0001"), (360, "1000"))


def test_jump_opposite_a_held_arrow_gives_way_in_a_stream_that_would_cross_the_feet():
    chart = chart_of(HELD_JUMP_IN_A_STREAM)
    counts, _, _ = parity.analyze(chart, TIMING_170)
    assert feet_of(chart, TIMING_170)[:8] == "D G GD G D G D G".split()
    assert counts["crossovers"] == 0


TIMING_60 = simfile.Timing(offset=0.0, bpms=[(0.0, 60.0)])  # a beat, or 48 rows, lasts one second


def test_side_arrow_after_a_long_silence_takes_the_foot_of_its_side():
    # Measures 54 to 57 of Dire Dire Docks (Beginner), tagged No Tech: the engine crosses twice.
    chart = chart_from("D L R", 96)
    counts, _, _ = parity.analyze(chart, TIMING_60)
    assert feet_of(chart, TIMING_60) == ["D", "G", "D"]
    assert counts["crossovers"] == 0


def test_long_silence_starts_at_exactly_its_limit():
    # Just under the limit, the walk goes on and crosses the feet to keep alternating.
    assert feet_of(chart_from("R D L", 47), TIMING_60) == ["D", "G", "D"]
    assert feet_of(chart_from("R D L", 48), TIMING_60) == ["D", "D", "G"]


def test_engine_mode_ignores_long_silences():
    chart = chart_from("R D L", 96)
    _, rows, _ = parity.analyze(chart, TIMING_60, engine=True)
    assert feet_of(chart, TIMING_60, engine=True) == ["D", "G", "D"]
    assert not any(row.new_start for row in rows)


def test_up_or_down_after_a_long_silence_takes_its_foot_from_the_notes_after_it():
    for before in "LR":
        for arrows, expected in (("D L", ["D", "G"]), ("D R", ["G", "D"]), ("U L", ["D", "G"]), ("U R", ["G", "D"])):
            chart = chart_from(f"{before} . . . . . . . {arrows}")
            assert feet_of(chart, TIMING_60)[1:] == expected, (before, arrows)


def test_lone_notes_between_long_silences_keep_alternating():
    # Nothing but the next note can choose the foot of a lone Up or Down.
    assert feet_of(chart_from("R U D L", 96), TIMING_60) == "D G D G".split()
    assert feet_of(chart_from("L U D R", 96), TIMING_60) == "G D G D".split()


def test_notes_after_a_long_silence_read_like_a_new_chart(monkeypatch):
    # How much a chart leans on sideswitches is the whole chart's, silences included: only the walk is compared here.
    monkeypatch.setattr(parity, "_leans_on_sideswitches", lambda rows: False)
    rng = random.Random(7)
    singles, jumps = "L D U R".split(), "LD LU DR UR LR".split()
    for _ in range(300):
        first = " ".join(rng.choice(singles + jumps) for _ in range(rng.randint(1, 8)))
        second = [rng.choice(singles)] + [rng.choice(singles * 3 + jumps) for _ in range(rng.randint(0, 10))]
        second = " ".join(second)
        whole = chart_from(f"{first} {'. ' * 12}{second}")  # 13 16ths at 140 BPM: 1.39 s
        alone = chart_from(second)
        _, rows, annotations = parity.analyze(whole, TIMING_140)
        size = len(second.split())
        assert feet_of(whole)[-size:] == feet_of(alone), (first, second)
        assert annotations[-size:] == parity.analyze(alone, TIMING_140)[2], (first, second)


def test_silence_is_measured_from_the_last_note_or_hold_tail():
    # A hold keeps a foot busy: only what comes after its tail is a rest.
    def rests(*lines):
        rows = parity.build_rows(chart_of(lines), TIMING_60)
        parity.assign_feet(rows)
        return [(round(row.rest, 3), row.new_start) for row in rows[1:]]

    assert rests((192, "0002"), (288, "0003"), (300, "1000")) == [(0.25, False)]
    assert rests((192, "0002"), (240, "0003"), (384, "1000")) == [(3.0, True)]
    assert rests((192, "0002"), (384, "1000"), (432, "0003")) == [(0.0, False)]
    assert rests((192, "0001"), (288, "1000")) == [(2.0, True)]


def test_only_a_single_note_starts_over_after_a_long_silence():
    rows = parity.build_rows(chart_from("L . . . . . . . UR", 12), TIMING_60)
    parity.assign_feet(rows)
    assert rows[0].new_start
    assert rows[1].rest == 2.0
    assert not rows[1].new_start


TEMPOS = [simfile.Timing(offset=0.0, bpms=[(0.0, bpm)]) for bpm in (120.0, 130.0, 140.0, 150.0, 170.0)]


def test_long_run_between_opposite_sides_alternates_at_any_tempo():
    for timing in TEMPOS:
        assert feet_of(chart_from("L D D D D R"), timing) == "G D G D G D".split()
        assert feet_of(chart_from("R U U U U U U L"), timing) == "D G D G D G D G".split()


def test_long_run_between_arrows_of_one_side_is_a_jack_at_any_tempo():
    # Only a jack lands right: alternating would end on the foot of the arrow after the run.
    for timing in TEMPOS:
        assert feet_of(chart_from("L D D D D L"), timing) == "G D D D D G".split()
        assert feet_of(chart_from("R U U U U R"), timing) == "D G G G G D".split()


def test_long_run_of_an_odd_length_between_arrows_of_one_side_alternates():
    for timing in TEMPOS:
        assert feet_of(chart_from("L D D D D D L"), timing) == "G D G D G D G".split()


def test_long_run_takes_its_ends_from_the_nearest_side_arrow():
    for timing in TEMPOS:
        # Up alternates from Left, so the right foot comes before the run and after it.
        assert feet_of(chart_from("L U D D D D R"), timing) == "G D G G G G D".split()
        # Short runs alternate too: Up Up Down end on the right foot, like the Right after the run.
        assert feet_of(chart_from("L U U D U U U U R"), timing) == "G D G D G G G G D".split()


def test_long_run_does_not_take_its_ends_through_another_long_run():
    _, rows, _ = parity.analyze(chart_from("L U U U U D U U U U R"), TIMING_140)
    assert not any(row.jack_chain for row in rows[6:10])


def test_long_run_of_an_odd_length_between_opposite_sides_is_left_to_the_costs():
    # Nothing lands right, so nothing is forced.
    _, rows, _ = parity.analyze(chart_from("L D D D D D R"), TIMING_140)
    assert not any(row.alternates or row.jack_chain for row in rows)


def test_jump_next_to_a_long_run_is_only_a_bracket_if_it_holds_its_arrow():
    _, rows, _ = parity.analyze(chart_from("LU D D D D R"), TIMING_140)
    assert not rows[0].bracket_wanted
    _, rows, _ = parity.analyze(chart_from("LD D D D D R"), TIMING_140)
    assert rows[0].bracket_wanted


def test_long_run_with_an_open_end_alternates_in_a_stream():
    for timing in TEMPOS:
        assert feet_of(chart_from("L D D D D"), timing) == "G D G D G".split()
        assert feet_of(chart_from("D D D D R"), timing) == "D G D G D".split()


def test_long_run_with_an_open_end_far_from_the_stream_is_left_to_the_engine():
    _, rows, _ = parity.analyze(chart_from("L . . . D D D D"), TIMING_140)
    assert not any(row.alternates or row.jack_chain for row in rows)


def test_sequence_with_no_burst_is_not_one_of_jacks_when_they_land_wrong():
    # Measure 68 of Preserved Valkyria: in jacks, the Right after the run would need the same foot.
    arrows = "L D D D D D D D D R R L"
    for timing in TEMPOS:
        assert feet_of(chart_from(arrows), timing) == "G D G D G D G D G D D G".split()


# Measure 36 of Moo Moo Meadows, with mines on the repeats, on a chart tagged FS with no JA.
MINES_IN_A_RUN = ((288, "0100"), (312, "0001"), (336, "0100"), (342, "00M0"), (348, "0100"), (360, "0100"), (372, "0100"),
                  (384, "0010"), (390, "000M"), (396, "0010"), (408, "1000"), (420, "0100"), (426, "00M0"), (432, "0100"),
                  (444, "0001"))


def test_mines_on_the_repeats_of_a_sequence_ask_for_footswitches():
    counts, rows, _ = parity.analyze(chart_of(MINES_IN_A_RUN), TIMING_128)
    assert not any(row.jack_chain for row in rows)
    assert counts["jacks"] == 0


# Measures 66 and 69 to 71 of Throw Handz (Expert 11), tagged FS+ BRFS, as read by a player.
THROW_HANDZ_66 = ((192, "2100"), (240, "3100"), (252, "0100"), (264, "0100"), (276, "0100"), (288, "0100"), (300, "0100"),
                  (312, "0100"), (324, "0100"), (336, "0101"), (348, "0100"), (360, "0100"), (372, "0100"))
THROW_HANDZ_69 = ((288, "4000"), (300, "0040"), (336, "0030"), (352, "3000"), (360, "0011"), (372, "1100"), (384, "0102"),
                  (432, "0103"), (444, "0100"), (456, "0100"), (468, "0100"), (480, "0100"), (492, "0100"), (504, "0100"),
                  (516, "0100"), (528, "1100"), (540, "0100"), (552, "0100"), (564, "0100"), (576, "0100"), (588, "0100"),
                  (600, "0100"), (612, "0100"), (624, "1100"), (636, "0100"), (648, "0100"), (660, "0100"), (672, "1000"))


def test_long_run_opened_by_a_jump_on_its_arrow_makes_that_jump_a_bracket():
    chart = chart_of(THROW_HANDZ_66)
    counts, _, annotations = parity.analyze(chart, TIMING)
    assert feet_of(chart, TIMING) == "G D G D G D G D G D G D G".split()
    assert annotations[0] == ["BR"]
    assert annotations[9] == ["BR", "FS"]
    assert counts["jacks"] == 0


def test_jump_right_before_its_opposite_bracket_is_a_bracket():
    chart = chart_of(THROW_HANDZ_69)
    counts, _, annotations = parity.analyze(chart, TIMING)
    assert feet_of(chart, TIMING) == "G D D G D G D G D G D G D G D G D G D G D G D G D G".split()
    assert annotations[2] == annotations[3] == ["BR"]
    assert annotations[4] == annotations[13] == annotations[21] == ["BR", "FS"]
    assert counts["jacks"] == 0


def test_jump_before_its_opposite_bracket_stays_a_jump_when_it_has_the_time():
    # Too far for a footswitch, so nothing ties them together.
    chart = chart_of(((96, "1000"), (192, "0011"), (240, "1100"), (264, "1000")))
    _, rows, _ = parity.analyze(chart, TIMING)
    assert feet_of(chart, TIMING)[1] == "GD"
    assert not rows[1].bracket_wanted


def test_a_round_tempo_reads_the_same_wherever_its_notes_fall():
    # At 150 BPM a 16th lasts a hair under or over 0.1 s, where a jack starts to cost a fortune.
    readings = {tuple(feet_of(chart_from("L D U U D D U U R D D D L", start=start), TIMING))
                for start in range(0, 192 * 8, 12)}
    assert len(readings) == 1


def test_a_gap_on_a_threshold_stays_on_the_same_side_of_it_wherever_the_notes_fall():
    # 16ths at 100 BPM last exactly FAST_GAP, so they are never a run, whatever the float noise.
    timing = simfile.Timing(offset=0.0, bpms=[(0.0, 100.0)])
    for start in range(0, 192 * 8, 12):
        rows = parity.build_rows(chart_from("L D D D D R", start=start), timing)
        assert parity._run_end(rows, 1) == 2, start


def test_a_rest_on_the_limit_stays_a_long_silence_wherever_the_notes_fall():
    for bpm in (60.0, 75.0, 90.0, 120.0, 150.0, 180.0, 240.0):
        timing = simfile.Timing(offset=0.0, bpms=[(0.0, bpm)])
        for start in range(0, 192 * 8, 12):
            rows = parity.build_rows(chart_from("L D", int(0.8 * bpm), start), timing)
            assert rows[1].rest == 1.0, (bpm, start)


# Measures a player confirmed, with notes that alternate after a bracket however many they are.
RESURRECTION_41 = ((204, "1000"), (216, "0001"), (228, "0010"), (240, "0100"), (252, "1000"), (264, "0001"), (276, "0100"),
                   (288, "0012"), (336, "1103"), (348, "0100"), (360, "0100"), (372, "0100"))
RESURRECTION_45 = ((204, "0001"), (216, "0010"), (228, "0100"), (240, "1000"), (252, "0001"), (264, "1000"), (276, "0010"),
                   (288, "2100"), (336, "3101"), (348, "0100"), (360, "0100"), (372, "0100"))
INTO_DARK_139 = ((192, "0100"), (228, "1000"), (240, "0011"), (252, "0010"), (264, "0010"), (276, "0010"), (288, "0100"),
                 (300, "0100"), (312, "0100"), (324, "0100"), (336, "0010"), (348, "0010"), (360, "0010"), (372, "0010"))


def test_notes_after_a_bracket_alternate_in_the_measures_a_player_confirmed():
    assert feet_of(chart_of(RESURRECTION_41), TIMING_145) == "G D G D G D G D G D G D".split()
    assert feet_of(chart_of(RESURRECTION_45), TIMING_145) == "D G D G D G D G D G D G".split()
    assert feet_of(chart_of(INTO_DARK_139), simfile.Timing(offset=0.0, bpms=[(0.0, 174.0)])) == "D G D G D G D G D G D G D G".split()


# Measures 17 to 19 of Smash (Tech-Bit Adventures 3, Challenge), as read by a player. The slow Up Up
# stays on the right foot, so the Downs start on the left foot, alternate, and land on [GB] in BR+FS.
SMASH_18 = ((192, "0001"), (240, "0100"), (264, "0010"), (336, "0010"), (384, "0100"), (392, "M000"), (400, "0100"),
            (416, "0100"), (432, "0100"), (448, "0100"), (464, "0100"), (480, "1100"), (496, "0100"), (512, "0100"),
            (528, "0100"), (544, "0100"), (560, "0100"), (576, "1000"))


def test_a_slow_repeat_stays_on_its_foot_when_the_walk_reaches_a_long_run():
    chart = chart_of(SMASH_18)
    counts, _, annotations = parity.analyze(chart, TIMING)
    assert feet_of(chart, TIMING) == "D G D D G D G D G D G D G D G D G".split()
    assert annotations[10] == ["BR", "FS"]
    assert counts["jacks"] == 0


def test_a_slow_repeat_settles_the_foot_before_a_long_run_without_any_mine_too():
    lines = [line for line in SMASH_18 if "M" not in line[1]]
    assert feet_of(chart_of(lines), TIMING)[:11] == "D G D D G D G D G D G".split()


def test_a_mine_on_a_repeat_of_a_long_run_asks_for_footswitches():
    # Alone, this run between two arrows of one side would be a jack.
    lines = ((192, "1000"), (204, "0100"), (210, "M000"), (216, "0100"), (228, "0100"), (240, "0100"), (252, "1000"))
    _, rows, _ = parity.analyze(chart_of(lines), TIMING_140)
    assert all(row.alternates for row in rows[1:5])
    assert not any(row.jack_chain for row in rows)


# Measures 69 and 70 of Resurrection (Challenge), as read by a player: each jump opens the same figure
# in mirror, a bracket, the other foot on Down, a crossover onto the side arrow and a sideswitch.
RESURRECTION_69 = ((192, "0004"), (288, "1013"), (300, "0100"), (312, "0001"), (324, "0001"), (360, "0010"), (384, "1000"),
                   (396, "0010"), (408, "1000"), (420, "1000"), (432, "0100"), (456, "1000"), (480, "0011"), (492, "0100"),
                   (504, "1000"), (516, "1000"), (528, "0001"))
RESURRECTION_69_FEET = "D G D G D G D G D G D G D G D G D".split()


def test_jump_with_a_note_right_after_it_is_a_bracket():
    chart = chart_of(RESURRECTION_69)
    _, _, annotations = parity.analyze(chart, TIMING_145)
    assert feet_of(chart, TIMING_145) == RESURRECTION_69_FEET
    assert annotations[1] == annotations[12] == ["BR"]
    assert annotations[3] == annotations[14] == ["XO"]
    assert annotations[4] == annotations[15] == ["SS"]


def test_jump_with_a_note_right_after_it_is_read_the_same_when_mirrored():
    assert feet_of(chart_of(mirrored_lines(RESURRECTION_69)), TIMING_145) == swapped(RESURRECTION_69_FEET)


def test_jump_with_a_note_right_after_it_stays_a_jump_when_its_foot_has_just_played():
    # A bracket would be a double step of the left foot, which just hit Up.
    chart = chart_from("L D U LD U R")
    _, rows, _ = parity.analyze(chart, TIMING_140)
    assert not rows[3].bracket_wanted
    assert feet_of(chart)[3] == "GD"


# The start of measure 115 of One Winged Angel (Challenge), as read by a player: a bracket on [HD] would
# only move the double step to the next Left, while a jump spares it, in a chart tagged JU+.
TIMING_123 = simfile.Timing(offset=0.0, bpms=[(0.0, 123.0)])
JUMP_IN_A_ROUGH_STREAM = ((192, "0001"), (204, "1000"), (216, "0011"), (228, "0100"), (240, "1000"), (252, "0010"))


def test_jump_with_a_note_right_after_it_stays_a_jump_when_a_bracket_would_not_spare_a_double_step():
    chart = chart_of(JUMP_IN_A_ROUGH_STREAM)
    counts, rows, _ = parity.analyze(chart, TIMING_123)
    assert not rows[2].bracket_wanted
    assert feet_of(chart, TIMING_123) == "D G GD D G D".split()
    assert counts["crossovers"] == 0


def test_a_bracket_needs_a_pair_after_it_to_land_on_the_wrong_foot():
    # With a second Left, the sideswitch corrects the crossover: this is measure 70 of Resurrection.
    lines = JUMP_IN_A_ROUGH_STREAM[:5] + ((252, "1000"), (264, "0001"))
    _, rows, _ = parity.analyze(chart_of(lines), TIMING_123)
    assert rows[2].bracket_wanted
    assert feet_of(chart_of(lines), TIMING_123) == "D G D G D G D".split()


def test_a_bracket_that_lands_on_the_right_foot_needs_no_pair():
    # Up alternates from the bracket and the left foot lands on Left.
    chart = chart_from("D G".replace("G", "L").replace("D", "R") + " UR D U L")
    _, rows, _ = parity.analyze(chart, TIMING_140)
    assert rows[2].bracket_wanted
    assert feet_of(chart)[2] == "D"


def test_jump_with_a_note_on_its_own_arrow_after_it_is_left_alone():
    # Unless its side arrow comes right after: that is a bracket and a footswitch (The Girl Who Glitched, below).
    _, rows, _ = parity.analyze(chart_from("R L UR U L"), TIMING_140)
    assert not rows[2].bracket_wanted


# Measures 42 and 43 of The Girl Who Glitched (Challenge 12, KS BRFS), 155 BPM, as read by a player: each jump is
# a bracket, its Down a footswitch of the other foot, and its side arrow the foot of the bracket again. The feet
# take turns all along, where jumps would make them land and leave at once. The author tagged it BRFS for that.
GLITCHED_42_43 = ((312, "1000"), (324, "0100"), (336, "1000"), (360, "0001"), (384, "1100"), (396, "0100"), (408, "1000"),
                  (432, "0101"), (444, "0100"), (456, "0001"), (480, "1100"), (492, "0100"), (504, "1000"), (528, "0101"),
                  (540, "0100"), (552, "0001"), (576, "1100"), (588, "0100"), (600, "1000"), (624, "0101"), (636, "0100"),
                  (648, "0001"), (672, "1000"), (684, "0100"), (696, "0010"))
GLITCHED_42_43_FEET = "G D G D G D G D G D G D G D G D G D G D G D G D G".split()


def test_jump_then_its_up_or_down_then_its_side_arrow_is_a_bracket_and_a_footswitch():
    chart = chart_of(GLITCHED_42_43)
    _, rows, annotations = parity.analyze(chart, TIMING_155)
    assert feet_of(chart, TIMING_155) == GLITCHED_42_43_FEET
    jumps = [i for i, row in enumerate(rows) if row.note_count == 2]
    assert len(jumps) == 6 and all(annotations[i] == ["BR"] and annotations[i + 1] == ["FS"] for i in jumps)


def test_jump_then_its_up_or_down_then_its_side_arrow_is_read_the_same_when_mirrored():
    assert feet_of(chart_of(mirrored_lines(GLITCHED_42_43)), TIMING_155) == swapped(GLITCHED_42_43_FEET)


def test_jump_then_its_up_or_down_stays_a_jump_when_its_foot_has_just_played():
    # The left foot hit Left right before [LD]: a bracket would be its double step.
    _, rows, _ = parity.analyze(chart_from("R L LD D L"), TIMING_155)
    assert not rows[2].bracket_wanted


# Measures 23 and 24 of The Girl Who Glitched, as read by a player: the right foot brackets Up+Right, the left foot
# takes Down, and the same jump comes back where the right foot still stands, so it brackets it again. The jump
# opposite it is then the left foot's bracket, and the Down after it a footswitch.
GLITCHED_23_24 = ((192, "0100"), (204, "00M0"), (216, "0200"), (228, "0001"), (240, "0300"), (252, "0100"), (264, "1000"),
                  (288, "0022"), (300, "0033"), (312, "0100"), (336, "0022"), (348, "0033"), (384, "1100"), (396, "00M0"),
                  (408, "0200"), (420, "1000"), (432, "0300"), (444, "0100"), (456, "0001"))


def test_a_jump_repeating_the_bracket_before_it_across_a_note_of_the_other_foot_is_the_same_bracket():
    chart = chart_of(GLITCHED_23_24)
    _, rows, annotations = parity.analyze(chart, TIMING_155)
    start = [row.row for row in rows].index(288)
    assert feet_of(chart, TIMING_155)[start:start + 5] == "D G D G D".split()
    assert annotations[start:start + 5] == [["BR"], [], ["BR"], ["BR"], ["FS"]]
    assert feet_of(chart_of(mirrored_lines(GLITCHED_23_24)), TIMING_155)[start:start + 5] == "G D G D G".split()


def test_jump_with_a_note_too_late_after_it_is_left_alone():
    _, rows, _ = parity.analyze(chart_from("R L UR . D"), TIMING_140)
    assert not rows[2].bracket_wanted


# Measure 61 of Ska Cha Cha (Challenge), in 8ths at 152 BPM, on a chart with no bracket tag, as read by a player.
TIMING_152 = simfile.Timing(offset=0.0, bpms=[(0.0, 152.0)])
SKA_CHA_CHA_61 = ((192, "0001"), (216, "0001"), (240, "0002"), (264, "0003"), (288, "0101"), (312, "1010"), (336, "2100"),
                  (372, "3000"), (384, "0002"))


def test_opposite_jumps_in_8ths_are_brackets_and_the_next_one_on_the_same_side_too():
    chart = chart_of(SKA_CHA_CHA_61)
    _, _, annotations = parity.analyze(chart, TIMING_152)
    assert feet_of(chart, TIMING_152) == "D D D D G G D".split()
    assert annotations[3] == annotations[4] == annotations[5] == ["BR"]


def test_opposite_jumps_read_the_same_when_mirrored():
    assert feet_of(chart_of(mirrored_lines(SKA_CHA_CHA_61)), TIMING_152) == swapped("D D D D G G D".split())


# Measures 29 and 30 of Bowser Road (Hard 13), as read by a player: the left foot played last, so [HD] is
# a bracket of the right foot, 0.44 s before the bracket of the left foot.
TIMING_135 = simfile.Timing(offset=0.0, bpms=[(0.0, 135.0)])
BOWSER_ROAD_30 = ((328, "0001"), (336, "0100"), (384, "0011"), (432, "1100"), (480, "0001"), (492, "0100"), (504, "0001"),
                  (516, "1000"))


def test_jump_far_before_its_opposite_bracket_is_one_too_when_the_other_foot_played_last():
    chart = chart_of(BOWSER_ROAD_30)
    _, _, annotations = parity.analyze(chart, TIMING_135)
    assert feet_of(chart, TIMING_135) == "D G D G D G D G".split()
    assert annotations[2] == annotations[3] == ["BR"]


def test_jump_far_before_its_opposite_bracket_stays_a_jump_when_its_foot_played_last():
    chart = chart_of(((168, "1000"), (192, "1100"), (240, "0011"), (264, "1000")))
    _, rows, _ = parity.analyze(chart, TIMING)
    assert not rows[1].bracket_wanted
    assert feet_of(chart, TIMING) == "G GD D G".split()


# Measure 26 of Seagull (Challenge), as read by a player: the Left after the bracket stays on the left
# foot, since the Right that comes next is for the right foot.
TIMING_156_5 = simfile.Timing(offset=0.0, bpms=[(0.0, 156.521)])
SEAGULL_26 = ((192, "0001"), (204, "0020"), (228, "1130"), (264, "4000"), (288, "3001"), (336, "0010"))


def test_a_left_after_a_bracket_stays_on_the_left_foot_before_a_right():
    assert feet_of(chart_of(SEAGULL_26), TIMING_156_5)[2:5] == ["G", "G", "D"]


def test_jump_far_from_a_bracket_on_the_same_side_is_left_alone():
    lines = ((192, "1010"), (216, "0101"), (240, "1010"), (288, "1100"))
    _, rows, _ = parity.analyze(chart_of(lines), TIMING_180)
    assert not rows[3].bracket_wanted


def test_a_line_of_four_mines_starts_over():
    # Measure 27 of Gourmet Race: without the line, the walk would cross the feet onto Left.
    lines = ((192, "0001"), (216, "0100"), (228, "MMMM"), (240, "1000"))
    assert feet_of(chart_of(lines), TIMING_140) == "D G G".split()
    _, rows, _ = parity.analyze(chart_of(lines), TIMING_140)
    assert rows[2].after_mines and rows[2].new_start


def test_a_line_of_fewer_mines_does_not_start_over():
    for mines in ("MMM0", "M00M", "0MM0"):
        lines = ((192, "0001"), (216, "0100"), (228, mines), (240, "1000"))
        _, rows, _ = parity.analyze(chart_of(lines), TIMING_140)
        assert not rows[2].new_start, mines
    lines = ((192, "0001"), (216, "0100"), (228, "M00M"), (240, "1000"))
    assert feet_of(chart_of(lines), TIMING_140) == "D G D".split()


def test_four_mines_spread_over_two_lines_do_not_start_over():
    lines = ((192, "0001"), (216, "0100"), (224, "MM00"), (232, "00MM"), (240, "1000"))
    assert feet_of(chart_of(lines), TIMING_140) == "D G D".split()


def test_a_jump_after_a_line_of_mines_starts_over_too():
    # The jump would be the opposite bracket of the one before it, but nothing goes through the mines.
    lines = ((192, "0101"), (204, "1010"), (216, "MMMM"), (228, "0101"), (264, "1000"))
    _, rows, _ = parity.analyze(chart_of(lines), TIMING_180)
    assert rows[2].new_start


def test_a_sequence_of_jacks_stops_at_a_line_of_mines():
    lines = ((192, "0001"), (204, "0001"), (216, "0001"), (222, "MMMM"), (228, "0100"), (240, "0100"), (252, "0100"), (264, "1000"))
    _, rows, _ = parity.analyze(chart_of(lines), TIMING_140)
    assert not any(row.jack_chain for row in rows[3:])


def test_a_long_run_does_not_take_its_start_through_a_line_of_mines():
    # Without the mines, Left on both sides would make this run a jack.
    lines = ((180, "1000"), (186, "MMMM"), (192, "0100"), (204, "0100"), (216, "0100"), (228, "0100"), (240, "1000"))
    _, rows, _ = parity.analyze(chart_of(lines), TIMING_140)
    assert not any(row.jack_chain for row in rows)
    assert all(row.alternates for row in rows[1:5])


def test_engine_mode_ignores_a_line_of_mines():
    lines = ((192, "0001"), (216, "0100"), (228, "MMMM"), (240, "1000"))
    _, rows, _ = parity.analyze(chart_of(lines), TIMING_140, engine=True)
    assert not any(row.new_start for row in rows)


# The start of measure 26 of Gourmet Race, with Right alone after the brackets. The engine would send
# the left foot onto it after [BD], though not after [HD].
TIMING_160 = simfile.Timing(offset=0.0, bpms=[(0.0, 160.0)])
NOTE_AFTER_BRACKETS = ((192, "0101"), (216, "1010"), (240, "0101"), (264, "1010"), (288, "0101"), (384, "0001"))


def test_a_note_on_an_arrow_of_the_bracket_before_it_stays_on_its_foot():
    chart = chart_of(NOTE_AFTER_BRACKETS)
    counts, rows, _ = parity.analyze(chart, TIMING_160)
    assert rows[5].stays_on_bracket
    assert feet_of(chart, TIMING_160)[4:] == ["D", "D"]
    assert counts["crossovers"] == 0
    assert feet_of(chart_of(mirrored_lines(NOTE_AFTER_BRACKETS)), TIMING_160)[4:] == ["G", "G"]


def test_a_note_on_up_after_a_bracket_does_not_stay_on_its_foot():
    # As at measure 9 of greater than one (EUROCUP 2026 - HIGH), too slow for the rule on notes after a bracket.
    chart = chart_of(((192, "1100"), (216, "0011"), (264, "0010"), (288, "0010"), (312, "1100")))
    _, rows, annotations = parity.analyze(chart, TIMING_180)
    assert parity._is_bracket(rows[1])
    assert not rows[2].stays_on_bracket
    assert annotations[3] == ["FS"]


def test_a_plain_jump_on_the_arrow_of_the_note_before_it_stays_a_jump():
    assert feet_of(chart_from("R DR")) == ["D", "GD"]


def test_a_jump_on_the_arrow_of_the_note_before_it_is_no_double_step_when_it_must_be_a_bracket():
    # Three notes on Right, then [BD] with the same foot: the feet must not switch to avoid it.
    assert feet_of(chart_of(SKA_CHA_CHA_61), TIMING_152)[:3] == ["D", "D", "D"]
    counts, _, _ = parity.analyze(chart_of(SKA_CHA_CHA_61), TIMING_152)
    assert counts["sideswitches"] == 0


# Player profiles. "L U D L" alternates into a crossover on its last note.
ALWAYS = parity.DoubleStepProfile(ds_bpm_min=float("inf"))
CROSSOVERS = "L U D L U D L U D L"


def timing_at(bpm: float) -> simfile.Timing:
    return simfile.Timing(offset=0.0, bpms=[(0.0, bpm)])


def profile_counts(arrows: str, profile, bpm: float = 150.0, rows_per_step: int = 12) -> dict:
    return parity.analyze(chart_from(arrows, rows_per_step), timing_at(bpm), profile=profile)[0]


@pytest.mark.parametrize("profile, bpm, beats, avoided", [
    # As the setting is explained: a DS BPM min of 100 avoids 16ths at 100 BPM or less, 8ths at 200 BPM or less
    # and 32nds at 50 BPM or less.
    (parity.DoubleStepProfile(100.0, None), 100.0, 0.25, True),
    (parity.DoubleStepProfile(100.0, None), 80.0, 0.25, True),
    (parity.DoubleStepProfile(100.0, None), 200.0, 0.5, True),
    (parity.DoubleStepProfile(100.0, None), 150.0, 0.5, True),
    (parity.DoubleStepProfile(100.0, None), 50.0, 0.125, True),
    (parity.DoubleStepProfile(100.0, None), 101.0, 0.25, False),
    (parity.DoubleStepProfile(100.0, None), 201.0, 0.5, False),
    (parity.DoubleStepProfile(100.0, None), 400.0, 0.25, False),
    # Above, the player plays the technique, however fast. No limit is no limit.
    (parity.DoubleStepProfile(None, None), 400.0, 0.25, False),
    (parity.DoubleStepProfile(None, None), 20.0, 0.25, False),
])
def test_the_speeds_of_a_profile_are_those_of_16ths(profile, bpm, beats, avoided):
    assert profile.avoids(beats * 60.0 / bpm) == avoided


@pytest.mark.parametrize("bpm", [120.0, 150.0, 170.0, 187.0, 200.0, 240.0])
def test_a_limit_counts_at_exactly_its_bpm_all_along_a_chart(bpm):
    # Gaps carry float noise that depends on their place in the chart.
    chart = chart_from(" ".join(["L D U R"] * 40))
    _, rows, _ = parity.analyze(chart, timing_at(bpm), profile=parity.DoubleStepProfile(bpm, None))
    assert all(row.avoids_tech for row in rows[1:])
    assert all(parity._jacks_burst(parity._gap(a, b), bpm) for a, b in zip(rows, rows[1:]))


def test_a_crossover_becomes_a_double_step_on_the_same_note():
    chart = chart_from("L U D L")
    assert parity.analyze(chart, TIMING)[2][3] == ["XO"]
    assert feet_of(chart, TIMING) == ["G", "D", "G", "D"]
    assert parity.analyze(chart, TIMING, profile=ALWAYS)[2][3] == ["DS"]
    assert feet_of(chart, TIMING, profile=ALWAYS) == ["G", "D", "G", "G"]


def test_after_a_double_step_the_feet_alternate_again():
    # No foot plays three notes in a row, and each double step lands on a side arrow.
    assert feet_of(chart_from("R D L U R"), TIMING, profile=ALWAYS) == ["D", "G", "G", "D", "D"]
    assert feet_of(chart_from("D U L D R U L D R"), TIMING, profile=ALWAYS) == ["G", "D", "G", "D", "D", "G", "G", "D", "D"]


def test_a_ds_bpm_min_only_replaces_what_goes_at_most_that_fast():
    limit = parity.DoubleStepProfile(100.0, None)
    assert profile_counts(CROSSOVERS, limit, bpm=100.0)["crossovers"] == 0
    assert profile_counts(CROSSOVERS, limit, bpm=200.0, rows_per_step=24)["crossovers"] == 0
    assert profile_counts(CROSSOVERS, limit, bpm=101.0)["crossovers"] > 0
    # However fast: there is no maximum any more.
    reference = counts_of(CROSSOVERS)
    assert reference["crossovers"] > 0
    assert profile_counts(CROSSOVERS, limit, bpm=150.0)["crossovers"] == reference["crossovers"]
    assert profile_counts(CROSSOVERS, limit, bpm=250.0)["crossovers"] > 0


def test_a_sideswitch_stays_on_its_foot():
    # The pair on Right goes to the foot of its side: a jack there, and the double step on the way in.
    arrows = "L D R R U L"
    assert counts_of(arrows)["sideswitches"] == 1
    counts = profile_counts(arrows, ALWAYS)
    assert counts["sideswitches"] == 0 and counts["crossovers"] == 0
    assert feet_of(chart_from(arrows), TIMING, profile=ALWAYS) == ["G", "D", "D", "D", "G", "G"]


def test_a_double_step_replacing_a_crossover_counts_however_slow():
    # Quarter notes at 100 BPM: 0.6 s apart, far above the engine's cutoff for a double step.
    chart = chart_from("L U D L", 48)
    assert parity.analyze(chart, timing_at(100.0))[2][3] == ["XO"]
    assert parity.analyze(chart, timing_at(100.0), profile=ALWAYS)[2][3] == ["DS"]


def test_the_free_foot_under_a_hold_is_no_double_step_however_slow():
    chart = chart_of(((192, "2000"), (240, "0001"), (288, "0010"), (336, "0001"), (384, "3000"), (432, "0010")))
    assert parity.analyze(chart, timing_at(100.0), profile=ALWAYS)[0]["doublesteps"] == 0


def test_a_new_start_is_not_avoided():
    chart = chart_from("L " + ". " * 40 + "R")
    _, rows, _ = parity.analyze(chart, TIMING, profile=ALWAYS)
    assert rows[1].new_start and not rows[1].avoids_tech


def test_no_ds_bpm_min_and_the_ja_bpm_max_of_tech_is_the_reference_reading():
    tech = parity.DoubleStepProfile(None, parity.JA_BPM_MAX)
    for arrows in (CROSSOVERS, FOOTSWITCH_STREAM, "L D R R U L", "L UR D L L R", SIDESWITCH_WALK + REST + SPIDER_24):
        chart = chart_from(arrows)
        assert feet_of(chart, TIMING, profile=tech) == feet_of(chart, TIMING)
        reference = parity.analyze(chart, TIMING)
        assert parity.analyze(chart, TIMING, profile=tech)[0] == reference[0]


@pytest.mark.parametrize("arrows", [CROSSOVERS, "R D L U R", "L D R R U L", "L UR D L L R", "D U L D R U L D R"])
def test_a_chart_and_its_mirror_read_the_same(arrows):
    # Up and Down stay put: both feet reach them alike.
    assert feet_of(chart_from(mirrored(arrows)), TIMING, profile=ALWAYS) == swapped(feet_of(chart_from(arrows), TIMING, profile=ALWAYS))


def test_a_hold_head_takes_the_foot_that_frees_the_other_one():
    # Alternating puts the left foot on the hold, which forces the right one across to Left.
    chart = chart_of(((192, "0001"), (216, "0200"), (240, "1000"), (264, "0300")))
    assert feet_of(chart, TIMING) == ["D", "G", "D"]
    assert parity.analyze(chart, TIMING)[0]["crossovers"] == 1
    assert feet_of(chart, TIMING, profile=ALWAYS) == ["D", "D", "G"]
    assert parity.analyze(chart, TIMING, profile=ALWAYS)[0]["crossovers"] == 0


def test_a_hold_never_changes_foot_to_avoid_a_crossover():
    # A bracket of the right foot on the jump leaves the left one free: no need to touch the hold.
    chart = chart_of(((192, "0201"), (216, "1000"), (240, "0300")))
    counts, rows, _ = parity.analyze(chart, TIMING, profile=ALWAYS)
    assert counts["crossovers"] == 0
    assert feet_of(chart, TIMING, profile=ALWAYS) == ["D", "G"]
    assert rows[1].columns[1] == rows[0].columns[1]


# Measures 32 to 37 of SPIDER (control freak), Expert 12, as {row: line} (192 rows per measure, mines included).
SPIDER_MEASURES_32_TO_37 = {
    # 32
    6144: "0102", 6180: "1013", 6186: "0M00", 6192: "1000", 6204: "0M00", 6216: "1010",
    6240: "0102", 6276: "1013", 6282: "0M00", 6288: "1000", 6300: "0M00", 6312: "1010",
    # 33
    6336: "0102", 6372: "1013", 6378: "0M00", 6384: "1000", 6396: "0M00", 6408: "1010",
    6432: "0001", 6444: "1000", 6456: "0100", 6468: "0100", 6480: "0001", 6492: "1000", 6516: "0001",
    # 34
    6528: "2100", 6564: "3011", 6570: "0M00", 6576: "0001", 6588: "0M00", 6600: "0011",
    6624: "2100", 6660: "3011", 6666: "0M00", 6672: "0001", 6684: "0M00", 6696: "0011",
    # 35
    6720: "2100", 6756: "3011", 6762: "0M00", 6768: "0001", 6780: "0M00", 6792: "0011",
    6816: "1000", 6828: "0001", 6840: "0100", 6852: "0100", 6864: "1000", 6876: "0010", 6900: "1000",
    # 36
    6912: "0012", 6948: "1103", 6954: "00M0", 6960: "1000", 6972: "00M0", 6984: "1100",
    7008: "0012", 7044: "1103", 7050: "00M0", 7056: "1000", 7068: "00M0", 7080: "1100",
    # 37
    7104: "0012", 7140: "1103", 7146: "00M0", 7152: "1000", 7164: "00M0", 7176: "1100",
    7200: "0001", 7212: "1000", 7224: "0010", 7236: "0010", 7248: "0001", 7260: "1000", 7272: "0010", 7284: "0010",
}


def test_a_row_that_is_both_sideswitch_and_crossover_is_labelled_ss_only():
    # Measure 37 of SPIDER (control freak), Expert 12: the first sideswitch of the figure also uncrosses the feet.
    chart = simfile.Chart(rows=dict(SPIDER_MEASURES_32_TO_37))
    counts, rows, annotations = parity.analyze(chart, simfile.Timing(offset=-0.001, bpms=[(0.0, 130.0)]))
    assert not any("SS" in tech and "XO" in tech for tech in annotations)
    assert counts["crossovers"] == counts["full_crossovers"] + counts["half_crossovers"]
    assert counts["crossovers"] == sum("XO" in tech for tech in annotations)
    assert annotations[[row.row for row in rows].index(7152)] == ["SS"]


def test_the_bracket_after_a_sideswitch_under_it_is_the_same_bracket_again():
    # Measures 37 and 38 of SPIDER (control freak), Expert 12 (rows from 6912 on): [LD], Left taken by the right foot,
    # then [LD] again, a bracket of the left foot taking Left back. In measure 37 the opposite [UR] that follows
    # already called for it; in measure 38 a single Right follows, and the second [LD] was read as a jump.
    chart = simfile.Chart(rows=dict(SPIDER_MEASURES_32_TO_37))
    _, rows, annotations = parity.analyze(chart, simfile.Timing(offset=-0.001, bpms=[(0.0, 130.0)]))
    for row_number in (6984, 7080, 7176):
        index = [row.row for row in rows].index(row_number)
        assert annotations[index] == ["BR", "SS"], row_number
        assert {rows[index].columns[0], rows[index].columns[1]} <= {parity.LEFT_HEEL, parity.LEFT_TOE}


# Bursts of three in a chart written for sideswitches, as read by a player: they stay jacks when slow,
# when they leave to the opposite side arrow at their own pace, and when a jacked pair set the stream's logic.
TIMING_120 = simfile.Timing(offset=0.0, bpms=[(0.0, 120.0)])
TIMING_121 = simfile.Timing(offset=0.0, bpms=[(0.0, 121.0)])


def test_burst_of_three_is_a_jack_at_120_bpm_or_slower_in_tech():
    # Heat Death (Eventual Ascension 4) and Vintage Circuit (ECFA 2021), 12ths at 150 BPM: 112.5 in 16ths.
    chart = chart_from(SIDESWITCH_WALK + REST + SPIDER_24)
    assert feet_of(chart, TIMING_120)[WALKED:] == "D D D D D D D G D".split()
    assert feet_of(chart, TIMING_121)[WALKED:] == "D D D D G D D G D".split()


def test_burst_of_three_leaving_to_the_opposite_side_at_its_pace_is_a_jack():
    # Decadent Affliction m81 and Truth In Uncertainty m64: a sideswitch is left by Up or Down, by uncrossing.
    for exit in ("L . D", "LD . U"):
        chart = chart_from(SIDESWITCH_WALK + REST + "R . R . R . R R R " + exit)
        assert feet_of(chart, TIMING_130)[WALKED + 3:WALKED + 6] == "D D D".split(), exit
    # SPIDER m60: the Left comes an 8th later, which leaves the time to leave the sideswitch.
    chart = chart_from(SIDESWITCH_WALK + REST + "R . R . R . R R R . L . D")
    assert feet_of(chart, TIMING_130)[WALKED + 3:WALKED + 6] == "D G D".split()


def test_burst_of_three_after_a_jacked_pair_in_the_stream_is_a_jack():
    # Everlasting Eternity m37: the pair on Right just before puts the sequence in a logic of jacks.
    chart = chart_from(SIDESWITCH_WALK + REST + "D R R U D L U D R R R U")
    assert parity.analyze(chart, TIMING_130)[2][WALKED + 2] == ["JA"]
    assert feet_of(chart, TIMING_130)[WALKED + 8:WALKED + 11] == "D D D".split()
    # A silence of JACK_SILENCE ends the stream, and its logic with it.
    chart = chart_from(SIDESWITCH_WALK + REST + "D R R U D L U . . . . D R R R U")
    assert feet_of(chart, TIMING_130)[WALKED + 8:WALKED + 11] == "D G D".split()


def test_burst_reached_with_the_wrong_foot_after_a_jump_goes_to_the_foot_of_its_side():
    # After a jump both feet are free: the walk doesn't bring the left foot to Right, so no sideswitches.
    jump = parity.Row(0.0, 0.0, 0, note_mask=0b0110, note_count=2, parity_notes=2)
    jump.where[parity.LEFT_HEEL], jump.where[parity.RIGHT_HEEL] = 1, 2
    burst = [parity.Row(0.4 + 0.133 * n, 0.0, 0, note_mask=0b1000, note_count=1, parity_notes=1) for n in range(3)]
    for row in burst:
        row.where[parity.LEFT_HEEL] = 3
    parity._mark_jack_chains([jump] + burst)
    assert burst[0].own_side_wanted and not any(row.side_switch for row in burst)
    # After a single note of the other foot, it is the walk's: sideswitches.
    note = parity.Row(0.0, 0.0, 0, note_mask=0b0100, note_count=1, parity_notes=1)
    note.where[parity.RIGHT_HEEL] = 2
    for row in burst:
        row.own_side_wanted = row.jack_chain = False
    assert parity._mark_jack_chains([note] + burst)
    assert not burst[0].own_side_wanted and burst[1].side_switch and burst[2].side_switch


# Measures 60 to 62 of SPIDER (control freak), Expert 12, as {row: line}.
SPIDER_60_TO_62 = ((192, "0001"), (204, "0100"), (216, "0001"), (228, "0100"), (240, "0001"), (252, "0100"), (264, "0001"),
                   (276, "0001"), (288, "0001"), (312, "1000"), (336, "0001"), (384, "1020"), (402, "000M"), (420, "1000"),
                   (438, "0030"), (456, "1010"), (480, "0021"), (498, "M000"), (516, "0001"), (534, "0030"), (552, "0011"),
                   (576, "1020"), (594, "000M"), (612, "1000"), (630, "0030"), (648, "1010"), (660, "0001"), (672, "1000"))


def walk_then(lines, walk: str = SIDESWITCH_WALK, shift: int = 384) -> simfile.Chart:
    """The walk in 16ths from row 192, then ``lines`` from a measure after it: a chart written for sideswitches."""
    chart = chart_from(walk)
    for row, line in lines:
        chart.rows[row + shift] = line
    return chart


def test_jumps_on_a_held_arrow_around_a_tap_under_the_hold_are_brackets_in_a_sideswitch_chart():
    # As read by a player, m61: [LU] is a bracket opposite the Right before it, the Left under the hold of Up a
    # sideswitch, [LU] a bracket and a sideswitch, [UR] a bracket and a footswitch, and the same in the mirror.
    chart = walk_then(SPIDER_60_TO_62)
    _, rows, annotations = parity.analyze(chart, TIMING_130)
    start = [row.row for row in rows].index(384 + 384)
    assert [" ".join(tech) for tech in annotations[start:start + 9]] == [
        "BR", "SS", "BR SS", "BR FS", "SS", "BR SS", "BR FS", "SS", "BR SS"]
    assert feet_of(chart, TIMING_130)[start:start + 9] == "G D G D G D G D G".split()
    # Elsewhere it's a jump, and the foot of its side taps Left under the hold of the other one.
    _, rows, annotations = parity.analyze(chart_of(SPIDER_60_TO_62), TIMING_130)
    start = [row.row for row in rows].index(384)
    assert annotations[start] == [] and feet_of(chart_of(SPIDER_60_TO_62), TIMING_130)[start:start + 2] == ["GD", "G"]


# Measures 27 and 28 of SPIDER (control freak): holds on Down end on the row of the next note of their foot.
SPIDER_27_28 = ((192, "0101"), (204, "1000"), (228, "1000"), (240, "0011"), (264, "0100"), (288, "0001"), (300, "1100"),
                (312, "0101"), (336, "0020"), (372, "0031"), (384, "0200"), (396, "0001"), (408, "1300"), (420, "0200"),
                (432, "1000"), (444, "0301"), (456, "0200"), (468, "0001"), (480, "1300"), (492, "0001"), (504, "0010"),
                (528, "0100"), (540, "1000"), (564, "0001"))


def test_a_foot_leaves_its_hold_for_a_note_on_the_row_where_it_ends():
    # As read by a player: plain alternation, no double step. The game lets go of a hold for a moment.
    chart = chart_of(SPIDER_27_28)
    counts, rows, _ = parity.analyze(chart, TIMING_130)
    start = [row.row for row in rows].index(384)
    assert feet_of(chart, TIMING_130)[start:] == "G D G D G D G D G D G D G D".split()
    assert counts["doublesteps"] == 0 and parity.analyze(chart, TIMING_130, engine=True)[0]["doublesteps"] == 2
    chart = chart_of(((192, "0200"), (204, "0001"), (216, "1300")))
    assert feet_of(chart, TIMING) == ["G", "D", "G"] and feet_of(chart, TIMING, engine=True) == ["G", "D", "D"]


def test_a_foot_does_not_leave_its_hold_to_cross_over():
    chart = chart_of(((192, "2000"), (216, "0010"), (240, "3001")))
    assert feet_of(chart, TIMING) == ["G", "D", "D"]


# Measures 28 to 31 of Temporal Veil (ITL Online 2026 Unlocks, Expert 13, B+XF), 180 BPM, as read by a player. Measure
# 28: Left held by the left foot with Right, then Down as the hold ends, Up, Left, and brackets taking turns. Down goes
# to the right foot, Up to the left one, Left to the right one, XO, then [L U] to the left foot, BR+SS. Measure 30 turns
# it around: Right held with Left, then Up as the hold ends. The hold calls the left foot onto Up: Down to the right
# foot, Right to the left one, XO, then [D R] to the right foot, BR+SS. With nothing played under its hold, the right
# foot doesn't leave it to take Up: it would play Right then [D R] at once, a jack, taking Down from the left foot too.
TEMPORAL_VEIL_28_TO_31 = ((0, "2001"), (48, "3100"), (60, "0010"), (72, "1000"), (84, "000M"), (96, "1010"),
                          (120, "0101"), (144, "1010"), (168, "0001"), (192, "1000"), (204, "0001"), (216, "0100"),
                          (228, "0010"), (240, "0100"), (252, "0001"), (264, "1000"), (288, "0010"), (300, "0010"),
                          (312, "0001"), (336, "0100"), (348, "0100"), (360, "1000"), (384, "1002"), (432, "0013"),
                          (444, "0100"), (456, "0001"), (468, "M000"), (480, "0101"), (504, "1010"), (528, "0101"),
                          (552, "1000"), (576, "0010"))


@pytest.mark.parametrize("mirror", [False, True])
def test_a_foot_keeps_its_hold_to_its_end_when_nothing_was_played_under_it(mirror):
    lines = ((row + 192, line) for row, line in TEMPORAL_VEIL_28_TO_31)
    chart = chart_of(mirrored_lines(lines) if mirror else lines)
    _, rows, annotations = parity.analyze(chart, TIMING_180)
    feet = feet_of(chart, TIMING_180)
    turned = swapped if mirror else (lambda f: f)
    assert feet[:7] == turned("GD D G D G D G".split())
    assert annotations[3:5] == [["XO"], ["BR", "SS"]]
    start = [row.row for row in rows].index(384 + 192)
    assert feet[start:start + 7] == turned("GD G D G D G D".split())
    assert annotations[start + 3:start + 5] == [["XO"], ["BR", "SS"]]


# Girls Like To Swing (ITL Online 2024, Challenge 11, no tag), 125 BPM, as read by a player. A tap then a bracket of the
# same foot on that arrow is a repeat inside a bracket, which nobody plays when a jump will do: in a chart that isn't
# written for brackets, the jump after the tap is a plain jump, and so is the opposite jump right after it.
TIMING_125 = simfile.Timing(offset=0.0, bpms=[(0.0, 125.0)])
GIRLS_4_TO_6 = ((384, "0001"), (396, "1000"), (420, "0001"), (432, "0010"), (456, "0100"), (480, "1000"), (504, "1000"),
                (516, "0010"), (552, "0100"), (576, "0001"), (600, "0101"), (624, "1010"), (672, "0001"), (696, "0001"),
                (708, "0010"), (744, "0100"))
GIRLS_29_TO_30 = ((192, "0001"), (216, "1000"), (232, "0100"), (240, "0010"), (256, "0001"), (264, "0010"), (276, "0100"),
                  (288, "1000"), (312, "1010"), (360, "0001"), (384, "0011"), (408, "1000"), (420, "0001"), (432, "0100"),
                  (456, "0010"), (504, "1010"), (552, "0001"))
GIRLS_33_TO_34 = ((192, "0100"), (216, "0010"), (228, "1000"), (240, "0010"), (264, "0100"), (288, "0001"), (300, "0001"),
                  (324, "1000"), (336, "0010"), (360, "0100"), (384, "0001"), (408, "0001"), (420, "0010"), (456, "0100"),
                  (480, "1000"), (504, "1100"), (528, "0011"))


@pytest.mark.parametrize("mirror", [False, True])
def test_a_tap_then_a_jump_on_its_arrow_is_a_jump_and_so_is_the_opposite_one(mirror):
    turned = swapped if mirror else (lambda f: f)
    for lines, first, feet in (
            # Measures 5 and 6: Left twice, a jack hardly one at this speed, then Right, [D R] and [L U] in jumps,
            # rather than a sideswitch and two crossovers before a BR+SS.
            (GIRLS_4_TO_6, 480, "G G D G D GD GD"),
            # Measure 30: Right then [U R], a jump.
            (GIRLS_29_TO_30, 360, "D GD"),
            # Measure 34: Right again with the right foot, then [L D] and [U R] in jumps, as in measure 6.
            (GIRLS_33_TO_34, 384, "D D G D G GD GD")):
        chart = chart_of(mirrored_lines(lines) if mirror else lines)
        _, rows, annotations = parity.analyze(chart, TIMING_125)
        start = [row.row for row in rows].index(first)
        expected = turned(feet.split())
        assert feet_of(chart, TIMING_125)[start:start + len(expected)] == expected
        assert not any(tech for tech in annotations[start:start + len(expected)])


# Measures 13 and 14 of JOKER (DDR 2013, Challenge 14), 160 BPM, as read by a player. [D R] [L U] in 8ths after a Left
# are brackets. But [L R] [U R] [L R], and [L R] [L U] [U R] [L R], are plain jumps: the foot on the side arrow stays,
# the other one goes to Up and back. The engine bracketed them to save a move, which also made the chart one written
# for brackets, and its rules then read measure 34 below in crossovers.
JOKER_13_TO_14 = ((192, "0010"), (216, "0010"), (228, "0100"), (240, "0001"), (264, "0001"), (276, "1000"), (288, "0101"),
                  (312, "1010"), (360, "0101"), (408, "1001"), (456, "0011"), (480, "1001"), (504, "1010"), (528, "0011"),
                  (552, "1001"))
# Measures 33 to 35 of JOKER: Down twice with the right foot, Left with the left one, then [L D] and [U R] in jumps,
# rather than a footswitch, a crossover and a BR+SS.
JOKER_33_TO_35 = ((192, "0010"), (216, "1000"), (240, "0001"), (264, "0100"), (276, "0001"), (300, "0001"), (312, "0100"),
                  (336, "0101"), (360, "1010"), (384, "0001"), (408, "0010"), (432, "0100"), (456, "1000"), (468, "0100"),
                  (492, "0100"), (504, "1000"), (528, "1100"), (552, "0011"), (576, "1000"), (612, "0001"), (648, "1000"),
                  (696, "1100"), (720, "0010"), (744, "0001"))


@pytest.mark.parametrize("mirror", [False, True])
def test_adjacent_jumps_between_two_jumps_on_left_and_right_are_plain_jumps(mirror):
    turned = swapped if mirror else (lambda f: f)
    chart = chart_of(mirrored_lines(JOKER_13_TO_14) if mirror else JOKER_13_TO_14)
    _, rows, annotations = parity.analyze(chart, TIMING_160)
    start = [row.row for row in rows].index(288)
    assert feet_of(chart, TIMING_160)[start:] == turned("D G D GD GD GD GD GD GD".split())
    assert annotations[start:start + 3] == [["BR"], ["BR"], ["BR"]]
    # Up changes feet from [L U] to [U R], between two jumps: no footswitch for a player.
    assert not any(tech for tech in annotations[start + 3:])
    chart = chart_of(mirrored_lines(JOKER_33_TO_35) if mirror else JOKER_33_TO_35)
    _, rows, annotations = parity.analyze(chart, TIMING_160)
    start = [row.row for row in rows].index(468)
    assert feet_of(chart, TIMING_160)[start:start + 5] == turned("D D G GD GD".split())
    assert not any(tech for tech in annotations[start:start + 5])


# Measures 16 to 18 of Girls Like To Swing: [U R] with Up held, then Left with the right foot, and [L U] with Up held,
# then Right with the left foot. Each crosses the feet right after a jump, where the game counts no crossover.
GIRLS_16_TO_18 = ((192, "0001"), (208, "0010"), (232, "0100"), (256, "1000"), (276, "0001"), (288, "0010"), (300, "0001"),
                  (312, "1000"), (324, "0010"), (336, "0100"), (348, "0001"), (360, "1000"), (372, "0100"), (384, "0010"),
                  (408, "0001"), (432, "0021"), (472, "1000"), (496, "0030"), (504, "0010"), (516, "0100"), (528, "1000"),
                  (552, "0001"), (564, "0100"), (576, "0010"), (624, "1020"), (664, "0001"), (688, "0030"), (696, "0010"),
                  (708, "0100"), (720, "0010"), (732, "1000"), (744, "0001"), (756, "1000"))


def test_a_step_that_crosses_the_feet_right_after_a_jump_is_a_crossover():
    chart = chart_of(GIRLS_16_TO_18)
    _, rows, annotations = parity.analyze(chart, TIMING_125)
    feet = feet_of(chart, TIMING_125)
    for row in (472, 664):
        index = [r.row for r in rows].index(row)
        assert annotations[index] == ["XO"]
    assert [feet[[r.row for r in rows].index(row)] for row in (472, 664)] == ["D", "G"]
    _, _, engine_annotations = parity.analyze_as_the_game(chart, TIMING_125)
    assert not any("XO" in tech for tech in engine_annotations)


# Measures 39 and 40 of Girls Like To Swing: Up held by the right foot, then Left, Down and Left again with the left
# foot, two double steps in 8ths, cheap at 125 BPM, and [L R] in a plain jump. A mine on Down before the jump doesn't
# ask the left foot to leave Left: the right foot taking Left while the left one took the end of the hold crossed the
# feet, and the jump uncrossed them in a sideswitch.
GIRLS_39_TO_40 = ((192, "0100"), (216, "00M1"), (232, "1000"), (256, "0100"), (264, "001M"), (280, "0100"), (288, "1000"),
                  (312, "10M0"), (336, "0001"), (352, "1000"), (360, "00M0"), (376, "0001"), (384, "0010"), (408, "0M01"),
                  (424, "1000"), (448, "0001"), (456, "M100"), (480, "0020"), (496, "1000"), (504, "000M"), (520, "0100"),
                  (544, "1030"), (552, "0M00"), (568, "1001"))


def test_a_jump_jacking_its_side_arrow_with_a_mine_elsewhere_keeps_its_feet():
    chart = chart_of(GIRLS_39_TO_40)
    _, rows, annotations = parity.analyze(chart, TIMING_125)
    start = [row.row for row in rows].index(496)
    assert feet_of(chart, TIMING_125)[start:start + 4] == "G G G GD".split()
    assert rows[start + 2].columns[2] in (parity.RIGHT_HEEL, parity.RIGHT_TOE)
    assert annotations[start:start + 4] == [[], ["DS"], ["DS"], []]


# Measure 13 of Gokusai Tensou (ITL Online 2025 Unlocks, Expert 13), 156 BPM.
GOKUSAI_13 = ((192, "0010"), (204, "0100"), (228, "0001"), (240, "0100"), (252, "0010"), (276, "1010"), (300, "1000"),
              (312, "0001"), (324, "0010"), (336, "0100"), (348, "1000"), (360, "0001"), (372, "0100"))
TIMING_156_01 = simfile.Timing(offset=0.0, bpms=[(0.0, 156.01)])


def test_right_foot_jump_left_foot_is_a_jump_not_a_bracket_and_a_footswitch():
    # As read by a player: the bracket would only make the left foot play Left again right after it.
    chart = chart_of(GOKUSAI_13)
    _, _, annotations = parity.analyze(chart, TIMING_156_01)
    assert feet_of(chart, TIMING_156_01)[4:7] == ["D", "GD", "G"] and annotations[5] == []
    _, _, engine = parity.analyze(chart, TIMING_156_01, engine=True)
    assert engine[5] == ["BR", "FS"]


# Measures 72 to 74 of Heat Death (Eventual Ascension 4, Expert 11), 150 BPM: four holds on Down a quarter note apart.
HEAT_DEATH_72_TO_74 = ((192, "0200"), (224, "0301"), (240, "1000"), (256, "0001"), (272, "0010"), (288, "0101"), (320, "1000"),
                       (336, "0100"), (352, "0010"), (368, "0001"), (384, "0200"), (416, "0300"), (432, "0200"), (464, "0300"),
                       (480, "0200"), (512, "0300"), (528, "0200"), (560, "0300"), (576, "0210"), (608, "0300"), (624, "0001"),
                       (640, "0001"), (656, "0001"), (672, "0040"))
TIMING_150 = simfile.Timing(offset=0.0, bpms=[(0.0, 150.0)])


def test_up_or_down_does_not_change_feet_on_quarter_notes():
    # As read by a player: the same foot, the left one, on the four holds and on the jump after them.
    chart = chart_of(HEAT_DEATH_72_TO_74)
    rows = parity.analyze(chart, TIMING_150)[1]
    start = [row.row for row in rows].index(384)
    assert feet_of(chart, TIMING_150)[start:start + 5] == ["G", "G", "G", "G", "GD"]
    assert rows[start + 4].columns[1] in (parity.LEFT_HEEL, parity.LEFT_TOE)
    # The engine computes its seconds in floats: here the second hold comes 0.39999986 s after the first, under the
    # 0.4 s from which it stops charging a footswitch, and the third 0.40000010 s after the second, over it. So the
    # engine changes feet on the third hold.
    assert feet_of(chart, TIMING_150, engine=True)[start:start + 4] == ["G", "G", "D", "D"]
    # In a jump with a side arrow, that arrow settles the feet: no crossing to keep Down on its foot.
    chart = chart_from("U L D . . . DR R")
    assert feet_of(chart, TIMING_150) == ["D", "G", "D", "GD", "D"]


def test_a_change_of_foot_on_a_dotted_8th_is_labelled_but_not_by_the_engine():
    # SPIDER m61: the Left under the hold comes a dotted 8th after the jump, 0.346 s at 130 BPM.
    _, rows, annotations = parity.analyze(walk_then(SPIDER_60_TO_62), TIMING_130)
    start = [row.row for row in rows].index(384 + 384)
    assert parity.FOOTSWITCH_CUTOFF < parity._gap(rows[start], rows[start + 1]) < parity.SWITCH_LABEL_CUTOFF
    assert annotations[start + 1] == ["SS"]


@pytest.mark.parametrize("chart, timing", [
    (chart_of(KICK_SWITCHES), TIMING_155),
    (simfile.Chart(rows=dict(SPIDER_MEASURES_32_TO_37)), simfile.Timing(offset=-0.001, bpms=[(0.0, 130.0)])),
])
def test_the_engine_profile_is_the_game_reading_counted_as_the_game_counts(chart, timing):
    # The feet of engine=True, with no kick switch and the crossover that starts a sideswitch counted too.
    counts, rows, annotations = parity.analyze_as_the_game(chart, timing)
    engine, engine_rows, engine_annotations = parity.analyze(chart, timing, engine=True)
    assert [row.where for row in rows] == [row.where for row in engine_rows]
    assert counts["kickswitches"] == 0 and not any("KS" in tech for tech in annotations)
    both = sum("SS" in tech and "XO" in tech for tech in annotations)
    assert counts["crossovers"] == engine["crossovers"] + both == sum("XO" in tech for tech in annotations)
    assert {key: value for key, value in counts.items() if key not in ("kickswitches", "crossovers", "full_crossovers", "half_crossovers")} \
        == {key: value for key, value in engine.items() if key not in ("kickswitches", "crossovers", "full_crossovers", "half_crossovers")}
    assert [[t for t in tech if t != "KS"] for tech in engine_annotations] \
        == [[t for t in tech if not (t == "XO" and "SS" in tech)] for tech in annotations]


# Measures 57 to 62 of TECHNOPHOBIA (ITL Online 2026 Unlocks, Challenge 12, 152 BPM), from row 0, as read by a player.
# From measure 58, each measure holds Up or Down from beat 1, and under it come pairs of 16ths: Left and the other one
# of Up or Down, Right and that arrow, Left and that arrow. The free foot plays the first note of each pair, the foot
# on the hold lets go of it for the second, and the free foot steps back onto the hold a 16th later: three hold
# switches per hold, the mines on Left and Right telling the foot to leave its arrow for the hold. The feet alternate
# all along. The free foot playing every note under the hold made double steps in 16ths, and crossovers on Right.
TECHNOPHOBIA_57_TO_62 = ((0, "1000"), (12, "0010"), (24, "0100"), (36, "0010"), (48, "1000"), (60, "0100"), (72, "0010"),
                         (84, "0100"), (96, "1000"), (108, "0010"), (120, "0100"), (132, "0001"), (144, "0020"),
                         (162, "0030"), (168, "0001"), (180, "1000"), (192, "0020"), (216, "1000"), (228, "0100"),
                         (240, "M000"), (264, "0001"), (276, "0100"), (288, "000M"), (312, "1000"), (324, "0100"),
                         (336, "M000"), (360, "0031"), (372, "1000"), (384, "0200"), (408, "1000"), (420, "0010"),
                         (432, "M000"), (456, "0001"), (468, "0010"), (480, "000M"), (504, "1000"), (516, "0010"),
                         (528, "M000"), (552, "0301"), (564, "1000"), (576, "0020"), (600, "1000"), (612, "0100"),
                         (624, "M000"), (648, "0001"), (660, "0100"), (672, "000M"), (696, "1000"), (708, "0100"),
                         (720, "M000"), (744, "0031"), (756, "1000"), (768, "0200"), (792, "1000"), (804, "0010"),
                         (816, "M000"), (840, "0001"), (852, "0010"), (864, "000M"), (888, "1000"), (900, "0010"),
                         (912, "M000"), (936, "0302"), (954, "0003"), (960, "1000"), (984, "0001"), (1008, "0010"),
                         (1032, "0100"), (1056, "1000"), (1080, "0010"), (1104, "0100"))
# Measures 58 to 61, from their first note: the hold head, then the pairs and what ends the hold.
TECHNOPHOBIA_FEET = "D G D D G G D D G".split() * 3 + "D G D D G G D D".split()
# The step back of each hold switch: its row, the held arrow and the foot.
TECHNOPHOBIA_STEPS_BACK = [(240, 2, "G"), (288, 2, "D"), (336, 2, "G"), (432, 1, "G"), (480, 1, "D"), (528, 1, "G"),
                           (624, 2, "G"), (672, 2, "D"), (720, 2, "G"), (816, 1, "G"), (864, 1, "D"), (912, 1, "G")]


def steps_back(rows) -> list[tuple[int, int, str]]:
    """The hold switches of a reading: the row of each step back onto the hold, the held arrow and the foot."""
    found = []
    for row in rows:
        if "HS" in row.ghost_tech:
            held = next(c for c in range(4) if row.hold_mask & (1 << c))
            found.append((row.ghost_row, held, "G" if row.columns[held] in (parity.LEFT_HEEL, parity.LEFT_TOE) else "D"))
    return found


@pytest.mark.parametrize("profile", [None, parity.DoubleStepProfile()])
def test_pairs_under_a_hold_are_hold_switches(profile):
    chart = chart_of(TECHNOPHOBIA_57_TO_62)
    counts, rows, annotations = parity.analyze(chart, TIMING_152, profile=profile)
    start = [row.row for row in rows].index(192)
    end = [row.row for row in rows].index(960)
    assert feet_of(chart, TIMING_152, profile=profile)[start:end] == TECHNOPHOBIA_FEET
    assert steps_back(rows) == TECHNOPHOBIA_STEPS_BACK
    assert counts["holdswitches"] == 12
    # No double step, crossover or bracket tap left under the holds.
    assert not any(annotations[start:end])
    assert all(row.ghost_tech == ["HS"] for row in rows if row.ghost_tech)


def test_pairs_under_a_hold_are_hold_switches_when_mirrored():
    chart = chart_of(mirrored_lines(TECHNOPHOBIA_57_TO_62))
    _, rows, annotations = parity.analyze(chart, TIMING_152)
    start = [row.row for row in rows].index(192)
    end = [row.row for row in rows].index(960)
    assert feet_of(chart, TIMING_152)[start:end] == swapped(TECHNOPHOBIA_FEET)
    assert steps_back(rows) == [(row, col, "D" if foot == "G" else "G") for row, col, foot in TECHNOPHOBIA_STEPS_BACK]
    assert not any(annotations[start:end])


def test_the_engine_never_reads_a_hold_switch():
    counts, rows, _ = parity.analyze(chart_of(TECHNOPHOBIA_57_TO_62), TIMING_152, engine=True)
    assert counts["holdswitches"] == 0 and not any(row.ghost_tech for row in rows)
    counts, rows, _ = parity.analyze_as_the_game(chart_of(TECHNOPHOBIA_57_TO_62), TIMING_152)
    assert counts["holdswitches"] == 0 and not any(row.ghost_tech for row in rows)


# Measures 56 to 62 of Paradial Resonator (ITL Online 2026, Challenge 13, BXF+ HS, 156 BPM), from row 0, as read by a
# player. In measure 57, Up held from beat 1: Left, then Right with the right foot, which lets go of Up instead of a
# bracket tap, the left foot stepping back onto Up; Right again with the right foot, a plain step, then Left with the
# left foot, which lets go of Up, the right foot stepping back onto it; then Left, and Right with the right foot,
# which lets go of Up as it ends, and Up with the left foot. Measure 58 is the same from the left foot. In measure 61,
# Right held: Up, then Down with the right foot, which lets go of Right, the left foot stepping back onto it in a
# crossover (HS and XO); Down, then Up with the left foot, which lets go of Right as it ends, then Right.
PARADIAL_56_TO_62 = ((0, "0100"), (12, "1000"), (24, "0010"), (36, "1000"), (48, "0001"), (60, "0100"), (72, "0001"),
                     (84, "0010"), (96, "0001"), (108, "0100"), (120, "0010"), (132, "1000"), (144, "0001"),
                     (156, "0010"), (168, "0100"), (180, "1000"), (192, "0020"), (216, "1000"), (228, "0001"),
                     (264, "0001"), (276, "1000"), (312, "1000"), (324, "0001"), (330, "0030"), (336, "0010"),
                     (348, "0100"), (360, "1000"), (372, "0001"), (384, "0020"), (408, "0001"), (420, "1000"),
                     (456, "1000"), (468, "0001"), (474, "0030"), (480, "0010"), (504, "0101"), (540, "1010"),
                     (576, "0011"), (588, "1000"), (600, "0100"), (612, "0010"), (624, "0001"), (636, "1000"),
                     (648, "0001"), (660, "0010"), (672, "0001"), (684, "0100"), (696, "0010"), (708, "1000"),
                     (720, "0100"), (732, "1000"), (744, "0001"), (756, "0100"), (768, "0010"), (780, "1000"),
                     (792, "0100"), (804, "1000"), (816, "0001"), (828, "0010"), (840, "0001"), (852, "0100"),
                     (864, "0001"), (876, "0010"), (888, "0100"), (900, "1000"), (912, "0010"), (924, "0001"),
                     (936, "0010"), (948, "0100"), (960, "0002"), (984, "0010"), (996, "0100"), (1032, "0100"),
                     (1044, "0010"), (1050, "0003"), (1056, "0001"), (1068, "1000"), (1080, "0100"), (1092, "0010"),
                     (1104, "0001"), (1112, "1000"), (1120, "0010"), (1128, "0100"), (1136, "0001"), (1144, "1000"),
                     (1152, "0011"), (1176, "1100"), (1212, "0011"), (1248, "1010"), (1260, "0101"), (1284, "1010"),
                     (1296, "0002"))


def feet_between(chart, timing, first: int, last: int, profile=None) -> list[str]:
    _, rows, _ = parity.analyze(chart, timing, profile=profile)
    return [feet for row, feet in zip(rows, feet_of(chart, timing, profile=profile)) if first <= row.row <= last]


def test_the_foot_on_the_hold_lets_go_of_it_for_a_pair_rather_than_tap_beside_it():
    chart = chart_of(PARADIAL_56_TO_62)
    _, rows, annotations = parity.analyze(chart, TIMING_156)
    assert feet_between(chart, TIMING_156, 192, 480) == "D G D D G G D G D G D G D G G D G".split()
    assert [step for step in steps_back(rows) if step[0] < 960] == [(240, 2, "G"), (288, 2, "D"), (432, 2, "D")]
    # Nothing in its place: no bracket tap, sideswitch or double step, and the Up after the hold is no kick switch.
    assert not any(tech for row, tech in zip(rows, annotations) if 192 <= row.row <= 480)


def test_a_hold_switch_onto_a_side_arrow_is_a_crossover():
    chart = chart_of(PARADIAL_56_TO_62)
    _, rows, annotations = parity.analyze(chart, TIMING_156)
    assert feet_between(chart, TIMING_156, 960, 1056) == "D G D D G D".split()
    assert [row.ghost_tech for row in rows if row.row == 996] == [["HS", "XO"]]
    assert [step for step in steps_back(rows) if step[0] >= 960] == [(1008, 3, "G")]
    assert not any(tech for row, tech in zip(rows, annotations) if 960 <= row.row <= 1056)


def test_the_double_step_profile_taps_beside_a_side_hold_rather_than_cross_onto_it():
    # Measure 61 for a player who avoids crossovers: Down tapped twice beside Right by the right foot, then Up with
    # the left foot and Right with the right one. Not Down with the left foot, then Up and Right with the right one:
    # a double step that went unlabelled.
    chart = chart_of(PARADIAL_56_TO_62)
    profile = parity.DoubleStepProfile()
    _, rows, annotations = parity.analyze(chart, TIMING_156, profile=profile)
    assert feet_between(chart, TIMING_156, 960, 1056, profile=profile) == "D G D D G D".split()
    assert [tech for row, tech in zip(rows, annotations) if 960 <= row.row <= 1056] == [[], [], ["BT"], ["BT"], [], []]
    assert not any(row.ghost_tech for row in rows if 960 <= row.row <= 1056)


def test_hitting_again_the_arrow_a_foot_held_right_after_tapping_beside_it_is_a_double_step():
    # The right heel held Right while its toe tapped Up; the hold is over, and the heel hits Right again. In a stream
    # that's two notes in a row of the same foot. Slower, the heel simply stays on its arrow, as after a bracket.
    right, toe = parity.RIGHT_HEEL, parity.RIGHT_TOE
    tapped = parity.Row(1.0, 0.0, 0, note_mask=0b0100, hold_mask=0b1000, columns=(0, 0, toe, right))
    tapped.parity_notes = 1
    tapped.where[toe] = 2
    for gap, labels in ((0.096, ["DS"]), (0.234, [])):
        again = parity.Row(1.0 + gap, 0.0, 12, note_mask=0b1000, columns=(0, 0, 0, right))
        again.parity_notes = 1
        again.where[right] = 3
        start = parity.Row(0.5, 0.0, -12)  # the count starts at the second row
        assert parity.tech_counts([start, tapped, again], parity.SWITCH_LABEL_CUTOFF)[1][2] == labels


# Measures 54 to 56 of Levitation Minneapolis, from row 0. In measure 55, Up as Down and Right held end, Down, Right held,
# Down, Right as it ends, a mine on Down, then Right. The player who avoids crossovers plays it in turns from the right
# foot, which lets go of its holds for Up: right, left, right, left, right. The search had the left foot cross onto
# Right, then the right foot take that hold from it while hitting Down, a bracket tap that hid the switch onto Right.
LEVITATION_54_TO_56 = ((12, "0010"), (24, "0200"), (48, "1000"), (60, "0300"), (66, "M000"), (72, "0100"), (84, "0013"),
                       (96, "1000"), (108, "0011"), (132, "2200"), (168, "3300"), (174, "00M0"), (180, "1202"),
                       (204, "0313"), (216, "0100"), (228, "0002"), (240, "0100"), (252, "0003"), (258, "0M00"),
                       (264, "0001"), (276, "0010"), (288, "0001"), (300, "0200"), (312, "0010"), (324, "0300"),
                       (330, "00M0"), (336, "0100"), (348, "1000"), (360, "0100"), (372, "0020"), (384, "0001"),
                       (396, "0030"), (402, "000M"), (408, "0010"), (420, "1000"), (432, "0010"), (444, "0200"),
                       (456, "0001"), (468, "0300"), (474, "000M"), (480, "0100"), (492, "1000"), (504, "0100"),
                       (516, "0010"), (528, "0001"), (540, "1000"), (552, "0010"), (564, "1100"))


def test_the_double_step_profile_takes_turns_rather_than_cross_onto_a_hold():
    chart = chart_of(LEVITATION_54_TO_56)
    profile = parity.DoubleStepProfile()
    _, rows, annotations = parity.analyze(chart, TIMING_145, profile=profile)
    assert feet_between(chart, TIMING_145, 204, 288, profile=profile) == "D G D G D G D".split()
    assert not any(tech for row, tech in zip(rows, annotations) if 204 <= row.row <= 288)


def test_a_crossover_onto_a_hold_dodges_the_mine_after_it_with_a_kick_switch():
    # Measure 55 for the player who plays all the technique, as read by a player: the left foot crosses onto Right
    # held, the right foot plays Down, then leaves it before the mine on Down for Right, which the left foot held: XO,
    # then KS. Taking turns would leave the left foot on Down under that mine, and a jump to get off it.
    chart = chart_of(LEVITATION_54_TO_56)
    _, rows, annotations = parity.analyze(chart, TIMING_145)
    assert feet_between(chart, TIMING_145, 204, 288) == "G D G D D G D".split()
    assert [tech for row, tech in zip(rows, annotations) if 204 <= row.row <= 288] == [[], [], ["XO"], [], ["KS"], [], []]


@pytest.mark.parametrize("profile", [None, parity.DoubleStepProfile()])
def test_a_foot_never_takes_a_hold_from_the_other_one_while_hitting_a_note(profile):
    # Right held from row 228: on the Down of row 240, it stays with the foot that hit its head.
    chart = chart_of(LEVITATION_54_TO_56)
    _, rows, annotations = parity.analyze(chart, TIMING_145, profile=profile)
    head, down = (next(row for row in rows if row.row == r) for r in (228, 240))
    assert (head.columns[3] in (parity.LEFT_HEEL, parity.LEFT_TOE)) == (down.columns[3] in (parity.LEFT_HEEL, parity.LEFT_TOE))
    assert "BT" not in annotations[rows.index(down)]


# Measures 32 to 37 of Temporal Veil (ITL Online 2026 Unlocks, Expert 13, B+XF, 180 BPM), as numbered by the editor, from
# row 0 of measure 32, with the two rows before it that give the stream its foot and the row that ends the last hold at
# the start of measure 38. The reading as it stands, feet and labels (TECH profile).
TEMPORAL_VEIL_32_TO_37 = ((-48, "0011"), (-24, "1000"), (24, "0100"), (36, "0100"), (48, "0100"), (60, "0100"),
                          (72, "0100"), (96, "0110"), (120, "1000"), (144, "0002"), (192, "2203"), (216, "0300"),
                          (240, "0010"), (264, "0100"), (288, "0011"), (300, "0100"), (312, "0001"), (336, "0100"),
                          (360, "0010"), (384, "3100"), (420, "0001"), (432, "1000"), (444, "0100"), (456, "0100"),
                          (468, "0100"), (480, "1010"), (492, "0001"), (504, "1000"), (528, "0010"), (552, "0100"),
                          (576, "0022"), (600, "0030"), (624, "0100"), (648, "0010"), (672, "1100"), (684, "0010"),
                          (696, "1000"), (720, "0010"), (732, "0100"), (756, "0100"), (768, "0023"), (792, "0030"),
                          (816, "2000"), (840, "3000"), (864, "2002"), (912, "3003"), (936, "1000"), (960, "0202"),
                          (984, "0300"), (1008, "0010"), (1032, "0100"), (1056, "1010"), (1068, "0100"),
                          (1080, "1000"), (1104, "0100"), (1128, "0010"), (1152, "0103"))
TEMPORAL_VEIL_32_FEET = ("D G D G D GD G D G D G D G D G D G D G D G D G D G D G D G D G D G D G G D G GD G D G D G D G D "
                         "G").split()
# No BT on the rows where a hold ends under the tap of its foot's other part (384, 768): the hold is over, so the
# note is a step like any other, as a player confirmed at measure 30 of Hopes And Dreams, for holds and rolls.
TEMPORAL_VEIL_32_TECH = {36: ["FS"], 48: ["FS"], 60: ["FS"], 72: ["FS"], 192: ["BR"], 264: ["BT"], 288: ["BR"],
                         300: ["BT"], 336: ["BT"], 456: ["FS"], 468: ["FS"], 480: ["BR"], 576: ["BR"],
                         648: ["BT"], 672: ["BR"], 684: ["BT"], 720: ["BT"], 756: ["JA"], 960: ["BR"],
                         1032: ["BT"], 1056: ["BR"], 1068: ["BT"], 1104: ["BT"]}


def test_temporal_veil_32_to_37_is_read_as_the_player_does():
    chart = walk_then(TEMPORAL_VEIL_32_TO_37, BRACKET_WALK)
    _, rows, annotations = parity.analyze(chart, TIMING_180)
    start = [row.row for row in rows].index(384 + 24)
    end = [row.row for row in rows].index(384 + 1152)
    assert all(row.bracket_style for row in rows)
    assert feet_of(chart, TIMING_180)[start:end] == TEMPORAL_VEIL_32_FEET
    assert {row.row - 384: tech for row, tech in zip(rows[start:end], annotations[start:end]) if tech} == TEMPORAL_VEIL_32_TECH
    assert not any(row.ghost_tech for row in rows[start:end])


# Measures 35 to 37 of Temporal Veil (ITL Online 2026 Unlocks, Expert 13, B+XF, 180 BPM), from row 0, without the
# row that ends a hold at the start of 35. In 36, [U R] with Right held to the start of 37, then bracket taps of the
# right foot under it. As read by a player, beat 4 goes D G G D: the right toe taps Up, the left foot jacks Down, and
# the right toe, still on Up, starts the hold of Up as Right ends. The search had the right heel take Down from the left
# foot under its hold (BT and FS), then let go of Right for the Up a 16th later: a double step from Down to Up that the
# hold forgave, though that foot was the one holding. Measures 40 and 41 are the same figure mirrored, with Left held.
TEMPORAL_VEIL_35_TO_37 = ((36, "0001"), (48, "1000"), (60, "0100"), (72, "0100"), (84, "0100"), (96, "1010"),
                          (108, "0001"), (120, "1000"), (144, "0010"), (168, "0100"), (192, "0022"), (216, "0030"),
                          (240, "0100"), (264, "0010"), (288, "1100"), (300, "0010"), (312, "1000"), (336, "0010"),
                          (348, "0100"), (372, "0100"), (384, "0023"), (408, "0030"), (432, "2000"), (456, "3000"),
                          (480, "2002"), (528, "3003"), (552, "1000"))
TEMPORAL_VEIL_36_FEET = "D G D G D G D G G D G GD G".split()
# The toe starting the hold of Up as Right ends (192) is no BT: Right's hold is over there.
TEMPORAL_VEIL_36_TECH = {0: ["BR"], 72: ["BT"], 96: ["BR"], 108: ["BT"], 144: ["BT"], 180: ["JA"]}


@pytest.mark.parametrize("mirror", [False, True])
def test_the_foot_holding_a_side_arrow_does_not_double_step_off_its_hold(mirror):
    lines = mirrored_lines(TEMPORAL_VEIL_35_TO_37) if mirror else TEMPORAL_VEIL_35_TO_37
    chart = walk_then(lines, BRACKET_WALK)
    _, rows, annotations = parity.analyze(chart, TIMING_180)
    start = [row.row for row in rows].index(384 + 192)
    assert all(row.bracket_style for row in rows)
    turned = swapped if mirror else (lambda f: f)
    assert feet_of(chart, TIMING_180)[start:] == turned(TEMPORAL_VEIL_36_FEET)
    assert {row.row - 576: tech for row, tech in zip(rows[start:], annotations[start:]) if tech} == TEMPORAL_VEIL_36_TECH


# Measures 20 and 21 of APT. (jesusclub Remix) (Egg Scramble, Challenge 10, BR+ FS, 149 BPM), from row 0 of measure 20.
# At 21, Right with the right foot as the Left hold ends, a quarter note later [L U], then Down Up Down Left in 8ths. As
# read by a player, [L U] is a bracket of the left foot, opposite the Right just played: the right foot takes Down, the
# left one Up, and the walk lands the left foot on Left. The engine's slow bracket cost, read from the wait before the
# bracket rather than the 8ths after it, made it a jump, the right foot going from Right to Up and back down.
APT_20_21 = ((0, "0010"), (24, "1000"), (36, "0001"), (48, "2000"), (72, "0100"), (96, "3001"), (108, "2000"),
             (120, "0100"), (144, "3001"), (192, "1010"), (216, "0100"), (228, "0010"), (240, "0100"), (264, "1000"),
             (288, "0001"), (300, "0100"), (312, "0001"), (336, "1000"))
APT_20_FEET = "D G D G D D G D D G D G D G D G D G".split()


@pytest.mark.parametrize("mirror", [False, True])
def test_a_bracket_after_a_rest_takes_the_pace_of_the_notes_after_it(mirror):
    chart = walk_then(mirrored_lines(APT_20_21) if mirror else APT_20_21, BRACKET_WALK)
    timing = timing_at(149)
    _, rows, annotations = parity.analyze(chart, timing)
    start = [row.row for row in rows].index(384)
    assert all(row.bracket_style for row in rows)
    assert feet_of(chart, timing)[start:] == (swapped(APT_20_FEET) if mirror else APT_20_FEET)
    assert annotations[start + 9] == ["BR"]


# Measures 13 and 14 of Bunny House (EUROCUP 2026 - HIGH, Challenge 12, BR+ FS+, 132 BPM), from row 0 of measure 13. As
# read by a player, both [D R] are brackets of the right foot: at 13, Left, [D R] an 8th later, Up a 16th after it, Up
# again an 8th later and Left. The left foot takes the first Up, the right one the second in a footswitch, and the left
# one Left. The walk read the two Up as a jack, which put the right foot on Left, so the jump stayed a jump. At 14, the
# same figure after a quarter note: a bracket after a rest, which the slow bracket cost made a jump.
BUNNY_HOUSE_13_14 = ((0, "1100"), (12, "0010"), (36, "0010"), (48, "0001"), (72, "1000"), (96, "0101"), (108, "0010"),
                     (132, "0010"), (144, "1000"), (192, "0011"), (204, "0100"), (228, "0100"), (240, "1000"),
                     (264, "0001"), (288, "0200"), (312, "0001"), (324, "1000"), (360, "1300"), (372, "0001"))
BUNNY_HOUSE_13_FEET = "D G D G D G D G D G D G G D".split()  # from the first [D R], on beat 3 of 13


@pytest.mark.parametrize("mirror", [False, True])
def test_a_footswitch_on_the_way_lets_a_bracket_land_right(mirror):
    chart = walk_then(mirrored_lines(BUNNY_HOUSE_13_14) if mirror else BUNNY_HOUSE_13_14, BRACKET_WALK)
    timing = timing_at(132)
    _, rows, annotations = parity.analyze(chart, timing)
    start = [row.row for row in rows].index(384 + 96)
    assert all(row.bracket_style for row in rows)
    assert feet_of(chart, timing)[start:] == (swapped(BUNNY_HOUSE_13_FEET) if mirror else BUNNY_HOUSE_13_FEET)
    assert {row.row - 384: tech for row, tech in zip(rows[start:], annotations[start:]) if tech} == {
        96: ["BR"], 132: ["FS"], 192: ["BR"], 228: ["FS"]}


# Measures 57 to 61 of Paradial Resonator (ITL Online 2026, Challenge 13, BXF+ HS, 156 BPM), as numbered by the editor,
# from row 0 of measure 57. The reading as it stands, feet and labels (TECH profile); the hold switches (HS) that the
# foot on a hold makes to tap are kept apart, as ghost labels.
PARADIAL_57_TO_61 = ((0, "0020"), (24, "0001"), (36, "1000"), (72, "1000"), (84, "0001"), (90, "0030"), (96, "0010"),
                     (120, "0101"), (156, "1010"), (192, "0011"), (204, "1000"), (216, "0100"), (228, "0010"),
                     (240, "0001"), (252, "1000"), (264, "0001"), (276, "0010"), (288, "0001"), (300, "0100"),
                     (312, "0010"), (324, "1000"), (336, "0100"), (348, "1000"), (360, "0001"), (372, "0100"),
                     (384, "0010"), (396, "1000"), (408, "0100"), (420, "1000"), (432, "0001"), (444, "0010"),
                     (456, "0001"), (468, "0100"), (480, "0001"), (492, "0010"), (504, "0100"), (516, "1000"),
                     (528, "0010"), (540, "0001"), (552, "0010"), (564, "0100"), (576, "0002"), (600, "0010"),
                     (612, "0100"), (648, "0100"), (660, "0010"), (666, "0003"), (672, "0001"), (684, "1000"),
                     (696, "0100"), (708, "0010"), (720, "0001"), (728, "1000"), (736, "0010"), (744, "0100"),
                     (752, "0001"), (760, "1000"), (768, "0011"), (792, "1100"), (828, "0011"), (864, "1010"),
                     (876, "0101"), (900, "1010"), (912, "0002"))
PARADIAL_57_FEET = ("G D G G D G D G D G D G D G D G D G D G D G D G D G D G D G D G D G D G D G D G D G D D G D G D "
                    "G D G D G D G D G D G D G D").split()
PARADIAL_57_TECH = {120: ["BR"], 156: ["BR"], 192: ["BR", "FS"], 540: ["XO"], 768: ["BR"], 792: ["BR"], 828: ["BR"],
                    864: ["BR", "FS"], 876: ["BR"], 900: ["BR"]}
PARADIAL_57_GHOST = {36: ["HS"], 612: ["HS", "XO"]}


def test_paradial_resonator_57_to_61_is_read_as_the_player_does():
    chart = walk_then(PARADIAL_57_TO_61, BRACKET_WALK)
    _, rows, annotations = parity.analyze(chart, TIMING_156)
    start = [row.row for row in rows].index(384)
    assert all(row.bracket_style for row in rows)
    assert feet_of(chart, TIMING_156)[start:] == PARADIAL_57_FEET
    assert {row.row - 384: tech for row, tech in zip(rows[start:], annotations[start:]) if tech} == PARADIAL_57_TECH
    assert {row.row - 384: row.ghost_tech for row in rows[start:] if row.ghost_tech} == PARADIAL_57_GHOST


# Measures 48 and 49 of Axem Rangers ~ Smithy Battle (Tech-Bit Adventures, Medium 10, FS BR, 135 BPM), as read by a
# player, with Left held from 47 by the left heel. The left toe taps Up and starts its hold as Left ends, Down goes to the
# right foot, which holds it, then Right to the left foot: a crossover. The game looks for the foot two rows back by its
# heel, which held Left there while the toe hit Up, and missed it. The feet are set by hand: the labels are tested.
AXEM_48_TO_49 = ((0, "0001", "...Dh"), (48, "0010", "Gh.Gt."), (96, "0001", "Gh..Dh"), (120, "0001", "Gh..Dh"),
                 (144, "3020", "Gh.Gt."), (192, "0230", ".DhGh."), (240, "0001", ".Dh.Gh"))


def test_a_crossover_after_a_toe_tap_beside_a_hold_is_labelled():
    chart = chart_of([(0, "2000")] + [(row + 192, line) for row, line, _ in AXEM_48_TO_49] + [(192 + 288, "0003")])
    rows = parity.build_rows(chart, TIMING_135)
    parts = {"Gh": parity.LEFT_HEEL, "Gt": parity.LEFT_TOE, "Dh": parity.RIGHT_HEEL, "Dt": parity.RIGHT_TOE}
    for row, (_, _, feet) in zip(rows[1:], AXEM_48_TO_49):
        tokens, i = [], 0
        while i < len(feet):
            tokens.append(feet[i:i + 2] if feet[i] != "." else ".")
            i += 2 if feet[i] != "." else 1
        row.columns = tuple(parts.get(t, parity.NONE) for t in tokens)
        row.where = [parity.INVALID] * 5
        for c in range(4):
            if row.note_mask >> c & 1:
                row.where[row.columns[c]] = c
    rows[0].columns, rows[0].where = (parity.LEFT_HEEL, parity.NONE, parity.NONE, parity.NONE), [0, -1, -1, -1, -1]
    _, annotations = parity.tech_counts(rows, parity.SWITCH_LABEL_CUTOFF)
    assert annotations[-1] == ["XO"]
    _, as_the_game = parity.tech_counts(rows, parity.FOOTSWITCH_CUTOFF, engine=True)
    assert as_the_game[-1] == []



# Measures 70 to 75 of GOCHA GOCHA Ensemble (ITL Online 2026, Challenge 13, BR+ FS+ XO BU(32nds), 150 BPM), as
# numbered by the editor, from row 0 of measure 70, with measure 76 after them, as read by a player. A roll is tapped
# all along, so a foot never plays two notes in a row under it: at measure 70 beat 3, Right rolled by the right foot,
# Left with the left one, the right foot taps the roll again at 3.50, and Down with the left foot as the roll ends, no
# double step. Measures 71, 74 and 75 are the same, the last two on Left. At measure 73 beat 3, Right rolled, Down with
# the left foot, a tap of the roll, Down with the left foot again rather than a bracket tap of the right one, then the
# right foot on the roll of Down (FS), Up, a tap of Down, Up, the right foot on the roll of Up (FS), Left, a tap of Up,
# Left: the feet alternate in 16ths all along.
GOCHA_70_TO_76 = ((49, "0M00"), (54, "MM00"), (60, "0M00"), (66, "0M00"), (72, "0M00"), (78, "0M00"), (84, "0M00"),
                  (90, "0M00"), (96, "0004"), (108, "1000"), (132, "0103"), (144, "0010"), (156, "1000"),
                  (168, "0100"), (180, "0100"), (192, "0004"), (204, "1000"), (228, "0103"), (240, "0010"),
                  (252, "1000"), (264, "0100"), (276, "0100"), (288, "0001"), (300, "1000"), (312, "0010"),
                  (324, "1000"), (336, "0100"), (348, "1000"), (360, "0010"), (372, "1000"), (384, "0001"),
                  (396, "0010"), (408, "0100"), (420, "1000"), (432, "0001"), (444, "0100"), (456, "0010"),
                  (468, "0100"), (480, "0001"), (492, "1000"), (504, "0100"), (516, "1000"), (528, "0010"),
                  (540, "1000"), (552, "0001"), (564, "0010"), (576, "0100"), (588, "1000"), (600, "0001"),
                  (612, "0100"), (624, "0010"), (636, "0100"), (648, "0001"), (660, "1000"), (672, "0004"),
                  (684, "0100"), (708, "0103"), (720, "0400"), (732, "0010"), (756, "0310"), (768, "0040"),
                  (780, "1000"), (804, "1030"), (816, "0001"), (840, "0001"), (864, "4000"), (876, "0001"),
                  (900, "3100"), (912, "0010"), (924, "0001"), (936, "0100"), (948, "0100"), (960, "4000"),
                  (972, "0001"), (996, "3100"), (1008, "0010"), (1020, "0001"), (1032, "0100"), (1044, "0100"),
                  (1056, "1000"), (1068, "0001"), (1080, "0100"), (1092, "0001"), (1104, "0010"), (1116, "0001"),
                  (1128, "0100"), (1140, "0001"), (1152, "1000"), (1164, "0100"), (1176, "0010"), (1188, "0001"),
                  (1200, "1000"), (1212, "0010"), (1224, "0100"), (1236, "0010"), (1248, "1000"), (1260, "0001"),
                  (1272, "0100"), (1284, "0001"), (1296, "0010"), (1308, "0001"), (1320, "1000"), (1332, "0100"))
GOCHA_70_FEET = ('D G G D G D G D G G D G D G D G D G D G D G D G D G D G D G D G D G D G D G D G D G D G D G D G G D '
                 'G G D G G D D G D D G D G D G D D G D G D G D G D G D G D').split()
GOCHA_70_TECH = {180: ['FS'], 276: ['FS'], 720: ['FS'], 768: ['FS'], 948: ['FS'], 1044: ['FS']}
# The taps on the rolls, which have no note: {row: (column, foot, techniques)}.
GOCHA_70_TAPS = {120: (3, 'D', []), 216: (3, 'D', []), 696: (3, 'D', []), 744: (1, 'D', []), 792: (2, 'D', []),
                 888: (0, 'G', []), 984: (0, 'G', [])}

# Measures 38 to 41 of GOCHA GOCHA Ensemble (as numbered by the editor), from row 0 of measure 37, with measure 42
# after them: the reading as it stands (feet, labels, taps of the rolls), kept to be reproduced. Autotest result, not a
# judgement of the player yet.
GOCHA_38_TO_42 = ((193, "0M00"), (198, "MM00"), (204, "0M00"), (210, "0M00"), (216, "0M00"), (222, "0M00"), (228, "0M00"),
                  (234, "0M00"), (240, "1002"), (336, "1103"), (348, "0100"), (360, "0100"), (372, "0100"), (384, "0100"),
                  (396, "0100"), (408, "1000"), (420, "0001"), (432, "0010"), (444, "0100"), (456, "0100"), (468, "0100"),
                  (480, "0100"), (492, "0100"), (504, "1000"), (516, "0010"), (528, "1100"), (540, "0100"), (552, "0100"),
                  (564, "0100"), (576, "0100"), (588, "0100"), (600, "1000"), (612, "0001"), (624, "1000"), (636, "0100"),
                  (648, "0010"), (660, "0001"), (672, "0100"), (684, "0010"), (696, "1000"), (708, "0001"), (720, "1100"),
                  (732, "0100"), (744, "0100"), (756, "0100"), (768, "0100"), (780, "0100"), (792, "0020"), (840, "0031"),
                  (864, "0100"), (888, "0010"), (912, "1100"), (936, "0001"), (960, "1010"), (984, "0101"), (1008, "1100"),
                  (1104, "1100"), (1116, "0001"), (1128, "0100"), (1140, "0010"))
GOCHA_38_FEET = ('GD G D G D G D G D G D G D G D G D G D G D G D G D G D G D G '
                 'D G D G D G D G D G D G D G D').split()
GOCHA_38_TECH = {336: ['BR'], 348: ['FS'], 360: ['FS'], 372: ['FS'], 384: ['FS'], 396: ['FS'], 456: ['FS'], 468: ['FS'],
                 480: ['FS'], 492: ['FS'], 528: ['BR'], 540: ['FS'], 552: ['FS'], 564: ['FS'], 576: ['FS'], 588: ['FS'],
                 720: ['BR'], 732: ['FS'], 744: ['FS'], 756: ['FS'], 768: ['FS'], 780: ['FS'], 912: ['BR']}
GOCHA_38_TAPS = {}

# Measures 60 to 75 of GOCHA GOCHA Ensemble, from row 0 of measure 59, with measure 76 after them: the reading as it
# stands, kept to be reproduced. It takes in the passages of 60-61 and 70-75 tested above, and the silence between.
GOCHA_60_TO_76 = ((0, "0011"), (48, "1000"), (60, "0100"), (72, "0010"), (84, "0001"), (96, "0100"), (108, "0010"),
                  (120, "0100"), (132, "0001"), (144, "0010"), (156, "0100"), (168, "1000"), (180, "0001"), (192, "1100"),
                  (240, "0004"), (252, "4000"), (432, "3003"), (1009, "MM00"), (1014, "00M0"), (1020, "00M0"), (1026, "00M0"),
                  (1032, "MM00"), (1038, "00M0"), (1044, "00M0"), (1050, "00M0"), (1056, "MM00"), (1585, "0MMM"), (1590, "000M"),
                  (1596, "000M"), (1602, "000M"), (1608, "0MMM"), (1614, "0M00"), (1620, "0M00"), (1626, "0M00"), (1632, "0MMM"),
                  (2161, "0M00"), (2166, "MM00"), (2172, "0M00"), (2178, "0M00"), (2184, "0M00"), (2190, "0M00"), (2196, "0M00"),
                  (2202, "0M00"), (2208, "0004"), (2220, "1000"), (2244, "0103"), (2256, "0010"), (2268, "1000"), (2280, "0100"),
                  (2292, "0100"), (2304, "0004"), (2316, "1000"), (2340, "0103"), (2352, "0010"), (2364, "1000"), (2376, "0100"),
                  (2388, "0100"), (2400, "0001"), (2412, "1000"), (2424, "0010"), (2436, "1000"), (2448, "0100"), (2460, "1000"),
                  (2472, "0010"), (2484, "1000"), (2496, "0001"), (2508, "0010"), (2520, "0100"), (2532, "1000"), (2544, "0001"),
                  (2556, "0100"), (2568, "0010"), (2580, "0100"), (2592, "0001"), (2604, "1000"), (2616, "0100"), (2628, "1000"),
                  (2640, "0010"), (2652, "1000"), (2664, "0001"), (2676, "0010"), (2688, "0100"), (2700, "1000"), (2712, "0001"),
                  (2724, "0100"), (2736, "0010"), (2748, "0100"), (2760, "0001"), (2772, "1000"), (2784, "0004"), (2796, "0100"),
                  (2820, "0103"), (2832, "0400"), (2844, "0010"), (2868, "0310"), (2880, "0040"), (2892, "1000"), (2916, "1030"),
                  (2928, "0001"), (2952, "0001"), (2976, "4000"), (2988, "0001"), (3012, "3100"), (3024, "0010"), (3036, "0001"),
                  (3048, "0100"), (3060, "0100"), (3072, "4000"), (3084, "0001"), (3108, "3100"), (3120, "0010"), (3132, "0001"),
                  (3144, "0100"), (3156, "0100"), (3168, "1000"), (3180, "0001"), (3192, "0100"), (3204, "0001"), (3216, "0010"),
                  (3228, "0001"), (3240, "0100"), (3252, "0001"), (3264, "1000"), (3276, "0100"), (3288, "0010"), (3300, "0001"),
                  (3312, "1000"), (3324, "0010"), (3336, "0100"), (3348, "0010"), (3360, "1000"), (3372, "0001"), (3384, "0100"),
                  (3396, "0001"), (3408, "0010"), (3420, "0001"), (3432, "1000"), (3444, "0100"))
GOCHA_60_FEET = ('G D G D G G D G D G D G G D G D G D G D G D G D G D G D G D '
                 'G D G D G D G D G D G D G D G D G D G D G G D G G D G G D D '
                 'G D D G D G D G D D G D G D G D G D G D G D').split()
GOCHA_60_TECH = {192: ['BR'], 2292: ['FS'], 2388: ['FS'], 2832: ['FS'], 2880: ['FS'], 3060: ['FS'], 3156: ['FS']}
GOCHA_60_TAPS = {264: (3, 'D', []), 276: (0, 'G', []), 288: (3, 'D', []), 300: (0, 'G', []), 312: (3, 'D', []),
                 324: (0, 'G', []), 336: (3, 'D', []), 348: (0, 'G', []), 360: (3, 'D', []), 372: (0, 'G', []),
                 384: (3, 'D', []), 396: (0, 'G', []), 408: (3, 'D', []), 420: (0, 'G', []), 2232: (3, 'D', []),
                 2328: (3, 'D', []), 2808: (3, 'D', []), 2856: (1, 'D', []), 2904: (2, 'D', []), 3000: (0, 'G', []),
                 3096: (0, 'G', [])}

# Measures 16 to 19 of MIND (Maxx Simz #3, Challenge 12, 125 BPM), from row 0 of measure 16, as read by a player. In 17
# and 18, a stream in 8ths under rolls of Down and Up, the right foot on the roll tapping it between the notes of the
# left one: no double step.
MIND_16_TO_19 = ((0, "0100"), (12, "0010"), (24, "0100"), (36, "1000"), (48, "0010"), (60, "0100"), (72, "0010"),
                 (84, "1000"), (96, "0001"), (108, "0010"), (120, "0100"), (132, "1000"), (144, "0001"), (156, "0100"),
                 (168, "0010"), (180, "1000"), (192, "0400"), (204, "0010"), (228, "1000"), (252, "0310"),
                 (264, "0001"), (276, "1000"), (288, "0040"), (300, "0100"), (324, "1000"), (348, "0130"),
                 (360, "0001"), (372, "1000"), (384, "0400"), (396, "0010"), (420, "1000"), (444, "0310"),
                 (456, "0001"), (468, "1000"), (480, "0040"), (492, "0100"), (516, "1000"), (540, "0130"),
                 (552, "0001"), (564, "1000"), (576, "0200"), (600, "0320"), (624, "0032"), (648, "2003"),
                 (672, "3001"), (684, "0100"), (696, "0010"), (708, "1000"), (720, "0001"), (732, "0010"),
                 (744, "0100"), (756, "1000"))
MIND_16_FEET = ('D G G G D G D G G G D G D G G G D G D G G G D G').split()
MIND_16_TECH = {}
MIND_16_TAPS = {216: (1, 'D', []), 240: (1, 'D', []), 312: (2, 'D', []), 336: (2, 'D', []), 408: (1, 'D', []),
                432: (1, 'D', []), 504: (2, 'D', []), 528: (2, 'D', [])}

# Measures 31 to 35 of MIND, from row 0 of measure 31, up to the end of the roll of measure 34, as read by a player. At
# measure 33, Right, then [L U] a 16th later, a bracket of the left foot: a jump would send the right foot from Right to
# Up in a 16th. Down rolled by the right foot, then [U R] [L U] [U R] three 16ths apart, brackets of the right foot, the
# left one and the right one. On each step of the 16ths without a note, a tap of the roll: before each bracket, the
# other foot takes the roll from the foot that has to bracket (FS), and that foot taps it once more before, so that the
# feet alternate. Then Left with the left foot, the right one keeping the roll to its end. Measure 34 is the same,
# mirrored. The taps are steps: from the right foot on Down to [L U] with the left foot is no footswitch.
MIND_31_TO_35 = ((0, "0002"), (24, "1003"), (36, "0001"), (48, "1100"), (60, "0010"), (72, "0010"), (84, "0101"),
                 (96, "0010"), (108, "0010"), (120, "1100"), (132, "0010"), (144, "0010"), (156, "0101"),
                 (168, "0010"), (180, "0010"), (192, "2000"), (216, "3001"), (228, "1000"), (240, "0101"),
                 (252, "0010"), (264, "0010"), (276, "1100"), (288, "0010"), (300, "0010"), (312, "0101"),
                 (324, "0010"), (336, "0010"), (348, "1100"), (360, "0010"), (372, "0010"), (384, "0002"),
                 (408, "1003"), (420, "0001"), (432, "1010"), (444, "0400"), (468, "0011"), (504, "1010"),
                 (540, "0011"), (576, "2300"), (600, "3001"), (612, "1000"), (624, "0011"), (636, "0400"),
                 (660, "1010"), (696, "0011"), (732, "1010"), (768, "0302"), (792, "1003"), (804, "0001"))
MIND_31_FEET = ('D G D G D D G D G D G D G G D G D').split()
# The brackets are no BR+FS: the taps of the roll are steps, so Up doesn't go from one bracket to the next one.
MIND_31_TECH = {432: ['BR'], 468: ['BR'], 504: ['BR'], 540: ['BR'], 624: ['BR'], 660: ['BR'], 696: ['BR'],
                732: ['BR']}
MIND_31_TAPS = {456: (1, 'G', ['FS']), 480: (1, 'G', []), 492: (1, 'D', ['FS']), 516: (1, 'D', []),
                528: (1, 'G', ['FS']), 552: (1, 'G', []), 564: (1, 'D', ['FS']), 648: (1, 'D', ['FS']),
                672: (1, 'D', []), 684: (1, 'G', ['FS']), 708: (1, 'G', []), 720: (1, 'D', ['FS']), 744: (1, 'D', []),
                756: (1, 'G', ['FS'])}
ROLL_PASSAGES = {
    "GOCHA GOCHA Ensemble 70-75": (GOCHA_70_TO_76, TIMING_150, 96, 1152, GOCHA_70_FEET, GOCHA_70_TECH, GOCHA_70_TAPS),
    "GOCHA GOCHA Ensemble 38-41": (GOCHA_38_TO_42, TIMING_150, 192, 960, GOCHA_38_FEET, GOCHA_38_TECH, GOCHA_38_TAPS),
    "GOCHA GOCHA Ensemble 60-75": (GOCHA_60_TO_76, TIMING_150, 192, 3264, GOCHA_60_FEET, GOCHA_60_TECH, GOCHA_60_TAPS),
    "MIND 17-18": (MIND_16_TO_19, TIMING_125, 192, 576, MIND_16_FEET, MIND_16_TECH, MIND_16_TAPS),
    "MIND 33-34": (MIND_31_TO_35, TIMING_125, 384, 769, MIND_31_FEET, MIND_31_TECH, MIND_31_TAPS),
}


def roll_taps(rows, shift: int) -> dict:
    """The taps on the rolls of a reading, which have no note: {row: (column, foot, techniques)}."""
    return {at - shift: (col, "G" if part in (parity.LEFT_HEEL, parity.LEFT_TOE) else "D", tech)
            for row in rows for at, col, part, tech in row.roll_ghosts}


@pytest.mark.parametrize("mirror", [False, True])
@pytest.mark.parametrize("passage", ROLL_PASSAGES)
def test_rolls_are_read_as_the_player_does(passage, mirror):
    lines, timing, first, end, feet, tech, taps = ROLL_PASSAGES[passage]
    chart = walk_then(mirrored_lines(lines) if mirror else lines, BRACKET_WALK)
    counts, rows, annotations = parity.analyze(chart, timing)
    inside = [i for i, row in enumerate(rows) if first <= row.row - 384 < end]
    assert all(row.bracket_style for row in rows)
    turned = swapped if mirror else (lambda f: f)
    read = feet_of(chart, timing)
    assert [read[i] for i in inside] == turned(feet)
    assert {rows[i].row - 384: annotations[i] for i in inside if annotations[i]} == tech
    side = {0: 3, 3: 0} if mirror else {}
    assert roll_taps(rows, 384) == {row: (side.get(col, col), turned([foot])[0], labels)
                                    for row, (col, foot, labels) in taps.items()}
    assert not any(row.ghost_tech for row in rows)
    # The footswitches with no note are counted with the others.
    assert counts["footswitches"] == sum(t.count("FS") for t in annotations) + sum(
        labels.count("FS") for _, _, labels in taps.values())


@pytest.mark.parametrize("passage", ROLL_PASSAGES)
def test_the_engine_never_taps_a_roll(passage):
    lines, timing, *_ = ROLL_PASSAGES[passage]
    for reading in (parity.analyze(walk_then(lines, BRACKET_WALK), timing, engine=True),
                    parity.analyze_as_the_game(walk_then(lines, BRACKET_WALK), timing)):
        assert not any(row.roll_ghosts for row in reading[1])


# Measures 59 to 61 of GOCHA GOCHA Ensemble (ITL Online 2026, Challenge 13, 150 BPM), as numbered by the editor, from
# row 0 of measure 59, then the stream of measure 70 after a silence. A 16th stream, then [L U], Right rolled at beat 2
# of measure 60, Left rolled a 16th later, both to beat 2 of measure 61, no note under them: the feet take turns in
# 16ths, each on its own roll, right, left, right, left... up to the tails, as a player plays it. Not a single tap of
# Right, placed from the note ten measures later.
GOCHA_59_TO_60 = ((0, "0011"), (48, "1000"), (60, "0100"), (72, "0010"), (84, "0001"), (96, "0100"), (108, "0010"),
                  (120, "0100"), (132, "0001"), (144, "0010"), (156, "0100"), (168, "1000"), (180, "0001"),
                  (192, "1100"), (240, "0004"), (252, "4000"), (432, "3003"), (2112, "0004"), (2124, "1000"),
                  (2148, "0103"), (2160, "0010"))
GOCHA_59_TAPS = {at: (3 if (at - 264) % 24 == 0 else 0, "D" if (at - 264) % 24 == 0 else "G", [])
                 for at in range(264, 432, 12)}


@pytest.mark.parametrize("mirror", [False, True])
def test_two_rolls_at_once_are_tapped_in_turns(mirror):
    chart = walk_then(mirrored_lines(GOCHA_59_TO_60) if mirror else GOCHA_59_TO_60, BRACKET_WALK)
    counts, rows, annotations = parity.analyze(chart, TIMING_150)
    side = {0: 3, 3: 0} if mirror else {}
    turned = swapped if mirror else (lambda f: f)
    taps = {at: tap for at, tap in roll_taps(rows, 384).items() if at < 1000}
    assert taps == {at: (side.get(col, col), turned([foot])[0], labels)
                    for at, (col, foot, labels) in GOCHA_59_TAPS.items()}
    assert not any("DS" in tech for tech in annotations)



TIMING_147 = simfile.Timing(offset=0.0, bpms=[(0.0, 147.246)])

# Measures 4 to 7 of Esperanza (In The Groove 3, Expert 9, 147 BPM), as numbered by the editor, from row 0 of measure
# 4. At beat 4 of measures 5 and 6, Up rolled for a beat, no note under it, its tail on a note of the other foot: one
# press keeps a roll alive 0.35 s in the game, and the beat lasts 0.41 s, so the foot on the roll taps it again an 8th
# after its head, at 4.50, as a player does. The left foot at measure 5, the right one at measure 6.
ESPERANZA_4_TO_7 = ((0, "1MM1"), (72, "0010"), (84, "1000"), (96, "0002"), (132, "0003"), (144, "1001"),
                    (192, "01M0"), (216, "0001"), (240, "0010"), (288, "0002"), (336, "0040"), (360, "0003"),
                    (384, "0130"), (408, "1000"), (432, "0010"), (480, "0200"), (528, "0040"), (564, "0300"),
                    (576, "1030"), (600, "0100"), (624, "0010"), (672, "0020"), (720, "0004"), (756, "0030"),
                    (768, "0103"))
ESPERANZA_TAPS = {360: (2, "G", []), 552: (2, "D", [])}


@pytest.mark.parametrize("mirror", [False, True])
def test_a_roll_longer_than_a_press_keeps_it_is_tapped_again(mirror):
    lines = [(row + 384, line) for row, line in ESPERANZA_4_TO_7]
    chart = chart_of(mirrored_lines(lines) if mirror else lines)
    _, rows, annotations = parity.analyze(chart, TIMING_147)
    turned = swapped if mirror else (lambda f: f)
    taps = {at: tap for at, tap in roll_taps(rows, 384).items() if at < 720}
    assert taps == {at: (col, turned([foot])[0], labels) for at, (col, foot, labels) in ESPERANZA_TAPS.items()}


TIMING_96 = simfile.Timing(offset=0.0, bpms=[(0.0, 96.0)])
TIMING_132 = simfile.Timing(offset=0.0, bpms=[(0.0, 132.0)])

# Measures 21 to 23 of Snows (Stamina RPG 8, Challenge 11, Hunter XO+ FS, 96 BPM), from row 0 of measure 21, as read by
# a player. In measure 22, Up rolled by the left foot, and under it 8ths that the right foot plays all: Down, Right,
# Down, Left in a crossover, Down, then Right after the roll. The left foot taps the roll a 16th after each of them, up
# to its end: every tap that keeps the roll alive is a step, drawn as a ghost foot. The right foot taking the roll to
# spare the crossover would tap it as it ends, then play the Right that follows, a double step: in a chart written for
# crossovers, the crossover is the reading.
SNOWS_21_TO_23 = ((0, "0001"), (12, "0010"), (18, "000M"), (24, "0010"), (36, "1000"), (48, "0001"), (60, "0010"),
                  (72, "1000"), (84, "0010"), (96, "0100"), (108, "1000"), (120, "0010"), (132, "0100"), (144, "0001"),
                  (156, "1000"), (168, "0001"), (180, "0010"), (192, "1000"), (204, "0010"), (216, "0100"),
                  (228, "1000"), (240, "0001"), (252, "0040"), (264, "0100"), (288, "0001"), (312, "0100"),
                  (336, "1000"), (360, "0100"), (372, "0030"), (384, "0001"), (396, "0100"), (402, "000M"),
                  (408, "0100"), (420, "1000"), (432, "0010"), (444, "0100"), (456, "1000"), (468, "0100"),
                  (480, "0010"), (492, "1000"), (504, "0010"), (516, "0100"), (528, "0001"), (540, "1000"),
                  (552, "0010"), (564, "0100"))
SNOWS_22_FEET = "D G D G D G D D D D D".split()
SNOWS_22_TECH = {192: ["XO"], 336: ["XO"]}
SNOWS_22_TAPS = {276: (2, "G", []), 300: (2, "G", []), 324: (2, "G", []), 348: (2, "G", []), 372: (2, "G", [])}


@pytest.mark.parametrize("mirror", [False, True])
def test_the_foot_on_a_roll_taps_it_after_each_note_of_the_other_one(mirror):
    lines = [(row + 384, line) for row, line in SNOWS_21_TO_23]
    chart = chart_of(mirrored_lines(lines) if mirror else lines)
    _, rows, annotations = parity.analyze(chart, TIMING_96)
    inside = [i for i, row in enumerate(rows) if 192 <= row.row - 384 < 384]
    read = feet_of(chart, TIMING_96)
    turned = swapped if mirror else (lambda f: f)
    assert [read[i] for i in inside] == turned(SNOWS_22_FEET)
    assert {rows[i].row - 384: annotations[i] for i in inside if annotations[i]} == SNOWS_22_TECH
    assert roll_taps(rows, 384) == {row: (col, turned([foot])[0], labels)
                                    for row, (col, foot, labels) in SNOWS_22_TAPS.items()}


# Measures 45 to 48 of Transfer Orbit (Maxx Simz #3, Challenge 12, 132 BPM), from row 0 of measure 45, as read by a
# player. In measure 46, Up rolled by the left foot, then Left as the roll ends: the right foot takes the roll a 16th
# before (FS), and the left foot plays Left rather than the right one crossing over. The left foot keeps its hold of
# Down to its end, the right one plays Up, then Right again at the start of measure 47, a double step in 8ths from Up to
# Right, shorter than one of the left foot letting go of Down for Up. Measure 47 then takes turns with no crossover: the
# search crossed the feet there on four notes in a row, and got out of it with a take of the hold of Right on its last
# row, which hid a double step from the engine.
TRANSFER_ORBIT_45_TO_48 = ((0, "1000"), (12, "0100"), (24, "0010"), (36, "0001"), (48, "1100"), (60, "0100"),
                           (72, "1040"), (96, "1030"), (108, "0010"), (120, "0100"), (132, "0001"), (144, "1010"),
                           (156, "0010"), (168, "2100"), (180, "3001"), (192, "0010"), (204, "0100"), (216, "0010"),
                           (228, "0001"), (240, "1100"), (252, "0010"), (264, "0200"), (276, "0301"), (288, "0040"),
                           (312, "1030"), (324, "0001"), (336, "0200"), (360, "0320"), (372, "0030"), (384, "0001"),
                           (396, "1000"), (408, "0100"), (432, "0010"), (456, "0002"), (480, "0103"), (504, "0010"),
                           (528, "1000"), (552, "0200"), (564, "0300"), (576, "0010"), (588, "0001"), (600, "1000"),
                           (624, "0010"), (648, "0200"), (660, "0300"), (672, "0002"), (696, "0013"), (708, "0100"),
                           (720, "1000"), (744, "0002"))
# The feet from the roll of measure 46 to the end of measure 47.
TRANSFER_ORBIT_FEET = {288: "G", 312: "G", 324: "D", 336: "G", 360: "D", 384: "D", 396: "G", 408: "D", 432: "G",
                       456: "D", 480: "G", 504: "D", 528: "G", 552: "D"}


def test_a_take_of_a_hold_on_its_last_row_is_no_free_way_out_of_crossovers():
    chart = walk_then(TRANSFER_ORBIT_45_TO_48, BRACKET_WALK)
    _, rows, annotations = parity.analyze(chart, TIMING_132)
    read = dict(zip((row.row - 384 for row in rows), feet_of(chart, TIMING_132)))
    assert all(row.bracket_style for row in rows)
    assert {row: read[row] for row in TRANSFER_ORBIT_FEET} == TRANSFER_ORBIT_FEET
    assert roll_taps(rows, 384) == {300: (2, "D", ["FS"])}
    assert {row.row - 384: tech for row, tech in zip(rows, annotations) if 288 <= row.row - 384 < 576 and tech} == {
        384: ["DS"]}


# Measures 130 to 132 of Neon Angel (VIP) (Wister MEGAPACK 2, Challenge 16, 174 BPM), from row 0 of measure 130, as
# read by a player for the Tech profile. In measure 131, rolls of 12ths each ending on the next one, then Left rolled by
# the right foot (XO), Right by the left one (XO) and Up by the right one: the feet keep taking turns. The engine played
# a double step there, which it hid with a take of the roll of Down on its last row by the right foot.
NEON_ANGEL_130_TO_132 = ((0, "1000"), (12, "0100"), (24, "0010"), (36, "0100"), (48, "1000"), (60, "0001"),
                         (72, "0010"), (84, "0001"), (96, "1000"), (120, "0100"), (132, "0010"), (144, "0002"),
                         (168, "0103"), (192, "0004"), (208, "0043"), (224, "0430"), (240, "4300"), (256, "3004"),
                         (272, "0403"), (288, "4300"), (304, "3000"), (320, "0004"), (336, "0003"), (352, "0040"),
                         (368, "0030"), (384, "M000"), (408, "0M00"), (432, "00M0"), (456, "000M"), (480, "0M00"),
                         (504, "0M00"), (528, "00M0"), (552, "00M0"), (576, "2002"))
NEON_ANGEL_131_FEET = "D G D G D G D G D".split()
NEON_ANGEL_131_TECH = {288: ["XO"], 320: ["XO"], 352: ["XO"]}
# For the Double step profile, a double step at beat 3 in place of the crossovers, when the profile avoids them at that
# speed: 12ths at 174 BPM, as fast as 16ths at 130.5 BPM.
NEON_ANGEL_131_DOUBLE_STEP_FEET = "D G D G D G G D G".split()
NEON_ANGEL_131_DOUBLE_STEP_TECH = {288: ["DS"]}


def test_rolls_of_12ths_ending_on_the_next_one_take_turns_or_double_step_by_profile():
    chart = walk_then(NEON_ANGEL_130_TO_132, SIDESWITCH_WALK)
    _, rows, annotations = parity.analyze(chart, TIMING_174)
    inside = [i for i, row in enumerate(rows) if 192 <= row.row - 384 < 384]
    read = feet_of(chart, TIMING_174)
    assert [read[i] for i in inside] == NEON_ANGEL_131_FEET
    assert {rows[i].row - 384: annotations[i] for i in inside if annotations[i]} == NEON_ANGEL_131_TECH
    profile = parity.DoubleStepProfile(ds_bpm_min=131.0)
    _, rows, annotations = parity.analyze(chart, TIMING_174, profile=profile)
    read = feet_of(chart, TIMING_174, profile=profile)
    assert [read[i] for i in inside] == NEON_ANGEL_131_DOUBLE_STEP_FEET
    assert {rows[i].row - 384: annotations[i] for i in inside if annotations[i]} == NEON_ANGEL_131_DOUBLE_STEP_TECH



def measure_lines(measures, start: int = 0) -> list[tuple[int, str]]:
    """The notes of measures written one per string, their lines evenly spaced as in a simfile: [(row, line)]."""
    lines = []
    for index, measure in enumerate(measures):
        notes = measure.split()
        for i, line in enumerate(notes):
            if line != "0000":
                lines.append((start + 192 * index + 192 * i // len(notes), line))
    return lines


def feet_on_arrows(row) -> str:
    """The foot on each note of a row, G or D, and . elsewhere: "G..D" for [L R]."""
    return "".join(("G" if row.columns[c] in (parity.LEFT_HEEL, parity.LEFT_TOE) else "D") if row.note_mask & (1 << c)
                   else "." for c in range(4))


def mirrored_feet(feet: str) -> str:
    """``feet_on_arrows`` of the mirrored row: Left and Right swap places, and so do the feet."""
    return (feet[3] + feet[1:3] + feet[0]).translate(str.maketrans("GD", "DG"))


TIMING_148 = simfile.Timing(offset=0.0, bpms=[(0.0, 148.0)])
TIMING_200 = simfile.Timing(offset=0.0, bpms=[(0.0, 200.0)])

# Measures 25 to 40 of Truth Be Known (Wister MEGAPACK, Challenge 11, 148 BPM), as read by a player. Each measure ends
# on a single note, then two jumps in 8ths and a single note on an arrow of the second one: at measure 27, Left, then
# [U R] and [D U] in plain jumps, the left foot jacking Up and the right one going to Down, which it plays again. A
# bracket of [U R] by the right foot put the wrong foot on Down, a footswitch later; at 26, 31, 33, 34, 37 and 39 the
# same. At measure 30, [L R] then [D U]: the left foot lands on Down, where its next note is, rather than the right one
# leaving it to the left foot a step later. The engine favored those readings for the 0.2 of its distance a bracket
# pays and the free move of the foot a footswitch knocks off its arrow.
TRUTH_BE_KNOWN_25_TO_40 = (
    "0020 0000 1030 0001 2000 0000 3001 0010 0002 0000 1013 0000 1001 0000 0001 0100",
    "0002 0000 0103 0010 2000 0000 3010 0100 0001 0000 1010 0000 1001 0000 1000 0010",
    "2000 0000 3001 0100 0002 0000 1003 0100 1000 0000 0011 0000 0110 0000 0100 1000",
    "0002 0000 1003 0100 2000 0000 3001 0100 0001 0000 0110 0000 1010 0000 1000 0001",
    "2000 0000 3001 0010 0002 0000 1003 0100 1000 0000 0110 0000 0011 0000 0001 0010",
    "0002 0000 0013 0100 2000 0000 3001 0100 0010 0000 1001 0000 0110 0000 0100 0001",
    "2000 0000 3100 0010 0002 0000 0013 0100 1000 0000 0011 0000 0110 0000 0100 1000",
    "0002 0000 0103 0001 2000 0000 3100 0010 0001 0010 0100 1000 0001 1000 0010 0100",
    "0002 0000 1003 0010 2000 0000 3100 0010 0100 0000 1001 0000 1100 0000 0100 0010",
    "0002 0000 1003 0010 0200 0000 0310 1000 0001 0000 1100 0000 0110 0000 0010 0001",
    "0020 0000 0130 1000 0200 0000 0310 0001 0010 0000 1100 0000 1001 0000 0001 0100",
    "0020 0000 1030 0100 2000 0000 3010 0100 0001 0000 0110 0000 1010 0000 1000 0001",
    "2000 0000 3001 0010 0200 0000 1300 0100 0010 0000 0011 0000 1001 0000 1000 0010",
    "2000 0000 3010 0100 0002 0000 1003 0010 1000 0000 0110 0000 1001 0000 0001 1000",
    "0200 0000 0310 0001 2000 0000 3010 0100 0001 0000 1010 0000 0110 0000 0100 0001",
    "2000 0000 3100 1000 0002 0000 0103 0010 1000 0010 0100 0001 1000 0000 0000 0000")
# The jumps of the rest of the chart, which isn't written for brackets: its walk brackets 8 of its 18 adjacent jumps,
# all of them in these measures. Plain jumps framed by [L R] stand for them, a long silence before the excerpt.
PLAIN_JUMPS = tuple((48 * i + 96 * (i // 5), line) for i, line in enumerate(("1001", "0011", "1001", "1100", "1001") * 4))
# The feet on beats 3.50, 4.00 and 4.50 of the measures the player read.
TRUTH_BE_KNOWN_FEET = {26: ("G.D.", "G..D"), 27: ("..GD", ".DG.", ".D.."), 30: ("G..D", ".GD.", ".G.."),
                       31: ("..GD", ".DG.", ".D.."), 33: ("G..D", "GD..", ".D.."), 34: ("GD..", ".DG.", "..G."),
                       37: ("..GD", "G..D", "G..."), 39: ("G.D.", ".GD.", ".G..")}


@pytest.mark.parametrize("mirror", [False, True])
def test_jumps_sharing_an_arrow_with_a_jump_of_both_feet_are_plain_jumps(mirror):
    start = 192 * 8
    lines = PLAIN_JUMPS + tuple(measure_lines(TRUTH_BE_KNOWN_25_TO_40, start))
    chart = chart_of(mirrored_lines(lines) if mirror else lines)
    _, rows, annotations = parity.analyze(chart, TIMING_148)
    assert not any(row.bracket_style for row in rows)
    assert not any(tech for row, tech in zip(rows, annotations) if row.row >= start)
    at = {row.row: row for row in rows}
    turn = mirrored_feet if mirror else (lambda feet: feet)
    for measure, feet in TRUTH_BE_KNOWN_FEET.items():
        first = start + 192 * (measure - 25) + 120
        assert tuple(feet_on_arrows(at[first + 24 * i]) for i in range(len(feet))) == tuple(map(turn, feet)), measure


# The whole excerpt, as the reading stands: nothing but plain jumps (GD), no footswitch and no bracket anywhere. Autotest
# reference that must not move.
TRUTH_BE_KNOWN_FEET_ALL = (
    "D G D G D G D GD GD D G D G D G D G D GD GD G D G D G D G D G GD GD D G D G D G D G D GD GD G D G D "
    "G D G D G GD GD D G D G D G D G D GD GD G D G D G D G D G GD GD D G D G D G D G D G D G D G D G D G "
    "D G D G D GD GD D G D G D G D G D GD GD G D G D G D G D G GD GD D G D G D G D G D GD GD G D G D G D "
    "G D G GD GD G D G D G D G D G GD GD D G D G D G D G D GD GD G D G D G D G D G D G D G").split()


@pytest.mark.parametrize("mirror", [False, True])
def test_truth_be_known_25_to_40_stays_plain_jumps_without_fs_or_br(mirror):
    start = 192 * 8
    lines = PLAIN_JUMPS + tuple(measure_lines(TRUTH_BE_KNOWN_25_TO_40, start))
    chart = chart_of(mirrored_lines(lines) if mirror else lines)
    _, rows, annotations = parity.analyze(chart, TIMING_148)
    inside = [i for i, row in enumerate(rows) if row.row >= start]
    assert not any(rows[i].bracket_style for i in inside)
    assert not any(annotations[i] for i in inside)
    assert not any(row.ghost_tech or row.roll_ghosts for row in rows)
    turned = swapped if mirror else (lambda f: f)
    read = feet_of(chart, TIMING_148)
    assert [read[i] for i in inside] == turned(TRUTH_BE_KNOWN_FEET_ALL)


def test_the_engine_still_brackets_jumps_sharing_an_arrow_with_a_jump_of_both_feet():
    chart = chart_of(PLAIN_JUMPS + tuple(measure_lines(TRUTH_BE_KNOWN_25_TO_40, 192 * 8)))
    _, _, annotations = parity.analyze(chart, TIMING_148, engine=True)
    assert sum(tech.count("BR") for tech in annotations) >= 7


# Measures 143 to 145 of Soldiers of the Wasteland (Dragonforce 2013 (2024), Hard 15, 200 BPM), as read by a player. At
# measure 144, [U R], [D U] and [L D] in 8ths: a plain jump, the right foot jacking Down and the left one going from Up
# to Left, rather than a bracket of the left foot taking Down from the right one, a BR+FS for nothing.
SOLDIERS_143_TO_145 = (
    "0001 0000 0001 0100 0010 0000 1000 0000 0100 0000 0010 0100 1000 0001 0010 0000",
    "0011 0000 0110 0000 1100 0000 1001 0000 1000 0010 1000 0010 0100 0001 0100 0001",
    "1000 0010 1000 0010 0100 0010 0100 0010 0100 0001 0100 0001 1000 0001 1000 0001")


@pytest.mark.parametrize("mirror", [False, True])
def test_a_jump_after_a_jump_of_both_feet_sharing_its_arrow_is_no_bracket_and_footswitch(mirror):
    lines = measure_lines(SOLDIERS_143_TO_145, 192)
    chart = chart_of(mirrored_lines(lines) if mirror else lines)
    _, rows, annotations = parity.analyze(chart, TIMING_200)
    inside = [i for i, row in enumerate(rows) if 384 <= row.row < 576]
    turn = mirrored_feet if mirror else (lambda feet: feet)
    assert tuple(feet_on_arrows(rows[i]) for i in inside[:4]) == tuple(map(turn, ("..GD", ".DG.", "GD..", "G..D")))
    assert not any(annotations[i] for i in inside)


# Measures 29 to 31 of Hopes And Dreams (Tech-Bit Adventures 4, Challenge 12, 180 BPM), from row 0 of measure 29, as
# read by a player, in a chart written for brackets. At measure 30, Down rolled by the left heel, and its toe taps Left
# twice beside it, bracket taps. At beat 4, the roll ends on the row of the next Left: it is over, so that Left is a
# step like any other, no BT, and Down with the right foot at measure 31 takes nobody's place, no KS.
HOPES_AND_DREAMS_29_TO_31 = (
    "0102 0000 0000 0000 0013 0M00 0010 0000 2000 0000 3001 0000 0010 0000 0001 0000",
    "0400 0010 1000 0001 1000 0010 2300 0000",
    "3100 00M0 0100 0000 0011 0000 0100 00M0 0100 0000 0100 0000 0011 0000 1000 0000")
HOPES_AND_DREAMS_30_FEET = "G D G D G D G D G D G D G D G".split()
HOPES_AND_DREAMS_30_TECH = {48: ["BT"], 96: ["BT"], 216: ["FS"], 240: ["BR"], 288: ["FS"], 312: ["FS"], 336: ["BR"]}


@pytest.mark.parametrize("mirror", [False, True])
def test_a_note_on_the_row_where_a_hold_ends_is_no_bracket_tap_and_the_arrow_is_free_after_it(mirror):
    lines = measure_lines(HOPES_AND_DREAMS_29_TO_31)
    chart = walk_then(mirrored_lines(lines) if mirror else lines, BRACKET_WALK)
    _, rows, annotations = parity.analyze(chart, TIMING_180)
    inside = [i for i, row in enumerate(rows) if 192 <= row.row - 384 < 576]
    assert all(row.bracket_style for row in rows)
    read = feet_of(chart, TIMING_180)
    assert [read[i] for i in inside] == (swapped if mirror else (lambda f: f))(HOPES_AND_DREAMS_30_FEET)
    assert {rows[i].row - 384 - 192: annotations[i] for i in inside if annotations[i]} == HOPES_AND_DREAMS_30_TECH


# Measure 26 of CYBERDREAM (EUROCUP 2026 HIGH, Challenge 13, KS, 148 BPM). Up held by the left foot ends on the row of
# a Right of the right foot, then the right foot takes Up, a mine on Right: the left foot, which only held Up to its
# end, still stands there, so the right foot taking its place is a kick switch.
CYBERDREAM_26 = ("0001 0000 0100 00M0 0100 0000 1000 0000 0000 0000 0001 0010 0100 0000 0020 0000 0000 0000 0031 0000 "
                 "0000 0000 001M 0000 0000 0000 1000 0000 0001 0000 0100 0000",)


def test_taking_an_arrow_whose_hold_just_ended_under_a_foot_that_stayed_is_a_kick_switch():
    chart = chart_of(measure_lines(CYBERDREAM_26, 192))
    _, rows, annotations = parity.analyze(chart, TIMING_148)
    taken = [row.row for row in rows].index(192 + 132)
    assert feet_on_arrows(rows[taken - 1]) == "...D"
    assert feet_on_arrows(rows[taken]) == "..D."
    assert annotations[taken] == ["KS"]


def test_a_jump_on_up_and_down_keeps_its_feet_when_landing_otherwise_would_change_feet_from_the_row_before():
    # Up with the left foot, [D U], then Down with the left foot again: the left foot has to leave Up for the right one,
    # on the jump or right after it. Landing it on Down would only move that change of foot onto the jump.
    _, rows, annotations = parity.analyze(chart_from("L R U DU D R L"), TIMING_148)
    assert [feet_on_arrows(row) for row in rows[2:5]] == ["..G.", ".DG.", ".G.."]
    assert annotations[4] == ["FS"]


TIMING_131_2 = simfile.Timing(offset=0.0, bpms=[(0.0, 131.2)])

# Measures 43 to 45 of Moskau (Wister MEGAPACK, Challenge 10, 131.2 BPM), as read by a player. At measure 45, [L D]
# with mines on Up and Right, then [L R] with mines on Down and Up: a plain jump, the left foot from Up to Left and the
# right one jacking the Down it held, which crosses nothing. The engine charges a jack under mines as if they asked for a
# switch, here the bracket the jump after it rules out, and the search crossed the feet in measure 44 to avoid it.
MOSKAU_43_TO_45 = (
    "0201 0300 0000 0010 1000 0000 0100 0000 0020 0030 0100 0000 2000 3000 0000 0000",
    "0102 0003 0000 1000 0100 0000 0010 0000 0002 0003 0010 0000 0200 0300 0000 0000",
    "11MM 1MM1 M1M1 1MM1 M11M 0000 1111 0000")


@pytest.mark.parametrize("mirror", [False, True])
def test_mines_on_the_other_arrows_of_a_plain_jump_ask_for_no_switch(mirror):
    lines = measure_lines(MOSKAU_43_TO_45, 192)
    chart = chart_of(mirrored_lines(lines) if mirror else lines)
    _, rows, annotations = parity.analyze(chart, TIMING_131_2)
    jump = [row.row for row in rows].index(192 + 384)
    assert feet_on_arrows(rows[jump]) == (mirrored_feet("GD..") if mirror else "GD..")
    assert not annotations[jump]
    assert not any("XO" in tech or "SS" in tech for tech in annotations)


def swapped_stance(row) -> bool:
    """Whether the feet stand swapped after the row: the right one on Left and the left one on Right."""
    return (row.columns[0] in (parity.RIGHT_HEEL, parity.RIGHT_TOE)
            and row.columns[3] in (parity.LEFT_HEEL, parity.LEFT_TOE))


# Measures 188 to 194 of Mastering the Way of a Cat (ITL Online 2026 Unlocks, Challenge 14, 154 BPM), from row 0 of
# measure 188, as read by a player. In measures 189 to 193, each mine on Down or Up lifts the foot on that arrow, which
# then takes the other arrow from the other foot: a double step onto the arrow the other foot stands on, a kick switch.
# The search crossed over instead, the left foot to Right behind the right one on Up, the right one to Left in front of
# it, the feet swapped, and the left foot back to Up, its leg through the other one.
CAT_188_TO_194 = ((0, "0100"), (12, "0100"), (24, "1000"), (36, "0010"), (48, "0100"), (60, "0100"), (72, "1000"),
                  (84, "0001"), (96, "1000"), (108, "0010"), (120, "0010"), (132, "0002"), (144, "1100"), (168, "0013"),
                  (180, "0001"), (192, "1000"), (204, "0010"), (216, "0100"), (240, "0M10"), (252, "0001"),
                  (264, "1000"), (276, "0010"), (288, "0100"), (312, "0M10"), (324, "0001"), (336, "1000"),
                  (348, "0010"), (360, "0100"), (384, "0001"), (396, "1000"), (408, "0001"), (420, "0010"),
                  (432, "0101"), (456, "0M10"), (468, "1000"), (480, "0001"), (492, "0010"), (504, "0100"),
                  (528, "0M10"), (540, "1000"), (552, "0001"), (564, "0010"), (576, "0100"), (600, "0M10"),
                  (612, "1000"), (624, "0001"), (636, "0010"), (648, "0100"), (660, "1000"), (672, "0001"),
                  (684, "1000"), (696, "0001"), (708, "0100"), (720, "0011"), (744, "01M0"), (756, "1000"),
                  (768, "0001"), (780, "0100"), (792, "0010"), (816, "01M0"), (828, "1000"), (840, "0001"),
                  (852, "0100"), (864, "0010"), (888, "01M0"), (900, "1000"), (912, "0001"), (924, "0100"),
                  (936, "0010"), (960, "1000"), (972, "0001"), (984, "1000"), (996, "0100"), (1008, "1010"),
                  (1032, "01M0"), (1044, "0001"), (1056, "1000"), (1068, "0100"), (1080, "0010"), (1104, "01M0"),
                  (1116, "0001"), (1128, "1000"), (1140, "0100"), (1152, "0010"), (1176, "01M0"), (1188, "0001"),
                  (1200, "1000"), (1212, "0100"), (1224, "0010"), (1236, "0001"), (1248, "0100"), (1260, "0001"),
                  (1272, "1000"), (1284, "0010"), (1296, "1100"), (1308, "0011"), (1320, "1100"), (1332, "0011"))
CAT_189_TO_193_FEET = (
    "G D G G D G D G G D G D G D G D G GD D G D G D D G D G D D G D G D G D "
    "G D G GD D G D G D D G D G D D G D G D G D G D GD G D G D G G D G D").split()
CAT_189_TO_193_TECH = {240: ["KS"], 312: ["KS"], 528: ["KS"], 600: ["KS"], 816: ["KS"], 888: ["KS"], 1104: ["KS"]}


@pytest.mark.parametrize("mirror", [False, True])
def test_mines_mark_kick_switches_where_crossing_over_would_swap_the_feet(mirror):
    chart = walk_then(list(mirrored_lines(CAT_188_TO_194)) if mirror else CAT_188_TO_194, BRACKET_WALK)
    _, rows, annotations = parity.analyze(chart, timing_at(154.0))
    inside = [i for i, row in enumerate(rows) if 192 <= row.row - 384 < 6 * 192]
    read = feet_of(chart, timing_at(154.0))
    assert [read[i] for i in inside] == (swapped(CAT_189_TO_193_FEET) if mirror else CAT_189_TO_193_FEET)
    assert {rows[i].row - 384: annotations[i] for i in inside if annotations[i]} == CAT_189_TO_193_TECH
    assert not any(swapped_stance(rows[i]) for i in inside)


# Measures 33 to 36 of Comin' Back (EUROCUP 2026 - HIGH, Challenge 14, 172 BPM, tagged FS+ BR+ DS+ KS+), as read by a
# player. In measures 34 and 35, the double steps the mines call for: onto the arrow the other foot stands on, at
# measure 34 beats 1.75 and 3.75, a kick switch; onto a free arrow, at measure 35 beats 1.50 and 3.50, a double step.
COMIN_BACK_33_TO_36 = ((0, "0010"), (24, "00M0"), (36, "0100"), (48, "1000"), (72, "0010"), (96, "0100"), (120, "0M00"),
                       (132, "0010"), (144, "0001"), (168, "0100"), (192, "0010"), (216, "00M0"), (228, "0100"),
                       (240, "1000"), (264, "0010"), (288, "0100"), (312, "0M00"), (324, "0010"), (336, "0001"),
                       (360, "1000"), (384, "0010"), (402, "00M0"), (408, "0100"), (420, "1000"), (432, "0001"),
                       (456, "0100"), (480, "0010"), (498, "00M0"), (504, "0001"), (516, "1000"), (528, "0100"),
                       (552, "1000"), (576, "0100"), (594, "0M00"), (600, "0010"), (612, "1000"), (624, "0001"),
                       (648, "0010"), (672, "0100"), (690, "0M00"), (696, "0001"), (708, "1000"), (720, "0010"),
                       (744, "1000"))
COMIN_BACK_34_35_FEET = "D D G D G G D G D D G D G D D G D G".split()
COMIN_BACK_34_35_TECH = {228: ["KS"], 324: ["KS"], 408: ["DS"], 504: ["DS"]}


@pytest.mark.parametrize("mirror", [False, True])
def test_a_double_step_onto_the_arrow_of_the_other_foot_is_a_kick_switch(mirror):
    chart = walk_then(list(mirrored_lines(COMIN_BACK_33_TO_36)) if mirror else COMIN_BACK_33_TO_36, BRACKET_WALK)
    _, rows, annotations = parity.analyze(chart, timing_at(172.0))
    inside = [i for i, row in enumerate(rows) if 192 <= row.row - 384 < 3 * 192]
    read = feet_of(chart, timing_at(172.0))
    assert [read[i] for i in inside] == (swapped(COMIN_BACK_34_35_FEET) if mirror else COMIN_BACK_34_35_FEET)
    assert {rows[i].row - 384: annotations[i] for i in inside if annotations[i]} == COMIN_BACK_34_35_TECH


# Measures 118 to 124 of Gargoyle Full Song (Wister MEGAPACK 2, Challenge 13, 150 BPM), as read by a player. At measure
# 119, Right, Left, Down and Up in 8ths, then Left on the quarter after them, at measure 120: a player alternates through
# the 8ths and double steps onto Left with the left foot, with more time and a shorter way than a double step from Down
# to Up in an 8th. Crossing over there instead swapped the feet for a measure. At measures 121 and 123, beat 1.50, a
# crossover after two notes of the other foot, which the game doesn't count.
GARGOYLE_118_TO_124 = ((0, "0010"), (12, "1000"), (24, "0100"), (36, "0010"), (48, "0001"), (60, "0100"), (72, "0001"),
                       (84, "1000"), (96, "0004"), (102, "0003"), (108, "0040"), (114, "0030"), (120, "0004"),
                       (126, "0003"), (132, "0040"), (138, "0030"), (144, "0400"), (150, "0300"), (156, "4000"),
                       (162, "3000"), (168, "0400"), (174, "0300"), (180, "4000"), (186, "3000"), (192, "0004"),
                       (198, "0003"), (204, "4000"), (210, "3000"), (216, "0004"), (222, "0003"), (228, "4000"),
                       (234, "3000"), (240, "0040"), (246, "0030"), (252, "0400"), (258, "0300"), (264, "0040"),
                       (270, "0030"), (276, "0400"), (282, "0300"), (288, "0002"), (300, "0003"), (312, "2000"),
                       (324, "3000"), (336, "0200"), (348, "0300"), (360, "0020"), (396, "0030"), (408, "2000"),
                       (444, "3000"), (456, "0002"), (492, "0003"), (504, "2000"), (552, "0010"), (564, "3000"),
                       (576, "0020"), (588, "0030"), (600, "0002"), (612, "0003"), (624, "0020"), (636, "0030"),
                       (648, "0200"), (660, "0300"), (672, "0002"), (684, "0003"), (696, "2000"), (708, "3000"),
                       (720, "0200"), (732, "0300"), (744, "0020"), (780, "0030"), (792, "0002"), (828, "0003"),
                       (840, "2000"), (876, "3000"), (888, "0002"), (936, "0010"), (948, "0003"), (960, "0020"),
                       (972, "0030"), (984, "2000"), (996, "3000"), (1008, "0020"), (1020, "0030"), (1032, "0200"),
                       (1044, "0300"), (1056, "2000"), (1068, "3000"), (1080, "0200"), (1092, "0300"), (1104, "0020"),
                       (1116, "0030"), (1128, "0002"), (1164, "0003"), (1176, "2000"), (1224, "0100"), (1236, "3000"),
                       (1248, "0002"), (1260, "0003"), (1272, "0020"), (1284, "0030"), (1296, "0200"), (1308, "0300"),
                       (1320, "2000"))
GARGOYLE_119_TO_123_FEET = "D G D G D G D G D G D G G D G D D G D G D G D G D G D G G D G D G D G D".split()
GARGOYLE_119_TO_123_TECH = {600: ["XO"], 984: ["XO"]}


@pytest.mark.parametrize("mirror", [False, True])
def test_a_double_step_goes_where_it_has_more_time_and_crossovers_count_after_two_notes_of_the_other_foot(mirror):
    lines = list(mirrored_lines(GARGOYLE_118_TO_124)) if mirror else GARGOYLE_118_TO_124
    chart = chart_of((row + 384, line) for row, line in lines)
    _, rows, annotations = parity.analyze(chart, TIMING_150)
    inside = [i for i, row in enumerate(rows) if 192 <= row.row - 384 < 6 * 192]
    read = feet_of(chart, TIMING_150)
    assert [read[i] for i in inside] == (swapped(GARGOYLE_119_TO_123_FEET) if mirror else GARGOYLE_119_TO_123_FEET)
    assert {rows[i].row - 384: annotations[i] for i in inside if annotations[i]} == GARGOYLE_119_TO_123_TECH
    assert not any(swapped_stance(rows[i]) for i in inside)


# Measures 11 to 13 of GOCHA GOCHA Ensemble (ITL Online 2026, Challenge 13, 150 BPM, tagged FS+), as numbered by the
# editor, from row 0 of measure 11. At measure 12, beat 3, Down four times in 16ths, then Up four times, before the
# silence of measure 13: a chain of two long runs with an open end, where jacks and footswitches both land right. The
# chart is written for footswitches, so a player alternates through all eight, as through the rest of its streams.
GOCHA_11_TO_13 = ((0, "0001"), (36, "0001"), (48, "1000"), (84, "0001"), (96, "0010"), (120, "0100"), (144, "1000"),
                  (156, "0001"), (168, "0100"), (192, "0001"), (204, "0100"), (216, "0010"), (228, "1000"),
                  (240, "0100"), (252, "0010"), (264, "0001"), (276, "1000"), (288, "0100"), (300, "0100"),
                  (312, "0100"), (324, "0100"), (336, "0010"), (348, "0010"), (360, "0010"), (372, "0010"),
                  (432, "M000"), (480, "000M"), (528, "0MM0"))
FOOTSWITCH_WALK = "L D D R U U " * 4
GOCHA_12_FEET = "D G D G D G D G D G D G D G D G".split()
GOCHA_12_TECH = {300: ["FS"], 312: ["FS"], 324: ["FS"], 348: ["FS"], 360: ["FS"], 372: ["FS"]}


@pytest.mark.parametrize("mirror", [False, True])
def test_long_runs_with_an_open_end_alternate_in_a_chart_written_for_footswitches(mirror):
    lines = list(mirrored_lines(GOCHA_11_TO_13)) if mirror else GOCHA_11_TO_13
    chart = walk_then(lines, FOOTSWITCH_WALK, shift=768)
    _, rows, annotations = parity.analyze(chart, TIMING_150)
    inside = [i for i, row in enumerate(rows) if 192 <= row.row - 768 < 2 * 192]
    read = feet_of(chart, TIMING_150)
    assert [read[i] for i in inside] == (swapped(GOCHA_12_FEET) if mirror else GOCHA_12_FEET)
    assert {rows[i].row - 768: annotations[i] for i in inside if annotations[i]} == GOCHA_12_TECH


def test_long_runs_with_an_open_end_stay_jacks_elsewhere():
    # The same passage alone says nothing of footswitches: the chain stays a sequence of jacks.
    chart = chart_of((row + 384, line) for row, line in GOCHA_11_TO_13)
    _, rows, annotations = parity.analyze(chart, TIMING_150)
    assert [rows[i].row - 384 for i, tech in enumerate(annotations) if "JA" in tech] == [300, 312, 324, 348, 360, 372]



# Measures 25 to 61 of TECHNOPHOBIA (ITL Online 2026 Unlocks, Challenge 12, FS+ XO GH SS-, 152 BPM), as numbered by the
# editor, at their rows in the chart: alone, they read as in the whole chart. Two passages a player checked, note by
# note. Measures 48 to 61 are dense with technique: crossovers, sideswitches, footswitches and hold switches. Measures
# 25 to 37 have, from measure 34, Down or Up held under pairs of 16ths: three hold switches per hold, the mines on Left
# and Right at each step back telling the free foot to leave its arrow for the hold. In measures 34 and 36, the third
# pair was a bracket tap, the foot keeping Down to have its toe hand Right to its heel on the hold's tail row, where the
# engine sees no jack, and in measure 36 the Right after it a sideswitch, with crossovers into measure 37.
TECHNOPHOBIA_25_TO_61 = (
    "0010 0000 M000 0000 0010 0000 0001 0000 0100 0000 00M0 0000 0100 0000 1000 0000 0100 0000 0010 0000 0001 0000 0010 0000 2000 0000 0000 3000 0010 0000 0001 0000",  # 25
    "1000 0000 0000 0000 0001 0000 1000 0000 0010 0000 0100 0000 0001 0000 0100 0000 2000 0000 0000 3000 0100 0000 0001 0000 0100 0000 0100 0000 1000 0000 0000 0000",  # 26
    "0010 0000 0000 0000 1000 0000 0001 0000 0010 0000 0100 0000 1000 0000 0100 0000 0002 0000 0000 0003 0100 0000 1000 0000 0100 0000 0100 0000 0010 0000 0000 0000",  # 27
    "0001 MM00 0001 0000 0100 00MM 0100 0000 1000 0000 0010 0100 0010 1000 0001 0000",  # 28
    "0100 0000 0001 0010 0001 0000 0100 0010 1000 0000 0100 0010 0001 0000 0100 0000",  # 29
    "0001 0000 0000 0000 1000 0000 0001 0000 0010 0000 0100 0000 1000 0000 0100 0000 0002 0000 0000 0003 0100 0000 1000 0000 0100 0000 0100 0000 0001 0000 0000 0000",  # 30
    "0010 0000 0000 0000 0001 0000 1000 0000 0010 0000 0100 0000 0001 0000 0010 0000 2000 0000 0000 3000 0010 0000 0001 0000 0010 0000 0010 0000 0100 0000 0000 0000",  # 31
    "1000 00MM 1000 0000 0010 MM00 0010 0000 0001 0000 0100 0010 0100 0001 1000 0000",  # 32
    "0010 0M00 0010 0001 0100 00M0 0100 1000 0100 0100 0010 0100 0001 0000 0040 0030",  # 33
    "0200 0000 1000 0001 M000 0000 0001 1000 000M 0000 1000 0001 M000 0000 0301 1000",  # 34
    "0020 0000 1000 0001 M000 0000 0001 1000 000M 0000 1000 0001 M000 0000 0031 1000",  # 35
    "0200 0000 1000 0001 M000 0000 0001 1000 000M 0000 1000 0001 M000 0000 0301 1000",  # 36
    "0020 0000 0000 0030 0100 0000 0000 0000 0020 0000 0000 0030 1000 0000 0000 0000 0020 0000 0000 0030 0100 0000 0000 0000 0MM0 0000 0000 0000 0000 0000 0000 0000",  # 37
    "1000 0001 0100 0010 1000 0100 0010 0000",  # 38
    "0001 1000 0100 0010 0001 0100 0010 0000",  # 39
    "1000 0000 0000 0000 0010 0000 0000 0000 0100 0000 0000 0000 0010 0000 0000 0000 1000 0000 0000 0000 0001 0000 0000 0000 0020 0000 0000 0030 0100 0000 0000 0000",  # 40
    "0020 0000 0000 0030 0000 0000 0000 0000 0020 0000 0000 0030 0000 0000 0000 0000 0020 0000 0000 0030 0000 0000 0000 0000 1002 0000 0000 0000 0000 0000 0000 0003",  # 41
    "0010 000M 0010 0000 1000 0001 0100 0010 0100 M000 0100 0000 1000 0001 0010 0100",  # 42
    "0010 M000 0010 0000 1000 0001 0100 0010 0100 M000 0100 0000 0010 0001 0400 0300",  # 43
    "0010 M000 0010 0000 0001 1000 0100 0010 0100 000M 0100 0000 0001 1000 0010 0100",  # 44
    "0010 000M 0010 0000 0001 1000 0100 0010 0100 000M 0100 0000 0010 1000 0400 0300",  # 45
    "0010 000M 0010 0000 0100 0001 1000 0010 0100 000M 0100 0000 0010 0001 1000 0100",  # 46
    "0010 000M 0010 0000 0100 0001 1000 0010 0100 000M 0100 0000 0010 0001 0400 0300",  # 47
    "0020 0000 0130 0001 0020 0000 0130 1000 0002 0000 0103 0010 2000 0000 3001 0100",  # 48
    "2000 0000 3200 0000 0320 0000 2030 3200",  # 49
    "0301 M000 0001 0010 0M00 0010 1000 0000 0001 1000 0100 0000 1000 0000 0001 0100",  # 50
    "1000 000M 1000 0010 0M00 0010 0001 0000 1000 0001 0100 0000 0001 0000 0010 0000",  # 51
    "1000 0M0M 1000 0000 0100 M0M0 0100 0000 0001 0000 0010 0100 0010 0001 1000 0000",  # 52
    "0100 0000 1000 0010 1000 0000 0100 0010 0001 0000 0100 0010 1000 0000 0400 0300",  # 53
    "1000 0001 0100 0100 1000 0001 0010 0010 1000 0001 0100 0100 1000 0001 0010 0010",  # 54
    "1000 0100 0010 0010 1000 0001 0010 0010 1000 0010 0100 0100 1000 0001 0100 0100",  # 55
    "0010 0001 0100 0100 1000 0010 0100 0100 0010 0001 0100 0100 1000 0010 0100 0100",  # 56
    "1000 0000 0010 0000 0100 0000 0010 0000 1000 0000 0100 0000 0010 0000 0100 0000 1000 0000 0010 0000 0100 0000 0001 0000 0020 0000 0000 0030 0001 0000 1000 0000",  # 57
    "0020 0000 1000 0100 M000 0000 0001 0100 000M 0000 1000 0100 M000 0000 0031 1000",  # 58
    "0200 0000 1000 0010 M000 0000 0001 0010 000M 0000 1000 0010 M000 0000 0301 1000",  # 59
    "0020 0000 1000 0100 M000 0000 0001 0100 000M 0000 1000 0100 M000 0000 0031 1000",  # 60
    "0200 0000 0000 0000 1000 0000 0010 0000 M000 0000 0000 0000 0001 0000 0010 0000 000M 0000 0000 0000 1000 0000 0010 0000 M000 0000 0000 0000 0302 0000 0000 0003",  # 61
)
# For each passage, first and last measure: the feet of each measure, G or D on each note, the labels by (measure,
# beat), and the steps back of the hold switches by (measure, beat).
TECHNOPHOBIA_REFERENCE = {
    (25, 37): (
        ("D G D G D G D G D G D G D", "G D G D G D G D G D G D G", "D G D G D G D G D G D G D", "G D G D G D G D G D",
         "G D G D G D G D G D G", "D G D G D G D G D G D G D", "G D G D G D G D G D G D G", "D G D G D G D G D G",
         "D G D G D G D G D G D G", "D G D D G G D D G", "D G D D G G D D G", "D G D D G G D D G", "D G D G D G"),
        {(25, 1.5): ["FS"], (25, 2.5): ["FS"], (25, 4.0): ["XO"], (26, 3.0): ["XO"], (26, 4.25): ["FS"],
         (27, 3.0): ["XO"], (27, 4.25): ["FS"], (28, 1.0): ["XO"], (28, 1.5): ["SS"], (28, 2.5): ["FS"],
         (30, 3.0): ["XO"], (30, 4.25): ["FS"], (31, 3.0): ["XO"], (31, 4.25): ["FS"], (32, 1.0): ["XO"],
         (32, 1.5): ["SS"], (32, 2.5): ["FS"], (33, 1.5): ["FS"], (33, 2.5): ["FS"], (33, 3.25): ["FS"]},
        [(m, beat) for m in (34, 35, 36) for beat in (2.0, 3.0, 4.0)]),
    (48, 61): (
        ("D G D G D G D G D G D G", "D G D G D", "G D G D G D G D G D G", "D G D G D G D G D G", "D G D G D G D G D G",
         "D G D G D G D G D G D", "G D G D G D G D G D G D G D G D", "G D G D G D G D G D G D G D G D",
         "G D G D G D G D G D G D G D G D", "G D G D G D G D G D G D G D G", "D G D D G G D D G", "D G D D G G D D G",
         "D G D D G G D D G", "D G D D G G D D"),
        {(49, 1.0): ["XO"], (50, 1.0): ["XO"], (50, 1.5): ["SS"], (50, 2.25): ["FS"], (51, 1.0): ["XO"],
         (51, 1.5): ["SS"], (51, 2.25): ["FS"], (52, 1.0): ["XO"], (52, 1.5): ["SS"], (52, 2.5): ["FS"],
         **{(m, beat): ["FS"] for m in (54, 55, 56) for beat in (1.75, 2.75, 3.75, 4.75)}},
        [(m, beat) for m in (58, 59, 60, 61) for beat in (2.0, 3.0, 4.0)]),
}


def measure_and_beat(row: int) -> tuple[int, float]:
    """A chart row as the editor numbers it: (measure from 1, beat from 1)."""
    return row // 192 + 1, (row % 192) / 48 + 1


@pytest.mark.parametrize("mirror", [False, True])
@pytest.mark.parametrize("first, last", list(TECHNOPHOBIA_REFERENCE))
def test_the_reference_passages_of_technophobia(first, last, mirror):
    lines = measure_lines(TECHNOPHOBIA_25_TO_61, 24 * 192)
    _, rows, annotations = parity.analyze(chart_of(mirrored_lines(lines) if mirror else lines), TIMING_152)
    feet, tech, steps_back = TECHNOPHOBIA_REFERENCE[first, last]
    inside = [i for i, row in enumerate(rows) if first <= measure_and_beat(row.row)[0] <= last]
    read: dict[int, list[str]] = {}
    for i in inside:
        hit = {rows[i].columns[c] in (parity.LEFT_HEEL, parity.LEFT_TOE)
               for c in range(4) if rows[i].note_mask & (1 << c)}
        read.setdefault(measure_and_beat(rows[i].row)[0], []).append(
            "".join(name for name, is_left in (("G", True), ("D", False)) if is_left in hit))
    turn = swapped if mirror else (lambda f: f)
    assert {m: " ".join(turn(f)) for m, f in read.items()} == dict(zip(range(first, last + 1), feet))
    assert {measure_and_beat(rows[i].row): annotations[i] for i in inside if annotations[i]} == tech
    assert [measure_and_beat(rows[i].ghost_row) for i in inside if "HS" in rows[i].ghost_tech] == steps_back
    assert all(rows[i].ghost_tech == ["HS"] for i in inside if rows[i].ghost_tech)

# Measures 18 to 30 of Funk Factory (In The Groove 2, Expert 9, 130 BPM), as read by a player, from row 0 of measure 18.
# Short holds in 8ths and dotted 8ths, each over a single note of the other foot: the feet take turns on them as on taps,
# crossing over where the turns bring them. At measure 19 beat 2.50, Left is the left foot's. At measure 20, the left foot
# crosses to its hold of Right, the right one goes from Up to its hold of Left, the left foot presses Right again and the
# right one goes back to Up. At measure 21 beat 3.50, the left foot crosses to Right; at measure 27 beat 2.50, Up is the
# right foot's; from measure 28 beat 2.50 to measure 29 beat 2.50, the whole sequence is crossed. The engine forgives a
# double step after a hold: the search double stepped where the foot that held it had its turn again, crossed over on a
# slow note to avoid crossing later, or had the other foot take a hold to hide the double step.
FUNK_FACTORY_18_TO_30 = (
    "1000 0000 0000 0000 0200 0000 0020 0300 0000 0000 2000 0030 0020 3000 0000 0000 2000 0030 0000 0000 0020 3000 0000 0000 0200 0030 0000 0000 0020 0300 0000 0000",  # 18
    "0001 0030 0000 0000 0000 0000 0000 0000 0000 0000 0000 0000 1000 0000 0000 0000 0000 0000 0000 0000 0000 0000 0000 0000 0000 0000 1000 0000 0020 0000 0000 0000",  # 19
    "0002 0000 0000 0030 0000 0000 2000 0000 0000 0003 0000 0000 0002 3000 0000 0000 0020 0003 0200 0030 0000 0000 0000 0000 0001 0000 0300 0000 1000 0000 0000 0000",  # 20
    "0200 0000 0000 0000 0000 0000 0020 0000 0300 0000 0000 0000 0230 0000 0320 0000 0200 0000 0030 0000 0302 0000 0200 0000 0003 0000 0000 0000 0020 0000 0300 0000",  # 21
    "0001 0030 0000 0000 0000 0000 0020 0000 0002 0000 0030 0000 0020 0000 0003 0000 0200 0000 0030 0000 0020 0000 0300 0000 0200 0000 0030 0000 0002 0000 0300 0000",  # 22
    "0200 0000 0003 0000 0000 0000 0000 0000 0002 0000 0300 0000 2000 0000 0003 0000 0000 0000 0000 0000 0020 0000 0000 0000 3000 0000 0000 0000 0001 0000 0000 0000",  # 23
    "0030 0000 0000 0000 0200 0000 0000 0000 0000 0000 0000 0000 0020 0000 0300 0000 1000 0000 0030 0000 0200 0000 0000 0000 0020 0000 0300 0000 2000 0000 0030 0000",  # 24
    "0020 0000 3000 0000 0200 0030 2000 0300 0000 0000 0020 3000 0002 0000 0030 0000 0020 0000 0003 0000 1030 0000 0000 0000 0001 0000 0000 0000 0000 0000 0000 0000",  # 25
    "1000 0000 0000 0000 0020 0000 0002 0000 0000 0000 0030 0000 0020 0003 1000 0030 0200 0000 0000 0000 0020 0000 0300 0000 0200 0000 0030 0000 0002 0000 0300 0000",  # 26
    "0200 0000 0000 0000 0003 0000 1000 0000 0000 0000 0300 0000 0020 0000 0000 0000 0002 0000 0030 0000 0020 0003 1000 0000 0030 0000 0000 0000 0000 0000 0000 0000",  # 27
    "1000 0000 0000 0000 0000 0000 0020 0000 0000 0000 0000 0000 0032 0000 0023 0000 0002 0000 0030 0000 0020 0000 0003 0000 0200 0000 0030 0000 2300 0000 3200 0000",  # 28
    "2000 0000 0000 0000 0300 0000 0200 0000 0000 0000 3000 0000 0020 0000 0300 0000 1030 0000 0000 0000 0020 0000 0000 0000 0002 0000 0030 0000 2000 0000 0003 0000",  # 29
    "0200 0000 3000 0000 0000 0000 0320 0000 0200 0000 0030 0000 0001 0000 0300 0000 0020 0000 0200 0000 0000 0000 0030 0000 0020 0000 0300 0000 0001 0000 0030 0000",  # 30
)
FUNK_FACTORY_19_TO_29_FEET = {19: "D G G D", 20: "G D G D G D G", 21: "D G D G D G D G", 22: "D G D G D G D G",
                              23: "D G D G D", 24: "G D G D G D", 25: "G D G D G D G D", 26: "G D G D G D G D G",
                              27: "D G D G D G", 28: "G D G D G D G D G", 29: "D G D G D G D"}
FUNK_FACTORY_CROSSOVERS = [(20, 1.0), (20, 1.75), (21, 3.5), (22, 4.5), (23, 2.5), (27, 3.0), (28, 2.5), (28, 4.5)]


@pytest.mark.parametrize("mirror", [False, True])
def test_short_holds_over_a_single_note_take_turns_rather_than_double_step(mirror):
    lines = measure_lines(FUNK_FACTORY_18_TO_30, 17 * 192)
    chart = chart_of(mirrored_lines(lines) if mirror else lines)
    _, rows, annotations = parity.analyze(chart, timing_at(130.0))
    inside = [i for i, row in enumerate(rows) if 19 <= measure_and_beat(row.row)[0] <= 29]
    read = feet_of(chart, timing_at(130.0))
    by_measure: dict[int, list[str]] = {}
    for i in inside:
        by_measure.setdefault(measure_and_beat(rows[i].row)[0], []).append(read[i])
    turn = swapped if mirror else (lambda f: f)
    assert {m: " ".join(turn(f)) for m, f in by_measure.items()} == FUNK_FACTORY_19_TO_29_FEET
    tech = {measure_and_beat(rows[i].row): annotations[i] for i in inside if annotations[i]}
    assert all(tech.get(place) == ["XO"] for place in FUNK_FACTORY_CROSSOVERS)
    assert not any("DS" in names or "KS" in names for names in tech.values())


def test_the_double_step_profile_still_double_steps_after_short_holds():
    chart = chart_of(measure_lines(FUNK_FACTORY_18_TO_30, 17 * 192))
    _, rows, annotations = parity.analyze(chart, timing_at(130.0), profile=parity.DoubleStepProfile())
    inside = [i for i, row in enumerate(rows) if 19 <= measure_and_beat(row.row)[0] <= 29]
    assert not any("XO" in annotations[i] for i in inside)
    assert sum("DS" in annotations[i] for i in inside) >= 4


def test_after_a_short_hold_quarter_notes_by_the_same_foot_do_not_cross_over():
    # Measures 27 to 29 of Toxicity (YASD Worldtour pack, Easy 2, 80 BPM): Right held by the right foot while the left
    # one plays Up, then Left on the next quarter. The left foot walks on to Left; the right one doesn't cross the pad.
    chart = chart_of(((0, "1001"), (48, "0001"), (96, "1000"), (144, "0100"), (192, "0020"), (240, "0100"),
                      (288, "0032"), (336, "0010"), (360, "0003"), (384, "1000"), (432, "1000"), (480, "0001"),
                      (528, "0001")))
    counts, _, _ = parity.analyze(chart, timing_at(80.0))
    assert feet_of(chart, timing_at(80.0)) == "GD D G D G D D G G G D D".split()
    assert counts["crossovers"] == 0



# Measures 33 to 52 of Godspeed (ITL Online 2026 Unlocks, Challenge 12 FX BT+, 139 BPM), a chart written for brackets,
# from row 0. Measures 47, 49 and 51 start a hold in a bracket, then play two pairs under it on the bracket's other
# arrow, as read by a player: at m47, Right held by the right heel, Left, then Up with the right toe (BT), Down, Up
# (BT), Down, Up as the hold ends. The feet simply take turns: no hold switch, kick switch or double step. At m49, Up
# held by the left toe: the toe keeps it and the heel taps Left beside it. Read as hold switches, the pairs made the
# left foot play Up twice in kick switches, and the right foot cross over to Left (DS and XO, then HS and XO for a
# player who avoids double steps, the jump at m49 read as a plain one).
GODSPEED_33_TO_52 = (
    "0102 0000 1000 0000 0100 0000 1010 0000 0100 0000 1000 0000 0M10 1000 0010 1000",  # 33
    "0010 0000 0100 0000 0010 0000 1000 0000 01M0 0000 1003 0000 0001 0000 0010 0100",  # 34
    "2010 0000 0001 0000 0010 0000 0101 0000 0010 0000 0001 0000 01M0 0001 0100 0001",  # 35
    "0100 0000 3010 0000 2100 0000 0001 0100 0001 0000 0100 0000 3001 0100 0010 0100",  # 36
    "0012 1000 0010 0000 1000 0000 0010 0000 1000 0000 0010 0000 1000 0010 1000 0000",  # 37
    "0010 0000 1000 0000 0010 0000 1000 0000 01M0 1000 0100 0000 1000 0000 0100 0000",  # 38
    "1000 0000 0100 0000 1000 0100 1000 0000 0100 0000 1000 0000 0100 0000 1000 0000",  # 39
    "0100 1000 0100 0000 1000 0000 0100 0000 1000 0000 0100 0000 1003 0000 0010 0000",  # 40
    "2100 0001 0100 0000 0001 0000 0100 0000 0001 0000 0100 0000 0001 0100 0001 0000",  # 41
    "0100 0000 0001 0000 0100 0000 0001 0000 0M10 0001 0010 0000 0002 0000 3003 0000",  # 42
    "2000 0000 0000 3200 0000 0000 0320 0000",  # 43
    "0000 0000 0030 0200",  # 44
    "2310 0000 0000 0000 0001 0000 0000 0000 0001 0000 3010 0000 0001 1000 0001 0010",  # 45
    "0100 0000 0010 0000 0001 0000 1000 0001 0000 0001 0100 0000 0010 1000 0010 0100",  # 46
    "0012 0000 1000 0000 0010 0000 0100 0010 0000 0100 0013 0000 1000 0001 1000 0010",  # 47
    "0100 0000 0010 0000 1000 0000 0001 1000 0000 1000 0100 0000 0010 0001 1000 0100",  # 48
    "1020 0000 0001 0000 1000 0000 0100 1000 0000 0100 1030 0000 0001 1000 0001 0010",  # 49
    "0100 0000 0010 0000 0001 0000 1000 0001 0000 0001 0100 0000 0010 1000 0010 0100",  # 50
    "0021 0000 1000 0000 0001 0000 0100 0001 0000 0100 0031 0000 1000 0001 1000 0010",  # 51
    "0100 0000 0010 0000 1000 0000 0001 1000 0001 1000 0100 0000 0010 0001 0010 0100",  # 52
)
TIMING_139 = simfile.Timing(offset=0.0, bpms=[(0.0, 139.0)])
# For each of those measures, from beat 1 to the end of the hold on beat 3.50: the feet and the labels by beat.
GODSPEED_HELD_BRACKETS = {
    47: ("D G D G D G D", {1.0: ["BR"], 2.0: ["BT"], 2.75: ["BT"]}),
    49: ("G D G D G D G", {1.0: ["BR"], 2.0: ["BT"], 2.75: ["BT"]}),
    51: ("D G D G D G D", {1.0: ["BR"], 2.0: ["BT"], 2.75: ["BT"]}),
}


@pytest.mark.parametrize("profile", [None, parity.DoubleStepProfile()])
@pytest.mark.parametrize("mirror", [False, True])
def test_a_hold_started_in_a_bracket_keeps_its_foot_under_pairs_on_the_other_arrow(mirror, profile):
    lines = measure_lines(GODSPEED_33_TO_52, 32 * 192)
    _, rows, annotations = parity.analyze(chart_of(mirrored_lines(lines) if mirror else lines), TIMING_139,
                                          profile=profile)
    assert rows[0].bracket_style
    turn = swapped if mirror else (lambda f: f)
    for measure, (feet, tech) in GODSPEED_HELD_BRACKETS.items():
        inside = [i for i, row in enumerate(rows)
                  if measure_and_beat(row.row)[0] == measure and measure_and_beat(row.row)[1] <= 3.5]
        read = []
        for i in inside:
            hit = {rows[i].columns[c] in (parity.LEFT_HEEL, parity.LEFT_TOE)
                   for c in range(4) if rows[i].note_mask & (1 << c)}
            read.append("".join(name for name, is_left in (("G", True), ("D", False)) if is_left in hit))
        assert read == turn(feet.split()), measure
        assert {measure_and_beat(rows[i].row)[1]: annotations[i] for i in inside if annotations[i]} == tech, measure
        assert not any(rows[i].ghost_tech for i in inside), measure


# Measures 17 to 24 of the same chart, followed by measures 33 to 52 so that the excerpt reads as a chart written for
# brackets, as the whole chart does: alone, it doesn't. At measure 19, Left held from a bracket with Up, then Right, Down, Right, Down,
# Right, Down, and Up on the hold's tail row (3.50). As read by a player: the left foot taps every Down beside its hold
# (BT), the right one plays Right and the Up at 3.50, the feet taking turns on through the Left at 4.00. The search had
# the right foot kick switch onto the Down at 3.25, the left toe then on Up and the left heel on Left, a double step.
GODSPEED_17_TO_24 = (
    "0102 0000 1000 0000 0M10 0000 1000 0010 1000 0010 0103 0000 0001 1000 0001 0010",  # 17
    "0100 0000 1000 0000 0001 0000 0100 0010 1000 0000 1000 0100 0010 0100 1000 0100",  # 18
    "2010 0000 0001 0000 01M0 0000 0001 0100 0001 0100 3010 0000 1000 0100 1000 0100",  # 19
    "0010 0000 0001 0000 1000 0100 1000 0000 0001 0000 0100 0010 0100 0000 0010 0100",  # 20
    "0012 0000 1000 0000 01M0 0000 1000 0100 1000 0100 1000 0000 0M10 1000 0010 1000",  # 21
    "0010 0000 1003 0000 0001 0000 0010 0100 1000 0000 0010 0000 0100 0000 0010 0000",  # 22
    "2100 0000 0001 0000 0M10 0000 0001 0010 0001 0010 0001 0000 01M0 0001 0100 0001",  # 23
    "0100 0000 3001 0000 1000 0000 0100 0010 0001 0000 0010 0000 0100 0000 0010 0000",  # 24
)
GODSPEED_19_FEET = "G D G D G D G D G D G D".split()  # beats 1 to 4.75; the bracket at 1.00 is the left foot's
GODSPEED_19_TECH = {1.0: ["BR"], 2.0: ["BT"], 2.75: ["BT"], 3.25: ["BT"]}


@pytest.mark.parametrize("profile", [None, parity.DoubleStepProfile()])
@pytest.mark.parametrize("mirror", [False, True])
def test_notes_beside_a_hold_taking_turns_with_others_are_the_holding_foot_s(mirror, profile):
    lines = measure_lines(GODSPEED_17_TO_24 + GODSPEED_33_TO_52, 16 * 192)
    _, rows, annotations = parity.analyze(chart_of(mirrored_lines(lines) if mirror else lines), TIMING_139,
                                          profile=profile)
    assert rows[0].bracket_style
    inside = [i for i, row in enumerate(rows) if measure_and_beat(row.row)[0] == 19]
    read = []
    for i in inside:
        hit = {rows[i].columns[c] in (parity.LEFT_HEEL, parity.LEFT_TOE)
               for c in range(4) if rows[i].note_mask & (1 << c)}
        read.append("".join(name for name, is_left in (("G", True), ("D", False)) if is_left in hit))
    assert read == (swapped(GODSPEED_19_FEET) if mirror else GODSPEED_19_FEET)
    assert {measure_and_beat(rows[i].row)[1]: annotations[i] for i in inside if annotations[i]} == GODSPEED_19_TECH


# Measures 13 and 14 of Red Hot Chili Samba (ITL Online 2025 Unlocks, Challenge 12 ATB, 128 BPM), after a walk in
# brackets, as read by a player at measure 14 (from row 384). Left held from 13 4.75 by the left foot, Right, Down, Up,
# Down, then Up on the row where the hold ends: the left foot taps both Downs beside its hold (BT), the right one plays
# Right, Up and that Up, a jack, not the left foot from Down to Up in a 16th. Then Down held by the left foot, Up by the
# right one, and the two Lefts tapped by the left foot beside its hold (BT), a jack of that part.
RED_HOT_CHILI_SAMBA_13_TO_14 = ((0, "0200"), (24, "0010"), (36, "0001"), (48, "0010"), (60, "0001"), (72, "1300"),
                                (84, "0010"), (96, "1000"), (108, "0001"), (132, "1000"), (156, "0100"), (180, "2000"),
                                (192, "0001"), (216, "0100"), (228, "0010"), (240, "0100"), (252, "3010"),
                                (264, "0200"), (276, "0010"), (300, "1000"), (324, "1000"), (336, "0301"),
                                (360, "0001"), (372, "1000"))
RED_HOT_CHILI_SAMBA_14_FEET = "D G D G D G D G G D D G".split()
RED_HOT_CHILI_SAMBA_14_TECH = {1.5: ["BT"], 2.0: ["BT"], 3.25: ["BT"], 3.75: ["BT"]}


@pytest.mark.parametrize("mirror", [False, True])
def test_the_row_where_a_hold_ends_after_its_foot_s_turn_beside_it_is_the_free_foot_s(mirror):
    lines = mirrored_lines(RED_HOT_CHILI_SAMBA_13_TO_14) if mirror else RED_HOT_CHILI_SAMBA_13_TO_14
    _, rows, annotations = parity.analyze(walk_then(lines, BRACKET_WALK), TIMING_128)
    assert rows[0].bracket_style
    inside = [i for i, row in enumerate(rows) if 384 + 192 <= row.row < 384 + 384]
    read = []
    for i in inside:
        hit = {rows[i].columns[c] in (parity.LEFT_HEEL, parity.LEFT_TOE)
               for c in range(4) if rows[i].note_mask & (1 << c)}
        read.append("".join(name for name, is_left in (("G", True), ("D", False)) if is_left in hit))
    assert read == (swapped(RED_HOT_CHILI_SAMBA_14_FEET) if mirror else RED_HOT_CHILI_SAMBA_14_FEET)
    assert {measure_and_beat(rows[i].row - 384)[1]: annotations[i] for i in inside
            if annotations[i]} == RED_HOT_CHILI_SAMBA_14_TECH


def reading_from(rows, annotations, start: int, end: int, shift: int = 384) -> list[tuple[int, str, list[str]]]:
    """(row from ``shift``, feet on arrows, labels) of the rows from ``start`` to ``end``, rows counted from ``shift``."""
    return [(row.row - shift, feet_on_arrows(row), tech) for row, tech in zip(rows, annotations)
            if start <= row.row - shift < end]


def mirrored_reading(reading):
    """The same reading on the mirrored chart: arrows Left and Right swapped, and the feet."""
    swap = str.maketrans("GD", "DG")
    return [(row, (feet[3] + feet[1:3] + feet[0]).translate(swap), tech) for row, feet, tech in reading]


# Measures 154 to 158 of Black Dragon (Custom, Challenge 13, 173 BPM), after a walk in brackets, as read by a player at
# measures 156 and 157 (from row 384). Right held by the right foot from a bracket with Up, quarter notes under it: the
# left foot plays Down, Left, Down, Down (a jack), the right toe on Up taps Up beside its hold (BT), the left foot Down
# and Left. The right foot never goes from Up and Right to Down and Right without letting go of its hold.
BLACK_DRAGON_154_TO_158 = ((0, "0011"), (24, "0100"), (48, "1000"), (72, "1010"), (96, "0100"), (120, "0001"),
                           (144, "0011"), (168, "0100"), (192, "0110"), (216, "1000"), (240, "0100"), (264, "0010"),
                           (288, "0011"), (304, "0100"), (320, "1000"), (336, "0011"), (352, "1000"), (368, "0100"),
                           (384, "2001"), (480, "0200"), (552, "0300"), (576, "0002"), (648, "0003"), (672, "0200"),
                           (744, "3300"), (768, "0012"), (816, "0100"), (864, "1000"), (912, "0100"), (936, "0100"),
                           (960, "0010"), (1008, "0100"), (1056, "1000"), (1080, "0100"), (1104, "0010"),
                           (1128, "0003"), (1152, "1020"), (1248, "0200"), (1320, "0300"))
BLACK_DRAGON_156 = [(768, "..DD", ["BR"]), (816, ".G..", []), (864, "G...", []), (912, ".G..", []),
                    (936, ".G..", ["JA"]), (960, "..D.", ["BT"]), (1008, ".G..", []), (1056, "G...", [])]
TIMING_173 = simfile.Timing(offset=0.0, bpms=[(0.0, 173.002)])


@pytest.mark.parametrize("mirror", [False, True])
def test_a_foot_holding_a_side_arrow_doesn_t_swing_from_up_to_down_when_the_free_foot_has_time(mirror):
    lines = mirrored_lines(BLACK_DRAGON_154_TO_158) if mirror else BLACK_DRAGON_154_TO_158
    _, rows, annotations = parity.analyze(walk_then(lines, BRACKET_WALK), TIMING_173)
    assert rows[0].bracket_style
    expected = mirrored_reading(BLACK_DRAGON_156) if mirror else BLACK_DRAGON_156
    assert reading_from(rows, annotations, 768, 1080) == expected


# Measures 100 to 107 of ENDYMION (DDR Ace, Hard 18, 440 BPM), after a walk in brackets, as read by a player at
# measures 101 to 103 and 105 to 106 (from row 384). [D R] with Down held by the left foot, Right three times with the
# right foot, Left three times with the left foot beside its hold (BT), Right three times. Then [U R] a plain jump, Up
# held by the left foot, Right twice, and Left three times beside it, the last one where the hold ends (no BT there).
ENDYMION_100_TO_107 = ((0, "1000"), (32, "0100"), (64, "0001"), (96, "0100"), (112, "1000"), (128, "0100"),
                       (144, "1000"), (156, "0100"), (168, "0010"), (180, "0001"), (192, "0201"), (264, "0001"),
                       (336, "0001"), (384, "1000"), (456, "1000"), (528, "1000"), (576, "0001"), (648, "0001"),
                       (720, "0301"), (768, "1000"), (816, "0100"), (864, "0010"), (888, "0001"), (912, "0010"),
                       (960, "0021"), (1032, "0001"), (1104, "0001"), (1152, "1000"), (1224, "1000"), (1296, "1030"),
                       (1344, "0001"), (1368, "0010"), (1392, "0001"), (1416, "0010"), (1440, "0001"), (1488, "1000"))
ENDYMION_101 = [(192, ".G.D", []), (264, "...D", []), (336, "...D", []), (384, "G...", ["BT"]), (456, "G...", ["BT"]),
                (528, "G...", ["BT"]), (576, "...D", []), (648, "...D", []), (720, "...D", [])]
ENDYMION_105 = [(960, "..GD", []), (1032, "...D", []), (1104, "...D", []), (1152, "G...", ["BT"]),
                (1224, "G...", ["BT"]), (1296, "G...", [])]
TIMING_440 = simfile.Timing(offset=0.0, bpms=[(0.0, 440.0)])


@pytest.mark.parametrize("mirror", [False, True])
def test_a_foot_holding_up_or_down_taps_a_side_arrow_beside_it_in_a_jack(mirror):
    lines = mirrored_lines(ENDYMION_100_TO_107) if mirror else ENDYMION_100_TO_107
    _, rows, annotations = parity.analyze(walk_then(lines, BRACKET_WALK), TIMING_440)
    assert rows[0].bracket_style
    for first, last, expected in ((192, 768, ENDYMION_101), (960, 1344, ENDYMION_105)):
        assert reading_from(rows, annotations, first, last) == (mirrored_reading(expected) if mirror else expected)


# Measures 3 to 4 of Mermaid Island (Tachyon Alpha, Easy 16, 120 BPM), after a walk in brackets, as read by a player
# (from row 384). Left, Down rolled and Right held by the right foot in a bracket: it taps Down in 8ths. Left held and
# Up rolled by the left foot in a bracket at 2.75: two rolls, the feet take turns in 16ths. Left rolled by the left foot
# at measure 4 (a double step), the right foot takes Up a 16th later in a bracket with Right, then 16ths on, and Down
# held and Right rolled by the right foot from 2.75. Taps: (row, arrow, foot, labels).
MERMAID_ISLAND_3_TO_4 = ((0, "1402"), (84, "2040"), (180, "3300"), (192, "4M00"), (216, "0M00"), (240, "0M00"),
                         (264, "0033"), (276, "02M4"), (348, "0003"), (360, "3000"), (384, "0301"), (396, "1100"),
                         (408, "1100"))
MERMAID_ISLAND_3_FEET = [(0, "GD.D", ["BR"]), (84, "G.G.", ["BR"]), (192, "G...", ["BT", "DS"]),
                         (276, ".D.D", ["BR"])]
MERMAID_ISLAND_3_TAPS = [(24, 1, "D", []), (48, 1, "D", []), (72, 1, "D", []), (96, 1, "D", []), (108, 2, "G", []),
                         (120, 1, "D", []), (132, 2, "G", []), (144, 1, "D", []), (156, 2, "G", []), (168, 1, "D", []),
                         (180, 2, "G", []), (204, 2, "D", ["FS"]), (216, 0, "G", []), (228, 2, "D", []),
                         (240, 0, "G", []), (252, 2, "D", []), (264, 0, "G", []), (288, 0, "G", []), (300, 3, "D", []),
                         (312, 0, "G", []), (324, 3, "D", []), (336, 0, "G", [])]


@pytest.mark.parametrize("mirror", [False, True])
def test_rolls_one_per_foot_take_turns_in_16ths_through_new_rolls_and_holds(mirror):
    lines = mirrored_lines(MERMAID_ISLAND_3_TO_4) if mirror else MERMAID_ISLAND_3_TO_4
    _, rows, annotations = parity.analyze(walk_then(lines, BRACKET_WALK), simfile.Timing(offset=0.0, bpms=[(0.0, 119.92)]))
    assert reading_from(rows, annotations, 0, 384) == (
        mirrored_reading(MERMAID_ISLAND_3_FEET) if mirror else MERMAID_ISLAND_3_FEET)
    taps = [(at - 384, column, "G" if parity._is_left(part) else "D", tech)
            for row in rows for at, column, part, tech in sorted(row.roll_ghosts) if 0 <= at - 384 < 384]
    if mirror:
        taps = [(at, {0: 3, 3: 0}.get(column, column), {"G": "D", "D": "G"}[foot], tech)
                for at, column, foot, tech in taps]
    assert taps == MERMAID_ISLAND_3_TAPS


# Measures 77 to 79 of Matt Silver (Jorts Remix) (High Chance of Stamtech, Easy 10, 146 BPM), after a walk in brackets,
# as read by a player at measure 78. 8ths under Right held by the right heel from measure 77: the right toe taps Up, the
# left foot Down, the right toe Down (BT and FS), the left foot Left, the right toe Up. The feet take turns all along,
# where the free foot playing Up would double step twice: the holding foot swings from Up to Down at its turns.
MATT_SILVER_77_TO_79 = ((0, "0100"), (12, "00M0"), (24, "0100"), (48, "0001"), (72, "0010"), (96, "0002"),
                        (120, "0100"), (132, "00M0"), (144, "0100"), (168, "1000"), (192, "0010"), (216, "0100"),
                        (228, "M000"), (240, "0100"), (264, "1000"), (288, "0010"), (324, "2003"), (360, "3002"),
                        (384, "2003"), (408, "0100"), (420, "00M0"), (432, "0100"), (456, "0001"), (480, "0010"),
                        (504, "0100"), (516, "000M"), (528, "0100"), (552, "0001"))
MATT_SILVER_78 = [(192, "..D.", ["BT"]), (216, ".G..", []), (240, ".D..", ["BT", "FS"]), (264, "G...", []),
                  (288, "..D.", ["BT"])]
TIMING_146 = simfile.Timing(offset=0.0, bpms=[(0.0, 146.0)])


@pytest.mark.parametrize("mirror", [False, True])
def test_a_foot_holding_a_side_arrow_swings_from_up_to_down_at_its_turns_in_a_run(mirror):
    lines = mirrored_lines(MATT_SILVER_77_TO_79) if mirror else MATT_SILVER_77_TO_79
    _, rows, annotations = parity.analyze(walk_then(lines, BRACKET_WALK), TIMING_146)
    assert rows[0].bracket_style
    expected = mirrored_reading(MATT_SILVER_78) if mirror else MATT_SILVER_78
    assert reading_from(rows, annotations, 192, 324) == expected


# Measures 42 and 43 of Retrograde (Eventual Ascension 5, Hard 11, 150 BPM), after a walk in brackets, as read by a
# player at measure 43. [U R] with Right held, a bracket of the right foot, then Up a dotted 8th later: the right toe
# taps it again beside the hold (BT), where it stands, and the left foot plays Left: no double step after a footswitch.
RETROGRADE_42_TO_43 = ((0, "2100"), (24, "3000"), (36, "1000"), (60, "0010"), (84, "1000"), (96, "0102"),
                       (120, "0003"), (132, "0001"), (156, "0010"), (168, "0001"), (180, "0100"), (192, "0012"),
                       (228, "0010"), (252, "1003"), (288, "0001"), (324, "0020"))
RETROGRADE_43 = [(192, "..DD", ["BR"]), (228, "..D.", ["BT"]), (252, "G...", []), (288, "...D", [])]


@pytest.mark.parametrize("mirror", [False, True])
def test_a_toe_taps_again_beside_the_hold_it_just_bracketed(mirror):
    lines = mirrored_lines(RETROGRADE_42_TO_43) if mirror else RETROGRADE_42_TO_43
    _, rows, annotations = parity.analyze(walk_then(lines, BRACKET_WALK), TIMING_150)
    assert rows[0].bracket_style
    expected = mirrored_reading(RETROGRADE_43) if mirror else RETROGRADE_43
    assert reading_from(rows, annotations, 192, 324) == expected


# Measures 28 to 30 of Waluigi Pinball (Tech-Bit Adventures 5, Challenge 11, 128 BPM), after a walk in brackets, as read
# by a player at measures 29 and 30. [U R] with Up held, a bracket of the right foot opposite the Left before, Down with
# the left foot, Right with the right heel (BT), Left with the left foot, then [L D R] where Up ends: the left foot
# brackets Left and Down, the right foot slides onto Right. The Left before is no jack beside the hold: it's in a jump.
WALUIGI_PINBALL_28_TO_30 = ((0, "1311"), (24, "0001"), (48, "0011"), (96, "1001"), (120, "1000"), (132, "0100"),
                            (144, "00M0"), (156, "0100"), (168, "0001"), (192, "1000"), (216, "0010"), (228, "0100"),
                            (252, "0001"), (264, "1000"), (288, "0021"), (312, "0100"), (336, "0001"), (360, "1000"),
                            (384, "1131"), (408, "1000"), (432, "1100"), (480, "1001"), (504, "0001"), (516, "0100"),
                            (528, "00M0"), (540, "0100"), (552, "1000"))
WALUIGI_PINBALL_29 = [(288, "..DD", ["BR"]), (312, ".G..", []), (336, "...D", ["BT"]), (360, "G...", []),
                      (384, "GG.D", ["BR"]), (408, "G...", [])]


@pytest.mark.parametrize("mirror", [False, True])
def test_a_jump_where_the_hold_ends_is_no_jack_beside_it(mirror):
    lines = mirrored_lines(WALUIGI_PINBALL_28_TO_30) if mirror else WALUIGI_PINBALL_28_TO_30
    _, rows, annotations = parity.analyze(walk_then(lines, BRACKET_WALK), TIMING_128)
    assert rows[0].bracket_style
    expected = mirrored_reading(WALUIGI_PINBALL_29) if mirror else WALUIGI_PINBALL_29
    assert reading_from(rows, annotations, 288, 420) == expected


# Measures 111 to 114 of Cry For Eternity (Dragonforce 2013 (2024), Hard 15, 140 BPM), as read by a player at measure
# 113. Right rolled by the right foot, Down by the left one a 16th later, the feet taking turns on them in 16ths, then
# Up rolled on the right foot's turn: its toe, a bracket with Right pressed again (BR). The right foot taps Up and Right
# together every 8th, the left one Down between them, up to the end of the three rolls. Taps: (row, arrow, foot).
CRY_FOR_ETERNITY_111_TO_114 = ((0, "0001"), (12, "1000"), (24, "0010"), (36, "0100"), (48, "0001"), (60, "0100"),
                               (72, "0010"), (84, "1000"), (96, "0001"), (108, "0010"), (120, "0001"), (132, "0010"),
                               (144, "0100"), (156, "1000"), (168, "0100"), (180, "1000"), (192, "0004"),
                               (204, "0400"), (384, "0040"), (552, "0333"), (576, "0100"), (588, "0001"),
                               (600, "2000"), (648, "3100"), (672, "0010"), (696, "0001"), (720, "1000"))
CRY_FOR_ETERNITY_113_TAPS = [(384, 3, "D")] + [tap for at in range(396, 552, 12)
                             for tap in ([(at, 1, "G")] if (at - 396) % 24 == 0 else [(at, 2, "D"), (at, 3, "D")])]


@pytest.mark.parametrize("mirror", [False, True])
def test_a_foot_holding_two_rolls_in_a_bracket_taps_both_at_its_turns(mirror):
    lines = mirrored_lines(CRY_FOR_ETERNITY_111_TO_114) if mirror else CRY_FOR_ETERNITY_111_TO_114
    _, rows, annotations = parity.analyze(walk_then(lines, BRACKET_WALK), TIMING_140)
    expected = mirrored_reading([(384, "..D.", ["BR"])]) if mirror else [(384, "..D.", ["BR"])]
    assert reading_from(rows, annotations, 384, 552) == expected
    taps = sorted((at - 384, column, "G" if parity._is_left(part) else "D")
                  for row in rows for at, column, part, _ in row.roll_ghosts if 384 <= at - 384 < 576)
    if mirror:
        taps = sorted((at, {0: 3, 3: 0}.get(column, column), {"G": "D", "D": "G"}[foot]) for at, column, foot in taps)
    assert taps == CRY_FOR_ETERNITY_113_TAPS


# Measures 234 and 235 of Revolution Deathsquad (Cosmic Apocalypse, Challenge 15, 200 BPM), after a walk in brackets, as
# read by a player at measure 235. [D U] a jump of both feet, then [L U] a triplet's 8th later: a plain jump, the right
# foot on Up again, not a bracket of the left foot taking Up from it (BR+FS), even in a chart written for brackets.
REVOLUTION_DEATHSQUAD_234_TO_235 = ((0, "0100"), (8, "0001"), (16, "0100"), (24, "0001"), (48, "0101"), (72, "0100"),
                                    (96, "0010"), (120, "1000"), (144, "0001"), (152, "1000"), (160, "0001"),
                                    (168, "1000"), (192, "0010"), (200, "0100"), (208, "0010"), (216, "0100"),
                                    (240, "0110"), (272, "1010"), (312, "2002"), (360, "3113"))
REVOLUTION_DEATHSQUAD_235 = [(240, ".GD.", []), (272, "G.D.", []), (312, "G..D", [])]


@pytest.mark.parametrize("mirror", [False, True])
def test_an_adjacent_jump_sharing_an_arrow_with_a_jump_of_both_feet_is_plain_in_a_bracket_chart(mirror):
    lines = mirrored_lines(REVOLUTION_DEATHSQUAD_234_TO_235) if mirror else REVOLUTION_DEATHSQUAD_234_TO_235
    _, rows, annotations = parity.analyze(walk_then(lines, BRACKET_WALK), TIMING_200)
    assert rows[0].bracket_style
    expected = mirrored_reading(REVOLUTION_DEATHSQUAD_235) if mirror else REVOLUTION_DEATHSQUAD_235
    assert reading_from(rows, annotations, 240, 360) == expected



# Measures 47 to 54 of MIND (Maxx Simz #3, Challenge 12, 125 BPM), from row 0 of measure 47, as read by a player from
# measure 49 to measure 53. At measure 49, Up rolled by the left foot at 1.75, then [D R] [L D] [D R] three 16ths apart,
# brackets of the right foot, the left one and the right one, as at measure 33, but the roll ends on the last bracket.
# The left foot taps the roll at 2.25, the right one takes it at 2.50 (FS) for the left foot to bracket, taps it at 3.00,
# and the left one takes it back at 3.25 (FS), before the [D R] of the right foot where the roll ends: no jump, no BT.
# Measure 53 is the same, mirrored. The feet alternate all along, the brackets counted as one step.
MIND_47_TO_54 = ((0, "0002"), (24, "1003"), (36, "0100"), (48, "1010"), (60, "0100"), (84, "1000"), (96, "0001"),
                 (102, "1000"), (108, "0001"), (120, "0100"), (132, "0010"), (144, "2000"), (168, "3002"),
                 (192, "1003"), (204, "0010"), (216, "0100"), (228, "0001"), (240, "1010"), (252, "0100"),
                 (264, "1010"), (276, "0001"), (288, "1000"), (300, "0100"), (312, "0010"), (324, "0001"),
                 (336, "1100"), (348, "0010"), (360, "1000"), (372, "0001"), (384, "0010"), (408, "0001"),
                 (420, "0040"), (432, "0101"), (468, "1100"), (504, "0131"), (528, "1000"), (540, "0010"),
                 (552, "0100"), (564, "0001"), (576, "1000"), (600, "0001"), (612, "0010"), (624, "0100"),
                 (636, "0010"), (648, "0001"), (654, "1000"), (660, "0001"), (672, "1100"), (684, "0010"),
                 (696, "0010"), (708, "0101"), (720, "0010"), (732, "0010"), (744, "1100"), (756, "0001"),
                 (768, "2000"), (792, "3001"), (804, "0010"), (816, "0101"), (828, "0010"), (840, "0001"),
                 (846, "0100"), (852, "0001"), (864, "1000"), (870, "0100"), (876, "1000"), (888, "0010"),
                 (900, "0100"), (912, "0011"), (924, "1000"), (936, "0001"), (948, "0010"), (960, "0100"),
                 (972, "0100"), (984, "0001"), (996, "1000"), (1008, "0011"), (1020, "0100"), (1032, "0001"),
                 (1044, "1010"), (1056, "0100"), (1068, "1000"), (1080, "0011"), (1092, "0100"), (1104, "0001"),
                 (1116, "1010"), (1128, "0100"), (1140, "1000"), (1152, "0002"), (1176, "1003"), (1188, "0040"),
                 (1200, "1100"), (1236, "0101"), (1272, "1130"), (1296, "0001"), (1308, "0010"), (1320, "0100"),
                 (1332, "1000"), (1338, "0001"), (1344, "1000"), (1368, "0001"), (1380, "0100"), (1392, "0010"),
                 (1404, "0100"), (1416, "0001"), (1422, "1000"), (1428, "0001"), (1440, "1010"), (1452, "0100"),
                 (1464, "0100"), (1476, "0011"), (1488, "0100"), (1500, "0100"), (1512, "1010"), (1524, "0001"))
MIND_49_FEET = ("G D " * 35).split()
MIND_49_TECH = {432: ['BR'], 468: ['BR'], 504: ['BR'], 672: ['BR'], 696: ['FS'], 708: ['BR'], 732: ['FS'], 744: ['BR'],
                816: ['BR'], 912: ['BR'], 972: ['FS'], 1008: ['BR'], 1044: ['BR'], 1080: ['BR'], 1116: ['BR'],
                1200: ['BR'], 1236: ['BR'], 1272: ['BR']}
MIND_49_TAPS = {444: (2, 'G', []), 456: (2, 'D', ['FS']), 480: (2, 'D', []), 492: (2, 'G', ['FS']),
                1212: (2, 'D', []), 1224: (2, 'G', ['FS']), 1248: (2, 'G', []), 1260: (2, 'D', ['FS'])}
ROLL_PASSAGES["MIND 49-53"] = (MIND_47_TO_54, TIMING_125, 384, 1344, MIND_49_FEET, MIND_49_TECH, MIND_49_TAPS)


@pytest.mark.parametrize("mirror", [False, True])
def test_a_roll_ending_on_a_bracket_changes_feet_before_it(mirror):
    # The feet don't swap arrows as the roll ends: the other foot took it a step before, by a tap of its own.
    test_rolls_are_read_as_the_player_does("MIND 49-53", mirror)
    test_the_engine_never_taps_a_roll("MIND 49-53")


# Measures 103 to 105 of Dream War (Stamina RPG 8, Challenge 15, 138 BPM, tagged XO+ SS+ FS+), from row 0 of measure
# 103, as read by a player at measure 104 in the Tech profile: L L U U R R D U L L D D R R U L in 16ths, every arrow
# twice, the feet taking turns all along. Each side pair changes feet, XO then SS on Left, SS on Right, as the Up and
# Down pairs do in footswitches: the second Right of beat 2.25 and the second Left of 3.25 are no jacks. Up at 4.50
# leaves the sideswitch of Right: no crossover counted there, as the player reads it.
DREAM_WAR_103_TO_105 = ((0, "0010"), (12, "0100"), (24, "0001"), (36, "1000"), (48, "0001"), (60, "0100"), (72, "0010"),
                        (84, "1000"), (96, "0100"), (108, "0001"), (120, "0001"), (132, "0010"), (144, "0010"),
                        (156, "1000"), (168, "0001"), (180, "0100"), (192, "1000"), (204, "1000"), (216, "0010"),
                        (228, "0010"), (240, "0001"), (252, "0001"), (264, "0100"), (276, "0010"), (288, "1000"),
                        (300, "1000"), (312, "0100"), (324, "0100"), (336, "0001"), (348, "0001"), (360, "0010"),
                        (372, "1000"), (384, "1001"), (396, "0001"), (408, "0100"), (420, "0001"), (432, "1000"),
                        (444, "0100"), (456, "0010"), (468, "0001"), (480, "0100"), (492, "1000"), (504, "1000"),
                        (516, "0010"), (528, "0010"), (540, "0001"), (552, "0100"), (564, "0010"))
DREAM_WAR_104_FEET = ("D G " * 8).split()
DREAM_WAR_104_TECH = {192: ['XO'], 204: ['SS'], 228: ['FS'], 252: ['SS'], 288: ['XO'], 300: ['SS'], 324: ['FS'],
                      348: ['SS']}


@pytest.mark.parametrize("mirror", [False, True])
def test_side_pairs_take_turns_among_pairs_that_do(mirror):
    lines = mirrored_lines(DREAM_WAR_103_TO_105) if mirror else DREAM_WAR_103_TO_105
    chart = chart_of([(row + 384, line) for row, line in lines])
    _, rows, annotations = parity.analyze(chart, timing_at(138))
    feet = feet_of(chart, timing_at(138))
    inside = [i for i, row in enumerate(rows) if 192 <= row.row - 384 < 384]
    turn = swapped if mirror else (lambda f: f)
    assert [feet[i] for i in inside] == turn(DREAM_WAR_104_FEET)
    assert {rows[i].row - 384: annotations[i] for i in inside if annotations[i]} == DREAM_WAR_104_TECH


# Measures 26 to 29 of Spellbound (ITL Online 2026 Unlocks, Challenge 12 BXF SS+, 130 BPM), after a walk in brackets,
# as read by a player at measures 27 and 28 (from row 384). Down, then [D R] a 16th later: a BR+FS of the right foot,
# and on beat 4 the same figure on the other side, Down, then [L D]: a BR+FS of the left foot. Then Up with the right
# foot, Right with the left foot crossing over, Up held by the right foot, Down with the left foot, Down again with the
# right foot (FS), Up, and [U R] a BR+FS again. A plain jump read the second figure as a jack of Down.
SPELLBOUND_26_TO_29 = ((0, "0001"), (36, "0001"), (60, "0100"), (72, "0010"), (96, "1000"), (132, "1000"), (144, "0102"),
                       (192, "1003"), (204, "0010"), (228, "0100"), (240, "0101"), (252, "0010"), (264, "0001"),
                       (276, "1000"), (288, "0001"), (300, "0010"), (324, "0100"), (336, "1100"), (348, "0010"),
                       (360, "0001"), (372, "0020"), (384, "0130"), (396, "0100"), (420, "0010"), (432, "0011"),
                       (444, "0100"), (456, "0001"), (468, "1000"), (480, "0102"), (504, "0010"), (516, "0100"),
                       (528, "2103"), (552, "0002"), (564, "3000"), (576, "2010"), (588, "3000"), (612, "1003"),
                       (636, "0100"), (648, "0010"), (672, "0001"), (708, "0001"), (732, "0100"), (744, "0100"))
SPELLBOUND_27 = [(228, ".G..", []), (240, ".D.D", ["BR", "FS"]), (252, "..G.", []), (264, "...D", []),
                 (276, "G...", []), (288, "...D", []), (300, "..G.", []), (324, ".D..", []), (336, "GG..", ["BR", "FS"]),
                 (348, "..D.", []), (360, "...G", ["XO"]), (372, "..D.", []), (384, ".G..", []), (396, ".D..", ["FS"]),
                 (420, "..G.", []), (432, "..DD", ["BR", "FS"])]


@pytest.mark.parametrize("mirror", [False, True])
def test_a_note_on_up_or_down_then_an_adjacent_jump_on_it_is_a_bracket_footswitch_on_both_sides(mirror):
    lines = mirrored_lines(SPELLBOUND_26_TO_29) if mirror else SPELLBOUND_26_TO_29
    _, rows, annotations = parity.analyze(walk_then(lines, BRACKET_WALK), TIMING_130)
    assert rows[0].bracket_style
    assert reading_from(rows, annotations, 228, 444) == (mirrored_reading(SPELLBOUND_27) if mirror else SPELLBOUND_27)


# Measures 143 to 146 of Tunnel Vision (High Chance of Stamtech, Medium 11 BT+ BR FS, 163 BPM), after a walk in brackets,
# as read by a player at measures 145 and 146 (from row 384). [D R] a bracket of the right foot, which holds Down, as
# the brackets alternate in the measures before it. Left with the left foot, Up with the right foot, which lets go of
# Down, then Left with the left foot, which takes Down back in a bracket: a BR+FS, a 16th later. A plain jump kept
# Down under the left foot, which tapped Left beside it.
TUNNEL_VISION_143_TO_146 = ((0, "0102"), (24, "1000"), (48, "0010"), (72, "0100"), (96, "0013"), (108, "1000"),
                            (120, "0100"), (132, "000M"), (144, "2100"), (168, "0001"), (192, "0010"), (204, "0100"),
                            (216, "3010"), (228, "0M00"), (240, "0012"), (264, "1000"), (288, "0103"), (300, "00M0"),
                            (312, "2100"), (336, "0010"), (348, "000M"), (360, "3010"), (384, "0001"), (432, "1000"),
                            (456, "0010"), (480, "1000"), (528, "0201"), (552, "10M0"), (576, "0010"), (588, "1000"),
                            (600, "0301"), (624, "1200"), (648, "00M1"), (672, "0310"), (684, "0100"), (696, "1000"),
                            (720, "0001"), (744, "1000"))
TIMING_163 = simfile.Timing(offset=0.0, bpms=[(0.0, 163.0)])
TUNNEL_VISION_145 = [(480, "G...", []), (528, ".D.D", ["BR"]), (552, "G...", []), (576, "..D.", []),
                     (588, "G...", ["BR", "FS"]), (600, "...D", []), (624, "GG..", ["BR"])]


@pytest.mark.parametrize("mirror", [False, True])
def test_the_foot_on_a_hold_lets_go_of_it_for_a_note_the_other_foot_takes_it_back_in_a_bracket(mirror):
    lines = mirrored_lines(TUNNEL_VISION_143_TO_146) if mirror else TUNNEL_VISION_143_TO_146
    _, rows, annotations = parity.analyze(walk_then(lines, BRACKET_WALK), TIMING_163)
    assert rows[0].bracket_style
    expected = mirrored_reading(TUNNEL_VISION_145) if mirror else TUNNEL_VISION_145
    assert reading_from(rows, annotations, 480, 648) == expected
    # Nobody holds Down on the Up the right foot plays: its foot let go of it, a 16th before the left one takes it.
    up = next(row for row in rows if row.row == 576 + 384)
    assert up.columns[1] == parity.NONE


# Measures 69 to 71 of Superluminal Tachyon Explosion (Tachyon Beta, Challenge 16, 160 BPM), as read by a player at
# measure 70: [D U] a jump of both feet, then [L U] [D R] [U R] in 8ths, plain jumps up to the Right after them, the
# right foot on Up again. Not a bracket and its opposite one, where the feet would take turns. A chart of adjacent
# jumps, which its first walk reads as one written for brackets: the same reading either way.
SUPERLUMINAL_69_TO_71 = ((0, "1010"), (24, "0011"), (48, "0100"), (72, "1010"), (96, "0011"), (120, "0100"),
                         (144, "1010"), (168, "0011"), (192, "1000"), (216, "0100"), (240, "1000"), (264, "0020"),
                         (288, "0130"), (312, "0110"), (336, "1010"), (360, "0101"), (384, "0011"), (408, "0001"),
                         (420, "1000"), (432, "0001"), (444, "0100"), (456, "0010"), (468, "1000"), (480, "0001"),
                         (492, "0010"), (516, "0110"), (552, "0100"), (560, "1000"), (568, "0001"))
SUPERLUMINAL_70 = [(288, ".G..", []), (312, ".GD.", []), (336, "G.D.", []), (360, ".G.D", []), (384, "..GD", []),
                   (408, "...D", [])]


@pytest.mark.parametrize("mirror", [False, True])
@pytest.mark.parametrize("bracket_chart", [False, True])
def test_the_adjacent_jumps_after_a_jump_of_both_feet_sharing_an_arrow_stay_plain(mirror, bracket_chart):
    lines = mirrored_lines(SUPERLUMINAL_69_TO_71) if mirror else SUPERLUMINAL_69_TO_71
    chart = walk_then(lines, BRACKET_WALK) if bracket_chart else chart_of(lines)
    _, rows, annotations = parity.analyze(chart, TIMING_160)
    assert rows[0].bracket_style == bracket_chart
    expected = mirrored_reading(SUPERLUMINAL_70) if mirror else SUPERLUMINAL_70
    assert reading_from(rows, annotations, 288, 420, shift=384 if bracket_chart else 0) == expected


# Measures 86 to 89 of mathematical good-bye (DDR A3, Hard 17, 182 BPM), as read by a player at measures 87 and 88.
# Right held by the right foot, Left held by the left one, then Down held a quarter note after it: the left foot has
# the time to take it, no bracket tap of the right one beside its hold. Then [D U] a plain jump, the right foot on Up,
# Right twice with the right foot under the hold of Down, no crossover, and [D U] [L U] [D R] [U R] plain jumps.
MATHEMATICAL_GOODBYE_86_TO_89 = ((0, "1001"), (36, "1000"), (48, "0100"), (84, "0001"), (96, "0100"), (120, "1000"),
                                 (144, "0001"), (168, "1000"), (176, "0100"), (184, "0010"), (192, "0002"),
                                 (216, "2000"), (240, "3000"), (264, "0200"), (288, "0300"), (312, "2000"),
                                 (336, "3003"), (360, "1010"), (384, "0210"), (408, "0002"), (432, "0003"),
                                 (456, "0002"), (480, "0303"), (504, "0110"), (528, "1010"), (552, "0101"),
                                 (576, "0012"), (600, "0200"), (624, "0303"), (648, "1010"), (672, "0210"),
                                 (696, "0002"), (720, "0003"))
MATHEMATICAL_GOODBYE_87_TO_88 = [(192, "...D", []), (216, "G...", []), (264, ".G..", []), (312, "G...", []),
                                 (360, "G.D.", []), (384, ".GD.", []), (408, "...D", []), (456, "...D", []),
                                 (504, ".GD.", []), (528, "G.D.", []), (552, ".G.D", [])]
TIMING_182 = simfile.Timing(offset=0.0, bpms=[(0.0, 182.0)])


@pytest.mark.parametrize("mirror", [False, True])
@pytest.mark.parametrize("bracket_chart", [False, True])
def test_the_free_foot_takes_a_hold_beside_the_other_ones_when_it_has_the_time(mirror, bracket_chart):
    lines = mirrored_lines(MATHEMATICAL_GOODBYE_86_TO_89) if mirror else MATHEMATICAL_GOODBYE_86_TO_89
    chart = walk_then(lines, BRACKET_WALK) if bracket_chart else chart_of(lines)
    _, rows, annotations = parity.analyze(chart, TIMING_182)
    assert rows[0].bracket_style == bracket_chart
    expected = mirrored_reading(MATHEMATICAL_GOODBYE_87_TO_88) if mirror else MATHEMATICAL_GOODBYE_87_TO_88
    assert reading_from(rows, annotations, 192, 576, shift=384 if bracket_chart else 0) == expected


# Measures 38 and 39 of Last Man Standing (In The Groove Rebirth, Challenge 11), m39 at 64 BPM, as read by a player.
# Right rolled by the right foot, Left rolled by the left one a dotted 8th later, Up rolled on the next 8th, all three to
# beat 3. Taking turns, each foot would press its roll only every 8th, 0.47 s, and the rolls would drop: the right foot
# taps Right in 16ths, both feet tap together once the left one comes in, and the right foot brackets Up with Right
# (BR), no double step after the jump of taps. Taps: (row, arrow, foot).
LAST_MAN_STANDING_38_TO_39 = ((192, "0004"), (216, "00M0"), (228, "4000"), (264, "0040"), (288, "3033"),
                              (336, "1000"), (360, "1000"), (372, "0100"))
LAST_MAN_STANDING_39 = [(192, "...D", []), (228, "G...", []), (264, "..D.", ["BR"])]
LAST_MAN_STANDING_39_TAPS = [(204, 3, "D"), (216, 3, "D"), (228, 3, "D"), (240, 0, "G"), (240, 3, "D"), (252, 0, "G"),
                             (252, 3, "D"), (264, 0, "G"), (264, 3, "D"), (276, 0, "G"), (276, 2, "D"), (276, 3, "D")]
TIMING_64 = simfile.Timing(offset=0.0, bpms=[(0.0, 64.0)])


@pytest.mark.parametrize("mirror", [False, True])
def test_the_feet_tap_their_rolls_together_every_16th_when_turns_would_let_them_drop(mirror):
    lines = mirrored_lines(LAST_MAN_STANDING_38_TO_39) if mirror else LAST_MAN_STANDING_38_TO_39
    _, rows, annotations = parity.analyze(chart_of(lines), TIMING_64)
    expected = mirrored_reading(LAST_MAN_STANDING_39) if mirror else LAST_MAN_STANDING_39
    assert reading_from(rows, annotations, 192, 288, shift=0) == expected
    taps = sorted((at, column, "G" if parity._is_left(part) else "D")
                  for row in rows for at, column, part, _ in row.roll_ghosts if 192 <= at < 288)
    if mirror:
        taps = sorted((at, {0: 3, 3: 0}.get(column, column), {"G": "D", "D": "G"}[foot]) for at, column, foot in taps)
    assert taps == LAST_MAN_STANDING_39_TAPS


def test_notes_a_warp_skips_have_no_foot_but_the_engine_reads_them():
    # A warp from beat 2 to 4: its notes all fall on one second. The game judges none of them, so no foot plays them
    # (APT. #jesusclub Remix, beat 15, which was a bracket of all those notes). Its step parity reads them all the
    # same, as one row: its #TECHCOUNTS count it, and the ENGINE profile does too.
    chart = chart_of({48: "1000", 96: "0100", 120: "0010", 144: "0001", 168: "1000", 192: "0001"})
    timing = simfile.Timing(offset=0.0, bpms=[(0.0, 60.0)], warps=[(2.0, 2.0)])
    _, rows, _ = parity.analyze(chart, timing)
    assert [row.row for row in rows] == [48, 192]
    _, rows, _ = parity.analyze_as_the_game(chart, timing)
    assert [row.row for row in rows] == [48, 96]  # beat 4 falls on the second of the warp too


# Measures 57 to 59 of Samba Do Brasil (Wister MEGAPACK 2 FINAL, Challenge 10, 130 BPM), from row 0, as read by a
# player at measure 59 (from row 384). Down held by the right foot from beat 2, Up with the left foot, then Right a 16th
# later: the right toe taps it beside the hold (BT), the left foot plays Up again an 8th after, and the right foot takes
# the head of Right as Down ends. A hold switch there, the left foot stepping back onto Down at 3.25, served nothing:
# it left Up to the right foot, which then double stepped onto Right on beat 4.
SAMBA_DO_BRASIL_57_TO_59 = ((0, "0001"), (24, "0010"), (48, "0200"), (72, "1000"), (84, "0001"), (96, "1000"),
                            (120, "0001"), (144, "1000"), (168, "0300"), (180, "0001"), (192, "0100"), (216, "0010"),
                            (240, "2000"), (264, "0010"), (276, "0100"), (300, "0001"), (324, "0100"), (348, "3001"),
                            (372, "1000"), (396, "0011"), (420, "1000"), (432, "0200"), (468, "0010"), (480, "0001"),
                            (504, "0010"), (528, "0302"), (552, "1003"), (564, "0010"))
SAMBA_DO_BRASIL_59 = [(396, "..DD", ["BR"]), (420, "G...", []), (432, ".D..", []), (468, "..G.", []),
                      (480, "...D", ["BT"]), (504, "..G.", []), (528, "...D", []), (552, "G...", []), (564, "..D.", [])]


@pytest.mark.parametrize("mirror", [False, True])
@pytest.mark.parametrize("bracket_chart", [False, True])
def test_a_lone_pair_under_a_hold_is_a_bracket_tap_when_the_free_foot_plays_its_arrow_again(mirror, bracket_chart):
    lines = mirrored_lines(SAMBA_DO_BRASIL_57_TO_59) if mirror else SAMBA_DO_BRASIL_57_TO_59
    chart = walk_then(lines, BRACKET_WALK) if bracket_chart else chart_of(lines)
    _, rows, annotations = parity.analyze(chart, TIMING_130)
    assert rows[0].bracket_style == bracket_chart
    expected = mirrored_reading(SAMBA_DO_BRASIL_59) if mirror else SAMBA_DO_BRASIL_59
    assert reading_from(rows, annotations, 384, 576, shift=384 if bracket_chart else 0) == expected
    assert not any(row.ghost_tech for row in rows)


# Measures 55 to 58 of Chronos (walk with you remix) (ITL Online 2026, Challenge 12, 148 BPM), from row 0, as read by a
# player at measure 57 (from row 384). Down held by the right foot, two pairs under it: Up and Right, then Up and Left,
# each a hold switch. The Up after the second pair comes on the hold's tail row: the right foot, back on Down, lets go
# of it there, and the left foot plays Up, then the feet take turns on Right and Left. A bracket tap of Left by the left
# foot would leave that Up to the wrong foot.
CHRONOS_55_TO_58 = ((0, "0001"), (12, "0100"), (24, "0010"), (36, "0001"), (48, "0010"), (60, "0100"), (72, "0001"),
                    (84, "1000"), (96, "0001"), (108, "0100"), (120, "0010"), (132, "0001"), (144, "0010"), (156, "0100"),
                    (168, "0001"), (180, "1000"), (192, "0001"), (204, "0100"), (216, "0010"), (228, "0001"),
                    (240, "0010"), (252, "0100"), (264, "0001"), (276, "1000"), (288, "0001"), (300, "0100"),
                    (312, "0001"), (324, "0010"), (336, "0100"), (348, "1000"), (360, "0010"), (372, "1000"),
                    (384, "0200"), (408, "0010"), (420, "0001"), (456, "0010"), (468, "1000"), (504, "0310"),
                    (516, "0001"), (528, "1000"), (552, "1002"), (576, "0023"), (600, "0100"), (612, "1000"),
                    (648, "0100"), (660, "0001"), (696, "0130"), (708, "1000"), (720, "0001"))
CHRONOS_57 = [(384, ".D..", []), (408, "..G.", []), (420, "...D", []), (456, "..D.", []), (468, "G...", []),
              (504, "..G.", []), (516, "...D", []), (528, "G...", []), (552, "G..D", [])]
TIMING_148 = simfile.Timing(offset=0.0, bpms=[(0.0, 148.0)])


@pytest.mark.parametrize("mirror", [False, True])
@pytest.mark.parametrize("bracket_chart", [False, True])
def test_a_pair_whose_free_foot_plays_its_arrow_again_on_the_hold_tail_row_stays_a_hold_switch(mirror, bracket_chart):
    lines = mirrored_lines(CHRONOS_55_TO_58) if mirror else CHRONOS_55_TO_58
    chart = walk_then(lines, BRACKET_WALK) if bracket_chart else chart_of(lines)
    shift = 384 if bracket_chart else 0
    _, rows, annotations = parity.analyze(chart, TIMING_148)
    expected = mirrored_reading(CHRONOS_57) if mirror else CHRONOS_57
    assert reading_from(rows, annotations, 384, 576, shift=shift) == expected
    assert [(row.ghost_row - shift, row.ghost_tech) for row in rows
            if row.ghost_tech and 384 <= row.ghost_row - shift < 576] == [(432, ["HS"]), (480, ["HS"])]


# Measures 23 to 29 of Clumsy Communication (ITG Tag Tournament 2024, Challenge 10, 100 BPM), from row 0, as read by a
# player at measures 25 to 28 (rows 384 to 1152). In each, a hold with notes taking turns beside it, a 16th or a 12th
# apart: m25 Down held by the right foot, Left, Right, Up, Right, Left, Right; m26 Up held by the right foot, Left,
# Right, Down, Right; m27 Down held by the left foot, Up, Left, Right, Left; m28 Up held by the left foot, Down, Left,
# Right, Left, Down. The foot on the hold taps the side arrow at each of its turns (BT), the other foot plays the rest:
# nothing else, no double step, crossover or hold switch. The pairs among those notes read as hold switches gave the
# free foot double steps and crossovers, and on Up the engine put the hold back on the heel between the turns.
CLUMSY_COMMUNICATION_23_TO_29 = (
    (0, "1000"), (24, "0001"), (40, "0100"), (48, "0001"), (64, "1000"), (72, "0031"), (88, "1000"), (96, "0200"),
    (120, "0320"), (144, "0032"), (168, "0203"), (192, "0001"), (216, "1000"), (232, "0010"), (240, "1000"),
    (256, "0001"), (264, "1300"), (280, "0010"), (288, "0200"), (312, "0302"), (336, "2003"), (360, "3200"),
    (384, "1000"), (400, "0001"), (408, "0010"), (424, "0001"), (432, "1000"), (448, "0001"), (456, "0320"),
    (480, "0230"), (504, "2300"), (528, "3002"), (552, "0203"), (576, "0320"), (600, "1000"), (616, "0001"),
    (624, "0100"), (640, "0001"), (648, "1030"), (664, "0001"), (672, "0020"), (696, "0130"), (704, "0010"),
    (712, "0100"), (720, "1000"), (736, "1000"), (744, "0001"), (768, "0200"), (792, "0010"), (808, "1000"),
    (816, "0001"), (832, "1000"), (840, "0310"), (856, "1000"), (864, "0001"), (888, "1000"), (912, "0100"),
    (936, "0020"), (960, "0100"), (984, "1000"), (1000, "0001"), (1008, "1000"), (1024, "0100"), (1032, "1030"),
    (1048, "0001"), (1056, "0200"), (1080, "0320"), (1104, "2030"), (1128, "3200"), (1152, "0010"), (1168, "0001"),
    (1176, "1000"), (1192, "0001"), (1200, "0010"), (1216, "0001"), (1224, "2300"), (1248, "3002"), (1272, "0203"),
    (1296, "0320"), (1320, "2030"), (1336, "3001"), (1340, "1000"))
# The labels of measures 25 to 28: (row, feet on the arrows of the note, labels).
CLUMSY_COMMUNICATION_25_TO_28 = [(400, "...D", ["BT"]), (424, "...D", ["BT"]), (448, "...D", ["BT"]),
                                 (616, "...D", ["BT"]), (640, "...D", ["BT"]), (808, "G...", ["BT"]),
                                 (832, "G...", ["BT"]), (984, "G...", ["BT"]), (1008, "G...", ["BT"])]
TIMING_100 = simfile.Timing(offset=0.0, bpms=[(0.0, 100.0)])


@pytest.mark.parametrize("mirror", [False, True])
@pytest.mark.parametrize("bracket_chart", [False, True])
def test_notes_taking_turns_beside_a_hold_are_bracket_taps_of_the_holding_foot(mirror, bracket_chart):
    lines = mirrored_lines(CLUMSY_COMMUNICATION_23_TO_29) if mirror else CLUMSY_COMMUNICATION_23_TO_29
    chart = walk_then(lines, BRACKET_WALK) if bracket_chart else chart_of(lines)
    shift = 384 if bracket_chart else 0
    _, rows, annotations = parity.analyze(chart, TIMING_100)
    assert rows[0].bracket_style == bracket_chart
    expected = mirrored_reading(CLUMSY_COMMUNICATION_25_TO_28) if mirror else CLUMSY_COMMUNICATION_25_TO_28
    assert [step for step in reading_from(rows, annotations, 384, 1152, shift=shift) if step[2]] == expected
    assert not any(row.ghost_tech for row in rows if 384 <= row.row - shift < 1152)



# Measures 8 to 13 of Rainbow Road (Tech-Bit Adventures 4, Challenge 11, HT++ HS+ DS FS, 138 BPM), from row 0, as read by
# a player at measures 10 to 12 (rows 384 to 960). A hold under 16ths that take turns beside it, its side arrow every
# other note: m10 Right held by the right heel, its toe on each Up; m11 Left held, the left toe on each Up; m12 Left
# held by the left toe, its heel on each Down. A bracket tap at each of the holding foot's turns, the last one just
# before the tail too (m10 3.75), the other foot on the rest: no double step. The free foot played everything there,
# the engine forgiving its double steps under a hold, and in m12 put the hold back on the heel between the turns.
RAINBOW_ROAD_8_TO_13 = (
    (0, "0001"), (24, "0010"), (48, "0100"), (72, "1000"), (84, "0001"), (96, "0200"), (120, "0310"), (132, "1000"),
    (144, "0002"), (192, "1003"), (216, "0100"), (228, "1000"), (240, "0001"), (264, "0100"), (276, "0001"),
    (288, "2000"), (312, "0100"), (336, "3001"), (348, "0100"), (360, "0010"), (372, "1000"), (384, "0002"),
    (408, "0100"), (420, "0010"), (432, "0100"), (456, "0010"), (468, "1000"), (480, "0010"), (504, "0100"),
    (516, "0010"), (528, "0103"), (552, "0001"), (576, "2000"), (600, "0100"), (612, "0010"), (624, "0100"),
    (648, "0010"), (660, "0001"), (672, "0010"), (696, "0100"), (708, "0010"), (720, "0100"), (744, "0010"),
    (756, "0001"), (762, "3000"), (768, "2000"), (792, "0001"), (804, "0100"), (816, "0001"), (840, "0100"),
    (852, "0010"), (864, "0100"), (888, "0001"), (900, "0100"), (912, "0001"), (936, "3100"), (948, "0010"),
    (960, "1000"), (984, "0100"), (996, "1000"), (1008, "0001"), (1032, "0100"), (1044, "0001"), (1056, "2000"),
    (1080, "0100"), (1104, "3001"), (1116, "0100"), (1128, "0010"), (1140, "1000"),)
RAINBOW_ROAD_10_TO_12 = ([(row, "..D.", ["BT"]) for row in (420, 456, 480, 516)]
                         + [(row, "..G.", ["BT"]) for row in (612, 648, 672, 708, 744)]
                         + [(row, ".G..", ["BT"]) for row in (804, 840, 864, 900)])
TIMING_138 = simfile.Timing(offset=0.0, bpms=[(0.0, 138.0)])


@pytest.mark.parametrize("mirror", [False, True])
@pytest.mark.parametrize("bracket_chart", [False, True])
def test_a_stream_taking_turns_beside_a_hold_is_bracket_taps_up_to_the_tail(mirror, bracket_chart):
    lines = mirrored_lines(RAINBOW_ROAD_8_TO_13) if mirror else RAINBOW_ROAD_8_TO_13
    chart = walk_then(lines, BRACKET_WALK) if bracket_chart else chart_of(lines)
    shift = 384 if bracket_chart else 0
    _, rows, annotations = parity.analyze(chart, TIMING_138)
    expected = mirrored_reading(RAINBOW_ROAD_10_TO_12) if mirror else RAINBOW_ROAD_10_TO_12
    assert [step for step in reading_from(rows, annotations, 384, 960, shift=shift) if step[2]] == expected


# Measures 22 to 31 of Clumsy Communication (ITG Tag Tournament 2024, Challenge 10, 100 BPM), as numbered by the editor,
# at their rows in the chart: alone, measures 22 to 30 read as in the whole chart (31 ends a hold of 30). The reading
# as it stands, feet and labels (TECH profile), which a player gave as the reference for these measures: under the holds
# of measures 23 to 30, the notes take turns beside the hold and its foot taps the side arrow at each of its turns (BT),
# the other foot plays the rest, with no double step, crossover or hold switch.
CLUMSY_COMMUNICATION_22_TO_31 = (
    "1000 0000 0001 0100 00M0 0100 1000 0000 0001 0100 00M0 0100 2000 0000 0000 3002 0000 0000 0203 0000 0000 0320 0000 0000",  # 22
    "1000 0000 0000 0001 0000 0100 0001 0000 1000 0031 0000 1000 0200 0000 0000 0320 0000 0000 0032 0000 0000 0203 0000 0000",  # 23
    "0001 0000 0000 1000 0000 0010 1000 0000 0001 1300 0000 0010 0200 0000 0000 0302 0000 0000 2003 0000 0000 3200 0000 0000",  # 24
    "1000 0000 0001 0010 0000 0001 1000 0000 0001 0320 0000 0000 0230 0000 0000 2300 0000 0000 3002 0000 0000 0203 0000 0000",  # 25
    "0320 0000 0000 1000 0000 0001 0100 0000 0001 1030 0000 0001 0020 0000 0000 0130 0010 0100 1000 0000 1000 0001 0000 0000",  # 26
    "0200 0000 0000 0010 0000 1000 0001 0000 1000 0310 0000 1000 0001 0000 0000 1000 0000 0000 0100 0000 0000 0020 0000 0000",  # 27
    "0100 0000 0000 1000 0000 0001 1000 0000 0100 1030 0000 0001 0200 0000 0000 0320 0000 0000 2030 0000 0000 3200 0000 0000",  # 28
    "0010 0000 0000 0000 0001 0000 1000 0000 0000 0000 0001 0000 0010 0000 0000 0000 0001 0000 2300 0000 0000 0000 0000 0000 3002 0000 0000 0000 0000 0000 0203 0000 0000 0000 0000 0000 0320 0000 0000 0000 0000 0000 2030 0000 0000 0000 3001 1000",  # 29
    "0200 0010 0001 1000 0001 0000 0310 0000",  # 30
    "1001 0000 0000 0000 0000 1000 0001 0000 0010 0001 0000 1000 0000 0000 0100 1000 0000 0010 0000 0000 0200 0000 0000 0000",  # 31
)
# The feet of each measure, G or D on each note, and the labels by (measure, beat to the hundredth).
CLUMSY_COMMUNICATION_22_TO_30_FEET = {
    22: "G D G D G D G D G D G D", 23: "G D G D G D G D G D G", 24: "D G D G D G D G D G D",
    25: "G D G D G D G D G D G", 26: "D G D G D G D G D G D G G D", 27: "G D G D G D G D G D G",
    28: "D G D G D G D G D G D", 29: "G D G D G D G D G D G D G", 30: "D G D G D D",
}
CLUMSY_COMMUNICATION_22_TO_30_TECH = {
    (22, 1.83): ["FS"], (22, 2.83): ["FS"], (23, 1.5): ["BT"], (23, 2.0): ["BT"],
    (24, 1.5): ["BT"], (24, 2.0): ["BT"], (25, 1.33): ["BT"], (25, 1.83): ["BT"],
    (25, 2.33): ["BT"], (26, 1.83): ["BT"], (26, 2.33): ["BT"], (27, 1.83): ["BT"],
    (27, 2.33): ["BT"], (28, 1.5): ["BT"], (28, 2.0): ["BT"], (29, 1.33): ["BT"],
    (29, 1.83): ["BT"], (29, 2.33): ["BT"], (30, 2.0): ["BT"], (30, 3.0): ["BT"],
}


# A player who avoids crossovers reads the same: none is there. With a double step profile from 150 BPM (the player's
# own setting is 160 BPM for double steps, 120 BPM for jacks), the 24ths of measure 23 are below its speed, and its walk
# moved the hold of Up to the left foot to keep it off Right, which then no longer showed the bracket foot on that hold:
# double steps from measure 22 beat 4.50, and in measures 27 and 28.
@pytest.mark.parametrize("ds_bpm_min", [None, 120.0, 160.0, 300.0])
@pytest.mark.parametrize("mirror", [False, True])
def test_the_reference_passage_of_clumsy_communication(mirror, ds_bpm_min):
    lines = measure_lines(CLUMSY_COMMUNICATION_22_TO_31, 21 * 192)
    profile = None if ds_bpm_min is None else parity.DoubleStepProfile(ds_bpm_min, 120.0)
    _, rows, annotations = parity.analyze(chart_of(mirrored_lines(lines) if mirror else lines), TIMING_100,
                                          profile=profile)
    inside = [i for i, row in enumerate(rows) if 22 <= measure_and_beat(row.row)[0] <= 30]
    read: dict[int, list[str]] = {}
    for i in inside:
        hit = {rows[i].columns[c] in (parity.LEFT_HEEL, parity.LEFT_TOE)
               for c in range(4) if rows[i].note_mask & (1 << c)}
        read.setdefault(measure_and_beat(rows[i].row)[0], []).append(
            "".join(name for name, is_left in (("G", True), ("D", False)) if is_left in hit))
    turn = swapped if mirror else (lambda f: f)
    assert {m: " ".join(turn(f)) for m, f in read.items()} == CLUMSY_COMMUNICATION_22_TO_30_FEET
    labels = {}
    for i in inside:
        if annotations[i]:
            measure, beat = measure_and_beat(rows[i].row)
            labels[measure, round(beat, 2)] = annotations[i]
    assert labels == CLUMSY_COMMUNICATION_22_TO_30_TECH
    assert not any(rows[i].ghost_tech for i in inside)


# Measures 1 to 3 of Samba Do Brasil (Wister MEGAPACK 2, Challenge 10, 130 BPM), the first notes of a chart
# written for brackets: [L D] twice in 8ths, then [D R] twice the same way, as a player reads both figures, two brackets.
# The first [L D] was a plain jump, and the second a BR+FS, the left foot taking Down from the right one.
SAMBA_DO_BRASIL_1_TO_3 = (
    (96, "000M"), (108, "M000"), (120, "000M"), (132, "M000"), (144, "000M"), (168, "1100"), (192, "1100"),
    (288, "M000"), (300, "000M"), (312, "M000"), (324, "000M"), (336, "M000"), (360, "0101"), (384, "0101"),
    (480, "1100"), (492, "0100"), (504, "1000"), (528, "0011"), (552, "MM00"))
TIMING_130_OPENING = simfile.Timing(offset=0.0, bpms=[(0.0, 130.0)])


@pytest.mark.parametrize("mirror", [False, True])
def test_the_same_jump_twice_to_open_a_bracket_chart_is_two_brackets(mirror):
    lines = list(mirrored_lines(SAMBA_DO_BRASIL_1_TO_3) if mirror else SAMBA_DO_BRASIL_1_TO_3)
    chart = chart_of([*lines, *((row + 576, line) for row, line in chart_from(BRACKET_WALK).rows.items())])
    _, rows, annotations = parity.analyze(chart, TIMING_130_OPENING)
    assert rows[0].bracket_style
    assert [feet_on_arrows(row) for row in rows[:4]] == (
        ["GG..", "GG..", ".D.D", ".D.D"] if not mirror else [".D.D", ".D.D", "GG..", "GG.."])
    assert annotations[:4] == [["BR"]] * 4
