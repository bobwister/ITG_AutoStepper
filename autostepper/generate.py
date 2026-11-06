"""From audio to a complete chart.

    analyze_song()   audio -> timing, musical structure and grid features
    generate_chart() analysis + level and style settings -> chart + report

Placement combines what the models learned from stepartists (how likely a human
is to put a step on each slot of the grid for this level) with hard limits from
the reference packs (densest measures, shortest gaps at each level), and the
structure of the music (streams on driving sections, repeated passages charted
the same way). A closed loop then adjusts density until the rating model agrees
with the requested level.
"""
from __future__ import annotations

import hashlib
import math
import pickle
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import numpy as np
from scipy import ndimage

from . import audio, features, metrics, parity, rating, simfile
from .simfile import ROWS_PER_BEAT, ROWS_PER_MEASURE, Chart, Song, Timing
from .stepper import ARROWS, RowPlan, Stepper, TechTargets, arrows_to_line, load_style, mirror_arrows

MODELS_DIR = Path(__file__).parent / "models"

# The game's slots, with their name in the interface.
SLOT_NAMES = {"Beginner": "Débutant", "Easy": "Facile", "Medium": "Medium", "Hard": "Hard", "Challenge": "Expert", "Edit": "Edit"}

_models: dict[str, object] = {}


def _load_model(name: str):
    if name not in _models:
        path = MODELS_DIR / f"{name}.pkl"
        with path.open("rb") as handle:
            _models[name] = pickle.load(handle)
    return _models[name]


# ---------------------------------------------------------------------------
# Song analysis
# ---------------------------------------------------------------------------
@dataclass
class Section:
    start_measure: int
    end_measure: int
    energy: float
    kind: str  # "intro", "calm", "verse", "build", "drop", "outro"


@dataclass
class SongAnalysis:
    path: Path
    title: str
    artist: str
    duration: float
    timing: Timing
    tempo_confidence: float
    tempo_candidates: list[tuple[float, float]]
    silences: list[tuple[float, float]]
    first_sound: float
    last_sound: float
    sample_start: float
    rows: np.ndarray                # all slots from beat 0 to the end
    base_x: np.ndarray              # slot features, meter column left at 0
    measure_energy: np.ndarray
    repeat_of: np.ndarray           # for each measure, an earlier similar measure or -1
    repeat_score: np.ndarray
    sections: list[Section]
    natural_meter: float
    waveform: np.ndarray            # peaks for display
    flux_curve: np.ndarray          # onset curve for display
    extractor: features.FeatureExtractor = field(repr=False, default=None)

    @property
    def bpm(self) -> float:
        return self.timing.display_bpm()[1]


def read_tags(path: Path) -> tuple[str, str]:
    """Title and artist from the file's metadata, or else its name."""
    title = artist = ""
    try:
        import soundfile as sf
        with sf.SoundFile(str(path)) as handle:
            info = handle.copy_metadata()
        title = (info.get("title") or "").strip()
        artist = (info.get("artist") or "").strip()
    except Exception:  # metadata is a nicety: fall back on the file name
        pass
    if not title:
        stem = path.stem
        if " - " in stem and not artist:
            artist, title = [part.strip() for part in stem.split(" - ", 1)]
        else:
            title = stem
    return title, artist


def _measure_structure(extractor: features.FeatureExtractor, timing: Timing, last_measure: int
                       ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Per-measure fingerprints, repetition links and energy."""
    spectral = extractor.spectral
    # Sixteen slots per measure, 12 timbre bands.
    rows = (np.arange(last_measure)[:, None] * ROWS_PER_MEASURE + np.arange(0, ROWS_PER_MEASURE, 12)).ravel()
    seconds = features.rows_to_seconds(rows, timing)
    frames = np.clip(np.round(seconds / extractor.dt).astype(int), 0, spectral.mel.shape[0] - 1)
    timbre = spectral.mel[frames][:, :: spectral.mel.shape[1] // 12][:, :12]
    onset = extractor.flux[frames]
    timbre = timbre.reshape(last_measure, 16, -1)
    onset = onset.reshape(last_measure, 16)
    # Timbre shape plus exact rhythm: a repeated passage must match on both.
    fingerprint = np.concatenate([
        (timbre - timbre.mean(axis=(1, 2), keepdims=True)).reshape(last_measure, -1) * 0.5,
        (onset - onset.mean(axis=1, keepdims=True)) * 3.0,
    ], axis=1)
    norm = np.linalg.norm(fingerprint, axis=1, keepdims=True) + 1e-6
    normalized = fingerprint / norm
    similarity = normalized @ normalized.T
    repeat_of = np.full(last_measure, -1, dtype=int)
    repeat_score = np.zeros(last_measure)
    for m in range(1, last_measure):
        earlier = similarity[m, :m]
        # Prefer the nearest earlier measure among the very similar ones.
        best = float(earlier.max())
        if best > 0.82:
            good = np.where(earlier >= best - 0.02)[0]
            repeat_of[m] = int(good[-1])
            repeat_score[m] = best
    energy = np.array([
        extractor.energy[np.clip(np.round(features.rows_to_seconds(
            np.arange(m * ROWS_PER_MEASURE, (m + 1) * ROWS_PER_MEASURE, 12), timing) / extractor.dt).astype(int),
            0, extractor.frames - 1)].mean() for m in range(last_measure)])
    return fingerprint, repeat_of, repeat_score, energy


def _find_sections(fingerprint: np.ndarray, energy: np.ndarray) -> list[Section]:
    """Split the song on strong timbre changes, on 4-measure boundaries when possible."""
    count = fingerprint.shape[0]
    if count < 8:
        return [Section(0, count, float(energy.mean()) if count else 0.0, "verse")]
    novelty = np.zeros(count)
    for m in range(2, count - 2):
        before = fingerprint[max(0, m - 4):m].mean(axis=0)
        after = fingerprint[m:m + 4].mean(axis=0)
        novelty[m] = np.linalg.norm(after - before)
    novelty[np.arange(count) % 4 == 0] *= 1.35
    threshold = float(np.percentile(novelty, 88))
    boundaries = [0]
    for m in np.argsort(-novelty):
        if novelty[m] < threshold:
            break
        if all(abs(m - b) >= 6 for b in boundaries):
            boundaries.append(int(m))
    boundaries = sorted(boundaries) + [count]

    sections = []
    low, high = np.percentile(energy, 25), np.percentile(energy, 80)
    for i in range(len(boundaries) - 1):
        start, end = boundaries[i], boundaries[i + 1]
        value = float(energy[start:end].mean())
        if value >= high:
            kind = "drop"
        elif value <= low:
            kind = "calm"
        else:
            kind = "verse"
            ramp = energy[start:end]
            if ramp.size >= 4 and ramp[-1] - ramp[0] > 0.12:
                kind = "build"
        sections.append(Section(start, end, value, kind))
    if sections:
        if sections[0].kind != "drop":
            sections[0].kind = "intro"
        if len(sections) > 1 and sections[-1].kind != "drop":
            sections[-1].kind = "outro"
    return sections


def _sample_start(sections: list[Section], timing: Timing, duration: float) -> float:
    """Music-wheel preview: the first high-energy section."""
    drops = [s for s in sections if s.kind == "drop"]
    if drops:
        start = timing.beat_to_sec(drops[0].start_measure * 4)
    else:
        start = duration * 0.35
    return float(np.clip(start, 0.0, max(duration - 20.0, 0.0)))


def _natural_meter(base_x: np.ndarray, duration: float) -> float:
    """Level the music calls for, from a model of what stepartists picked."""
    try:
        model = _load_model("auto_level")
        return float(model.predict(_auto_level_row(base_x, duration).reshape(1, -1))[0])
    except (FileNotFoundError, KeyError):
        bpm = float(np.median(base_x[:, features.FEATURE_INDEX["bpm"]]))
        return float(np.clip(5.0 + bpm / 22.0, 7, 14))


def _auto_level_row(x: np.ndarray, duration: float) -> np.ndarray:
    """Song-level summary used by the automatic level model."""
    index = features.FEATURE_INDEX
    energy = x[:, index["energy_bar"]]
    loud = energy > np.percentile(energy, 40)
    values = [
        float(np.median(x[:, index["bpm"]])), duration,
        float(x[:, index["busy_bar"]].mean()), float(np.percentile(x[:, index["busy_bar"]], 80)),
        float(x[loud, index["bar_4th"]].mean()), float(x[loud, index["bar_8th"]].mean()),
        float(x[loud, index["bar_16th"]].mean()), float(np.percentile(x[:, index["bar_16th"]], 90)),
        float(x[loud, index["bar_12th"]].mean()), float(energy.mean()), float(energy.std()),
        float(x[:, index["flux"]].mean()), float(x[:, index["harmonic"]].mean()),
    ]
    return np.array(values, dtype=np.float32)


def analyze_song(path: str | Path, progress: Optional[Callable[[float, str], None]] = None,
                 forced_timing: Optional[Timing] = None) -> SongAnalysis:
    """Full audio analysis of a song. ``forced_timing`` overrides BPM and offset detection."""
    path = Path(path)
    report = progress or (lambda fraction, label: None)
    report(0.02, "Lecture de l'audio")
    y, sr = audio.load_audio(path)
    report(0.10, "Spectrogramme")
    spectral = audio.compute_spectral(y, sr, progress=lambda f: report(0.10 + 0.45 * f, "Spectrogramme"))
    report(0.58, "Détection du BPM et de l'offset")
    if forced_timing is None:
        tempo = audio.estimate_tempo(spectral)
        timing = Timing(offset=tempo.offset, bpms=tempo.bpms)
        confidence, candidates = tempo.confidence, tempo.candidates
    else:
        timing = forced_timing
        confidence, candidates = 1.0, []
    return _finish_analysis(path, spectral, y, timing, confidence, candidates, report)


def reanalyze_with_timing(analysis: SongAnalysis, timing: Timing) -> SongAnalysis:
    """Rebuild everything grid-related after the user corrected BPM or offset."""
    return _finish_analysis(analysis.path, analysis.extractor.spectral, None, timing,
                            1.0, analysis.tempo_candidates, lambda f, s: None, analysis.waveform)


def simfile_analysis(song: Song, audio_path: Optional[Path]) -> SongAnalysis:
    """What inspecting an existing chart needs: its timing, the song's length and waveform.

    The notes are already placed, so the grid features behind placement stay empty.
    They would be slow for nothing, and unusable on gimmick timing: a huge BPM spike
    turns a song into millions of grid slots. ``audio_path`` is None when the audio
    file wasn't found, and an audio file we can't decode here may still play in the
    browser: either way the chart can be analyzed, it just shows no waveform.
    """
    charted = [song.chart_timing(chart).row_to_sec(chart.last_row()) for chart in song.charts if chart.rows]
    duration = max(charted, default=0.0) + 2.0
    waveform = np.zeros(0, dtype=np.float32)
    if audio_path is not None:
        try:
            y, sr = audio.load_audio(audio_path)
            duration, waveform = y.size / sr, _waveform_peaks(y)
        except (OSError, RuntimeError):  # soundfile's errors derive from these
            pass
    return SongAnalysis(
        path=audio_path or song.path, title=song.title, artist=song.artist, duration=duration, timing=song.timing,
        tempo_confidence=1.0, tempo_candidates=[], silences=[], first_sound=0.0, last_sound=duration, sample_start=0.0,
        rows=np.zeros(0, dtype=np.int64), base_x=np.zeros((0, 0), dtype=np.float32), measure_energy=np.zeros(0),
        repeat_of=np.zeros(0, dtype=int), repeat_score=np.zeros(0), sections=[], natural_meter=0.0,
        waveform=waveform, flux_curve=np.zeros(0, dtype=np.float32),
    )


def _waveform_peaks(y: np.ndarray, points: int = 2400) -> np.ndarray:
    block = max(1, y.size // points)
    return np.abs(y[:block * points]).reshape(-1, block).max(axis=1).astype(np.float32)


def _finish_analysis(path: Path, spectral: audio.Spectral, y: Optional[np.ndarray], timing: Timing,
                     confidence: float, candidates, report, waveform: Optional[np.ndarray] = None) -> SongAnalysis:
    report(0.72, "Silences et structure")
    silences = audio.find_silences(spectral)
    rms = spectral.rms
    audible = np.where(rms > np.percentile(rms, 95) * 10 ** (-42.0 / 20.0))[0]
    dt = spectral.hop / spectral.sr
    first_sound = float(audible[0] * dt) if audible.size else 0.0
    last_sound = float(audible[-1] * dt) if audible.size else spectral.duration

    extractor = features.FeatureExtractor(spectral)
    last_beat = timing.sec_to_beat(spectral.duration)
    last_row = int(last_beat * ROWS_PER_BEAT)
    rows = features.slot_rows(last_row)
    report(0.80, "Lecture de la grille rythmique")
    base_x = extractor.extract(rows, timing, meter=0.0)

    last_measure = max(1, last_row // ROWS_PER_MEASURE + 1)
    fingerprint, repeat_of, repeat_score, energy = _measure_structure(extractor, timing, last_measure)
    sections = _find_sections(fingerprint, energy)

    if waveform is None:
        waveform = _waveform_peaks(y)
    curve_step = max(1, spectral.flux.size // 4000)
    flux_curve = spectral.flux[::curve_step].astype(np.float32)

    title, artist = read_tags(path)
    natural = _natural_meter(base_x, spectral.duration)
    report(0.95, "Analyse terminée")
    return SongAnalysis(
        path=path, title=title, artist=artist, duration=spectral.duration, timing=timing,
        tempo_confidence=confidence, tempo_candidates=candidates, silences=silences,
        first_sound=first_sound, last_sound=last_sound,
        sample_start=_sample_start(sections, timing, spectral.duration),
        rows=rows, base_x=base_x, measure_energy=energy, repeat_of=repeat_of, repeat_score=repeat_score,
        sections=sections, natural_meter=natural, waveform=waveform, flux_curve=flux_curve, extractor=extractor,
    )


# ---------------------------------------------------------------------------
# Level curves
# ---------------------------------------------------------------------------
def meter_entry(meter: int) -> dict:
    """Reference statistics at a level, interpolated if the corpus has no chart there."""
    meters = load_style()["meters"]
    key = str(meter)
    if key in meters and meters[key]["count"] >= 2:
        return meters[key]
    known = sorted(int(k) for k, v in meters.items() if v["count"] >= 2)
    lower = max((k for k in known if k <= meter), default=known[0])
    upper = min((k for k in known if k >= meter), default=known[-1])
    if lower == upper:
        return meters[str(lower)]
    weight = (meter - lower) / (upper - lower)
    a, b = meters[str(lower)], meters[str(upper)]

    def mix(x, y):
        if isinstance(x, list):
            return [mix(p, q) for p, q in zip(x, y)]
        if isinstance(x, dict):
            return {k: mix(x[k], y[k]) for k in x}
        return x + (y - x) * weight

    return {k: mix(a[k], b[k]) for k in a if k != "count"} | {"count": 0}


def auto_meter_for_slot(slot: str, natural: float) -> int:
    """Default level of a difficulty slot, from the ladders of the reference packs."""
    n = int(round(natural))
    table = {
        "Beginner": 1 if n <= 8 else 2,
        "Easy": 4 if n <= 10 else 5,
        "Medium": min(7, max(5, n - 3)) if n <= 10 else min(9, n - 3),
        "Hard": max(7, n - 2),
        "Challenge": max(8, n),
        "Edit": max(9, n + 1),
    }
    return int(table.get(slot, n))


@dataclass
class ChartRequest:
    slot: str = "Challenge"
    meter: Optional[int] = None     # None: automatic from the music
    stream: Optional[float] = None  # 0..1, None: automatic
    speed: Optional[float] = None   # 0..1, None: automatic
    tech: Optional[float] = None    # 0..1, None: automatic
    seed: int = 1
    description: str = ""
    credit: str = "AutoStepper"


def tech_targets(meter: int, tech: Optional[float]) -> TechTargets:
    """Per-100-step technique rates: reference median at 0.5, 0 at 0, boosted at 1."""
    entry = meter_entry(meter)
    reference = entry["tech"]
    typical = entry.get("tech_median", reference)
    level = float(np.clip((meter - 4) / 8.0, 0.0, 1.0))
    maxima = {"crossovers": 9.0, "footswitches": 11.0, "sideswitches": 2.0,
              "jacks": 3.0, "brackets": 10.0, "doublesteps": 4.0}
    values = {}
    for key, ceiling in maxima.items():
        # Tech charts pull the mean far above a typical chart: aim between the two.
        base = 50.0 * (float(reference.get(key, 0.0)) + float(typical.get(key, 0.0)))
        if meter <= 4:
            base = 0.0
        if tech is None:
            value = base
        elif tech <= 0.5:
            value = base * tech / 0.5
        else:
            value = base + (ceiling * level - base) * (tech - 0.5) / 0.5
        values[key] = max(value, 0.0)
    return TechTargets(**values)


# ---------------------------------------------------------------------------
# Rhythm placement
# ---------------------------------------------------------------------------
@dataclass
class Limits:
    """Physical limits of a level."""
    max_nps: float
    min_gap: float
    target_nps: float
    stream_share: float
    unit: int           # stream subdivision per beat: 2 (8ths) or 4 (16ths)


def compute_limits(meter: int, request: ChartRequest, bpm: float) -> Limits:
    entry = meter_entry(meter)
    speed = 0.5 if request.speed is None else request.speed
    max_nps = entry["peak"][1] * (0.82 + 0.66 * speed)
    gaps = entry.get("gaps")
    # Shortest gap humans use at this level, with a little play from the slider.
    if gaps:
        min_gap = gaps[0] * (1.0 - 0.5 * speed)  # the corpus sits near 128 BPM: leave room for faster songs
    else:
        min_gap = 0.5 / max(max_nps, 0.5)
    target_nps = entry["nps"][1]

    unit = 1
    for subdivision in (2, 4):
        if subdivision * bpm / 60.0 <= max_nps * 1.05:
            unit = subdivision

    auto_share = float(entry["full_measures"][1])
    if request.stream is None:
        share = auto_share
    elif request.stream <= 0.5:
        share = auto_share * request.stream / 0.5
    else:
        ceiling = min(0.9, auto_share + 0.55)
        share = auto_share + (ceiling - auto_share) * (request.stream - 0.5) / 0.5
    if request.stream is not None and request.stream > 0.5 and unit >= 2:
        pass  # user asks for continuous runs: allowed at the level's stream unit
    elif unit < 4:
        share = 0.0
    return Limits(max_nps=max_nps, min_gap=min_gap, target_nps=target_nps, stream_share=share, unit=unit)


def _plan_streams(measure_gain: np.ndarray, measure_ok: np.ndarray, share: float) -> np.ndarray:
    """Pick the measures played as continuous streams, in runs starting on phrases."""
    count = measure_gain.size
    plan = np.zeros(count, dtype=bool)
    usable = int(measure_ok.sum())
    wanted = int(round(share * usable))
    if wanted < 2:
        return plan

    def solve(penalty: float) -> np.ndarray:
        # Viterbi over {not stream, stream}. Switching is costly, except on phrase lines.
        score = np.zeros((count + 1, 2))
        back = np.zeros((count + 1, 2), dtype=np.int8)
        score[0, 1] = -1e9
        for m in range(count):
            gain = measure_gain[m] - penalty if measure_ok[m] else -1e6
            phrase = 0.35 if m % 4 == 0 else 0.8 if m % 2 == 0 else 1.6
            stay_off, enter = score[m, 0], score[m, 1] - phrase
            score[m + 1, 0] = max(stay_off, enter)
            back[m + 1, 0] = 0 if stay_off >= enter else 1
            stay_on, start = score[m, 1] + gain, score[m, 0] - phrase + gain
            score[m + 1, 1] = max(stay_on, start)
            back[m + 1, 1] = 1 if stay_on >= start else 0
        state = 0 if score[count, 0] >= score[count, 1] else 1
        chosen = np.zeros(count, dtype=bool)
        for m in range(count, 0, -1):
            if state == 1:
                chosen[m - 1] = True
            state = back[m, state]
        return chosen

    low, high = float(measure_gain.min()) - 1.0, float(measure_gain.max()) + 1.0
    best = plan
    for _ in range(24):
        middle = (low + high) / 2.0
        attempt = solve(middle)
        if attempt.sum() > wanted:
            low = middle
        else:
            high = middle
            best = attempt
    return best


def _masks(analysis: SongAnalysis, rows: np.ndarray, seconds: np.ndarray) -> np.ndarray:
    """Slots where music is actually playing."""
    ok = (seconds >= analysis.first_sound - 0.02) & (seconds <= analysis.last_sound + 0.02) & (seconds >= 0.0)
    for start, end in analysis.silences:
        ok &= ~((seconds > start + 0.03) & (seconds < end - 0.03))
    return ok


def _find_bursts(analysis: SongAnalysis, limits: Limits, speed_setting: Optional[float], meter: int) -> list[int]:
    """Fast runs (24ths, 32nds) the music really plays."""
    wants = (speed_setting is not None and speed_setting >= 0.6) or (speed_setting is None and meter >= 13)
    if not wants:
        return []
    extractor = analysis.extractor
    timing = analysis.timing
    rows_found: list[int] = []
    threshold = 0.50 if speed_setting is None else 0.62 - 0.3 * speed_setting
    last_beat = int(timing.sec_to_beat(analysis.last_sound))
    for step, subdivision in ((8, 6), (6, 8)):
        bpm = analysis.bpm
        if subdivision * bpm / 60.0 > limits.max_nps * 2.1:
            continue
        rows = np.arange(0, last_beat * ROWS_PER_BEAT, step)
        seconds = features.rows_to_seconds(rows, timing)
        strength = extractor._at(extractor.flux, seconds)
        # Need the in-between points to be onsets too, not just a blurred peak.
        hits = strength > threshold
        labels, count = ndimage.label(hits)
        for index in range(1, count + 1):
            where = np.where(labels == index)[0]
            if where.size < 3:
                continue
            run_rows = rows[where]
            # A run on a coarser grid isn't a burst of this speed.
            if all(row % 12 == 0 or row % 16 == 0 for row in run_rows):
                continue
            rows_found.extend(int(r) for r in run_rows)
    return sorted(set(rows_found))


def place_rows(analysis: SongAnalysis, meter: int, request: ChartRequest, density: float = 1.0
               ) -> tuple[list[RowPlan], np.ndarray]:
    """Decide which rows have steps. Returns plans and per-measure stream flags."""
    timing = analysis.timing
    rows = analysis.rows
    x = analysis.base_x.copy()
    index = features.FEATURE_INDEX
    x[:, index["meter"]] = meter
    seconds = features.rows_to_seconds(rows, timing)
    ok = _masks(analysis, rows, seconds)
    limits = compute_limits(meter, request, analysis.bpm)
    measures = rows // ROWS_PER_MEASURE
    measure_count = int(measures.max()) + 1

    probability = _load_model("placement").predict_proba(x)[:, 1]
    score = np.log(np.clip(probability, 1e-4, 1 - 1e-4) / (1 - np.clip(probability, 1e-4, 1 - 1e-4)))

    # Bind repeated music together so it gets the same rhythm.
    by_measure = {m: np.where(measures == m)[0] for m in range(measure_count)}
    smoothed = score.copy()
    for m in range(measure_count):
        leader = analysis.repeat_of[m] if m < analysis.repeat_of.size else -1
        if leader < 0 or analysis.repeat_score[m] < 0.9:
            continue
        a, b = by_measure[m], by_measure[leader]
        if a.size == b.size:
            smoothed[a] = 0.45 * score[a] + 0.55 * smoothed[b]
    score = smoothed

    # Speed moves notes from slow to fast values, the level staying the same.
    if request.speed is not None:
        fast_value = np.isin(rows % ROWS_PER_BEAT, (12, 36, 16, 32))
        score = score + np.where(fast_value, (request.speed - 0.5) * 3.2, (0.5 - request.speed) * 0.8)

    # Stream plan.
    energy_rank = np.array([x[by_measure[m], index["energy_rank"]].mean() if by_measure[m].size else 0.0
                            for m in range(measure_count)])
    activity = np.array([x[by_measure[m], index["bar_16th"]].mean() if by_measure[m].size else 0.0
                         for m in range(measure_count)])
    mean_p = np.array([probability[by_measure[m]].mean() if by_measure[m].size else 0.0 for m in range(measure_count)])
    sound_ok = np.array([ok[by_measure[m]].mean() > 0.9 if by_measure[m].size else False for m in range(measure_count)])
    gain = 1.2 * energy_rank + 1.4 * activity + 2.5 * mean_p
    stream_measures = _plan_streams(gain, sound_ok, limits.stream_share)

    # Budget: how many steps this chart should hold.
    active_seconds = max(analysis.last_sound - analysis.first_sound, 5.0)
    for start, end in analysis.silences:
        active_seconds -= max(0.0, min(end, analysis.last_sound) - max(start, analysis.first_sound))
    target_steps = int(limits.target_nps * max(active_seconds, 5.0) * density)

    chosen: dict[int, float] = {}
    unit_rows = ROWS_PER_BEAT // limits.unit
    measure_cap_seconds = 4.0 * 60.0 / analysis.bpm
    per_measure_cap = max(1, int(round(limits.max_nps * measure_cap_seconds * max(density, 0.9))))
    if request.stream is not None and request.stream < 0.5:
        # Low stream: keep gaps in every measure so runs can't form on their own.
        per_measure_cap = min(per_measure_cap, 13 + int(round(4 * request.stream)))
    row_seconds = dict(zip(rows.tolist(), seconds.tolist()))

    # 1. Stream measures hold every note of the stream subdivision.
    for m in np.where(stream_measures)[0]:
        for i in by_measure[int(m)]:
            row = int(rows[i])
            if row % unit_rows == 0 and ok[i]:
                chosen[row] = float(score[i])

    # 2. Everything else: best slots first, under the level's constraints.
    chosen_by_measure: dict[int, list[int]] = {}
    for row in chosen:
        chosen_by_measure.setdefault(row // ROWS_PER_MEASURE, []).append(row)
    sorted_rows = sorted(chosen)

    import bisect
    def fits(row: int, second: float) -> bool:
        position = bisect.bisect_left(sorted_rows, row)
        for neighbour_index in (position - 1, position):
            if 0 <= neighbour_index < len(sorted_rows):
                neighbour = sorted_rows[neighbour_index]
                if abs(row_seconds[neighbour] - second) < limits.min_gap:
                    return False
        # A beat is either straight or triplet, never both.
        beat = row // ROWS_PER_BEAT
        offset = row % ROWS_PER_BEAT
        if offset:
            triplet = offset in (16, 32)
            for other_position in range(position - 4, position + 4):
                if 0 <= other_position < len(sorted_rows):
                    other = sorted_rows[other_position]
                    if other // ROWS_PER_BEAT == beat and other % ROWS_PER_BEAT:
                        if (other % ROWS_PER_BEAT in (16, 32)) != triplet:
                            return False
        return True

    # Non-stream slots ordered by score; a mild musical-floor keeps sparse parts alive.
    candidate_indices = np.where(ok & ~stream_measures[measures])[0]
    order = candidate_indices[np.argsort(-score[candidate_indices])]
    # Coarser subdivisions before finer ones when scores are comparable.
    for i in order:
        if len(chosen) >= target_steps:
            break
        row = int(rows[i])
        m = row // ROWS_PER_MEASURE
        if len(chosen_by_measure.get(m, [])) >= per_measure_cap:
            continue
        second = float(seconds[i])
        if not fits(row, second):
            continue
        chosen[row] = float(score[i])
        bisect.insort(sorted_rows, row)
        chosen_by_measure.setdefault(m, []).append(row)

    # 3. Repeated passages copy the rhythm of their first occurrence.
    for m in range(measure_count):
        leader = analysis.repeat_of[m] if m < analysis.repeat_of.size else -1
        if leader < 0 or analysis.repeat_score[m] < 0.93 or stream_measures[m] or stream_measures[leader]:
            continue
        shift = (m - leader) * ROWS_PER_MEASURE
        wanted = [r + shift for r in chosen_by_measure.get(leader, [])]
        if not wanted:
            continue
        current = set(chosen_by_measure.get(m, []))
        if current == set(wanted):
            continue
        valid = [r for r in wanted if r in row_seconds and ok[np.searchsorted(rows, r)]]
        if len(valid) < 0.8 * len(wanted):
            continue
        for r in current:
            chosen.pop(r, None)
        for r in valid:
            chosen[r] = float(score[np.searchsorted(rows, r)])
        chosen_by_measure[m] = list(valid)

    # 4. Bursts the music plays, when speed allows them.
    for row in _find_bursts(analysis, limits, request.speed, meter):
        if row not in chosen:
            second = timing.row_to_sec(row)
            if analysis.first_sound <= second <= analysis.last_sound:
                chosen[row] = 1.0
                row_seconds[row] = second

    final_rows = sorted(chosen)
    plans = _build_plans(analysis, final_rows, x, rows, stream_measures, meter, request, limits)
    return plans, stream_measures


def _row_second(analysis: SongAnalysis, row: int) -> float:
    return analysis.timing.row_to_sec(row)


def _build_plans(analysis: SongAnalysis, final_rows: list[int], x: np.ndarray, rows: np.ndarray,
                 stream_measures: np.ndarray, meter: int, request: ChartRequest, limits: Limits) -> list[RowPlan]:
    """Decide jumps and holds, and attach musical hints to each row."""
    timing = analysis.timing
    extractor = analysis.extractor
    index = features.FEATURE_INDEX
    entry = meter_entry(meter)
    if not final_rows:
        return []
    row_array = np.array(final_rows, dtype=np.int64)
    slot_index = np.clip(np.searchsorted(rows, row_array), 0, rows.size - 1)
    on_slot = rows[slot_index] == row_array
    seconds = features.rows_to_seconds(row_array, timing)
    x_rows = x[slot_index]

    events = _load_model("events")
    p_jump = events["jump"].predict_proba(x_rows)[:, 1]
    p_hold = events["hold"].predict_proba(x_rows)[:, 1]
    p_roll = events["roll"].predict_proba(x_rows)[:, 1] if "roll" in events else np.zeros(row_array.size)
    p_jump[~on_slot] = 0.0
    p_hold[~on_slot] = 0.0
    p_roll[~on_slot] = 0.0

    plans = [RowPlan(row=int(r), second=float(s)) for r, s in zip(row_array, seconds)]
    for plan, stream in zip(plans, stream_measures[np.minimum(row_array // ROWS_PER_MEASURE, stream_measures.size - 1)]):
        plan.in_stream = bool(stream)

    count = len(plans)
    gaps_before = np.diff(seconds, prepend=seconds[0] - 10.0)
    gaps_after = np.diff(seconds, append=seconds[-1] + 10.0)

    # Jumps
    # Blend the level's norm with what the model hears in this song.
    jump_norm = entry["jump"][1] + 0.6 * (entry["jump"][2] - entry["jump"][1])
    jump_wanted = int(round(0.5 * jump_norm * count + 0.5 * float(p_jump.sum())))
    forbidden = np.zeros(count, dtype=bool)
    if jump_wanted:
        for i in np.argsort(-p_jump):
            if jump_wanted <= 0 or p_jump[i] <= 0.0:
                break
            if forbidden[i]:
                continue
            # Low levels need time before and after a jump.
            if meter <= 8 and (gaps_before[i] < 0.28 or gaps_after[i] < 0.28):
                continue
            plans[i].count = 2
            jump_wanted -= 1
            # Keep jumps apart so they stay an accent.
            window = 3 if meter <= 8 else 1
            forbidden[max(0, i - window):i + window + 1] = True

    # Brackets: adjacent jumps hit by one foot on the accents of fast passages.
    bracket_rate = tech_targets(meter, request.tech).brackets
    bracket_wanted = int(round(bracket_rate * count / 100.0))
    if bracket_wanted:
        fast = (gaps_before < 0.2) & (gaps_after >= 0.09)
        accent_score = p_jump + 0.25 * x_rows[:, index["flux"]]
        for i in np.argsort(-accent_score):
            if bracket_wanted <= 0:
                break
            if not fast[i] or plans[i].count >= 2 or not on_slot[i]:
                continue
            nearby = plans[max(0, i - 2):i + 3]
            if any(other.count >= 2 for other in nearby):
                continue
            plans[i].count = 2
            plans[i].bracket = True
            bracket_wanted -= 1

    # Hands, rarely, on the biggest hits of high levels.
    hand_wanted = int(round(entry["hand"][1] * count)) if meter >= 11 else 0
    if hand_wanted:
        for i in np.argsort(-p_jump):
            if hand_wanted <= 0:
                break
            if plans[i].count == 2 and not plans[i].bracket:
                plans[i].count = 3
                hand_wanted -= 1

    # Holds
    minutes = max(seconds[-1] - seconds[0], 10.0) / 60.0
    # Many candidates fall to the rules below, so aim a little above the norm.
    hold_wanted = int(round(1.35 * (0.5 * entry["holds_per_minute"][1] * minutes + 0.5 * float(p_hold.sum()))))
    roll_wanted = int(round((entry["rolls_per_minute"][1] + 0.3 * entry["rolls_per_minute"][2]) * minutes))
    lengths = np.power(2.0, events["hold_length"].predict(x_rows)) if "hold_length" in events else np.ones(count)
    candidates = [i for i in np.argsort(-p_hold) if p_hold[i] > 0.0]
    taken: list[tuple[int, int]] = []

    for i in candidates:
        if hold_wanted <= 0:
            break
        plan = plans[i]
        if plan.count >= 3 or plan.bracket:
            continue
        # Quantize to a musical length.
        beats = float(np.clip(lengths[i], 0.25, 16.0))
        grid = 0.25 if beats < 1.0 else 0.5 if beats < 3.0 else 1.0
        beats = max(grid, round(beats / grid) * grid)
        end_row = plan.row + int(beats * ROWS_PER_BEAT)
        # Under a hold only one foot is free: keep what it plays reasonable.
        allowed_under = 2 if meter <= 8 else 3
        acceptable_gap = 0.19 if meter <= 9 else 0.15 if meter <= 12 else 0.14
        while end_row > plan.row:
            under = [j for j in range(i + 1, min(i + 80, count)) if plans[j].row < end_row]
            on_tail = any(plans[j].row == end_row and plans[j].count >= 2 for j in range(i + 1, min(i + 80, count)))
            times = [plan.second] + [plans[j].second for j in under]
            min_gap_under = min((b - a for a, b in zip(times, times[1:])), default=1.0)
            if (len(under) > allowed_under or on_tail or any(plans[j].count >= 2 for j in under)
                    or min_gap_under < acceptable_gap):
                end_row -= ROWS_PER_BEAT // 4
                continue
            break
        if end_row - plan.row < ROWS_PER_BEAT // 4:
            continue
        if any(not (end_row < a or plan.row > b) for a, b in taken):
            continue
        # A hold mustn't sit in a stream measure, the feet can't free up.
        if plan.in_stream:
            continue
        plan.hold_rows = end_row - plan.row
        taken.append((plan.row, end_row))
        hold_wanted -= 1

    # Rolls: the holds that sound like tremolos.
    if roll_wanted:
        held = [i for i in range(count) if plans[i].hold_rows >= ROWS_PER_BEAT]
        for i in sorted(held, key=lambda k: -p_roll[k]):
            if roll_wanted <= 0 or p_roll[i] <= 0.01:
                break
            plans[i].roll = True
            roll_wanted -= 1

    # Musical hints for arrows: accent, pitch movement, repeated notes.
    flux = extractor._at(extractor.flux, seconds)
    sub = extractor._at(extractor.bands["sub"], seconds)
    accent = np.clip(0.6 * flux + 0.5 * sub, 0.0, 1.0)
    spectral = extractor.spectral
    span = max(1, int(round(0.07 / extractor.dt)))
    frames = np.clip(np.round(seconds / extractor.dt).astype(int), 0, extractor.frames - span - 1)
    chroma = np.stack([spectral.chroma[f:f + span].mean(axis=0) for f in frames])
    chroma_norm = chroma / (np.linalg.norm(chroma, axis=1, keepdims=True) + 1e-6)
    similarity = (chroma_norm[1:] * chroma_norm[:-1]).sum(axis=1) if count > 1 else np.zeros(0)
    bins = spectral.mel.shape[1]
    weights = np.arange(bins, dtype=np.float32) / bins
    melody_bands = spectral.mel[frames][:, 8:36]
    weights_m = weights[8:36]
    melody = ((melody_bands - melody_bands.min(axis=1, keepdims=True)) * weights_m).sum(axis=1) / (
        (melody_bands - melody_bands.min(axis=1, keepdims=True)).sum(axis=1) + 1e-6)
    movement = np.diff(melody, prepend=melody[0]) * 40.0
    for i, plan in enumerate(plans):
        plan.accent = float(accent[i])
        plan.pitch_move = float(np.clip(movement[i], -1.0, 1.0))
        plan.same_note = float(np.clip((similarity[i - 1] - 0.72) / 0.26, 0.0, 1.0)) if i > 0 else 0.0
    return plans


def _rows_from_plans(plans: list[RowPlan], arrows: list[str]) -> dict[int, str]:
    """Assemble chart rows; holds get their tail, and collisions are resolved."""
    result: dict[int, list[str]] = {}
    pending: list[tuple[int, int]] = []
    for plan, arrow in zip(plans, arrows):
        columns = result.setdefault(plan.row, ["0", "0", "0", "0"])
        for column, letter in enumerate(ARROWS):
            if letter in arrow:
                head = "1"
                if plan.hold_rows:
                    head = "4" if plan.roll else "2"
                    pending.append((plan.row + plan.hold_rows, column))
                columns[column] = head
    for tail_row, column in pending:
        columns = result.setdefault(tail_row, ["0", "0", "0", "0"])
        if columns[column] == "0":
            columns[column] = "3"
        else:
            # A note lands exactly on the tail: shorten the hold to just before it.
            earlier = tail_row - 12
            target = result.setdefault(earlier, ["0", "0", "0", "0"])
            target[column] = "3"
    return {row: "".join(line) for row, line in result.items() if any(c != "0" for c in line)}


def sanitize_rows(rows: dict[int, str]) -> dict[int, str]:
    """Guarantee a valid chart: every hold closes, and nothing lands on a held column."""
    result = {row: list(line) for row, line in rows.items()}
    open_heads: list[Optional[int]] = [None, None, None, None]
    for row in sorted(result):
        line = result[row]
        for column in range(4):
            ch = line[column]
            head = open_heads[column]
            if ch == "3":
                if head is None:
                    line[column] = "0"  # a tail without a head
                else:
                    open_heads[column] = None
            elif ch != "0" and head is not None:
                # Something lands on a held column: end the hold just before it.
                if ch == "M":
                    line[column] = "0"
                    continue
                tail = row - 12
                if tail <= head:
                    result[head][column] = "1"
                else:
                    result.setdefault(tail, ["0", "0", "0", "0"])[column] = "3"
                open_heads[column] = None
                if ch in "24":
                    open_heads[column] = row
            elif ch in "24":
                open_heads[column] = row
    for column, head in enumerate(open_heads):
        if head is not None:
            result[head][column] = "1"
    return {row: "".join(line) for row, line in result.items() if any(ch != "0" for ch in line)}


def _add_mines(rows: dict[int, str], analysis: SongAnalysis, meter: int, seed: int) -> dict[int, str]:
    """Place a few mines on hits the steps skip, where they can't be unfair."""
    entry = meter_entry(meter)
    if meter < 7:
        return rows
    minutes = max(analysis.last_sound - analysis.first_sound, 10.0) / 60.0
    per_minute = entry["mines_per_minute"][1] + 0.25 * (entry["mines_per_minute"][2] - entry["mines_per_minute"][1])
    wanted = int(round(per_minute * minutes))
    if wanted <= 0:
        return rows
    rng = random.Random(seed + 17)
    timing = analysis.timing
    grid = analysis.rows
    seconds = features.rows_to_seconds(grid, timing)
    high = analysis.extractor._at(analysis.extractor.bands["high"], seconds)
    air = analysis.extractor._at(analysis.extractor.bands["air"], seconds)
    order = np.argsort(-(high + air))
    result = dict(rows)
    sorted_rows = sorted(result)
    import bisect
    placed = 0
    for i in order:
        if placed >= wanted:
            break
        row = int(grid[i])
        if row in result or row % 12 != 0 or row % 48 == 0:
            continue
        position = bisect.bisect_left(sorted_rows, row)
        if position == 0 or position >= len(sorted_rows):
            continue
        before, after = sorted_rows[position - 1], sorted_rows[position]
        if before // ROWS_PER_BEAT < row // ROWS_PER_BEAT - 1:
            continue
        line_before, line_after = result[before], result[after]
        # Never on a column in use: no held arrow, none just before or after.
        forbidden = {c for c in range(4) if line_before[c] != "0" or line_after[c] != "0"}
        spot = _hold_columns(result, sorted_rows, position)
        forbidden |= spot
        free = [c for c in range(4) if c not in forbidden]
        if not free:
            continue
        column = rng.choice(free)
        line = ["0", "0", "0", "0"]
        line[column] = "M"
        result[row] = "".join(line)
        bisect.insort(sorted_rows, row)
        placed += 1
    return result


def _hold_columns(rows: dict[int, str], sorted_rows: list[int], position: int) -> set[int]:
    """Columns under an active hold at a sorted position."""
    active: set[int] = set()
    for row in sorted_rows[max(0, position - 40):position]:
        for column, ch in enumerate(rows[row]):
            if ch in "24":
                active.add(column)
            elif ch == "3":
                active.discard(column)
    return active


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------
@dataclass
class ChartReport:
    slot: str
    meter: int
    rated: float
    requested_meter: Optional[int]
    stats: metrics.ChartStats
    tech: dict[str, int]
    theme_tech: dict[str, int]
    limits: Limits
    density: float
    annotations: dict[int, list[str]]
    stream_flags: list[bool]
    seed: int


def _repeat_targets(plans: list[RowPlan], arrows: list[str], analysis: SongAnalysis, seed: int) -> None:
    """Second pass hints: repeated music replays its arrows, sometimes mirrored."""
    rng = random.Random(seed * 31 + 5)
    by_row = {plan.row: arrow for plan, arrow in zip(plans, arrows)}
    # Mirror choice is held across a whole repeated phrase.
    mirror_for: dict[int, bool] = {}
    for plan in plans:
        measure = plan.row // ROWS_PER_MEASURE
        if measure >= analysis.repeat_of.size:
            continue
        leader = int(analysis.repeat_of[measure])
        if leader < 0 or analysis.repeat_score[measure] < 0.88:
            continue
        phrase = measure // 4
        if phrase not in mirror_for:
            mirror_for[phrase] = rng.random() < 0.4
        source = by_row.get(plan.row - (measure - leader) * ROWS_PER_MEASURE)
        if source is None:
            continue
        plan.target = mirror_arrows(source) if mirror_for[phrase] else source


def generate_chart(analysis: SongAnalysis, request: ChartRequest,
                   progress: Optional[Callable[[float, str], None]] = None) -> tuple[Chart, ChartReport]:
    report_progress = progress or (lambda fraction, label: None)
    meter = request.meter
    if meter is None:
        meter = auto_meter_for_slot(request.slot, analysis.natural_meter)
    meter = int(np.clip(meter, 1, 30))

    targets = tech_targets(meter, request.tech)
    timing = analysis.timing

    def naive_chart(plans: list[RowPlan]) -> Chart:
        chart = Chart(meter=meter, difficulty=request.slot)
        cycle = "LDUR"
        chart.rows = {}
        for i, plan in enumerate(plans):
            letters = "LR" if plan.count >= 2 else cycle[i % 4]
            chart.rows[plan.row] = arrows_to_line(letters, False, False)
        return chart

    density = 1.0
    plans, stream_flags = place_rows(analysis, meter, request, density)
    report_progress(0.25, "Placement des notes")
    # Closed loop on the rating, which only depends lightly on the arrows.
    estimated_tech = {key: 0 for key in ("crossovers", "full_crossovers", "half_crossovers", "footswitches",
                                         "up_footswitches", "down_footswitches", "sideswitches", "jacks",
                                         "brackets", "doublesteps")}
    best = (float("inf"), density, plans, stream_flags)
    for iteration in range(5):
        draft = naive_chart(plans)
        steps = max(len(plans), 1)
        for key in ("crossovers", "footswitches", "sideswitches", "jacks", "brackets", "doublesteps"):
            estimated_tech[key] = int(0.7 * getattr(targets, key) * steps / 100.0)
        predicted = rating.predict_meter(draft, timing, estimated_tech)
        error = meter - predicted
        if abs(error) < best[0]:
            best = (abs(error), density, plans, stream_flags)
        if abs(error) < 0.3:
            break
        density = float(np.clip(density * 2.0 ** (error * 0.16), 0.35, 2.2))
        plans, stream_flags = place_rows(analysis, meter, request, density)
        report_progress(0.25 + 0.05 * iteration, "Calibrage du niveau")
    _, density, plans, stream_flags = best

    report_progress(0.5, "Choix des flèches")
    stepper = Stepper(meter=meter, targets=targets, seed=request.seed)
    arrows = stepper.run(plans)
    _repeat_targets(plans, arrows, analysis, request.seed)
    if any(plan.target for plan in plans):
        report_progress(0.75, "Motifs des passages répétés")
        stepper = Stepper(meter=meter, targets=targets, seed=request.seed)
        arrows = stepper.run(plans)

    rows = _rows_from_plans(plans, arrows)
    rows = sanitize_rows(_add_mines(sanitize_rows(rows), analysis, meter, request.seed))

    chart = Chart(
        steps_type="dance-single",
        difficulty=request.slot,
        meter=meter,
        description=request.description or _describe(request),
        credit=request.credit,
        rows=rows,
    )
    counts, parity_rows, annotations = parity.analyze(chart, timing)
    chart.radar = metrics.format_radar(metrics.radar_values(chart, timing, analysis.duration))
    report_progress(0.95, "Bilan")
    rated = rating.predict_meter(chart, timing, counts)
    if request.meter is None:
        chart.meter = int(np.clip(round(rated), 1, 30)) if abs(rated - meter) > 1.5 else meter
    report = ChartReport(
        slot=request.slot, meter=chart.meter, rated=rated, requested_meter=request.meter,
        stats=metrics.chart_stats(chart, timing), tech=counts, theme_tech=metrics.theme_techniques(chart),
        limits=compute_limits(meter, request, analysis.bpm), density=density,
        annotations={row.row: notes for row, notes in zip(parity_rows, annotations) if notes},
        stream_flags=[bool(flag) for flag in stream_flags], seed=request.seed,
    )
    return chart, report


def _describe(request: ChartRequest) -> str:
    parts = ["AutoStepper"]
    if request.stream is not None:
        parts.append(f"ST{int(round(request.stream * 100))}")
    if request.speed is not None:
        parts.append(f"SP{int(round(request.speed * 100))}")
    if request.tech is not None:
        parts.append(f"TE{int(round(request.tech * 100))}")
    return " ".join(parts)


def build_song(analysis: SongAnalysis, charts: list[Chart]) -> Song:
    """Wrap charts in a song ready to save."""
    song = Song(timing=analysis.timing, charts=charts)
    song.tags = {
        "TITLE": analysis.title,
        "ARTIST": analysis.artist,
        "MUSIC": analysis.path.name,
        "SAMPLESTART": f"{analysis.sample_start:.6f}",
        "SAMPLELENGTH": "12.000000",
        "CREDIT": "AutoStepper",
    }
    return song


def analysis_cache_key(path: Path) -> str:
    digest = hashlib.sha1()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()[:20]
