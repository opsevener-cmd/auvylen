"""Fake accounts, generated pixels, mathematical labels: no real participants."""

import hashlib
import sys
from datetime import timedelta
from io import BytesIO, TextIOWrapper
from uuid import UUID

import numpy as np
import pytest
from aevyra_api.commercial.models import now
from aevyra_api.studies import holdout_control as control
from aevyra_api.studies import holdout_evaluation as ev
from aevyra_api.studies.holdout_control import APPROVED, COMPLETED, RENEWED, STARTED
from aevyra_api.studies.models import Assignment, Photo, Study, StudyAudit
from aevyra_inference.extractors import BASELINE, dimension
from aevyra_inference.native import fit_head
from aevyra_inference.native_checkpoint import new_manifest, write
from aevyra_inference.native_data import Collection
from sqlalchemy import select
from test_credits import credits as credits
from test_credits import register
from test_owner import login_owner
from test_studies import act, create, join, key, photo, post, setup
from test_studies import login as signin


def login(credits, name):
    # Simulate the time between fixture account switches; do not change live limits.
    credits.client.app.state.rate_limiter.counts.clear()
    signin(credits, name)


@pytest.fixture
def sealed_fixture(credits, tmp_path):
    data = setup(credits, tmp_path)
    data.settings.private_model_root = tmp_path / "models"
    name = "aggregate-fixture-custodian"
    account = register(credits.client, name)
    login_owner(credits)
    study, code = create(credits, partition="holdout", custodian=account["public_user_id"])
    login(credits, name)
    consent = post(credits, "/resolve-invite", {"invite_code": code}).json()["consent"]
    assert (
        post(
            credits,
            "/join",
            {
                "invite_code": code,
                "consent_id": consent["id"],
                "consent_sha256": consent["sha256"],
                "role": "custodian",
                "adult_confirmed": True,
                "voluntary": True,
                "understood": True,
                "research_permission": True,
                "fixture_confirmed": True,
            },
        ).status_code
        == 200
    )

    # A fixed mathematical candidate, created BEFORE any simulated holdout upload.
    x = np.random.default_rng(4321).normal(size=(12, dimension(BASELINE)))
    y = np.asarray([1 + i % 5 for i in range(len(x))], dtype=np.float64)
    head = fit_head(x, y, 100.0)
    collection = Collection(
        name="GENERATED FIXTURE ONLY",
        synthetic=True,
        encoder_rights_review="fixture",
        annotator_population="mathematical fixture only",
        rating_protocol_reference="fixture-protocol",
        rights={
            "fixture": {
                "image_license": "fixture",
                "annotation_license": "fixture",
                "subject_release": "fixture",
                "training_permission": "fixture",
                "derived_weight_permission": "fixture",
                "reviewer": "fixture",
                "adult_confirmed": True,
                "research_allowed": True,
            }
        },
    )
    digest = hashlib.sha256(b"mathematical training fixture").hexdigest()
    candidate = data.settings.private_model_root / "candidate"
    model_pin = write(candidate, head, new_manifest(BASELINE, collection, digest, head, {}))
    plan = ev.Plan(
        study_id=UUID(study),
        candidate_manifest_sha256=model_pin,
        development_collection_sha256=digest,
        encoder=BASELINE,
        training_mean=float(y.mean()),
        training_median=float(np.median(y)),
        development_photo_fingerprints=[digest],
        development_review_reference="generated-fixture-review",
    )
    raw = plan.model_dump_json().encode()
    pin = hashlib.sha256(raw).hexdigest()
    assert ev.parse_plan(raw, pin) == plan
    with pytest.raises(ValueError, match="pin mismatch"):
        ev.parse_plan(raw + b" ", pin)
    plan_body = {**key(), "plan_sha256": pin, "candidate_manifest_sha256": model_pin}
    path = f"/{study}/holdout-evaluation"
    login_owner(credits)
    assert post(credits, path + "/plan", plan_body).status_code == 403
    login(credits, name)
    response = post(credits, path + "/plan", plan_body)
    assert response.status_code == 200, response.text
    assert post(credits, path + "/plan", plan_body).status_code == 200
    assert post(credits, path + "/plan", {**plan_body, **key()}).status_code == 409
    login_owner(credits)
    assert act(credits, study, "open").status_code == 200

    def review(member, ref):
        login(credits, name)
        response = post(
            credits,
            f"/{study}/members/{member}/review",
            {**key(), "approved": True, "verification_reference": ref},
        )
        assert response.status_code == 200, response.text

    photos = []
    for i in range(5):
        person = f"aggregate-fixture-person-{i}"
        _, member = join(credits, code, "contributor", person)
        review(member, f"generated-contributor-verification-{i}")
        login(credits, person)
        response = photo(credits, study, color=25 + 20 * i)
        assert response.status_code == 201, response.text
        photo_id = response.json()["id"]
        photos.append(UUID(photo_id))
        login(credits, name)
        response = post(
            credits,
            f"/{study}/photos/{photo_id}/review",
            {**key(), "approved": True, "reason": "Generated synthetic fixture approved"},
        )
        assert response.status_code == 200, response.text

    # Mathematical ratings inserted into fixture records only. This isolates the
    # evaluator from timing/assignment UI; collection rehearsal uses normal routes.
    for j in range(3):
        _, member = join(credits, code, "rater", f"aggregate-fixture-rater-{j}")
        review(member, f"generated-independent-rater-verification-{j}")
        with data.sessions.begin() as session:
            for i, pid in enumerate(photos):
                session.add(
                    Assignment(
                        study_id=UUID(study),
                        member_id=UUID(member),
                        photo_id=pid,
                        consent_id=UUID(consent["id"]),
                        viewed_at=now() - timedelta(seconds=3),
                        expires_at=now() + timedelta(minutes=10),
                        score=1 + (i + j) % 5,
                        status="SAVED",
                    )
                )
    login_owner(credits)
    assert act(credits, study, "close").status_code == 200
    login(credits, name)
    sealed = act(credits, study, "seal")
    assert sealed.status_code == 200, sealed.text
    seal = sealed.json()["value"]
    approval = {
        **key(),
        "plan_sha256": pin,
        "candidate_manifest_sha256": model_pin,
        "seal_sha256": seal,
        "consent_sha256": consent["sha256"],
        "consent_review_reference": "generated-consent-review",
        "independence_review_reference": "generated-independence-review",
        "valid_until": (now() + timedelta(hours=1)).isoformat(),
        "reviewed_evaluation_only": True,
    }
    return data, plan, pin, seal, candidate, study, photos, approval


@pytest.fixture
def approved_fixture(credits, sealed_fixture):
    *_, study, photos, approval = sealed_fixture
    path = f"/{study}/holdout-evaluation/approve"
    login_owner(credits)
    assert post(credits, path, approval).status_code == 403
    login(credits, "aggregate-fixture-custodian")
    response = post(credits, path, approval)
    assert response.status_code == 200, response.text
    return sealed_fixture


def test_sealed_fixture_aggregate_no_repeat_or_individual_output(
    credits, approved_fixture, monkeypatch
):
    data, plan, pin, seal, candidate, study, photos, _ = approved_fixture
    with pytest.raises(ValueError, match="seal"):
        ev.run(data, plan, pin, "0" * 64, candidate, fixture=True)
    with pytest.raises(ValueError, match="mode"):
        ev.run(data, plan, pin, seal, candidate, fixture=False)
    ready = ev.run(data, plan, pin, seal, candidate, fixture=True, preflight=True)
    assert (ready["photos"], ready["subjects"], ready["primary_ratings"]) == (5, 5, 15)
    with data.sessions() as session:
        assert session.scalar(select(StudyAudit.id).where(StudyAudit.action == STARTED)) is None
    report = ev.run(data, plan, pin, seal, candidate, fixture=True)
    assert report["validation"]["n"] == 5
    assert report["synthetic_rehearsal"] is True
    for flag in (
        "release_eligible",
        "consumer_enabled",
        "commercial_clearance",
        "checkpoint_written",
        "individual_results_written",
        "independent_holdout_evaluated",
        "s1_sample_floor_met",
    ):
        assert report[flag] is False
    assert all(str(pid) not in repr(report) for pid in photos)
    assert set(report["validation"]) == {"n", "mae", "rmse", "spearman"}
    assert not any("prediction" in k or "artifact" in k for k in report)
    with data.sessions() as session:
        stored = session.scalar(select(StudyAudit).where(StudyAudit.action == COMPLETED))
        assert stored.details["report"] == report

    def no_second_inference(*args, **kwargs):
        pytest.fail("Repeated evaluation must return only the existing aggregate")

    monkeypatch.setattr(ev, "create_extractor", no_second_inference)
    assert ev.run(data, plan, pin, seal, candidate, fixture=True) == report
    login(credits, "aggregate-fixture-person-0")
    assert post(credits, f"/{study}/withdraw", key()).status_code == 200
    with pytest.raises(ValueError, match="seal"):
        ev.run(data, plan, pin, seal, candidate, fixture=True)


def test_real_gate_closed_and_revocation_during_inference(credits, approved_fixture, monkeypatch):
    data, plan, pin, seal, candidate, study, _, _ = approved_fixture
    with data.sessions() as session:
        row = session.get(Study, UUID(study))
        row.fixture_only = False  # Never commit or access real material.
        with pytest.raises(ev.DomainError, match="holdout_real_evaluation_disabled"):
            ev.gate(data.settings, row)
        session.rollback()
    create_extractor = ev.create_extractor

    class RevokingExtractor:
        def __init__(self, *args):
            self.inner = create_extractor(*args)

        def extract_batch(self, payloads):
            result = self.inner.extract_batch(payloads)
            login(credits, "aggregate-fixture-person-0")
            assert post(credits, f"/{study}/withdraw", key()).status_code == 200
            return result

    monkeypatch.setattr(ev, "create_extractor", RevokingExtractor)
    with pytest.raises(ValueError, match="seal"):
        ev.run(data, plan, pin, seal, candidate, fixture=True)
    with data.sessions() as session:
        assert session.scalar(select(StudyAudit.id).where(StudyAudit.action == STARTED))
        assert session.scalar(select(StudyAudit.id).where(StudyAudit.action == COMPLETED)) is None


def test_technical_readiness_precedes_custody_approval(sealed_fixture, monkeypatch, capsys):
    data, plan, pin, seal, candidate, _, _, _ = sealed_fixture
    with pytest.raises(ValueError, match="custody commitments"):
        ev.run(data, plan, pin, seal, candidate, fixture=True, preflight=True)

    def private_access(*args, **kwargs):
        pytest.fail("Technical readiness must not open a DB or the holdout store")

    monkeypatch.setattr(ev, "Settings", lambda: data.settings)
    monkeypatch.setattr(ev, "build_engine", private_access)
    monkeypatch.setattr(ev, "PrivateArtifactStore", private_access)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "holdout_evaluation",
            "--mode",
            "fixture",
            "--candidate-dir",
            str(candidate),
            "--plan-sha256",
            pin,
            "--readiness-only",
        ],
    )
    monkeypatch.setattr(sys, "stdin", TextIOWrapper(BytesIO(plan.model_dump_json().encode())))
    assert ev.main() == 0
    output = capsys.readouterr().out
    assert '"status": "technical_ready"' in output
    assert '"authorization_checked": false' in output
    assert '"photos"' not in output and '"primary_ratings"' not in output
    with data.sessions() as session:
        assert (
            session.scalar(
                select(StudyAudit.id).where(StudyAudit.action.in_((APPROVED, STARTED, COMPLETED)))
            )
            is None
        )


def advance_past_approval(monkeypatch):
    elapsed = now() + timedelta(hours=2)
    monkeypatch.setattr(control, "now", lambda: elapsed)
    monkeypatch.setattr(ev, "now", lambda: elapsed)
    return elapsed


def test_renewal_appends_audit_and_binds_one_shot(credits, approved_fixture, monkeypatch):
    data, plan, pin, seal, candidate, study, _, approval = approved_fixture
    path = f"/{study}/holdout-evaluation"
    assert post(credits, path + "/renew", {**approval, **key()}).status_code == 409
    elapsed = advance_past_approval(monkeypatch)
    with pytest.raises(ValueError, match="approval expired"):
        ev.run(data, plan, pin, seal, candidate, fixture=True)
    body = {**approval, **key(), "valid_until": (elapsed + timedelta(hours=1)).isoformat()}
    login_owner(credits)
    assert post(credits, path + "/renew", body).status_code == 403
    login(credits, "aggregate-fixture-custodian")
    for field in ("plan_sha256", "candidate_manifest_sha256", "seal_sha256", "consent_sha256"):
        assert post(credits, path + "/renew", {**body, field: "0" * 64}).status_code == 409
    assert post(credits, path + "/approve", body).status_code == 409
    for _ in range(2):
        response = post(credits, path + "/renew", body)
        assert response.status_code == 200, response.text

    with data.sessions() as session:
        original = session.scalar(select(StudyAudit).where(StudyAudit.action == APPROVED))
        (renewed,) = list(session.scalars(select(StudyAudit).where(StudyAudit.action == RENEWED)))
        assert renewed.details["previous_approval_id"] == str(original.id)
        assert original.details["valid_until"] != renewed.details["valid_until"]
        renewal_id = str(renewed.id)

    report = ev.run(data, plan, pin, seal, candidate, fixture=True)
    assert ev.run(data, plan, pin, seal, candidate, fixture=True) == report
    with data.sessions() as session:
        attempt = session.scalar(select(StudyAudit).where(StudyAudit.action == STARTED))
        assert attempt.details["approval_id"] == renewal_id

    after_renewal = elapsed + timedelta(hours=2)
    monkeypatch.setattr(control, "now", lambda: after_renewal)
    monkeypatch.setattr(ev, "now", lambda: after_renewal)
    body = {**body, **key(), "valid_until": (after_renewal + timedelta(hours=1)).isoformat()}
    login(credits, "aggregate-fixture-custodian")
    assert post(credits, path + "/renew", body).status_code == 409
    with pytest.raises(ValueError, match="approval expired"):
        ev.run(data, plan, pin, seal, candidate, fixture=True)


@pytest.mark.parametrize("reason", ["withdrawal", "changed_vote", "retention", "failed_attempt"])
def test_renewal_refuses_invalidated_holdout(credits, approved_fixture, monkeypatch, reason):
    data, plan, pin, seal, candidate, study, photos, approval = approved_fixture
    if reason == "failed_attempt":

        class FailingExtractor:
            def extract_batch(self, payloads):
                raise RuntimeError("fixture inference failure")

        monkeypatch.setattr(ev, "create_extractor", lambda *args: FailingExtractor())
        with pytest.raises(RuntimeError, match="fixture inference failure"):
            ev.run(data, plan, pin, seal, candidate, fixture=True)
        with data.sessions() as session:
            assert session.scalar(select(StudyAudit.id).where(StudyAudit.action == STARTED))
            assert (
                session.scalar(select(StudyAudit.id).where(StudyAudit.action == COMPLETED)) is None
            )

    elapsed = advance_past_approval(monkeypatch)
    if reason == "withdrawal":
        login(credits, "aggregate-fixture-person-0")
        assert post(credits, f"/{study}/withdraw", key()).status_code == 200
    elif reason == "changed_vote":
        with data.sessions.begin() as session:
            vote = session.scalar(select(Assignment).where(Assignment.photo_id == photos[0]))
            vote.score = vote.score % 5 + 1
    elif reason == "retention":
        with data.sessions.begin() as session:
            session.get(Photo, photos[0]).expires_at = elapsed + timedelta(minutes=5)
    login(credits, "aggregate-fixture-custodian")
    body = {**approval, **key(), "valid_until": (elapsed + timedelta(hours=1)).isoformat()}
    assert post(credits, f"/{study}/holdout-evaluation/renew", body).status_code == 409
    with data.sessions() as session:
        assert session.scalar(select(StudyAudit.id).where(StudyAudit.action == RENEWED)) is None
