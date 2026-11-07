"""Compute grid features and human labels for every reference song.

Audio analysis is slow, so results are cached per song in ``data/cache``.

    python tools/build_dataset.py [--workers 10]
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")

import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from autostepper import audio, features, layers, score, simfile  # noqa: E402

SONGS_ROOT = Path(r"C:\Jeux\ITGmania\Songs")
PACKS = ("ITL Online 2026", "ITL Online 2026 Unlocks", "Maxx Simz #2", "Maxx Simz #3")
CACHE = Path(__file__).resolve().parent.parent / "data" / "cache"


def song_files() -> list[Path]:
    files: list[Path] = []
    for pack in PACKS:
        for song_dir in sorted(p for p in (SONGS_ROOT / pack).iterdir() if p.is_dir()):
            found = sorted(song_dir.glob("*.ssc")) or sorted(song_dir.glob("*.sm"))
            if found:
                files.append(found[0])
    return files


def _labels(chart: simfile.Chart, rows: np.ndarray, timing: simfile.Timing) -> dict[str, np.ndarray]:
    """Per-slot human decisions, plus information on rows off our slot grid."""
    index = {int(row): i for i, row in enumerate(rows)}
    n = rows.size
    step = np.zeros(n, dtype=np.int8)
    jump = np.zeros(n, dtype=np.int8)
    hold = np.zeros(n, dtype=np.int8)
    roll = np.zeros(n, dtype=np.int8)
    mine = np.zeros(n, dtype=np.int8)
    hold_beats = np.zeros(n, dtype=np.float32)
    open_heads: dict[int, tuple[int, int]] = {}
    off_grid = 0
    for row, line in chart.sorted_rows():
        i = index.get(row)
        count = sum(ch in "124" for ch in line)
        if count and i is None:
            off_grid += 1
        if i is not None:
            step[i] = int(count > 0)
            jump[i] = int(count >= 2)
            hold[i] = int("2" in line)
            roll[i] = int("4" in line)
            mine[i] = int("M" in line)
        for column, ch in enumerate(line):
            if ch in "24":
                open_heads[column] = (row, -1 if i is None else i)
            elif ch == "3" and column in open_heads:
                head_row, head_index = open_heads.pop(column)
                if head_index >= 0:
                    hold_beats[head_index] = max(hold_beats[head_index], (row - head_row) / simfile.ROWS_PER_BEAT)
    return {"step": step, "jump": jump, "hold": hold, "roll": roll, "mine": mine,
            "hold_beats": hold_beats, "off_grid": np.array(off_grid)}


def _measure_labels(chart: simfile.Chart, measures: int) -> dict[str, np.ndarray]:
    """What the human wrote in each measure."""
    notes = np.zeros(measures, dtype=np.int16)
    triplets = np.zeros(measures, dtype=np.int16)
    fine = np.zeros(measures, dtype=np.int16)
    for row, line in chart.rows.items():
        if not any(ch in "124" for ch in line):
            continue
        measure = row // simfile.ROWS_PER_MEASURE
        if measure >= measures:
            continue
        notes[measure] += 1
        offset = row % simfile.ROWS_PER_BEAT
        if offset in (16, 32):
            triplets[measure] += 1
        elif offset not in (0, 12, 24, 36):
            fine[measure] += 1
    return {"mnotes": notes, "mtriplets": triplets, "mfine": fine}


def process(path: Path) -> str:
    target = CACHE / (hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:16] + ".npz")
    if target.exists():
        return "cached"
    try:
        song = simfile.load(path)
        charts = [c for c in song.charts if c.steps_type == "dance-single" and c.rows]
        if not charts:
            return "no singles"
        music = simfile.find_music(song)
        if music is None:
            return "no audio"
        y, sr = audio.load_audio(music)
        spectral = audio.compute_spectral(y, sr)
        extractor = features.FeatureExtractor(spectral)
        lay = layers.analyze(y, sr)
        rms = spectral.rms
        audible = np.where(rms > np.percentile(rms, 95) * 10 ** (-42.0 / 20.0))[0]
        dt = spectral.hop / spectral.sr
        first_sound = float(audible[0] * dt) if audible.size else 0.0
        last_sound = float(audible[-1] * dt) if audible.size else spectral.duration
        payload: dict[str, np.ndarray] = {
            "path": np.array(str(path)),
            "duration": np.array(spectral.duration),
            "n_charts": np.array(len(charts)),
        }
        for k, chart in enumerate(charts):
            timing = song.chart_timing(chart)
            if timing.has_gimmicks():
                continue  # warps and negative BPMs break the link between audio and grid
            last_row = chart.last_row() + simfile.ROWS_PER_MEASURE
            song_score = score.build_score(lay, timing, last_row)
            context = features.ScoreContext(song_score)
            rows = features.candidate_rows(song_score, last_row)
            x = extractor.extract(rows, timing, context, meter=float(chart.meter))
            labels = _labels(chart, rows, timing)
            measures = int(np.ceil(song_score.rows.size / (score.GRID_SIZE * 4)))
            flux = features.measure_flux(extractor, timing, measures)
            mx = features.measure_features(context, timing, float(chart.meter), spectral.duration,
                                           first_sound, last_sound, flux=flux)
            payload[f"x_{k}"] = x
            payload[f"rows_{k}"] = rows
            payload[f"meter_{k}"] = np.array(chart.meter)
            payload[f"difficulty_{k}"] = np.array(chart.difficulty)
            payload[f"mx_{k}"] = mx
            for name, value in labels.items():
                payload[f"{name}_{k}"] = value
            for name, value in _measure_labels(chart, measures).items():
                payload[f"{name}_{k}"] = value
        CACHE.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(target, **payload)
        return "ok"
    except Exception as error:  # one bad song must not stop the whole dataset
        import traceback
        return f"error {path.parent.name}: {error!r} {traceback.format_exc()[-500:]}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    files = song_files()
    if args.limit:
        files = files[:args.limit]
    print(f"{len(files)} songs")
    tally: dict[str, int] = {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for result in pool.map(process, files, chunksize=1):
            key = result.split(" ")[0]
            tally[key] = tally.get(key, 0) + 1
            if key == "error":
                print(result)
    print(tally)


if __name__ == "__main__":
    main()
