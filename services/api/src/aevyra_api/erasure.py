"""Account erasure: delete a standard account's usage records, keep append-only evidence.

What is removed, in one transaction:

- identity: the login identifier and password hash are replaced, every session is revoked
  and the account can never sign in again (``erased_at`` is set);
- Credits: any remaining balance is forfeited by a compensating ``ACCOUNT_ERASURE`` ledger
  entry, so the wallet ends at zero without editing history;
- test records: photo-check results and consents, aesthetic analyses (their private images
  are removed by the existing retention purge), Credit analysis results, research grants,
  and research job payloads/results (unreferenced jobs are deleted).

What is kept:

- photos the person uploaded voluntarily (Phase 7A study submissions and Phase 4B
  preference images, with their ratings and personal models) are only deleted when the
  account holder agrees, by passing ``delete_photos``. An Owner cannot agree on their behalf.
  Kept photos still follow their existing retention expiry;
- append-only Credit transactions, redemptions, admin audit, free-analysis grants and study
  consent evidence. Database triggers forbid deleting them; they stay attached to the
  pseudonymous tombstone row, which no longer holds a name or credential.
"""

from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import JsonValue
from sqlalchemy import CursorResult, Delete, delete, select
from sqlalchemy.orm import Session, sessionmaker

from aevyra_api.accounts import DUMMY_HASH
from aevyra_api.admin_models import AdminAudit, FreeAnalysisGrant
from aevyra_api.aesthetic.models import AestheticAnalysis
from aevyra_api.commercial.models import Analysis, AnalysisResult, now
from aevyra_api.commercial.state import DomainError
from aevyra_api.config import Settings
from aevyra_api.credits.ledger import append_credit, lock_wallet
from aevyra_api.credits.models import AccountSession, User
from aevyra_api.photo_check.models import PhotoCheckAnalysis, PhotoCheckConsent
from aevyra_api.preferences.models import PreferenceDataset, PreferenceProject
from aevyra_api.preferences.training_models import CustomModel
from aevyra_api.research.models import ResearchAccess, ResearchJob
from aevyra_api.studies.models import Member, Person

ERASED_PREFIX = "deleted:"  # ':' is never accepted by registration, so no collision.
ACTION = "account.erase"


def removed(session: Session, statement: Delete) -> int:
    result = session.execute(statement)
    assert isinstance(result, CursorResult)
    return result.rowcount


def tombstone_identifier(public_user_id: str) -> str:
    return ERASED_PREFIX + public_user_id


def lock_erasable(session: Session, *, user_id: UUID | None = None, public_id: str = "") -> User:
    query = select(User).with_for_update()
    query = (
        query.where(User.id == user_id)
        if user_id
        else query.where(User.public_user_id == public_id)
    )
    user = session.scalar(query)
    if user is None:
        raise DomainError("User not found", 404)
    if user.role != "user":
        raise DomainError("The Owner account cannot be deleted", 403)
    if user.erased_at is not None:
        raise DomainError("Account has already been deleted", 409)
    return user


def erase_in_session(
    session: Session, user: User, *, delete_photos: bool = False
) -> dict[str, JsonValue]:
    """Caller holds the user row lock (``lock_erasable``) and commits the transaction."""
    counts: dict[str, JsonValue] = {}

    counts["sessions"] = removed(
        session, delete(AccountSession).where(AccountSession.user_id == user.id)
    )
    session.execute(delete(ResearchAccess).where(ResearchAccess.user_id == user.id))

    # Photo checks never store photos; results, cost rows and consents are usage records.
    # Global spend lives in photo_check_budget_days and is unaffected.
    counts["photo_checks"] = removed(
        session, delete(PhotoCheckAnalysis).where(PhotoCheckAnalysis.user_id == user.id)
    )
    session.execute(delete(PhotoCheckConsent).where(PhotoCheckConsent.user_id == user.id))

    # Aesthetic analyses: mark deleted; the worker's retention purge removes the private
    # image file and the row (file first, then reference), exactly as for a user deletion.
    aesthetic_jobs: set[UUID] = set()
    aesthetic = 0
    for row in session.scalars(
        select(AestheticAnalysis).where(AestheticAnalysis.user_id == user.id).with_for_update()
    ):
        aesthetic_jobs.add(row.job_id)
        if row.deleted_at is None:
            row.deleted_at = now()
            aesthetic += 1
    counts["aesthetic_analyses"] = aesthetic

    # Credit analyses: results are test records. Analyses with an immutable free grant
    # must stay (FK), everything else is removed.
    owned = select(Analysis.id).where(Analysis.user_id == user.id)
    counts["analysis_results"] = removed(
        session, delete(AnalysisResult).where(AnalysisResult.analysis_id.in_(owned))
    )
    counts["analyses"] = removed(
        session,
        delete(Analysis).where(
            Analysis.user_id == user.id,
            Analysis.id.not_in(select(FreeAnalysisGrant.analysis_id)),
        ),
    )

    models = list(
        session.scalars(select(CustomModel).where(CustomModel.user_id == user.id).with_for_update())
    )
    if delete_photos:
        # The account holder agreed: soft-delete so existing purges remove files first.
        datasets = 0
        for dataset in session.scalars(
            select(PreferenceDataset)
            .join(PreferenceProject)
            .where(PreferenceProject.user_id == user.id, PreferenceDataset.deleted_at.is_(None))
            .with_for_update()
        ):
            dataset.deleted_at = now()
            datasets += 1
        counts["preference_datasets_deleted"] = datasets
        for model in models:
            model.state = "DELETED"
        counts["personal_models_deleted"] = len(models)
    referenced = aesthetic_jobs | {m.training_job_id for m in models}

    # Research jobs: fence live work, scrub payloads/results, drop unreferenced rows.
    jobs = 0
    for job in session.scalars(
        select(ResearchJob).where(ResearchJob.user_id == user.id).with_for_update()
    ):
        jobs += 1
        if job.status in {"QUEUED", "RUNNING"}:
            job.status, job.phase = "FAILED", "Cancelled"
            job.failure_reason = "Account deleted"
            job.completed_at = now()
        job.lease_token = job.lease_until = None
        job.result = None
        if job.id in referenced:
            # A kept personal model reads its training payload; only scrub when deleted.
            if delete_photos or job.id in aesthetic_jobs:
                job.payload = None
        else:
            session.delete(job)
    counts["research_jobs"] = jobs

    # Credits: forfeit the remaining balance with a compensating, idempotent entry.
    wallet = lock_wallet(session, user.id)
    forfeited = wallet.cached_balance
    if forfeited > 0:
        append_credit(
            session,
            wallet,
            amount=-forfeited,
            kind="ACCOUNT_ERASURE",
            reference_type="account_erasure",
            reference_id=user.public_user_id,
            key="erasure:" + user.public_user_id,
        )
    counts["credits_forfeited"] = forfeited

    # Identity last: the tombstone keeps only the pseudonymous public ID.
    user.login_identifier = tombstone_identifier(user.public_user_id)
    user.password_hash = DUMMY_HASH  # hash of a discarded random secret; never verifies
    user.disabled_at = user.disabled_at or now()
    user.erased_at = now()
    session.flush()
    return {
        "public_user_id": user.public_user_id,
        "erased": True,
        "photos_deleted": delete_photos,
        "counts": counts,
    }


class AccountErasure:
    """Self-service erasure. Owner erasure runs ``erase_in_session`` inside ``mutate``."""

    def __init__(self, sessions: sessionmaker[Session], settings: Settings) -> None:
        self.sessions = sessions
        self.settings = settings

    def study_ids(self, user_id: UUID) -> list[UUID]:
        with self.sessions() as session:
            return list(
                session.scalars(
                    select(Member.study_id)
                    .join(Person, Person.id == Member.person_id)
                    .where(Person.user_id == user_id)
                    .distinct()
                )
            )

    def erase_self(self, user_id: UUID, *, delete_photos: bool) -> dict[str, JsonValue]:
        withdrawn = 0
        if delete_photos:
            # Reuse the audited study withdrawal (erases photos and the person's ratings).
            # It needs an active account, so it runs before the erasure transaction; the
            # deterministic key makes a retried request idempotent.
            from aevyra_api.studies.service import Studies

            studies = Studies(self.sessions, self.settings)
            for study_id in self.study_ids(user_id):
                key = uuid5(NAMESPACE_URL, f"auvylen:erasure:{user_id}:{study_id}")
                studies.withdraw(user_id, study_id, key)
                withdrawn += 1
        with self.sessions.begin() as session:
            user = lock_erasable(session, user_id=user_id)
            result = erase_in_session(session, user, delete_photos=delete_photos)
            counts = result["counts"]
            assert isinstance(counts, dict)
            counts["studies_withdrawn"] = withdrawn
            session.add(
                AdminAudit(
                    actor_id=user.id,
                    action=ACTION,
                    target=user.public_user_id,
                    outcome="success",
                    details={"initiator": "self", "result": result},
                )
            )
            return result
