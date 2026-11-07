"""Grid-level musical features.

Every candidate position of the chart (a "slot") gets a vector describing what
happens in the music at that instant and around it, and every measure gets a summary
of what each voice plays in it. The same features train the models on human charts
and drive generation on new songs.

Slots are the 4ths, 8ths, 12ths and 16ths, plus the 24ths and 32nds where the score
hears an attack: they are too many to consider everywhere, and a step there without
any sound would never be a good idea.
"""
from __future__ import annotations

import numpy as np
from scipy import ndimage

from .audio import Spectral
from .score import GRID, GRID_INDEX, GRID_SIZE, Score, attack_strength
from .simfile import ROWS_PER_BEAT, ROWS_PER_MEASURE, Timing

SLOT_OFFSETS = (0, 12, 16, 24, 32, 36)  # rows within a beat: 4th, 16th, 12th, 8th, 12th, 16th
FINE_OFFSETS = (6, 8, 18, 30, 40, 42)   # 32nd, 24th, 32nd, 32nd, 24th, 32nd
BEAT_CLASS = {0: 0, 24: 1, 12: 2, 36: 2, 16: 3, 32: 3, 8: 4, 40: 4, 6: 5, 18: 5, 30: 5, 42: 5}
LIT = 0.25          # attack strength from which a position counts as played
PLAYABLE = 0.35     # and from which it is worth a step on its own

BAND_NAMES = ("sub", "low", "mid", "high", "air")
VOICES = ("kick", "snare", "hat", "bass", "melody")

FEATURE_NAMES = (
    "meter", "bpm", "beat_class", "row_in_measure", "beat_in_measure", "song_progress",
    # Onset strength at the slot
    "flux", "sub", "low", "mid", "high", "air",
    # Rhythm context: previous and next slot of the same grid
    "flux_prev", "flux_next", "sub_prev", "sub_next", "mid_prev", "mid_next",
    "contrast",
    # The same slot in neighbouring bars: music is built from repetition
    "flux_bar_prev", "flux_bar_next", "sub_bar_prev", "sub_bar_next", "mid_bar_prev", "mid_bar_next",
    # Bar-level activity of each subdivision
    "bar_4th", "bar_8th", "bar_16th", "bar_12th", "beat_16th", "beat_12th",
    # Loudness and tonal content
    "energy", "energy_bar", "energy_rank", "energy_slope", "low_share", "high_share",
    "harmonic", "harmonic_next", "centroid", "busy_beat", "busy_bar",
    # Sustain: is this the start of something that keeps ringing?
    "sustain_1", "sustain_2", "flux_after_1", "flux_after_2",
    # What each separated voice attacks here
    "v_kick", "v_snare", "v_hat", "v_bass", "v_melody", "v_note", "v_attack", "v_attack_rel",
    "v_attack_bar_prev", "v_attack_bar_next", "v_attack_2bar_prev",
    "v_gap_before", "v_gap_after",
    # How busy each voice is around here
    "beat_attacks", "bar_attacks", "bar_attacks_hat", "bar_kick", "bar_snare", "bar_hat", "bar_bass", "bar_melody",
    # Which voices are playing, and how the measure compares with the song
    "level_drums", "level_bass", "level_melody", "level_mix",
    "delta_drums", "delta_bass", "delta_melody", "delta_mix", "delta_mix_prev", "delta_mix_next",
    # The melody note starting here
    "note_beats", "note_interval", "note_direction",
    # The rhythmic language of the passage and of the song
    "groove_16", "groove_12", "groove_24", "groove_32", "song_12", "song_24",
)
FEATURE_INDEX = {name: i for i, name in enumerate(FEATURE_NAMES)}


def slot_rows(last_row: int, first_row: int = 0) -> np.ndarray:
    """All 16th and 12th note rows between two rows."""
    first_beat = first_row // ROWS_PER_BEAT
    last_beat = last_row // ROWS_PER_BEAT + 1
    beats = np.arange(first_beat, last_beat)
    rows = (beats[:, None] * ROWS_PER_BEAT + np.array(SLOT_OFFSETS)).ravel()
    return rows[(rows >= first_row) & (rows <= last_row)]


def candidate_rows(score: Score, last_row: int) -> np.ndarray:
    """Plain slots everywhere, and the fine ones only where something attacks."""
    plain = slot_rows(last_row)
    played = np.maximum(attack_strength(score, include_hat=True), 0.0) >= LIT
    fine = score.rows[played & np.isin(score.rows % ROWS_PER_BEAT, FINE_OFFSETS) & (score.rows <= last_row)]
    return np.sort(np.concatenate([plain, fine]))


def rows_to_seconds(rows: np.ndarray, timing: Timing) -> np.ndarray:
    if timing.is_constant_bpm() and not timing.stops and not timing.delays and not timing.warps:
        return rows / ROWS_PER_BEAT * 60.0 / timing.bpms[0][1] - timing.offset
    return np.array([timing.row_to_sec(int(row)) for row in rows])


def beat_lengths(rows: np.ndarray, timing: Timing) -> np.ndarray:
    """Seconds per beat at each row."""
    if timing.is_constant_bpm():
        return np.full(rows.size, 60.0 / timing.bpms[0][1])
    beats = np.array(timing._beats)
    spb = np.array(timing._spb)
    index = np.clip(np.searchsorted(beats, rows / ROWS_PER_BEAT, side="right") - 1, 0, spb.size - 1)
    values = spb[index]
    return np.where(values > 0, values, 60.0 / timing.display_bpm()[1])


def _per_measure(values: np.ndarray, reducer=np.mean) -> np.ndarray:
    """Group a per-position array by measure. Trailing positions of a partial bar are padded."""
    size = GRID_SIZE * 4
    count = int(np.ceil(values.size / size))
    padded = np.zeros(count * size, dtype=values.dtype)
    padded[:values.size] = values
    return reducer(padded.reshape(count, size), axis=1)


class ScoreContext:
    """Everything derived from a score, once per song and timing."""

    def __init__(self, score: Score) -> None:
        self.score = score
        self.attack = attack_strength(score)
        self.attack_hat = attack_strength(score, include_hat=True)
        self.lit = self.attack >= LIT

        self.neighbourhood = ndimage.maximum_filter1d(self.attack, size=2 * GRID_SIZE + 1, mode="nearest")
        self.bar_counts = {name: _per_measure((score.voice[name] >= LIT).astype(np.float32), np.sum) for name in VOICES}
        self.bar_attacks = _per_measure(self.lit.astype(np.float32), np.sum)
        self.bar_attacks_hat = _per_measure((self.attack_hat >= LIT).astype(np.float32), np.sum)
        self.playable = self._playable_notes()

        measure_level = {name: _per_measure(curve) for name, curve in score.level.items()}
        self.measure_level = measure_level
        # A level against the loud parts of this song: the same -6 dB means a lot in a
        # song that never moves, and nothing in one that breathes.
        self.delta = {name: curve - float(np.percentile(curve, 80)) for name, curve in measure_level.items()}

        # Distance in beats to the previous and next attack.
        positions = np.flatnonzero(self.lit)
        beat_position = score.rows / ROWS_PER_BEAT
        if positions.size:
            attack_beats = beat_position[positions]
            after = np.searchsorted(attack_beats, beat_position, side="right")
            before = after - 1
            self.gap_before = np.where(before >= 0, beat_position - attack_beats[np.clip(before, 0, None)], 16.0)
            self.gap_after = np.where(after < attack_beats.size,
                                      attack_beats[np.minimum(after, attack_beats.size - 1)] - beat_position, 16.0)
            # Attacks exactly at a position must see past themselves.
            self.gap_before = np.where(self.lit, self._previous_gap(beat_position, positions), self.gap_before)
        else:
            self.gap_before = self.gap_after = np.full(score.rows.size, 16.0)

        # Interval from the previous melody note.
        self.note_interval = np.zeros(score.rows.size, dtype=np.float32)
        starts = np.flatnonzero(score.note_pitch > 0)
        if starts.size > 1:
            self.note_interval[starts[1:]] = np.diff(score.note_pitch[starts])

        # Share of the attacks that fall on each rhythmic family, around each beat and overall.
        beats = self.attack.size // GRID_SIZE
        matrix = self.attack[:beats * GRID_SIZE].reshape(beats, GRID_SIZE)
        family = lambda rows: matrix[:, [GRID_INDEX[row] for row in rows]].sum(axis=1)
        plain = family((0, 24))
        self.family = {"16": family((12, 36)), "12": family((16, 32)), "24": family((8, 40)), "32": family((6, 18, 30, 42))}
        total = plain + sum(self.family.values()) + 1e-3
        width = 33  # beats: about two measures on each side
        self.groove = {name: ndimage.uniform_filter1d(curve, size=width, mode="nearest")
                       / ndimage.uniform_filter1d(total, size=width, mode="nearest")
                       for name, curve in self.family.items()}
        grand_total = float(total.sum())
        self.song_share = {name: float(curve.sum()) / grand_total for name, curve in self.family.items()}

    def _playable_notes(self) -> np.ndarray:
        """How many attacks each measure offers to the feet.

        A beat is played in one rhythmic value at a time, so it counts for its best
        value: this tells a measure that really runs from one where attacks are merely
        scattered. Stepartists rarely write more notes than this (see docs/ANALYSE.md).
        """
        size = self.attack.size
        beats = size // GRID_SIZE
        lit = (self.attack[:beats * GRID_SIZE] >= PLAYABLE).reshape(beats, GRID_SIZE)
        count = lambda rows: lit[:, [GRID_INDEX[row] for row in rows]].sum(axis=1)
        straight = count((0, 12, 24, 36))
        triplet = count((0, 16, 32))
        # A stray peak doesn't make a beat of 24ths or 32nds: it takes several, and no 16th.
        is_sextuplet = (count((8, 40)) >= 1) & (count((8, 16, 32, 40)) >= 2) & (count((12, 36)) == 0)
        sextuplet = np.where(is_sextuplet, count((0, 8, 16, 24, 32, 40)), 0)
        thirty_second = np.where(count((6, 18, 30, 42)) >= 3, count((0, 6, 12, 18, 24, 30, 36, 42)), 0)
        best = np.maximum.reduce([straight, triplet, sextuplet, thirty_second]).astype(np.float32)
        measures = int(np.ceil(beats / 4)) if beats else 1
        padded = np.zeros(measures * 4, dtype=np.float32)
        padded[:beats] = best
        total = padded.reshape(measures, 4).sum(axis=1)
        wanted = int(np.ceil(size / (GRID_SIZE * 4)))
        return np.resize(total, wanted) if total.size != wanted else total

    @staticmethod
    def _previous_gap(beat_position: np.ndarray, positions: np.ndarray) -> np.ndarray:
        out = np.full(beat_position.size, 16.0)
        if positions.size > 1:
            out[positions[1:]] = np.diff(beat_position[positions])
        return out


class FeatureExtractor:
    """Pre-computes song-wide curves once; extraction is then cheap for any timing."""

    def __init__(self, spectral: Spectral) -> None:
        self.spectral = spectral
        self.dt = spectral.hop / spectral.sr
        radius = 5  # frames: about +/-15 ms of tolerance, the game's Fantastic window
        self.flux = ndimage.maximum_filter1d(spectral.flux, size=radius)
        self.bands = {n: ndimage.maximum_filter1d(spectral.band_flux[n], size=radius) for n in BAND_NAMES}
        rms_db = 20.0 * np.log10(spectral.rms / (np.percentile(spectral.rms, 95) + 1e-9) + 1e-5)
        self.energy = np.clip(1.0 + rms_db / 40.0, 0.0, 1.3).astype(np.float32)
        self.low_power = spectral.band_energy["sub"] + spectral.band_energy["low"]
        self.high_power = spectral.band_energy["high"] + spectral.band_energy["air"]
        self.centroid = np.log2(np.maximum(spectral.centroid, 40.0)).astype(np.float32) / 14.0
        self.harmonic = spectral.harmonic
        self.frames = spectral.flux.size

    def _at(self, curve: np.ndarray, seconds: np.ndarray) -> np.ndarray:
        index = np.round(seconds / self.dt).astype(int)
        return curve[np.clip(index, 0, self.frames - 1)] * ((index >= 0) & (index < self.frames))

    def _window_mean(self, curve: np.ndarray, start: np.ndarray, stop: np.ndarray) -> np.ndarray:
        cumulative = np.concatenate([[0.0], np.cumsum(curve, dtype=np.float64)])
        a = np.clip(np.round(start / self.dt).astype(int), 0, self.frames)
        b = np.clip(np.round(stop / self.dt).astype(int), 0, self.frames)
        return (cumulative[b] - cumulative[a]) / np.maximum(b - a, 1)

    def extract(self, rows: np.ndarray, timing: Timing, context: ScoreContext, meter: float = 0.0) -> np.ndarray:
        rows = np.asarray(rows, dtype=np.int64)
        seconds = rows_to_seconds(rows, timing)
        spb = beat_lengths(rows, timing)
        sixteenth = spb / 4.0
        beat_row = rows % ROWS_PER_BEAT
        measure_row = rows % ROWS_PER_MEASURE
        duration = self.spectral.duration
        out = np.zeros((rows.size, len(FEATURE_NAMES)), dtype=np.float32)
        put = lambda name, value: out.__setitem__((slice(None), FEATURE_INDEX[name]), value)

        put("meter", meter)
        put("bpm", 60.0 / spb)
        lookup = np.zeros(ROWS_PER_BEAT, dtype=np.float32)
        for row, value in BEAT_CLASS.items():
            lookup[row] = value
        put("beat_class", lookup[beat_row])
        put("row_in_measure", measure_row)
        put("beat_in_measure", measure_row // ROWS_PER_BEAT)
        put("song_progress", seconds / max(duration, 1.0))

        put("flux", self._at(self.flux, seconds))
        for name in BAND_NAMES:
            put(name, self._at(self.bands[name], seconds))

        # Grid neighbours, one value of the same family away.
        spacing_lookup = np.full(ROWS_PER_BEAT, 0.25, dtype=np.float64)
        for row in (16, 32):
            spacing_lookup[row] = 1.0 / 3.0
        for row in (8, 40):
            spacing_lookup[row] = 1.0 / 6.0
        for row in (6, 18, 30, 42):
            spacing_lookup[row] = 1.0 / 8.0
        spacing = spacing_lookup[beat_row] * spb
        put("flux_prev", self._at(self.flux, seconds - spacing))
        put("flux_next", self._at(self.flux, seconds + spacing))
        put("sub_prev", self._at(self.bands["sub"], seconds - spacing))
        put("sub_next", self._at(self.bands["sub"], seconds + spacing))
        put("mid_prev", self._at(self.bands["mid"], seconds - spacing))
        put("mid_next", self._at(self.bands["mid"], seconds + spacing))
        # Slot sharpness: onset at the slot versus halfway to the neighbours.
        between = np.maximum(self._at(self.spectral.flux, seconds - spacing / 2.0),
                             self._at(self.spectral.flux, seconds + spacing / 2.0))
        put("contrast", out[:, FEATURE_INDEX["flux"]] - between)

        measure = spb * 4.0
        put("flux_bar_prev", self._at(self.flux, seconds - measure))
        put("flux_bar_next", self._at(self.flux, seconds + measure))
        put("sub_bar_prev", self._at(self.bands["sub"], seconds - measure))
        put("sub_bar_next", self._at(self.bands["sub"], seconds + measure))
        put("mid_bar_prev", self._at(self.bands["mid"], seconds - measure))
        put("mid_bar_next", self._at(self.bands["mid"], seconds + measure))

        # Bar-level subdivision activity, computed on a clean per-measure grid.
        measure_index = rows // ROWS_PER_MEASURE
        last_measure = int(measure_index.max()) + 1 if rows.size else 1
        measure_rows = np.arange(last_measure)[:, None] * ROWS_PER_MEASURE + np.arange(0, ROWS_PER_MEASURE, 4)
        grid_rows = measure_rows.ravel()
        grid_flux = self._at(self.flux, rows_to_seconds(grid_rows, timing)).reshape(measure_rows.shape)
        offsets = np.arange(0, ROWS_PER_MEASURE, 4)
        pick = lambda condition: grid_flux[:, condition(offsets)].mean(axis=1)
        bar_4th = pick(lambda o: o % 48 == 0)
        bar_8th = pick(lambda o: o % 48 == 24)
        bar_16th = pick(lambda o: np.isin(o % 48, (12, 36)))
        bar_12th = pick(lambda o: np.isin(o % 48, (16, 32)))
        put("bar_4th", bar_4th[measure_index])
        put("bar_8th", bar_8th[measure_index])
        put("bar_16th", bar_16th[measure_index])
        put("bar_12th", bar_12th[measure_index])

        beat_index = rows // ROWS_PER_BEAT
        beat_grid = np.arange(int(beat_index.max()) + 1 if rows.size else 1)[:, None] * ROWS_PER_BEAT
        beat_times = lambda offset: rows_to_seconds((beat_grid + offset).ravel(), timing)
        beat_16th = np.maximum(self._at(self.flux, beat_times(12)), self._at(self.flux, beat_times(36)))
        beat_12th = np.maximum(self._at(self.flux, beat_times(16)), self._at(self.flux, beat_times(32)))
        put("beat_16th", beat_16th[beat_index])
        put("beat_12th", beat_12th[beat_index])

        put("energy", self._at(self.energy, seconds))
        energy_bar = self._window_mean(self.energy, seconds - measure / 2.0, seconds + measure / 2.0)
        put("energy_bar", energy_bar)
        order = np.argsort(np.argsort(energy_bar))
        put("energy_rank", order / max(rows.size - 1, 1))
        put("energy_slope",
            self._window_mean(self.energy, seconds, seconds + 2.0 * measure)
            - self._window_mean(self.energy, seconds - 2.0 * measure, seconds))
        low = self._at(self.low_power, seconds)
        high = self._at(self.high_power, seconds)
        put("low_share", low / (low + high + 1e-6))
        put("high_share", high / (low + high + 1e-6))
        put("harmonic", self._at(self.harmonic, seconds))
        put("harmonic_next", self._window_mean(self.harmonic, seconds, seconds + spb))
        put("centroid", self._at(self.centroid, seconds))
        put("busy_beat", self._window_mean(self.spectral.flux, seconds - spb / 2.0, seconds + spb / 2.0))
        put("busy_bar", self._window_mean(self.spectral.flux, seconds - measure / 2.0, seconds + measure / 2.0))

        # How much sound is sustained and how little attacks happen right after.
        energy_now = out[:, FEATURE_INDEX["energy"]]
        put("sustain_1", self._window_mean(self.energy, seconds + sixteenth, seconds + spb) - energy_now)
        put("sustain_2", self._window_mean(self.energy, seconds + spb, seconds + 2.0 * spb) - energy_now)
        put("flux_after_1", self._window_mean(self.spectral.flux, seconds + sixteenth, seconds + spb))
        put("flux_after_2", self._window_mean(self.spectral.flux, seconds + spb, seconds + 2.0 * spb))

        self._score_features(put, rows, context)
        return out

    @staticmethod
    def _score_features(put, rows: np.ndarray, context: ScoreContext) -> None:
        score = context.score
        size = score.rows.size
        index = np.clip(score.index_of(rows), 0, size - 1)
        at_bar = lambda curve, shift: curve[np.clip(index + shift * GRID_SIZE * 4, 0, size - 1)] * (
            (index + shift * GRID_SIZE * 4 >= 0) & (index + shift * GRID_SIZE * 4 < size))
        for name in VOICES:
            put(f"v_{name}", score.voice[name][index])
        put("v_note", score.note_start[index])
        attack = context.attack[index]
        put("v_attack", attack)
        put("v_attack_rel", attack / (context.neighbourhood[index] + 1e-3))
        put("v_attack_bar_prev", at_bar(context.attack, -1))
        put("v_attack_bar_next", at_bar(context.attack, 1))
        put("v_attack_2bar_prev", at_bar(context.attack, -2))
        put("v_gap_before", np.minimum(context.gap_before[index], 16.0))
        put("v_gap_after", np.minimum(context.gap_after[index], 16.0))

        beats = size // GRID_SIZE
        beat_counts = context.lit[:beats * GRID_SIZE].reshape(beats, GRID_SIZE).sum(axis=1)
        put("beat_attacks", beat_counts[np.clip(index // GRID_SIZE, 0, beats - 1)])
        measure = np.clip(index // (GRID_SIZE * 4), 0, context.bar_attacks.size - 1)
        put("bar_attacks", context.bar_attacks[measure])
        put("bar_attacks_hat", context.bar_attacks_hat[measure])
        for name in VOICES:
            put(f"bar_{name}", context.bar_counts[name][measure])
        for name in ("drums", "bass", "melody", "mix"):
            put(f"level_{name}", score.level[name][index])
        for name in ("drums", "bass", "melody", "mix"):
            put(f"delta_{name}", context.delta[name][measure])
        put("delta_mix_prev", context.delta["mix"][np.maximum(measure - 1, 0)])
        put("delta_mix_next", context.delta["mix"][np.minimum(measure + 1, context.delta["mix"].size - 1)])
        put("note_beats", np.minimum(score.note_beats[index], 32.0))
        interval = context.note_interval[index]
        put("note_interval", np.abs(interval))
        put("note_direction", np.sign(interval))
        beat = np.clip(index // GRID_SIZE, 0, beats - 1)
        for name in ("16", "12", "24", "32"):
            put(f"groove_{name}", context.groove[name][beat])
        put("song_12", context.song_share["12"])
        put("song_24", context.song_share["24"])


# ---------------------------------------------------------------------------
# Measure summaries
# ---------------------------------------------------------------------------
VALUE_ROWS = {"4th": (0,), "8th": (24,), "16th": (12, 36), "12th": (16, 32), "fine": (6, 8, 18, 30, 40, 42)}
_MEASURE_VOICE_NAMES = tuple(f"{voice}_{value}" for voice in VOICES + ("note", "attack") for value in VALUE_ROWS)
MEASURE_FEATURES = (
    "meter", "bpm", "progress", "phrase_4", "phrase_8", "to_first_sound", "to_last_sound",
    *_MEASURE_VOICE_NAMES,
    "kick_power", "snare_power", "hat_power", "bass_power", "melody_power", "note_power", "attack_power",
    "attack_power_prev", "attack_power_next", "attack_power_around", "attack_share",
    "run_16", "longest_gap", "first_attack",
    "level_drums", "level_bass", "level_melody", "level_mix", "lowest_mix",
    "delta_drums", "delta_bass", "delta_melody", "delta_mix", "delta_mix_prev", "delta_mix_next", "delta_mix_around",
    "drums_rise", "melody_rise", "mix_rise",
    "melody_notes", "melody_range", "melody_mean_beats", "melody_longest_beats",
    "groove_16", "groove_12", "groove_24", "groove_32",
    "song_power", "song_power_spread", "song_drums_share", "song_12", "song_24", "song_seconds",
    "repeat_score", "flux_power",
)
MEASURE_INDEX = {name: i for i, name in enumerate(MEASURE_FEATURES)}


def measure_features(context: ScoreContext, timing: Timing, meter: float, duration: float,
                     first_sound: float, last_sound: float, repeat_score: np.ndarray | None = None,
                     flux: np.ndarray | None = None) -> np.ndarray:
    """One row per measure: what each voice plays there, and how that compares with the song."""
    score = context.score
    per_measure = GRID_SIZE * 4
    count = int(np.ceil(score.rows.size / per_measure))
    out = np.zeros((count, len(MEASURE_FEATURES)), dtype=np.float32)
    put = lambda name, value: out.__setitem__((slice(None), MEASURE_INDEX[name]), value)

    def matrix(values: np.ndarray) -> np.ndarray:
        padded = np.zeros(count * per_measure, dtype=np.float32)
        padded[:values.size] = values
        return padded.reshape(count, per_measure)

    offsets = np.tile(np.array(GRID), 4)
    tops = score.rows[::per_measure].astype(np.int64)
    seconds = rows_to_seconds(tops, timing)
    spb = beat_lengths(tops, timing)
    put("meter", meter)
    put("bpm", 60.0 / spb)
    put("progress", seconds / max(duration, 1.0))
    measure_number = np.arange(count)
    put("phrase_4", measure_number % 4)
    put("phrase_8", measure_number % 8)
    put("to_first_sound", (seconds - first_sound) / (4.0 * spb))
    put("to_last_sound", (last_sound - seconds) / (4.0 * spb))

    sources = {name: score.voice[name] for name in VOICES}
    sources["note"] = score.note_start
    sources["attack"] = context.attack
    for voice, values in sources.items():
        grid = matrix(values)
        lit = grid >= LIT
        for value, value_rows in VALUE_ROWS.items():
            put(f"{voice}_{value}", lit[:, np.isin(offsets, value_rows)].sum(axis=1))
        put(f"{voice}_power", grid.sum(axis=1))

    power = out[:, MEASURE_INDEX["attack_power"]]
    put("attack_power_prev", np.concatenate([[0.0], power[:-1]]))
    put("attack_power_next", np.concatenate([power[1:], [0.0]]))
    around = ndimage.uniform_filter1d(power, size=5, mode="nearest")
    put("attack_power_around", around)
    put("attack_share", power / (float(power.mean()) + 1e-3))

    attack_grid = matrix(context.attack) >= LIT
    # Longest run of consecutive 16ths played: what a stream can really lean on.
    sixteenth_columns = np.isin(offsets, (0, 12, 24, 36))
    straight = attack_grid[:, sixteenth_columns]
    runs = np.zeros(count)
    gaps = np.zeros(count)
    firsts = np.zeros(count)
    for m in range(count):
        best = length = 0
        for value in straight[m]:
            length = length + 1 if value else 0
            best = max(best, length)
        runs[m] = best
        lit_positions = np.flatnonzero(attack_grid[m])
        if lit_positions.size:
            rows_here = score.rows[lit_positions + m * per_measure] % ROWS_PER_MEASURE if lit_positions[-1] + m * per_measure < score.rows.size else None
            if rows_here is not None:
                edges = np.concatenate([rows_here, [ROWS_PER_MEASURE]])
                gaps[m] = max(rows_here[0], np.diff(edges).max()) / ROWS_PER_BEAT
                firsts[m] = rows_here[0] / ROWS_PER_BEAT
            else:
                gaps[m], firsts[m] = 4.0, 4.0
        else:
            gaps[m], firsts[m] = 4.0, 4.0
    put("run_16", runs)
    put("longest_gap", gaps)
    put("first_attack", firsts)

    levels = context.measure_level
    delta = context.delta
    trim = lambda curve: np.resize(curve, count) if curve.size != count else curve
    for name in ("drums", "bass", "melody", "mix"):
        put(f"level_{name}", trim(levels[name]))
        put(f"delta_{name}", trim(delta[name]))
    put("lowest_mix", matrix(score.level["mix"]).min(axis=1))
    mix = trim(delta["mix"])
    put("delta_mix_prev", np.concatenate([[mix[0]], mix[:-1]]))
    put("delta_mix_next", np.concatenate([mix[1:], [mix[-1]]]))
    put("delta_mix_around", ndimage.uniform_filter1d(mix, size=9, mode="nearest"))
    for name, source in (("drums_rise", "drums"), ("melody_rise", "melody"), ("mix_rise", "mix")):
        curve = trim(levels[source])
        put(name, np.concatenate([[0.0], np.diff(curve)]))

    notes = matrix((score.note_pitch > 0).astype(np.float32))
    pitch = matrix(score.note_pitch)
    beats_grid = matrix(score.note_beats)
    put("melody_notes", notes.sum(axis=1))
    voiced = pitch > 0
    span = np.where(voiced.any(axis=1), np.ma.masked_where(~voiced, pitch).max(axis=1).filled(0.0)
                    - np.ma.masked_where(~voiced, pitch).min(axis=1).filled(0.0), 0.0)
    put("melody_range", span)
    put("melody_mean_beats", beats_grid.sum(axis=1) / np.maximum(notes.sum(axis=1), 1.0))
    put("melody_longest_beats", np.minimum(beats_grid.max(axis=1), 32.0))

    beats = np.arange(count)[:, None] * 4 + np.arange(4)
    limit = context.groove["16"].size - 1
    for name in ("16", "12", "24", "32"):
        put(f"groove_{name}", context.groove[name][np.minimum(beats, limit)].mean(axis=1))

    put("song_power", float(power.mean()))
    put("song_power_spread", float(power.std()))
    put("song_drums_share", float((trim(delta["drums"]) > -0.1).mean()))
    put("song_12", context.song_share["12"])
    put("song_24", context.song_share["24"])
    put("song_seconds", duration)
    if repeat_score is not None:
        put("repeat_score", np.resize(repeat_score, count))
    if flux is not None:
        put("flux_power", np.resize(flux, count))
    return out


def measure_flux(extractor: FeatureExtractor, timing: Timing, measures: int) -> np.ndarray:
    """Mean onset strength on the 16th grid of each measure."""
    rows = (np.arange(measures)[:, None] * ROWS_PER_MEASURE + np.arange(0, ROWS_PER_MEASURE, 12)).ravel()
    values = extractor._at(extractor.flux, rows_to_seconds(rows, timing))
    return values.reshape(measures, -1).mean(axis=1)
