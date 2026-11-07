"""Train the models that capture how stepartists read music.

Input: the feature cache from ``tools/build_dataset.py``. Songs in a held-out set
never touch training, so the scores below measure songs the models have not seen.

    python tools/train_models.py [--skip-rating]
    python tools/train_models.py --holdout
"""
from __future__ import annotations

import pickle
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.metrics import average_precision_score, f1_score, mean_absolute_error, roc_auc_score
from sklearn.model_selection import GroupKFold, cross_val_predict

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from autostepper import features, rating, simfile  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "cache"
MODELS = ROOT / "autostepper" / "models"
SONGS_ROOT = Path(r"C:\Jeux\ITGmania\Songs")
PACKS = ("ITL Online 2026", "ITL Online 2026 Unlocks", "Maxx Simz #2", "Maxx Simz #3")
MAX_TRAINING_SLOTS = 3_000_000


def load_slots() -> dict[str, np.ndarray]:
    xs, step, jump, hold, roll, mine, hold_beats, groups, meters = [], [], [], [], [], [], [], [], []
    files = sorted(CACHE.glob("*.npz"))
    for song_id, file in enumerate(files):
        data = np.load(file, allow_pickle=False)
        if "mx_0" not in data and not any(key.startswith("mx_") for key in data.files):
            continue
        for k in range(int(data["n_charts"])):
            if f"x_{k}" not in data:
                continue
            x = data[f"x_{k}"]
            # Keep only the range the stepartist actually charted.
            steps = data[f"step_{k}"]
            if steps.sum() < 16:
                continue
            first, last = np.argmax(steps), steps.size - 1 - np.argmax(steps[::-1])
            keep = np.arange(first, last + 1)
            xs.append(x[keep])
            step.append(steps[keep])
            jump.append(data[f"jump_{k}"][keep])
            hold.append(data[f"hold_{k}"][keep])
            roll.append(data[f"roll_{k}"][keep])
            mine.append(data[f"mine_{k}"][keep])
            hold_beats.append(data[f"hold_beats_{k}"][keep])
            groups.append(np.full(keep.size, song_id, dtype=np.int32))
            meters.append(np.full(keep.size, int(data[f"meter_{k}"]), dtype=np.int16))
    return {
        "x": np.vstack(xs).astype(np.float32),
        "step": np.concatenate(step),
        "jump": np.concatenate(jump),
        "hold": np.concatenate(hold),
        "roll": np.concatenate(roll),
        "mine": np.concatenate(mine),
        "hold_beats": np.concatenate(hold_beats),
        "groups": np.concatenate(groups),
        "meter": np.concatenate(meters),
    }


def load_measures() -> dict[str, np.ndarray]:
    """Per-measure summaries and what the human wrote, over the range each chart covers."""
    xs, notes, triplets, fine, groups, charts = [], [], [], [], [], []
    chart_id = 0
    for song_id, file in enumerate(sorted(CACHE.glob("*.npz"))):
        data = np.load(file, allow_pickle=False)
        for k in range(int(data["n_charts"])):
            if f"mx_{k}" not in data:
                continue
            counts = data[f"mnotes_{k}"]
            if counts.sum() < 16:
                continue
            # Audible measures before the first step count too: leaving an intro empty is
            # a choice the model has to learn.
            charted = np.flatnonzero(counts)
            keep = np.arange(0, charted[-1] + 1)
            keep = keep[data[f"mx_{k}"][keep, features.MEASURE_INDEX["to_first_sound"]] > -1.0]
            xs.append(data[f"mx_{k}"][keep])
            notes.append(counts[keep])
            triplets.append(data[f"mtriplets_{k}"][keep])
            fine.append(data[f"mfine_{k}"][keep])
            groups.append(np.full(keep.size, song_id, dtype=np.int32))
            charts.append(np.full(keep.size, chart_id, dtype=np.int32))
            chart_id += 1
    return {"x": np.vstack(xs).astype(np.float32), "notes": np.concatenate(notes).astype(np.float32),
            "triplets": np.concatenate(triplets), "fine": np.concatenate(fine),
            "groups": np.concatenate(groups), "charts": np.concatenate(charts)}


def density_regressor() -> HistGradientBoostingRegressor:
    return HistGradientBoostingRegressor(loss="poisson", max_iter=350, learning_rate=0.05, max_leaf_nodes=31,
                                         min_samples_leaf=40, l2_regularization=1.0, random_state=7)


def train_density(measures: dict[str, np.ndarray], test_songs: np.ndarray) -> None:
    """How many steps a stepartist puts in a measure, from what each voice plays there."""
    x, y, groups, charts = measures["x"], measures["notes"], measures["groups"], measures["charts"]
    test = np.isin(groups, test_songs)
    model = density_regressor().fit(x[~test], y[~test])
    predicted = model.predict(x[test])
    meter = x[test][:, features.MEASURE_INDEX["meter"]]
    by_chart = []
    for chart in np.unique(charts[test]):
        mask = charts[test] == chart
        if y[test][mask].std() > 1e-6 and predicted[mask].std() > 1e-6:
            by_chart.append((meter[mask][0], float(np.corrcoef(y[test][mask], predicted[mask])[0, 1])))
    by_chart_array = np.array(by_chart)
    print(f"  density [held-out songs]: MAE {mean_absolute_error(y[test], predicted):.2f} notes per measure "
          f"(predicting the mean: {mean_absolute_error(y[test], np.full(test.sum(), y[~test].mean())):.2f}), "
          f"per-chart correlation {by_chart_array[:, 1].mean():.3f}")
    for low, high in ((1, 4), (5, 8), (9, 10), (11, 12), (13, 30)):
        band = (by_chart_array[:, 0] >= low) & (by_chart_array[:, 0] <= high)
        if band.any():
            print(f"    level {low:2d}-{high:2d}: correlation {by_chart_array[band, 1].mean():.3f} ({band.sum()} charts)")
    final = model if MODELS.name == "holdout_models" else density_regressor().fit(x, y)
    with (MODELS / "density.pkl").open("wb") as handle:
        pickle.dump(final, handle)
    print(f"  saved density model ({(MODELS / 'density.pkl').stat().st_size // 1024} KB)")


def held_out_songs(groups: np.ndarray, fraction: float = 0.15, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    songs = np.unique(groups)
    return rng.choice(songs, size=max(1, int(len(songs) * fraction)), replace=False)


def boosted_classifier(iterations: int = 300) -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        max_iter=iterations, learning_rate=0.07, max_leaf_nodes=63, min_samples_leaf=120,
        l2_regularization=1.0, random_state=7, categorical_features=[features.FEATURE_INDEX["beat_class"]],
    )


def report(name: str, y: np.ndarray, p: np.ndarray, meter: np.ndarray) -> None:
    print(f"  {name}: AUC {roc_auc_score(y, p):.4f}  average precision {average_precision_score(y, p):.4f}  "
          f"positives {100 * y.mean():.1f}%")


def f1_at_density(y: np.ndarray, p: np.ndarray) -> float:
    """F1 when we pick exactly as many slots as the human did (the generator's job)."""
    order = np.argsort(-p)
    predicted = np.zeros_like(y)
    predicted[order[:int(y.sum())]] = 1
    return f1_score(y, predicted)


def _sample(mask: np.ndarray, limit: int = MAX_TRAINING_SLOTS, seed: int = 3) -> np.ndarray:
    """Indices of a random subset of a boolean mask: more slots add little past this point."""
    where = np.flatnonzero(mask)
    if where.size <= limit:
        return where
    return np.sort(np.random.default_rng(seed).choice(where, size=limit, replace=False))


def train_placement(data: dict[str, np.ndarray]) -> None:
    x, y, groups, meter = data["x"], data["step"], data["groups"], data["meter"]
    test_songs = held_out_songs(groups)
    test = np.isin(groups, test_songs)
    print(f"slots: {x.shape[0]}, songs: {np.unique(groups).size}, held out: {test_songs.size} songs")

    train = _sample(~test)
    model = boosted_classifier().fit(x[train], y[train])
    p = model.predict_proba(x[test])[:, 1]
    report("placement [held-out songs]", y[test], p, meter[test])

    # Baselines on the same songs.
    only_position = HistGradientBoostingClassifier(max_iter=120, learning_rate=0.07, max_leaf_nodes=63,
                                                   min_samples_leaf=120, random_state=7).fit(
        x[train][:, [features.FEATURE_INDEX[n] for n in ("meter", "bpm", "beat_class", "row_in_measure")]], y[train])
    base = only_position.predict_proba(
        x[test][:, [features.FEATURE_INDEX[n] for n in ("meter", "bpm", "beat_class", "row_in_measure")]])[:, 1]
    report("baseline: position in bar + level", y[test], base, meter[test])
    flux = x[test][:, features.FEATURE_INDEX["flux"]]
    report("baseline: raw onset strength", y[test], flux, meter[test])

    print("  F1 per song when selecting as many notes as the human, by level band:")
    for low, high in ((1, 4), (5, 8), (9, 10), (11, 12), (13, 20)):
        mask = test & (meter >= low) & (meter <= high)
        if not mask.any():
            continue
        scores_model, scores_base, scores_flux = [], [], []
        p_all = model.predict_proba(x[mask])[:, 1]
        base_all = only_position.predict_proba(
            x[mask][:, [features.FEATURE_INDEX[n] for n in ("meter", "bpm", "beat_class", "row_in_measure")]])[:, 1]
        flux_all = x[mask][:, features.FEATURE_INDEX["flux"]]
        song_ids = groups[mask]
        y_mask = y[mask]
        for song in np.unique(song_ids):
            s = song_ids == song
            if y_mask[s].sum() < 8:
                continue
            scores_model.append(f1_at_density(y_mask[s], p_all[s]))
            scores_base.append(f1_at_density(y_mask[s], base_all[s]))
            scores_flux.append(f1_at_density(y_mask[s], flux_all[s]))
        if scores_model:
            print(f"    level {low:2d}-{high:2d} ({len(scores_model):3d} charts): model {np.mean(scores_model):.3f}  "
                  f"position-only {np.mean(scores_base):.3f}  raw onset {np.mean(scores_flux):.3f}")

    beat_class = x[test][:, features.FEATURE_INDEX["beat_class"]]
    for value, name in ((3, "12ths"), (4, "24ths"), (5, "32nds")):
        where = beat_class == value
        if y[test][where].sum() >= 5:
            report(f"{name} only", y[test][where], p[where], meter[test][where])

    everything = _sample(np.ones(y.size, dtype=bool))
    final = boosted_classifier().fit(x[everything], y[everything])
    with (MODELS / "placement.pkl").open("wb") as handle:
        pickle.dump(final, handle)
    print(f"  saved placement model ({(MODELS / 'placement.pkl').stat().st_size // 1024} KB)")


def train_events(data: dict[str, np.ndarray]) -> None:
    """Jumps and holds, given that a step is on this slot."""
    x, groups, meter = data["x"], data["groups"], data["meter"]
    on_step = data["step"] > 0
    x_step = x[on_step]
    test = np.isin(groups[on_step], held_out_songs(groups))
    final_models = MODELS.name != "holdout_models"
    bundle = {}
    for name, label in (("jump", data["jump"]), ("hold", data["hold"]), ("roll", data["roll"])):
        y = label[on_step]
        if y[~test].sum() < 50 or y[test].sum() < 5:
            print(f"  {name}: not enough examples, skipped")
            continue
        model = boosted_classifier(180).fit(x_step[~test], y[~test])
        p = model.predict_proba(x_step[test])[:, 1]
        report(f"{name} [held-out songs, given a step]", y[test], p, meter[on_step][test])
        bundle[name] = boosted_classifier(180).fit(x_step, y) if final_models else model

    # Hold length, on a log scale: musical lengths are ratios.
    holds = (data["hold"] > 0) & (data["hold_beats"] > 0)
    test_holds = np.isin(groups[holds], held_out_songs(groups))
    target = np.log2(data["hold_beats"][holds])
    regressor = HistGradientBoostingRegressor(max_iter=150, learning_rate=0.08, max_leaf_nodes=31,
                                              min_samples_leaf=30, random_state=7)
    regressor.fit(x[holds][~test_holds], target[~test_holds])
    predicted = regressor.predict(x[holds][test_holds])
    print(f"  hold length [held-out]: MAE {mean_absolute_error(target[test_holds], predicted):.3f} octaves "
          f"vs constant {mean_absolute_error(target[test_holds], np.full(test_holds.sum(), np.median(target[~test_holds]))):.3f}")
    bundle["hold_length"] = HistGradientBoostingRegressor(
        max_iter=150, learning_rate=0.08, max_leaf_nodes=31, min_samples_leaf=30, random_state=7).fit(x[holds], target)
    with (MODELS / "events.pkl").open("wb") as handle:
        pickle.dump(bundle, handle)
    print(f"  saved event models ({(MODELS / 'events.pkl').stat().st_size // 1024} KB)")


def _chart_rating_row(path: Path) -> list[tuple]:
    try:
        song = simfile.load(path)
    except Exception:  # broken simfiles are simply skipped
        return []
    rows = []
    for chart in song.charts:
        if chart.steps_type != "dance-single" or not chart.rows:
            continue
        timing = song.chart_timing(chart)
        if timing.has_gimmicks():
            continue
        values = rating.rating_features(chart, timing)
        rows.append((str(path.parent), chart.meter, [values[name] for name in rating.RATING_FEATURES]))
    return rows


def train_rating() -> None:
    files = []
    for pack in PACKS:
        for song_dir in sorted(p for p in (SONGS_ROOT / pack).iterdir() if p.is_dir()):
            found = sorted(song_dir.glob("*.ssc")) or sorted(song_dir.glob("*.sm"))
            if found:
                files.append(found[0])
    with ProcessPoolExecutor(max_workers=8) as pool:
        rows = [r for batch in pool.map(_chart_rating_row, files, chunksize=4) for r in batch]
    x = np.array([r[2] for r in rows], dtype=float)
    y = np.array([r[1] for r in rows], dtype=float)
    groups = np.array([hash(r[0]) for r in rows])
    make = lambda: HistGradientBoostingRegressor(max_iter=250, learning_rate=0.05, max_leaf_nodes=15,
                                                 min_samples_leaf=6, l2_regularization=1.0, random_state=7)
    predicted = cross_val_predict(make(), x, y, groups=groups, cv=GroupKFold(n_splits=5))
    mae = mean_absolute_error(y, predicted)
    within = np.mean(np.abs(y - predicted) <= 1.0)
    print(f"  rating cross-validated on {len(rows)} charts: MAE {mae:.3f} levels, within 1 level: {100 * within:.1f}%")
    for low, high in ((1, 4), (5, 8), (9, 10), (11, 12), (13, 14), (15, 20)):
        mask = (y >= low) & (y <= high)
        if mask.any():
            print(f"    level {low:2d}-{high:2d}: MAE {mean_absolute_error(y[mask], predicted[mask]):.3f}  (n={mask.sum()})")
    model = make().fit(x, y)
    with rating.MODEL_PATH.open("wb") as handle:
        pickle.dump(model, handle)
    print(f"  saved rating model ({rating.MODEL_PATH.stat().st_size // 1024} KB)")


def train_auto_level() -> None:
    """Which level the music calls for: predict the hardest human chart of each song."""
    from autostepper.generate import _auto_level_row

    rows, targets, names = [], [], []
    for file in sorted(CACHE.glob("*.npz")):
        data = np.load(file, allow_pickle=False)
        keys = [k for k in range(int(data["n_charts"])) if f"x_{k}" in data]
        if not keys:
            continue
        best = max(keys, key=lambda k: int(data[f"meter_{k}"]))
        rows.append(_auto_level_row(data[f"x_{best}"], float(data["duration"])))
        targets.append(int(data[f"meter_{best}"]))
        names.append(str(data["path"]))
    x = np.array(rows)
    y = np.array(targets, dtype=float)
    make = lambda: HistGradientBoostingRegressor(max_iter=120, learning_rate=0.05, max_leaf_nodes=7,
                                                 min_samples_leaf=10, l2_regularization=2.0, random_state=7)
    predicted = cross_val_predict(make(), x, y, cv=5)
    print(f"  automatic level, cross-validated on {len(y)} songs: MAE {mean_absolute_error(y, predicted):.2f} levels "
          f"(predicting the average: {mean_absolute_error(y, np.full(y.size, y.mean())):.2f})")
    with (MODELS / "auto_level.pkl").open("wb") as handle:
        pickle.dump(make().fit(x, y), handle)


def train_holdout(count: int = 40) -> None:
    """Models that never saw ``count`` songs, for an honest generator evaluation.

    The list of songs is kept between runs, so results stay comparable over time.
    """
    global MODELS
    data = load_slots()
    files = sorted(CACHE.glob("*.npz"))
    paths = [str(np.load(file, allow_pickle=False)["path"]) for file in files]
    out = ROOT / "data" / "holdout_models"
    out.mkdir(parents=True, exist_ok=True)
    listing = out / "songs.txt"
    if listing.exists():
        names = set(listing.read_text(encoding="utf-8").splitlines())
        test_songs = np.array([i for i, path in enumerate(paths) if path in names])
    else:
        rng = np.random.default_rng(11)
        test_songs = rng.choice(np.unique(data["groups"]), size=count, replace=False)
        listing.write_text("\n".join(paths[int(i)] for i in test_songs), encoding="utf-8")
    print(f"{test_songs.size} songs held out")
    keep = ~np.isin(data["groups"], test_songs)
    subset = {key: value[keep] for key, value in data.items()}
    MODELS = out
    train = _sample(np.ones(subset["step"].size, dtype=bool))
    model = boosted_classifier().fit(subset["x"][train], subset["step"][train])
    with (out / "placement.pkl").open("wb") as handle:
        pickle.dump(model, handle)
    test = np.isin(data["groups"], test_songs)
    report("placement [held-out songs]", data["step"][test], model.predict_proba(data["x"][test])[:, 1], data["meter"][test])
    train_density(load_measures(), test_songs)
    train_events(subset)
    print(f"hold-out models written to {out}")


def main() -> None:
    if "--holdout" in sys.argv:
        train_holdout()
        return
    MODELS.mkdir(parents=True, exist_ok=True)
    print("automatic level model")
    train_auto_level()
    if "--skip-rating" not in sys.argv:  # it only reads charts, not audio features
        print("rating model")
        train_rating()
    data = load_slots()
    print("density model")
    train_density(load_measures(), held_out_songs(data["groups"]))
    print("placement model")
    train_placement(data)
    print("jump and hold models")
    train_events(data)


if __name__ == "__main__":
    main()
