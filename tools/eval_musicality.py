"""Does the chart follow the music? Compare the generator with human charts.

The F1 of ``eval_generator.py`` is blind to the worst defect a chart can have: a
wall of 16ths scores well as soon as the human also streams nearby. These numbers
look at what a player feels instead, for the same songs and levels as the human:

    density_vs_human  per-measure correlation of note counts with the human chart
    density_vs_energy per-measure correlation of note counts with loudness
    calm_ratio        notes per measure in the quietest quarter / the loudest quarter
    density_cv        how much density moves from measure to measure (relief)
    stream_share      measures holding 16 notes or more
    stream_run        mean length of those runs, in measures
    stream_f1         do we stream on the same measures as the human?
    pattern_bits      entropy of the rhythm of a measure, in bits (rhythmic variety)
    f1_off_stream     note placement outside the measures the human streams
    fine_share        notes on 24ths, 32nds and finer, per 100 notes
    fine_recall       beats where the human writes those and we do as well
    triplet_share     notes on 12ths, per 100 notes
    onset_lift        onset strength under our notes / on average on the 16th grid
    calm_share        notes per measure in the measures the analysis calls calm / elsewhere
    on_attack         share of notes on an attack of a rhythm voice (kick, snare, bass, melody)
    silent_share      share of notes where no voice attacks, hats included
    strong_recall     share of the strong attacks on 4ths, 8ths and 16ths that get a note
    follows_attacks   per-measure correlation of note counts with the attacks the measure offers
    fine_precision    beats where we write 24ths or 32nds and the human writes something finer than 16ths too
    triplet_recall    beats where the human writes 12ths and we do as well
    same_arrow_lift   P(same arrow | same melody note) / P(same arrow | another note)
    contour           when the melody moves, how often the arrows move the same way (0.5: unrelated)

    python tools/eval_musicality.py [--limit 40] [--workers 8] [--out name]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")

import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from autostepper import generate, simfile  # noqa: E402
from autostepper.simfile import ROWS_PER_BEAT, ROWS_PER_MEASURE  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
HOLDOUT = ROOT / "data" / "holdout_models"
STRAIGHT = {0, 12, 24, 36}
TRIPLET = {16, 32}
BANDS = ((1, 4), (5, 8), (9, 10), (11, 12), (13, 14), (15, 30))
KEYS = ("density_vs_human", "follows_attacks", "calm_share", "density_cv", "stream_share", "stream_run",
        "stream_f1", "pattern_bits", "f1_off_stream", "on_attack", "silent_share", "strong_recall",
        "fine_share", "fine_recall", "fine_precision", "triplet_share", "triplet_recall", "same_arrow_lift", "contour")
HEIGHT = {"L": 1.0, "D": 0.0, "U": 2.0, "R": 1.0}
ACROSS = {"L": 0.0, "D": 1.0, "U": 1.0, "R": 2.0}


def step_rows(chart: simfile.Chart) -> list[int]:
    return sorted(row for row, line in chart.rows.items() if any(ch in "124" for ch in line))


def _correlation(a: np.ndarray, b: np.ndarray) -> float:
    if a.size < 3 or a.std() < 1e-9 or b.std() < 1e-9:
        return 0.0
    return float(np.corrcoef(a, b)[0, 1])


def _f1(mine: set, theirs: set) -> float:
    if not mine or not theirs:
        return 1.0 if not mine and not theirs else 0.0
    overlap = len(mine & theirs)
    return 2.0 * overlap / (len(mine) + len(theirs))


def melody_relation(chart: simfile.Chart, timing: simfile.Timing, layers) -> tuple[float, float]:
    """How the arrows relate to the melody: repeated notes and contour."""
    singles = [(row, "LDUR"[line.index(ch)]) for row, line in chart.sorted_rows()
               for ch in "124" if line.count("1") + line.count("2") + line.count("4") == 1 and ch in line]
    if len(singles) < 16:
        return float("nan"), float("nan")
    seconds = np.array([timing.row_to_sec(row) for row, _ in singles])
    index = np.clip(np.round(seconds / layers.dt).astype(int), 0, layers.frames - 1)
    pitch = layers.pitch[index]
    same_note_same_arrow = same_note = other_same_arrow = other = 0
    agree = moved = 0
    for i in range(1, len(singles)):
        if pitch[i] <= 0 or pitch[i - 1] <= 0 or seconds[i] - seconds[i - 1] > 1.0:
            continue
        interval = float(pitch[i] - pitch[i - 1])
        a, b = singles[i - 1][1], singles[i][1]
        if abs(interval) < 0.6:
            same_note += 1
            same_note_same_arrow += a == b
        else:
            other += 1
            other_same_arrow += a == b
            direction = (HEIGHT[b] - HEIGHT[a]) + 0.5 * (ACROSS[b] - ACROSS[a])
            if direction != 0.0:
                moved += 1
                agree += (direction > 0) == (interval > 0)
    if same_note < 5 or other < 5 or moved < 5:
        return float("nan"), float("nan")
    p_same = same_note_same_arrow / same_note
    p_other = other_same_arrow / other
    return p_same / max(p_other, 0.01), agree / moved


def voice_relation(analysis, first: int, last: int):
    """A function giving, for the rows of a chart, how they relate to the detected voices."""
    from autostepper import features
    score = analysis.score
    context = analysis.context
    playable = np.resize(context.playable, last + 1)[first:last + 1]
    on_grid = np.isin(score.rows % ROWS_PER_BEAT, tuple(STRAIGHT))
    inside = (score.rows >= first * ROWS_PER_MEASURE) & (score.rows < (last + 1) * ROWS_PER_MEASURE)
    strong = np.flatnonzero((context.attack >= 0.6) & on_grid & inside)

    def relate(rows: list[int]) -> dict:
        kept = np.array([row for row in rows if row % ROWS_PER_BEAT in features.BEAT_CLASS
                         and first * ROWS_PER_MEASURE <= row < (last + 1) * ROWS_PER_MEASURE], dtype=np.int64)
        if kept.size == 0:
            return {"on_attack": 0.0, "silent_share": 0.0, "strong_recall": 0.0, "follows_attacks": 0.0}
        index = np.clip(score.index_of(kept), 0, score.rows.size - 1)
        attack = context.attack[index] >= features.LIT
        anything = context.attack_hat[index] >= features.LIT
        written = set(kept.tolist())
        counts = np.bincount(kept // ROWS_PER_MEASURE - first, minlength=last - first + 1).astype(float)
        return {
            "on_attack": float(attack.mean()),
            "silent_share": float((~anything).mean()),
            "strong_recall": float(np.mean([int(score.rows[i]) in written for i in strong])) if strong.size else 0.0,
            "follows_attacks": _correlation(counts, playable),
        }

    return relate


def _fine_beats(rows: list[int]) -> set[int]:
    return {row // ROWS_PER_BEAT for row in rows if row % ROWS_PER_BEAT not in STRAIGHT | TRIPLET}


def describe(rows: list[int], first: int, last: int, energy: np.ndarray, flux_at, grid_flux: float) -> dict:
    """Numbers that only depend on one chart. Range: measures first..last inclusive."""
    counts = np.zeros(last - first + 1)
    patterns: Counter = Counter()
    by_measure: dict[int, list[int]] = {}
    for row in rows:
        measure = row // ROWS_PER_MEASURE
        if first <= measure <= last:
            counts[measure - first] += 1
            by_measure.setdefault(measure, []).append(row % ROWS_PER_MEASURE)
    for positions in by_measure.values():
        patterns[tuple(sorted(positions))] += 1
    total = sum(patterns.values())
    bits = -sum(c / total * math.log2(c / total) for c in patterns.values()) if total else 0.0

    level = energy[first:last + 1]
    level = np.resize(level, counts.size) if level.size != counts.size else level
    quiet = level <= np.percentile(level, 25)
    loud = level >= np.percentile(level, 75)
    loud_mean = float(counts[loud].mean()) if loud.any() else 0.0
    calm_ratio = float(counts[quiet].mean()) / loud_mean if quiet.any() and loud_mean > 0 else 0.0

    stream = counts >= 16
    runs, length = [], 0
    for value in stream:
        if value:
            length += 1
        elif length:
            runs.append(length)
            length = 0
    if length:
        runs.append(length)
    notes = max(len(rows), 1)
    fine = sum(1 for row in rows if row % ROWS_PER_BEAT not in STRAIGHT | TRIPLET)
    triplets = sum(1 for row in rows if row % ROWS_PER_BEAT in TRIPLET)
    return {
        "counts": counts, "stream": stream,
        "density_vs_energy": _correlation(counts, level),
        "calm_ratio": calm_ratio,
        "density_cv": float(counts.std() / max(counts.mean(), 1e-6)),
        "stream_share": float(stream.mean()),
        "stream_run": float(np.mean(runs)) if runs else 0.0,
        "pattern_bits": bits,
        "fine_share": 100.0 * fine / notes,
        "triplet_share": 100.0 * triplets / notes,
        "onset_lift": float(np.mean([flux_at(row) for row in rows])) / max(grid_flux, 1e-6) if rows else 0.0,
    }


def evaluate(path_text: str) -> list[dict]:
    generate.MODELS_DIR = HOLDOUT
    path = Path(path_text)
    results: list[dict] = []
    try:
        song = simfile.load(path)
        music = simfile.find_music(song)
        if music is None:
            return results
        charts = [c for c in song.charts if c.steps_type == "dance-single" and c.rows]
        charts = [c for c in charts if not song.chart_timing(c).has_gimmicks()]
        if not charts:
            return results
        base = song.chart_timing(charts[0])
        analysis = generate.analyze_song(music, forced_timing=base)
        for human in charts:
            timing = song.chart_timing(human)
            current = analysis if timing is base else generate.reanalyze_with_timing(analysis, timing)
            chart, report = generate.generate_chart(current, generate.ChartRequest(slot=human.difficulty, meter=human.meter))
            their_rows, my_rows = step_rows(human), step_rows(chart)
            if len(their_rows) < 16:
                continue
            first, last = their_rows[0] // ROWS_PER_MEASURE, their_rows[-1] // ROWS_PER_MEASURE
            extractor = current.extractor

            def flux_at(row: int) -> float:
                second = np.array([timing.row_to_sec(row)])
                return float(extractor._at(extractor.flux, second)[0])

            grid = np.arange(first * ROWS_PER_MEASURE, (last + 1) * ROWS_PER_MEASURE, 12)
            grid_flux = float(np.mean([flux_at(int(row)) for row in grid[::3]]))
            theirs = describe(their_rows, first, last, current.measure_energy, flux_at, grid_flux)
            mine = describe(my_rows, first, last, current.measure_energy, flux_at, grid_flux)
            their_stream = {first + i for i, s in enumerate(theirs["stream"]) if s}
            my_stream = {first + i for i, s in enumerate(mine["stream"]) if s}
            mine["density_vs_human"] = _correlation(mine["counts"], theirs["counts"])
            theirs["density_vs_human"] = 1.0
            mine["stream_f1"] = _f1(my_stream, their_stream) if their_stream or my_stream else float("nan")
            theirs["stream_f1"] = 1.0
            off_mine = {r for r in my_rows if r // ROWS_PER_MEASURE not in their_stream}
            off_theirs = {r for r in their_rows if r // ROWS_PER_MEASURE not in their_stream}
            mine["f1_off_stream"] = _f1(off_mine, off_theirs)
            theirs["f1_off_stream"] = 1.0
            their_fine, my_fine = _fine_beats(their_rows), _fine_beats(my_rows)
            mine["fine_recall"] = len(their_fine & my_fine) / len(their_fine) if their_fine else float("nan")
            theirs["fine_recall"] = 1.0 if their_fine else float("nan")
            calm = np.resize(current.calm, last + 1)[first:last + 1] if current.calm is not None else None
            for block in (theirs, mine):
                if calm is not None and calm.any() and (~calm).any():
                    outside = float(block["counts"][~calm].mean())
                    block["calm_share"] = float(block["counts"][calm].mean()) / outside if outside > 0 else float("nan")
                else:
                    block["calm_share"] = float("nan")
                del block["counts"], block["stream"]
            voices = voice_relation(current, first, last)
            theirs.update(voices(their_rows))
            mine.update(voices(my_rows))
            def tuplets(rows):
                return {row // ROWS_PER_BEAT for row in rows if row % ROWS_PER_BEAT in TRIPLET}
            their_triplets, my_triplets = tuplets(their_rows), tuplets(my_rows)
            mine["triplet_recall"] = len(their_triplets & my_triplets) / len(their_triplets) if their_triplets else float("nan")
            theirs["triplet_recall"] = 1.0 if their_triplets else float("nan")
            mine["fine_precision"] = len(my_fine & (their_fine | their_triplets)) / len(my_fine) if my_fine else float("nan")
            theirs["fine_precision"] = 1.0 if their_fine else float("nan")
            if current.layers is not None:
                mine["same_arrow_lift"], mine["contour"] = melody_relation(chart, timing, current.layers)
                theirs["same_arrow_lift"], theirs["contour"] = melody_relation(human, timing, current.layers)
            else:
                mine["same_arrow_lift"] = mine["contour"] = theirs["same_arrow_lift"] = theirs["contour"] = float("nan")
            results.append({"song": path.parent.name, "meter": human.meter, "rated": report.rated,
                            "generated": mine, "human": theirs})
    except Exception as error:  # report and move on: this is a survey
        import traceback
        results.append({"song": path.parent.name, "error": repr(error), "trace": traceback.format_exc()[-800:]})
    return results


def _table(records: list[dict]) -> None:
    def mean(group: list[dict], who: str, key: str) -> float:
        values = [r[who][key] for r in group if not math.isnan(r[who][key])]
        return float(np.mean(values)) if values else float("nan")

    print(f"{'':6s}" + " ".join(f"{key[:11]:>11s}" for key in KEYS))
    for label, group in [("all", records)] + [(f"{a}-{b}", [r for r in records if a <= r["meter"] <= b]) for a, b in BANDS]:
        if not group:
            continue
        print(f"{label:6s}" + " ".join(f"{mean(group, 'generated', key):11.2f}" for key in KEYS)
              + f"   generated ({len(group)})")
        print(f"{'':6s}" + " ".join(f"{mean(group, 'human', key):11.2f}" for key in KEYS) + "   human")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--out", default="eval_musicality")
    args = parser.parse_args()
    songs = (HOLDOUT / "songs.txt").read_text(encoding="utf-8").splitlines()[:args.limit]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        batches = list(pool.map(evaluate, songs, chunksize=1))
    records = [r for batch in batches for r in batch]
    errors = [r for r in records if "error" in r]
    records = [r for r in records if "error" not in r]
    for error in errors[:6]:
        print("ERROR", error["song"], error["error"], error.get("trace", ""))
    print(f"{len(records)} charts on held-out songs, {len(errors)} failures, "
          f"rating error {np.mean([abs(r['rated'] - r['meter']) for r in records]):.2f}")
    (ROOT / "data" / f"{args.out}.json").write_text(json.dumps(records), encoding="utf-8")
    _table(records)


if __name__ == "__main__":
    main()
