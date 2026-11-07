"""What the song plays, voice by voice: kick, snare, hats, bass and melody.

A single onset curve mixes everything, and the loudest thing in most mixes is a
steady hat or kick: charting from it gives the same wall of notes whatever the
music does. So the spectrogram is split first:

1. Harmonic / percussive separation. In a spectrogram, sustained notes are
   horizontal lines and drum hits are vertical ones, so a median filter along time
   keeps the former and a median filter along frequency keeps the latter
   (Fitzgerald, 2010). Soft masks then share each bin between the two.
2. Drums come from the percussive part, by register: kick, snare, hats.
3. Bass and pitched attacks come from the harmonic part, by register.
4. The melody is followed note by note. Each frame gets a salience per pitch
   (harmonic summation, Salamon & Gomez, 2012), a Viterbi path follows the most
   salient continuous line, and that path is cut into notes with a pitch, a start
   and a length.

Each layer also gets a level curve, in the same scale for all, which tells a drop
from a breakdown: what plays matters as much as how loud it is.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np
from scipy import ndimage, signal, sparse

HOP_SECONDS = 0.0116        # coarser than the tempo analysis: enough to tell 32nds apart
ONSET_LAYERS = ("kick", "snare", "hat", "bass", "melody")
LEVEL_LAYERS = ("drums", "bass", "melody", "mix")

# Registers, in Hz.
KICK_BAND = (30.0, 140.0)
SNARE_BAND = (180.0, 5000.0)
HAT_BAND = (7000.0, 16000.0)
BASS_BAND = (40.0, 300.0)
MELODY_BAND = (300.0, 5000.0)

MIDI_LOW, MIDI_HIGH = 43, 91    # G2 to G6: voices and leads
PITCH_BINS_PER_SEMITONE = 3


@dataclass
class MelodyNote:
    start: float        # seconds
    end: float
    pitch: float        # MIDI number, may be fractional
    strength: float     # 0..1, salience at its attack against the song


@dataclass
class Layers:
    dt: float
    onset: dict[str, np.ndarray]        # attack strength of each voice, 0..~1.5
    level: dict[str, np.ndarray]        # presence of each voice, 0..1, comparable between voices
    pitch: np.ndarray                   # melody pitch per frame, MIDI, 0 when nothing is sung
    notes: list[MelodyNote] = field(default_factory=list)

    @property
    def frames(self) -> int:
        return self.pitch.size


def _magnitude(y: np.ndarray, sr: int, n_fft: int, hop: int) -> np.ndarray:
    """Magnitude spectrogram; frame i is centred on sample i * hop, as in audio.py."""
    window = signal.get_window("hann", n_fft).astype(np.float32)
    padded = np.pad(y, n_fft // 2, mode="constant")
    count = 1 + max(0, (padded.size - n_fft) // hop)
    out = np.zeros((count, n_fft // 2 + 1), dtype=np.float32)
    offsets = np.arange(n_fft)
    for start in range(0, count, 1024):
        stop = min(start + 1024, count)
        positions = np.arange(start, stop)[:, None] * hop + offsets
        out[start:stop] = np.abs(np.fft.rfft(padded[positions] * window, axis=1))
    return out


def _hpss(magnitude: np.ndarray, dt: float, bin_hz: float) -> tuple[np.ndarray, np.ndarray]:
    """Soft-masked harmonic and percussive magnitudes."""
    along_time = max(3, int(round(0.20 / dt)) | 1)
    along_frequency = max(3, int(round(600.0 / bin_hz)) | 1)
    harmonic = ndimage.median_filter(magnitude, size=along_time, axes=(0,), mode="nearest")
    percussive = ndimage.median_filter(magnitude, size=along_frequency, axes=(1,), mode="nearest")
    h2, p2 = harmonic ** 2, percussive ** 2
    total = h2 + p2 + 1e-12
    return magnitude * (h2 / total), magnitude * (p2 / total)


def _flux(power_like: np.ndarray, lag: int) -> np.ndarray:
    """Half-wave rectified log-magnitude rise, summed over the bins it is given."""
    compressed = np.log1p(power_like)
    rise = np.zeros(compressed.shape[0], dtype=np.float32)
    rise[lag:] = np.maximum(compressed[lag:] - compressed[:-lag], 0.0).mean(axis=1)
    return rise


def _normalize_onset(curve: np.ndarray, dt: float) -> np.ndarray:
    """Attacks above the local floor, scaled so 1.0 is one of the song's strongest."""
    floor = ndimage.uniform_filter1d(curve, size=max(3, int(round(1.5 / dt))), mode="nearest")
    cleaned = np.maximum(curve - floor, 0.0)
    positive = cleaned[cleaned > 0]
    scale = float(np.percentile(positive, 99.0)) if positive.size else 1.0
    return np.clip(cleaned / max(scale, 1e-9), 0.0, 1.5).astype(np.float32)


def _level_curve(power: np.ndarray, reference: float, dt: float) -> np.ndarray:
    """Presence over about half a second, in 0..1 (-45 dB..0 dB from the mix's loud parts)."""
    # A mean over the window, so that sparse drum hits still count as drums playing.
    smooth = ndimage.uniform_filter1d(power, size=max(3, int(round(0.45 / dt))), mode="nearest")
    db = 10.0 * np.log10(smooth / max(reference, 1e-12) + 1e-9)
    return np.clip(1.0 + db / 45.0, 0.0, 1.0).astype(np.float32)


def _band(sr: int, n_fft: int, band: tuple[float, float]) -> slice:
    bin_hz = sr / n_fft
    low = max(1, int(np.ceil(band[0] / bin_hz)))
    high = max(low + 1, int(np.floor(band[1] / bin_hz)) + 1)
    return slice(low, min(high, n_fft // 2 + 1))


# ---------------------------------------------------------------------------
# Melody
# ---------------------------------------------------------------------------
def _salience_matrix(sr: int, n_fft: int, harmonics: int = 6) -> tuple[sparse.csr_matrix, np.ndarray]:
    """Linear map from a spectrum to a salience per pitch, by harmonic summation."""
    pitch_count = (MIDI_HIGH - MIDI_LOW) * PITCH_BINS_PER_SEMITONE + 1
    midi = MIDI_LOW + np.arange(pitch_count) / PITCH_BINS_PER_SEMITONE
    frequencies = 440.0 * 2.0 ** ((midi - 69.0) / 12.0)
    bin_hz = sr / n_fft
    rows, columns, values = [], [], []
    for p, f0 in enumerate(frequencies):
        for h in range(1, harmonics + 1):
            position = f0 * h / bin_hz
            if position >= n_fft // 2:
                break
            low = int(position)
            weight = 0.8 ** (h - 1)
            rows += [p, p]
            columns += [low, low + 1]
            values += [weight * (1.0 - (position - low)), weight * (position - low)]
    shape = (pitch_count, n_fft // 2 + 1)
    return sparse.csr_matrix((values, (rows, columns)), shape=shape, dtype=np.float32), midi


def _follow_line(salience: np.ndarray, midi: np.ndarray) -> np.ndarray:
    """Most salient continuous pitch line, by Viterbi. Returns a pitch index per frame."""
    frames, pitches = salience.shape
    # A voice stays put or moves by small steps; a leap is allowed, at a price.
    reach = 2 * PITCH_BINS_PER_SEMITONE
    glide_cost = 0.015
    jump_cost = 0.9 * float(np.median(salience.max(axis=1)))
    # Slight preference for the register of voices and leads.
    register = np.exp(-0.5 * ((midi - 70.0) / 16.0) ** 2).astype(np.float32)
    emission = salience * (0.7 + 0.3 * register)

    score = emission[0].copy()
    back = np.zeros((frames, pitches), dtype=np.int16)
    offsets = np.arange(-reach, reach + 1)
    penalty = glide_cost * np.abs(offsets, dtype=np.float32)
    index = np.arange(pitches)
    neighbours = np.clip(index[:, None] + offsets, 0, pitches - 1)
    for t in range(1, frames):
        candidates = score[neighbours] - penalty
        choice = np.argmax(candidates, axis=1)
        best_near = candidates[index, choice]
        from_near = neighbours[index, choice]
        leader = int(np.argmax(score))
        leap = score[leader] - jump_cost
        use_leap = leap > best_near
        back[t] = np.where(use_leap, leader, from_near)
        score = np.where(use_leap, leap, best_near) + emission[t]
        score -= score.max()  # no drift
    path = np.zeros(frames, dtype=np.int32)
    path[-1] = int(np.argmax(score))
    for t in range(frames - 1, 0, -1):
        path[t - 1] = back[t, path[t]]
    return path


def _segment_notes(pitch: np.ndarray, strength: np.ndarray, attack: np.ndarray, dt: float) -> list[MelodyNote]:
    """Cut a pitch line into notes, at pitch changes, gaps and re-attacks of one pitch."""
    notes: list[MelodyNote] = []
    frames = pitch.size
    min_frames = max(2, int(round(0.05 / dt)))
    # Attacks on an unchanged pitch: repeated notes.
    peaks, _ = signal.find_peaks(attack, height=0.30, distance=max(1, int(round(0.05 / dt))), prominence=0.15)
    reattack = np.zeros(frames, dtype=bool)
    reattack[peaks] = True

    start = -1
    current = 0.0
    t = 0
    while t < frames:
        voiced = pitch[t] > 0
        if start < 0:
            if voiced:
                start, current = t, float(pitch[t])
            t += 1
            continue
        moved = voiced and abs(pitch[t] - current) > 0.65
        confirmed = moved and t + 1 < frames and abs(pitch[t + 1] - current) > 0.65
        if not voiced or confirmed or (reattack[t] and t - start >= min_frames):
            if t - start >= min_frames:
                segment = pitch[start:t]
                peak_strength = float(strength[start:min(start + max(2, int(0.05 / dt)), t)].max())
                notes.append(MelodyNote(start * dt, t * dt, float(np.median(segment[segment > 0])), peak_strength))
            start = t if voiced else -1
            current = float(pitch[t]) if voiced else 0.0
        elif t - start < min_frames:
            current = float(np.median(pitch[start:t + 1]))  # settle on the note's real pitch
        t += 1
    if start >= 0 and frames - start >= min_frames:
        segment = pitch[start:]
        notes.append(MelodyNote(start * dt, frames * dt, float(np.median(segment[segment > 0])),
                                float(strength[start:start + max(2, int(0.05 / dt))].max())))
    return notes


def _track_melody(y: np.ndarray, sr: int, hop: int, dt: float, frames: int) -> tuple[np.ndarray, list[MelodyNote], np.ndarray]:
    """Melody pitch per frame, its notes, and the salience of the line per frame."""
    n_fft = 4096 if sr <= 48000 else 8192
    magnitude = _magnitude(y, sr, n_fft, hop)[:frames]
    if magnitude.shape[0] < frames:
        magnitude = np.pad(magnitude, ((0, frames - magnitude.shape[0]), (0, 0)))
    # Drums smear over all bins for a frame or two: a short median along time removes them.
    steady = ndimage.median_filter(magnitude, size=max(3, int(round(0.06 / dt)) | 1), axes=(0,), mode="nearest")
    # Flatten the spectral envelope, so that upper harmonics and quiet leads count.
    bin_hz = sr / n_fft
    envelope = ndimage.uniform_filter1d(steady, size=max(3, int(round(300.0 / bin_hz))), axis=1, mode="nearest")
    whitened = np.sqrt(steady) / (np.sqrt(envelope) + 1e-3 * float(np.sqrt(envelope).max()) + 1e-9)
    # Peaks only: a flat stretch of the spectrum must not look like a pitch.
    whitened = np.maximum(whitened - 1.0, 0.0)
    cut = _band(sr, n_fft, (80.0, 6000.0))
    mask = np.zeros(whitened.shape[1], dtype=np.float32)
    mask[cut] = 1.0
    whitened *= mask

    matrix, midi = _salience_matrix(sr, n_fft)
    salience = (matrix @ whitened.T).T.astype(np.float32)
    path = _follow_line(salience, midi)
    line = salience[np.arange(frames), path]

    # Voiced where the line really stands out, from its register and from the song.
    contrast = line / (salience.mean(axis=1) + 1e-6)
    audible = np.sqrt((magnitude[:, _band(sr, n_fft, MELODY_BAND)] ** 2).sum(axis=1))
    audible_floor = float(np.percentile(audible, 95)) * 10 ** (-40.0 / 20.0)
    clear_line = line > 0.35 * float(np.percentile(line, 90))
    voiced = (contrast > 2.2) & clear_line & (audible > audible_floor)
    voiced = ndimage.binary_closing(voiced, structure=np.ones(3, dtype=bool))
    pitch = np.where(voiced, midi[path], 0.0).astype(np.float32)
    # Small wobbles aren't notes.
    smooth = ndimage.median_filter(pitch, size=5, mode="nearest")
    pitch = np.where(voiced, smooth, 0.0).astype(np.float32)

    strength = np.clip(line / max(float(np.percentile(line[voiced], 95)) if voiced.any() else 1.0, 1e-6),
                       0.0, 1.0).astype(np.float32) * voiced
    # Rise of the energy at the line's own harmonics: tells re-attacks of the same pitch.
    db = np.log1p(line * 4.0 / max(float(np.percentile(line, 95)), 1e-6))
    lag = 2
    rise = np.zeros(frames, dtype=np.float32)
    rise[lag:] = np.maximum(db[lag:] - db[:-lag], 0.0)
    return pitch, _segment_notes(pitch, strength, rise, dt), strength


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def analyze(y: np.ndarray, sr: int) -> Layers:
    hop = max(64, int(round(sr * HOP_SECONDS)))
    dt = hop / sr
    n_fft = 2048 if sr <= 48000 else 4096
    magnitude = _magnitude(y, sr, n_fft, hop)
    frames = magnitude.shape[0]
    harmonic, percussive = _hpss(magnitude, dt, sr / n_fft)

    # Compression makes quiet attacks count, but not the faint leaks of other voices.
    gain = 40.0 / max(float(np.percentile(magnitude.max(axis=1), 99)), 1e-9)
    lag = 2
    onset: dict[str, np.ndarray] = {}
    for name, source, band in (("kick", percussive, KICK_BAND), ("snare", percussive, SNARE_BAND),
                               ("hat", percussive, HAT_BAND), ("bass", harmonic, BASS_BAND),
                               ("melody", harmonic, MELODY_BAND)):
        part = source[:, _band(sr, n_fft, band)]
        onset[name] = _normalize_onset(_flux(part * gain, lag), dt)

    # Levels are all relative to the loud parts of the whole mix, so they compare.
    mix_power = (magnitude ** 2).sum(axis=1)
    reference = float(np.percentile(ndimage.uniform_filter1d(mix_power, size=max(3, int(round(0.45 / dt)))), 95))
    power = lambda source, band: (source[:, _band(sr, n_fft, band)] ** 2).sum(axis=1)
    level = {
        "drums": _level_curve(power(percussive, (30.0, 16000.0)), reference, dt),
        "bass": _level_curve(power(harmonic, BASS_BAND), reference, dt),
        "melody": _level_curve(power(harmonic, MELODY_BAND), reference, dt),
        "mix": _level_curve(mix_power, reference, dt),
    }
    del harmonic, percussive, magnitude

    pitch, notes, _ = _track_melody(y, sr, hop, dt, frames)
    return Layers(dt=dt, onset=onset, level=level, pitch=pitch, notes=notes)


def at(curve: np.ndarray, dt: float, seconds: np.ndarray, radius: int = 0) -> np.ndarray:
    """Curve value at given times, optionally the maximum within +/- radius frames."""
    source = ndimage.maximum_filter1d(curve, size=2 * radius + 1) if radius else curve
    index = np.round(np.asarray(seconds) / dt).astype(int)
    inside = (index >= 0) & (index < curve.size)
    return source[np.clip(index, 0, curve.size - 1)] * inside
