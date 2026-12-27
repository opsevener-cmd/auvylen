"""V1.2 authorization after scheduled source expiry. No scoring or source mutations."""

from typing import Annotated
from uuid import UUID

from aevyra_inference.photo_ridge import VISION_SHA256
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from aevyra_api.config import Settings
from aevyra_api.entitlements import is_owner
from aevyra_api.credits.models import User
from aevyra_api.studies.migration_preflight import binding, find_study, members, receipts
from aevyra_api.studies.models import Study, StudyAudit
from aevyra_api.studies.v11_seal import Digest, RetainedGrant, Sealed, digest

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
    # Include all eligible roles and receipt associations. Even unrelated changes
    # fail closed. The digest survives scheduled photo and score deletion.
    if study.partition != "development" or not study.fixture_only or not is_owner(
        session.get(User, study.owner_id)
    ):
        raise ValueError("Development provenance unavailable")
    roster = members(session, study)
    accepted = receipts(session, study)
    if not roster or not accepted:
        raise ValueError("Development membership evidence unavailable")
    roles = sorted(
        binding(m.id, m.person_id, m.role, m.consent_id, m.verification_reference)
        for m in roster.values()
    )
    return binding(study.id, study.owner_id, roles, sorted(binding(*row) for row in accepted))


def check_revisions(session: Session, study: Study, base: int) -> None:
    if study.revision < base:
        raise ValueError("Study revision rolled back")
    if study.revision == base:
        return
    rows = session.scalars(
        select(StudyAudit).where(
            StudyAudit.study_id == study.id,
            StudyAudit.actor_ref == "system",
            StudyAudit.action == "study.automatic_retention",
        )
    )
    marked: set[int] = set()
    for row in rows:
        rev = row.details.get("revision")
        if type(rev) is not int or rev in marked or rev > study.revision:
            raise ValueError("Invalid automatic expiry history")
        marked.add(rev)
    if sum(rev > base for rev in marked) != study.revision - base:
        raise ValueError("Non-retention revision or missing expiry history")


def check_retained(engine: Engine, settings: Settings, raw: bytes, grant: RetainedGrant) -> None:
    summary = Summary.model_validate_json(raw)
    if (
        digest(raw) != grant.review_sha256
        or grant.clip_vision_sha256 != VISION_SHA256
        or summary.minimum_raters != settings.study_export_min_raters
        or sorted(set(summary.fingerprints)) != summary.fingerprints
    ):
        raise ValueError("Invalid retained development binding")
    with Session(engine, autoflush=False) as session, session.begin():
        session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        study = find_study(session, "Test1")
        if study.id != summary.study_id or eligibility(session, study) != summary.eligibility_sha256:
            raise ValueError("Development eligibility changed")
        check_revisions(session, study, grant.source_revision)


def retained_constants(item: Sealed) -> tuple[set[str], float, float]:
    if not isinstance(item.grant, RetainedGrant) or digest(item.review) != item.grant.review_sha256:
        raise ValueError("Missing retained development binding")
    info = Summary.model_validate_json(item.review)
    return set(info.fingerprints), info.mean, info.median
