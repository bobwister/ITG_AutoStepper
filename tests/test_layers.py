"""The analysis must hear what a known synthetic song really plays."""
import numpy as np
import pytest

from autostepper import features, layers, score, simfile

import synth


@pytest.fixture(scope="module")
def heard():
    y = synth.make_song()
    return layers.analyze(y, synth.SR)


@pytest.fixture(scope="module")
def written(heard):
    timing = simfile.Timing(offset=0.0, bpms=[(0.0, synth.BPM)])
    return score.build_score(heard, timing, synth.MEASURES * simfile.ROWS_PER_MEASURE)


def voice_rows(written, name, measures, threshold=0.2):
    """Rows within a measure, with the number of measures where that voice attacks there."""
    found = {}
    values = written.voice[name]
    for i in np.flatnonzero(values >= threshold):
        row = int(written.rows[i])
        if row // simfile.ROWS_PER_MEASURE in measures:
            key = row % simfile.ROWS_PER_MEASURE
            found[key] = found.get(key, 0) + 1
    return found


def level_in(heard, name, measures):
    frames = np.arange(heard.frames) * heard.dt
    mask = (frames >= measures[0] * synth.MEASURE) & (frames < (measures[-1] + 1) * synth.MEASURE)
    return float(heard.level[name][mask].mean())


def test_kick_and_snare_are_told_apart(written):
    kicks = voice_rows(written, "kick", synth.GROOVE)
    snares = voice_rows(written, "snare", synth.GROOVE)
    count = len(synth.GROOVE)
    # Kick on beats 1 and 3, snare on beats 2 and 4, in nearly every measure.
    assert kicks.get(0, 0) >= count - 1 and kicks.get(96, 0) >= count - 1
    assert snares.get(48, 0) >= count - 1 and snares.get(144, 0) >= count - 1
    assert kicks.get(48, 0) <= 1 and kicks.get(144, 0) <= 1


def test_hats_are_their_own_voice(written):
    hats = voice_rows(written, "hat", synth.GROOVE)
    # Off-beat 8ths only come from hats in this song.
    assert hats.get(24, 0) >= len(synth.GROOVE) - 1
    assert voice_rows(written, "kick", synth.GROOVE).get(24, 0) <= 1
    assert voice_rows(written, "bass", synth.GROOVE).get(24, 0) <= 1


def test_breakdown_is_heard_as_voices_leaving(heard):
    assert level_in(heard, "drums", synth.GROOVE) - level_in(heard, "drums", synth.BREAKDOWN) > 0.25
    assert level_in(heard, "bass", synth.GROOVE) - level_in(heard, "bass", synth.BREAKDOWN) > 0.2


def test_silence_has_no_attack(written):
    for name in layers.ONSET_LAYERS:
        assert not voice_rows(written, name, synth.SILENCE), name


def melody_values(written, measures):
    """Count melody attacks by rhythmic value."""
    rows = voice_rows(written, "melody", measures)
    note_rows = {}
    for i in np.flatnonzero(written.note_start > 0):
        row = int(written.rows[i])
        if row // simfile.ROWS_PER_MEASURE in measures:
            note_rows[row % simfile.ROWS_PER_MEASURE] = 1
    merged = {key: rows.get(key, 0) + note_rows.get(key, 0) for key in set(rows) | set(note_rows)}
    totals = {"16": 0, "24": 0}
    for row, value in merged.items():
        offset = row % simfile.ROWS_PER_BEAT
        if offset in (12, 36):
            totals["16"] += value
        elif offset in (8, 40):
            totals["24"] += value
    return totals


def test_sixteenths_read_as_sixteenths(written):
    totals = melody_values(written, synth.SIXTEENTHS)
    assert totals["16"] > 3 * max(totals["24"], 1)


def test_twenty_fourths_read_as_twenty_fourths(written):
    totals = melody_values(written, synth.TWENTY_FOURTHS)
    assert totals["24"] > 3 * max(totals["16"], 1)


def test_melody_notes_have_the_right_pitch(heard):
    starts = [n for n in heard.notes if synth.SIXTEENTHS[0] * synth.MEASURE <= n.start < (synth.SIXTEENTHS[-1] + 1) * synth.MEASURE]
    assert len(starts) >= 0.6 * 16 * len(synth.SIXTEENTHS)
    scale = np.array(sorted(set(synth.SCALE)), dtype=float)
    distances = [np.min(np.abs(scale - n.pitch)) for n in starts]
    assert np.median(distances) < 0.5


def test_sustained_note_keeps_its_length(heard):
    # The chord of the breakdown lasts a measure: no note should be cut into pieces of 16ths.
    notes = [n for n in heard.notes if synth.BREAKDOWN[0] * synth.MEASURE <= n.start < (synth.BREAKDOWN[-1] + 1) * synth.MEASURE]
    if notes:
        assert np.median([n.end - n.start for n in notes]) > synth.BEAT


def test_groove_reading_tells_a_song_apart_from_noise(written):
    context = features.ScoreContext(written)
    beat_of = lambda measure: measure * 4
    sixteenth_passage = context.groove["16"][beat_of(synth.SIXTEENTHS[1])]
    groove_passage = context.groove["16"][beat_of(synth.GROOVE[3])]
    twenty_fourth_passage = context.groove["24"][beat_of(synth.TWENTY_FOURTHS[1])]
    assert sixteenth_passage > groove_passage
    assert twenty_fourth_passage > context.groove["24"][beat_of(synth.GROOVE[3])]
