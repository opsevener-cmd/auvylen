"""Authenticated custody approvals for an aggregate-only sealed holdout evaluation."""

from datetime import timedelta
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
from aevyra_api.studies.models import Photo, Study, StudyAudit
from aevyra_api.studies.service import UNFILLED_PLACEHOLDER, Studies

REGISTERED = "study.holdout_evaluation_plan"
APPROVED = "study.holdout_evaluation_approved"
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


def authorize(
    data: Studies, user_id: UUID, study_id: UUID, token: str, body: HoldoutApproval
) -> None:
    with data.sessions.begin() as session:
        study = data.study(session, study_id)
        authenticated_custody(data, session, study, user_id, token)
        plan = records(session, study, REGISTERED)
        consent = data.consent(session, study.id)
        if (
            study.status != "SEALED"
            or study.sealed_at is None
            or study.seal_sha256 != body.seal_sha256
            or consent.sha256 != body.consent_sha256
            or plan is None
            or plan.details.get("plan_sha256") != body.plan_sha256
            or plan.details.get("candidate_manifest_sha256") != body.candidate_manifest_sha256
            or aware(plan.created_at) >= aware(study.sealed_at)
            or records(session, study, STARTED) is not None
        ):
            raise DomainError("holdout_evaluation_not_committed", 409)
        current = now()
        rows = eligible(session, study, min_raters=min_raters(data.settings, study))
        if (
            not rows
            or len(rows) > MAX_PHOTOS
            or len({p.member_id for p, _ in rows})
            < (FIXTURE_MIN_SUBJECTS if study.fixture_only else REAL_MIN_SUBJECTS)
            or not current < body.valid_until <= current + timedelta(hours=24)
            or body.valid_until > min(aware(p.expires_at) for p, _ in rows)
        ):
            raise DomainError("holdout_evaluation_expiry_or_size", 409)
        for ref in (body.consent_review_reference, body.independence_review_reference):
            if UNFILLED_PLACEHOLDER.search(ref) or any(ord(c) < 32 for c in ref):
                raise DomainError("holdout_review_reference_invalid", 422)
        details = body.model_dump(mode="json", exclude={"idempotency_key"})
        immutable_save(data, session, study, user_id, APPROVED, body.idempotency_key, details)
