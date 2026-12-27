"""Private human-only evaluation. No V1 predictions, scoring heads or artifacts."""

import hashlib
import json
from collections.abc import Callable
from typing import Any

import numpy as np

from aevyra_inference.native import Array
from aevyra_inference.native_grouped_experiment import FOLDS, MAX_PHOTOS, MIN_SUBJECTS, REPEATS
from aevyra_inference.native_photo_experiment import SEED, photo_split
from aevyra_inference.native_selection import grouped_folds
from aevyra_inference.v11_experiment import baseline_quality, forecast, quality, score_tails, tune

CLIP = "clip-b32-q8-vision"
GAINS = {"": 1.0, "_125": 1.25, "_150": 1.5}


def evaluate(
    features: dict[str, Array],
    labels_1_to_5: Array,
    subjects: list[str],
    digests: list[str],
    *,
    check_live: Callable[[], None],
) -> dict[str, Any]:
    n = len(digests)
    if (
        not features
        or not 60 <= n <= MAX_PHOTOS
        or len(subjects) != n
        or len(set(subjects)) < MIN_SUBJECTS
        or any(not subject.strip() for subject in subjects)
        or labels_1_to_5.shape != (n,)
        or not np.isfinite(labels_1_to_5).all()
        or np.any((labels_1_to_5 < 1) | (labels_1_to_5 > 5))
        or any(
            x.ndim != 2 or len(x) != n or not x.shape[1] or not np.isfinite(x).all()
            for x in features.values()
        )
    ):
        raise ValueError("V1.2 requires aligned, reviewed 1–5 human labels and finite features")
    photo_split(digests)  # Validate digests and uniqueness; actual folds are subject-grouped.
    order = sorted(range(n), key=digests.__getitem__)
    x = {name: values[order] for name, values in features.items()}
    target = 1 + 1.5 * (labels_1_to_5[order] - 1)
    groups = [subjects[i] for i in order]
    if CLIP not in x or set(x) - {CLIP, "dinov2-vits14-onnx-v1"}:
        raise ValueError("Expected CLIP and at most one reviewed alternate")
    splits = []
    predictions: dict[str, list[Array]] = {}
    baselines = []
    folds = grouped_folds(groups, FOLDS, seed=SEED, repeats=REPEATS)
    for repeat in range(REPEATS):
        means = np.full(n, np.nan)
        heads = {key: np.full(n, np.nan) for key in x}
        fixed = np.full(n, np.nan)
        for fold, (train, held) in enumerate(folds[repeat * FOLDS : (repeat + 1) * FOLDS]):
            check_live()
            splits.append([digests[order[i]] for i in held])
            y = target[train]
            means[held] = y.mean()
            seed = SEED + 1000 + repeat * FOLDS + fold
            for key, matrix in x.items():
                recipe = tune({key: matrix[train]}, y, [groups[i] for i in train], seed)
                heads[key][held] = forecast(
                    matrix[train], y, matrix[held], recipe.gamma, (recipe.alpha,)
                )[:, 0]
            fixed[held] = forecast(x[CLIP][train], y, x[CLIP][held], 1.0, (0.1,))[:, 0]
        if not all(np.isfinite(v).all() for v in (means, fixed, *heads.values())):
            raise ValueError("Incomplete V1.2 predictions")
        baselines.append(baseline_quality(means, target))
        if len(heads) == 2:
            heads["equal_blend"] = np.mean(np.stack(list(heads.values())), axis=0)
        heads["clip_fixed_rbf"] = fixed
        for name, scores in heads.items():
            for suffix, gain in GAINS.items():
                raw = scores if gain == 1 else means + gain * (scores - means)
                predictions.setdefault(name + suffix, []).append(np.clip(raw, 1, 7))
    check_live()
    summary = {}
    for name, runs in predictions.items():
        rows = [quality(scores, target) for scores in runs]
        summary[name] = {
            key: float(np.mean([row[key] for row in rows]))
            if all(row[key] is not None for row in rows)
            else None
            for key in ("mae", "rmse", "bias", "pearson", "spearman", "prediction_std")
        }
    recipes = {}
    for key, matrix in x.items():
        check_live()
        recipes[key] = tune({key: matrix}, target, groups, SEED + 2000).key()
    check_live()
    return {
        "protocol": "v12-human-only-development-v1",
        "human_scale": [1, 5],
        "product_scale": [1, 7],
        "photos": n,
        "subjects": len(set(groups)),
        "seed": SEED,
        "outer_folds": FOLDS,
        "outer_repeats": REPEATS,
        "inner_folds": FOLDS,
        "split_sha256": hashlib.sha256(json.dumps(splits).encode()).hexdigest(),
        "outer_cv": summary,
        "mean_baseline_mae": float(np.mean([row["mae"] for row in baselines])),
        "human_quartile_tails": score_tails(target, groups, predictions),
        "development_recipes": recipes,
        "legacy_head_used": False,
        "independent_holdout_evaluated": False,
        "checkpoint_written": False,
        "release_eligible": False,
    }
