"""Audio analysis: spectrogram, onsets, tempo, offset, silences and structure.

Everything is derived from a multi-band spectral flux computed at about 5.8 ms
per frame, fine enough for the timing windows of the game (Fantastic = 15 ms).

Tempo works like a "Rayleigh periodogram" over onset times: for a candidate BPM,
each onset becomes a unit vector whose angle is its position within the beat. If
the BPM is right the vectors line up across the whole song, so the resultant is
long and very sharply peaked in BPM. Its angle directly gives the beat phase.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import numpy as np
import soundfile as sf
from scipy import ndimage, signal

HOP_SECONDS_TARGET = 0.0058
N_MELS = 48
BANDS = {            # Hz; drum-oriented split used to tell kicks, snares and hats apart
    "sub": (20.0, 110.0),
    "low": (110.0, 400.0),
    "mid": (400.0, 2000.0),
    "high": (2000.0, 6000.0),
    "air": (6000.0, 16000.0),
}
ONSET_LATENCY = 0.0  # calibrated against the corpus, see tools/eval_tempo.py


@dataclass
class Spectral:
    """Frame-level features. All arrays share ``times``."""
    sr: int
    hop: int
    duration: float
    times: np.ndarray
    mel: np.ndarray                 # log-mel, shape (frames, N_MELS)
    flux: np.ndarray                # broadband onset strength
    band_flux: dict[str, np.ndarray]
    rms: np.ndarray                 # linear RMS per frame
    band_energy: dict[str, np.ndarray]
    centroid: np.ndarray            # spectral centroid in Hz
    harmonic: np.ndarray            # 0..1, tonal share of each frame
    chroma: np.ndarray              # shape (frames, 12)


@dataclass
class TempoSegment:
    start_beat: float
    bpm: float


@dataclass
class TempoResult:
    bpms: list[tuple[float, float]]
    offset: float
    confidence: float
    constant: bool
    candidates: list[tuple[float, float]] = field(default_factory=list)


def load_audio(path: str | Path) -> tuple[np.ndarray, int]:
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    return data.mean(axis=1), sr


# ---------------------------------------------------------------------------
# Spectral features
# ---------------------------------------------------------------------------
def _mel_filterbank(sr: int, n_fft: int, n_mels: int, fmin: float = 30.0, fmax: Optional[float] = None) -> np.ndarray:
    fmax = fmax or sr / 2.0
    hz_to_mel = lambda hz: 2595.0 * np.log10(1.0 + hz / 700.0)
    mel_to_hz = lambda mel: 700.0 * (10.0 ** (mel / 2595.0) - 1.0)
    points = mel_to_hz(np.linspace(hz_to_mel(fmin), hz_to_mel(fmax), n_mels + 2))
    freqs = np.linspace(0, sr / 2.0, n_fft // 2 + 1)
    bank = np.zeros((n_mels, freqs.size), dtype=np.float32)
    for i in range(n_mels):
        lo, mid, hi = points[i], points[i + 1], points[i + 2]
        rising = (freqs - lo) / max(mid - lo, 1e-6)
        falling = (hi - freqs) / max(hi - mid, 1e-6)
        bank[i] = np.maximum(0.0, np.minimum(rising, falling))
    return bank


def _chroma_filterbank(sr: int, n_fft: int) -> np.ndarray:
    freqs = np.linspace(0, sr / 2.0, n_fft // 2 + 1)
    bank = np.zeros((12, freqs.size), dtype=np.float32)
    valid = (freqs > 55.0) & (freqs < 4200.0)
    pitch = 12.0 * np.log2(freqs[valid] / 440.0) + 69.0
    pitch_class = np.mod(np.round(pitch).astype(int), 12)
    distance = np.abs(pitch - np.round(pitch))
    weight = np.clip(1.0 - 2.0 * distance, 0.0, 1.0)
    indices = np.where(valid)[0]
    bank[pitch_class, indices] = weight
    return bank


def compute_spectral(y: np.ndarray, sr: int, progress: Optional[Callable[[float], None]] = None) -> Spectral:
    hop = max(64, int(round(sr * HOP_SECONDS_TARGET)))
    n_fft = 2048 if sr <= 48000 else 4096
    window = signal.get_window("hann", n_fft).astype(np.float32)
    padded = np.pad(y, n_fft // 2, mode="constant")
    n_frames = 1 + max(0, (padded.size - n_fft) // hop)
    duration = y.size / sr

    mel_bank = _mel_filterbank(sr, n_fft, N_MELS)
    chroma_bank = _chroma_filterbank(sr, n_fft)
    freqs = np.linspace(0, sr / 2.0, n_fft // 2 + 1, dtype=np.float32)

    mel = np.zeros((n_frames, N_MELS), dtype=np.float32)
    chroma = np.zeros((n_frames, 12), dtype=np.float32)
    rms = np.zeros(n_frames, dtype=np.float32)
    centroid = np.zeros(n_frames, dtype=np.float32)
    band_power = {name: np.zeros(n_frames, dtype=np.float32) for name in BANDS}
    band_masks = {name: (freqs >= lo) & (freqs < hi) for name, (lo, hi) in BANDS.items()}

    frames_per_batch = 512
    indices = np.arange(n_fft)
    for start in range(0, n_frames, frames_per_batch):
        stop = min(start + frames_per_batch, n_frames)
        positions = np.arange(start, stop)[:, None] * hop + indices
        frames = padded[positions] * window
        magnitude = np.abs(np.fft.rfft(frames, axis=1)).astype(np.float32)
        power = magnitude ** 2
        mel[start:stop] = power @ mel_bank.T
        chroma[start:stop] = power @ chroma_bank.T
        rms[start:stop] = np.sqrt(np.mean(frames ** 2, axis=1) / 0.375)
        total = power.sum(axis=1) + 1e-12
        centroid[start:stop] = (power * freqs).sum(axis=1) / total
        for name, mask in band_masks.items():
            band_power[name][start:stop] = power[:, mask].sum(axis=1)
        if progress:
            progress(stop / n_frames)

    log_mel = np.log1p(1000.0 * mel / max(float(mel.max()), 1e-9)).astype(np.float32)

    # Spectral flux. Comparing with a slight lag rejects slow swells and keeps
    # attacks; half-wave rectification keeps only rises.
    lag = 2
    diff = np.zeros_like(log_mel)
    diff[lag:] = log_mel[lag:] - log_mel[:-lag]
    diff = np.maximum(diff, 0.0)

    mel_edges = 700.0 * (10.0 ** (np.linspace(2595.0 * np.log10(1 + 30.0 / 700.0),
                                               2595.0 * np.log10(1 + (sr / 2.0) / 700.0),
                                               N_MELS + 2) / 2595.0) - 1.0)
    mel_centers = mel_edges[1:-1]
    band_flux: dict[str, np.ndarray] = {}
    for name, (lo, hi) in BANDS.items():
        mask = (mel_centers >= lo) & (mel_centers < hi)
        if not mask.any():
            mask = np.abs(mel_centers - (lo + hi) / 2.0) == np.abs(mel_centers - (lo + hi) / 2.0).min()
        band_flux[name] = _normalize_curve(diff[:, mask].mean(axis=1))
    flux = _normalize_curve(diff.mean(axis=1))

    # Tonal share: peaky spectra are harmonic, flat spectra are noise/percussion.
    frames_for_tone = np.maximum(mel, 1e-10)
    flatness = np.exp(np.mean(np.log(frames_for_tone), axis=1)) / np.mean(frames_for_tone, axis=1)
    harmonic = np.clip(1.0 - flatness * 4.0, 0.0, 1.0).astype(np.float32)

    chroma_norm = chroma / (chroma.sum(axis=1, keepdims=True) + 1e-9)
    times = np.arange(n_frames) * hop / sr
    band_energy = {name: np.log1p(1000.0 * v / max(float(v.max()), 1e-9)).astype(np.float32)
                   for name, v in band_power.items()}
    return Spectral(sr=sr, hop=hop, duration=duration, times=times, mel=log_mel, flux=flux,
                    band_flux=band_flux, rms=rms, band_energy=band_energy, centroid=centroid,
                    harmonic=harmonic, chroma=chroma_norm.astype(np.float32))


def _normalize_curve(curve: np.ndarray) -> np.ndarray:
    """Remove the slowly moving floor and scale so loud sections stay comparable."""
    curve = curve.astype(np.float32)
    size = 801  # about 4.6 seconds
    floor = ndimage.uniform_filter1d(curve, size=size, mode="nearest")
    cleaned = np.maximum(curve - floor, 0.0)
    scale = np.percentile(cleaned, 99.5)
    return np.clip(cleaned / max(float(scale), 1e-9), 0.0, 1.5).astype(np.float32)


def pick_onsets(curve: np.ndarray, times: np.ndarray, threshold: float = 0.08, min_gap: float = 0.03
                ) -> tuple[np.ndarray, np.ndarray]:
    """Find onset peaks; returns (times, strengths) with sub-frame interpolation."""
    if curve.size < 3:
        return np.empty(0), np.empty(0)
    dt = times[1] - times[0]
    distance = max(1, int(round(min_gap / dt)))
    peaks, props = signal.find_peaks(curve, height=threshold, distance=distance, prominence=threshold * 0.6)
    if peaks.size == 0:
        return np.empty(0), np.empty(0)
    # Parabolic interpolation for sub-frame precision.
    left, center, right = curve[peaks - 1], curve[peaks], curve[np.minimum(peaks + 1, curve.size - 1)]
    denominator = left - 2.0 * center + right
    safe = np.where(np.abs(denominator) > 1e-9, denominator, 1.0)
    shift = np.where(np.abs(denominator) > 1e-9, 0.5 * (left - right) / safe, 0.0)
    return times[peaks] + np.clip(shift, -1.0, 1.0) * dt, props["peak_heights"]


# ---------------------------------------------------------------------------
# Tempo
# ---------------------------------------------------------------------------
def _resultant(onset_times: np.ndarray, weights: np.ndarray, bpms: np.ndarray) -> np.ndarray:
    """Complex resultant of onsets folded on the beat, for each BPM."""
    out = np.zeros(bpms.size, dtype=np.complex64)
    frequency = bpms / 60.0
    chunk = 512
    total = weights.sum() + 1e-9
    for start in range(0, bpms.size, chunk):
        stop = min(start + chunk, bpms.size)
        phase = np.outer(frequency[start:stop], onset_times) * (2.0 * np.pi)
        out[start:stop] = (np.exp(1j * phase) * weights).sum(axis=1) / total
    return out


def _tempo_score(onset_times: np.ndarray, weights: np.ndarray, bpms: np.ndarray) -> np.ndarray:
    """Periodicity score combining the beat with its 8th and 16th harmonics."""
    score = np.abs(_resultant(onset_times, weights, bpms))
    score = score + 0.6 * np.abs(_resultant(onset_times, weights, bpms * 2.0))
    score = score + 0.3 * np.abs(_resultant(onset_times, weights, bpms * 4.0))
    return score


def _snap_bpm(bpm: float, onset_times: np.ndarray, weights: np.ndarray) -> float:
    """Prefer round BPMs when they fit as well: most music is sequenced on them."""
    def fit(value: float) -> float:
        return float(_tempo_score(onset_times, weights, np.array([value]))[0])

    best = fit(bpm)
    for step in (1.0, 0.5, 0.25):
        rounded = round(bpm / step) * step
        if abs(rounded - bpm) < 0.2 and fit(rounded) >= best * 0.985:
            return rounded
    return round(bpm, 3)


def _octave_prior(bpm: float) -> float:
    """Log-normal prior centred on typical ITG song tempos."""
    return float(np.exp(-0.5 * (np.log2(bpm / 141.0) / 0.42) ** 2))


def estimate_global_tempo(onset_times: np.ndarray, weights: np.ndarray) -> list[tuple[float, float]]:
    """Return tempo candidates ``(bpm, score)`` sorted best first."""
    grid = np.arange(50.0, 300.0, 0.05)
    score = _tempo_score(onset_times, weights, grid)
    # Pick the top peaks, then refine each one.
    peaks, _ = signal.find_peaks(score, distance=int(0.5 / 0.05))
    if peaks.size == 0:
        return [(120.0, 0.0)]
    order = peaks[np.argsort(score[peaks])[::-1][:12]]
    candidates: list[tuple[float, float]] = []
    for index in order:
        center = grid[index]
        fine = np.arange(center - 0.08, center + 0.08, 0.002)
        fine_score = _tempo_score(onset_times, weights, fine)
        best = int(np.argmax(fine_score))
        candidates.append((float(fine[best]), float(fine_score[best])))
    return sorted(candidates, key=lambda c: -c[1])


def choose_octave(candidates: list[tuple[float, float]]) -> float:
    """Resolve half/double tempo confusions with a tempo prior."""
    best_bpm, best_score = candidates[0]
    pool: list[tuple[float, float]] = []
    for bpm, score in candidates:
        ratio = bpm / best_bpm
        for factor in (0.25, 0.5, 1.0, 2.0, 4.0, 1.5, 2.0 / 3.0):
            if abs(ratio - factor) < 0.01 and score > 0.45 * best_score:
                pool.append((bpm, score))
    if not pool:
        pool = [(best_bpm, best_score)]
    return max(pool, key=lambda c: (c[1] / best_score) ** 0.5 * _octave_prior(c[0]))[0]


def fold_on_beat(curve: np.ndarray, spectral: Spectral, bpm: float, start: float = 0.0,
                 end: Optional[float] = None, bins: int = 240) -> np.ndarray:
    """Average a frame curve over beat phase. Index i means phase i/bins of a beat."""
    dt = spectral.hop / spectral.sr
    end = spectral.duration if end is None else end
    first, last = int(start / dt), min(int(end / dt), curve.size)
    if last <= first:
        return np.zeros(bins, dtype=np.float32)
    phases = (np.arange(first, last) * dt * bpm / 60.0) % 1.0
    index = (phases * bins).astype(int) % bins
    total = np.bincount(index, weights=curve[first:last], minlength=bins)
    count = np.bincount(index, minlength=bins)
    folded = total / np.maximum(count, 1)
    # Smooth on the circle by about 8 ms worth of phase.
    width = max(1, int(round(0.008 * bpm / 60.0 * bins)))
    return ndimage.uniform_filter1d(folded, size=width, mode="wrap").astype(np.float32)


def beat_phase(spectral: Spectral, bpm: float, start: float = 0.0, end: Optional[float] = None) -> float:
    """Time in [0, beat) of the first beat.

    Beat phase is the position where a comb of 8ths and 16ths collects the most
    onset energy. Kicks and snares weigh more than hats, so among the positions
    of the 16th grid the true beat wins.
    """
    bins = 240
    drums = fold_on_beat(spectral.band_flux["sub"] + 0.8 * spectral.band_flux["low"], spectral, bpm, start, end, bins)
    snare = fold_on_beat(spectral.band_flux["mid"], spectral, bpm, start, end, bins)
    full = fold_on_beat(spectral.flux, spectral, bpm, start, end, bins)
    quarter, half = bins // 4, bins // 2

    def comb(curve: np.ndarray) -> np.ndarray:
        return (curve + 0.45 * np.roll(curve, -half)
                + 0.2 * (np.roll(curve, -quarter) + np.roll(curve, -3 * quarter)))

    drum_span = max(float(np.ptp(drums)), 1e-6)
    snare_span = max(float(np.ptp(snare)), 1e-6)
    full_span = max(float(np.ptp(full)), 1e-6)
    score = comb(drums / drum_span) + 0.6 * comb(snare / snare_span) + 0.6 * comb(full / full_span)
    index = int(np.argmax(score))

    # Parabolic refinement of the fine position.
    left, center, right = score[(index - 1) % bins], score[index], score[(index + 1) % bins]
    denominator = left - 2.0 * center + right
    shift = 0.5 * (left - right) / denominator if abs(denominator) > 1e-9 else 0.0
    return float(((index + float(np.clip(shift, -1, 1))) / bins) % 1.0) * 60.0 / bpm


def _curve_at(curve: np.ndarray, spectral: Spectral, seconds: np.ndarray, radius: int = 2) -> np.ndarray:
    """Max of a frame curve near each time, robust to small timing errors."""
    dt = spectral.hop / spectral.sr
    index = np.round(seconds / dt).astype(int)
    valid = (index >= radius) & (index < curve.size - radius)
    out = np.zeros(seconds.size, dtype=np.float32)
    if valid.any():
        widened = ndimage.maximum_filter1d(curve, size=2 * radius + 1)
        out[valid] = widened[index[valid]]
    return out


def find_downbeat(spectral: Spectral, bpm: float, phase: float) -> float:
    """Time of a downbeat, choosing among the 4 bar alignments of the beat grid.

    Evidence: kick on 1 and 3, snare on 2 and 4, musical changes landing on bar
    lines, and the first sound of the song, since edited audio usually starts on
    a downbeat.
    """
    beat = 60.0 / bpm
    duration = spectral.duration
    measure = beat * 4.0
    dt = spectral.hop / spectral.sr
    low = spectral.band_flux["sub"] + 0.7 * spectral.band_flux["low"]
    snare = spectral.band_flux["mid"] + 0.5 * spectral.band_flux["high"]
    grid = lambda start, step: np.arange(start, duration, step)

    # Beat-synchronous timbre novelty: how different the next bar is from the previous.
    beat_times = grid(phase, beat)
    frames = np.clip((beat_times / dt).astype(int), 0, spectral.mel.shape[0] - 1)
    novelty = np.zeros(frames.size)
    if frames.size > 16:
        lengths = np.maximum(np.diff(np.append(frames, spectral.mel.shape[0])), 1)
        sync = np.add.reduceat(spectral.mel, frames, axis=0) / lengths[:, None]
        cumulative = np.vstack([np.zeros(sync.shape[1]), np.cumsum(sync, axis=0)])
        for i in range(4, frames.size - 4):
            before = (cumulative[i] - cumulative[i - 4]) / 4.0
            after = (cumulative[i + 4] - cumulative[i]) / 4.0
            novelty[i] = np.linalg.norm(after - before)
    novelty_by_slot = np.array([novelty[k::4].mean() if novelty[k::4].size else 0.0 for k in range(4)])
    novelty_by_slot = novelty_by_slot / max(float(novelty_by_slot.mean()), 1e-6) - 1.0

    # Position of the first real sound, as a beat slot.
    onsets, _ = pick_onsets(spectral.flux, spectral.times, threshold=0.2)
    first_slot = None
    if onsets.size:
        position = (onsets[0] - phase) / beat
        if abs(position - round(position)) <= 0.2:
            first_slot = int(round(position)) % 4

    scores = np.zeros(4)
    for k in range(4):
        start = phase + k * beat
        one = _curve_at(low, spectral, grid(start, measure)).mean()
        three = _curve_at(low, spectral, grid(start + 2 * beat, measure)).mean()
        two = _curve_at(snare, spectral, grid(start + beat, measure)).mean()
        four = _curve_at(snare, spectral, grid(start + 3 * beat, measure)).mean()
        first_snare = _curve_at(snare, spectral, grid(start, measure)).mean()
        scores[k] = one + 0.5 * three + 0.5 * (two + four) - 0.4 * first_snare
    span = max(float(np.ptp(scores)), 1e-6)
    scores = (scores - scores.mean()) / span + 3.0 * novelty_by_slot
    if first_slot is not None:
        scores[first_slot] += 0.5
    return phase + int(np.argmax(scores)) * beat


def _local_tempo_track(onset_times: np.ndarray, weights: np.ndarray, duration: float, reference: float,
                       window: float = 14.0, hop: float = 4.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Viterbi over windowed tempo evidence. Returns (centers, bpm path, strength)."""
    grid = np.arange(reference * 0.45, reference * 2.2, 0.25)
    centers = np.arange(window / 2.0, max(duration - window / 2.0, window / 2.0 + 1e-3), hop)
    evidence = np.zeros((centers.size, grid.size), dtype=np.float32)
    for i, center in enumerate(centers):
        mask = np.abs(onset_times - center) < window / 2.0
        if mask.sum() < 6:
            continue
        evidence[i] = _tempo_score(onset_times[mask], weights[mask], grid)
    if centers.size == 0:
        return centers, np.full(0, reference), np.zeros(0)
    normalized = evidence / (evidence.max(axis=1, keepdims=True) + 1e-6)

    # A tempo change costs a fixed penalty so the path stays piecewise constant.
    penalty = 0.9
    cost = np.empty_like(normalized)
    back = np.zeros(normalized.shape, dtype=np.int32)
    cost[0] = normalized[0]
    for i in range(1, normalized.shape[0]):
        previous = cost[i - 1]
        best_previous = int(np.argmax(previous))
        jump = previous[best_previous] - penalty
        stay = previous
        use_jump = jump > stay
        cost[i] = normalized[i] + np.where(use_jump, jump, stay)
        back[i] = np.where(use_jump, best_previous, np.arange(grid.size))
    path = np.zeros(centers.size, dtype=np.int32)
    path[-1] = int(np.argmax(cost[-1]))
    for i in range(centers.size - 1, 0, -1):
        path[i - 1] = back[i, path[i]]
    return centers, grid[path], evidence[np.arange(centers.size), path]


def _build_segments(spectral: Spectral, onset_times: np.ndarray, weights: np.ndarray,
                    centers: np.ndarray, path: np.ndarray, reference: float) -> Optional[TempoResult]:
    """Turn a tempo path into BPM segments, or None if it isn't really variable."""
    if centers.size < 3:
        return None
    # Merge adjacent windows into constant stretches.
    stretches: list[list[float]] = []
    start_index = 0
    for i in range(1, centers.size + 1):
        if i == centers.size or abs(path[i] - path[start_index]) / path[start_index] > 0.012:
            stretches.append([centers[start_index], centers[i - 1], float(np.median(path[start_index:i]))])
            start_index = i
    stretches = [s for s in stretches if s[1] - s[0] >= 8.0] or stretches
    if len(stretches) < 2:
        return None
    # Refine each stretch on its own onsets.
    refined: list[tuple[float, float, float, float]] = []
    previous_end = 0.0
    for k, (first, last, bpm) in enumerate(stretches):
        begin = previous_end if k else 0.0
        end = (last + stretches[k + 1][0]) / 2.0 if k + 1 < len(stretches) else spectral.duration
        mask = (onset_times >= begin) & (onset_times < end)
        if mask.sum() < 8:
            previous_end = end
            continue
        fine = np.arange(bpm - 0.6, bpm + 0.6, 0.01)
        fine_score = _tempo_score(onset_times[mask], weights[mask], fine)
        value = _snap_bpm(float(fine[int(np.argmax(fine_score))]), onset_times[mask], weights[mask])
        phase = beat_phase(spectral, value, begin, end)
        refined.append((begin, end, value, phase))
        previous_end = end
    if len(refined) < 2:
        return None
    if max(r[2] for r in refined) / min(r[2] for r in refined) < 1.01:
        return None

    # Convert to a continuous beat count: each segment starts on one of its beats.
    begin, _, bpm0, phase0 = refined[0]
    first_beat_time = phase0
    bpms: list[tuple[float, float]] = [(0.0, bpm0)]
    current_beat = 0.0
    current_time = first_beat_time
    current_bpm = bpm0
    for begin, _, bpm, phase in refined[1:]:
        beat_length = 60.0 / bpm
        # First beat of the new segment at or after its start.
        change_time = phase + np.ceil((begin - phase) / beat_length) * beat_length
        elapsed_beats = (change_time - current_time) * current_bpm / 60.0
        whole = max(1.0, round(elapsed_beats * 4.0) / 4.0)
        current_beat += whole
        # Absorb the small timing gap into the outgoing segment's BPM.
        if whole > 0 and change_time > current_time:
            corrected = 60.0 * whole / (change_time - current_time)
            if abs(corrected - current_bpm) / current_bpm < 0.02:
                bpms[-1] = (bpms[-1][0], round(corrected, 3))
        bpms.append((current_beat, bpm))
        current_time = change_time
        current_bpm = bpm
    return TempoResult(bpms=bpms, offset=-first_beat_time, confidence=0.5, constant=False)


def estimate_tempo(spectral: Spectral) -> TempoResult:
    """Estimate BPM changes and the #OFFSET of a song."""
    curve = spectral.flux + 0.5 * spectral.band_flux["sub"] + 0.4 * spectral.band_flux["low"]
    onset_times, weights = pick_onsets(curve, spectral.times, threshold=0.10)
    if onset_times.size < 8:
        return TempoResult(bpms=[(0.0, 120.0)], offset=0.0, confidence=0.0, constant=True)
    weights = np.sqrt(weights).astype(np.float32)

    candidates = estimate_global_tempo(onset_times, weights)
    bpm = choose_octave(candidates)
    bpm = _snap_bpm(bpm, onset_times, weights)

    # Global coherence: how much better the single tempo explains the song than
    # the best local tempos do.
    centers, path, _ = _local_tempo_track(onset_times, weights, spectral.duration, bpm)
    variable = None
    if centers.size >= 3:
        drift = np.abs(np.log2(path / bpm))
        off_tempo = np.mean(np.minimum.reduce([np.abs(drift), np.abs(drift - 1.0), np.abs(drift - 0.5849)]) > 0.012)
        if off_tempo > 0.15:
            variable = _build_segments(spectral, onset_times, weights, centers, path, bpm)

    if variable is not None:
        variable.candidates = candidates[:6]
        # Align bar 1 with the music in the first segment.
        first_bpm = variable.bpms[0][1]
        variable.offset = -_first_downbeat(find_downbeat(spectral, first_bpm, -variable.offset), first_bpm)
        return variable

    phase = beat_phase(spectral, bpm)
    downbeat = find_downbeat(spectral, bpm, phase)
    confidence = float(np.abs(_resultant(onset_times, weights, np.array([bpm]))[0]))
    return TempoResult(bpms=[(0.0, bpm)], offset=-_first_downbeat(downbeat, bpm),
                       confidence=confidence, constant=True, candidates=candidates[:6])


def _first_downbeat(downbeat: float, bpm: float) -> float:
    """Bring a downbeat time into [0, one measure)."""
    measure = 240.0 / bpm
    return downbeat % measure


# ---------------------------------------------------------------------------
# Silences
# ---------------------------------------------------------------------------
def find_silences(spectral: Spectral, min_length: float = 0.75, threshold_db: float = -42.0) -> list[tuple[float, float]]:
    """Return ``(start, end)`` of quiet regions, relative to the song's loudness."""
    rms = spectral.rms
    reference = float(np.percentile(rms, 95)) + 1e-9
    db = 20.0 * np.log10(rms / reference + 1e-9)
    dt = spectral.hop / spectral.sr
    quiet = ndimage.uniform_filter1d(db, size=max(1, int(0.05 / dt))) < threshold_db
    labels, count = ndimage.label(quiet)
    silences = []
    for index in range(1, count + 1):
        positions = np.where(labels == index)[0]
        start, end = positions[0] * dt, (positions[-1] + 1) * dt
        if end - start >= min_length:
            silences.append((float(start), float(end)))
    return silences
