"""Operator-only, count-only legacy study reuse preflight; never an authorization."""

import argparse
import json
from collections import defaultdict
from uuid import UUID

from aevyra_contracts.studies import STUDY_RATING_MAX
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from aevyra_api.commercial.models import now
from aevyra_api.config import Settings
from aevyra_api.credits.models import User
from aevyra_api.database import build_engine
from aevyra_api.entitlements import is_owner
from aevyra_api.studies.models import (
    Assignment,
    ConsentVersion,
    Member,
    Person,
    Photo,
    Receipt,
    Study,
)
from aevyra_api.studies.service import UNFILLED_PLACEHOLDER


def find_study(session: Session, title: str) -> Study:
    matches = list(session.scalars(select(Study).where(Study.title == title).limit(2)))
    if len(matches) != 1:
        raise ValueError("Study title must match exactly one study")
    return matches[0]


def members(session: Session, study: Study) -> dict[UUID, Member]:
    """Only currently active, individually verified, non-erased adult memberships."""
    return {
        member.id: member
        for member in session.scalars(
            select(Member)
            .join(Person, Person.id == Member.person_id)
            .join(User, User.id == Person.user_id)
            .where(
                Member.study_id == study.id,
                Member.role.in_(("contributor", "rater")),
                Member.active.is_(True),
                Member.approved.is_(True),
                Member.verification_reference.is_not(None),
                Member.verification_reference != "",
                Member.verification_reference != "owner-self",
                Person.partition == "development",
                Person.identity_digest.is_not(None),
                User.disabled_at.is_(None),
                User.erased_at.is_(None),
            )
        )
    }


def receipts(session: Session, study: Study) -> set[tuple[UUID, UUID]]:
    return {
        (member_id, consent_id)
        for member_id, consent_id in session.execute(
            select(Receipt.member_id, Receipt.consent_id)
            .join(Member, Member.id == Receipt.member_id)
            .join(ConsentVersion, ConsentVersion.id == Receipt.consent_id)
            .where(Member.study_id == study.id, ConsentVersion.study_id == study.id)
        )
    }


def target_members(session: Session, target: Study) -> set[tuple[UUID, str]]:
    current = session.scalar(
        select(ConsentVersion)
        .where(ConsentVersion.study_id == target.id)
        .order_by(ConsentVersion.version.desc())
        .limit(1)
    )
    if current is None or any(
        not value.strip() or UNFILLED_PLACEHOLDER.search(value)
        for value in (
            current.text_en,
            current.text_zh,
            current.contact_en,
            current.contact_zh,
            current.rights_reference,
        )
    ):
        raise ValueError("Target needs a complete current consent version")
    accepted = receipts(session, target)
    return {
        (m.person_id, m.role)
        for m in members(session, target).values()
        if m.consent_id == current.id and (m.id, current.id) in accepted
    }


def preflight(
    session: Session, source: Study, target: Study | None = None, *, min_raters: int = 5
) -> dict[str, object]:
    """Metadata candidates only, not a transferable or commercially cleared dataset."""
    if not 3 <= min_raters <= 30:
        raise ValueError("Minimum raters must be 3–30")
    if (
        not is_owner(session.get(User, source.owner_id))
        or source.partition != "development"
        or not source.fixture_only
    ):
        raise ValueError("Source must be an Owner fixture development study")
    matching: set[tuple[UUID, str]] = set()
    if target is not None:
        if (
            source.id == target.id
            or source.owner_id != target.owner_id
            or target.fixture_only
            or target.partition != "development"
            or target.status not in {"OPEN", "PAUSED"}
            or target.sealed_at is not None
        ):
            raise ValueError("Target must be a distinct, unsealed real development study")
        matching = target_members(session, target)

    valid = members(session, source)
    accepted = receipts(session, source)
    photos = list(session.scalars(select(Photo).where(Photo.study_id == source.id)))
    source_photos: dict[UUID, UUID] = {}
    target_photos: set[UUID] = set()
    checked_at = now()
    external_count = 0
    # Query expiry in SQL to avoid comparing naive SQLite timestamps to aware timestamps.
    live_ids = set(
        session.scalars(
            select(Photo.id).where(
                Photo.study_id == source.id,
                Photo.review == "APPROVED",
                Photo.expires_at > checked_at,
                Photo.artifact_id.is_not(None),
                Photo.sha256.is_not(None),
                Photo.artifact_sha256.is_not(None),
            )
        )
    )
    for photo in photos:
        if photo.source_type != "participant":
            external_count += 1
            continue
        if photo.member_id is None or photo.consent_id is None:
            continue
        member = valid.get(photo.member_id)
        if (
            photo.id not in live_ids
            or member is None
            or member.role != "contributor"
            or (member.id, photo.consent_id) not in accepted
        ):
            continue
        source_photos[photo.id] = member.person_id
        if (member.person_id, "contributor") in matching:
            target_photos.add(photo.id)

    source_votes: dict[UUID, set[UUID]] = defaultdict(set)
    target_votes: dict[UUID, set[UUID]] = defaultdict(set)
    for vote in session.scalars(
        select(Assignment).where(
            Assignment.study_id == source.id,
            Assignment.status == "SAVED",
            Assignment.repeat.is_(False),
            Assignment.score.between(1, STUDY_RATING_MAX),
        )
    ):
        contributor = source_photos.get(vote.photo_id)
        rater = valid.get(vote.member_id)
        if (
            contributor is None
            or rater is None
            or rater.role != "rater"
            or contributor == rater.person_id
            or (rater.id, vote.consent_id) not in accepted
        ):
            continue
        source_votes[vote.photo_id].add(rater.person_id)
        if vote.photo_id in target_photos and (rater.person_id, "rater") in matching:
            target_votes[vote.photo_id].add(rater.person_id)

    def totals(votes: dict[UUID, set[UUID]]) -> dict[str, int]:
        qualified = {photo: raters for photo, raters in votes.items() if len(raters) >= min_raters}
        return {
            "portraits": len(qualified),
            "contributor_accounts": len({source_photos[photo] for photo in qualified}),
            "primary_ratings": sum(map(len, qualified.values())),
            "unique_raters": len({rater for raters in qualified.values() for rater in raters}),
        }

    return {
        "status": "preflight_only",
        "commercial_clearance": False,
        "depicted_subject_identity_verified": False,
        "source_revision": source.revision,
        "target_revision": target.revision if target is not None else None,
        "minimum_independent_raters": min_raters,
        "source_portraits": len(photos),
        "excluded_external_portraits": external_count,
        "source_metadata_candidate_portraits": len(source_photos),
        "source_with_sufficient_primary_ratings": totals(source_votes),
        "target_matching_contributor_portraits": len(target_photos),
        "target_membership_and_rating_candidates": totals(target_votes),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-title", required=True)
    parser.add_argument("--target-title")
    args = parser.parse_args()
    settings = Settings()
    engine = build_engine(settings)
    try:
        # One consistent PostgreSQL snapshot, enforced read-only at the database.
        with Session(engine, autoflush=False) as session, session.begin():
            session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            source = find_study(session, args.source_title)
            target = find_study(session, args.target_title) if args.target_title else None
            report = preflight(session, source, target, min_raters=settings.study_export_min_raters)
        print(json.dumps(report, sort_keys=True))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
