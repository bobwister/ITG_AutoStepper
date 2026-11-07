"""A synthetic song whose score is known, to test what the analysis hears.

Measures, at 140 BPM, with beat 0 at the very start of the file:

     0-7   groove: kick on 1 and 3, snare on 2 and 4, 8th hats, melody in quarter notes
     8-11  same drums, melody in 16ths
    12-15  same drums, melody in 24ths
    16-23  breakdown: no drums, no bass, a soft sustained chord
    24-27  silence
    28-35  groove again, with a melody in 8ths
"""
from __future__ import annotations

import numpy as np

SR = 44100
BPM = 140.0
BEAT = 60.0 / BPM
MEASURE = 4 * BEAT
MEASURES = 36

GROOVE = range(0, 8)
SIXTEENTHS = range(8, 12)
TWENTY_FOURTHS = range(12, 16)
BREAKDOWN = range(16, 24)
SILENCE = range(24, 28)
RETURN = range(28, 36)

# A pentatonic line, so that consecutive notes differ clearly.
SCALE = (69, 72, 74, 76, 79, 81, 79, 76, 74, 72)


def _tone(midi: float, seconds: float, level: float, rng_phase: float = 0.0, decay: float = 7.0) -> np.ndarray:
    count = int(seconds * SR)
    t = np.arange(count) / SR
    frequency = 440.0 * 2.0 ** ((midi - 69.0) / 12.0)
    signal = sum(0.75 ** h * np.sin(2.0 * np.pi * frequency * (h + 1) * t + rng_phase) for h in range(6))
    attack = np.minimum(t / 0.003, 1.0)
    return level * signal * attack * np.exp(-decay * t)


def _kick(rng: np.random.Generator) -> np.ndarray:
    t = np.arange(int(0.14 * SR)) / SR
    return 0.9 * np.sin(2.0 * np.pi * (55.0 * t + 30.0 * (1.0 - np.exp(-t * 40.0)))) * np.exp(-t * 22.0)


def _noise_burst(rng: np.random.Generator, seconds: float, low: float, high: float, level: float, decay: float) -> np.ndarray:
    count = int(seconds * SR)
    spectrum = np.fft.rfft(rng.standard_normal(count))
    frequencies = np.fft.rfftfreq(count, 1.0 / SR)
    spectrum[(frequencies < low) | (frequencies > high)] = 0.0
    noise = np.fft.irfft(spectrum, count)
    noise = noise / (np.abs(noise).max() + 1e-9)
    return level * noise * np.exp(-decay * np.arange(count) / SR)


def _bass(midi: float, seconds: float) -> np.ndarray:
    return _tone(midi, seconds, 0.32, decay=3.0)


def _add(track: np.ndarray, sound: np.ndarray, second: float) -> None:
    start = int(round(second * SR))
    stop = min(start + sound.size, track.size)
    if start < track.size:
        track[start:stop] += sound[:stop - start]


def make_song(seed: int = 5) -> np.ndarray:
    rng = np.random.default_rng(seed)
    track = np.zeros(int((MEASURES + 1) * MEASURE * SR), dtype=np.float64)

    def drums(measure: int) -> None:
        top = measure * MEASURE
        for beat in (0, 2):
            _add(track, _kick(rng), top + beat * BEAT)
            _add(track, _bass(33 if measure % 2 == 0 else 36, BEAT * 1.8), top + beat * BEAT)
        for beat in (1, 3):
            _add(track, _noise_burst(rng, 0.09, 1000.0, 5000.0, 0.45, 40.0), top + beat * BEAT)
        for eighth in range(8):
            _add(track, _noise_burst(rng, 0.03, 8000.0, 15000.0, 0.12, 120.0), top + eighth * BEAT / 2.0)

    def melody(measure: int, per_beat: int, level: float = 0.3) -> None:
        top = measure * MEASURE
        length = BEAT / per_beat
        for i in range(4 * per_beat):
            note = SCALE[(i + measure) % len(SCALE)]
            _add(track, _tone(note, length * 1.05, level, decay=3.0 / length), top + i * length)

    for m in GROOVE:
        drums(m)
        melody(m, 1)
    for m in SIXTEENTHS:
        drums(m)
        melody(m, 4)
    for m in TWENTY_FOURTHS:
        drums(m)
        melody(m, 6)
    for m in BREAKDOWN:
        # A soft chord held through the measure: there is sound, nothing to step on.
        for note in (57, 64, 69):
            _add(track, _tone(note, MEASURE, 0.035, decay=0.4), m * MEASURE)
    for m in RETURN:
        drums(m)
        melody(m, 2)
    peak = np.abs(track).max()
    return (0.9 * track / peak).astype(np.float32)
