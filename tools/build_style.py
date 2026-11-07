"""Learn the stepping style of the reference packs: patterns, jumps, density.

Uses the engine's foot assignment (our port) to read each chart as a walk, then
counts how stepartists move. Writes ``autostepper/models/style.json``.

    python tools/build_style.py
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from autostepper import metrics, parity, simfile  # noqa: E402

SONGS_ROOT = Path(r"C:\Jeux\ITGmania\Songs")
PACKS = ("ITL Online 2026", "ITL Online 2026 Unlocks", "Maxx Simz #2", "Maxx Simz #3")
OUT = Path(__file__).resolve().parent.parent / "autostepper" / "models" / "style.json"

ARROWS = "LDUR"
MIRROR = {"L": "R", "R": "L", "D": "D", "U": "U"}
BANDS = ((1, 4), (5, 6), (7, 8), (9, 10), (11, 12), (13, 14), (15, 30))


def band_of(meter: int) -> str:
    for low, high in BANDS:
        if low <= meter <= high:
            return f"{low}-{high}"
    return f"{BANDS[-1][0]}-{BANDS[-1][1]}"


def _files() -> list[Path]:
    files: list[Path] = []
    for pack in PACKS:
        for song_dir in sorted(p for p in (SONGS_ROOT / pack).iterdir() if p.is_dir()):
            found = sorted(song_dir.glob("*.ssc")) or sorted(song_dir.glob("*.sm"))
            if found:
                files.append(found[0])
    return files


def _mirror(text: str) -> str:
    return "".join(MIRROR.get(ch, ch) for ch in text)


def analyze(path: Path) -> list[dict]:
    try:
        song = simfile.load(path)
    except Exception:  # broken simfiles are simply skipped in a survey
        return []
    results = []
    for chart in song.charts:
        if chart.steps_type != "dance-single" or not chart.rows:
            continue
        timing = song.chart_timing(chart)
        if timing.has_gimmicks():
            continue
        counts, rows, annotations = parity.analyze(chart, timing, engine=True)
        if not rows:
            continue
        stats = metrics.chart_stats(chart, timing)
        grams = Counter()
        jump_types = Counter()
        jump_beats = Counter()
        hold_arrows = Counter()
        hold_lengths = []
        mines_context = Counter()
        gap_foot = Counter()   # (gap bucket, same foot?) -> count
        tech_gap = Counter()
        runs = []
        run = ""
        previous_second = None
        history: list[str] = []
        times = np.array([row.second for row in rows])
        gaps = np.diff(times) if times.size > 1 else np.array([1.0])
        gaps = gaps[gaps > 0.01]
        previous_foot = None

        lines = dict(chart.rows)
        for row_index, row in enumerate(rows):
            line = lines.get(row.row, "0000")
            arrows = "".join(a for a, ch in zip(ARROWS, line) if ch in "124")
            gap = None if previous_second is None else row.second - previous_second
            previous_second = row.second
            for tech in annotations[row_index]:
                tech_gap[tech] += 1

            if len(arrows) >= 2:
                jump_types[arrows] += 1
                jump_beats[int(row.row % simfile.ROWS_PER_BEAT == 0) + int(row.row % (2 * simfile.ROWS_PER_BEAT) == 0)
                           + int(row.row % simfile.ROWS_PER_MEASURE == 0)] += 1
                history = []
                previous_foot = None
                if run:
                    runs.append(run)
                    run = ""
                continue
            if len(arrows) != 1:
                continue
            foot = "L" if row.where[parity.LEFT_HEEL] != parity.INVALID else "R"
            if previous_foot is not None and gap is not None:
                bucket = min(int(gap / 0.05), 20)
                gap_foot[f"{bucket}:{int(foot == previous_foot)}"] += 1
            previous_foot = foot
            history.append(arrows)
            if gap is not None and gap > 0.6:
                history = [arrows]
            context = history[-4:]
            for size in range(1, len(context) + 1):
                gram = "".join(context[-size:])
                grams[gram] += 1
                grams[_mirror(gram)] += 1
            if gap is not None and gap < 0.2:
                run += arrows
            else:
                if len(run) >= 8:
                    runs.append(run)
                run = arrows
        if len(run) >= 8:
            runs.append(run)

        # Holds: arrow and length distribution
        open_heads: dict[int, int] = {}
        for row_number, line in chart.sorted_rows():
            for column, ch in enumerate(line):
                if ch in "24":
                    open_heads[column] = row_number
                    hold_arrows[ARROWS[column]] += 1
                elif ch == "3" and column in open_heads:
                    hold_lengths.append((row_number - open_heads.pop(column)) / simfile.ROWS_PER_BEAT)
                elif ch == "M":
                    mines_context[ARROWS[column]] += 1

        results.append({
            "meter": chart.meter,
            "band": band_of(chart.meter),
            "bpm": timing.display_bpm()[1],
            "steps": stats.steps,
            "seconds": stats.seconds,
            "avg_nps": stats.avg_nps,
            "peak_nps": stats.peak_nps,
            "stream": stats.stream_measures,
            "break": stats.break_measures,
            "jumps": stats.jumps,
            "hands": stats.hands,
            "holds": stats.holds,
            "rolls": stats.rolls,
            "mines": stats.mines,
            "per_measure": stats.per_measure,
            "tech": counts,
            "grams": dict(grams),
            "jump_types": dict(jump_types),
            "jump_beats": dict(jump_beats),
            "hold_arrows": dict(hold_arrows),
            "hold_lengths": hold_lengths,
            "gap_foot": dict(gap_foot),
            "runs": runs[:40],
            "rows_q": _quant(chart),
            "gap_percentiles": [float(np.percentile(gaps, q)) for q in (1, 5, 20, 50)] if gaps.size else [1, 1, 1, 1],
        })
    return results


def _quant(chart: simfile.Chart) -> dict[str, int]:
    quant = Counter()
    for row, line in chart.rows.items():
        if any(ch in "124" for ch in line):
            beat_row = row % simfile.ROWS_PER_BEAT
            if beat_row == 0:
                quant["q4"] += 1
            elif beat_row == 24:
                quant["q8"] += 1
            elif beat_row in (12, 36):
                quant["q16"] += 1
            elif beat_row in (16, 32):
                quant["q12"] += 1
            elif beat_row % 8 == 0:
                quant["q24"] += 1
            else:
                quant["q32"] += 1
    return dict(quant)


def main() -> None:
    files = _files()
    with ProcessPoolExecutor(max_workers=6) as pool:
        charts = [c for batch in pool.map(analyze, files, chunksize=4) for c in batch]
    print(f"{len(charts)} charts analyzed")

    # Per-meter curves: medians of what a chart of that level looks like.
    by_meter: dict[int, list[dict]] = defaultdict(list)
    for chart in charts:
        by_meter[min(chart["meter"], 22)].append(chart)

    def percentile_row(values) -> list[float]:
        return [round(float(np.percentile(values, p)), 3) for p in (20, 50, 80)]

    meters = {}
    for meter, group in sorted(by_meter.items()):
        def share(key):
            return percentile_row([c.get(key, 0) / max(c["steps"], 1) for c in group])
        q_shares = {}
        for q in ("q4", "q8", "q12", "q16", "q24", "q32"):
            q_shares[q] = round(float(np.mean([c["rows_q"].get(q, 0) / max(c["steps"], 1) for c in group])), 4)
        tech_means = {}
        for key in ("crossovers", "footswitches", "sideswitches", "jacks", "brackets", "doublesteps"):
            tech_means[key] = round(float(np.mean([c["tech"][key] / max(c["steps"], 1) for c in group])), 4)
        stream_share = [c["stream"] / max(c["stream"] + c["break"], 1) for c in group]
        full_measures = [
            sum(1 for n in c["per_measure"] if n >= 16) / max(1, sum(1 for n in c["per_measure"] if n > 0))
            for c in group
        ]
        tech_medians = {}
        for key in ("crossovers", "footswitches", "sideswitches", "jacks", "brackets", "doublesteps"):
            tech_medians[key] = round(float(np.median([c["tech"][key] / max(c["steps"], 1) for c in group])), 4)
        meters[str(meter)] = {
            "count": len(group),
            "tech_median": tech_medians,
            "nps": percentile_row([c["avg_nps"] for c in group]),
            "peak": percentile_row([c["peak_nps"] for c in group]),
            "steps_per_second": percentile_row([c["steps"] / max(c["seconds"], 1) for c in group]),
            "stream_share": percentile_row(stream_share),
            "full_measures": percentile_row(full_measures),
            "jump": share("jumps"),
            "hand": share("hands"),
            "holds_per_minute": percentile_row([60 * c["holds"] / max(c["seconds"], 1) for c in group]),
            "rolls_per_minute": percentile_row([60 * c["rolls"] / max(c["seconds"], 1) for c in group]),
            "mines_per_minute": percentile_row([60 * c["mines"] / max(c["seconds"], 1) for c in group]),
            "quant": q_shares,
            "tech": tech_means,
            "gaps": [round(float(np.median([c["gap_percentiles"][i] for c in group])), 4) for i in range(4)],
        }

    # Pattern model per difficulty band.
    bands = {}
    by_band: dict[str, list[dict]] = defaultdict(list)
    for chart in charts:
        by_band[chart["band"]].append(chart)
    for band, group in by_band.items():
        grams: Counter = Counter()
        jump_types: Counter = Counter()
        jump_beats: Counter = Counter()
        hold_arrows: Counter = Counter()
        lengths: list[float] = []
        for chart in group:
            grams.update(chart["grams"])
            jump_types.update(chart["jump_types"])
            jump_beats.update(chart["jump_beats"])
            hold_arrows.update(chart["hold_arrows"])
            lengths.extend(chart["hold_lengths"])
        total_jump = sum(jump_types.values()) or 1
        total_hold = sum(hold_arrows.values()) or 1
        kept = {gram: count for gram, count in grams.items() if count >= 2}
        bands[band] = {
            "charts": len(group),
            "grams": kept,
            "jump_types": {k: round(v / total_jump, 4) for k, v in jump_types.most_common(12)},
            "hold_arrows": {k: round(v / total_hold, 4) for k, v in hold_arrows.items()},
            "hold_lengths": [round(float(np.percentile(lengths, p)), 2) for p in (10, 25, 50, 75, 90)] if lengths else [1, 1, 2, 4, 8],
            "jump_beats": dict(jump_beats),
        }

    gap_table: Counter = Counter()
    for chart in charts:
        gap_table.update(chart["gap_foot"])
    same_foot_by_gap = {}
    for bucket in range(21):
        same = gap_table.get(f"{bucket}:1", 0)
        other = gap_table.get(f"{bucket}:0", 0)
        if same + other:
            same_foot_by_gap[str(bucket)] = {"gap_seconds": bucket * 0.05, "same_foot_share": round(same / (same + other), 4), "n": same + other}

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"meters": meters, "bands": bands, "same_foot_by_gap": same_foot_by_gap}), encoding="utf-8")
    print(f"written {OUT} ({OUT.stat().st_size // 1024} KB)")

    print("\nshortest gaps by level (median of per-chart percentiles 1/5/20/50, in seconds):")
    for meter in sorted(meters, key=int):
        print(f"  {meter:>2s}: {meters[meter]['gaps']}  full-stream measures {meters[meter]['full_measures']}  nps {meters[meter]['nps']}  peak {meters[meter]['peak']}")
    print("\nsame-foot share by gap between steps (engine parity):")
    for bucket, entry in same_foot_by_gap.items():
        print(f"  {entry['gap_seconds']:.2f}s  {100 * entry['same_foot_share']:5.1f}%  n={entry['n']}")
    for band in sorted(bands, key=lambda b: int(b.split('-')[0])):
        entry = bands[band]
        fourgrams = sorted(((g, c) for g, c in entry["grams"].items() if len(g) == 4), key=lambda x: -x[1])[:14]
        total = sum(c for g, c in entry["grams"].items() if len(g) == 4) or 1
        print(f"\nband {band}: {entry['charts']} charts; jumps {entry['jump_types']}")
        print(f"  holds {entry['hold_arrows']} lengths(10/25/50/75/90) {entry['hold_lengths']}")
        print("  top 4-grams:", " ".join(f"{g}:{100 * c / total:.1f}" for g, c in fourgrams))


if __name__ == "__main__":
    main()
