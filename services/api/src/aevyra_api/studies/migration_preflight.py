"""Operator-only legacy study inventory and private review binding; no data mutation."""

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import UUID

from aevyra_contracts.studies import STUDY_RATING_MAX
from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
)
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from aevyra_api.commercial.models import now
from aevyra_api.config import Settings
from aevyra_api.credits.codes import aware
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


@dataclass(frozen=True)
class CandidateInventory:
    total_portraits: int
    external_portraits: int
    photos: dict[UUID, Photo]
    contributors: dict[UUID, UUID]
    ratings: dict[UUID, dict[UUID, Assignment]]


def source_candidates(session: Session, source: Study) -> CandidateInventory:
    """Metadata only; never treats the uploader as the depicted person."""
    if (
        not is_owner(session.get(User, source.owner_id))
        or source.partition != "development"
        or not source.fixture_only
    ):
        raise ValueError("Source must be an Owner fixture development study")
    valid = members(session, source)
    accepted = receipts(session, source)
    photos = list(session.scalars(select(Photo).where(Photo.study_id == source.id)))
    source_photos: dict[UUID, UUID] = {}
    candidate_photos: dict[UUID, Photo] = {}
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
        candidate_photos[photo.id] = photo

    source_votes: dict[UUID, dict[UUID, Assignment]] = defaultdict(dict)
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
        source_votes[vote.photo_id][rater.person_id] = vote

    return CandidateInventory(
        len(photos), external_count, candidate_photos, source_photos, source_votes
    )


def preflight(
    session: Session, source: Study, target: Study | None = None, *, min_raters: int = 5
) -> dict[str, object]:
    """Metadata candidates only, not a transferable or commercially cleared dataset."""
    if not 3 <= min_raters <= 30:
        raise ValueError("Minimum raters must be 3–30")
    inventory = source_candidates(session, source)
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

    source_photos = inventory.contributors
    source_votes = {photo: set(raters) for photo, raters in inventory.ratings.items()}
    target_photos = {
        photo
        for photo, contributor in source_photos.items()
        if (contributor, "contributor") in matching
    }
    target_votes = {
        photo: {rater for rater in raters if (rater, "rater") in matching}
        for photo, raters in source_votes.items()
        if photo in target_photos
    }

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
        "source_portraits": inventory.total_portraits,
        "excluded_external_portraits": inventory.external_portraits,
        "source_metadata_candidate_portraits": len(source_photos),
        "source_with_sufficient_primary_ratings": totals(source_votes),
        "target_matching_contributor_portraits": len(target_photos),
        "target_membership_and_rating_candidates": totals(target_votes),
    }


# The review file remains private to the operator. It is not a new consent receipt.
REVIEW_FORMAT = "auvylen-legacy-private-review-v1"
REVIEW_SCOPE = "private_development_photo_experiment"
MAX_REVIEW_BYTES = 8 * 1024**2


def reference(value: str) -> str:
    if UNFILLED_PLACEHOLDER.search(value) or any(ord(c) < 32 for c in value):
        raise ValueError("Incomplete or invalid private evidence reference")
    return value


EvidenceRef = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    AfterValidator(reference),
]
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
SubjectKey = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,80}$")]


class PrivateRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RatingLink(PrivateRecord):
    assignment_id: UUID
    rater_account_id: UUID
    binding_sha256: Digest


class PortraitLink(PrivateRecord):
    photo_id: UUID
    contributor_account_id: UUID
    binding_sha256: Digest
    source_expires_at: AwareDatetime
    subject_key: SubjectKey
    subject_release_reference: EvidenceRef
    adult_verification_reference: EvidenceRef
    image_use_rights_reference: EvidenceRef
    independent_rating_review_reference: EvidenceRef
    ratings: list[RatingLink] = Field(min_length=3, max_length=1000)


class RaterGrant(PrivateRecord):
    rater_account_id: UUID
    rating_reuse_reference: EvidenceRef


class PrivateReview(PrivateRecord):
    format: Literal["auvylen-legacy-private-review-v1"]
    scope: Literal["private_development_photo_experiment"]
    source_id: UUID
    source_revision: int = Field(ge=0)
    minimum_raters: int = Field(ge=3, le=30)
    reviewer: EvidenceRef
    review_reference: EvidenceRef
    valid_until: AwareDatetime
    experiment_encoder: str | None = None
    encoder_review_reference: EvidenceRef | None = None
    portraits: list[PortraitLink] = Field(min_length=1, max_length=3000)
    raters: list[RaterGrant] = Field(min_length=3, max_length=3000)


def binding(*values: object) -> str:
    return hashlib.sha256(
        json.dumps([str(value) for value in values], separators=(",", ":")).encode()
    ).hexdigest()


def photo_binding(photo: Photo) -> str:
    return binding(
        photo.id,
        photo.artifact_id,
        photo.sha256,
        photo.artifact_sha256,
        photo.member_id,
        photo.consent_id,
        aware(photo.expires_at).isoformat(),
    )


def vote_binding(vote: Assignment) -> str:
    return binding(vote.id, vote.photo_id, vote.member_id, vote.consent_id, vote.score)


def draft_authorization(session: Session, source: Study, *, min_raters: int) -> dict[str, object]:
    """Generate private identifiers and empty evidence fields, never synthetic grants."""
    if not 3 <= min_raters <= 30:
        raise ValueError("Minimum raters must be 3–30")
    inventory = source_candidates(session, source)
    portraits = []
    raters: set[UUID] = set()
    for photo_id, votes in sorted(inventory.ratings.items()):
        if len(votes) < min_raters:
            continue
        raters.update(votes)
        portraits.append(
            {
                "photo_id": str(photo_id),
                "contributor_account_id": str(inventory.contributors[photo_id]),
                "binding_sha256": photo_binding(inventory.photos[photo_id]),
                "source_expires_at": aware(inventory.photos[photo_id].expires_at).isoformat(),
                "subject_key": "",
                "subject_release_reference": "",
                "adult_verification_reference": "",
                "image_use_rights_reference": "",
                "independent_rating_review_reference": "",
                "ratings": [
                    {
                        "assignment_id": str(vote.id),
                        "rater_account_id": str(rater),
                        "binding_sha256": vote_binding(vote),
                    }
                    for rater, vote in sorted(votes.items())
                ],
            }
        )
    if not portraits:
        raise ValueError("No eligible legacy candidates")
    return {
        "format": REVIEW_FORMAT,
        "scope": REVIEW_SCOPE,
        "source_id": str(source.id),
        "source_revision": source.revision,
        "minimum_raters": min_raters,
        "reviewer": "",
        "review_reference": "",
        "valid_until": "",
        "experiment_encoder": None,
        "encoder_review_reference": None,
        "portraits": portraits,
        "raters": [
            {"rater_account_id": str(rater), "rating_reuse_reference": ""}
            for rater in sorted(raters)
        ],
    }


def reviewed_manifest(raw: bytes, expected_sha256: str) -> PrivateReview:
    if len(raw) > MAX_REVIEW_BYTES or hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("Private review digest mismatch or size limit exceeded")
    return PrivateReview.model_validate_json(raw)


def validate_authorization(
    session: Session, source: Study, review: PrivateReview, *, min_raters: int
) -> dict[str, object]:
    """Bind a separately reviewed private roster to live records; not permission proof."""
    if (
        source.id != review.source_id
        or source.revision != review.source_revision
        or min_raters != review.minimum_raters
        or review.valid_until <= now()
    ):
        raise ValueError("Source revision, review lifetime or rating floor changed")
    if (review.experiment_encoder is None) != (review.encoder_review_reference is None):
        raise ValueError("Incomplete experiment encoder review")
    inventory = source_candidates(session, source)
    grants = {grant.rater_account_id for grant in review.raters}
    if len(grants) != len(review.raters):
        raise ValueError("Duplicate rater grant")
    photo_ids: set[UUID] = set()
    assignment_ids: set[UUID] = set()
    used_raters: set[UUID] = set()
    for item in review.portraits:
        photo = inventory.photos.get(item.photo_id)
        if (
            item.photo_id in photo_ids
            or photo is None
            or item.contributor_account_id != inventory.contributors[photo.id]
            or item.binding_sha256 != photo_binding(photo)
            or item.source_expires_at != aware(photo.expires_at)
            or review.valid_until > aware(photo.expires_at)
            or len(item.ratings) < min_raters
        ):
            raise ValueError("Portrait missing, expired, changed or below rating floor")
        photo_ids.add(photo.id)
        votes = inventory.ratings.get(photo.id, {})
        photo_raters: set[UUID] = set()
        for link in item.ratings:
            vote = votes.get(link.rater_account_id)
            if (
                vote is None
                or link.rater_account_id in photo_raters
                or link.rater_account_id not in grants
                or link.assignment_id in assignment_ids
                or link.assignment_id != vote.id
                or link.binding_sha256 != vote_binding(vote)
            ):
                raise ValueError("Rating missing, duplicate, changed or without a grant")
            photo_raters.add(link.rater_account_id)
            assignment_ids.add(link.assignment_id)
        used_raters.update(photo_raters)
    if grants != used_raters:
        raise ValueError("Rater grants must correspond exactly to selected ratings")
    return {
        "status": "review_manifest_matched",
        "source_revision": source.revision,
        "matched_portraits": len(photo_ids),
        "declared_depicted_subjects": len({row.subject_key for row in review.portraits}),
        "matched_primary_ratings": len(assignment_ids),
        "matched_rater_accounts": len(used_raters),
        "commercial_clearance": False,
        "training_materialized": False,
        "independent_permission_evidence_verified_by_code": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-title", required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--target-title")
    mode.add_argument("--draft-authorization", action="store_true")
    mode.add_argument("--validate-authorization-sha256")
    args = parser.parse_args()
    settings = Settings()
    engine = build_engine(settings)
    try:
        review = None
        if args.validate_authorization_sha256:
            review = reviewed_manifest(
                sys.stdin.buffer.read(MAX_REVIEW_BYTES + 1), args.validate_authorization_sha256
            )
        if args.draft_authorization and sys.stdout.isatty():
            raise ValueError("Redirect the private authorization draft into a protected file")
        # One consistent PostgreSQL snapshot, enforced read-only at the database.
        with Session(engine, autoflush=False) as session, session.begin():
            session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            source = find_study(session, args.source_title)
            min_raters = settings.study_export_min_raters
            if args.draft_authorization:
                report = draft_authorization(session, source, min_raters=min_raters)
            elif review is not None:
                report = validate_authorization(session, source, review, min_raters=min_raters)
            else:
                target = find_study(session, args.target_title) if args.target_title else None
                report = preflight(session, source, target, min_raters=min_raters)
        encoded = json.dumps(report, sort_keys=True, indent=2 if args.draft_authorization else None)
        if len(encoded.encode()) > MAX_REVIEW_BYTES:
            raise ValueError("Private manifest exceeds size limit")
        print(encoded)
    except (ValueError, OSError) as exc:
        # Validation errors may contain private evidence or identifiers. Do not echo inputs.
        print(f"Legacy reuse refused: {type(exc).__name__}", file=sys.stderr)
        raise SystemExit(1) from None
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
