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
