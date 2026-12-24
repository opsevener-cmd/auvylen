"""Authenticated custody approvals for an aggregate-only sealed holdout evaluation."""

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from aevyra_contracts.holdout import HoldoutApproval, HoldoutPlanPin
from aevyra_contracts.studies import (
    HOLDOUT_MAX_PORTRAITS,
    HOLDOUT_MIN_RATERS,
    HOLDOUT_TARGET_SUBJECTS,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from aevyra_api.commercial.models import now
from aevyra_api.commercial.state import DomainError
from aevyra_api.config import Settings
from aevyra_api.credits.codes import aware
from aevyra_api.credits.models import User
from aevyra_api.studies.exports import eligible
from aevyra_api.studies.models import (
    ConsentVersion,
    Member,
    Person,
    Photo,
    Receipt,
    Study,
    StudyAudit,
)
from aevyra_api.studies.service import UNFILLED_PLACEHOLDER, Studies

REGISTERED = "study.holdout_evaluation_plan"
APPROVED = "study.holdout_evaluation_approved"
RENEWED = "study.holdout_evaluation_renewed"
STARTED = "study.holdout_evaluation_started"
COMPLETED = "study.holdout_evaluation_completed"
FIXTURE_MIN_SUBJECTS = 5
# Shared with collection, so that a holdout which can be sealed can also be evaluated.
REAL_MIN_SUBJECTS = HOLDOUT_TARGET_SUBJECTS
MAX_PHOTOS = HOLDOUT_MAX_PORTRAITS


def records(session: Session, study: Study, action: str) -> StudyAudit | None:
    rows = list(
        session.scalars(
            select(StudyAudit)
            .where(StudyAudit.study_id == study.id, StudyAudit.action == action)
            .limit(2)
        )
    )
    if len(rows) > 1:
        raise DomainError("holdout_evaluation_conflict", 409)
    return rows[0] if rows else None


def current_approval(session: Session, study: Study) -> StudyAudit | None:
    original = records(session, study, APPROVED)
    if original is None:
        return None
    return (
        session.scalar(
            select(StudyAudit)
            .where(StudyAudit.study_id == study.id, StudyAudit.action == RENEWED)
            .order_by(StudyAudit.created_at.desc(), StudyAudit.id.desc())
            .limit(1)
        )
        or original
    )


def gate(settings: Settings, study: Study) -> None:
    if (
        not settings.research_mode
        or not settings.study_collection_enabled
        or settings.public_pilot
        or study.partition != "holdout"
    ):
        raise DomainError("holdout_evaluation_unavailable", 403)
    if study.fixture_only and settings.api_environment not in {"development", "test"}:
        raise DomainError("holdout_fixture_evaluation_local_only", 403)
    if not study.fixture_only and (
        not settings.study_real_collection_enabled
        or not settings.study_holdout_real_evaluation_enabled
        or not (settings.study_holdout_evaluation_review_reference or "").strip()
    ):
        raise DomainError("holdout_real_evaluation_disabled", 403)


def min_raters(settings: Settings, study: Study) -> int:
    # The same floor that collection progress and sealing use.
    minimum = settings.study_export_min_raters
    return minimum if study.fixture_only else max(minimum, HOLDOUT_MIN_RATERS)


def custody(data: Studies, session: Session, study: Study) -> User:
    user = session.get(User, study.custodian_id) if study.custodian_id else None
    if (
        user is None
        or user.disabled_at is not None
        or user.erased_at is not None
        or not data.manages(session, study, user)
    ):
        raise DomainError("study_custody_required", 403)
    return user


def authenticated_custody(
    data: Studies, session: Session, study: Study, user_id: UUID, token: str
) -> None:
    gate(data.settings, study)
    user = custody(data, session, study)
    if user.id != user_id:
        raise DomainError("study_custody_required", 403)
    data.fresh(session, user, token)


def immutable_save(
    data: Studies,
    session: Session,
    study: Study,
    user_id: UUID,
    action: str,
    key: UUID,
    details: dict[str, object],
) -> None:
    existing = records(session, study, action)
    if existing is not None:
        if (
            existing.request_key == str(key)
            and existing.actor_ref == data.actor_ref(study.id, user_id)
            and existing.details == details
        ):
            return
        raise DomainError("holdout_evaluation_already_committed", 409)
    if session.scalar(select(StudyAudit.id).where(StudyAudit.request_key == str(key))):
        raise DomainError("study_request_conflict", 409)
    data.log(session, user_id, study.id, action, details, key)


def preregister(
    data: Studies, user_id: UUID, study_id: UUID, token: str, body: HoldoutPlanPin
) -> None:
    with data.sessions.begin() as session:
        study = data.study(session, study_id)
        authenticated_custody(data, session, study, user_id, token)
        if (
            study.status not in {"DRAFT", "PAUSED", "OPEN"}
            or study.sealed_at is not None
            or session.scalar(select(Photo.id).where(Photo.study_id == study.id).limit(1))
            or session.scalar(
                select(StudyAudit.id)
                .where(
                    StudyAudit.study_id == study.id,
                    StudyAudit.action == "study.photo_submitted",
                )
                .limit(1)
            )
        ):
            raise DomainError("holdout_plan_must_precede_photos", 409)
        details: dict[str, object] = {
            "plan_sha256": body.plan_sha256,
            "candidate_manifest_sha256": body.candidate_manifest_sha256,
        }
        immutable_save(data, session, study, user_id, REGISTERED, body.idempotency_key, details)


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


def live_entries(
    data: Studies,
    session: Session,
    study: Study,
    consent: ConsentVersion,
    registered_at: datetime,
    until: datetime,
    seal: str,
) -> tuple[Entry, ...]:
    """Verify live records match the sealed commitments before authorizing or evaluating."""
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
            or p.sha256 in seen_photos
            or aware(p.created_at) < registered_at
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
    return tuple(entries)


def authorize(
    data: Studies,
    user_id: UUID,
    study_id: UUID,
    token: str,
    body: HoldoutApproval,
    *,
    renew: bool = False,
) -> None:
    with data.sessions.begin() as session:
        study = data.study(session, study_id)
        authenticated_custody(data, session, study, user_id, token)
        actor = data.actor_ref(study.id, user_id)
        plan = records(session, study, REGISTERED)
        consent = data.consent(session, study.id)
        if (
            study.status != "SEALED"
            or study.sealed_at is None
            or study.seal_sha256 != body.seal_sha256
            or consent.sha256 != body.consent_sha256
            or plan is None
            or plan.actor_ref != actor
            or plan.details.get("plan_sha256") != body.plan_sha256
            or plan.details.get("candidate_manifest_sha256") != body.candidate_manifest_sha256
            or aware(plan.created_at) >= aware(study.sealed_at)
            or records(session, study, STARTED) is not None
            or records(session, study, COMPLETED) is not None
        ):
            raise DomainError("holdout_evaluation_not_committed", 409)
        current = now()
        if not current < body.valid_until <= current + timedelta(hours=24):
            raise DomainError("holdout_evaluation_expiry_or_size", 409)
        for ref in (body.consent_review_reference, body.independence_review_reference):
            if UNFILLED_PLACEHOLDER.search(ref) or any(ord(c) < 32 for c in ref):
                raise DomainError("holdout_review_reference_invalid", 422)
        details = body.model_dump(mode="json", exclude={"idempotency_key"})
        try:
            live_entries(
                data,
                session,
                study,
                consent,
                aware(plan.created_at),
                body.valid_until,
                body.seal_sha256,
            )
        except ValueError as exc:
            raise DomainError("holdout_evaluation_seal_or_retention_changed", 409) from exc
        if not renew:
            immutable_save(data, session, study, user_id, APPROVED, body.idempotency_key, details)
            return

        previous = current_approval(session, study)
        if (
            previous is None
            or previous.actor_ref != actor
            or any(
                previous.details.get(field) != details[field]
                for field in (
                    "plan_sha256",
                    "candidate_manifest_sha256",
                    "seal_sha256",
                    "consent_sha256",
                    "reviewed_evaluation_only",
                )
            )
        ):
            raise DomainError("holdout_evaluation_approval_mismatch", 409)
        if previous.action == RENEWED and previous.request_key == str(body.idempotency_key):
            if details == {
                k: v for k, v in previous.details.items() if k != "previous_approval_id"
            }:
                return
            raise DomainError("study_request_conflict", 409)
        if datetime.fromisoformat(str(previous.details["valid_until"])) > current:
            raise DomainError("holdout_evaluation_approval_still_valid", 409)
        if session.scalar(
            select(StudyAudit.id).where(StudyAudit.request_key == str(body.idempotency_key))
        ):
            raise DomainError("study_request_conflict", 409)
        details["previous_approval_id"] = str(previous.id)
        data.log(session, user_id, study.id, RENEWED, details, body.idempotency_key)
