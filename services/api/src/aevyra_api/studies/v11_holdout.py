"""Private paired V1/V1.1 holdout adapter; never a consumer scoring path."""

import hashlib
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID

import numpy as np
from aevyra_contracts import EngineMetadata
from aevyra_contracts.holdout import Digest
from aevyra_inference import v11_candidate
from aevyra_inference.engine import EngineRegistry
from aevyra_inference.native import Array, metrics
from aevyra_inference.photo_ridge import HEAD_SHA256, VERSION, VISION_SHA256, PhotoRidge, clamp
from aevyra_inference.v11_experiment import quality
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from aevyra_api.config import Settings
from aevyra_api.research.storage import PrivateArtifactStore
from aevyra_api.studies.legacy_photo_experiment import decoded_digest, read_material
from aevyra_api.studies.migration_preflight import (
    EvidenceRef,
    find_study,
    reviewed_manifest,
    source_candidates,
)
from aevyra_api.studies.v11_seal_operator import candidate_store, checker

FORMAT = "auvylen-v11-holdout-comparison-v1"
INVENTORY_FORMAT = "auvylen-v1-training-inventory-review-v1"
MAX_INVENTORY_BYTES = 1024**2
Score = Annotated[float, Field(ge=1, le=5, allow_inf_nan=False)]


class V11Plan(BaseModel):
    """Custody commits to two fixed scorers and both training inventories."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    format: Literal["auvylen-v11-holdout-comparison-v1"] = "auvylen-v11-holdout-comparison-v1"
    study_id: UUID
    candidate_manifest_sha256: Digest  # Exact private V1.1 envelope, not a preview hash.
    development_collection_sha256: Digest  # Exact reviewed Test1 roster bytes.
    encoder: Literal["clip-b32-q8-ridge-all197-v1"]
    candidate_version: Literal[
        "clip-b32-q8-v11-blend-rbf1-a01-v1", "clip-b32-q8-v11-blend-rbf1-a01-g125-v1"
    ]
    training_mean: Score  # Both constants on the original human 1–5 scale.
    training_median: Score
    development_photo_fingerprints: list[Digest] = Field(min_length=1, max_length=900)
    development_review_reference: EvidenceRef
    v1_inventory_sha256: Digest
    v1_photo_fingerprints: list[Digest] = Field(min_length=1, max_length=6000)
    v1_subject_overlap_review_reference: EvidenceRef

    def validate_pins(self) -> None:
        for fingerprints in (self.development_photo_fingerprints, self.v1_photo_fingerprints):
            if len(set(fingerprints)) != len(fingerprints):
                raise ValueError("Duplicate training inventory fingerprints")


class HistoricalInventory(BaseModel):
    """Exact old V1 training provenance reviewed by an independent human.

    References are not proof by themselves. Do not invent them from a filename,
    the current 197-row source, or an aggregate training description.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    format: Literal["auvylen-v1-training-inventory-review-v1"]
    v1_head_sha256: Digest
    v1_vision_sha256: Digest
    original_training_manifest_sha256: Digest
    subject_roster_sha256: Digest
    photo_fingerprints: list[Digest] = Field(min_length=1, max_length=6000)
    inventory_review_reference: EvidenceRef
    complete_training_inventory_reviewed: Literal[True]


def read_inventory(path: Path, plan: V11Plan) -> HistoricalInventory:
    with path.open("rb") as source:
        raw = source.read(MAX_INVENTORY_BYTES + 1)
    if (
        len(raw) > MAX_INVENTORY_BYTES
        or hashlib.sha256(raw).hexdigest() != plan.v1_inventory_sha256
    ):
        raise ValueError("Historical V1 inventory pin mismatch")
    item = HistoricalInventory.model_validate_json(raw)
    if (
        item.v1_head_sha256 != HEAD_SHA256
        or item.v1_vision_sha256 != VISION_SHA256
        or len(set(item.photo_fingerprints)) != len(item.photo_fingerprints)
        or set(item.photo_fingerprints) != set(plan.v1_photo_fingerprints)
    ):
        raise ValueError("Historical V1 inventory does not match the preregistered scorer")
    return item


def pair_predictions(
    embedding: Callable[[bytes], Array],
    old_predict: Callable[[Array], float],
    candidate: v11_candidate.Candidate,
    payloads: Sequence[bytes],
) -> Array:
    """One shared embedding per image, original V1 raw score, one final clamp per scorer."""
    rows: list[Array] = []
    raw: list[float] = []
    for payload in payloads:
        vector = np.asarray(embedding(payload), dtype=np.float64)
        norm = np.linalg.norm(vector)
        if vector.shape != (v11_candidate.DIMENSION,) or not np.isfinite(norm) or norm <= 0:
            raise ValueError("Invalid pinned CLIP embedding")
        raw.append(old_predict(vector))
        rows.append(vector / norm)
    if not rows:
        raise ValueError("Empty paired prediction batch")
    values = np.asarray(raw, dtype=np.float64)
    return np.asarray(
        np.column_stack(([clamp(v) for v in raw], candidate.predict(np.asarray(rows), values))),
        dtype=np.float64,
    )


def comparison(
    predicted: Array,
    labels: Array,
    subjects: Sequence[str],
    plan: V11Plan,
) -> dict[str, Any]:
    """Aggregate both models on the exact same product-scale targets; no individual results."""
    if (
        labels.ndim != 1
        or not len(labels)
        or predicted.shape != (len(labels), 2)
        or len(subjects) != len(labels)
        or not np.isfinite(predicted).all()
        or not np.isfinite(labels).all()
        or np.any((labels < 1) | (labels > 5))
        or np.any((predicted < 1) | (predicted > 7))
    ):
        raise ValueError("Invalid paired holdout scores")
    target = 1 + 1.5 * (labels - 1)
    groups = np.asarray(subjects)
    unique = sorted(set(subjects))
    old, new = quality(predicted[:, 0], target), quality(predicted[:, 1], target)
    for col, item in enumerate((old, new)):
        errors = np.abs(predicted[:, col] - target)
        item["subject_macro_mae"] = float(np.mean([errors[groups == s].mean() for s in unique]))
    return {
        "human_scale": [1, 5],
        "product_scale": [1, 7],
        "v1": old,
        "v11": new,
        "mae_delta_v11_minus_v1": float(new["mae"] - old["mae"]),
        "spearman_delta_v11_minus_v1": (
            float(new["spearman"] - old["spearman"])
            if new["spearman"] is not None and old["spearman"] is not None
            else None
        ),
        "validation": metrics(predicted[:, 1], target),
        "subject_macro_mae": new["subject_macro_mae"],
        "development_mean_baseline": metrics(
            np.full(len(target), 1 + 1.5 * (plan.training_mean - 1)), target
        ),
        "development_median_baseline": metrics(
            np.full(len(target), 1 + 1.5 * (plan.training_median - 1)), target
        ),
        "v1_model_version": VERSION,
        "v11_model_version": plan.candidate_version,
        "v1_head_sha256": HEAD_SHA256,
        "v1_vision_sha256": VISION_SHA256,
        "v1_inventory_sha256": plan.v1_inventory_sha256,
        "subject_identity_overlap_verified_by_code": False,
    }


@dataclass(frozen=True)
class PairRuntime:
    created_at: datetime
    valid_until: datetime
    predict: Callable[[Sequence[bytes]], Array]
    check_live: Callable[[], None]


def development_summary(
    engine: Engine, settings: Settings, review_raw: bytes, review_pin: str
) -> tuple[set[str], float, float]:
    """Check the complete selected development photo fingerprints and baseline labels."""
    review = reviewed_manifest(review_raw, review_pin)
    with Session(engine, autoflush=False) as session, session.begin():
        session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        source = find_study(session, "Test1")
        store = PrivateArtifactStore(settings.private_upload_root / "study-development")
        material = read_material(
            session, source, review, store, min_raters=settings.study_export_min_raters
        )
        try:
            inventory = source_candidates(session, source)
            fingerprints = set(material.digests)
            fingerprints.update(decoded_digest(raw) for raw in material.payloads)
            for portrait in review.portraits:
                pixel = inventory.photos[portrait.photo_id].sha256
                if pixel is None:
                    raise ValueError("Reviewed development pixel fingerprint missing")
                fingerprints.add(pixel)
            return fingerprints, float(material.labels.mean()), float(np.median(material.labels))
        finally:
            material.payloads.clear()


def validate_development(
    engine: Engine, settings: Settings, review_raw: bytes, plan: V11Plan
) -> None:
    fingerprints, mean, median = development_summary(
        engine, settings, review_raw, plan.development_collection_sha256
    )
    if (
        fingerprints != set(plan.development_photo_fingerprints)
        or not math.isclose(mean, plan.training_mean, rel_tol=0, abs_tol=1e-12)
        or not math.isclose(median, plan.training_median, rel_tol=0, abs_tol=1e-12)
    ):
        raise ValueError("Development fingerprints or training-only constants differ")


def prepare(
    plan: V11Plan,
    settings: Settings,
    engine: Engine | None,
    historical_inventory: Path | None,
    *,
    fixture: bool,
) -> PairRuntime:
    """Real adapter; fixture tests explicitly inject generated math and never open real weights."""
    if fixture or engine is None or historical_inventory is None:
        raise ValueError("Paired real evaluation requires the reviewed historical inventory")
    if not settings.research_mode or settings.public_pilot or not settings.study_collection_enabled:
        raise ValueError("Private study research is unavailable")
    plan.validate_pins()
    read_inventory(historical_inventory, plan)
    EngineRegistry.check_policy(
        EngineMetadata(
            slug="auvylen-v11-heldout-comparison",
            display_name="Auvylen sealed paired holdout comparison",
            version=plan.candidate_version,
            licensing_status="Private research evaluation only",
            provenance="Pinned CLIP, historical V1 head and reviewed V1.1 candidate seal",
            commercial_allowed=False,
            research_allowed=True,
            production_enabled=False,
            synthetic=False,
        ),
        production=False,
        purpose="research",
    )
    store = candidate_store(settings)
    check = checker(engine, settings)
    sealed = store.open(plan.candidate_manifest_sha256, check_live=check)
    if sealed.grant.review_sha256 != plan.development_collection_sha256:
        raise ValueError("Paired candidate seal does not match development review")
    validate_development(engine, settings, sealed.review, plan)
    candidate = v11_candidate.load(
        sealed.candidate, sealed.grant.candidate_sha256, expected_version=plan.candidate_version
    )
    if not math.isclose(
        candidate.target_mean, 1 + 1.5 * (plan.training_mean - 1), rel_tol=0, abs_tol=1e-12
    ):
        raise ValueError("Candidate target mean differs from reviewed training labels")
    model = PhotoRidge(settings.private_model_root / "photo-check-beta")

    def live() -> None:
        read_inventory(historical_inventory, plan)
        store.open(plan.candidate_manifest_sha256, check_live=check)

    live()
    return PairRuntime(
        sealed.created_at,
        sealed.grant.valid_until,
        lambda payloads: pair_predictions(model.embedding, model.head.predict, candidate, payloads),
        live,
    )
