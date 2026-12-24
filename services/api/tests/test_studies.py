"""Authorized generated fixtures only. No real participants or customer photos."""

import csv
import json
from datetime import timedelta
from io import BytesIO
from urllib.parse import quote
from uuid import UUID, uuid4
from zipfile import ZipFile

import pytest
from aevyra_api.commercial.models import now
from aevyra_api.studies.models import (
    AIAnnotation,
    Assignment,
    Photo,
    Study,
    StudyAudit,
)
from aevyra_api.studies.service import Studies
from aevyra_inference.native_data import Collection, load_rows
from PIL import Image
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from test_credits import PASSWORD, csrf_headers, register
from test_credits import credits as credits
from test_owner import login_owner, owner

BASE = "/api/v1/research/studies"
TEXT_EN = (
    "Authorized fixture study. Adults volunteer portraits and independent subjective 1–5 ratings. "
    "Research cloud processing, training and private derived weights only; "
    "no consumer or commercial scoring. "
    "Withdrawal removes images and ratings, revokes exports; "
    "already downloaded copies cannot be recalled. "
    "Minimal consent, partition and audit evidence remains; no marketing, no identity inference."
)
TEXT_ZH = (
    "这是已获授权的测试研究。仅限成人自愿提供肖像并独立进行主观的1–5分评价。"
    "仅用于私密云端研究处理、训练及研究模型，不用于消费者或商业评分。"
    "可随时撤回并删除照片、评分，撤销导出；已经下载的副本无法远程收回。"
    "保留最少的同意、分区和审计记录，不营销，不推断身份。"
)


def post(credits, path, body):
    return credits.client.post(BASE + path, json=body, headers=csrf_headers(credits.client))


def key():
    return {"idempotency_key": str(uuid4())}


def setup(credits, tmp_path):
    s = credits.client.app.state.settings
    s.study_collection_enabled, s.research_mode = True, True
    s.study_export_min_raters = 3  # The floor; fixtures stay small.
    s.private_upload_root = tmp_path / "private"
    s.shared_proxy_rate_limits = True
    owner(credits)
    return Studies(credits.sessions, s)


def create(credits, *, partition="development", custodian=None, real=False):
    response = post(
        credits,
        "",
        {
            **key(),
            "title": "Authorized fixture study",
            "partition": partition,
            "custodian_public_id": custodian,
            "fixture_only": not real,
        },
    )
    assert response.status_code == 201, response.text
    study = response.json()["id"]
    response = post(
        credits,
        f"/{study}/consent",
        {
            **key(),
            "text_en": TEXT_EN,
            "text_zh": TEXT_ZH,
            "contact_en": "Fixture operator only",
            "contact_zh": "测试负责人",
            "rights_reference": "fixture-rights-v1",
        },
    )
    assert response.status_code == 200, response.text
    code = act(credits, study, "rotate_invite").json()["value"]
    if partition == "development":
        assert act(credits, study, "open").status_code == 200
    return study, code


def act(credits, study, action):
    return post(
        credits,
        f"/{study}/action",
        {**key(), "action": action, "reason": "Authorized fixture workflow"},
    )


def join(credits, code, role, name):
    account = register(credits.client, name)
    response = post(credits, "/resolve-invite", {"invite_code": code})
    assert response.status_code == 200, response.text
    info = response.json()
    consent = info["consent"]
    response = post(
        credits,
        "/join",
        {
            "invite_code": code,
            "consent_id": consent["id"],
            "consent_sha256": consent["sha256"],
            "role": role,
            "adult_confirmed": True,
            "voluntary": True,
            "understood": True,
            "research_permission": True,
            "fixture_confirmed": True,
            "independence_confirmed": info["partition"] == "holdout" and role != "custodian",
        },
    )
    assert response.status_code == 200, response.text
    return account, response.json()["member_id"]


def approve(credits, study, member, reference):
    login_owner(credits)
    response = post(
        credits,
        f"/{study}/members/{member}/review",
        {**key(), "approved": True, "verification_reference": reference},
    )
    assert response.status_code == 200, response.text


def login(credits, name):
    response = credits.client.post(
        "/api/v1/auth/login",
        json={"login_identifier": name, "password": PASSWORD},
        headers=csrf_headers(credits.client),
    )
    assert response.status_code == 200, response.text


def photo(credits, study, *, color=90, request_key=None):
    output = BytesIO()
    image = Image.new("RGB", (256, 320), (color, 100, 120))
    image.putpixel((128, 160), (200, 30, 20))
    image.save(output, "PNG")
    meta = {
        "idempotency_key": str(request_key or uuid4()),
        "self_portrait": True,
        "adult_confirmed": True,
        "rights_confirmed": True,
        "fixture_confirmed": True,
        "pose": "frontal",
        "lighting": "diffuse",
    }
    return credits.client.post(
        BASE + f"/{study}/photos",
        content=output.getvalue(),
        headers={
            **csrf_headers(credits.client),
            "Content-Type": "image/png",
            "X-Upload-Metadata": quote(json.dumps(meta)),
        },
    )


def rate(credits, study, value=4):
    response = post(credits, f"/{study}/assignments", key())
    assert response.status_code == 200, response.text
    assignment = response.json()
    assert assignment is not None
    aid = assignment["id"]
    image = credits.client.get(BASE + f"/{study}/assignments/{aid}/content")
    assert image.status_code == 200 and image.headers["cache-control"] == "no-store"
    assert post(credits, f"/{study}/assignments/{aid}/rating", {"score": value}).status_code == 429
    assert post(credits, f"/{study}/assignments/{aid}/view", key()).status_code == 200
    with credits.sessions.begin() as session:
        row = session.get(Assignment, UUID(aid))
        row.viewed_at = now() - timedelta(seconds=3)  # Test clock only, never live data.
    response = post(credits, f"/{study}/assignments/{aid}/rating", {"score": value})
    assert response.status_code == 200, response.text
    return aid


def test_collection_disabled_by_default_and_no_permissions_escalation(credits):
    register(credits.client, "ordinary-study-test")
    assert credits.client.get(BASE + "/status").json()["enabled"] is False
    assert credits.client.get(BASE).json() == []
    assert post(credits, "", {**key(), "title": "Blocked study"}).status_code == 403
    assert credits.client.post(BASE + "/join", json={}).status_code == 403


def test_ai_upload_and_mixed_export_keep_human_evidence_and_erase_with_photo(credits, tmp_path):
    data = setup(credits, tmp_path)
    study, code = create(credits)
    consent = credits.client.get(BASE + f"/{study}").json()["consent"]["sha256"]
    _, contributor = join(credits, code, "contributor", "ai-fixture-contributor")
    upload_url = f"/{study}/ai-annotations"
    assert post(credits, upload_url, {}).status_code == 403
    approve(credits, study, contributor, "ai-fixture-person")
    login(credits, "ai-fixture-contributor")
    photo_id = photo(credits, study).json()["id"]
    login_owner(credits)
    inventory_url = BASE + upload_url + "/photos"
    assert credits.client.get(inventory_url).status_code == 503
    data.settings.study_ai_import_enabled = True
    assert credits.client.get(inventory_url).json() == []
    assert (
        post(
            credits,
            f"/{study}/photos/{photo_id}/review",
            {**key(), "approved": True, "reason": "Generated fixture"},
        ).status_code
        == 200
    )
    inventory = credits.client.get(inventory_url)
    assert inventory.headers["cache-control"] == "no-store"
    assert inventory.json() == [{"photo_id": photo_id, "consent_sha256": consent}]
    row = {
        "photo_id": photo_id,
        "rater_id": "agent-1",
        "model_version": "fixture-model-v2",
        "protocol_version": "rubric-v1",
        "score": 2,
    }
    batch = {
        **key(),
        "annotations": [row, {**row, "rater_id": "agent-2"}, {**row, "rater_id": "agent-3"}],
        "reviewed_consent_sha256": [consent],
        "review_reference": "fixture-review-v1",
        "rights_confirmed": True,
    }
    assert (
        credits.client.post(BASE + upload_url, json=batch, headers={"Origin": "null"}).status_code
        == 403
    )
    assert post(credits, upload_url, {**batch, "reviewed_consent_sha256": ["0" * 64]}).json() == {
        "detail": "study_ai_consent_required"
    }
    assert (
        post(credits, upload_url, {**batch, "annotations": [{**row, "score": "2"}]}).status_code
        == 422
    )
    assert post(credits, upload_url, {**batch, "annotations": [row, row]}).status_code == 422
    assert (
        post(
            credits, upload_url, {**batch, "annotations": [row, {**row, "photo_id": str(uuid4())}]}
        ).status_code
        == 409
    )
    assert post(credits, upload_url, batch).json() == {"accepted": 3, "added": 3}
    assert post(credits, upload_url, batch).json() == {"accepted": 3, "added": 3}
    assert post(credits, upload_url, {**batch, **key()}).json() == {"accepted": 3, "added": 0}
    assert post(
        credits, upload_url, {**batch, **key(), "annotations": [{**row, "score": 5}]}
    ).json() == {"detail": "study_ai_rating_conflict"}
    assert act(credits, study, "close").status_code == 200
    export_url = f"/{study}/exports"
    assert post(credits, export_url, {**key(), "include_ai": True}).json() == {
        "detail": "study_no_eligible_data"
    }
    assert act(credits, study, "open").status_code == 200
    for index in range(3):
        name = f"human-ai-fixture-{index}"
        _, member = join(credits, code, "rater", name)
        approve(credits, study, member, name)
        login(credits, name)
        rate(credits, study, index + 3)
    login_owner(credits)
    assert act(credits, study, "close").status_code == 200
    raw = post(credits, export_url, key()).json()["id"]
    export_key = key()
    mixed = post(credits, export_url, {**export_key, "include_ai": True}).json()["id"]
    assert post(credits, export_url, {**export_key, "include_ai": True}).json()["id"] == mixed
    assert post(credits, export_url, export_key).status_code == 409
    with (
        ZipFile(BytesIO(credits.client.get(BASE + f"{export_url}/{raw}/content").content)) as human,
        ZipFile(
            BytesIO(credits.client.get(BASE + f"{export_url}/{mixed}/content").content)
        ) as both,
    ):
        assert "mixed-annotations.csv" not in human.namelist()
        assert all(
            human.read(name) == both.read(name)
            for name in ("labels.csv", "means.csv", "annotations.csv")
        )
        rows = list(csv.DictReader(both.read("mixed-annotations.csv").decode().splitlines()))
        assert {row["image"] for row in rows} == {f"images/{photo_id}.jpg"}
        assert {row["score"] for row in rows if row["source"] == "human"} == {"3", "4", "5"}
        ai = [row for row in rows if row["source"] == "ai"]
        assert [row["rater_id"] for row in ai] == ["agent-1", "agent-2", "agent-3"]
        assert {row["model_version"] for row in ai} == {"fixture-model-v2"}
        assert {row["review_reference"] for row in ai} == {"fixture-review-v1"}
    from aevyra_api.studies.exports import materialize

    root = tmp_path / "mixed"
    materialize(data, UUID(mixed), root)
    assert (root / "mixed-annotations.csv").is_file()
    assert (root / "images" / f"{photo_id}.jpg").is_file()
    login(credits, "ai-fixture-contributor")
    assert post(credits, f"/{study}/withdraw", key()).status_code == 200
    with credits.sessions() as session:
        assert session.scalar(select(func.count()).select_from(AIAnnotation)) == 0
    login_owner(credits)
    assert credits.client.get(BASE + f"{export_url}/{mixed}/content").status_code == 410


def test_full_fixture_collection_rating_export_and_withdrawal(credits, tmp_path):
    data = setup(credits, tmp_path)
    study, code = create(credits)
    _, contributor = join(credits, code, "contributor", "fixture-contributor")
    assert photo(credits, study).status_code == 403
    approve(credits, study, contributor, "fixture-person-1")
    login(credits, "fixture-contributor")
    request_key = uuid4()
    response = photo(credits, study, request_key=request_key)
    assert response.status_code == 201, response.text
    photo_id = response.json()["id"]
    assert photo(credits, study, request_key=request_key).json()["id"] == photo_id
    assert photo(credits, study).status_code == 409
    login_owner(credits)
    assert (
        post(
            credits,
            f"/{study}/photos/{photo_id}/review",
            {**key(), "approved": True, "reason": "Authorized generated test fixture"},
        ).status_code
        == 200
    )
    for i in range(3):
        _, member = join(credits, code, "rater", f"fixture-rater-{i}")
        approve(credits, study, member, f"fixture-independent-{i}")
        login(credits, f"fixture-rater-{i}")
        aid = rate(credits, study, 3 + i)
        assert (
            post(credits, f"/{study}/assignments/{aid}/rating", {"score": 3 + i}).status_code == 200
        )
        assert post(credits, f"/{study}/assignments/{aid}/rating", {"score": 1}).status_code == 409
        assert post(credits, f"/{study}/assignments", key()).json() is None
    login_owner(credits)
    assert act(credits, study, "close").status_code == 200
    raw_key = key()
    from unittest.mock import patch

    with patch(
        "aevyra_api.research.storage.PrivateArtifactStore.read",
        side_effect=AssertionError("Metadata snapshots must not read portrait bytes"),
    ):
        raw_response = post(credits, f"/{study}/exports", raw_key)
    assert raw_response.status_code == 201
    raw_id = raw_response.json()["id"]
    with ZipFile(
        BytesIO(credits.client.get(BASE + f"/{study}/exports/{raw_id}/content").content)
    ) as z:
        assert "adjusted.csv" not in z.namelist()
        assert not any(name.startswith("images/") for name in z.namelist())
    assert (
        post(credits, f"/{study}/exports", {**raw_key, "include_adjusted": True}).status_code == 409
    )
    response = post(credits, f"/{study}/exports", {**key(), "include_adjusted": True})
    assert response.status_code == 201, response.text
    export = response.json()["id"]
    archive = credits.client.get(BASE + f"/{study}/exports/{export}/content")
    assert archive.status_code == 200
    root = tmp_path / "export"
    from aevyra_api.studies.exports import materialize

    with ZipFile(BytesIO(archive.content)) as zipfile:
        assert not any(name.startswith("images/") for name in zipfile.namelist())
    materialize(data, UUID(export), root)
    # Corrupted source blocks private materialization and leaves no partial dataset.
    with credits.sessions() as session:
        source = session.get(Photo, UUID(photo_id))
        source_path = data.store(session.get(Study, UUID(study)))._path(
            UUID(study), source.artifact_id
        )
    original = source_path.read_bytes()
    source_path.write_bytes(b"corrupt generated fixture")
    with pytest.raises(ValueError, match="image integrity"):
        materialize(data, UUID(export), tmp_path / "partial-export")
    assert not (tmp_path / "partial-export").exists()
    source_path.write_bytes(original)
    # Preserve legacy v1 image-containing snapshots while new browser exports use v2.
    legacy = BytesIO()
    raw_archive = credits.client.get(BASE + f"/{study}/exports/{raw_id}/content").content
    with ZipFile(BytesIO(raw_archive)) as old, ZipFile(legacy, "w") as writer:
        info = json.loads(old.read("manifest.json"))
        info["format"] = "auvylen-study-export-v1"
        inventory = info.pop("private_images")
        for name in info["sha256"]:
            writer.writestr(name, old.read(name))
        import hashlib

        for name in inventory:
            image_bytes = (root / name).read_bytes()
            writer.writestr(name, image_bytes)
            info["sha256"][name] = hashlib.sha256(image_bytes).hexdigest()
        writer.writestr("manifest.json", json.dumps(info).encode())
    from aevyra_api.studies.models import StudyExport

    with credits.sessions.begin() as session:
        old_row = session.get(StudyExport, UUID(raw_id))
        data.export_store()._path(UUID(study), old_row.artifact_id).write_bytes(legacy.getvalue())
        old_row.sha256 = hashlib.sha256(legacy.getvalue()).hexdigest()
    materialize(data, UUID(raw_id), tmp_path / "legacy-export")
    assert (tmp_path / "legacy-export" / next(iter(inventory))).read_bytes() == original
    plan = Collection.model_validate_json((root / "collection.json").read_bytes())
    assert plan.synthetic and plan.rating_max == 5
    # Aesthetic-trainer handoff: real vote counts, never a distribution made from a mean.
    with (root / "labels.csv").open() as handle:
        label_rows = list(csv.reader(handle))
    assert label_rows[0] == ["image", "subject_id", *(f"votes_{k}" for k in range(1, 6))]
    assert label_rows[1][2:] == ["0", "0", "1", "1", "1"]
    from aevyra_inference.aesthetic_checkpoint import DatasetEvidence, rights_failures

    evidence = DatasetEvidence.model_validate_json((root / "plan.json").read_bytes())
    assert evidence.synthetic and not evidence.commercial_use_permitted
    assert rights_failures(evidence) == []  # Synthetic: the release gate refuses it separately.
    with pytest.raises(ValueError, match="Commercial confirmation"):
        materialize(
            data, UUID(export), tmp_path / "fixture-commercial", commercial_consents=frozenset("x")
        )
    assert not (tmp_path / "fixture-commercial").exists()
    payloads, subjects, labels, _, _ = load_rows(root / "means.csv", root, plan)
    assert len(payloads) == len(set(subjects)) == 1 and labels.tolist() == [4.0]
    assert len(list(csv.DictReader((root / "annotations.csv").open()))) == 3
    # One portrait cannot identify rater offsets: the adjusted label equals the plain mean.
    with pytest.raises(ValueError, match="Expected image"):
        load_rows(
            root / "adjusted.csv", root, plan
        )  # Full-development fitting cannot masquerade as heldout labels.
    adjusted = list(csv.DictReader((root / "adjusted.csv").open()))
    assert float(adjusted[0]["rating"]) == 4.0
    assert adjusted[0]["label_policy"] == "full-development-fit-not-evaluation"
    quality = json.loads((root / "reliability.json").read_text())
    assert quality["agreement"]["status"] == "insufficient_data"
    assert quality["rater_model"]["adjusted"] is False
    assert "fixture-rater" not in archive.content.decode("latin1")
    import hashlib

    manifest = json.loads((root / "manifest.json").read_text())
    assert not manifest["independent_external_holdout"]
    for name, digest in manifest["sha256"].items():
        assert hashlib.sha256((root / name).read_bytes()).hexdigest() == digest
    assert len(json.loads((root / "receipts.json").read_text())) == 4
    for digest, policy in json.loads((root / "consents.json").read_text()).items():
        if digest.startswith("consent-"):
            continue
        assert (
            hashlib.sha256(
                json.dumps(policy, sort_keys=True, ensure_ascii=False).encode()
            ).hexdigest()
            == digest
        )
    from aevyra_api.studies.models import StudyExport

    with credits.sessions.begin() as session:
        row = session.get(StudyExport, UUID(export))
        original_digest = row.sha256
        row.sha256 = "0" * 64
    assert credits.client.get(BASE + f"/{study}/exports/{export}/content").status_code == 503
    with credits.sessions.begin() as session:
        session.get(StudyExport, UUID(export)).sha256 = original_digest

    login(credits, "fixture-contributor")
    receipt = credits.client.get(BASE + f"/{study}/receipts")
    assert receipt.status_code == 200 and len(receipt.json()) == 1
    assert post(credits, f"/{study}/withdraw", key()).status_code == 200
    assert post(credits, f"/{study}/withdraw", key()).status_code == 200
    login_owner(credits)
    assert credits.client.get(BASE + f"/{study}/exports/{export}/content").status_code == 410
    from aevyra_api.commercial.state import DomainError

    with pytest.raises(DomainError, match="study_export_revoked"):
        materialize(data, UUID(export), tmp_path / "revoked-export")
    assert not (tmp_path / "revoked-export").exists()
    with credits.sessions() as session:
        assert session.get(Photo, UUID(photo_id)).artifact_id is None
        assert (
            session.scalar(
                select(func.count()).select_from(Assignment).where(Assignment.score.is_not(None))
            )
            == 0
        )
    assert not list(data.export_store().root.rglob("*/*"))


def test_consent_is_immutable_and_old_acceptance_cannot_authorize_new_work(credits, tmp_path):
    setup(credits, tmp_path)
    study, code = create(credits)
    _, member = join(credits, code, "rater", "fixture-consent-rater")
    approve(credits, study, member, "fixture-consent-person")
    assert (
        post(
            credits,
            f"/{study}/consent",
            {
                **key(),
                "text_en": TEXT_EN + " Version 2.",
                "text_zh": TEXT_ZH + " 第二版。",
                "contact_en": "Fixture operator",
                "contact_zh": "测试负责人",
                "rights_reference": "fixture-v2",
            },
        ).status_code
        == 200
    )
    assert act(credits, study, "open").status_code == 200
    login(credits, "fixture-consent-rater")
    assert post(credits, f"/{study}/assignments", key()).status_code == 409
    with pytest.raises(DBAPIError), credits.sessions.begin() as session:
        session.execute(text("UPDATE collection_consent_versions SET text_en='changed'"))
    with pytest.raises(DBAPIError), credits.sessions.begin() as session:
        session.execute(text("DELETE FROM collection_receipts"))
    with pytest.raises(DBAPIError), credits.sessions.begin() as session:
        session.execute(text("UPDATE collection_people SET partition='holdout'"))


def test_holdout_custody_partition_and_seal_are_not_owner_overrides(credits, tmp_path):
    data = setup(credits, tmp_path)
    data.settings.study_ai_import_enabled = True
    custodian = register(credits.client, "fixture-holdout-custodian")
    login_owner(credits)
    development, dev_code = create(credits)
    study, code = create(credits, partition="holdout", custodian=custodian["public_user_id"])
    assert act(credits, study, "open").status_code == 409
    login(credits, "fixture-holdout-custodian")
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
    login_owner(credits)
    assert act(credits, study, "open").status_code == 200
    _, contributor = join(credits, code, "contributor", "fixture-heldout-person")
    login(credits, "fixture-holdout-custodian")
    assert (
        post(
            credits,
            f"/{study}/members/{contributor}/review",
            {**key(), "approved": True, "verification_reference": "fixture-heldout-person-proof"},
        ).status_code
        == 200
    )
    login(credits, "fixture-heldout-person")
    photo_id = photo(credits, study).json()["id"]
    # A holdout person can never move to development, even through a separate study.
    dev_consent = post(credits, "/resolve-invite", {"invite_code": dev_code}).json()["consent"]
    assert (
        post(
            credits,
            "/join",
            {
                "invite_code": dev_code,
                "consent_id": dev_consent["id"],
                "consent_sha256": dev_consent["sha256"],
                "role": "rater",
                "adult_confirmed": True,
                "voluntary": True,
                "understood": True,
                "research_permission": True,
                "fixture_confirmed": True,
            },
        ).status_code
        == 409
    )
    login_owner(credits)
    info = credits.client.get(BASE + f"/{study}").json()
    assert info["photos"] == [] and info["members"] == [] and info["can_manage"] is False
    assert credits.client.get(BASE + f"/{study}/photos/{photo_id}/content").status_code == 403
    assert credits.client.get(BASE + f"/{study}/audit").status_code == 403
    assert credits.client.get(BASE + f"/{study}/quality").status_code == 403
    assert post(credits, f"/{study}/exports", key()).status_code == 403
    assert credits.client.get(BASE + f"/{study}/ai-annotations/photos").status_code == 403
    login(credits, "fixture-holdout-custodian")
    assert (
        post(
            credits,
            f"/{study}/photos/{photo_id}/review",
            {
                **key(),
                "approved": True,
                "reason": "Authorized synthetic fixture and consent verified",
            },
        ).status_code
        == 200
    )
    for i in range(3):
        _, member = join(credits, code, "rater", f"fixture-holdout-rater-{i}")
        login(credits, "fixture-holdout-custodian")
        assert (
            post(
                credits,
                f"/{study}/members/{member}/review",
                {
                    **key(),
                    "approved": True,
                    "verification_reference": f"fixture-holdout-independent-{i}",
                },
            ).status_code
            == 200
        )
        login(credits, f"fixture-holdout-rater-{i}")
        rate(credits, study, i + 3)
    login_owner(credits)
    assert act(credits, study, "close").status_code == 200
    assert act(credits, study, "seal").status_code == 403
    login(credits, "fixture-holdout-custodian")
    sealed = act(credits, study, "seal")
    assert sealed.status_code == 200 and len(sealed.json()["value"]) == 64
    login_owner(credits)
    assert act(credits, study, "open").status_code == 409
    assert post(credits, f"/{study}/exports", key()).status_code == 403
    login(credits, "fixture-heldout-person")
    credits.client.app.state.settings.study_collection_enabled = False
    assert post(credits, f"/{study}/withdraw", key()).status_code == 200
    assert credits.client.get(BASE + f"/{study}/receipts").status_code == 200
    assert credits.client.get(BASE + f"/{study}").json()["memberships"][0]["active"] is False
    with credits.sessions() as session:
        snapshot = session.get(Study, UUID(study))
        assert snapshot.seal_sha256 is None and snapshot.sealed_at is not None
        # Participant user IDs never enter the Owner-visible administrative audit.
        from aevyra_api.admin_models import AdminAudit
        from aevyra_api.credits.models import User

        actor = session.scalar(
            select(User.id).where(User.login_identifier == "fixture-heldout-person")
        )
        assert not session.scalar(select(AdminAudit.id).where(AdminAudit.actor_id == actor))
    credits.client.app.state.settings.study_collection_enabled = True
    login(credits, "fixture-holdout-custodian")
    assert act(credits, study, "seal").status_code == 409


def test_withdrawal_fences_access_even_if_unlink_fails_and_worker_retries(
    credits, tmp_path, monkeypatch
):
    from aevyra_api.research.storage import PrivateArtifactStore
    from aevyra_api.studies.models import StudyGarbage

    data = setup(credits, tmp_path)
    study, code = create(credits)
    _, member = join(credits, code, "contributor", "fixture-erasure-person")
    approve(credits, study, member, "fixture-erasure-proof")
    login(credits, "fixture-erasure-person")
    photo_id = photo(credits, study).json()["id"]
    real_delete = PrivateArtifactStore.delete

    def denied(*args):
        raise PermissionError("fixture erasure error")

    monkeypatch.setattr(PrivateArtifactStore, "delete", denied)
    response = post(credits, f"/{study}/withdraw", key())
    assert response.status_code == 200 and response.json()["cleanup_pending"] is True
    with credits.sessions() as session:
        assert session.get(Photo, UUID(photo_id)).artifact_id is None
        assert session.scalar(select(func.count()).select_from(StudyGarbage)) == 1
    assert len(list((data.settings.private_upload_root / "study-development").rglob("*/*"))) == 1
    login_owner(credits)
    assert credits.client.get(BASE + f"/{study}/photos/{photo_id}/content").status_code == 404
    monkeypatch.setattr(PrivateArtifactStore, "delete", real_delete)
    data.settings.study_collection_enabled = False
    data.purge()
    assert not list((data.settings.private_upload_root / "study-development").rglob("*/*"))
    with credits.sessions() as session:
        assert session.scalar(select(func.count()).select_from(StudyGarbage)) == 0


def test_identity_proof_prevents_duplicate_accounts_and_self_ratings(credits, tmp_path):
    setup(credits, tmp_path)
    study, code = create(credits)
    _, first = join(credits, code, "contributor", "fixture-identity-one")
    approve(credits, study, first, "fixture-stable-proof")
    _, second = join(credits, code, "rater", "fixture-identity-two")
    login_owner(credits)
    assert (
        post(
            credits,
            f"/{study}/members/{second}/review",
            {**key(), "approved": True, "verification_reference": "fixture-stable-proof"},
        ).status_code
        == 409
    )
    login(credits, "fixture-identity-one")
    consent = post(credits, "/resolve-invite", {"invite_code": code}).json()["consent"]
    response = post(
        credits,
        "/join",
        {
            "invite_code": code,
            "consent_id": consent["id"],
            "consent_sha256": consent["sha256"],
            "role": "rater",
            "adult_confirmed": True,
            "voluntary": True,
            "understood": True,
            "research_permission": True,
            "fixture_confirmed": True,
        },
    )
    own_rater = response.json()["member_id"]
    own_photo = photo(credits, study).json()["id"]
    approve(credits, study, own_rater, "fixture-stable-proof")
    assert (
        post(
            credits,
            f"/{study}/photos/{own_photo}/review",
            {**key(), "approved": True, "reason": "Authorized fixture"},
        ).status_code
        == 200
    )
    login(credits, "fixture-identity-one")
    assert post(credits, f"/{study}/assignments", key()).json() is None


def test_blind_repeats_are_separate_from_primary_votes(credits, tmp_path):
    setup(credits, tmp_path)
    study, code = create(credits)
    _, member = join(credits, code, "contributor", "fixture-repeat-source")
    approve(credits, study, member, "fixture-repeat-source-proof")
    login(credits, "fixture-repeat-source")
    photos = [photo(credits, study, color=30 + i * 20).json()["id"] for i in range(6)]
    login_owner(credits)
    for item in photos:
        assert (
            post(
                credits,
                f"/{study}/photos/{item}/review",
                {**key(), "approved": True, "reason": "Authorized generated fixture"},
            ).status_code
            == 200
        )
    _, rater = join(credits, code, "rater", "fixture-repeat-rater")
    approve(credits, study, rater, "fixture-repeat-rater-proof")
    login(credits, "fixture-repeat-rater")
    for _ in range(7):
        assignment = post(credits, f"/{study}/assignments", key()).json()
        assert "repeat" not in assignment  # Do not reveal which assignments are quality checks.
        assert post(credits, f"/{study}/assignments", key()).json()["id"] == assignment["id"]
        aid = assignment["id"]
        assert post(credits, f"/{study}/assignments/{aid}/rating", {"score": 6}).status_code == 422
        assert post(credits, f"/{study}/assignments/{aid}/view", key()).status_code == 200
        with credits.sessions.begin() as session:
            session.get(Assignment, UUID(aid)).viewed_at = now() - timedelta(seconds=3)
        assert post(credits, f"/{study}/assignments/{aid}/rating", {"score": 5}).status_code == 200
    assert post(credits, f"/{study}/assignments", key()).json() is None
    login_owner(credits)
    quality = credits.client.get(BASE + f"/{study}/quality").json()[0]
    assert quality["primary_ratings"] == 6 and quality["repeat_checks"] == 1
    assert quality["automatic_exclusion"] is False


def test_retention_integrity_and_disabled_withdrawal(credits, tmp_path):
    data = setup(credits, tmp_path)
    study, code = create(credits)
    _, member = join(credits, code, "contributor", "fixture-retention-subject")
    approve(credits, study, member, "fixture-retention-proof")
    login(credits, "fixture-retention-subject")
    response = photo(credits, study)
    assert response.status_code == 201
    photo_id = UUID(response.json()["id"])
    with credits.sessions() as session:
        row = session.get(Photo, photo_id)
        artifact = row.artifact_id
        store = data.store(session.get(Study, UUID(study)))
    assert credits.client.get(BASE + f"/{study}/photos/{photo_id}/content").status_code == 200
    path = store.root / study / str(artifact)
    path.write_bytes(b"corrupt authorized fixture")
    assert credits.client.get(BASE + f"/{study}/photos/{photo_id}/content").status_code == 503
    with credits.sessions.begin() as session:
        session.get(Photo, photo_id).expires_at = now() - timedelta(seconds=1)
    assert credits.client.get(BASE + f"/{study}/photos/{photo_id}/content").status_code == 404
    data.settings.study_collection_enabled = False
    data.purge()
    assert not path.exists()
    assert credits.client.get(BASE + f"/{study}/receipts").status_code == 200
    assert post(credits, f"/{study}/withdraw", key()).status_code == 200
    assert credits.client.get("/api/v1/account").json()["wallet"]["balance"] == 0


def test_approval_proof_cannot_be_silently_reassigned(credits, tmp_path):
    setup(credits, tmp_path)
    study, code = create(credits)
    join(credits, code, "rater", "fixture-proof-guard")
    with credits.sessions.begin() as session:
        from aevyra_api.studies.models import Person

        person = session.scalar(select(Person))
        person.identity_digest = "a" * 64
    with pytest.raises(DBAPIError), credits.sessions.begin() as session:
        session.execute(text("UPDATE collection_people SET identity_digest=NULL"))


@pytest.mark.integration
def test_postgres_duplicate_assignment_and_evidence_guards(tmp_path):
    """Fresh randomized schema only; verify real row locks, indexes and trigger SQL."""
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace

    from aevyra_api.accounts import COOKIE
    from aevyra_api.config import Settings
    from aevyra_api.main import create_app
    from fastapi.testclient import TestClient
    from test_credits import TestLimiter
    from test_postgres_commercial import postgres_services

    with postgres_services() as (sessions, _, _, _):
        settings = Settings(api_environment="test", _env_file=None)
        application = create_app(settings)
        application.state.sessions = sessions
        application.state.settings = settings
        application.state.rate_limiter = TestLimiter()
        fixture = SimpleNamespace(client=TestClient(application), sessions=sessions)
        data = setup(fixture, tmp_path)
        study, code = create(fixture)
        _, member = join(fixture, code, "contributor", "fixture-pg-subject")
        approve(fixture, study, member, "fixture-pg-proof")
        login(fixture, "fixture-pg-subject")
        photo_id = photo(fixture, study).json()["id"]
        login_owner(fixture)
        assert (
            post(
                fixture,
                f"/{study}/photos/{photo_id}/review",
                {**key(), "approved": True, "reason": "Authorized PostgreSQL test fixture"},
            ).status_code
            == 200
        )
        _, rater = join(fixture, code, "rater", "fixture-pg-rater")
        approve(fixture, study, rater, "fixture-pg-rater-proof")
        login(fixture, "fixture-pg-rater")
        token = fixture.client.cookies.get(COOKIE)
        from aevyra_api.accounts import AccountService

        user = AccountService(sessions, settings).authenticate(token)
        with ThreadPoolExecutor(max_workers=4) as pool:
            ids = list(pool.map(lambda _: data.assignment(user.id, UUID(study)).id, range(4)))
        assert len(set(ids)) == 1
        with sessions() as session:
            assert session.scalar(select(func.count()).select_from(Assignment)) == 1
        with pytest.raises(DBAPIError), sessions.begin() as session:
            session.execute(text("UPDATE collection_people SET partition='holdout'"))
        with pytest.raises(DBAPIError), sessions.begin() as session:
            session.execute(text("TRUNCATE collection_audit"))
        with pytest.raises(DBAPIError), sessions.begin() as session:
            session.execute(text("DELETE FROM collection_receipts"))
        # Different concurrent raters reserve the least-covered eligible slots, not
        # just duplicate requests by one rater. Capacity remains the configured value.
        login(fixture, "fixture-pg-subject")
        second = photo(fixture, study, color=130).json()["id"]
        login_owner(fixture)
        assert (
            post(
                fixture,
                f"/{study}/photos/{second}/review",
                {**key(), "approved": True, "reason": "Second generated concurrency fixture"},
            ).status_code
            == 200
        )
        from aevyra_api.studies.models import Member, Person

        all_users = [user.id]
        for index in range(3):
            _, member_id = join(fixture, code, "rater", f"fixture-pg-parallel-{index}")
            approve(fixture, study, member_id, f"fixture-pg-parallel-proof-{index}")
            with sessions() as session:
                person = session.get(Person, session.get(Member, UUID(member_id)).person_id)
                all_users.append(person.user_id)
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda uid: data.assignment(uid, UUID(study)), all_users * 2))
        with sessions() as session:
            counts = session.execute(
                select(Assignment.photo_id, func.count())
                .where(Assignment.study_id == UUID(study), Assignment.status == "ASSIGNED")
                .group_by(Assignment.photo_id)
            ).all()
            assert sorted(count for _, count in counts) == [2, 2]
        fixture.client.close()


def test_portrait_deletion_is_idempotent_without_touching_other_research(credits, tmp_path):
    setup(credits, tmp_path)
    study, code = create(credits)
    _, member = join(credits, code, "contributor", "fixture-delete-subject")
    approve(credits, study, member, "fixture-delete-subject-proof")
    login(credits, "fixture-delete-subject")
    photo_id = photo(credits, study).json()["id"]
    payload = key()
    assert post(credits, f"/{study}/photos/{photo_id}/delete", payload).status_code == 200
    revision = credits.client.get(BASE + f"/{study}").json()["revision"]
    assert post(credits, f"/{study}/photos/{photo_id}/delete", payload).status_code == 200
    assert credits.client.get(BASE + f"/{study}").json()["revision"] == revision
    assert post(credits, f"/{study}/withdraw", payload).status_code == 409


def test_assignment_fills_least_covered_portraits_first(credits, tmp_path):
    setup(credits, tmp_path)
    study, code = create(credits)
    _, contributor = join(credits, code, "contributor", "balance-contributor")
    approve(credits, study, contributor, "balance-person-1")
    login(credits, "balance-contributor")
    photos = [photo(credits, study, color=40 + 30 * i).json()["id"] for i in range(4)]
    login_owner(credits)
    for photo_id in photos:
        response = post(
            credits,
            f"/{study}/photos/{photo_id}/review",
            {**key(), "approved": True, "reason": "Authorized generated test fixture"},
        )
        assert response.status_code == 200, response.text
    seen: dict[str, list[str]] = {}
    for name in ("balance-rater-a", "balance-rater-b", "balance-rater-c"):
        _, member = join(credits, code, "rater", name)
        approve(credits, study, member, name + "-proof")
        login(credits, name)
        seen[name] = []
        for _ in range(2):
            with credits.sessions() as session:
                aid = rate(credits, study)
                seen[name].append(str(session.get(Assignment, UUID(aid)).photo_id))
    # Rater B must first cover the two portraits rater A never saw; C then fills the rest.
    assert set(seen["balance-rater-b"]) == set(photos) - set(seen["balance-rater-a"])
    with credits.sessions() as session:
        counts = [
            session.scalar(
                select(func.count())
                .select_from(Assignment)
                .where(Assignment.photo_id == UUID(p), Assignment.status == "SAVED")
            )
            for p in photos
        ]
    assert sorted(counts) == [1, 1, 2, 2]


def test_rejection_revokes_access_erases_source_and_cannot_resurrect(credits, tmp_path):
    data = setup(credits, tmp_path)
    study, code = create(credits)
    _, member = join(credits, code, "contributor", "fixture-reject-subject")
    approve(credits, study, member, "fixture-reject-proof")
    login(credits, "fixture-reject-subject")
    photo_id = photo(credits, study).json()["id"]
    login_owner(credits)
    response = post(
        credits,
        f"/{study}/photos/{photo_id}/review",
        {**key(), "approved": False, "reason": "Authorized rejection fixture"},
    )
    assert response.status_code == 200 and not response.json()["cleanup_pending"]
    assert credits.client.get(BASE + f"/{study}").json()["photo_count"] == 0
    assert credits.client.get(BASE + f"/{study}/photos/{photo_id}/content").status_code == 404
    assert not list(
        data.store(type("StudyFixture", (), {"partition": "development"})()).root.rglob("*/*")
    )
    assert (
        post(
            credits,
            f"/{study}/photos/{photo_id}/review",
            {**key(), "approved": True, "reason": "Must not restore a removed source"},
        ).status_code
        == 404
    )
    login(credits, "fixture-reject-subject")
    assert photo(credits, study).status_code == 201  # Resubmission uses a new immutable upload id.


def test_least_covered_assignment_is_not_truncated_at_one_thousand(credits, tmp_path):
    """Logical DB-only stress fixture; does not raise the real photo cap or ingest images."""
    data = setup(credits, tmp_path)
    study, code = create(credits)
    _, contributor = join(credits, code, "contributor", "fixture-large-contributor")
    approve(credits, study, contributor, "fixture-large-contributor-proof")
    _, old_rater = join(credits, code, "rater", "fixture-large-old-rater")
    approve(credits, study, old_rater, "fixture-large-old-rater-proof")
    _, new_rater = join(credits, code, "rater", "fixture-large-new-rater")
    approve(credits, study, new_rater, "fixture-large-new-rater-proof")
    from aevyra_api.credits.models import User
    from aevyra_api.studies.models import Member, Person

    with credits.sessions.begin() as session:
        consent_id = session.get(Member, UUID(contributor)).consent_id
        photos = []
        for _ in range(1001):
            p = Photo(
                study_id=UUID(study),
                member_id=UUID(contributor),
                consent_id=consent_id,
                request_key=str(uuid4()),
                artifact_id=uuid4(),
                review="APPROVED",
                pose="frontal",
                lighting="diffuse",
                expires_at=now() + timedelta(days=1),
            )
            session.add(p)
            photos.append(p)
        session.flush()
        for p in photos[:-1]:
            session.add(
                Assignment(
                    study_id=UUID(study),
                    member_id=UUID(old_rater),
                    photo_id=p.id,
                    consent_id=consent_id,
                    status="SAVED",
                    score=4,
                    repeat=False,
                    expires_at=now() + timedelta(days=1),
                )
            )
        expected = photos[-1].id
        user_id = session.scalar(
            select(User.id).join(Person).join(Member).where(Member.id == UUID(new_rater))
        )
    assignment = data.assignment(user_id, UUID(study))
    with credits.sessions() as session:
        assert session.get(Assignment, assignment.id).photo_id == expected
    assert data.settings.study_max_photos == 200


def test_new_consent_cancels_pending_assignment_before_reacceptance(credits, tmp_path):
    setup(credits, tmp_path)
    study, code = create(credits)
    _, contributor = join(credits, code, "contributor", "fixture-version-subject")
    approve(credits, study, contributor, "fixture-version-subject-proof")
    login(credits, "fixture-version-subject")
    photo_id = photo(credits, study).json()["id"]
    login_owner(credits)
    assert (
        post(
            credits,
            f"/{study}/photos/{photo_id}/review",
            {**key(), "approved": True, "reason": "Generated consent-version fixture"},
        ).status_code
        == 200
    )
    _, rater = join(credits, code, "rater", "fixture-version-rater")
    approve(credits, study, rater, "fixture-version-rater-proof")
    login(credits, "fixture-version-rater")
    before = post(credits, f"/{study}/assignments", key()).json()["id"]
    login_owner(credits)
    assert (
        post(
            credits,
            f"/{study}/consent",
            {
                **key(),
                "text_en": TEXT_EN + " Reviewed version two.",
                "text_zh": TEXT_ZH + " 第二版。",
                "contact_en": "Fixture operator",
                "contact_zh": "测试负责人",
                "rights_reference": "fixture-v2",
            },
        ).status_code
        == 200
    )
    assert act(credits, study, "open").status_code == 200
    login(credits, "fixture-version-rater")
    latest = post(credits, "/resolve-invite", {"invite_code": code}).json()["consent"]
    assert (
        post(
            credits,
            "/join",
            dict(
                invite_code=code,
                role="rater",
                consent_id=latest["id"],
                consent_sha256=latest["sha256"],
                adult_confirmed=True,
                voluntary=True,
                understood=True,
                research_permission=True,
                fixture_confirmed=True,
            ),
        ).status_code
        == 200
    )
    after = post(credits, f"/{study}/assignments", key()).json()["id"]
    assert after != before
    with credits.sessions() as session:
        assert session.get(Assignment, UUID(before)).status == "CANCELLED"
        assert session.get(Assignment, UUID(after)).consent_id == UUID(latest["id"])


def test_pending_erasures_still_reserve_physical_upload_budget(credits, tmp_path):
    setup(credits, tmp_path)
    study, code = create(credits)
    _, member = join(credits, code, "contributor", "fixture-pending-budget")
    approve(credits, study, member, "fixture-pending-budget-proof")
    from aevyra_api.studies.models import StudyGarbage

    with credits.sessions.begin() as session:
        session.add_all(
            StudyGarbage(study_id=UUID(study), namespace="study-development", artifact_id=uuid4())
            for _ in range(200)
        )
    login(credits, "fixture-pending-budget")
    assert photo(credits, study).status_code == 429
    assert credits.client.app.state.settings.study_max_photos == 200


def test_real_study_consent_must_replace_sample_placeholders(credits, tmp_path):
    setup(credits, tmp_path)
    credits.client.app.state.settings.study_real_collection_enabled = True
    response = post(
        credits,
        "",
        {
            **key(),
            "title": "Reviewed real study",
            "partition": "development",
            "fixture_only": False,
        },
    )
    assert response.status_code == 201, response.text
    study = response.json()["id"]
    body = {
        **key(),
        "text_en": TEXT_EN + " Contact [REMOVAL CONTACT].",
        "text_zh": TEXT_ZH,
        "contact_en": "Study operator",
        "contact_zh": "研究负责人",
        "rights_reference": "rights-review-1",
    }
    response = post(credits, f"/{study}/consent", body)
    assert response.status_code == 422
    assert response.json()["detail"] == "study_consent_placeholders"
    body = {**body, **key(), "text_zh": TEXT_ZH + "联系[删除联系方式]。", "text_en": TEXT_EN}
    assert post(credits, f"/{study}/consent", body).status_code == 422
    assert (
        post(credits, f"/{study}/consent", {**body, **key(), "text_zh": TEXT_ZH}).status_code == 200
    )


def test_operator_plan_records_commercial_use_only_for_every_reviewed_consent():
    from aevyra_api.studies.exports import dataset_plan
    from aevyra_inference.aesthetic_checkpoint import DatasetEvidence, rights_failures

    manifest = {"export_id": "e", "study_id": "s", "min_raters": 8}
    consents = {"a" * 64: {"text_en": "x"}, "b" * 64: {"text_en": "y"}, "consent-1": {}}
    both = frozenset({"a" * 64, "b" * 64})
    real = {"fixture": False, "reviewer": "owner", "authorization_reference": "review-7"}
    evidence = DatasetEvidence.model_validate(
        dataset_plan(manifest, consents, commercial_consents=both, **real)
    )
    assert evidence.commercial_use_permitted and not evidence.synthetic
    assert evidence.adult_age_verification == "documented"
    assert rights_failures(evidence) == []
    # Without the operator's confirmation the release gate keeps refusing the dataset.
    plain = DatasetEvidence.model_validate(
        dataset_plan(manifest, consents, commercial_consents=frozenset(), **real)
    )
    assert rights_failures(plain) == ["commercial_use_not_permitted"]
    with pytest.raises(ValueError, match="Commercial confirmation"):
        dataset_plan(manifest, consents, commercial_consents=frozenset({"a" * 64}), **real)
    with pytest.raises(ValueError, match="--reviewer"):
        dataset_plan(
            manifest,
            consents,
            fixture=False,
            reviewer=None,
            authorization_reference="review-7",
            commercial_consents=frozenset(),
        )


def join_open(credits, study, role, *, fixture=True, independent=False):
    consent = credits.client.get(f"{BASE}/{study}").json()["consent"]
    return post(
        credits,
        "/join",
        {
            "study_id": study,
            "consent_id": consent["id"],
            "consent_sha256": consent["sha256"],
            "role": role,
            "adult_confirmed": True,
            "voluntary": True,
            "understood": True,
            "research_permission": True,
            "fixture_confirmed": fixture,
            "independence_confirmed": independent,
        },
    )


def test_open_enrollment_needs_no_invitation_but_still_staff_verification(credits, tmp_path):
    # Owner decision 2026-12-03: anyone signed in who accepts the consent can join an OPEN study.
    setup(credits, tmp_path)
    study, _ = create(credits)
    draft = post(credits, "", {**key(), "title": "Unopened draft study"}).json()["id"]
    register(credits.client, "open_enrollee")

    listed = {item["id"] for item in credits.client.get(BASE).json()}
    assert study in listed and draft not in listed
    assert credits.client.get(f"{BASE}/{draft}").status_code == 404

    response = join_open(credits, study, "contributor")
    assert response.status_code == 200, response.text
    mine = credits.client.get(f"{BASE}/{study}").json()["memberships"]
    # Age is still checked by staff before any upload or rating.
    assert [(m["role"], m["approved"]) for m in mine] == [("contributor", False)]

    both = {"study_id": study, "invite_code": "x" * 40}
    assert post(credits, "/join", both).status_code == 422
    assert post(credits, "/join", {"study_id": draft}).status_code == 422


def test_owner_can_rate_development_studies_without_self_verification(credits, tmp_path):
    setup(credits, tmp_path)
    study, _ = create(credits)
    response = join_open(credits, study, "rater")
    assert response.status_code == 200, response.text
    view = credits.client.get(f"{BASE}/{study}").json()
    rater = next(m for m in view["memberships"] if m["role"] == "rater")
    assert rater["approved"] is True and rater["verification_reference"] == "owner-self"


def test_routine_owner_moderation_needs_no_fresh_sign_in(credits, tmp_path):
    from aevyra_api.credits.models import AccountSession

    setup(credits, tmp_path)
    study, code = create(credits)
    _, member = join(credits, code, "contributor", "late_contributor")
    login_owner(credits)
    with credits.sessions.begin() as session:
        for item in session.scalars(select(AccountSession)):
            item.created_at = now() - timedelta(hours=1)
    # Open/pause and participant verification work with an hour-old sign-in...
    assert act(credits, study, "pause").status_code == 200
    assert act(credits, study, "open").status_code == 200
    response = post(
        credits,
        f"/{study}/members/{member}/review",
        {**key(), "approved": True, "verification_reference": "older-session-proof"},
    )
    assert response.status_code == 200, response.text
    # ...while publishing a new consent version still asks to confirm the password.
    response = post(
        credits,
        f"/{study}/consent",
        {
            **key(),
            "text_en": TEXT_EN,
            "text_zh": TEXT_ZH,
            "contact_en": "Fixture operator only",
            "contact_zh": "测试负责人",
            "rights_reference": "fixture-rights-v2",
        },
    )
    assert (response.status_code, response.json()["detail"]) == (403, "study_fresh_signin")


def holdout(credits, name, *, real=False):
    """An open holdout of generated data with its own custodian, who ends signed in."""
    custodian = register(credits.client, name)
    login_owner(credits)
    study, code = create(
        credits, partition="holdout", custodian=custodian["public_user_id"], real=real
    )
    login(credits, name)
    assert join_open(credits, study, "custodian").status_code == 200
    if real:
        # A real holdout opens only with an evaluation plan. Opaque test digests only.
        credits.client.app.state.settings.study_holdout_real_evaluation_enabled = True
        credits.client.app.state.settings.study_holdout_evaluation_review_reference = "test-only"
        login_owner(credits)
        response = act(credits, study, "open")
        assert response.json()["detail"] == "study_evaluation_plan_required"
        login(credits, name)
        pins = {"plan_sha256": "a" * 64, "candidate_manifest_sha256": "b" * 64}
        response = post(credits, f"/{study}/holdout-evaluation/plan", {**key(), **pins})
        assert response.status_code == 200, response.text
    login_owner(credits)
    assert act(credits, study, "open").status_code == 200
    login(credits, name)
    return study, code


def progress(credits, study):
    return credits.client.get(f"{BASE}/{study}").json()["holdout_progress"]


def test_holdout_roles_need_independence_and_exclude_the_custodian(credits, tmp_path):
    setup(credits, tmp_path)
    study, _ = holdout(credits, "roles-custodian")
    for role in ("contributor", "rater"):
        response = join_open(credits, study, role, independent=True)
        assert (response.status_code, response.json()["detail"]) == (409, "study_custodian_role")
    register(credits.client, "roles-participant")
    response = join_open(credits, study, "contributor")
    assert response.json()["detail"] == "study_independence_required"
    assert join_open(credits, study, "contributor", independent=True).status_code == 200
    view = credits.client.get(f"{BASE}/{study}").json()
    # Participants never see campaign counts, other members, or who the custodian is.
    assert view["holdout_progress"] is None and view["is_custodian"] is False
    assert view["members"] == []
    with credits.sessions() as session:
        accepted = session.scalars(
            select(StudyAudit).where(StudyAudit.action == "study.consent_accepted")
        ).all()
        roles = {a.details["role"]: a.details.get("independence_confirmed") for a in accepted}
    assert roles == {"custodian": None, "contributor": True}


def test_holdout_progress_is_counts_only_and_follows_withdrawal(credits, tmp_path):
    setup(credits, tmp_path)
    study, code = holdout(credits, "progress-custodian")
    _, member = join(credits, code, "contributor", "progress-person")

    def review(path, **body):
        # Many account switches in one test; the login limit is covered elsewhere.
        credits.client.app.state.rate_limiter.counts.clear()
        login(credits, "progress-custodian")
        response = post(credits, f"/{study}/{path}/review", {**key(), "approved": True, **body})
        assert response.status_code == 200, response.text

    login(credits, "progress-custodian")
    assert progress(credits, study)["members_waiting"] == 1
    review(f"members/{member}", verification_reference="progress-person-proof")
    login(credits, "progress-person")
    photo_id = photo(credits, study).json()["id"]
    assert credits.client.get(f"{BASE}/{study}").json()["photos"][0]["member_id"] is None
    login(credits, "progress-custodian")
    assert progress(credits, study)["portraits_waiting"] == 1
    # The custodian can match a portrait to the receipt they verified.
    managed = credits.client.get(f"{BASE}/{study}").json()
    assert managed["is_custodian"] is True and managed["photos"][0]["member_id"] == member
    review(f"photos/{photo_id}", reason="Generated fixture")
    raters = []
    for i in range(3):
        _, rater = join(credits, code, "rater", f"progress-rater-{i}")
        raters.append(rater)
        review(f"members/{rater}", verification_reference=f"progress-rater-proof-{i}")
        login(credits, f"progress-rater-{i}")
        rate(credits, study, i + 2)
    login_owner(credits)
    view = credits.client.get(f"{BASE}/{study}").json()
    done = view["holdout_progress"]
    assert view["photos"] == [] and view["members"] == [] and view["can_manage"] is False
    assert done.pop("earliest_expiry")
    assert done.pop("evaluation") == {
        "available": True,
        "stage": "none",
        "plan_sha256": None,
        "candidate_manifest_sha256": None,
        "valid_until": None,
        "approval_id": None,
        "previous_approval_id": None,
    }
    assert done == {
        "target_subjects": 30,
        "target_ratings": 3,
        "custodian_ready": True,
        "members_waiting": 0,
        "verified_contributors": 1,
        "verified_raters": 3,
        "portraits_waiting": 0,
        "portraits_approved": 1,
        "portraits_superseded": 0,
        "subjects_with_portrait": 1,
        "portraits_complete": 1,
        "subjects_complete": 1,
        "ratings_missing": 0,
        "seal_broken": False,
    }
    # Suspending a rater removes their vote from the count.
    login(credits, "progress-custodian")
    body = {**key(), "approved": False, "verification_reference": "progress-rater-proof-0"}
    assert post(credits, f"/{study}/members/{raters[0]}/review", body).status_code == 200
    after = progress(credits, study)
    assert (after["subjects_complete"], after["ratings_missing"]) == (0, 1)
    review(f"members/{raters[0]}", verification_reference="progress-rater-proof-0")
    login_owner(credits)
    assert act(credits, study, "close").status_code == 200
    login(credits, "progress-custodian")
    assert act(credits, study, "seal").status_code == 200
    login(credits, "progress-person")
    assert post(credits, f"/{study}/withdraw", key()).status_code == 200
    login_owner(credits)
    after = progress(credits, study)
    assert after["seal_broken"] is True
    assert (after["subjects_complete"], after["portraits_approved"]) == (0, 0)


def test_real_holdout_cannot_be_sealed_below_thirty_people_or_five_ratings(credits, tmp_path):
    from aevyra_api.studies.models import ConsentVersion, Member, Person
    from sqlalchemy import update

    data = setup(credits, tmp_path)  # Minimum lowered to 3; a real holdout must ignore that.
    data.settings.study_real_collection_enabled = True  # In-memory test database only.
    study, _ = holdout(credits, "target-custodian", real=True)
    sid = UUID(study)
    people = [register(credits.client, f"target-person-{i:02d}") for i in range(30)]
    with credits.sessions.begin() as session:
        from aevyra_api.credits.models import User

        consent = session.scalar(select(ConsentVersion.id).where(ConsentVersion.study_id == sid))
        raters, photos = [], []
        for i, account in enumerate(people):
            user = session.scalar(
                select(User.id).where(User.public_user_id == account["public_user_id"])
            )
            person = Person(user_id=user, partition="holdout")
            session.add(person)
            session.flush()
            common = {
                "study_id": sid,
                "person_id": person.id,
                "consent_id": consent,
                "approved": True,
            }
            contributor = Member(role="contributor", **common)
            session.add(contributor)
            if i < 6:
                raters.append(Member(role="rater", **common))
                session.add(raters[-1])
            session.flush()
            photos.append(
                Photo(
                    study_id=sid,
                    member_id=contributor.id,
                    consent_id=consent,
                    request_key=str(uuid4()),
                    artifact_id=uuid4(),
                    sha256=f"{i:064x}",
                    artifact_sha256="0" * 64,
                    review="APPROVED",
                    pose="frontal",
                    lighting="diffuse",
                    expires_at=now() + timedelta(days=30),
                )
            )
            session.add(photos[-1])
        session.flush()
        for i, item in enumerate(photos):
            for rater in [r for j, r in enumerate(raters) if j != i][:5]:
                session.add(
                    Assignment(
                        study_id=sid,
                        member_id=rater.id,
                        photo_id=item.id,
                        consent_id=consent,
                        status="SAVED",
                        score=3,
                        expires_at=now(),
                    )
                )
        first = photos[0].id
        session.flush()
        spare = session.scalar(select(Assignment.id).where(Assignment.photo_id == first))
        session.execute(
            update(Assignment).where(Assignment.id == spare).values(status="CANCELLED", score=None)
        )
    login_owner(credits)
    assert act(credits, study, "close").status_code == 200
    login(credits, "target-custodian")
    # 29 people have five ratings; one has four.
    state = progress(credits, study)
    assert (state["target_ratings"], state["subjects_complete"]) == (5, 29)
    assert state["ratings_missing"] == 1
    response = act(credits, study, "seal")
    assert (response.status_code, response.json()["detail"]) == (409, "study_holdout_incomplete")
    with credits.sessions.begin() as session:
        session.execute(
            update(Assignment).where(Assignment.id == spare).values(status="SAVED", score=3)
        )
    assert progress(credits, study)["subjects_complete"] == 30
    assert act(credits, study, "seal").status_code == 200


def test_members_are_told_when_their_accepted_consent_is_out_of_date(credits, tmp_path):
    setup(credits, tmp_path)
    study, code = create(credits)
    join(credits, code, "rater", "stale-consent-rater")

    def current():
        view = credits.client.get(f"{BASE}/{study}").json()
        return [(m["role"], m["consent_current"]) for m in view["memberships"]]

    assert current() == [("rater", True)]
    login_owner(credits)
    body = {
        **key(),
        "text_en": TEXT_EN + " Version two.",
        "text_zh": TEXT_ZH + "第二版。",
        "contact_en": "Fixture operator only",
        "contact_zh": "测试负责人",
        "rights_reference": "fixture-rights-v2",
    }
    assert post(credits, f"/{study}/consent", body).status_code == 200
    assert act(credits, study, "open").status_code == 200
    login(credits, "stale-consent-rater")
    assert current() == [("rater", False)]
    assert join_open(credits, study, "rater").status_code == 200
    assert current() == [("rater", True)]
    assert len(credits.client.get(f"{BASE}/{study}/receipts").json()) == 2  # Old one is kept.
