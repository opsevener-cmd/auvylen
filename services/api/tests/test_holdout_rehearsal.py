"""End-to-end holdout rehearsal through the real HTTP routes.

Simulated accounts and generated RGB noise only. The candidate is a constant function
written by hand: nothing is trained, and no result says anything about a real model.
"""

import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from io import BytesIO
from types import SimpleNamespace
from urllib.parse import quote
from uuid import UUID

import numpy as np
import pytest
from aevyra_api.commercial.models import now
from aevyra_api.credits.models import User
from aevyra_api.studies import holdout_control
from aevyra_api.studies import holdout_evaluation as ev
from aevyra_api.studies import service as studies_service
from aevyra_api.studies.models import Assignment, Photo, Receipt, Study, StudyAudit
from aevyra_contracts import studies as limits
from aevyra_inference.extractors import BASELINE, dimension
from aevyra_inference.native import NativeHead
from aevyra_inference.native_checkpoint import new_manifest, write
from aevyra_inference.native_data import Collection
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select, text, update
from test_credits import PASSWORD, TestLimiter, csrf_headers, register
from test_credits import credits as credits
from test_studies import BASE, TEXT_EN, TEXT_ZH, key, setup

SECRET_FIELDS = ("score", "mean", "verification", "login", "public_user", "photo_id", "member")


def noise(seed):
    """Generated pixels, never a person."""
    pixels = np.random.default_rng(seed).integers(0, 256, (240, 240, 3), dtype=np.uint8)
    output = BytesIO()
    Image.fromarray(pixels).save(output, "PNG")
    return output.getvalue()


class Campaign:
    """Every simulated person keeps their own signed-in client, as in a real browser."""

    def __init__(self, base, tmp_path, *, raters=3, retention=30):
        self.base, self.sessions, self.app = base, base.sessions, base.client.app
        self.data = setup(base, tmp_path)
        self.settings = self.data.settings
        self.settings.study_export_min_raters = raters
        self.settings.private_model_root = tmp_path / "models"
        self.owner, self.owner_id = base.client, None
        self.people, self.members, self.photos = {}, {}, {}
        self.keeper = self.account("keeper")
        body = {
            **key(),
            "title": "Simulated holdout rehearsal",
            "partition": "holdout",
            "custodian_public_id": self.keeper.public_id,
            "fixture_only": True,
            "retention_days": retention,
        }
        response = self.post("owner", "", body)
        assert response.status_code == 201, response.text
        self.study = response.json()["id"]
        self.publish(1)
        assert self.join("keeper", "custodian").status_code == 200

    def account(self, name):
        client = TestClient(self.app)
        self.app.state.rate_limiter = TestLimiter()  # Many simulated people share one address.
        account = register(client, f"rehearsal-{name}")
        client.public_id = account["public_user_id"]
        self.people[name] = client
        return client

    def client(self, name):
        if name == "owner":
            return self.owner
        return self.people[name] if name in self.people else self.account(name)

    def post(self, name, path, body=None):
        client = self.client(name)
        body = key() if body is None else body
        return client.post(BASE + path, json=body, headers=csrf_headers(client))

    def get(self, name, path=""):
        return self.client(name).get(f"{BASE}/{self.study}{path}")

    def view(self, name):
        response = self.get(name)
        assert response.status_code == 200, response.text
        return response.json()

    def progress(self, name="keeper"):
        return self.view(name)["holdout_progress"]

    def publish(self, version):
        body = {
            **key(),
            "text_en": f"{TEXT_EN} Version {version}.",
            "text_zh": f"{TEXT_ZH}第{version}版。",
            "contact_en": "Simulated operator",
            "contact_zh": "模拟负责人",
            "rights_reference": f"generated-fixture-{version}",
        }
        response = self.post("owner", f"/{self.study}/consent", body)
        assert response.status_code == 200, response.text

    def action(self, name, action):
        body = {**key(), "action": action, "reason": "Simulated rehearsal"}
        return self.post(name, f"/{self.study}/action", body)

    def join(self, name, role, **changes):
        consent = self.view(name)["consent"]
        body = {
            "study_id": self.study,
            "consent_id": consent["id"],
            "consent_sha256": consent["sha256"],
            "role": role,
            "adult_confirmed": True,
            "voluntary": True,
            "understood": True,
            "research_permission": True,
            "fixture_confirmed": True,
            "independence_confirmed": role != "custodian",
            **changes,
        }
        response = self.post(name, "/join", body)
        if response.status_code == 200:
            self.members[name, role] = response.json()["member_id"]
        return response

    def verify(self, name, role, *, by="keeper", reference=None, approved=True):
        body = {
            **key(),
            "approved": approved,
            "verification_reference": reference or f"simulated-{name}",
        }
        return self.post(by, f"/{self.study}/members/{self.members[name, role]}/review", body)

    def upload(self, name, seed):
        client = self.client(name)
        meta = {
            **key(),
            "self_portrait": True,
            "adult_confirmed": True,
            "rights_confirmed": True,
            "fixture_confirmed": True,
            "pose": "frontal",
            "lighting": "diffuse",
        }
        headers = {
            **csrf_headers(client),
            "Content-Type": "image/png",
            "X-Upload-Metadata": quote(json.dumps(meta)),
        }
        return client.post(f"{BASE}/{self.study}/photos", content=noise(seed), headers=headers)

    def review(self, photo, *, by="keeper", approved=True):
        body = {**key(), "approved": approved, "reason": "Generated picture"}
        return self.post(by, f"/{self.study}/photos/{photo}/review", body)

    def contribute(self, name, seed):
        assert self.join(name, "contributor").status_code == 200
        assert self.verify(name, "contributor").status_code == 200
        response = self.upload(name, seed)
        assert response.status_code == 201, response.text
        self.photos[name] = response.json()["id"]
        assert self.review(self.photos[name]).status_code == 200

    def add_rater(self, name):
        assert self.join(name, "rater").status_code == 200
        assert self.verify(name, "rater").status_code == 200

    def rate(self, name, score):
        """Rate everything offered, through assignment, image, view and save."""
        done = []
        self.app.state.rate_limiter = TestLimiter()
        while True:
            response = self.post(name, f"/{self.study}/assignments")
            assert response.status_code == 200, response.text
            if response.json() is None:
                return done
            path = f"/{self.study}/assignments/{response.json()['id']}"
            assert self.client(name).get(f"{BASE}{path}/content").status_code == 200
            assert self.post(name, f"{path}/view").status_code == 200
            with self.sessions.begin() as session:  # Test clock for the two-second minimum.
                row = session.get(Assignment, UUID(response.json()["id"]))
                row.viewed_at = now() - timedelta(seconds=3)
                done.append((str(row.photo_id), row.repeat))
            saved = self.post(name, f"{path}/rating", {"score": score, "skip": False})
            assert saved.status_code == 200, saved.text

    def candidate(self):
        """A hand-written constant scorer and its fixed plan, both made before any upload."""
        size = dimension(BASELINE)
        head = NativeHead(np.zeros(size), np.ones(size), np.zeros(size), 3.0)
        proof = {
            k: "generated"
            for k in (
                "image_license",
                "annotation_license",
                "subject_release",
                "training_permission",
                "derived_weight_permission",
                "reviewer",
            )
        }
        collection = Collection(
            name="CONSTANT TEST FUNCTION, NOT A MODEL",
            synthetic=True,
            encoder_rights_review="generated",
            annotator_population="none",
            rating_protocol_reference="none",
            rights={"generated": {**proof, "adult_confirmed": True, "research_allowed": True}},
        )
        digest = hashlib.sha256(b"no training data").hexdigest()
        self.candidate_dir = self.settings.private_model_root / "candidate"
        manifest = new_manifest(BASELINE, collection, digest, head, {})
        model = write(self.candidate_dir, head, manifest)
        self.plan = ev.Plan(
            study_id=UUID(self.study),
            candidate_manifest_sha256=model,
            development_collection_sha256=digest,
            encoder=BASELINE,
            training_mean=3.0,
            training_median=3.0,
            development_photo_fingerprints=[digest],
            development_review_reference="generated-only",
        )
        self.plan_bytes = self.plan.model_dump_json().encode()
        self.pins = {
            "plan_sha256": hashlib.sha256(self.plan_bytes).hexdigest(),
            "candidate_manifest_sha256": model,
        }

    def register_plan(self, by="keeper"):
        path = f"/{self.study}/holdout-evaluation/plan"
        return self.post(by, path, {**key(), **self.pins})

    def approve(self, by="keeper", *, renew=False, **changes):
        body = {
            **key(),
            **self.pins,
            "seal_sha256": self.view("owner")["seal_sha256"] or "0" * 64,
            "consent_sha256": self.view("owner")["consent"]["sha256"],
            "consent_review_reference": "generated-review",
            "independence_review_reference": "generated-review",
            "valid_until": (now() + timedelta(hours=2)).isoformat(),
            "reviewed_evaluation_only": True,
            **changes,
        }
        action = "renew" if renew else "approve"
        return self.post(by, f"/{self.study}/holdout-evaluation/{action}", body)

    def evaluate(self, **options):
        seal = self.view("owner")["seal_sha256"] or self.seal
        pin = self.pins["plan_sha256"]
        return ev.run(self.data, self.plan, pin, seal, self.candidate_dir, fixture=True, **options)

    def seal_holdout(self):
        assert self.action("owner", "close").status_code == 200
        response = self.action("keeper", "seal")
        assert response.status_code == 200, response.text
        self.seal = response.json()["value"]
        return self.seal

    def files(self):
        root = self.settings.private_upload_root / "study-holdout" / self.study
        return len(list(root.iterdir())) if root.exists() else 0


def detail(response):
    return response.status_code, response.json()["detail"]


def fill(campaign, people, raters):
    """Plan first, then collect one approved portrait each and every independent rating."""
    campaign.candidate()
    assert campaign.register_plan().status_code == 200
    assert campaign.action("owner", "open").status_code == 200
    for i in range(people):
        campaign.contribute(f"person-{i}", i)
    for j in range(raters):
        campaign.add_rater(f"rater-{j}")
        campaign.rate(f"rater-{j}", 1 + j % 5)
    return campaign


@pytest.fixture
def small(credits, tmp_path):
    """The smallest holdout that the evaluator accepts: five people, three raters."""
    return fill(Campaign(credits, tmp_path), 5, 3)


def full_rehearsal(campaign):
    """The campaign target: 30 people with five independent primary ratings each."""
    fill(campaign, 30, 5)
    state = campaign.progress()
    assert (state["subjects_complete"], state["target_subjects"]) == (30, 30)
    assert (state["target_ratings"], state["ratings_missing"]) == (5, 0)
    with campaign.sessions() as session:
        primary = session.execute(
            select(Assignment.photo_id, func.count(Assignment.member_id.distinct()))
            .where(Assignment.status == "SAVED", Assignment.repeat.is_(False))
            .group_by(Assignment.photo_id)
        ).all()
        repeats = session.scalar(
            select(func.count()).select_from(Assignment).where(Assignment.repeat.is_(True))
        )
    # Every portrait has exactly five different raters; blind repeats are separate.
    assert sorted(count for _, count in primary) == [5] * 30
    assert repeats == 30
    campaign.seal_holdout()


def test_full_size_campaign_reaches_a_sealed_aggregate(credits, tmp_path):
    campaign = Campaign(credits, tmp_path, raters=5, retention=90)
    full_rehearsal(campaign)
    assert campaign.approve().status_code == 200
    ready = campaign.evaluate(preflight=True)
    assert (ready["photos"], ready["subjects"], ready["primary_ratings"]) == (30, 30, 150)
    report = campaign.evaluate()
    assert (report["photos"], report["subjects"], report["primary_ratings"]) == (30, 30, 150)
    for flag in ("release_eligible", "commercial_clearance", "consumer_enabled"):
        assert report[flag] is False
    assert report["synthetic_rehearsal"] is True and report["s1_sample_floor_met"] is False
    # Nobody sees the result on the study page, only that it exists.
    for name in ("owner", "keeper"):
        state = campaign.progress(name)
        assert state["evaluation"]["stage"] == "completed"
        assert "report" not in json.dumps(state) and "mae" not in json.dumps(state)
    assert campaign.get("owner", "/audit").status_code == 403
    latest = campaign.get("keeper", "/audit").json()[0]
    assert latest["details"]["report"] == report


def test_consent_and_independence_are_required_and_receipts_are_kept(credits, tmp_path):
    c = Campaign(credits, tmp_path)
    c.account("person")
    assert c.get("person").status_code == 404  # Invisible until collection opens.
    assert c.action("owner", "open").status_code == 200
    for field in ("adult_confirmed", "voluntary", "understood", "research_permission"):
        assert c.join("person", "contributor", **{field: False}).status_code == 422
    assert detail(c.join("person", "contributor", independence_confirmed=False)) == (
        422,
        "study_independence_required",
    )
    assert detail(c.join("person", "contributor", consent_sha256="0" * 64)) == (
        409,
        "study_consent_changed",
    )
    assert c.get("person", "/receipts").status_code == 404
    assert c.join("person", "contributor").status_code == 200
    # Consent alone never permits an upload or a rating.
    assert detail(c.upload("person", 1)) == (403, "study_member_approval_required")
    assert c.join("person", "rater").status_code == 200
    assert detail(c.post("person", f"/{c.study}/assignments"))[0] == 403
    assert len(c.get("person", "/receipts").json()) == 2


def test_verification_blocks_duplicates_and_changed_identities(credits, tmp_path):
    c = Campaign(credits, tmp_path)
    assert c.action("owner", "open").status_code == 200
    for name in ("one", "two"):
        assert c.join(name, "contributor").status_code == 200
    assert c.verify("one", "contributor", reference="same-human").status_code == 200
    duplicate = c.verify("two", "contributor", reference="SAME-HUMAN")
    assert detail(duplicate) == (409, "study_duplicate_person")
    changed = c.verify("one", "contributor", reference="someone-else")
    assert detail(changed) == (409, "study_duplicate_person")
    assert c.upload("one", 7).status_code == 201
    # The same picture is refused, also from another verified person.
    assert c.verify("two", "contributor", reference="other-human").status_code == 200
    assert detail(c.upload("two", 7)) == (409, "study_duplicate_image")


def test_assignments_are_blind_independent_and_never_ones_own_portrait(credits, tmp_path):
    c = Campaign(credits, tmp_path)
    assert c.action("owner", "open").status_code == 200
    c.contribute("both", 1)
    c.contribute("other", 2)
    c.add_rater("both")
    assert [photo for photo, _ in c.rate("both", 4)] == [c.photos["other"]]
    c.add_rater("rater")
    assignment = c.post("rater", f"/{c.study}/assignments").json()
    # An assignment names no portrait, person or earlier score.
    assert set(assignment) == {"id", "expires_at", "not_before"}
    path = f"/{c.study}/assignments/{assignment['id']}"
    for name in ("both", "other", "keeper", "owner", "outsider"):
        assert c.client(name).get(f"{BASE}{path}/content").status_code in (403, 404), name
        rating = c.post(name, f"{path}/rating", {"score": 5, "skip": False})
        assert rating.status_code in (403, 404), name
    # A pending portrait is never handed out.
    assert c.join("late", "contributor").status_code == 200
    assert c.verify("late", "contributor").status_code == 200
    pending = c.upload("late", 3).json()["id"]
    assert pending not in [photo for photo, _ in c.rate("rater", 2)]
    # Closing cancels open work.
    assert c.review(pending).status_code == 200
    live = c.post("rater", f"/{c.study}/assignments").json()["id"]
    assert c.action("owner", "close").status_code == 200
    late = c.post("rater", f"/{c.study}/assignments/{live}/rating", {"score": 3, "skip": False})
    assert detail(late) == (409, "study_assignment_expired")
    for response in (c.post("rater", f"/{c.study}/assignments"), c.upload("late", 4)):
        assert detail(response) == (409, "study_closed")
    assert c.get("too-late").status_code == 404


def test_custodian_controls_hold_for_every_other_role(small):
    c = small
    c.account("outsider")
    others = ("owner", "person-0", "rater-0", "outsider")
    member, photo = c.members["person-1", "contributor"], c.photos["person-1"]
    for name in others:
        assert c.verify("person-1", "contributor", by=name).status_code in (403, 404), name
        assert c.review(photo, by=name).status_code == 403, name
        assert c.get(name, f"/photos/{photo}/content").status_code == 403, name
        for path in ("/audit", "/quality"):
            assert c.get(name, path).status_code == 403, name
        assert c.register_plan(by=name).status_code == 403, name
        assert c.approve(by=name).status_code == 403, name
        assert c.action(name, "seal").status_code == 403, name
    # The Owner sees counts and nothing that identifies a person or a score.
    seen = c.view("owner")
    assert seen["members"] == [] and seen["photos"] == []
    text = json.dumps(seen["holdout_progress"])
    assert member not in text and photo not in text
    assert not [f for f in SECRET_FIELDS if f'"{f}"' in text]
    assert c.view("person-0")["holdout_progress"] is None
    # The custodian cannot run the study, take part in it, or export it.
    for action in ("open", "pause", "close", "rotate_invite"):
        assert c.action("keeper", action).status_code == 403
    for role in ("contributor", "rater"):
        assert detail(c.join("keeper", role)) == (409, "study_custodian_role")
    for name in ("owner", "keeper"):
        export = {**key(), "include_adjusted": False}
        assert c.post(name, f"/{c.study}/exports", export).status_code in (403, 409, 422), name
    assert TestClient(c.app).get(f"{BASE}/{c.study}").status_code == 401


def test_sealing_is_final_and_evaluation_needs_custody_approval(small):
    c = small
    assert c.action("keeper", "seal").status_code == 409  # Still open.
    assert detail(c.approve())[1] == "holdout_evaluation_not_committed"
    c.seal_holdout()
    assert c.action("owner", "open").status_code == 409
    assert c.action("keeper", "seal").status_code == 409
    assert c.verify("rater-0", "rater", approved=False).status_code == 409
    assert c.review(c.photos["person-0"], approved=False).status_code == 409
    with pytest.raises(ValueError, match="commitments"):
        c.evaluate()
    assert c.approve(seal_sha256="0" * 64).status_code == 409
    assert c.approve(valid_until=(now() + timedelta(hours=25)).isoformat()).status_code == 409
    assert c.approve(consent_review_reference="[REFERENCE]").status_code == 422
    assert c.progress()["evaluation"]["stage"] == "registered"
    assert c.approve().status_code == 200
    # Initial approval cannot be replaced through the approve route.
    assert detail(c.approve())[1] == "holdout_evaluation_already_committed"
    state = c.progress("owner")
    assert state["evaluation"]["stage"] == "approved" and state["seal_broken"] is False
    assert c.evaluate()["photos"] == 5


def test_retention_expiry_breaks_the_seal_and_removes_files(small):
    c = small
    c.seal_holdout()
    assert c.approve().status_code == 200
    assert c.files() == 5
    photo = UUID(c.photos["person-2"])
    with c.sessions.begin() as session:  # Test clock: one portrait reaches its retention date.
        session.get(Photo, photo).expires_at = now() - timedelta(seconds=1)
    # Before the worker runs, the portrait is already unreadable and the seal unusable.
    assert c.get("keeper", f"/photos/{photo}/content").status_code == 404
    state = c.progress()
    assert state["seal_broken"] is True and state["portraits_complete"] == 4
    with pytest.raises(ValueError):
        c.evaluate()
    c.data.purge()
    assert c.files() == 4
    view = c.view("owner")
    assert (view["status"], view["seal_sha256"]) == ("CLOSED", None)
    assert view["holdout_progress"]["seal_broken"] is True
    with c.sessions() as session:
        row = session.get(Photo, photo)
        assert (row.review, row.artifact_id, row.sha256) == ("DELETED", None, None)
        scores = select(Assignment.score).where(Assignment.photo_id == photo)
        assert set(session.scalars(scores)) == {None}
    assert c.action("keeper", "seal").status_code == 409  # Never resealed.
    assert c.action("owner", "open").status_code == 409


@pytest.mark.parametrize("leaver", ["person-3", "rater-1", "keeper"])
def test_withdrawal_after_sealing_stops_evaluation(small, leaver):
    c = small
    c.seal_holdout()
    assert c.approve().status_code == 200
    c.settings.study_collection_enabled = False  # Withdrawal works with collection off.
    assert c.post(leaver, f"/{c.study}/withdraw").status_code == 200
    c.settings.study_collection_enabled = True
    c.data.purge()
    assert c.files() == (4 if leaver == "person-3" else 5)
    assert c.progress("owner")["seal_broken"] is True
    with pytest.raises((ValueError, ev.DomainError)):
        c.evaluate()
    # The minimal consent evidence stays; the person cannot rejoin.
    role = {"person-3": "contributor", "rater-1": "rater", "keeper": "custodian"}[leaver]
    with c.sessions() as session:
        member = UUID(c.members[leaver, role])
        assert session.scalar(select(Receipt.id).where(Receipt.member_id == member))
    if leaver == "keeper":
        assert c.get("keeper", "/audit").status_code == 403


def test_withdrawal_before_sealing_only_removes_that_person(small):
    c = small
    assert c.post("person-4", f"/{c.study}/withdraw").status_code == 200
    state = c.progress()
    assert (state["subjects_complete"], state["portraits_approved"]) == (4, 4)
    assert detail(c.join("person-4", "contributor")) == (409, "study_withdrawn")
    c.contribute("replacement", 99)
    for j in range(3):
        c.rate(f"rater-{j}", 2)
    assert c.progress()["subjects_complete"] == 5
    c.seal_holdout()
    assert c.approve().status_code == 200
    assert c.evaluate()["subjects"] == 5


def test_changed_consent_never_leaves_a_seal_that_cannot_be_evaluated(small):
    """Found in rehearsal: collection sealed records that the evaluator always refuses."""
    c = small
    c.publish(2)
    state = c.progress()
    assert (state["subjects_complete"], state["portraits_superseded"]) == (0, 5)
    assert c.action("owner", "close").status_code == 200
    assert detail(c.action("keeper", "seal")) == (409, "study_no_eligible_data")
    assert c.action("owner", "open").status_code == 200
    assert detail(c.upload("person-0", 50)) == (409, "study_consent_changed")
    for i in range(5):
        assert c.join(f"person-{i}", "contributor").status_code == 200
    for j in range(3):
        assert c.join(f"rater-{j}", "rater").status_code == 200
    # Old portraits are not handed out again. New ones collect new ratings.
    assert c.rate("rater-0", 3) == []
    for i in range(5):
        old = c.photos[f"person-{i}"]
        assert c.post(f"person-{i}", f"/{c.study}/photos/{old}/delete").status_code == 200
        response = c.upload(f"person-{i}", i)  # The same picture, under the new consent.
        assert response.status_code == 201, response.text
        assert c.review(response.json()["id"]).status_code == 200
    for j in range(3):
        c.rate(f"rater-{j}", 1 + j)
    assert c.progress()["subjects_complete"] == 5
    c.seal_holdout()
    assert c.approve().status_code == 200
    assert c.evaluate()["photos"] == 5


def test_closed_accounts_are_left_out_before_sealing_and_break_a_seal_after(small):
    c = small

    def disable(name):
        with c.sessions.begin() as session:
            session.execute(
                update(User)
                .where(User.public_user_id == c.people[name].public_id)
                .values(disabled_at=now())
            )

    c.contribute("spare", 60)
    for j in range(3):
        c.rate(f"rater-{j}", 2)
    disable("person-0")
    assert c.progress()["subjects_complete"] == 5
    c.seal_holdout()
    assert c.approve().status_code == 200
    assert c.evaluate(preflight=True)["photos"] == 5
    disable("person-1")
    assert c.progress("owner")["seal_broken"] is True
    with pytest.raises(ValueError):
        c.evaluate()


def test_plan_must_come_first_and_limits_match(credits, tmp_path, monkeypatch):
    c = Campaign(credits, tmp_path)
    c.candidate()
    assert c.action("owner", "open").status_code == 200
    c.contribute("person", 1)
    assert detail(c.register_plan()) == (409, "holdout_plan_must_precede_photos")
    assert c.progress()["evaluation"]["stage"] == "none"
    # Collection and evaluation share one definition of each limit.
    assert holdout_control.REAL_MIN_SUBJECTS == limits.HOLDOUT_TARGET_SUBJECTS == 30
    assert holdout_control.MAX_PHOTOS == limits.HOLDOUT_MAX_PORTRAITS == 300
    with c.sessions() as session:
        study = session.get(Study, UUID(c.study))
        for fixture, floor, expected in ((True, 3, 3), (False, 3, 5), (False, 7, 7)):
            study.fixture_only, c.settings.study_export_min_raters = fixture, floor
            assert c.data.holdout_min_raters(study) == expected
            assert holdout_control.min_raters(c.settings, study) == expected
        session.rollback()
    # More portraits than the evaluator accepts are refused before the permanent seal.
    c.settings.study_export_min_raters = 3
    c.contribute("second", 2)
    for j in range(3):
        c.add_rater(f"rater-{j}")
        c.rate(f"rater-{j}", 3)
    monkeypatch.setattr("aevyra_api.studies.service.HOLDOUT_MAX_PORTRAITS", 1)
    assert c.action("owner", "close").status_code == 200
    assert detail(c.action("keeper", "seal")) == (409, "study_holdout_too_large")


@pytest.mark.integration
def test_postgres_full_campaign_and_evaluator_command(tmp_path, monkeypatch):
    """The same 30-person campaign on PostgreSQL, then the real command in a new process."""
    from aevyra_api.config import Settings
    from aevyra_api.main import create_app
    from test_postgres_commercial import postgres_services

    with postgres_services() as (sessions, _, _, _):
        settings = Settings(api_environment="test", _env_file=None)
        application = create_app(settings)
        application.state.sessions, application.state.settings = sessions, settings
        application.state.rate_limiter = TestLimiter()
        base = SimpleNamespace(client=TestClient(application), sessions=sessions)
        campaign = Campaign(base, tmp_path, raters=5, retention=90)
        full_rehearsal(campaign)
        with sessions() as session:
            schema = session.scalar(text("SELECT current_schema()"))
        # The command's own main(), pointed at this test's randomized schema.
        launcher = (
            "import os, sys; from datetime import datetime; from sqlalchemy import event; "
            "from aevyra_api.studies import holdout_control, holdout_evaluation as ev; "
            "make = ev.build_engine\n"
            "if clock := os.environ.get('HOLDOUT_REHEARSAL_CLOCK'):\n"
            "    ev.now = holdout_control.now = lambda: datetime.fromisoformat(clock)\n"
            "def build(settings):\n"
            "    if '--readiness-only' in sys.argv:\n"
            "        raise AssertionError('Readiness must not open the study database')\n"
            "    engine = make(settings)\n"
            "    @event.listens_for(engine, 'connect')\n"
            "    def path(connection, _):\n"
            f"        connection.execute('SET search_path TO {schema}'); connection.commit()\n"
            "    return engine\n"
            "ev.build_engine = build; sys.exit(ev.main())"
        )
        url = sessions.kw["bind"].url
        environment = {
            **os.environ,
            "API_ENVIRONMENT": "test",
            "RESEARCH_MODE": "true",
            "STUDY_COLLECTION_ENABLED": "true",
            "STUDY_EXPORT_MIN_RATERS": "5",
            "PRIVATE_UPLOAD_ROOT": str(settings.private_upload_root),
            "PRIVATE_MODEL_ROOT": str(settings.private_model_root),
            "DATABASE_URL": url.render_as_string(hide_password=False),
        }

        def command(*extra, mode="fixture"):
            return subprocess.run(
                [
                    sys.executable,
                    "-c",
                    launcher,
                    *("--mode", mode, "--plan-sha256", campaign.pins["plan_sha256"]),
                    *(() if "--readiness-only" in extra else ("--seal-sha256", campaign.seal)),
                    *("--candidate-dir", str(campaign.candidate_dir), *extra),
                ],
                input=campaign.plan_bytes,
                capture_output=True,
                env=environment,
                cwd=tmp_path,
                timeout=300,
            )

        technical = command("--readiness-only")
        assert technical.returncode == 0, technical.stderr.decode()[-500:]
        assert json.loads(technical.stdout) == {
            "status": "technical_ready",
            "candidate_manifest_sha256": campaign.pins["candidate_manifest_sha256"],
            "authorization_checked": False,
            "fixture_only": True,
        }
        assert campaign.progress()["evaluation"]["stage"] == "registered"
        assert command("--preflight-only").returncode == 1
        # Advance approval time without jumping the fixture beyond the fresh sign-in window.
        assert (
            campaign.approve(valid_until=(now() + timedelta(seconds=30)).isoformat()).status_code
            == 200
        )
        original = campaign.progress()["evaluation"]
        assert original["stage"] == "approved"

        clock = datetime.fromisoformat(original["valid_until"]) + timedelta(seconds=1)
        monkeypatch.setattr(holdout_control, "now", lambda: clock)
        monkeypatch.setattr(studies_service, "now", lambda: clock)
        environment["HOLDOUT_REHEARSAL_CLOCK"] = clock.isoformat()
        assert campaign.progress()["evaluation"]["stage"] == "expired"
        expired = command("--preflight-only")
        assert expired.returncode == 1 and expired.stdout == b""
        keeper = campaign.client("keeper")
        login = keeper.post(
            "/api/v1/auth/login",
            json={"login_identifier": "rehearsal-keeper", "password": PASSWORD},
            headers=csrf_headers(keeper),
        )
        assert login.status_code == 200, login.text
        renewed_until = clock + timedelta(seconds=30)
        renewal = campaign.approve(renew=True, valid_until=renewed_until.isoformat())
        assert renewal.status_code == 200, renewal.text
        current = campaign.progress()["evaluation"]
        assert current["stage"] == "approved"
        assert datetime.fromisoformat(current["valid_until"]) == renewed_until
        assert current["previous_approval_id"] == original["approval_id"]
        audit = campaign.get("keeper", "/audit").json()
        renewed = next(row for row in audit if row["action"] == holdout_control.RENEWED)
        assert renewed["id"] == current["approval_id"]
        assert renewed["details"]["previous_approval_id"] == original["approval_id"]
        owner_state = campaign.progress("owner")["evaluation"]
        assert owner_state["valid_until"] == current["valid_until"]
        assert owner_state["approval_id"] is None and owner_state["previous_approval_id"] is None
        assert campaign.get("owner", "/audit").status_code == 403

        refused = command(mode="real")
        assert refused.returncode == 1 and refused.stdout == b""
        ready = command("--preflight-only")
        assert ready.returncode == 0, ready.stderr.decode()[-500:]
        assert json.loads(ready.stdout)["primary_ratings"] == 150
        first, second = command(), command()
        assert first.returncode == 0, first.stderr.decode()[-500:]
        assert first.stdout == second.stdout  # Retrieved, not evaluated twice.
        report = json.loads(first.stdout)
        assert report["subjects"] == 30 and report["release_eligible"] is False
        assert not any(photo in first.stdout.decode() for photo in campaign.photos.values())
        with sessions() as session:
            started = select(func.count()).select_from(StudyAudit)
            started = started.where(StudyAudit.action == holdout_control.STARTED)
            assert session.scalar(started) == 1
        clock = renewed_until + timedelta(seconds=1)
        environment["HOLDOUT_REHEARSAL_CLOCK"] = clock.isoformat()
        assert campaign.progress()["evaluation"]["stage"] == "completed"
        assert detail(
            campaign.approve(renew=True, valid_until=(clock + timedelta(hours=1)).isoformat())
        ) == (409, "holdout_evaluation_attempted")
        assert command().returncode == 1
        assert campaign.post("person-0", f"/{campaign.study}/withdraw").status_code == 200
        assert campaign.progress()["seal_broken"] is True
        late = command()
        assert late.returncode == 1 and late.stdout == b""
        base.client.close()
