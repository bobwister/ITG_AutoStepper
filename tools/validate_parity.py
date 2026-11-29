"""Compare our port of the engine's analysis with the game's own song cache.

The game stores ``#TECHCOUNTS``, ``#RADARVALUES``, ``#PEAKNPS``... for every chart
in its ``Cache/Songs`` folder: ``C:\\Jeux\\ITGmania_1.2.0``, a portable install (``Portable.ini``),
keeps it next to the game rather than in ``%APPDATA%``. These are the ground truth, compared with
``parity.analyze_as_the_game``, the reading of the ENGINE profile.

    python tools/validate_parity.py [--pack "ITL Online 2026"] [--limit 200] [--songs D:\\ITGmania\\Songs]
                                    [--cache D:\\ITGmania\\Cache\\Songs]

``--pack ""`` takes every pack of the cache.
"""
from __future__ import annotations

import argparse
import math
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from autostepper import metrics, parity, simfile  # noqa: E402

TECH_KEYS = ("crossovers", "half_crossovers", "full_crossovers", "footswitches", "up_footswitches",
             "down_footswitches", "sideswitches", "jacks", "brackets", "doublesteps")
SONGS_ROOT = Path(r"C:\Jeux\ITGmania\Songs")
CACHE_DIR = Path(r"C:\Jeux\ITGmania_1.2.0\Cache\Songs")


def cached_chart_blocks(text: str):
    """Yield the cache tags for each chart of a cache file."""
    current: dict[str, str] | None = None
    for tag, value in simfile.iter_tags(text):
        if tag == "NOTEDATA":
            if current:
                yield current
            current = {}
        elif current is not None and tag not in current:
            current[tag] = value.strip()
    if current:
        yield current


def _song_file(block: dict[str, str], songs_root: Path = SONGS_ROOT) -> Path | None:
    """Map the cache's ``/Songs/...`` path to the file on disk."""
    logical = block.get("STEPFILENAME", "").replace("\\", "")
    if not logical.startswith("/Songs/"):
        return None
    path = songs_root / logical[len("/Songs/"):]
    return path if path.exists() else None


def compare_file(cache_file: Path, songs_root: Path = SONGS_ROOT) -> list[tuple]:
    results = []
    try:
        text = cache_file.read_text(encoding="utf-8", errors="replace")
        blocks = list(cached_chart_blocks(text))
        source = next((_song_file(b, songs_root) for b in blocks if _song_file(b, songs_root)), None)
        if source is None:
            return []
        song = simfile.load(source)
    except Exception as error:  # a corrupt cache entry must not stop the audit
        return [("error", cache_file.name, str(error))]

    charts = {(c.steps_type, c.difficulty, c.description): c for c in song.charts}
    for block in blocks:
        key = (block.get("STEPSTYPE", "").lower(), simfile.normalize_difficulty(block.get("DIFFICULTY", "")),
               block.get("DESCRIPTION", ""))
        chart = charts.get(key)
        if chart is None or chart.steps_type != "dance-single" or "TECHCOUNTS" not in block:
            continue
        values = block["TECHCOUNTS"].split(",")
        if len(values) < 10:
            continue
        expected = dict(zip(TECH_KEYS, (float(v) for v in values[:10])))
        timing = song.chart_timing(chart)
        counts, _, _ = parity.analyze_as_the_game(chart, timing)
        stats = metrics.chart_stats(chart, timing)
        peak = float(block.get("PEAKNPS", "0").split("|")[0] or 0)
        results.append(("ok", cache_file.name, chart.meter, counts, expected, stats.peak_nps, peak))
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pack", default="ITL Online 2026")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--show", type=int, default=8)
    parser.add_argument("--songs", type=Path, default=SONGS_ROOT, help="the game's Songs folder")
    parser.add_argument("--cache", type=Path, default=CACHE_DIR, help="the game's Cache/Songs folder")
    args = parser.parse_args()

    files = sorted(p for p in args.cache.iterdir() if p.name.startswith(f"Songs_{args.pack}"))
    if args.limit:
        files = files[:args.limit]

    with ProcessPoolExecutor() as pool:
        batches = list(pool.map(partial(compare_file, songs_root=args.songs), files, chunksize=4))

    total = exact = 0
    per_key_exact = Counter()
    per_key_abs = Counter()
    per_key_sum = Counter()
    peak_error = 0.0
    failures = []
    errors = 0
    for batch in batches:
        for item in batch:
            if item[0] == "error":
                errors += 1
                continue
            _, name, meter, counts, expected, peak_mine, peak_engine = item
            total += 1
            mismatch = {k: (counts[k], expected[k]) for k in TECH_KEYS if counts[k] != expected[k]}
            if not mismatch:
                exact += 1
            else:
                failures.append((name, meter, mismatch))
            for key in TECH_KEYS:
                per_key_exact[key] += counts[key] == expected[key]
                per_key_abs[key] += abs(counts[key] - expected[key])
                per_key_sum[key] += expected[key]
            if math.isfinite(peak_engine):
                peak_error += abs(peak_mine - peak_engine)

    print(f"{total} dance-single charts, {errors} unreadable cache files")
    print(f"exact match on all tech counts: {exact}/{total} ({100 * exact / max(total, 1):.1f}%)")
    print(f"mean peak NPS error: {peak_error / max(total, 1):.4f}")
    print(f"{'key':20s} {'exact %':>8s} {'mean abs err':>13s} {'engine mean':>12s}")
    for key in TECH_KEYS:
        print(f"{key:20s} {100 * per_key_exact[key] / max(total, 1):8.1f} "
              f"{per_key_abs[key] / max(total, 1):13.3f} {per_key_sum[key] / max(total, 1):12.2f}")
    for name, meter, mismatch in failures[:args.show]:
        print(" ", name[:70], meter, mismatch)


if __name__ == "__main__":
    main()
