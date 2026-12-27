"""Independent V1.2 authorization that survives scheduled source expiry, and nothing else.

Automatic expiry is recorded per study revision by ``Studies.purge``. Any other revision, or
any change to who consented and is verified, ends the retained artifact. Every retention
period is one append-only authorization event and at most one terminal event, so a revoked
permission stays revoked even if the sealed bytes were restored. No scoring here, and no
change to source photos, ratings or their expiry.
"""

from datetime import datetime
from typing import Annotated
from uuid import NAMESPACE_URL, UUID, uuid5

from aevyra_inference.photo_ridge import VISION_SHA256
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from aevyra_api.commercial.models import now
from aevyra_api.config import Settings
from aevyra_api.credits.models import User
from aevyra_api.entitlements import is_owner
from aevyra_api.studies.migration_preflight import binding, members, receipts
from aevyra_api.studies.models import Study, StudyAudit
from aevyra_api.studies.service import AUTOMATIC_RETENTION
from aevyra_api.studies.v11_seal import Digest, RetainedGrant, Sealed, digest

AUTHORIZED = "study.derived_retention_authorized"
ENDED = "study.derived_retention_ended"
Score = Annotated[float, Field(ge=1, le=5, allow_inf_nan=False)]


class Summary(BaseModel):
    """No source image, individual vote, account roster or per-subject evidence."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    study_id: UUID
    minimum_raters: int = Field(ge=3, le=30)
    eligibility_sha256: Digest
    fingerprints: list[Digest] = Field(min_length=60, max_length=900)
    mean: Score
    median: Score


def eligibility(session: Session, study: Study) -> str:
    """Digest of every verified participant and their accepted consent; survives photo expiry.

    Withdrawal, account erasure or disabling, and revoked verification all change it.
    An unverified newcomer does not: they cannot have contributed, and enrollment is open.
    """
    if (
        study.partition != "development"
        or not study.fixture_only
        or not is_owner(session.get(User, study.owner_id))
    ):
        raise ValueError("Development provenance unavailable")
    roster = members(session, study)
    accepted = [row for row in receipts(session, study) if row[0] in roster]
    if not roster or not accepted:
        raise ValueError("Development membership evidence unavailable")
    roles = sorted(
        binding(m.id, m.person_id, m.role, m.consent_id, m.verification_reference)
        for m in roster.values()
    )
    return binding(study.id, study.owner_id, roles, sorted(binding(*row) for row in accepted))


def check_revisions(session: Session, study: Study, base: int) -> None:
    """Every revision after ``base`` must be a recorded automatic expiry."""
    if study.revision < base:
        raise ValueError("Study revision rolled back")
    if study.revision == base:
        return
    marked: set[int] = set()
    for row in session.scalars(
        select(StudyAudit).where(
            StudyAudit.study_id == study.id,
            StudyAudit.actor_ref == "system",
            StudyAudit.action == AUTOMATIC_RETENTION,
        )
    ):
        revision = row.details.get("revision")
        if type(revision) is not int or revision in marked or revision > study.revision:
            raise ValueError("Invalid automatic expiry history")
        marked.add(revision)
    if sum(revision > base for revision in marked) != study.revision - base:
        raise ValueError("Non-retention revision or missing expiry history")


def ended_key(authorization_id: UUID) -> str:
    return str(uuid5(NAMESPACE_URL, f"auvylen:derived-retention-ended:{authorization_id}"))


def terms(grant: RetainedGrant, summary: Summary) -> dict[str, object]:
    """Exact authorized terms. Digests and dates only; evidence references stay private."""
    return {
        "candidate_sha256": grant.candidate_sha256,
        "summary_sha256": grant.review_sha256,
        "prior_seal_sha256": grant.prior_seal_sha256,
        "permission_register_sha256": grant.permission_register_sha256,
        "eligibility_sha256": summary.eligibility_sha256,
        "source_revision": grant.source_revision,
        "valid_until": grant.valid_until.isoformat(),
        "permission_until": grant.permission_until.isoformat(),
    }


def parse_summary(settings: Settings, raw: bytes, grant: RetainedGrant) -> Summary:
    summary = Summary.model_validate_json(raw)
    if (
        digest(raw) != grant.review_sha256
        or grant.clip_vision_sha256 != VISION_SHA256
        or summary.minimum_raters != settings.study_export_min_raters
        or sorted(set(summary.fingerprints)) != summary.fingerprints
    ):
        raise ValueError("Invalid retained development binding")
    return summary


def lock_study(session: Session, study_id: UUID) -> Study:
    study = session.scalar(select(Study).where(Study.id == study_id).with_for_update())
    if study is None:
        raise ValueError("Development study missing")
    return study


def authorize(engine: Engine, settings: Settings, raw: bytes, grant: RetainedGrant) -> None:
    """Commit the single-use authorization. The study must not have moved since review."""
    summary = parse_summary(settings, raw, grant)
    with Session(engine) as session, session.begin():
        study = lock_study(session, summary.study_id)
        if (
            study.revision != grant.source_revision
            or eligibility(session, study) != summary.eligibility_sha256
        ):
            raise ValueError("Development source changed since review")
        key = str(grant.authorization_id)
        if session.scalar(select(StudyAudit.id).where(StudyAudit.request_key == key)):
            raise ValueError("Retention authorization already used")
        session.add(
            StudyAudit(
                study_id=study.id,
                actor_ref="operator",
                action=AUTHORIZED,
                request_key=key,
                details=terms(grant, summary),
            )
        )


def check_retained(engine: Engine, settings: Settings, raw: bytes, grant: RetainedGrant) -> None:
    summary = parse_summary(settings, raw, grant)
    with Session(engine, autoflush=False) as session, session.begin():
        if engine.dialect.name == "postgresql":
            session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        study = session.get(Study, summary.study_id)
        if study is None or eligibility(session, study) != summary.eligibility_sha256:
            raise ValueError("Development eligibility changed")
        check_revisions(session, study, grant.source_revision)
        event = session.scalar(
            select(StudyAudit).where(
                StudyAudit.study_id == study.id,
                StudyAudit.action == AUTHORIZED,
                StudyAudit.request_key == str(grant.authorization_id),
            )
        )
        if event is None or event.details != terms(grant, summary):
            raise ValueError("Retention was never authorized on these terms")
        if session.scalar(
            select(StudyAudit.id).where(StudyAudit.request_key == ended_key(grant.authorization_id))
        ):
            raise ValueError("Retention authorization has ended")


def end_reason(session: Session, study: Study, event: StudyAudit) -> str:
    """Why a retained artifact is gone, from durable records. Withdrawal outranks expiry."""
    try:
        eligible = eligibility(session, study) == event.details["eligibility_sha256"]
    except ValueError:
        eligible = False
    if not eligible:
        withdrawn = session.scalar(
            select(StudyAudit.id)
            .where(
                StudyAudit.study_id == study.id,
                StudyAudit.action == "study.withdraw",
                StudyAudit.created_at >= event.created_at,
            )
            .limit(1)
        )
        return "withdrawal" if withdrawn else "eligibility_changed"
    try:
        check_revisions(session, study, int(str(event.details["source_revision"])))
    except ValueError:
        return "source_changed"
    if datetime.fromisoformat(str(event.details["valid_until"])) <= now():
        return "authorization_expired"
    return "artifact_unavailable"


def end(engine: Engine, *, keep: UUID | None = None, reason: str | None = None) -> int:
    """Append one terminal event for every open authorization except ``keep``."""
    count = 0
    with Session(engine) as session, session.begin():
        events = session.scalars(select(StudyAudit).where(StudyAudit.action == AUTHORIZED)).all()
        for event in events:
            authorization = UUID(str(event.request_key))
            if authorization == keep:
                continue
            key = ended_key(authorization)
            finished = select(StudyAudit.id).where(StudyAudit.request_key == key)
            if session.scalar(finished):
                continue
            study = lock_study(session, event.study_id)
            if session.scalar(finished):  # The worker and an operator may race; one row wins.
                continue
            session.add(
                StudyAudit(
                    study_id=study.id,
                    actor_ref="system" if reason is None else "operator",
                    action=ENDED,
                    request_key=key,
                    details={
                        "authorization_id": str(authorization),
                        "reason": reason or end_reason(session, study, event),
                    },
                )
            )
            count += 1
    return count


def retained_constants(item: Sealed) -> tuple[set[str], float, float]:
    if not isinstance(item.grant, RetainedGrant) or digest(item.review) != item.grant.review_sha256:
        raise ValueError("Missing retained development binding")
    info = Summary.model_validate_json(item.review)
    return set(info.fingerprints), info.mean, info.median
