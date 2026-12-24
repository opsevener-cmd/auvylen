"""Aggregate score-scale diagnostics for the fixed V1 checkpoint, not calibration."""

import numpy as np
from numpy.typing import ArrayLike, NDArray

Array = NDArray[np.float64]


def study_to_v1(values: ArrayLike) -> Array:
    """Endpoint-preserving comparison of 1–5 human labels with the 1–7 product scale."""
    scores = np.asarray(values, dtype=np.float64)
    if not np.isfinite(scores).all() or np.any((scores < 1) | (scores > 5)):
        raise ValueError("Expected finite original 1–5 human ratings")
    return np.asarray(1.0 + 1.5 * (scores - 1.0), dtype=np.float64)


def _ranks(values: Array) -> Array:
    """Average tied ranks; use full precision, not rounded display scores."""
    _, inverse, counts = np.unique(values, return_inverse=True, return_counts=True)
    middle = np.cumsum(counts) - (counts - 1) / 2.0
    return np.asarray(middle[inverse], dtype=np.float64)


def _spearman(a: Array, b: Array) -> float | None:
    if np.ptp(a) == 0 or np.ptp(b) == 0:
        return None
    ra, rb = _ranks(a), _ranks(b)
    ra -= ra.mean()
    rb -= rb.mean()
    return float(np.clip(ra @ rb / (np.linalg.norm(ra) * np.linalg.norm(rb)), -1, 1))


def _summary(values: Array) -> dict[str, float]:
    return {
        "min": float(values.min()),
        "max": float(values.max()),
        "mean": float(values.mean()),
        "std_population": float(values.std()),
    }


def _compare(predictions: Array, target: Array) -> dict[str, float | None]:
    error = predictions - target
    return {
        **_summary(predictions),
        "bias_predicted_minus_human": float(error.mean()),
        "mae": float(np.abs(error).mean()),
        "rmse": float(np.sqrt(np.mean(error**2))),
        "spearman": _spearman(predictions, target),
    }


def audit_scores(raw_v1: ArrayLike, original_human: ArrayLike) -> dict[str, object]:
    """Contrast two predefined scale interpretations; do not choose or fit a model."""
    raw = np.asarray(raw_v1, dtype=np.float64)
    target = study_to_v1(original_human)
    if (
        raw.ndim != 1
        or target.shape != raw.shape
        or len(raw) < 60
        or len(raw) > 300
        or not np.isfinite(raw).all()
    ):
        raise ValueError("Expected 60–300 paired finite fixed-model and human scores")
    # Match production's clamping; the second interpretation is a hypothesis,
    # NOT a claim that the original weights were trained on 1–5 targets.
    displayed = np.clip(raw, 1.0, 7.0)
    hypothesized = study_to_v1(np.clip(raw, 1.0, 5.0))
    return {
        "experiment": "fixed-v1-scale-audit-v1",
        "photos": len(raw),
        "human_original_scale": [1, 5],
        "comparison_scale": [1, 7],
        "human_mapping": "1 + 1.5 * (rating - 1)",
        "human_1_to_7": _summary(target),
        "raw_v1": {
            **_summary(raw),
            "spearman": _spearman(raw, target),
            "below_1": int(np.count_nonzero(raw < 1)),
            "above_5": int(np.count_nonzero(raw > 5)),
            "above_7": int(np.count_nonzero(raw > 7)),
        },
        "current_1_to_7": _compare(displayed, target),
        "hypothesis_raw_is_1_to_5": _compare(hypothesized, target),
        "hypothesis_is_verified_training_scale": False,
        "checkpoint_written": False,
        "independent_test_performed": False,
        "release_eligible": False,
    }
