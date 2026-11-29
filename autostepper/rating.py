"""Estimate the difficulty level (#METER) of a chart, trained on human ratings.

The generator relies on it for its closed loop: place notes, rate the chart,
adjust the density until the rating matches the requested level.
"""
from __future__ import annotations

import pickle
import warnings
from pathlib import Path
from typing import Optional

import numpy as np

from . import metrics, parity
from .simfile import Chart, ROWS_PER_MEASURE, Timing

MODEL_PATH = Path(__file__).parent / "models" / "rating.pkl"

RATING_FEATURES = (
    "bpm", "seconds", "steps", "avg_nps", "peak_nps", "active_nps",
    "nps_p50", "nps_p75", "nps_p90", "nps_p97", "density_16",
    "stream_measures", "stream_share", "full_measures", "longest_run", "long_runs_share",
    "stamina", "jump_share", "hand_share", "hold_rate", "mine_rate",
    "q8_share", "q16_share", "q12_share", "fast_share",
    "tech_crossovers", "tech_footswitches", "tech_sideswitches", "tech_jacks", "tech_brackets", "tech_doublesteps",
)


def rating_features(chart: Chart, timing: Timing, tech: Optional[dict] = None) -> dict[str, float]:
    stats = metrics.chart_stats(chart, timing)
    nps = np.array(stats.nps, dtype=float) if stats.nps else np.zeros(1)
    active = nps[nps > 0.2] if (nps > 0.2).any() else nps
    per_measure = np.array(stats.per_measure) if stats.per_measure else np.zeros(1)
    steps = max(stats.steps, 1)

    # Consecutive dense measures, the core of a chart's stamina.
    longest = current = long_total = 0
    runs: list[int] = []
    for count in per_measure:
        if count >= 16:
            current += 1
            longest = max(longest, current)
        else:
            if current:
                runs.append(current)
            current = 0
    if current:
        runs.append(current)
    long_total = sum(run for run in runs if run >= 8)

    quant = {"q8": 0, "q16": 0, "q12": 0, "fast": 0}
    for row, line in chart.rows.items():
        if any(ch in "124" for ch in line):
            beat_row = row % 48
            if beat_row == 24:
                quant["q8"] += 1
            elif beat_row in (12, 36):
                quant["q16"] += 1
            elif beat_row in (16, 32):
                quant["q12"] += 1
            elif beat_row != 0:
                quant["fast"] += 1

    # Physical load: NPS sustained over time, with an exponential recovery.
    load = peak_load = 0.0
    for value in nps:
        load = 0.88 * load + 0.12 * value ** 2
        peak_load = max(peak_load, load)

    if tech is None:
        # The model is trained on the engine's numbers, not on the corrected reading.
        tech, _, _ = parity.analyze(chart, timing, engine=True)

    bpm = timing.display_bpm()[1]
    measures = max(int(np.sum(per_measure > 0)), 1)
    full = float(np.sum(per_measure >= 16))
    return {
        "bpm": bpm,
        "seconds": stats.seconds,
        "steps": stats.steps,
        "avg_nps": stats.avg_nps,
        "peak_nps": stats.peak_nps,
        "active_nps": float(active.mean()),
        "nps_p50": float(np.percentile(active, 50)),
        "nps_p75": float(np.percentile(active, 75)),
        "nps_p90": float(np.percentile(active, 90)),
        "nps_p97": float(np.percentile(active, 97)),
        "density_16": full / measures * bpm,
        "stream_measures": stats.stream_measures,
        "stream_share": stats.stream_measures / max(stats.stream_measures + stats.break_measures, 1.0),
        "full_measures": full,
        "longest_run": float(longest),
        "long_runs_share": long_total / measures,
        "stamina": float(np.sqrt(peak_load)),
        "jump_share": stats.jumps / steps,
        "hand_share": stats.hands / steps,
        "hold_rate": 60.0 * stats.holds / max(stats.seconds, 1.0),
        "mine_rate": 60.0 * stats.mines / max(stats.seconds, 1.0),
        "q8_share": quant["q8"] / steps,
        "q16_share": quant["q16"] / steps,
        "q12_share": quant["q12"] / steps,
        "fast_share": quant["fast"] / steps,
        **{f"tech_{key}": tech[key] / steps * 100.0 for key in
           ("crossovers", "footswitches", "sideswitches", "jacks", "brackets", "doublesteps")},
    }


def load_model(path: Path):
    """Unpickle a model trained by ``tools/train_models.py``.

    scikit-learn warns whenever the version that loads a model is not the one that trained it. Between patch releases
    the models are the same: trained with 1.9.0, the rating model gives bit-identical predictions with 1.9.1 on 20,000
    feature rows. So only a change of major or minor version is shown, where a model can really break.
    """
    with warnings.catch_warnings(record=True) as caught:
        with path.open("rb") as handle:
            model = pickle.load(handle)
    for caught_warning in caught:
        message = caught_warning.message
        original = getattr(message, "original_sklearn_version", None)
        current = getattr(message, "current_sklearn_version", None)
        if original and current and original.split(".")[:2] == current.split(".")[:2]:
            continue
        warnings.warn_explicit(message, caught_warning.category, caught_warning.filename, caught_warning.lineno)
    return model


_model = None


def _load_model():
    global _model
    if _model is None and MODEL_PATH.exists():
        _model = load_model(MODEL_PATH)
    return _model


def predict_meter(chart: Chart, timing: Timing, tech: Optional[dict] = None) -> float:
    model = _load_model()
    values = rating_features(chart, timing, tech)
    if model is None:
        # Before training: density is the dominant factor.
        return max(1.0, 1.6 * values["active_nps"] + 0.25 * values["peak_nps"])
    row = np.array([[values[name] for name in RATING_FEATURES]], dtype=float)
    return float(model.predict(row)[0])
