"""A chart must play what the music plays: the known song of ``synth.py`` as a yardstick."""
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from autostepper import generate, simfile
from autostepper.simfile import ROWS_PER_BEAT, ROWS_PER_MEASURE

import synth

LEVELS = (4, 8, 11, 13)


@pytest.fixture(scope="module")
def analysis(tmp_path_factory):
    path = Path(tmp_path_factory.mktemp("synth")) / "synth.wav"
    sf.write(str(path), synth.make_song(), synth.SR)
    timing = simfile.Timing(offset=0.0, bpms=[(0.0, synth.BPM)])
    return generate.analyze_song(path, forced_timing=timing)


@pytest.fixture(scope="module")
def charts(analysis):
    return {meter: generate.generate_chart(analysis, generate.ChartRequest(slot="Challenge", meter=meter, seed=3))[0]
            for meter in LEVELS}


def steps(chart):
    return sorted(row for row, line in chart.rows.items() if any(ch in "124" for ch in line))


def per_measure(chart):
    counts = np.zeros(synth.MEASURES + 2, dtype=int)
    for row in steps(chart):
        counts[row // ROWS_PER_MEASURE] += 1
    return counts


@pytest.mark.parametrize("meter", LEVELS)
def test_silence_gets_no_step(charts, meter):
    assert per_measure(charts[meter])[list(synth.SILENCE)].sum() == 0


@pytest.mark.parametrize("meter", LEVELS)
def test_breakdown_stays_a_breakdown(charts, meter):
    counts = per_measure(charts[meter])
    breakdown = counts[list(synth.BREAKDOWN)].mean()
    groove = counts[list(synth.GROOVE) + list(synth.RETURN)].mean()
    assert breakdown <= 0.35 * groove, f"{breakdown} steps per measure in the breakdown, {groove} in the groove"


def test_streams_only_where_the_music_runs(charts):
    counts = per_measure(charts[13])
    running = set(synth.SIXTEENTHS) | set(synth.TWENTY_FOURTHS)
    for measure, count in enumerate(counts):
        if count >= 16:
            assert measure in running, f"stream in measure {measure}, where the music doesn't run"


def test_density_follows_the_melody(charts):
    for meter in (11, 13):
        counts = per_measure(charts[meter])
        assert counts[list(synth.SIXTEENTHS)].mean() > 1.3 * counts[list(synth.GROOVE)].mean()


def test_twenty_fourths_are_played_as_twenty_fourths(charts):
    for meter in (11, 13):
        rows = steps(charts[meter])
        played = [row for row in rows if row % ROWS_PER_BEAT in (8, 40)]
        inside = [row for row in played if row // ROWS_PER_MEASURE in synth.TWENTY_FOURTHS]
        assert len(inside) >= 8, f"level {meter}: {len(inside)} steps on 24ths"
        assert len(inside) >= 0.8 * len(played), "24ths outside the passage that plays them"
        # In that passage the straight 16ths would be wrong.
        wrong = [row for row in rows if row % ROWS_PER_BEAT in (12, 36) and row // ROWS_PER_MEASURE in synth.TWENTY_FOURTHS]
        assert len(wrong) <= 0.25 * len(inside)


def test_low_levels_simplify_rather_than_rush(charts):
    rows = steps(charts[4])
    assert all(row % ROWS_PER_BEAT in (0, 24) for row in rows)


def test_requested_level_holds(analysis):
    _, report = generate.generate_chart(analysis, generate.ChartRequest(slot="Hard", meter=10, seed=3))
    assert abs(report.rated - 10) <= 1.5


def test_focus_moves_steps_towards_the_chosen_voice(analysis):
    def on_melody_only(focus):
        chart, _ = generate.generate_chart(analysis, generate.ChartRequest(slot="Hard", meter=9, focus=focus, seed=3))
        index = analysis.score.index_of(np.array(steps(chart)))
        melody = np.maximum(analysis.score.voice["melody"][index], analysis.score.note_start[index]) >= 0.25
        drums = np.maximum(analysis.score.voice["kick"][index], analysis.score.voice["snare"][index]) >= 0.25
        return float((melody & ~drums).sum()) / index.size

    assert on_melody_only(1.0) > on_melody_only(0.0)
