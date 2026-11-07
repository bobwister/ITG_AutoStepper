"""The music written on the chart's grid: a score, voice by voice.

``layers.py`` knows what sounds when, in seconds. A chart needs it in rows. Every
attack of every voice is picked as a peak and snapped to the nearest position of a
12-per-beat grid (4ths, 8ths, 12ths, 16ths, 24ths, 32nds), so one attack lights one
position only: that is what lets a run of 24ths read as 24ths and not as blurred
16ths. From there each beat knows which subdivision it really plays, and each
measure how busy each voice is.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage, signal

from .layers import Layers, ONSET_LAYERS, at
from .simfile import ROWS_PER_BEAT, ROWS_PER_MEASURE, Timing

# Rows of the grid within a beat, in order.
GRID = (0, 6, 8, 12, 16, 18, 24, 30, 32, 36, 40, 42)
GRID_SIZE = len(GRID)
GRID_INDEX = {row: i for i, row in enumerate(GRID)}
# Positions by the coarsest value they belong to.
STRAIGHT_16 = (12, 36)
TRIPLET = (16, 32)
SEXTUPLET = (8, 40)
THIRTY_SECOND = (6, 18, 30, 42)
SUBDIVISIONS = ("none", "4th", "8th", "16th", "12th", "24th", "32nd")

SNAP_TOLERANCE = 0.022          # seconds: beyond this an attack is between two grid positions
FINE_TOLERANCE = 0.011          # same, for 24ths and 32nds
PEAK_THRESHOLD = {"kick": 0.16, "snare": 0.14, "hat": 0.14, "bass": 0.18, "melody": 0.16}
MIN_PEAK_GAP = 0.035
LOCAL_CONTRAST = 0.33           # share of the strongest nearby attack a peak must reach


def grid_rows(last_row: int) -> np.ndarray:
    beats = np.arange(last_row // ROWS_PER_BEAT + 1)
    rows = (beats[:, None] * ROWS_PER_BEAT + np.array(GRID)).ravel()
    return rows[rows <= last_row]


def rows_to_seconds(rows: np.ndarray, timing: Timing) -> np.ndarray:
    if timing.is_constant_bpm() and not timing.stops and not timing.delays and not timing.warps:
        return rows / ROWS_PER_BEAT * 60.0 / timing.bpms[0][1] - timing.offset
    return np.array([timing.row_to_sec(int(row)) for row in rows])


def _peaks(curve: np.ndarray, dt: float, threshold: float) -> tuple[np.ndarray, np.ndarray]:
    """Attack times and strengths, refined between frames.

    A peak must also stand out from the hits around it: next to a strong kick, the
    ripples of its decay aren't attacks, while the same height alone in a quiet
    passage is one.
    """
    distance = max(1, int(round(MIN_PEAK_GAP / dt)))
    peaks, properties = signal.find_peaks(curve, height=threshold, distance=distance, prominence=threshold * 0.6)
    if peaks.size == 0:
        return np.empty(0), np.empty(0)
    surroundings = ndimage.maximum_filter1d(curve, size=max(3, int(round(0.8 / dt))), mode="nearest")
    clear = curve[peaks] >= LOCAL_CONTRAST * surroundings[peaks]
    peaks = peaks[clear]
    properties = {"peak_heights": properties["peak_heights"][clear]}
    if peaks.size == 0:
        return np.empty(0), np.empty(0)
    left = curve[peaks - 1]
    center = curve[peaks]
    right = curve[np.minimum(peaks + 1, curve.size - 1)]
    denominator = left - 2.0 * center + right
    safe = np.where(np.abs(denominator) > 1e-9, denominator, 1.0)
    shift = np.where(np.abs(denominator) > 1e-9, 0.5 * (left - right) / safe, 0.0)
    return (peaks + np.clip(shift, -1.0, 1.0)) * dt, properties["peak_heights"]


def _nearest(grid: np.ndarray, times: np.ndarray) -> np.ndarray:
    right = np.clip(np.searchsorted(grid, times), 0, grid.size - 1)
    left = np.clip(right - 1, 0, grid.size - 1)
    return np.where(np.abs(grid[left] - times) <= np.abs(grid[right] - times), left, right)


def _snap(times: np.ndarray, strengths: np.ndarray, seconds: np.ndarray, is_fine: np.ndarray) -> np.ndarray:
    """Per grid position, the strongest attack that lands on it.

    The fine positions (24ths, 32nds) are so close together that any stray peak is
    near one of them, so an attack only belongs to one if it is right on it, and
    clearly closer to it than to any 4th, 8th, 12th or 16th. Everything else goes to
    the plainer value: music is rarely as complicated as noise.
    """
    out = np.zeros(seconds.size, dtype=np.float32)
    if times.size == 0 or seconds.size == 0:
        return out
    plain_index = np.flatnonzero(~is_fine)
    fine_index = np.flatnonzero(is_fine)
    plain = plain_index[_nearest(seconds[plain_index], times)]
    fine = fine_index[_nearest(seconds[fine_index], times)]
    plain_distance = np.abs(seconds[plain] - times)
    fine_distance = np.abs(seconds[fine] - times)
    use_fine = (fine_distance <= FINE_TOLERANCE) & (fine_distance <= 0.4 * plain_distance)
    chosen = np.where(use_fine, fine, plain)
    close = use_fine | (plain_distance <= SNAP_TOLERANCE)
    np.maximum.at(out, chosen[close], strengths[close].astype(np.float32))
    return out


@dataclass
class Score:
    """The song on a 12-per-beat grid. All per-position arrays share ``rows``."""
    rows: np.ndarray
    seconds: np.ndarray
    voice: dict[str, np.ndarray]        # attack strength of each voice at each position
    note_start: np.ndarray              # strength of a melody note starting here
    note_beats: np.ndarray              # length of that note, in beats
    note_pitch: np.ndarray              # its pitch, MIDI
    level: dict[str, np.ndarray]        # presence of each voice at each position
    measures: int

    def index_of(self, rows: np.ndarray) -> np.ndarray:
        """Position index of rows, which must all be on the grid."""
        beat = np.asarray(rows) // ROWS_PER_BEAT
        offset = np.asarray(rows) % ROWS_PER_BEAT
        lookup = np.full(ROWS_PER_BEAT, -1, dtype=np.int64)
        lookup[list(GRID)] = np.arange(GRID_SIZE)
        return beat * GRID_SIZE + lookup[offset]

    def beat_matrix(self, name: str) -> np.ndarray:
        """Attacks of a voice as (beats, GRID_SIZE)."""
        values = self.voice[name] if name in self.voice else self.note_start
        beats = values.size // GRID_SIZE
        return values[:beats * GRID_SIZE].reshape(beats, GRID_SIZE)


def build_score(layers: Layers, timing: Timing, last_row: int) -> Score:
    rows = grid_rows(last_row)
    seconds = rows_to_seconds(rows, timing)
    is_fine = np.isin(rows % ROWS_PER_BEAT, SEXTUPLET + THIRTY_SECOND)
    voice: dict[str, np.ndarray] = {}
    for name in ONSET_LAYERS:
        times, strengths = _peaks(layers.onset[name], layers.dt, PEAK_THRESHOLD[name])
        voice[name] = _snap(times, strengths, seconds, is_fine)

    note_start = np.zeros(rows.size, dtype=np.float32)
    note_beats = np.zeros(rows.size, dtype=np.float32)
    note_pitch = np.zeros(rows.size, dtype=np.float32)
    if layers.notes:
        starts = np.array([n.start for n in layers.notes])
        for note, position in zip(layers.notes, _nearest(seconds, starts)):
            if abs(seconds[position] - note.start) > SNAP_TOLERANCE or note.strength <= note_start[position]:
                continue
            note_start[position] = note.strength
            following = min(position + GRID_SIZE, seconds.size - 1)
            beat_second = max(seconds[following] - seconds[position], 1e-3)
            note_beats[position] = (note.end - note.start) / beat_second
            note_pitch[position] = note.pitch

    level = {name: at(curve, layers.dt, seconds) for name, curve in layers.level.items()}
    return Score(rows=rows, seconds=seconds, voice=voice, note_start=note_start, note_beats=note_beats,
                 note_pitch=note_pitch, level=level, measures=last_row // ROWS_PER_MEASURE + 1)


def attack_strength(score: Score, include_hat: bool = False) -> np.ndarray:
    """Strongest attack at each position, among the voices that carry the rhythm.

    Hats are left out by default: a steady 16th hat is the texture of the song, not
    a rhythm to step. Each voice counts for what it weighs in the mix at that moment,
    so a voice that barely plays doesn't speak as loudly as the lead.
    """
    combined = np.zeros(score.rows.size, dtype=np.float32)
    voices = [("kick", "drums"), ("snare", "drums"), ("bass", "bass"), ("melody", "melody")]
    if include_hat:
        voices.append(("hat", "drums"))
    for name, level in voices:
        combined = np.maximum(combined, score.voice[name] * np.clip(score.level[level] / 0.6, 0.0, 1.0))
    return np.maximum(combined, score.note_start * 0.8 * np.clip(score.level["melody"] / 0.6, 0.0, 1.0))


def beat_subdivision(score: Score, threshold: float = 0.3) -> np.ndarray:
    """Finest value each beat really plays. Returns an index into ``SUBDIVISIONS``.

    A value counts when its attacks are about as strong as the beat's others, so a
    faint ripple between two hits doesn't turn a beat of 8ths into a beat of 32nds.
    """
    combined = attack_strength(score)
    beats = combined.size // GRID_SIZE
    matrix = combined[:beats * GRID_SIZE].reshape(beats, GRID_SIZE)
    strongest = matrix.max(axis=1, keepdims=True)
    lit = (matrix >= threshold) & (matrix >= 0.5 * strongest)
    position = {row: lit[:, GRID_INDEX[row]] for row in GRID}
    result = np.zeros(beats, dtype=np.int8)
    result[position[0]] = 1
    result[position[24]] = 2
    any_16 = position[12] | position[36]
    any_12 = position[16] | position[32]
    any_24 = position[8] | position[40]
    any_32 = position[6] | position[18] | position[30] | position[42]
    result[any_16] = 3
    result[any_12 & ~any_16] = 4
    result[any_24] = 5
    result[any_32] = 6
    return result
