"""Extract per-chart statistics from reference song packs.

    python tools/analyze_corpus.py --packs "ITL Online 2026" "ITL Online 2026 Unlocks" --out data/corpus_itl.jsonl
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from autostepper import metrics, parity, simfile  # noqa: E402

SONGS_ROOT = Path(r"C:\Jeux\ITGmania\Songs")


def note_type(row: int) -> int:
    """Smallest standard subdivision a row belongs to, per measure."""
    for divisor in (4, 8, 12, 16, 24, 32, 48, 64, 96, 192):
        if row % (192 // divisor) == 0:
            return divisor
    return 192


def find_simfiles(pack: Path) -> list[Path]:
    found = []
    for song_dir in sorted(p for p in pack.iterdir() if p.is_dir()):
        ssc = sorted(song_dir.glob("*.ssc"))
        sm = sorted(song_dir.glob("*.sm"))
        if ssc:
            found.append(ssc[0])
        elif sm:
            found.append(sm[0])
    return found


def analyze_file(path: Path) -> list[dict]:
    try:
        song = simfile.load(path)
    except Exception as error:  # a broken simfile must not stop the survey
        return [{"error": str(error), "path": str(path)}]
    records = []
    for chart in song.charts:
        if chart.steps_type != "dance-single" or not chart.rows:
            continue
        timing = song.chart_timing(chart)
        stats = metrics.chart_stats(chart, timing)
        if stats.steps < 16:
            continue
        counts, rows, _ = parity.analyze(chart, timing, engine=True)
        quant = Counter()
        for row, line in chart.rows.items():
            if any(ch in "124" for ch in line):
                quant[note_type(row)] += 1
        bpm_low, bpm_high = timing.display_bpm()
        theme = metrics.theme_techniques(chart)
        records.append({
            "pack": path.parent.parent.name,
            "song": path.parent.name,
            "title": song.title,
            "difficulty": chart.difficulty,
            "meter": chart.meter,
            "description": chart.description,
            "credit": chart.credit,
            "offset": timing.offset,
            "bpm_low": bpm_low,
            "bpm_high": bpm_high,
            "bpm_changes": len(timing.bpms),
            "stops": len(timing.stops),
            "warps": len(timing.warps),
            "steps": stats.steps,
            "notes": stats.notes,
            "jumps": stats.jumps,
            "hands": stats.hands,
            "holds": stats.holds,
            "rolls": stats.rolls,
            "mines": stats.mines,
            "seconds": stats.seconds,
            "avg_nps": stats.avg_nps,
            "peak_nps": stats.peak_nps,
            "stream_measures": stats.stream_measures,
            "break_measures": stats.break_measures,
            "breakdown": stats.breakdown,
            "quant": dict(sorted(quant.items())),
            "tech": counts,
            "theme_tech": theme,
        })
    return records


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--packs", nargs="+", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    files: list[Path] = []
    for pack in args.packs:
        files.extend(find_simfiles(SONGS_ROOT / pack))
    print(f"{len(files)} simfiles")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    charts = errors = 0
    with ProcessPoolExecutor() as pool, out.open("w", encoding="utf-8") as handle:
        for records in pool.map(analyze_file, files, chunksize=4):
            for record in records:
                if "error" in record:
                    errors += 1
                    continue
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                charts += 1
    print(f"{charts} charts written to {out}, {errors} unreadable")


if __name__ == "__main__":
    main()
