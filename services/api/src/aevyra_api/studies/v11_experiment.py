"""Evaluate V1.1 or human-only V1.2 with an explicitly reviewed Test1 roster."""

import argparse
import hashlib
import json
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import numpy as np
from aevyra_contracts import EngineMetadata
from aevyra_contracts.studies import STUDY_RATING_MAX
from aevyra_inference import v11_candidate, v12_candidate, v12_experiment
from aevyra_inference.engine import EngineRegistry
from aevyra_inference.extractors import DINOV2, create_extractor
from aevyra_inference.photo_ridge import (
    HEAD_SHA256,
    VERSION,
    VISION_SHA256,
    ClipVision,
    PhotoRidge,
)
from aevyra_inference.v11_experiment import evaluate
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
    live_check,
    read_material,
)
from aevyra_api.studies.migration_preflight import (
    MAX_REVIEW_BYTES,
    PrivateReview,
    find_study,
    reviewed_manifest,
)
from aevyra_api.studies.v11_seal import MAX_GRANT_BYTES
from aevyra_api.studies.v11_seal_operator import prepare_sealer


def validate_reviews(review: PrivateReview, alternate: PrivateReview | None) -> None:
    if review.experiment_encoder != VERSION or not review.encoder_review_reference:
        raise ValueError("A reviewed pin for the exact V1 encoder and head is required")
    if alternate is not None and (
        alternate.experiment_encoder != DINOV2
        or not alternate.encoder_review_reference
        or alternate.source_id != review.source_id
        or alternate.source_revision != review.source_revision
        or alternate.portraits != review.portraits
        or alternate.raters != review.raters
    ):
        raise ValueError("The alternate encoder needs a separate review of the same roster")


def run(
    engine: Engine,
    settings: Settings,
    review: PrivateReview,
    alternate: PrivateReview | None,
    *,
    human_only: bool = False,
    v12_preview: bool = False,
    candidate_preview: bool = False,
    gain_125: bool = False,
    seal_candidate: Callable[[bytes], str] | None = None,
) -> dict[str, object]:
    if not settings.research_mode or settings.public_pilot or not settings.study_collection_enabled:
        raise ValueError("Private study research is unavailable")
    if STUDY_RATING_MAX != 5:
        raise ValueError("V1.1 experiment requires the original 1–5 human rating scale")
    if v12_preview:
        if human_only or candidate_preview or gain_125 or alternate is not None:
            raise ValueError("V1.2 preview uses only the fixed human CLIP G125 recipe")
        human_only = True
    elif human_only and (candidate_preview or gain_125 or seal_candidate is not None):
        raise ValueError("Human-only evaluation cannot preview or seal a V1.1 model")
    validate_reviews(review, alternate)
    if (gain_125 or seal_candidate is not None) and not (candidate_preview or v12_preview):
        raise ValueError("Candidate gain and sealing require the fixed recipe")
    if candidate_preview and alternate is not None:
        raise ValueError("The fixed V1.1 candidate uses only the reviewed CLIP encoder")
    if (
        not 60 <= len(review.portraits) <= MAX_EXPERIMENT_PHOTOS
        or len({item.subject_key for item in review.portraits}) < 30
    ):
        raise ValueError("V1.1 requires 60–300 reviewed photos of at least 30 subjects")

    min_raters = settings.study_export_min_raters
    source_title = "Test1"

    def check() -> None:
        live_check(engine, source_title, review, min_raters=min_raters)
        if alternate is not None:
            live_check(engine, source_title, alternate, min_raters=min_raters)

    check()
    encoder = v12_experiment.CLIP if human_only else VERSION
    title = "Auvylen V1.2" if human_only else "Auvylen V1.1 development experiment"
    for identifier in (encoder, DINOV2) if alternate is not None else (encoder,):
        EngineRegistry.check_policy(
            EngineMetadata(
                slug="auvylen-v12-development" if human_only else "auvylen-v11-development",
                display_name=title,
                version=identifier,
                licensing_status="Private research only; separately reviewed artifacts",
                provenance="Pinned encoder and reviewed Test1 primary human annotations",
                research_allowed=True,
                commercial_allowed=False,
                production_enabled=False,
                synthetic=False,
            ),
            production=False,
            purpose="research",
        )
    with Session(engine, autoflush=False) as session, session.begin():
        session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        source = find_study(session, source_title)
        store = PrivateArtifactStore(settings.private_upload_root / "study-development")
        material = read_material(session, source, review, store, min_raters=min_raters)
    try:
        check()
        root = settings.private_model_root / "photo-check-beta"
        legacy = None if human_only else PhotoRidge(root)
        model = ClipVision(root) if legacy is None else legacy
        extractor = (
            create_extractor(DINOV2, settings.private_model_root / "pretrained")
            if alternate is not None
            else None
        )
        clip, dino, v1 = [], [], []
        for index, payload in enumerate(material.payloads):
            if index % 4 == 0:
                check()
            vector = model.embedding(payload)
            if legacy is not None:
                v1.append(legacy.head.predict(vector))
            norm = np.linalg.norm(vector)
            if not np.isfinite(norm) or norm <= 0:
                raise ValueError("Invalid CLIP feature")
            clip.append(vector / norm)
            if extractor is not None:
                dino.extend(extractor.extract_batch([payload]))
        check()
        features = {encoder: np.asarray(clip, dtype=np.float64)}
        if dino:
            features[DINOV2] = np.asarray(dino, dtype=np.float64)
        material.payloads.clear()
        raw_v1 = np.asarray(v1, dtype=np.float64)
        result: dict[str, object]
        if v12_preview:
            head = v12_candidate.fit(features[encoder], material.labels, material.digests)
            encoded = v12_candidate.pack(head)
            pin = hashlib.sha256(encoded).hexdigest()
            v12_candidate.load(encoded, pin)
            check()
            seal = seal_candidate(encoded) if seal_candidate is not None else None
            result = {
                "protocol": "v12-candidate-sealed-v1" if seal else "v12-candidate-preview-v1",
                "candidate_version": v12_candidate.VERSION,
                "score_gain": v12_candidate.GAIN,
                "fixed_recipe": v12_candidate.RECIPE,
                "legacy_head_used": False,
                "candidate_sha256": pin,
                "candidate_bytes": len(encoded),
                "photos": len(material.digests),
                "subjects": len(set(material.subjects)),
                "human_scale": [1, 5],
                "product_scale": [1, 7],
                "candidate_persisted": seal is not None,
                "checkpoint_written": seal is not None,
                "independent_holdout_evaluated": False,
                "release_eligible": False,
            }
            if seal is not None:
                result["candidate_seal_sha256"] = seal
        elif human_only:
            result = v12_experiment.evaluate(
                features, material.labels, material.subjects, material.digests, check_live=check
            )
        elif candidate_preview:
            candidate = v11_candidate.fit(
                features[VERSION], material.labels, raw_v1, material.digests
            )
            if gain_125:
                candidate = replace(candidate, gain_125=True)
            encoded = v11_candidate.pack(candidate)
            pin = hashlib.sha256(encoded).hexdigest()
            v11_candidate.load(encoded, pin, expected_version=candidate.version)
            check()
            seal = seal_candidate(encoded) if seal_candidate is not None else None
            result = {
                "protocol": "v11-candidate-sealed-v1" if seal else "v11-candidate-preview-v1",
                "candidate_version": candidate.version,
                "score_gain": candidate.gain,
                "fixed_recipe": v11_candidate.RECIPE,
                "candidate_sha256": pin,
                "candidate_bytes": len(encoded),
                "blend_weight_calibrated_v1": v11_candidate.BLEND_WEIGHT,
                "photos": len(material.digests),
                "subjects": len(set(material.subjects)),
                "human_scale": [1, 5],
                "product_scale": [1, 7],
                "candidate_persisted": seal is not None,
                "checkpoint_written": seal is not None,
                "independent_holdout_evaluated": False,
                "v1_training_overlap_verified_absent": False,
                "release_eligible": False,
            }
            if seal is not None:
                result["candidate_seal_sha256"] = seal
        else:
            result = evaluate(
                features,
                material.labels,
                raw_v1,
                material.subjects,
                material.digests,
                check_live=check,
            )
        if seal_candidate is None:
            check()
        return {
            **result,
            "checked_encoders": sorted(features),
            **(
                {"clip_vision_sha256": VISION_SHA256}
                if human_only
                else {"v1_head_sha256": HEAD_SHA256, "v1_vision_sha256": VISION_SHA256}
            ),
            "source_revision": review.source_revision,
            "selected_primary_human_ratings": material.ratings,
            "ai_labels_used": False,
            "commercial_clearance": False,
            "consumer_enabled": False,
        }
    finally:
        material.payloads.clear()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review-sha256", required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--v12-preview", action="store_true")
    mode.add_argument("--human-only", action="store_true")
    mode.add_argument("--candidate-preview", action="store_true")
    parser.add_argument("--gain-125", action="store_true")
    parser.add_argument("--storage-grant", type=Path)
    parser.add_argument("--storage-grant-sha256")
    parser.add_argument("--dinov2-review", type=Path)
    parser.add_argument("--dinov2-review-sha256")
    args = parser.parse_args()
    if args.gain_125 and not args.candidate_preview:
        parser.error("--gain-125 requires --candidate-preview")
    if bool(args.dinov2_review) != bool(args.dinov2_review_sha256):
        parser.error("Use both the alternate review path and its trusted digest")
    if bool(args.storage_grant) != bool(args.storage_grant_sha256):
        parser.error("Use both the private storage grant path and its trusted digest")
    if args.v12_preview and args.dinov2_review:
        parser.error("V1.2 preview requires CLIP only")
    if args.storage_grant is not None and (
        not (args.candidate_preview or args.v12_preview) or args.dinov2_review
    ):
        parser.error("Private candidate sealing requires the fixed CLIP-only preview")
    engine = None
    try:
        review_raw = sys.stdin.buffer.read(MAX_REVIEW_BYTES + 1)
        review = reviewed_manifest(review_raw, args.review_sha256)
        alternate = None
        if args.dinov2_review is not None:
            with args.dinov2_review.open("rb") as source:
                alternate = reviewed_manifest(
                    source.read(MAX_REVIEW_BYTES + 1), args.dinov2_review_sha256
                )
        engine = build_engine(settings := Settings())
        seal_candidate = None
        if args.storage_grant is not None:
            with args.storage_grant.open("rb") as source:
                grant_raw = source.read(MAX_GRANT_BYTES + 1)
            seal_candidate = prepare_sealer(
                engine,
                settings,
                review_raw,
                grant_raw,
                args.storage_grant_sha256,
                human_only=args.v12_preview,
            )
        report = run(
            engine,
            settings,
            review,
            alternate,
            human_only=args.human_only,
            v12_preview=args.v12_preview,
            candidate_preview=args.candidate_preview,
            gain_125=args.gain_125,
            seal_candidate=seal_candidate,
        )
        print(
            json.dumps(
                {
                    **report,
                    "review_sha256": args.review_sha256,
                    "dinov2_review_sha256": args.dinov2_review_sha256,
                    **(
                        {"storage_grant_sha256": args.storage_grant_sha256}
                        if args.storage_grant_sha256 is not None
                        else {}
                    ),
                },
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
        np.linalg.LinAlgError,
    ) as exc:
        print(f"V1.1 experiment refused: {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
