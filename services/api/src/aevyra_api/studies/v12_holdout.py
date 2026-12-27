"""Private, single-model holdout adapter for the frozen human-only G125 head."""

import math
from collections.abc import Callable, Sequence
from typing import Any, Literal
from uuid import UUID

import numpy as np
from aevyra_contracts import EngineMetadata
from aevyra_contracts.holdout import Digest
from aevyra_inference import v12_candidate
from aevyra_inference.engine import EngineRegistry
from aevyra_inference.native import Array, metrics
from aevyra_inference.photo_ridge import ClipVision
from aevyra_inference.v11_experiment import quality, score_tails
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine

from aevyra_api.config import Settings
from aevyra_api.studies.migration_preflight import EvidenceRef
from aevyra_api.studies.v11_holdout import PairRuntime, Score, development_summary
from aevyra_api.studies.v11_seal import RetainedGrant
from aevyra_api.studies.v12_retention import retained_constants
from aevyra_api.studies.v11_seal_operator import candidate_store, checker

FORMAT = "auvylen-v12-human-holdout-v1"


class V12Plan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    format: Literal["auvylen-v12-human-holdout-v1"] = "auvylen-v12-human-holdout-v1"
    study_id: UUID
    candidate_manifest_sha256: Digest
    candidate_sha256: Digest
    candidate_version: Literal["clip-b32-q8-v12-human-rbf1-a01-g125-v1"] = (
        "clip-b32-q8-v12-human-rbf1-a01-g125-v1"
    )
    development_collection_sha256: Digest
    development_review_reference: EvidenceRef
    subject_overlap_review_reference: EvidenceRef
    training_mean: Score
    training_median: Score
    development_photo_fingerprints: list[Digest] = Field(min_length=1, max_length=900)


def predict_batch(
    embedding: Callable[[bytes], Array], head: v12_candidate.Candidate, payloads: Sequence[bytes]
) -> Array:
    rows = []
    for payload in payloads:
        vector = embedding(payload)
        norm = np.linalg.norm(vector)
        if vector.shape != (v12_candidate.DIMENSION,) or not np.isfinite(norm) or norm <= 0:
            raise ValueError("Invalid CLIP features")
        rows.append(vector / norm)
    return head.predict(np.stack(rows))


def prepare(
    plan: V12Plan, settings: Settings, engine: Engine | None, *, fixture: bool
) -> PairRuntime:
    if (
        fixture
        or engine is None
        or not settings.research_mode
        or settings.public_pilot
        or not settings.study_collection_enabled
    ):
        raise ValueError("Private human-only research is unavailable")
    EngineRegistry.check_policy(
        EngineMetadata(
            slug="auvylen-v12-heldout",
            display_name="Auvylen V1.2 sealed independent evaluation",
            version=plan.candidate_version,
            licensing_status="Private research evaluation only",
            provenance="Pinned CLIP vision and sealed human-only RBF head",
            commercial_allowed=False,
            research_allowed=True,
            production_enabled=False,
            synthetic=False,
        ),
        production=False,
        purpose="research",
    )
    store = candidate_store(settings, human_only=True)
    check = checker(engine, settings)
    sealed = store.open(plan.candidate_manifest_sha256, check_live=check)
    if (
        sealed.grant.review_sha256 != plan.development_collection_sha256
        or sealed.grant.candidate_sha256 != plan.candidate_sha256
        or plan.candidate_version != v12_candidate.VERSION
    ):
        raise ValueError("V1.2 plan differs from private seal")
    head = v12_candidate.load(sealed.candidate, plan.candidate_sha256)
    if isinstance(sealed.grant, RetainedGrant):
        fingerprints, mean, median = retained_constants(sealed)
    else:
        fingerprints, mean, median = development_summary(
            engine, settings, sealed.review, plan.development_collection_sha256
        )
    if (
        sorted(fingerprints) != sorted(plan.development_photo_fingerprints)
        or mean != plan.training_mean
        or median != plan.training_median
        or not math.isclose(head.target_mean, 1 + 1.5 * (mean - 1), rel_tol=0, abs_tol=1e-12)
    ):
        raise ValueError("V1.2 development data differs from plan")
    model = ClipVision(settings.private_model_root / "photo-check-beta")

    def live() -> None:
        store.open(plan.candidate_manifest_sha256, check_live=check)

    live()
    return PairRuntime(
        sealed.created_at,
        sealed.grant.valid_until,
        lambda payloads: predict_batch(model.embedding, head, payloads),
        live,
    )


def aggregate_human(
    predicted: Array, labels: Array, groups: list[str], plan: V12Plan
) -> dict[str, Any]:
    if (
        labels.ndim != 1
        or not len(labels)
        or predicted.shape != labels.shape
        or len(groups) != len(labels)
        or not np.isfinite(labels).all()
        or not np.isfinite(predicted).all()
        or np.any((labels < 1) | (labels > 5))
        or np.any((predicted < 1) | (predicted > 7))
    ):
        raise ValueError("Invalid V1.2 holdout scores")
    y = 1 + 1.5 * (labels - 1)
    errors = np.abs(predicted - y)
    subjects = np.asarray(groups)
    return {
        "human_scale": [1, 5],
        "product_scale": [1, 7],
        "validation": quality(predicted, y),
        "human_quartile_tails": score_tails(y, groups, {"v12": [predicted]}),
        "subject_macro_mae": float(
            np.mean([errors[subjects == s].mean() for s in sorted(set(groups))])
        ),
        "development_mean_baseline": metrics(
            np.full(len(y), 1 + 1.5 * (plan.training_mean - 1)), y
        ),
        "development_median_baseline": metrics(
            np.full(len(y), 1 + 1.5 * (plan.training_median - 1)), y
        ),
        "candidate_version": plan.candidate_version,
        "candidate_sha256": plan.candidate_sha256,
        "legacy_head_used": False,
        "subject_identity_overlap_verified_by_code": False,
    }


def build_plan(
    engine: Engine,
    settings: Settings,
    study_id: UUID,
    seal_pin: str,
    candidate_pin: str,
    review_pin: str,
    development_reference: str,
    overlap_reference: str,
) -> V12Plan:
    """Build in memory from the authorized development set before holdout collection."""
    store = candidate_store(settings, human_only=True)
    check = checker(engine, settings)
    item = store.open(seal_pin, check_live=check)
    if item.grant.candidate_sha256 != candidate_pin or item.grant.review_sha256 != review_pin:
        raise ValueError("Candidate or development review pin mismatch")
    if isinstance(item.grant, RetainedGrant):
        fingerprints, mean, median = retained_constants(item)
    else:
        fingerprints, mean, median = development_summary(engine, settings, item.review, review_pin)
    plan = V12Plan(
        study_id=study_id,
        candidate_manifest_sha256=seal_pin,
        candidate_sha256=candidate_pin,
        development_collection_sha256=review_pin,
        development_review_reference=development_reference,
        subject_overlap_review_reference=overlap_reference,
        training_mean=mean,
        training_median=median,
        development_photo_fingerprints=sorted(fingerprints),
    )
    store.open(seal_pin, check_live=check)
    return plan
