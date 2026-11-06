"""Score BPM and offset detection against the timing of reference charts.

    python tools/eval_tempo.py [--limit 80] [--out data/eval_tempo.jsonl]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from autostepper import audio, simfile  # noqa: E402

SONGS_ROOT = Path(r"C:\Jeux\ITGmania\Songs")
PACKS = ("ITL Online 2026", "ITL Online 2026 Unlocks")


def song_list() -> list[Path]:
    files: list[Path] = []
    for pack in PACKS:
        for song_dir in sorted(p for p in (SONGS_ROOT / pack).iterdir() if p.is_dir()):
            ssc = sorted(song_dir.glob("*.ssc")) or sorted(song_dir.glob("*.sm"))
            if ssc:
                files.append(ssc[0])
    return files


def evaluate(path: Path) -> dict:
    try:
        song = simfile.load(path)
        music = path.parent / song.music
        if not music.exists():
            found = list(path.parent.glob("*.ogg")) + list(path.parent.glob("*.mp3"))
            if not found:
                return {"path": str(path), "error": "no audio"}
            music = found[0]
        started = time.time()
        y, sr = audio.load_audio(music)
        spectral = audio.compute_spectral(y, sr)
        tempo = audio.estimate_tempo(spectral)
        elapsed = time.time() - started
    except Exception as error:  # one bad file must not stop the evaluation
        return {"path": str(path), "error": repr(error)}

    truth = song.timing
    truth_bpm = truth.bpms[0][1]
    constant_truth = truth.is_constant_bpm() and not truth.stops and not truth.warps
    bpm = tempo.bpms[0][1]
    record = {
        "song": path.parent.name,
        "truth_bpm": truth_bpm,
        "truth_constant": constant_truth,
        "truth_bpms": truth.bpms[:8],
        "bpm": bpm,
        "detected_constant": tempo.constant,
        "detected_bpms": tempo.bpms[:8],
        "offset": tempo.offset,
        "truth_offset": truth.offset,
        "seconds": elapsed,
        "confidence": tempo.confidence,
    }
    # Beat and bar phase errors, evaluated only when the tempo is right.
    beat = 60.0 / truth_bpm
    mine = -tempo.offset
    theirs = -truth.offset
    for label, period in (("beat", beat), ("half", beat / 2.0), ("bar", beat * 4.0)):
        delta = (mine - theirs) % period
        record[f"{label}_error"] = float(min(delta, delta - period, key=abs))

    # The real test: do the notes a human placed land on our grid?
    chart = max((c for c in song.charts if c.rows), key=lambda c: len(c.rows), default=None)
    if chart is not None:
        timing = simfile.Timing(offset=tempo.offset, bpms=tempo.bpms)
        chart_timing = song.chart_timing(chart)
        steps = [row for row, line in chart.rows.items() if any(ch in "124" for ch in line)]
        errors = []
        for row in steps:
            t = chart_timing.row_to_sec(row)
            position = timing.sec_to_beat(t)
            index = max(0, int(np.searchsorted(timing._beats, position, side="right")) - 1)
            seconds_per_beat = timing._spb[index]
            errors.append(min(abs(position - round(position * d) / d) * seconds_per_beat for d in (4, 3)))
        errors = np.array(errors)
        record["on_grid_15ms"] = float(np.mean(errors < 0.015))
        record["on_grid_30ms"] = float(np.mean(errors < 0.030))
    return record


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--out", default="data/eval_tempo.jsonl")
    args = parser.parse_args()

    files = song_list()
    if args.limit:
        step = max(1, len(files) // args.limit)
        files = files[::step][:args.limit]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        records = list(pool.map(evaluate, files, chunksize=1))

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record) + "\n")

    good = [r for r in records if "error" not in r]
    print(f"{len(good)}/{len(records)} songs analyzed, mean {np.mean([r['seconds'] for r in good]):.1f}s per song")
    constant = [r for r in good if r["truth_constant"]]
    if not constant:
        return
    for label, subset in (("all", good), ("constant", constant), ("variable", [r for r in good if not r["truth_constant"]])):
        on_grid = [r["on_grid_15ms"] for r in subset if "on_grid_15ms" in r]
        if on_grid:
            print(f"human notes on our grid within 15 ms [{label}, {len(on_grid)} songs]: "
                  f"mean {100 * np.mean(on_grid):.1f}%, median {100 * np.median(on_grid):.1f}%, "
                  f"songs above 90%: {100 * np.mean(np.array(on_grid) > 0.9):.0f}%")

    def classify(r: dict) -> str:
        ratio = r["bpm"] / r["truth_bpm"]
        if abs(r["bpm"] - r["truth_bpm"]) < 0.06:
            return "exact"
        if abs(r["bpm"] - r["truth_bpm"]) < 0.5:
            return "close"
        for name, value in (("double", 2.0), ("half", 0.5), ("3/2", 1.5), ("2/3", 2 / 3), ("x4", 4.0), ("/4", 0.25)):
            if abs(ratio - value) < 0.01:
                return name
        return "wrong"

    kinds: dict[str, int] = {}
    for r in constant:
        kinds[classify(r)] = kinds.get(classify(r), 0) + 1
    print(f"constant-BPM songs: {len(constant)}; classification: {kinds}")
    exact = [r for r in constant if classify(r) in ("exact", "close")]
    if exact:
        beat_err = np.array([r["beat_error"] for r in exact]) * 1000
        half_err = np.array([r["half_error"] for r in exact]) * 1000
        bar_err = np.array([r["bar_error"] for r in exact]) * 1000
        print(f"offset, on correct BPM ({len(exact)} songs):")
        print(f"  beat error median {np.median(beat_err):+.1f} ms, MAD {np.median(np.abs(beat_err - np.median(beat_err))):.1f} ms")
        print(f"  half-beat error median {np.median(half_err):+.1f} ms")
        for ms in (10, 20, 30, 50):
            print(f"  within {ms} ms of a beat (after bias removal): "
                  f"{100 * np.mean(np.abs(beat_err - np.median(beat_err)) < ms):.1f}%, "
                  f"of a half-beat: {100 * np.mean(np.abs(half_err - np.median(half_err)) < ms):.1f}%")
        print(f"  bar correct within 50 ms: {100 * np.mean(np.abs(bar_err - np.median(beat_err)) < 50):.1f}%")
    variable = [r for r in good if not r["truth_constant"]]
    print(f"variable-timing songs: {len(variable)}; detected as variable: "
          f"{sum(not r['detected_constant'] for r in variable)}; "
          f"false variable on constant songs: {sum(not r['detected_constant'] for r in constant)}")
    bad = [r for r in constant if classify(r) not in ("exact", "close")]
    for r in bad[:15]:
        print(f"  {r['song'][:45]:45s} truth {r['truth_bpm']:7.2f} got {r['bpm']:7.2f} {classify(r)}")


if __name__ == "__main__":
    main()
