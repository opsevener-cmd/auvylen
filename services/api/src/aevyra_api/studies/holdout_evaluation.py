"""One fixed candidate, one sealed independent holdout, aggregate-only research output."""

import argparse
import hashlib
import json
import math
import sys
from dataclasses import dataclass
from datetime import datetime
from itertools import batched
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID

import numpy as np
from aevyra_contracts import EngineMetadata
from aevyra_contracts.holdout import Digest
from aevyra_inference.engine import EngineRegistry
from aevyra_inference.extractors import BASELINE, DINOV2, create_extractor
from aevyra_inference.native import Array, NativeHead, metrics
from aevyra_inference.native_checkpoint import Manifest, load
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from aevyra_api.commercial.models import now
from aevyra_api.commercial.state import DomainError
from aevyra_api.config import Settings
from aevyra_api.credits.codes import aware
from aevyra_api.credits.models import User
from aevyra_api.database import build_engine
from aevyra_api.research.storage import PrivateArtifactStore
from aevyra_api.studies.exports import eligible
from aevyra_api.studies.holdout_control import (
    APPROVED,
    COMPLETED,
    FIXTURE_MIN_SUBJECTS,
    MAX_PHOTOS,
    REAL_MIN_SUBJECTS,
    REGISTERED,
    STARTED,
    custody,
    gate,
    min_raters,
    records,
)
from aevyra_api.studies.legacy_photo_experiment import decoded_digest
from aevyra_api.studies.models import Member, Person, Receipt, Study, StudyAudit
from aevyra_api.studies.service import UNFILLED_PLACEHOLDER, Studies

FORMAT = "auvylen-holdout-aggregate-v1"
MAX_PLAN_BYTES = 1024 * 1024
BATCH = 4
Score = Annotated[float, Field(ge=1, le=5, allow_inf_nan=False)]


class Plan(BaseModel):
    """Pinned before first holdout upload; training-only constants and image fingerprints."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    format: Literal["auvylen-holdout-aggregate-v1"] = "auvylen-holdout-aggregate-v1"
    study_id: UUID
    candidate_manifest_sha256: Digest
    development_collection_sha256: Digest
    encoder: str
    training_mean: Score
    training_median: Score
    development_photo_fingerprints: list[Digest] = Field(min_length=1, max_length=6000)
    development_review_reference: str = Field(min_length=3, max_length=200)


def parse_plan(raw: bytes, pin: str) -> Plan:
    if len(raw) > MAX_PLAN_BYTES or hashlib.sha256(raw).hexdigest() != pin:
        raise ValueError("Evaluation plan pin mismatch")
    plan = Plan.model_validate_json(raw)
    if (
        plan.encoder not in (BASELINE, DINOV2)
        or len(set(plan.development_photo_fingerprints)) != len(plan.development_photo_fingerprints)
        or UNFILLED_PLACEHOLDER.search(plan.development_review_reference)
        or any(ord(c) < 32 for c in plan.development_review_reference)
    ):
        raise ValueError("Invalid fixed evaluation plan")
    return plan


@dataclass(frozen=True)
class Entry:
    # Private in-memory values only, never returned or logged.
    artifact_id: UUID
    pixel_sha256: str
    byte_sha256: str
    subject: UUID
    label: float
    ratings: int
    expires_at: datetime


@dataclass(frozen=True)
class Snapshot:
    study_id: UUID
    fixture: bool
    seal: str
    revision: int
    registered_at: datetime
    approved_until: datetime
    actor_ref: str
    entries: tuple[Entry, ...]


def check_snapshot(
    data: Studies, session: Session, study: Study, plan: Plan, pin: str, seal: str
) -> Snapshot:
    """Recompute the existing seal exactly; refuse changed/expired/unreviewed records."""
    gate(data.settings, study)
    user = custody(data, session, study)
    actor = data.actor_ref(study.id, user.id)
    registered = records(session, study, REGISTERED)
    approval = records(session, study, APPROVED)
    consent = data.consent(session, study.id)
    if (
        study.id != plan.study_id
        or study.status != "SEALED"
        or study.sealed_at is None
        or study.seal_sha256 != seal
        or registered is None
        or approval is None
        or registered.actor_ref != actor
        or approval.actor_ref != actor
        or registered.details.get("plan_sha256") != pin
        or approval.details.get("plan_sha256") != pin
        or registered.details.get("candidate_manifest_sha256") != plan.candidate_manifest_sha256
        or approval.details.get("candidate_manifest_sha256") != plan.candidate_manifest_sha256
        or approval.details.get("seal_sha256") != seal
        or approval.details.get("consent_sha256") != consent.sha256
        or approval.details.get("reviewed_evaluation_only") is not True
        or not aware(registered.created_at) < aware(study.sealed_at) <= aware(approval.created_at)
    ):
        raise ValueError("Holdout seal or custody commitments are unavailable")
    until = datetime.fromisoformat(str(approval.details["valid_until"]))
    if until.tzinfo is None or until <= now():
        raise ValueError("Holdout evaluation approval expired")

    rows = eligible(session, study, min_raters=min_raters(data.settings, study))
    if not rows or len(rows) > MAX_PHOTOS:
        raise ValueError("Holdout photo limit")
    member_ids = {p.member_id for p, _ in rows} | {a.member_id for _, votes in rows for a in votes}
    people = {
        m.id: (m, p, u)
        for m, p, u in session.execute(
            select(Member, Person, User)
            .join(Person, Member.person_id == Person.id)
            .join(User, Person.user_id == User.id)
            .where(Member.id.in_(member_ids))
        )
    }
    receipts = {
        (member, version)
        for member, version in session.execute(
            select(Receipt.member_id, Receipt.consent_id).where(Receipt.member_id.in_(member_ids))
        )
    }

    def person(member_id: UUID | None, role: str, consent_id: UUID | None) -> UUID:
        if member_id is None or member_id not in people:
            raise ValueError("Sealed member unavailable")
        m, p, u = people[member_id]
        if (
            m.study_id != study.id
            or m.role != role
            or not m.active
            or not m.approved
            or not m.verification_reference
            or m.verification_reference == "owner-self"
            or p.partition != "holdout"
            or not p.identity_digest
            or u.disabled_at is not None
            or u.erased_at is not None
            or u.id in (study.owner_id, study.custodian_id)
            or consent_id != consent.id
            or m.consent_id != consent.id
            or (member_id, consent_id) not in receipts
        ):
            raise ValueError("Holdout member, receipt or documented verification unavailable")
        return p.id

    entries = []
    photo_commitment: list[tuple[object, ...]] = []
    rating_commitment: list[tuple[object, ...]] = []
    development = set(plan.development_photo_fingerprints)
    seen_photos: set[str] = set()
    for p, votes in rows:
        if (
            p.source_type != "participant"
            or p.artifact_id is None
            or p.sha256 is None
            or p.artifact_sha256 is None
            or any(
                len(h) != 64 or any(c not in "0123456789abcdef" for c in h)
                for h in (p.sha256, p.artifact_sha256)
            )
            or p.sha256 in development
            or p.artifact_sha256 in development
            or p.sha256 in seen_photos
            or aware(p.created_at) < aware(registered.created_at)
            or aware(p.expires_at) < until
            or aware(p.expires_at) <= now()
        ):
            raise ValueError("Holdout photograph missing, expired, changed or not independent")
        seen_photos.add(p.sha256)
        subject = person(p.member_id, "contributor", p.consent_id)
        photo_commitment.append(
            (
                str(p.id),
                str(subject),
                p.sha256,
                p.artifact_sha256,
                str(p.consent_id),
                p.pose,
                p.lighting,
            )
        )
        raters: set[UUID] = set()
        values = []
        for vote in votes:
            rater = person(vote.member_id, "rater", vote.consent_id)
            if (
                rater == subject
                or rater in raters
                or vote.score is None
                or not 1 <= vote.score <= 5
                or vote.repeat
                or vote.status != "SAVED"
            ):
                raise ValueError("Holdout independent primary rating unavailable")
            raters.add(rater)
            values.append(vote.score)
            rating_commitment.append(
                (str(vote.id), str(vote.photo_id), str(rater), vote.score, str(vote.consent_id))
            )
        if len(raters) < min_raters(data.settings, study):
            raise ValueError("Holdout rating floor")
        entries.append(
            Entry(
                p.artifact_id,
                p.sha256,
                p.artifact_sha256,
                subject,
                math.fsum(values) / len(values),
                len(values),
                aware(p.expires_at),
            )
        )
    # Keep byte-for-byte parity with Studies.action("seal") on this schema.
    commitment = {
        "study": str(study.id),
        "revision": study.revision,
        "photos": photo_commitment,
        "ratings": rating_commitment,
    }
    if hashlib.sha256(json.dumps(commitment, sort_keys=True).encode()).hexdigest() != seal:
        raise ValueError("Live holdout no longer matches its exact seal")
    if len({e.subject for e in entries}) < (
        FIXTURE_MIN_SUBJECTS if study.fixture_only else REAL_MIN_SUBJECTS
    ):
        raise ValueError("Holdout subject floor")
    return Snapshot(
        study.id,
        study.fixture_only,
        seal,
        study.revision,
        aware(registered.created_at),
        until,
        actor,
        tuple(entries),
    )


def checked_candidate(
    plan: Plan, candidate: Path, snapshot: Snapshot, settings: Settings
) -> tuple[NativeHead, Manifest]:
    # This is evaluation of a pinned development candidate, deliberately not the
    # consumer engine loader or a release-gate override on a serving path.
    if not candidate.resolve().is_relative_to(settings.private_model_root.resolve()):
        raise ValueError("Evaluation candidate must stay in private model storage")
    if candidate.is_symlink():
        raise ValueError("Invalid candidate directory")
    head, item = load(candidate, plan.candidate_manifest_sha256, require_release=False)
    created = datetime.fromisoformat(item.created_at)
    if (
        created.tzinfo is None
        or created > snapshot.registered_at
        or item.encoder != plan.encoder
        or item.native_scale != (1, 5)
        or item.collection_sha256 != plan.development_collection_sha256
        or item.collection.synthetic != snapshot.fixture
        or (not snapshot.fixture and item.encoder != DINOV2)
    ):
        raise ValueError("Candidate does not match the preregistered development artifact")
    EngineRegistry.check_policy(
        EngineMetadata(
            slug="auvylen-heldout-evaluation",
            display_name="Auvylen sealed holdout evaluator",
            version=plan.candidate_manifest_sha256,
            licensing_status="Private research evaluation only",
            provenance="Preregistered pinned native ridge head and encoder",
            commercial_allowed=False,
            research_allowed=True,
            production_enabled=False,
            synthetic=snapshot.fixture,
        ),
        production=False,
        purpose="research",
    )
    return head, item


def read_payload(store: PrivateArtifactStore, study_id: UUID, entry: Entry) -> bytes:
    if entry.expires_at <= now():
        raise ValueError("Holdout photograph expired")
    raw = store.read(study_id, entry.artifact_id)
    if not raw or hashlib.sha256(raw).hexdigest() != entry.byte_sha256:
        raise ValueError("Holdout photograph integrity failure")
    return raw


def aggregate(snapshot: Snapshot, predicted: Array, plan: Plan) -> dict[str, Any]:
    y = np.asarray([e.label for e in snapshot.entries], dtype=np.float64)
    if predicted.shape != y.shape or not np.isfinite(predicted).all():
        raise ValueError("Invalid holdout predictions")
    error = np.abs(predicted - y)
    subjects = np.asarray([str(e.subject) for e in snapshot.entries])
    unique = set(subjects)
    return {
        "protocol": FORMAT,
        "fixture_only": snapshot.fixture,
        "photos": len(y),
        "subjects": len(unique),
        "primary_ratings": sum(e.ratings for e in snapshot.entries),
        "validation": metrics(predicted, y),
        "subject_macro_mae": float(np.mean([error[subjects == s].mean() for s in sorted(unique)])),
        "development_mean_baseline": metrics(np.full(len(y), plan.training_mean), y),
        "development_median_baseline": metrics(np.full(len(y), plan.training_median), y),
        "holdout_seal_sha256": snapshot.seal,
        "source_revision": snapshot.revision,
        "candidate_manifest_sha256": plan.candidate_manifest_sha256,
        "independent_holdout_evaluated": not snapshot.fixture,
        "synthetic_rehearsal": snapshot.fixture,
        "s1_sample_floor_met": (
            not snapshot.fixture
            and len(unique) >= 200
            and all(e.ratings >= 30 for e in snapshot.entries)
        ),
        "permission_evidence_verified_by_code": False,
        "commercial_clearance": False,
        "release_eligible": False,
        "consumer_enabled": False,
        "checkpoint_written": False,
        "individual_results_written": False,
    }


def run(
    data: Studies,
    plan: Plan,
    pin: str,
    seal: str,
    candidate: Path,
    *,
    fixture: bool,
    preflight: bool = False,
) -> dict[str, Any]:
    # Lock the study for each short transaction; do not hold it during inference.
    def checked(session: Session) -> tuple[Study, Snapshot]:
        study = data.study(session, plan.study_id)
        result = check_snapshot(data, session, study, plan, pin, seal)
        if result.fixture != fixture:
            raise ValueError("Explicit evaluation mode does not match the holdout")
        return study, result

    with data.sessions.begin() as session:
        study, snapshot = checked(session)
        if completed := records(session, study, COMPLETED):
            # Repeat requests retrieve only the identical historical aggregate;
            # never rerun predictions or permit a different model on this seal.
            if (
                completed.details.get("plan_sha256") != pin
                or completed.details.get("seal_sha256") != seal
                or completed.actor_ref != snapshot.actor_ref
            ):
                raise ValueError("Holdout was already evaluated")
            result = completed.details.get("report")
            if not isinstance(result, dict):
                raise ValueError("Invalid completed aggregate")
            return dict(result)
        if records(session, study, STARTED):
            raise ValueError("An evaluation attempt was already claimed")

    head, _ = checked_candidate(plan, candidate, snapshot, data.settings)
    extractor = create_extractor(plan.encoder, data.settings.private_model_root / "pretrained")
    store = PrivateArtifactStore(data.settings.private_upload_root / "study-holdout")
    # A no-inference preflight checks actual stored artifacts and decoded duplicates.
    # Do it before the one-shot claim so ordinary setup failures can be corrected.
    seen = set(plan.development_photo_fingerprints)
    for batch in batched(snapshot.entries, BATCH):
        with data.sessions.begin() as session:
            _, current = checked(session)
            if current != snapshot:
                raise ValueError("Holdout changed during preflight")
        for entry in batch:
            digest = decoded_digest(read_payload(store, snapshot.study_id, entry))
            if digest in seen:
                raise ValueError("Duplicate decoded holdout portrait")
            seen.add(digest)
    if preflight:
        with data.sessions.begin() as session:
            _, current = checked(session)
            if current != snapshot:
                raise ValueError("Holdout changed during preflight")
        return {
            "status": "ready_for_fixed_aggregate",
            "fixture_only": snapshot.fixture,
            "photos": len(snapshot.entries),
            "subjects": len({e.subject for e in snapshot.entries}),
            "primary_ratings": sum(e.ratings for e in snapshot.entries),
            "release_eligible": False,
            "individual_results_written": False,
        }

    with data.sessions.begin() as session:
        study, current = checked(session)
        if current != snapshot or records(session, study, STARTED):
            raise ValueError("Holdout changed or already claimed")
        session.add(
            StudyAudit(
                study_id=study.id,
                actor_ref=snapshot.actor_ref,
                action=STARTED,
                details={"plan_sha256": pin, "seal_sha256": seal},
            )
        )

    all_predictions: list[float] = []
    for batch in batched(snapshot.entries, BATCH):
        with data.sessions.begin() as session:
            _, current = checked(session)
            if current != snapshot:
                raise ValueError("Holdout changed during evaluation")
        payloads = [read_payload(store, snapshot.study_id, entry) for entry in batch]
        x = np.asarray(extractor.extract_batch(payloads), dtype=np.float64)
        payloads.clear()
        values = head.predict(x)
        if len(values) != len(batch):
            raise ValueError("Invalid holdout prediction count")
        all_predictions.extend(float(v) for v in values)

    report = aggregate(snapshot, np.asarray(all_predictions, dtype=np.float64), plan)
    report["plan_sha256"] = pin
    # Audit and final live seal check are atomic with respect to study mutations.
    with data.sessions.begin() as session:
        study, current = checked(session)
        attempt = records(session, study, STARTED)
        if (
            current != snapshot
            or records(session, study, COMPLETED)
            or attempt is None
            or attempt.actor_ref != snapshot.actor_ref
            or attempt.details != {"plan_sha256": pin, "seal_sha256": seal}
        ):
            raise ValueError("Holdout changed before report publication")
        session.add(
            StudyAudit(
                study_id=study.id,
                actor_ref=snapshot.actor_ref,
                action=COMPLETED,
                details={"plan_sha256": pin, "seal_sha256": seal, "report": report},
            )
        )
    with data.sessions.begin() as session:
        _, current = checked(session)
        if current != snapshot:
            raise ValueError("Holdout changed before returning report")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan-sha256", required=True)
    parser.add_argument("--seal-sha256", required=True)
    parser.add_argument("--candidate-dir", required=True, type=Path)
    parser.add_argument("--mode", required=True, choices=("fixture", "real"))
    parser.add_argument("--preflight-only", action="store_true")
    args = parser.parse_args()
    engine = None
    try:
        plan = parse_plan(sys.stdin.buffer.read(MAX_PLAN_BYTES + 1), args.plan_sha256)
        settings = Settings()
        engine = build_engine(settings)
        data = Studies(sessionmaker(engine, expire_on_commit=False), settings)
        result = run(
            data,
            plan,
            args.plan_sha256,
            args.seal_sha256,
            args.candidate_dir,
            fixture=args.mode == "fixture",
            preflight=args.preflight_only,
        )
        print(json.dumps(result, sort_keys=True, allow_nan=False))
        return 0
    except (
        DomainError,
        OSError,
        ImportError,
        KeyError,
        TypeError,
        ValueError,
        RuntimeError,
        SQLAlchemyError,
        Image.DecompressionBombError,
    ) as exc:
        print(f"Holdout evaluation refused: {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
