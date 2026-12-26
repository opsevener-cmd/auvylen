"""Operator-only diagnostic of the fixed V1 on separately reviewed human labels."""

import argparse
import json
import sys
from collections.abc import Callable
from pathlib import Path

from aevyra_contracts import EngineMetadata
from aevyra_contracts.studies import STUDY_RATING_MAX
from aevyra_inference.engine import EngineRegistry
from aevyra_inference.photo_ridge import VERSION, PhotoRidge
from aevyra_inference.v1_scale_audit import audit_scores
from PIL import Image
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from aevyra_api.commercial.state import DomainError
from aevyra_api.config import Settings
from aevyra_api.database import build_engine
from aevyra_api.research.storage import PrivateArtifactStore
from aevyra_api.studies.legacy_photo_experiment import (
    MAX_EXPERIMENT_PHOTOS,
    Material,
    live_check,
    read_material,
)
from aevyra_api.studies.migration_preflight import (
    MAX_REVIEW_BYTES,
    PrivateReview,
    find_study,
    reviewed_manifest,
)


def score_material(
    material: Material, model_root: Path, *, check_live: Callable[[], None]
) -> dict[str, object]:
    # Read the pinned production bytes, with the same preprocessing, L2 and head.
    # Do not touch flags, serving state or network providers.
    try:
        check_live()
        model = PhotoRidge(model_root)
        scores: list[float] = []
        for index, payload in enumerate(material.payloads):
            if index % 10 == 0:
                check_live()
            scores.append(model.predict(payload))
        check_live()
        result = audit_scores(scores, material.labels)
        check_live()
        return result
    finally:
        material.payloads.clear()


def run(
    engine: Engine, settings: Settings, source_title: str, review: PrivateReview
) -> dict[str, object]:
    if not settings.research_mode or settings.public_pilot or not settings.study_collection_enabled:
        raise ValueError("Private study research is unavailable")
    if STUDY_RATING_MAX != 5:
        raise ValueError("Audit requires the original 1–5 human rating scale")
    if review.experiment_encoder != VERSION or not review.encoder_review_reference:
        raise ValueError("An explicit review of the fixed V1 checkpoint and encoder is required")
    if not 60 <= len(review.portraits) <= MAX_EXPERIMENT_PHOTOS:
        raise ValueError("Audit requires 60–300 reviewed photos")
    if len({item.subject_key for item in review.portraits}) < 30:
        raise ValueError("Audit requires at least 30 documented depicted subjects")
    EngineRegistry.check_policy(
        EngineMetadata(
            slug="auvylen-v1-scale-audit",
            display_name="Auvylen V1 private scale audit",
            version=VERSION,
            licensing_status="Private research only; separately reviewed artifacts",
            provenance="Pinned V1 artifacts and reviewed Test1 primary human annotations",
            research_allowed=True,
            commercial_allowed=False,
            production_enabled=False,
            synthetic=False,
        ),
        production=False,
        purpose="research",
    )
    min_raters = settings.study_export_min_raters
    with Session(engine, autoflush=False) as session, session.begin():
        session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        source = find_study(session, source_title)
        store = PrivateArtifactStore(settings.private_upload_root / "study-development")
        material = read_material(session, source, review, store, min_raters=min_raters)

    def check_live() -> None:
        live_check(engine, source_title, review, min_raters=min_raters)

    result = score_material(
        material, settings.private_model_root / "photo-check-beta", check_live=check_live
    )
    return {
        **result,
        "model_version": VERSION,
        "selected_primary_ratings": material.ratings,
        "source_revision": review.source_revision,
        "recorded_subjects": len(set(material.subjects)),
        "commercial_clearance": False,
        "consumer_flag_changed": False,
        "independent_permission_evidence_verified_by_code": False,
        "training_overlap_verified_absent": False,
        "live_production_request_tested": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-title", required=True)
    parser.add_argument("--review-sha256", required=True)
    args = parser.parse_args()
    engine = None
    try:
        review = reviewed_manifest(sys.stdin.buffer.read(MAX_REVIEW_BYTES + 1), args.review_sha256)
        settings = Settings()
        engine = build_engine(settings)
        report = run(engine, settings, args.source_title, review)
        print(
            json.dumps(
                {**report, "review_manifest_sha256": args.review_sha256},
                allow_nan=False,
                sort_keys=True,
            )
        )
        return 0
    except (
        DomainError,
        OSError,
        ValueError,
        RuntimeError,
        SQLAlchemyError,
        Image.DecompressionBombError,
    ) as exc:
        print(f"V1 scale audit refused: {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
