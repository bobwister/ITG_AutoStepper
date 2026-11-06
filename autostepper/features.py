"""Grid-level musical features.

Every candidate position of the chart (a "slot": a 16th or a 12th of a beat) gets
a vector describing what happens in the music at that instant and around it. The
same features train the models on human charts and drive generation on new songs.
"""
from __future__ import annotations

import numpy as np
from scipy import ndimage

from .audio import Spectral
from .simfile import ROWS_PER_BEAT, ROWS_PER_MEASURE, Timing

SLOT_OFFSETS = (0, 12, 16, 24, 32, 36)  # rows within a beat: 4th, 16th, 12th, 8th, 12th, 16th
BEAT_CLASS = {0: 0, 24: 1, 12: 2, 36: 2, 16: 3, 32: 3}  # 0 = 4th, 1 = 8th, 2 = 16th, 3 = 12th

BAND_NAMES = ("sub", "low", "mid", "high", "air")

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
)
FEATURE_INDEX = {name: i for i, name in enumerate(FEATURE_NAMES)}


def slot_rows(last_row: int, first_row: int = 0) -> np.ndarray:
    """All 16th and 12th note rows between two rows."""
    first_beat = first_row // ROWS_PER_BEAT
    last_beat = last_row // ROWS_PER_BEAT + 1
    beats = np.arange(first_beat, last_beat)
    rows = (beats[:, None] * ROWS_PER_BEAT + np.array(SLOT_OFFSETS)).ravel()
    return rows[(rows >= first_row) & (rows <= last_row)]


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

    def extract(self, rows: np.ndarray, timing: Timing, meter: float = 0.0) -> np.ndarray:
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
        put("beat_class", np.select([beat_row == 0, beat_row == 24, np.isin(beat_row, (12, 36))], [0, 1, 2], 3))
        put("row_in_measure", measure_row)
        put("beat_in_measure", measure_row // ROWS_PER_BEAT)
        put("song_progress", seconds / max(duration, 1.0))

        put("flux", self._at(self.flux, seconds))
        for name in BAND_NAMES:
            put(name, self._at(self.bands[name], seconds))

        # Grid neighbours. A triplet slot's neighbour is a 12th away, others a 16th.
        spacing = np.where(np.isin(beat_row, (16, 32)), spb / 3.0, sixteenth)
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
        return out
