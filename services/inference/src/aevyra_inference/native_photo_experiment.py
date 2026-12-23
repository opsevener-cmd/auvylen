"""Private 80/20 photo-level ridge experiment. No release-compatible checkpoint."""

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from aevyra_inference.extractors import BASELINE, DINOV2, create_extractor
from aevyra_inference.native import Array, fit_head, metrics
from aevyra_inference.native_data import Collection, load_rows
from aevyra_inference.native_train import features

SEED = 42
ALPHA = 100.0


class ExperimentReview(BaseModel):
    """Operator's private evidence reference; not a substitute for the documented review."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    format: Literal["auvylen-photo-experiment-review-v1"]
    collection_plan_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    labels_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    ordered_photos_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    encoder: str = Field(min_length=1)
    reviewer: str = Field(min_length=1, max_length=200)
    review_reference: str = Field(min_length=1, max_length=200)
    development_only: Literal[True]
    subject_and_rater_permissions_verified: Literal[True]
    subject_ids_refer_to_depicted_people: Literal[True]
    independent_holdout_excluded: Literal[True]


def photo_split(digests: list[str], *, seed: int = SEED) -> tuple[list[int], list[int]]:
    """Hash-rank each unique photo, independent of CSV order and rating values."""
    if len(digests) < 60 or len(digests) != len(set(digests)):
        raise ValueError("At least 60 distinct photos are required")
    if any(len(d) != 64 or any(c not in "0123456789abcdef" for c in d) for d in digests):
        raise ValueError("Invalid photo digest")
    order = sorted(
        range(len(digests)),
        key=lambda i: (hashlib.sha256(f"{seed}:{digests[i]}".encode()).digest(), digests[i]),
    )
    count = round(len(order) / 5)
    return order[count:], order[:count]


def evaluate(
    x: Array,
    y: Array,
    digests: list[str],
    subjects: list[str],
    *,
    rating_max: int,
    seed: int = SEED,
) -> dict[str, object]:
    """Fit in memory; return aggregate validation metrics, never weights or photo IDs."""
    if (
        rating_max not in (5, 7)
        or x.ndim != 2
        or y.shape != (len(digests),)
        or len(x) != len(y)
        or len(subjects) != len(y)
        or any(not subject.strip() for subject in subjects)
        or not np.isfinite(x).all()
        or not np.isfinite(y).all()
        or np.any((y < 1) | (y > rating_max))
    ):
        raise ValueError("Invalid experiment features or native-scale labels")
    train, validation = photo_split(digests, seed=seed)
    head = fit_head(x[train], y[train], ALPHA, rating_max)
    predictions = head.predict(x[validation])
    train_subjects = {subjects[i] for i in train}
    validation_subjects = {subjects[i] for i in validation}
    membership = {
        "train": sorted(digests[i] for i in train),
        "validation": sorted(digests[i] for i in validation),
    }
    return {
        "experiment": "photo-random-80-20-v1",
        "seed": seed,
        "alpha": ALPHA,
        "rating_scale": [1, rating_max],
        "train_photos": len(train),
        "validation_photos": len(validation),
        "split_sha256": hashlib.sha256(
            json.dumps(membership, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
        "recorded_train_subjects": len(train_subjects),
        "recorded_validation_subjects": len(validation_subjects),
        "overlapping_recorded_subjects": len(train_subjects & validation_subjects),
        "validation": metrics(predictions, y[validation]),
        "train_mean_baseline": metrics(np.full(len(validation), y[train].mean()), y[validation]),
        "train_median_baseline": metrics(
            np.full(len(validation), np.median(y[train])), y[validation]
        ),
        "independent_test_performed": False,
        "release_eligible": False,
        "consumer_enabled": False,
        "checkpoint_written": False,
    }


def run(
    labels: Path,
    images: Path,
    plan_path: Path,
    review: ExperimentReview,
    encoder_root: Path,
    *,
    encoder: str = DINOV2,
    seed: int = SEED,
) -> dict[str, object]:
    if encoder not in (BASELINE, DINOV2) or encoder != review.encoder:
        raise ValueError("Unsupported reviewed experiment encoder")
    plan_bytes = plan_path.read_bytes()
    with labels.open("rb") as source:
        actual_labels_sha256 = hashlib.file_digest(source, "sha256").hexdigest()
    if (
        hashlib.sha256(plan_bytes).hexdigest() != review.collection_plan_sha256
        or actual_labels_sha256 != review.labels_sha256
    ):
        raise ValueError("Reviewed plan or labels changed")
    plan = Collection.model_validate_json(plan_bytes)
    payloads, subjects, y, _, collection_digest = load_rows(labels, images, plan)
    # Refuse changed labels before any model fitting. Operator must use immutable input files.
    with labels.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != review.labels_sha256:
            raise ValueError("Reviewed labels changed during loading")
    digests = [hashlib.sha256(payload).hexdigest() for payload in payloads]
    if hashlib.sha256("".join(digests).encode()).hexdigest() != review.ordered_photos_sha256:
        raise ValueError("Reviewed photo contents or label alignment changed")
    photo_split(digests, seed=seed)
    extractor = create_extractor(encoder, encoder_root)
    report = evaluate(
        features(payloads, extractor), y, digests, subjects, rating_max=plan.rating_max, seed=seed
    )
    return {
        **report,
        "encoder": encoder,
        "collection_sha256": collection_digest,
        "plan_sha256": review.collection_plan_sha256,
        "labels_sha256": review.labels_sha256,
        "ordered_photos_sha256": review.ordered_photos_sha256,
        "synthetic": plan.synthetic,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("labels", "images", "plan", "review", "encoder-root"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--encoder", choices=(BASELINE, DINOV2), default=DINOV2)
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args()
    try:
        review = ExperimentReview.model_validate_json(args.review.read_bytes())
        result = run(
            args.labels,
            args.images,
            args.plan,
            review,
            args.encoder_root,
            encoder=args.encoder,
            seed=args.seed,
        )
        print(json.dumps(result, allow_nan=False, sort_keys=True))
        return 0
    except (OSError, ValueError) as exc:
        print(f"Photo experiment refused: {type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
