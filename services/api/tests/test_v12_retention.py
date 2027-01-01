"""Derived-artifact retention: generated images, accounts and evidence references only."""

import contextlib
import hashlib
import json
import os
import runpy
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import numpy as np
import pytest
from aevyra_api.commercial.models import now
from aevyra_api.config import Settings
from aevyra_api.credits.models import User, Wallet
from aevyra_api.erasure import AccountErasure
from aevyra_api.research.storage import PrivateArtifactStore
from aevyra_api.studies import holdout_control, v12_holdout, v12_retention, v12_verify_registration
from aevyra_api.studies import v11_seal as seal
from aevyra_api.studies import v11_seal_operator as seal_operator
from aevyra_api.studies import v12_retention_operator as operator
from aevyra_api.studies.migration_preflight import draft_authorization
from aevyra_api.studies.models import (
    Assignment,
    ConsentVersion,
    Member,
    Person,
    Photo,
    Receipt,
    Study,
    StudyAudit,
)
from aevyra_api.studies.service import AUTOMATIC_RETENTION, Studies
from aevyra_inference import v12_candidate
from aevyra_inference.photo_ridge import VERSION, VISION_SHA256
from PIL import Image
from sqlalchemy import event, select, update
from sqlalchemy.exc import OperationalError
from test_postgres_commercial import postgres_services

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Private Linux volume")
PHOTOS = 60


class World:
    """One reviewed 60-photo development study with a real source-bound V1.2 seal."""

    def __init__(self, sessions, root):
        self.sessions = sessions
        self.engine = sessions.kw["bind"]
        self.settings = Settings(
            api_environment="test",
            research_mode=True,
            study_collection_enabled=True,
            study_export_min_raters=3,
            private_upload_root=root / "uploads",
            private_model_root=root / "models",
            _env_file=None,
        )
        self.studies = Studies(sessions, self.settings)
        self.erasure = AccountErasure(sessions, self.settings)
        self.store = seal_operator.candidate_store(self.settings, human_only=True)
        self.store.root.mkdir(mode=0o700)
        self.images = PrivateArtifactStore(self.settings.private_upload_root / "study-development")
        with sessions.begin() as session:
            self._collect(session)
        self._seal()

    def user(self, session, role="user"):
        user = User(
            login_identifier="owner_god" if role == "owner" else f"{uuid4()}@example.test",
            public_user_id=str(uuid4()),
            role=role,
            password_hash="fixture",
        )
        session.add(user)
        session.flush()
        session.add(Wallet(user_id=user.id))
        return user

    def member(self, session, role, *, approved=True):
        user = self.user(session)
        person = Person(
            user_id=user.id,
            partition="development",
            identity_digest=uuid4().hex if approved else None,
        )
        session.add(person)
        session.flush()
        member = Member(
            study_id=self.study_id,
            person_id=person.id,
            role=role,
            consent_id=self.consent_id,
            approved=approved,
            verification_reference="fixture-verification" if approved else None,
        )
        session.add(member)
        session.flush()
        session.add(Receipt(member_id=member.id, consent_id=self.consent_id))
        return user.id, member.id

    def _collect(self, session):
        study = Study(
            title="Test1",
            owner_id=self.user(session, "owner").id,
            partition="development",
            fixture_only=True,
            status="CLOSED",
            revision=7,
        )
        session.add(study)
        session.flush()
        self.study_id = study.id
        assert study.retention_days == 30
        consent = ConsentVersion(
            study_id=study.id,
            version=1,
            sha256="a" * 64,
            text_en="Generated test text only",
            text_zh="测试文本",
            contact_en="Test contact",
            contact_zh="测试联系人",
            rights_reference="fixture-reference",
        )
        session.add(consent)
        session.flush()
        self.consent_id = consent.id
        self.contributor, contributor_member = self.member(session, "contributor")
        raters = [self.member(session, "rater") for _ in range(3)]
        self.rater = raters[0][0]
        for i in range(PHOTOS):
            output = BytesIO()
            Image.new("RGB", (224, 224), (i, 120, 190)).save(output, "PNG")
            artifact, artifact_sha = self.images.put(study.id, output.getvalue())
            # Two expiry waves, so retention spans more than one automatic revision.
            created = now() - timedelta(days=1 if i % 2 else 0)
            photo = Photo(
                study_id=study.id,
                member_id=contributor_member,
                consent_id=consent.id,
                request_key=str(uuid4()),
                artifact_id=artifact,
                sha256=hashlib.sha256(output.getvalue()).hexdigest(),
                artifact_sha256=artifact_sha,
                review="APPROVED",
                pose="frontal",
                lighting="diffuse",
                created_at=created,
                expires_at=created + timedelta(days=study.retention_days),
            )
            session.add(photo)
            session.flush()
            for j, (_, rater) in enumerate(raters):
                session.add(
                    Assignment(
                        study_id=study.id,
                        member_id=rater,
                        photo_id=photo.id,
                        consent_id=consent.id,
                        status="SAVED",
                        score=1 + (i + j) % 5,
                        expires_at=now() + timedelta(days=1),
                    )
                )

    def _seal(self):
        with self.sessions() as session:
            study = session.get(Study, self.study_id)
            review = draft_authorization(session, study, min_raters=3)
        self.source_until = now() + timedelta(days=20)
        review.update(
            reviewer="Fixture operator",
            review_reference="fixture-review",
            valid_until=self.source_until.isoformat(),
            experiment_encoder=VERSION,
            encoder_review_reference="fixture-encoder",
        )
        for i, row in enumerate(review["portraits"]):
            row.update(
                subject_key=f"fixture-subject-{i}",
                subject_release_reference="fixture-release",
                adult_verification_reference="fixture-adult",
                image_use_rights_reference="fixture-image-rights",
                independent_rating_review_reference="fixture-independence",
            )
        for row in review["raters"]:
            row["rating_reuse_reference"] = "fixture-rater-consent"
        raw = json.dumps(review).encode()
        labels = np.array(
            [
                self.mean_score(row["photo_id"])  # Same order as the reviewed roster.
                for row in review["portraits"]
            ]
        )
        x = np.random.default_rng(12).normal(size=(PHOTOS, 512))
        x /= np.linalg.norm(x, axis=1, keepdims=True)
        head = v12_candidate.fit(x, labels, [f"{i:064x}" for i in range(PHOTOS)])
        self.candidate = v12_candidate.pack(head)
        grant = json.dumps(
            {
                "format": seal.V12_FORMAT,
                "scope": "private_rbf_embeddings_and_review_retention",
                "candidate_sha256": seal.digest(self.candidate),
                "clip_vision_sha256": VISION_SHA256,
                "review_sha256": seal.digest(raw),
                "source_revision": 7,
                "valid_until": self.source_until.isoformat(),
                "storage_review_reference": "fixture-storage",
                "withdrawal_review_reference": "fixture-withdrawal",
                "backup_excluded": True,
            }
        ).encode()
        self.cleanup()
        self.original = seal_operator.prepare_sealer(
            self.engine, self.settings, raw, grant, seal.digest(grant), human_only=True
        )(self.candidate)

    def mean_score(self, photo_id):
        with self.sessions() as session:
            scores = session.scalars(
                select(Assignment.score).where(Assignment.photo_id == UUID(photo_id))
            ).all()
        return sum(scores) / len(scores)

    # -- actions ---------------------------------------------------------------------------
    def cleanup(self):
        return seal_operator.cleanup(self.engine, self.settings, human_only=True)

    def grant(self, **changes):
        """The operator's draft, completed with fixture evidence like a reviewer would."""
        return {
            **operator.draft(self.engine, self.settings, self.original),
            "permission_register_sha256": "c" * 64,
            "subject_rights_reference": "fixture-subject-permission",
            "rater_rights_reference": "fixture-rater-permission",
            "encoder_rights_reference": "fixture-encoder-permission",
            "storage_review_reference": "fixture-storage-2",
            "withdrawal_review_reference": "fixture-withdrawal-2",
            "valid_until": (now() + timedelta(days=90)).isoformat(),
            "permission_until": (now() + timedelta(days=120)).isoformat(),
            "backup_excluded": True,
            "post_expiry_embeddings_and_fingerprints": True,
            "private_evaluation_only": True,
            **changes,
        }

    def retain(self, grant=None):
        raw = json.dumps(self.grant() if grant is None else grant).encode()
        return operator.retain(self.engine, self.settings, self.original, raw, seal.digest(raw))

    def open(self, pin):
        return self.store.open(pin, check_live=seal_operator.checker(self.engine, self.settings))

    def expire(self, count=None):
        """Bring the stored deadline forward (test clock only) and run the real purge."""
        with self.sessions.begin() as session:
            ids = session.scalars(
                select(Photo.id).where(Photo.review == "APPROVED").order_by(Photo.expires_at)
            ).all()
            session.execute(
                update(Photo)
                .where(Photo.id.in_(ids[:count]))
                .values(expires_at=now() - timedelta(seconds=1))
            )
        self.studies.purge()

    def audit(self, action):
        with self.sessions() as session:
            return [
                dict(row.details)
                for row in session.scalars(
                    select(StudyAudit)
                    .where(StudyAudit.study_id == self.study_id, StudyAudit.action == action)
                    .order_by(StudyAudit.created_at)
                )
            ]

    def reasons(self):
        return [row["reason"] for row in self.audit(v12_retention.ENDED)]

    @property
    def path(self):
        retained = self.store.root / seal.RETAINED
        return retained if retained.exists() else self.store.root / seal.FILENAME

    def assert_ended(self, pin, reason):
        """Access stops at once; the next automated cleanup deletes and records it."""
        with pytest.raises(ValueError):
            self.open(pin)
        assert self.cleanup() is True
        assert not self.path.exists()
        assert self.reasons() == [reason]
        assert self.cleanup() is False
        assert self.reasons() == [reason]


@pytest.fixture(params=["sqlite", pytest.param("postgresql", marks=pytest.mark.integration)])
def world(request, tmp_path):
    if request.param == "postgresql":
        with postgres_services() as (sessions, *_):
            yield World(sessions, tmp_path)
        return
    sessions = request.getfixturevalue("commerce").sessions
    engine = sessions.kw["bind"]

    # SQLite has no snapshot isolation statement; the PostgreSQL run executes it for real.
    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def isolation(conn, cursor, statement, parameters, context, many):
        return ("SELECT 1" if statement.startswith("SET TRANSACTION") else statement), parameters

    yield World(sessions, tmp_path)


def test_source_expiry_ends_the_original_but_not_an_authorized_period(world):
    pin = world.retain()["candidate_seal_sha256"]
    assert world.audit(v12_retention.AUTHORIZED)[0]["source_revision"] == 7
    files = list(world.images.root.rglob("*"))
    assert sum(path.is_file() for path in files) == PHOTOS
    # Two separate expiry waves; the 30-day source deletion itself is untouched.
    world.expire(PHOTOS // 2)
    assert world.cleanup() is False
    world.expire()
    assert not any(path.is_file() for path in world.images.root.rglob("*"))
    with world.sessions() as session:
        assert set(session.scalars(select(Photo.review))) == {"DELETED"}
        assert set(session.scalars(select(Photo.sha256))) == {None}
        assert set(session.scalars(select(Assignment.score))) == {None}
    assert world.audit(AUTOMATIC_RETENTION) == [{"revision": 8}, {"revision": 9}]
    assert world.cleanup() is False
    item = world.open(pin)
    assert item.candidate == world.candidate
    # The account roster, votes and evidence references are no longer stored.
    assert b"fixture-subject-" not in item.review and b"rater_account_id" not in item.review
    assert world.reasons() == []


def test_without_independent_authorization_source_expiry_still_deletes(world):
    complete = world.grant()  # Reviewed in time, but applied after the source expired.
    world.expire(1)
    with pytest.raises(ValueError):
        world.open(world.original)
    with pytest.raises(ValueError):
        world.retain(complete)
    assert world.cleanup() is True
    assert not world.path.exists()
    # Too late to authorize: there is no live predecessor to compare with.
    with pytest.raises((OSError, ValueError)):
        world.grant()
    assert world.audit(v12_retention.AUTHORIZED) == []


@pytest.mark.parametrize("after_expiry", [False, True])
@pytest.mark.parametrize("who", ["contributor", "rater"])
def test_withdrawal_ends_retention(world, who, after_expiry):
    pin = world.retain()["candidate_seal_sha256"]
    if after_expiry:
        world.expire()
        world.open(pin)
    world.studies.withdraw(getattr(world, who), world.study_id, uuid4())
    world.assert_ended(pin, "withdrawal")


@pytest.mark.parametrize(
    "delete_photos,reason", [(False, "eligibility_changed"), (True, "withdrawal")]
)
def test_account_deletion_after_expiry_ends_retention(world, delete_photos, reason):
    pin = world.retain()["candidate_seal_sha256"]
    world.expire()
    world.erasure.erase_self(world.contributor, delete_photos=delete_photos)
    world.assert_ended(pin, reason)


def test_explicit_photo_deletion_is_not_automatic_expiry(world):
    pin = world.retain()["candidate_seal_sha256"]
    with world.sessions() as session:
        photo = session.scalar(select(Photo.id).limit(1))
    world.studies.delete_photo(world.contributor, world.study_id, photo, "unused", uuid4())
    assert world.audit(AUTOMATIC_RETENTION) == []
    # A later automatic sweep cannot launder the explicit revision.
    world.expire()
    world.assert_ended(pin, "source_changed")


def test_revoked_verification_ends_retention(world):
    pin = world.retain()["candidate_seal_sha256"]
    world.expire()
    with world.sessions.begin() as session:
        session.execute(update(Member).where(Member.role == "contributor").values(approved=False))
    world.assert_ended(pin, "eligibility_changed")


def test_unverified_newcomer_does_not_end_retention(world):
    pin = world.retain()["candidate_seal_sha256"]
    with world.sessions.begin() as session:
        world.member(session, "rater", approved=False)
    assert world.cleanup() is False
    world.open(pin)


def test_operator_revocation_is_durable_even_for_restored_bytes(world, monkeypatch):
    pin = world.retain()["candidate_seal_sha256"]
    sealed = world.path.read_bytes()
    monkeypatch.setattr(seal_operator, "build_engine", lambda _: world.engine)
    monkeypatch.setattr(world.engine, "dispose", lambda: None)
    assert seal_operator.revoke(world.settings, human_only=True) is True
    assert world.reasons() == ["permission_revoked"]
    restored = world.store.root / seal.RETAINED
    restored.write_bytes(sealed)
    restored.chmod(0o600)
    world.assert_ended(pin, "permission_revoked")


def test_revocation_deletes_bytes_when_the_database_is_down(world, monkeypatch):
    pin = world.retain()["candidate_seal_sha256"]
    retained = world.path
    payload = retained.read_bytes()

    def down(*args, **kwargs):
        raise OperationalError("fixture", {}, Exception("unavailable"))

    monkeypatch.setattr(seal_operator, "build_engine", lambda _: SimpleNamespace(dispose=int))
    with monkeypatch.context() as patch:
        patch.setattr(seal_operator, "end", down)
        with pytest.raises(OperationalError):
            seal_operator.revoke(world.settings, human_only=True)
    assert not world.path.exists()
    retained.write_bytes(payload)
    retained.chmod(0o600)
    with pytest.raises(ValueError, match="revocation pending"):
        world.open(pin)
    assert world.cleanup()
    assert not retained.exists()
    assert world.reasons() == ["permission_revoked"]
    assert not (world.store.root / seal.PENDING).exists()


def test_retention_period_expires_automatically(world):
    soon = now() + timedelta(days=21)
    pin = world.retain(world.grant(valid_until=soon.isoformat()))["candidate_seal_sha256"]
    world.expire()
    with pytest.MonkeyPatch.context() as patch:
        later = soon + timedelta(seconds=1)
        patch.setattr(v12_retention, "now", lambda: later)
        patch.setattr(
            seal,
            "datetime",
            SimpleNamespace(now=lambda tz: later, fromtimestamp=type(soon).fromtimestamp),
        )
        world.assert_ended(pin, "authorization_expired")


def test_database_outage_refuses_access_without_deleting(world, monkeypatch):
    pin = world.retain()["candidate_seal_sha256"]

    def down(*args, **kwargs):
        raise OperationalError("fixture", {}, Exception("unavailable"))

    with monkeypatch.context() as patch:
        patch.setattr(seal_operator, "check_retained", down)
        with pytest.raises(OperationalError):
            world.cleanup()
    assert world.path.exists() and world.reasons() == []
    with pytest.raises(ValueError, match="not ready"):
        world.open(pin)
    world.cleanup()
    world.open(pin)


def test_draft_is_not_permission_and_terms_are_bounded(world):
    draft = operator.draft(world.engine, world.settings, world.original)
    base = world.grant()
    late = (now() + timedelta(days=400)).isoformat()
    for bad in (
        draft,
        {**base, "subject_rights_reference": "TODO"},
        {**base, "rater_rights_reference": "[REFERENCE]"},
        {**base, "valid_until": late},  # Beyond what participants permitted.
        {**base, "valid_until": (now() + timedelta(days=1)).isoformat()},  # Not an extension.
        {**base, "review_sha256": "0" * 64},
        {**base, "source_revision": 8},
        {**base, "prior_seal_sha256": "0" * 64},
        {**base, "candidate_sha256": "0" * 64},
        {**base, "private_evaluation_only": False},
    ):
        with pytest.raises(ValueError):
            world.retain(bad)
    assert world.audit(v12_retention.AUTHORIZED) == []
    assert not (world.store.root / seal.STAGING).exists()
    assert world.open(world.original).sha256 == world.original
    world.retain(base)  # Only the altered field was refused above.


def test_authorization_is_single_use_and_never_chained(world):
    grant = world.grant()
    pin = world.retain(grant)["candidate_seal_sha256"]
    with pytest.raises(ValueError):
        world.retain(grant)
    with pytest.raises(ValueError, match="original source-bound"):
        operator.draft(world.engine, world.settings, pin)
    raw = json.dumps(grant).encode()
    with pytest.raises(ValueError, match="already used"):
        v12_retention.authorize(
            world.engine,
            world.settings,
            world.open(pin).review,
            seal.parse_grant(raw, seal.digest(raw)),
        )
    with pytest.raises(ValueError, match="live predecessor"):
        world.store.seal(world.open(pin), check_live=lambda *_: None)


def test_failed_swap_keeps_original_and_closes_unused_authorization(world, monkeypatch):
    def full(*args, **kwargs):
        raise OSError("fixture disk failure")

    with monkeypatch.context() as patch:
        patch.setattr(seal.os, "replace", full)
        with pytest.raises(OSError):
            world.retain()
    assert not (world.store.root / seal.STAGING).exists()
    assert world.cleanup() is False
    assert world.reasons() == ["artifact_unavailable"]
    assert world.open(world.original).candidate == world.candidate


def test_withdrawal_during_the_switch_is_caught(world, monkeypatch):
    real = operator.authorize

    def race(*args):
        real(*args)
        world.studies.withdraw(world.rater, world.study_id, uuid4())

    monkeypatch.setattr(operator, "authorize", race)
    with pytest.raises(ValueError):
        world.retain()
    assert world.cleanup() is True
    assert not world.path.exists() and world.reasons() == ["withdrawal"]


def test_worker_without_retention_support_cannot_serve_it(world):
    pin = world.retain()["candidate_seal_sha256"]
    ready = world.store.root / seal.RENEWAL_READY
    past = (world.store.root / seal.HEARTBEAT).stat().st_mtime - 5
    os.utime(ready, (past, past))  # An older worker refreshes only its own heartbeat.
    with pytest.raises(ValueError, match="retention support"):
        world.open(pin)


def test_removed_directory_closes_the_authorization(world):
    world.retain()
    for path in world.store.root.iterdir():
        path.unlink()
    world.store.root.rmdir()
    assert world.cleanup() is False
    assert world.reasons() == ["artifact_unavailable"]


def test_holdout_plan_uses_retained_constants_after_source_expiry(world, monkeypatch):
    receipt = world.retain()
    world.expire()
    with world.sessions.begin() as session:
        study = Study(
            owner_id=session.get(Study, world.study_id).owner_id,
            title="Synthetic holdout",
            partition="holdout",
            fixture_only=False,
        )
        session.add(study)
        session.flush()
        holdout_id = study.id
    plan = v12_holdout.build_plan(
        world.engine,
        world.settings,
        holdout_id,
        receipt["candidate_seal_sha256"],
        receipt["candidate_sha256"],
        receipt["review_sha256"],
        "fixture-development",
        "fixture-overlap",
    )
    raw = plan.model_dump_json().encode()
    with world.sessions.begin() as session:
        session.add(
            StudyAudit(
                study_id=holdout_id,
                actor_ref="synthetic",
                action=holdout_control.REGISTERED,
                details={
                    "plan_sha256": hashlib.sha256(raw).hexdigest(),
                    "candidate_manifest_sha256": plan.candidate_manifest_sha256,
                },
            )
        )
    v12_verify_registration.verify(world.engine, world.settings, raw)
    with pytest.raises(ValueError, match="differ from registration"):
        v12_verify_registration.verify(world.engine, world.settings, raw + b" ")
    monkeypatch.setattr(
        v12_holdout, "ClipVision", lambda _: SimpleNamespace(embedding=lambda raw: np.ones(512))
    )
    runtime = v12_holdout.prepare(plan, world.settings, world.engine, fixture=False)
    assert runtime.predict([b"generated"]).shape == (1,)
    world.studies.withdraw(world.contributor, world.study_id, uuid4())
    with pytest.raises(ValueError):
        runtime.check_live()


def test_command_line_never_echoes_private_evidence(world, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(operator, "Settings", lambda: world.settings)
    monkeypatch.setattr(operator, "build_engine", lambda _: world.engine)
    monkeypatch.setattr(world.engine, "dispose", lambda: None)
    path = tmp_path / "grant.json"

    def run(raw):
        path.write_bytes(raw)
        argv = ["x", "--seal-sha256", world.original, "--grant", str(path)]
        monkeypatch.setattr("sys.argv", [*argv, "--grant-sha256", seal.digest(raw)])
        with contextlib.suppress(SystemExit):
            return operator.main()

    assert run(json.dumps(world.grant(subject_rights_reference="[PRIVATE-NAME]")).encode()) == 1
    output = capsys.readouterr()
    assert output.out == "" and "PRIVATE-NAME" not in output.err
    assert run(json.dumps(world.grant()).encode()) == 0
    output = capsys.readouterr()
    assert json.loads(output.out)["derived_retention"] is True
    assert "fixture-subject-permission" not in output.out


def test_revoke_holds_same_exclusive_lock_as_renewal(world, monkeypatch):
    import fcntl

    world.retain()
    monkeypatch.setattr(seal_operator, "build_engine", lambda _: world.engine)
    monkeypatch.setattr(world.engine, "dispose", lambda: None)
    real = seal_operator.end

    def record(*args, **kwargs):
        fd = os.open(world.store.root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            with pytest.raises(BlockingIOError):
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)
        assert (world.store.root / seal.PENDING).is_file()
        assert world.path.is_file()
        return real(*args, **kwargs)

    monkeypatch.setattr(seal_operator, "end", record)
    assert seal_operator.revoke(world.settings, human_only=True)
    assert world.reasons() == ["permission_revoked"]
    assert not world.path.exists()


def test_legacy_cleanup_cannot_delete_or_refresh_retained_slot(world):
    original = world.path
    prior = world.open(world.original)
    pin = world.retain()["candidate_seal_sha256"]
    assert not original.exists()
    assert world.path.name == seal.RETAINED
    with pytest.raises(FileExistsError):
        world.store.seal(prior, check_live=lambda *_: None)
    # Older workers inspect only candidate.seal and refresh only cleanup.ready.
    original.unlink(missing_ok=True)
    heartbeat = world.store.root / seal.HEARTBEAT
    marker = world.store.root / seal.RENEWAL_READY
    old = marker.stat().st_mtime - 1
    os.utime(marker, (old, old))
    heartbeat.touch()
    with pytest.raises(ValueError, match="retention support"):
        world.open(pin)
    assert world.path.is_file()
    assert not world.cleanup()
    assert world.open(pin).candidate == prior.candidate


def test_cleanup_finishes_interrupted_retirement_without_fallback(world):
    original = world.path
    prior = original.read_bytes()
    pin = world.retain()["candidate_seal_sha256"]
    original.write_bytes(prior)
    original.chmod(0o600)
    with pytest.raises(ValueError, match="pin mismatch"):
        world.open(world.original)
    world.cleanup()
    assert not original.exists()
    assert world.open(pin).candidate == world.candidate


@pytest.mark.integration
def test_vps_observer_reports_expiry_and_registered_retention(world):
    if world.engine.dialect.name != "postgresql":
        pytest.skip("VPS activity probe uses PostgreSQL")
    probe = runpy.run_path(
        str(Path(__file__).resolve().parents[3] / "deploy" / "vps-ops" / "probe.py")
    )
    pin = world.retain()["candidate_seal_sha256"]
    with world.sessions.begin() as session:
        holdout = Study(
            owner_id=session.get(Study, world.study_id).owner_id,
            title="Test2-Holdout",
            partition="holdout",
            fixture_only=False,
        )
        session.add(holdout)
        session.flush()
        session.add(
            StudyAudit(
                study_id=holdout.id,
                actor_ref="synthetic",
                action=holdout_control.REGISTERED,
                details={"candidate_manifest_sha256": pin},
            )
        )

    def report():
        with world.engine.connect() as connection:
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            result, registered = probe["retention"](connection)
        result.update(probe["check_candidate"](world.engine, world.settings, registered))
        return result

    before = report()
    assert before["test1_sources"][0]["remaining"] == PHOTOS
    assert before["v12_authorization_verified"] is True
    world.expire()
    after = report()
    assert after["test1_sources"][0]["remaining"] == 0
    assert after["test1_sources"][0]["deleted"] == PHOTOS
    assert after["test1_pending_erasure"] == 0
    assert after["v12_authorization_verified"] is True
    assert any(row["action"] == AUTOMATIC_RETENTION for row in after["test1_audit"])
    (world.store.root / seal.RENEWAL_READY).unlink()
    assert report()["v12_authorization_verified"] is False
