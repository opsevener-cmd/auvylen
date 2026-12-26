"""Ranking-first nested development evaluation on primary human portrait labels."""

import hashlib
import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

from aevyra_inference.native import Array, metrics
from aevyra_inference.native_grouped_experiment import FOLDS, MAX_PHOTOS, MIN_SUBJECTS, REPEATS
from aevyra_inference.native_photo_experiment import SEED, photo_split
from aevyra_inference.native_selection import grouped_folds

PROTOCOL = "v11-ranking-nested-calibration-v2"
FIXED_ENCODER = "clip-b32-q8-ridge-all197-v1"
FIXED_GAINS = {"fixed_blend": 1.0, "fixed_blend_125": 1.25, "fixed_blend_150": 1.5}
CALIBRATORS = ("v1_offset", "v1_affine", "v1_spread")
PENALTIES = (0.01, 0.1, 1.0, 10.0)
KERNELS = (0.0, 0.25, 1.0)  # Linear, then RBF at two fixed bandwidths.


@dataclass(frozen=True, order=True)
class Recipe:
    encoder: str
    gamma: float
    alpha: float

    def key(self) -> str:
        kernel = f"rbf-{self.gamma:g}" if self.gamma else "linear"
        return f"{self.encoder}/{kernel}/{self.alpha:g}"


def kernel(x: Array, train: Array, gamma: float) -> Array:
    # Normalize by feature count so both encoders use the same search grid.
    gram = np.asarray(x @ train.T / train.shape[1], dtype=np.float64)
    if not gamma:
        return gram
    distance = np.mean(x**2, axis=1)[:, None] + np.mean(train**2, axis=1) - 2 * gram
    return np.asarray(np.exp(-gamma * np.maximum(distance, 0)), dtype=np.float64)


def forecast(
    train: Array, target: Array, held: Array, gamma: float, penalties: tuple[float, ...]
) -> Array:
    """One decomposition for all penalties, with only training data used for scaling."""
    center, scale = train.mean(0), np.maximum(train.std(0), 0.05)
    x = (train - center) / scale
    gram = kernel(x, x, gamma)
    column_means = gram.mean(0)
    centered = gram - column_means - column_means[:, None] + gram.mean()
    eigenvalues, vectors = np.linalg.eigh(centered)
    cross = kernel((held - center) / scale, x, gamma)
    cross = cross - cross.mean(1, keepdims=True) - column_means + gram.mean()
    mean = target.mean()
    coefficients = (vectors.T @ (target - mean))[:, None] / (
        np.maximum(eigenvalues, 0)[:, None] + np.asarray(penalties)
    )
    return np.asarray(cross @ vectors @ coefficients + mean, dtype=np.float64)


def calibrate_v1(train_raw: Array, target: Array, held_raw: Array) -> dict[str, Array]:
    """Fit monotone calibrators only on the outer training subjects; return raw scores."""
    if (
        train_raw.ndim != 1
        or target.shape != train_raw.shape
        or held_raw.ndim != 1
        or len(train_raw) < 2
        or not all(np.isfinite(values).all() for values in (train_raw, target, held_raw))
    ):
        raise ValueError("Invalid calibration input")
    center = train_raw.mean()
    average = target.mean()
    centered = train_raw - center
    variance = float(np.mean(centered**2))
    # An offset preserves the original score scale. A nonnegative affine least
    # squares fit cannot reverse the existing order. Spread matching explicitly
    # targets training-set variance rather than minimizing squared error.
    slope = 0.0
    spread = 0.0
    if variance > 1e-12:
        slope = max(0.0, float(np.mean(centered * (target - average))) / variance)
        spread = float(target.std() / np.sqrt(variance))
    return {
        "v1_offset": np.asarray(average + (held_raw - center), dtype=np.float64),
        "v1_affine": np.asarray(average + slope * (held_raw - center), dtype=np.float64),
        "v1_spread": np.asarray(average + spread * (held_raw - center), dtype=np.float64),
    }


def quality(predicted: Array, target: Array) -> dict[str, Any]:
    result = metrics(predicted, target)
    result["pearson"] = (
        float(np.corrcoef(predicted, target)[0, 1])
        if len(target) > 1 and np.ptp(target) and np.ptp(predicted)
        else None
    )
    result["bias"] = float(np.mean(predicted - target))
    result["prediction_mean"] = float(predicted.mean())
    result["prediction_std"] = float(predicted.std())
    return result


def baseline_quality(predicted: Array, target: Array) -> dict[str, float]:
    # Fold-specific constants predict no within-fold ranking; do not report a
    # misleading pooled correlation caused by differences between fold means.
    error = predicted - target
    return {"mae": float(np.abs(error).mean()), "rmse": float(np.sqrt(np.mean(error**2)))}


def tune(features: dict[str, Array], target: Array, subjects: list[str], seed: int) -> Recipe:
    scores: dict[Recipe, list[tuple[float | None, float]]] = {}
    for train, held in grouped_folds(subjects, FOLDS, seed=seed):
        for encoder, x in sorted(features.items()):
            for gamma in KERNELS:
                predicted = forecast(x[train], target[train], x[held], gamma, PENALTIES)
                for alpha, values in zip(PENALTIES, predicted.T, strict=True):
                    rank = metrics(values, target[held])["spearman"]
                    error = float(np.abs(np.clip(values, 1, 7) - target[held]).mean())
                    scores.setdefault(Recipe(encoder, gamma, alpha), []).append((rank, error))
    # Use within-fold associations. Refuse selection if any fold is uninformative.
    eligible = {
        recipe: results
        for recipe, results in scores.items()
        if all(rank is not None for rank, _ in results)
    }
    if not eligible:
        raise ValueError("Insufficient varied human ratings for ranking-based selection")
    return min(
        eligible,
        key=lambda recipe: (
            -round(float(np.mean([rank for rank, _ in eligible[recipe]])), 12),
            round(float(np.mean([error for _, error in eligible[recipe]])), 12),
            bool(recipe.gamma),
            -recipe.alpha,
            recipe,
        ),
    )


def score_tails(
    target: Array, groups: list[str], predictions: dict[str, list[Array]]
) -> dict[str, Any] | None:
    """Describe held scores by human quartile after fitting, keeping ties together."""
    lower, upper = np.quantile(target, [0.25, 0.75])
    if lower >= upper:
        return None
    report: dict[str, Any] = {}
    for name, mask in (
        ("low", target <= lower),
        ("high", target >= upper),
        ("middle", (target > lower) & (target < upper)),
    ):
        subjects = len({groups[i] for i in np.flatnonzero(mask)})
        if subjects < 5:
            if name == "middle":
                continue
            return None
        actual = target[mask]
        models = {}
        for model, repeats in predictions.items():
            # Equal weight per repeat. Compute absolute errors before averaging.
            scores = np.clip(np.stack(repeats)[:, mask], 1, 7)
            errors = scores - actual
            models[model] = {
                "prediction_mean": float(scores.mean()),
                "bias": float(errors.mean()),
                "mae": float(np.abs(errors).mean()),
            }
        report[name] = {
            "photos": len(actual),
            "subjects": subjects,
            "human_mean": float(actual.mean()),
            "models": models,
        }
    return report


def evaluate(
    features: dict[str, Array],
    labels_1_to_5: Array,
    v1_raw: Array,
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
        or v1_raw.shape != (n,)
        or not np.isfinite(v1_raw).all()
        or not np.isfinite(labels_1_to_5).all()
        or np.any((labels_1_to_5 < 1) | (labels_1_to_5 > 5))
        or any(
            x.ndim != 2 or len(x) != n or not x.shape[1] or not np.isfinite(x).all()
            for x in features.values()
        )
    ):
        raise ValueError("V1.1 requires aligned, reviewed 1–5 human labels and finite features")
    photo_split(digests)  # Validate digests and uniqueness; actual folds are subject-grouped.
    order = sorted(range(n), key=digests.__getitem__)
    x = {name: values[order] for name, values in features.items()}
    target = 1 + 1.5 * (labels_1_to_5[order] - 1)
    groups = [subjects[i] for i in order]
    v1 = v1_raw[order]
    splits: list[list[str]] = []
    results = []
    held_scores: dict[str, list[Array]] = {"v1": [v1], "v11": [], "v11_blend": []}
    choices: Counter[str] = Counter()
    folds = grouped_folds(groups, FOLDS, seed=SEED, repeats=REPEATS)
    for repeat in range(REPEATS):
        outputs = np.full(n, np.nan)
        mean_baseline = np.full(n, np.nan)
        median_baseline = np.full(n, np.nan)
        calibrated = {name: np.full(n, np.nan) for name in CALIBRATORS}
        fixed = np.full(n, np.nan) if FIXED_ENCODER in x else None
        for fold, (train, held) in enumerate(folds[repeat * FOLDS : (repeat + 1) * FOLDS]):
            check_live()
            splits.append([digests[order[i]] for i in held])
            train_x = {name: values[train] for name, values in x.items()}
            recipe = tune(
                train_x,
                target[train],
                [groups[i] for i in train],
                SEED + 1000 + repeat * FOLDS + fold,
            )
            choices[recipe.key()] += 1
            mean_baseline[held] = target[train].mean()
            median_baseline[held] = np.median(target[train])
            for name, predictions in calibrate_v1(v1[train], target[train], v1[held]).items():
                calibrated[name][held] = predictions
            if fixed is not None:
                # Freeze the preview recipe independently of inner-fold selection.
                fixed[held] = forecast(
                    train_x[FIXED_ENCODER], target[train], x[FIXED_ENCODER][held], 1.0, (0.1,)
                )[:, 0]
            outputs[held] = forecast(
                train_x[recipe.encoder],
                target[train],
                x[recipe.encoder][held],
                recipe.gamma,
                (recipe.alpha,),
            )[:, 0]
        if fixed is not None:
            raw = 0.5 * calibrated["v1_affine"] + 0.5 * fixed
            # Each row's baseline comes from its own training partition.
            for name, gain in FIXED_GAINS.items():
                calibrated[name] = mean_baseline + gain * (raw - mean_baseline)
        if not all(np.isfinite(values).all() for values in (outputs, *calibrated.values())):
            raise ValueError("Incomplete held-fold predictions")
        # Fixed equal-weight blend, specified before seeing held labels. No
        # blend-weight selection or refitting on the outer validation subjects.
        blend = 0.5 * calibrated["v1_affine"] + 0.5 * outputs
        held_scores["v11"].append(outputs)
        held_scores["v11_blend"].append(blend)
        for name, values in calibrated.items():
            held_scores.setdefault(name, []).append(values)
        results.append(
            {
                "v1": quality(np.clip(v1, 1, 7), target),
                "v11": quality(np.clip(outputs, 1, 7), target),
                **{
                    name: quality(np.clip(values, 1, 7), target)
                    for name, values in calibrated.items()
                },
                "v11_blend": quality(np.clip(blend, 1, 7), target),
                "v11_raw_spearman": metrics(outputs, target)["spearman"],
                "mean_baseline": baseline_quality(mean_baseline, target),
                "median_baseline": baseline_quality(median_baseline, target),
            }
        )
    check_live()
    recipe = tune(x, target, groups, SEED + 2000)
    check_live()
    summary = {}
    for name in held_scores:
        rows = [repeat[name] for repeat in results]
        summary[name] = {
            metric: float(np.mean([row[metric] for row in rows]))
            if all(row[metric] is not None for row in rows)
            else None
            for metric in (
                "pearson",
                "spearman",
                "mae",
                "rmse",
                "bias",
                "prediction_mean",
                "prediction_std",
            )
        }
    for name in ("mean_baseline", "median_baseline"):
        summary[name] = {
            metric: float(np.mean([repeat[name][metric] for repeat in results]))
            for metric in ("mae", "rmse")
        }
    return {
        "protocol": PROTOCOL,
        "seed": SEED,
        "human_scale": [1, 5],
        "product_scale": [1, 7],
        "photos": n,
        "subjects": len(set(groups)),
        "inner_folds": FOLDS,
        "outer_folds": FOLDS,
        "outer_repeats": REPEATS,
        "split_sha256": hashlib.sha256(json.dumps(splits).encode()).hexdigest(),
        "v1_raw_spearman": metrics(v1, target)["spearman"],
        "blend_weight_calibrated_v1": 0.5,
        "fixed_blend_gains": dict(FIXED_GAINS) if FIXED_ENCODER in x else {},
        "outer_repeat_metrics": results,
        "outer_cv": summary,
        "human_quartile_tails": score_tails(target, groups, held_scores),
        "outer_recipe_counts": dict(choices),
        "suggested_full_development_recipe": recipe.key(),
        "independent_holdout_evaluated": False,
        "v1_training_overlap_verified_absent": False,
        "release_eligible": False,
        "checkpoint_written": False,
    }
