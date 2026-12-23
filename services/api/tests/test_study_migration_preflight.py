"""Generated database records only: no photo bytes or actual participants."""

import hashlib
import json
from datetime import timedelta
from io import BytesIO
from uuid import uuid4

import pytest
from aevyra_api.commercial.models import now
from aevyra_api.credits.models import User
from aevyra_api.research.storage import PrivateArtifactStore
from aevyra_api.studies.legacy_photo_experiment import read_material
from aevyra_api.studies.migration_preflight import (
    draft_authorization,
    preflight,
    reviewed_manifest,
    validate_authorization,
)
from aevyra_api.studies.models import (
    Assignment,
    ConsentVersion,
    Member,
    Person,
    Photo,
    Receipt,
    Study,
)
from PIL import Image
from sqlalchemy import func, select


def test_legacy_reuse_preflight(commerce, tmp_path):
    store = PrivateArtifactStore(tmp_path / "generated-study-images")
    image_number = 0
    with commerce.sessions.begin() as session:

        def add(row):
            session.add(row)
            session.flush()
            return row

        def user(owner=False):
            return add(
                User(
                    login_identifier="owner_god" if owner else f"{uuid4()}@example.test",
                    public_user_id=str(uuid4()),
                    role="owner" if owner else "user",
                    password_hash="fixture",
                )
            )

        owner = user(owner=True)

        def study(fixture):
            return add(
                Study(
                    title="Fixture" if fixture else "Target",
                    owner_id=owner.id,
                    partition="development",
                    fixture_only=fixture,
                    status="OPEN",
                )
            )

        source, target = study(True), study(False)

        def consent(study, version=1):
            return add(
                ConsentVersion(
                    study_id=study.id,
                    version=version,
                    sha256="a" * 64,
                    text_en="Generated test text only",
                    text_zh="测试文本",
                    contact_en="Test contact",
                    contact_zh="测试联系人",
                    rights_reference="fixture-reference",
                )
            )

        old, current = consent(source), consent(target)

        def person():
            return add(
                Person(
                    user_id=user().id,
                    partition="development",
                    identity_digest=uuid4().hex,
                )
            )

        def member(study, person, role, consent, *, receipt=True):
            m = add(
                Member(
                    study_id=study.id,
                    person_id=person.id,
                    role=role,
                    consent_id=consent.id,
                    active=True,
                    approved=True,
                    verification_reference="fixture-verification",
                )
            )
            if receipt:
                add(Receipt(member_id=m.id, consent_id=consent.id))
            return m

        subject = person()
        contributor = member(source, subject, "contributor", old)
        member(target, subject, "contributor", current)

        def photo(*, external=False, expired=False):
            nonlocal image_number
            image_number += 1
            output = BytesIO()
            Image.new("RGB", (224, 224), (image_number, 120, 190)).save(output, "PNG")
            artifact_id, artifact_sha256 = store.put(source.id, output.getvalue())
            return add(
                Photo(
                    study_id=source.id,
                    member_id=None if external else contributor.id,
                    consent_id=None if external else old.id,
                    source_type="external_dataset" if external else "participant",
                    request_key=str(uuid4()),
                    artifact_id=artifact_id,
                    sha256=uuid4().hex,
                    artifact_sha256=artifact_sha256,
                    review="APPROVED",
                    pose="FRONT",
                    lighting="EVEN",
                    expires_at=now() + timedelta(days=-1 if expired else 1),
                )
            )

        portrait = photo()
        external = photo(external=True)
        expired = photo(expired=True)

        def rate(rater, image, *, score=4, repeat=False):
            return add(
                Assignment(
                    study_id=source.id,
                    member_id=rater.id,
                    photo_id=image.id,
                    consent_id=old.id,
                    status="SAVED",
                    score=score,
                    repeat=repeat,
                    expires_at=now() + timedelta(days=1),
                )
            )

        raters = []
        for i in range(4):
            p = person()
            rater = member(source, p, "rater", old)
            member(target, p, "rater", current, receipt=i != 2)
            raters.append(rater)
            rate(rater, portrait, score=7 if i == 3 else 4)
            rate(rater, external)
            rate(rater, expired)
        # Repeats and self-ratings cannot satisfy the independent rater floor.
        rate(raters[0], portrait, repeat=True)
        self_rater = member(source, subject, "rater", old)
        member(target, subject, "rater", current)
        rate(self_rater, portrait)

        inventory = preflight(session, source, min_raters=3)
        assert inventory["source_portraits"] == 3
        assert inventory["excluded_external_portraits"] == 1
        assert inventory["source_metadata_candidate_portraits"] == 1
        assert inventory["source_with_sufficient_primary_ratings"] == {
            "portraits": 1,
            "contributor_accounts": 1,
            "primary_ratings": 3,
            "unique_raters": 3,
        }
        assert inventory["target_matching_contributor_portraits"] == 0
        assert inventory["commercial_clearance"] is False
        assert inventory["depicted_subject_identity_verified"] is False
        report = preflight(session, source, target, min_raters=3)
        assert report["target_matching_contributor_portraits"] == 1
        assert report["target_membership_and_rating_candidates"] == {
            "portraits": 0,
            "contributor_accounts": 0,
            "primary_ratings": 0,
            "unique_raters": 0,
        }

        # A genuine target receipt matches the same person and role.
        original_target = session.scalar(
            select(Member).where(
                Member.study_id == target.id, Member.person_id == raters[2].person_id
            )
        )
        assert original_target is not None
        add(Receipt(member_id=original_target.id, consent_id=current.id))
        matched = preflight(session, source, target, min_raters=3)
        assert matched["target_membership_and_rating_candidates"] == {
            "portraits": 1,
            "contributor_accounts": 1,
            "primary_ratings": 3,
            "unique_raters": 3,
        }
        assert matched["commercial_clearance"] is False
        # Changing the consent revision invalidates the matches.
        consent(target, version=2)
        assert (
            preflight(session, source, target, min_raters=3)[
                "target_matching_contributor_portraits"
            ]
            == 0
        )
        # Multiple genuinely distinct depicted subjects may share one uploader account.
        other = photo()
        for rater in raters[:3]:
            rate(rater, other)
        draft = draft_authorization(session, source, min_raters=3)
        assert len(draft["portraits"]) == 2
        assert len(draft["raters"]) == 3
        assert {row["subject_key"] for row in draft["portraits"]} == {""}
        assert len({row["contributor_account_id"] for row in draft["portraits"]}) == 1
        draft_bytes = json.dumps(draft).encode()
        with pytest.raises(ValueError):
            reviewed_manifest(draft_bytes, hashlib.sha256(draft_bytes).hexdigest())

        # Fixture-only documentation references, not real authorization records.
        draft.update(
            reviewer="Fixture operator",
            review_reference="fixture-review",
            valid_until=(now() + timedelta(hours=1)).isoformat(),
        )
        for i, row in enumerate(draft["portraits"]):
            row.update(
                subject_key=f"fixture-subject-{i}",
                subject_release_reference=f"fixture-release-{i}",
                adult_verification_reference=f"fixture-adult-{i}",
                image_use_rights_reference=f"fixture-image-rights-{i}",
                independent_rating_review_reference=f"fixture-rating-independence-{i}",
            )
        for grant in draft["raters"]:
            grant["rating_reuse_reference"] = "fixture-rater-consent"
        reviewed_bytes = json.dumps(draft).encode()
        pin = hashlib.sha256(reviewed_bytes).hexdigest()
        with pytest.raises(ValueError, match="digest mismatch"):
            reviewed_manifest(reviewed_bytes, "0" * 64)
        review = reviewed_manifest(reviewed_bytes, pin)
        result = validate_authorization(session, source, review, min_raters=3)
        assert result["matched_portraits"] == 2
        assert result["declared_depicted_subjects"] == 2
        assert result["matched_primary_ratings"] == 6
        assert result["matched_rater_accounts"] == 3
        assert result["commercial_clearance"] is False
        assert result["training_materialized"] is False
        # Materialization reads only the exact selected artifacts and the actual
        # existing primary rating values; it creates no new artifact or export.
        material = read_material(session, source, review, store, min_raters=3)
        assert len(material.payloads) == 2
        assert material.ratings == 6
        assert list(material.labels) == [4.0, 4.0]
        assert set(material.subjects) == {"fixture-subject-0", "fixture-subject-1"}
        assert len(set(material.digests)) == 2
        artifact_path = store.root / str(source.id) / str(portrait.artifact_id)
        original = artifact_path.read_bytes()
        artifact_path.write_bytes(original + b"changed")
        with pytest.raises(ValueError, match="artifact integrity failure"):
            read_material(session, source, review, store, min_raters=3)
        artifact_path.write_bytes(original)

        # A stale review cannot be reused, and a changed assignment cannot be relinked.
        stale = review.model_copy(update={"source_revision": source.revision + 1})
        with pytest.raises(ValueError, match="Source revision"):
            validate_authorization(session, source, stale, min_raters=3)
        first = review.portraits[0]
        altered = first.ratings[0].model_copy(update={"binding_sha256": "0" * 64})
        photo_with_altered_vote = first.model_copy(
            update={"ratings": [altered, *first.ratings[1:]]}
        )
        invalid = review.model_copy(
            update={"portraits": [photo_with_altered_vote, *review.portraits[1:]]}
        )
        with pytest.raises(ValueError, match="Rating missing"):
            validate_authorization(session, source, invalid, min_raters=3)
        no_grant = review.model_copy(update={"raters": review.raters[1:]})
        with pytest.raises(ValueError, match="Rating missing"):
            validate_authorization(session, source, no_grant, min_raters=3)
        contributor.active = False
        session.flush()
        assert preflight(session, source, min_raters=3)["source_metadata_candidate_portraits"] == 0
        with pytest.raises(ValueError, match="Portrait missing"):
            validate_authorization(session, source, review, min_raters=3)
        fixture_target = study(True)
        with pytest.raises(ValueError, match="distinct, unsealed real"):
            preflight(session, source, fixture_target, min_raters=3)
        assert session.scalar(select(func.count()).select_from(Photo)) == 4
        assert source.fixture_only is True
