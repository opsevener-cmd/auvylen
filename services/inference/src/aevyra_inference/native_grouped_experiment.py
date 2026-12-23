"""Nested subject-grouped development evaluation of the native ridge head.

Only aggregate results leave this routine. All outer held subjects stay out of
their own scaling, fit and penalty selection; these are not independent release data.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Callable
from typing import Any

import numpy as np

from aevyra_inference.native import Array, fit_head, metrics
from aevyra_inference.native_photo_experiment import ALPHA, SEED, photo_split
from aevyra_inference.native_selection import ALPHA_GRID, cv_curve, grouped_folds, select_alpha

PROTOCOL = "subject-grouped-nested-cv-v1"
FOLDS = 5
REPEATS = 3
MIN_SUBJECTS = 30
MAX_PHOTOS = 300
CANDIDATES = ("nested_ridge", "fixed_ridge", "train_mean", "train_median")


def evaluate_grouped(
    x: Array,
    y: Array,
    digests: list[str],
    subjects: list[str],
    *,
    rating_max: int,
    check_live: Callable[[], None],
) -> dict[str, Any]:
    """Fixed 3x5 outer and 5-fold inner CV; suggest (not deploy) a full-dev penalty."""
    if (
        not 60 <= len(digests) <= MAX_PHOTOS
        or x.ndim != 2
        or x.shape[1] == 0
        or len(x) != len(digests)
        or y.shape != (len(x),)
        or len(subjects) != len(x)
        or any(not subject.strip() for subject in subjects)
        or len(set(subjects)) < MIN_SUBJECTS
        or rating_max not in (5, 7)
        or not np.isfinite(x).all()
        or not np.isfinite(y).all()
        or np.any((y < 1) | (y > rating_max))
    ):
        raise ValueError("Grouped experiment needs 60–300 photos and at least 30 valid subjects")
    # Reuse the digest validation from the original experiment; no photo-level
    # split is used in the protocol below.
    photo_split(digests)
    order = sorted(range(len(digests)), key=digests.__getitem__)
    x, y = x[order], y[order]
    digests = [digests[i] for i in order]
    subjects = [subjects[i] for i in order]
    groups = np.asarray(subjects)
    # No identifiers or per-image predictions in the resulting report.
    folds = grouped_folds(subjects, FOLDS, seed=SEED, repeats=REPEATS)
    split_memberships = []
    per_repeat: dict[str, list[dict[str, Any]]] = {name: [] for name in CANDIDATES}
    chosen: Counter[float] = Counter()
    held_subject_counts: list[int] = []
    held_image_counts: list[int] = []

    for repeat in range(REPEATS):
        predictions = {name: np.full(len(y), np.nan, dtype=np.float64) for name in CANDIDATES}
        coverage = np.zeros(len(y), dtype=int)
        for fold, (train, held) in enumerate(folds[repeat * FOLDS : (repeat + 1) * FOLDS]):
            # Stop if the private review expires, records change, or a withdrawal
            # is visible. A fresh read-only DB check happens before each outer fit.
            check_live()
            train_subjects = {subjects[i] for i in train}
            held_subjects = {subjects[i] for i in held}
            if (
                not len(train)
                or not len(held)
                or train_subjects & held_subjects
                or len(train_subjects) < FOLDS
                or np.any(coverage[held])
            ):
                raise ValueError("Invalid outer subject grouping")
            coverage[held] += 1
            held_subject_counts.append(len(held_subjects))
            held_image_counts.append(len(held))
            split_memberships.append([digests[i] for i in held])
            tx, ty = x[train], y[train]
            # The selected alpha uses no outer held labels. Inner split seeds
            # are predetermined, not changed in response to any metric.
            curve = cv_curve(
                tx,
                ty,
                [subjects[i] for i in train],
                rating_max=rating_max,
                k=FOLDS,
                repeats=1,
                seed=SEED + 1000 + repeat * FOLDS + fold,
            )
            alpha = select_alpha(curve)
            chosen[alpha] += 1
            predictions["nested_ridge"][held] = fit_head(tx, ty, alpha, rating_max).predict(x[held])
            predictions["fixed_ridge"][held] = fit_head(tx, ty, ALPHA, rating_max).predict(x[held])
            predictions["train_mean"][held] = ty.mean()
            predictions["train_median"][held] = np.median(ty)
        if not np.all(coverage == 1):
            raise ValueError("Outer folds must cover every image exactly once per repeat")
        for name, values in predictions.items():
            if not np.isfinite(values).all():
                raise ValueError("Invalid held-out predictions")
            error = np.abs(values - y)
            score = metrics(values, y)
            score["subject_macro_mae"] = float(
                np.mean([error[groups == subject].mean() for subject in sorted(set(subjects))])
            )
            # Fold-varying training means are a valid error baseline but their
            # pooled rank is not a meaningful ranking model.
            if name in ("train_mean", "train_median"):
                score["spearman"] = None
            per_repeat[name].append(score)

    summary = {}
    for name, runs in per_repeat.items():
        scores = [run["spearman"] for run in runs]
        summary[name] = {
            "n_photos_per_repeat": len(y),
            "mae": float(np.mean([run["mae"] for run in runs])),
            "rmse": float(np.mean([run["rmse"] for run in runs])),
            "subject_macro_mae": float(np.mean([run["subject_macro_mae"] for run in runs])),
            "spearman": None if any(s is None for s in scores) else float(np.mean(scores)),
            "undefined_spearman_repeats": sum(s is None for s in scores),
            "mae_sd_across_repeats": float(np.std([run["mae"] for run in runs])),
        }

    # Recommend a single penalty for a future, separately approved development
    # refit. Its inner CV score is not a separate performance estimate.
    check_live()
    development_curve = cv_curve(
        x, y, subjects, rating_max=rating_max, k=FOLDS, repeats=REPEATS, seed=SEED + 2000
    )
    full_dev_alpha = select_alpha(development_curve)
    check_live()
    return {
        "experiment": PROTOCOL,
        "seed": SEED,
        "rating_scale": [1, rating_max],
        "development_photos": len(y),
        "recorded_development_subjects": len(set(subjects)),
        "outer_folds_per_repeat": FOLDS,
        "outer_repeats": REPEATS,
        "inner_folds": FOLDS,
        "selection_grid": list(ALPHA_GRID),
        "fixed_alpha": ALPHA,
        "nested_selected_alpha_counts": {str(a): chosen[a] for a in sorted(chosen)},
        "suggested_full_development_alpha": full_dev_alpha,
        "suggested_alpha_selection_cv_mae": development_curve[full_dev_alpha],
        "held_photos_min": min(held_image_counts),
        "held_photos_max": max(held_image_counts),
        "held_subjects_min": min(held_subject_counts),
        "held_subjects_max": max(held_subject_counts),
        "overlapping_recorded_subjects_per_fold": 0,
        "split_sha256": hashlib.sha256(
            json.dumps(split_memberships, separators=(",", ":")).encode()
        ).hexdigest(),
        "outer_cv": summary,
        "outer_repeat_metrics": per_repeat,
        "independent_test_performed": False,
        "release_eligible": False,
        "consumer_enabled": False,
        "checkpoint_written": False,
    }
