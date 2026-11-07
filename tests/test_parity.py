"""Foot assignment and technique counts on small, hand-checked patterns."""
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


def feet_of(chart: simfile.Chart, timing=TIMING_140, engine: bool = False) -> list[str]:
    """One entry per row: the feet hitting its notes, "G", "D" or "GD" for a jump."""
    _, rows, _ = parity.analyze(chart, timing, engine=engine)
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


def test_long_run_alone_on_up_or_down_is_left_to_the_engine():
    chart = chart_from("U L D U U U U R")
    _, rows, _ = parity.analyze(chart, TIMING_170)
    assert not any(row.jack_chain for row in rows)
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


def test_adjacent_jump_in_a_stream_is_a_bracket():
    assert feet_of(chart_from("R D D D UR U U U R"))[4] == "D"
    assert feet_of(chart_from("L D D D LU U U U L"))[4] == "G"


def test_pair_ending_on_a_hold_head_is_not_forced_into_a_footswitch():
    # The foot on the head must stay there, so the next arrow belongs to the other foot.
    chart = simfile.Chart()
    for row, line in ((192, "0001"), (204, "1000"), (216, "0100"), (228, "0400"), (252, "1300"), (264, "0010")):
        chart.rows[row] = line
    _, rows, _ = parity.analyze(chart, TIMING_140)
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


def test_adjacent_jump_on_the_same_side_stays_with_the_same_foot():
    # Left+Up then Left+Down: both belong to the left foot, the rule has nothing to say.
    chart = chart_of(((192, "0001"), (216, "1010"), (240, "1100"), (264, "0001")))
    assert feet_of(chart, TIMING) == "D G G D".split()


def _bracket_then_notes(first_where: dict, count: int, gap: float = 0.2) -> list:
    bracket = parity.Row(0.0, 0.0, 0, note_mask=0b0011, parity_notes=2)
    for foot, column in first_where.items():
        bracket.where[foot] = column
    return [bracket] + [parity.Row(gap * (n + 1), 0.0, 0, note_mask=0b0010) for n in range(count)]


BRACKET_WHERE = {parity.LEFT_HEEL: 1, parity.LEFT_TOE: 0}


def test_notes_after_a_bracket_are_flagged_but_not_after_a_two_feet_jump():
    rows = _bracket_then_notes(BRACKET_WHERE, 3)
    assert parity._mark_bracket_runs(rows)
    assert [row.bracket_run for row in rows] == [False, True, True, True]
    rows = _bracket_then_notes({parity.LEFT_HEEL: 0, parity.RIGHT_HEEL: 1}, 3)
    assert not parity._mark_bracket_runs(rows)


def test_notes_after_a_bracket_stop_being_flagged_when_too_slow_or_too_many():
    assert not parity._mark_bracket_runs(_bracket_then_notes(BRACKET_WHERE, 3, gap=parity.FOOTSWITCH_CUTOFF))
    assert not parity._mark_bracket_runs(_bracket_then_notes(BRACKET_WHERE, parity.MAX_RUN + 1))


def test_a_sequence_of_jacks_wins_over_the_notes_after_a_bracket():
    # The burst on Right makes jacks of the Up notes that touch it, even right after a bracket.
    chart = chart_from("UR U U U R R R")
    _, rows, annotations = parity.analyze(chart, TIMING_140)
    assert not any(row.bracket_run for row in rows)
    assert len({foot for foot in feet_of(chart)[1:4]}) == 1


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
    assert annotations[4] == ["DS", "KS"]
    assert annotations[2] == ["FS"]  # a tap followed by a hold head stays a plain footswitch
    assert counts["kickswitches"] == 2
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
    assert annotations[3] == annotations[9] == ["DS", "KS"]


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
