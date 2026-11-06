"""Generate charts for songs the models never saw, and compare with the human chart.

For each held-out song we ask for the same level as the human chart, using its
timing, then compare. Needs ``python tools/train_models.py --holdout`` first.

    python tools/eval_generator.py [--limit 40] [--detected]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from autostepper import audio, features, generate, metrics, parity, rating, simfile, stepper  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
HOLDOUT = ROOT / "data" / "holdout_models"
TECH = ("crossovers", "footswitches", "sideswitches", "jacks", "brackets", "doublesteps")


def _steps(chart: simfile.Chart) -> set[int]:
    return {row for row, line in chart.rows.items() if any(ch in "124" for ch in line)}


def _pattern_score(chart: simfile.Chart, meter: int) -> float:
    """Average per-arrow log-likelihood under the style model of that level."""
    model = stepper.StyleModel.for_meter(meter)
    history = ""
    total = count = 0
    for _, line in chart.sorted_rows():
        arrows = [letter for letter, ch in zip("LDUR", line) if ch in "124"]
        if len(arrows) != 1:
            if arrows:
                history = ""
            continue
        total += model.logp[history[-3:]]["LDUR".index(arrows[0])]
        count += 1
        history += arrows[0]
    return total / max(count, 1)


def _trills(chart: simfile.Chart) -> tuple[float, float]:
    """Share of 4-note windows forming ABAB, and share of arrows on the sides."""
    arrows = []
    for _, line in chart.sorted_rows():
        found = [letter for letter, ch in zip("LDUR", line) if ch in "124"]
        if len(found) == 1:
            arrows.append(found[0])
    if len(arrows) < 8:
        return 0.0, 0.0
    trills = sum(1 for i in range(3, len(arrows)) if arrows[i] == arrows[i - 2] and arrows[i - 1] == arrows[i - 3] != arrows[i])
    return trills / len(arrows), sum(1 for a in arrows if a in "LR") / len(arrows)


def _describe(chart: simfile.Chart, timing: simfile.Timing, tech: dict, meter: int) -> dict:
    stats = metrics.chart_stats(chart, timing)
    steps = max(stats.steps, 1)
    trill, sides = _trills(chart)
    return {
        "trill": trill, "sides": sides,
        "steps": stats.steps, "nps": stats.avg_nps, "peak": stats.peak_nps,
        "stream": stats.stream_measures / max(stats.stream_measures + stats.break_measures, 1.0),
        "jump_share": stats.jumps / steps,
        "hold_rate": 60.0 * stats.holds / max(stats.seconds, 1.0),
        "mine_rate": 60.0 * stats.mines / max(stats.seconds, 1.0),
        "pattern": _pattern_score(chart, meter),
        **{key: 100.0 * tech[key] / steps for key in TECH},
    }


def evaluate(args: tuple[str, bool]) -> list[dict]:
    path_text, detected = args
    generate.MODELS_DIR = HOLDOUT
    path = Path(path_text)
    results: list[dict] = []
    try:
        song = simfile.load(path)
        music = path.parent / song.music
        if not music.exists():
            found = list(path.parent.glob("*.ogg")) + list(path.parent.glob("*.mp3"))
            if not found:
                return results
            music = found[0]
        charts = [c for c in song.charts if c.steps_type == "dance-single" and c.rows]
        charts = [c for c in charts if not song.chart_timing(c).has_gimmicks()]
        if not charts:
            return results
        base_timing = song.chart_timing(charts[0])
        analysis = generate.analyze_song(music, forced_timing=None if detected else base_timing)
        for human in charts:
            timing = song.chart_timing(human)
            if timing is not base_timing and not detected:
                analysis_for = generate.reanalyze_with_timing(analysis, timing)
            else:
                analysis_for = analysis
            chart, report = generate.generate_chart(analysis_for, generate.ChartRequest(slot=human.difficulty, meter=human.meter))
            human_tech, _, _ = parity.analyze(human, timing)
            mine_steps = _steps(chart)
            their_steps = _steps(human)
            overlap = len(mine_steps & their_steps)
            precision = overlap / max(len(mine_steps), 1)
            recall = overlap / max(len(their_steps), 1)
            results.append({
                "song": path.parent.name,
                "meter": human.meter,
                "rated": report.rated,
                "rated_human": rating.predict_meter(human, timing, human_tech),
                "f1": 2 * precision * recall / max(precision + recall, 1e-9),
                "precision": precision,
                "recall": recall,
                "generated": _describe(chart, analysis_for.timing, report.tech, human.meter),
                "human": _describe(human, timing, human_tech, human.meter),
                "bpm": analysis_for.bpm,
            })
    except Exception as error:  # report and move on: this is a survey
        import traceback
        results.append({"song": path.parent.name, "error": repr(error), "trace": traceback.format_exc()[-600:]})
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--detected", action="store_true", help="use detected timing instead of the human one")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    songs = (HOLDOUT / "songs.txt").read_text(encoding="utf-8").splitlines()[:args.limit]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        batches = list(pool.map(evaluate, [(s, args.detected) for s in songs], chunksize=1))
    records = [r for batch in batches for r in batch]
    errors = [r for r in records if "error" in r]
    records = [r for r in records if "error" not in r]
    for error in errors[:6]:
        print("ERROR", error["song"], error["error"], error.get("trace", ""))
    print(f"{len(records)} charts on held-out songs, {len(errors)} failures")
    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "data" / "eval_generator.json").write_text(json.dumps(records), encoding="utf-8")

    def row(label: str, group: list[dict]) -> None:
        if not group:
            return
        keys = ("nps", "peak", "stream", "jump_share", "hold_rate", "mine_rate", "pattern", "trill", "sides") + TECH
        rated_error = np.mean([abs(r["rated"] - r["meter"]) for r in group])
        print(f"\n{label}: {len(group)} charts, F1 {np.mean([r['f1'] for r in group]):.3f}, "
              f"precision {np.mean([r['precision'] for r in group]):.3f}, recall {np.mean([r['recall'] for r in group]):.3f}, "
              f"rating error {rated_error:.2f} (human charts: {np.mean([abs(r['rated_human'] - r['meter']) for r in group]):.2f})")
        print("  " + " ".join(f"{key[:9]:>9s}" for key in keys))
        print("  " + " ".join(f"{np.mean([r['generated'][key] for r in group]):9.2f}" for key in keys) + "   generated")
        print("  " + " ".join(f"{np.mean([r['human'][key] for r in group]):9.2f}" for key in keys) + "   human")

    row("all levels", records)
    for low, high in ((1, 4), (5, 8), (9, 10), (11, 12), (13, 20)):
        row(f"level {low}-{high}", [r for r in records if low <= r["meter"] <= high])


if __name__ == "__main__":
    main()
