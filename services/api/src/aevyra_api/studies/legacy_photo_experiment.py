"""Run a reviewed, private legacy-photo experiment without copying or exporting media."""

import argparse
import hashlib
import json
import math
import sys
from collections.abc import Callable
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import numpy as np
from aevyra_contracts.studies import STUDY_RATING_MAX
from aevyra_inference.extractors import BASELINE, DINOV2, create_extractor
from aevyra_inference.native import Array
from aevyra_inference.native_grouped_experiment import PROTOCOL, evaluate_grouped
from aevyra_inference.native_photo_experiment import SEED, evaluate, photo_split
from aevyra_inference.native_train import features
from PIL import Image, ImageOps
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from aevyra_api.commercial.state import DomainError
from aevyra_api.config import Settings
from aevyra_api.database import build_engine
from aevyra_api.research.storage import PrivateArtifactStore
from aevyra_api.studies.migration_preflight import (
    MAX_REVIEW_BYTES,
    PrivateReview,
    find_study,
    reviewed_manifest,
    source_candidates,
    validate_authorization,
)
from aevyra_api.studies.models import Study

MAX_EXPERIMENT_BYTES = 128 * 1024**2
MAX_EXPERIMENT_PHOTOS = 300
PHOTO_PROTOCOL = "photo-random-80-20-v1"


@dataclass(frozen=True)
class Material:
    payloads: list[bytes]
    labels: Array
    subjects: list[str]
    digests: list[str]
    ratings: int


def decoded_digest(raw: bytes) -> str:
    """Reject unsupported images and identical decoded photos before fitting."""
    with Image.open(BytesIO(raw), formats=["JPEG", "PNG"]) as image:
        if min(image.size) < 224 or max(image.size) > 4096 or getattr(image, "n_frames", 1) != 1:
            raise ValueError("Invalid bounded single-image portrait")
        rgb = ImageOps.exif_transpose(image).convert("RGB")
        return hashlib.sha256(str(rgb.size).encode() + rgb.tobytes()).hexdigest()


def read_material(
    session: Session,
    source: Study,
    review: PrivateReview,
    store: PrivateArtifactStore,
    *,
    min_raters: int,
) -> Material:
    # All selected records must match the independently reviewed manifest in the
    # same database snapshot. The stored image bytes are checked separately.
    validate_authorization(session, source, review, min_raters=min_raters)
    inventory = source_candidates(session, source)
    if len(review.portraits) > MAX_EXPERIMENT_PHOTOS:
        raise ValueError("Initial private photo experiment exceeds portrait limit")
    payloads: list[bytes] = []
    labels: list[float] = []
    subjects: list[str] = []
    digests: list[str] = []
    decoded: set[str] = set()
    total_bytes = 0
    ratings = 0
    for item in review.portraits:
        photo = inventory.photos[item.photo_id]
        if photo.artifact_id is None or photo.artifact_sha256 is None:
            raise ValueError("Reviewed portrait artifact missing")
        raw = store.read(source.id, photo.artifact_id)
        content = hashlib.sha256(raw).hexdigest()
        if not raw or content != photo.artifact_sha256:
            raise ValueError("Reviewed portrait artifact integrity failure")
        total_bytes += len(raw)
        if total_bytes > MAX_EXPERIMENT_BYTES:
            raise ValueError("Private experiment exceeds image memory budget")
        pixels = decoded_digest(raw)
        if pixels in decoded:
            raise ValueError("Duplicate decoded portrait")
        decoded.add(pixels)
        votes = inventory.ratings[photo.id]
        values = []
        for link in item.ratings:
            score = votes[link.rater_account_id].score
            if score is None or not 1 <= score <= STUDY_RATING_MAX:
                raise ValueError("Invalid reviewed primary human rating")
            values.append(score)
        labels.append(math.fsum(values) / len(values))
        ratings += len(values)
        payloads.append(raw)
        subjects.append(item.subject_key)
        digests.append(content)
    return Material(payloads, np.asarray(labels, dtype=np.float64), subjects, digests, ratings)


def live_check(
    engine: Engine, source_title: str, review: PrivateReview, *, min_raters: int
) -> None:
    # A fresh transaction, not the original read snapshot, observes withdrawals,
    # account erasure, expiry, changed ratings or study revision changes.
    with Session(engine, autoflush=False) as session, session.begin():
        session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        source = find_study(session, source_title)
        validate_authorization(session, source, review, min_raters=min_raters)


def fit_material(
    material: Material,
    encoder: str,
    encoder_root: Path,
    *,
    check_live: Callable[[], None],
    protocol: str = PHOTO_PROTOCOL,
) -> dict[str, object]:
    # No durable derived data. A fresh live check before extraction, after
    # extraction (before fitting), and before returning metrics fences stale work.
    if protocol not in (PHOTO_PROTOCOL, PROTOCOL):
        raise ValueError("Unknown private experiment protocol")
    check_live()
    photo_split(material.digests, seed=SEED)
    extractor = create_extractor(encoder, encoder_root)
    matrix = features(material.payloads, extractor)
    material.payloads.clear()
    check_live()
    if protocol == PROTOCOL:
        report = evaluate_grouped(
            matrix,
            material.labels,
            material.digests,
            material.subjects,
            rating_max=STUDY_RATING_MAX,
            check_live=check_live,
        )
    else:
        report = evaluate(
            matrix,
            material.labels,
            material.digests,
            material.subjects,
            rating_max=STUDY_RATING_MAX,
        )
    check_live()
    return report


def run(
    engine: Engine,
    settings: Settings,
    source_title: str,
    review: PrivateReview,
    *,
    protocol: str = PHOTO_PROTOCOL,
) -> dict[str, object]:
    if protocol not in (PHOTO_PROTOCOL, PROTOCOL):
        raise ValueError("Unknown private experiment protocol")
    if not settings.research_mode or settings.public_pilot or not settings.study_collection_enabled:
        raise ValueError("Private study research is unavailable")
    encoder = review.experiment_encoder
    if encoder is None or encoder not in (BASELINE, DINOV2) or not review.encoder_review_reference:
        raise ValueError("Reviewed experiment encoder required")
    if not 60 <= len(review.portraits) <= MAX_EXPERIMENT_PHOTOS:
        raise ValueError("Private experiment requires 60–300 reviewed photos")
    min_raters = settings.study_export_min_raters
    with Session(engine, autoflush=False) as session, session.begin():
        session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        source = find_study(session, source_title)
        store = PrivateArtifactStore(settings.private_upload_root / "study-development")
        material = read_material(session, source, review, store, min_raters=min_raters)

    # No DB transaction is held across feature extraction or model fitting.
    report = fit_material(
        material,
        encoder,
        settings.private_model_root / "pretrained",
        check_live=lambda: live_check(engine, source_title, review, min_raters=min_raters),
        protocol=protocol,
    )
    return {
        **report,
        "encoder": encoder,
        "source_revision": review.source_revision,
        "selected_primary_ratings": material.ratings,
        "commercial_clearance": False,
        "training_snapshot_written": False,
        "independent_permission_evidence_verified_by_code": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-title", required=True)
    parser.add_argument("--review-sha256", required=True)
    parser.add_argument("--protocol", choices=(PHOTO_PROTOCOL, PROTOCOL), default=PHOTO_PROTOCOL)
    args = parser.parse_args()
    engine = None
    try:
        review = reviewed_manifest(sys.stdin.buffer.read(MAX_REVIEW_BYTES + 1), args.review_sha256)
        settings = Settings()
        engine = build_engine(settings)
        result = run(engine, settings, args.source_title, review, protocol=args.protocol)
        print(
            json.dumps(
                {**result, "review_manifest_sha256": args.review_sha256},
                sort_keys=True,
                allow_nan=False,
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
        # Never echo private file paths, identifiers, SQL, evidence or per-photo results.
        print(f"Legacy photo experiment refused: {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
