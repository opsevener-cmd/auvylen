"""Only generated colour fixtures are used to exercise the external source path."""

import csv
import hashlib
import json
from datetime import timedelta
from io import BytesIO, StringIO
from uuid import UUID, uuid4
from zipfile import ZipFile

import pytest
from aevyra_api.commercial.models import now
from aevyra_api.credits.models import User
from aevyra_api.studies.exports import materialize
from aevyra_api.studies.models import (
    Assignment,
    ConsentVersion,
    ExternalPortrait,
    Member,
    Person,
    Photo,
    Receipt,
    Study,
    StudyAudit,
)
from PIL import Image
from sqlalchemy import func, select
from test_credits import csrf_headers, register
from test_studies import BASE, act, create, key, login_owner, post, setup
from test_studies import credits as credits


def fixture_row(dataset, subject, colour):
    image = BytesIO()
    Image.new("RGB", (224, 224), (colour, 90, 60)).save(image, "JPEG")
    payload = image.getvalue()
    return {
        "filename": f"{subject}.jpg",
        "dataset": dataset,
        "subject_id": subject,
        "age": 28,
        "sex": "unspecified",
        "source_url": "https://example.invalid/fixtures",
        "licence": "generated fixture research terms",
        "attribution": "generated test image",
        "consent_scope_status": "external_research_allowed",
        "sha256": hashlib.sha256(payload).hexdigest(),
        "external_labels": {"crowd_mean": 3.5, "crowd_count": 50},
    }, payload


def archive(rows):
    output = BytesIO()
    with ZipFile(output, "w") as zipped:
        zipped.writestr("manifest.json", json.dumps([row for row, _ in rows]))
        for row, payload in rows:
            zipped.writestr(row["filename"], payload)
    return output.getvalue()


def upload(credits, endpoint, files, *, confirmed=True):
    return credits.client.post(
        BASE + endpoint,
        headers=csrf_headers(credits.client),
        data={
            "review": json.dumps(
                {
                    "review_reference": "generated-rights-v1",
                    "rights_confirmed": confirmed,
                }
            )
        },
        files=files,
    )


def seed_counts(credits, data, study):
    """Representative saved state with 90 participant photos and 895 primary votes."""
    _, payload = fixture_row("Fixture", "participant", 4)
    with credits.sessions.begin() as session:
        stored_study = session.get(Study, UUID(study))
        stored_study.title = "Test1"
        consent = session.scalar(
            select(ConsentVersion).where(ConsentVersion.study_id == stored_study.id)
        )
        members = []
        for index in range(11):
            user = User(
                public_user_id=f"fixture-user-{index}",
                login_identifier=f"historical-fixture-{index}",
                password_hash="fixture-only-unused",
            )
            session.add(user)
            session.flush()
            person = Person(user_id=user.id, partition="development")
            session.add(person)
            session.flush()
            member = Member(
                study_id=stored_study.id,
                person_id=person.id,
                consent_id=consent.id,
                role="contributor" if index == 0 else "rater",
                active=True,
                approved=True,
                verification_reference=f"fixture-proof-{index}",
            )
            session.add(member)
            session.flush()
            session.add(Receipt(member_id=member.id, consent_id=consent.id))
            members.append(member)
        for index in range(90):
            photo_id = uuid4()
            artifact, digest = data.store(stored_study).put(stored_study.id, payload)
            session.add(
                Photo(
                    id=photo_id,
                    study_id=stored_study.id,
                    member_id=members[0].id,
                    consent_id=consent.id,
                    request_key=str(photo_id),
                    review="APPROVED",
                    artifact_id=artifact,
                    artifact_sha256=digest,
                    pose="frontal",
                    lighting="diffuse",
                    expires_at=now() + timedelta(days=30),
                )
            )
            session.flush()
            session.add_all(
                Assignment(
                    study_id=stored_study.id,
                    member_id=rater.id,
                    consent_id=consent.id,
                    photo_id=photo_id,
                    status="SAVED",
                    score=4,
                    expires_at=now(),
                )
                for rater in members[1 : 10 if index < 5 else 11]
            )


def csv_package(rows, nested):
    output = BytesIO()
    csv_file = StringIO()
    records = []
    with ZipFile(output, "w") as zipped:
        for row, payload in rows:
            # Two JPEG comment segments bring the ZIP above the proxy and spool thresholds.
            comment = b"\xff\xfe" + (64002).to_bytes(2, "big") + b"x" * 64000
            payload = payload[:2] + comment * 2 + payload[2:]
            if nested and row["dataset"] == "Canada Set":
                row["filename"] = "canada/" + row["filename"]
            zipped.writestr(row["filename"], payload)
            record = dict(row)
            record["license"] = record["licence"]
            record["photo_key"] = record["subject_id"]
            record["bytes"] = len(payload)
            record["sha256"] = hashlib.sha256(payload).hexdigest()
            record["consent_scope_status"] = (
                "research_approved_asserted_by_owner; commercial_training_scope_not_verified"
            )
            record["external_labels_json"] = json.dumps(record.pop("external_labels"))
            record["ember_score_1to7"] = "4"
            record["ember_score_1to5_converted"] = "3"
            record["external_crowd_mean_1to7"] = "3.5"
            record["external_crowd_n_raters"] = "50"
            records.append(record)
        headers = (
            "filename,photo_key,dataset,subject_id,age,sex,source_url,licence,license,attribution,"
            "consent_scope_status,sha256,bytes,ember_score_1to7,ember_score_1to5_converted,"
            "external_crowd_mean_1to7,external_crowd_n_raters,external_labels_json"
        )
        writer = csv.DictWriter(csv_file, fieldnames=headers.split(","))
        writer.writeheader()
        writer.writerows(records)
        name = "auvylen-external-import-47-manifest-v2.csv" if nested else "manifest.csv"
        zipped.writestr(name, csv_file.getvalue())
        if nested:
            zipped.writestr("auvylen-external-import-47-2026-12-14.json", "{}")
            zipped.writestr("README-import-v2.txt", "Synthetic fixtures")
    assert len(output.getvalue()) > 6_000_000
    return output.getvalue(), csv_file.getvalue()


@pytest.mark.parametrize("layout", ["json", "v2", "v3"])
def test_test1_acceptance_with_generated_portraits(credits, tmp_path, layout):
    data = setup(credits, tmp_path)
    data.settings.study_external_import_enabled = True
    data.settings.study_ai_import_enabled = True
    study, _ = create(credits)
    seed_counts(credits, data, study)
    endpoint = f"/{study}/external-imports"
    package_rows = [fixture_row("London Set", f"p{i:03}", 5 * (i - 90)) for i in range(91, 101)] + [
        fixture_row("Canada Set", f"c{i:03}", 5 * (i + 10)) for i in range(1, 38)
    ]
    if layout == "json":
        contents = archive(package_rows)
    else:
        contents, csv_text = csv_package(package_rows, layout == "v2")
    files = {"archive": ("fixtures.zip", contents, "application/zip")}
    assert upload(credits, endpoint, files, confirmed=False).status_code == 422
    register(credits.client, "outside-owner")
    assert upload(credits, endpoint, files).status_code == 403
    login_owner(credits)
    first = upload(credits, endpoint, files)
    assert first.status_code == 200, first.text
    assert (first.json()["imported"], first.json()["rejected"]) == (47, 0), first.json()["rows"]
    if layout == "v2":
        files["manifest"] = ("manifest.csv", csv_text, "text/csv")
    replay = upload(credits, endpoint, files).json()
    assert (replay["imported"], replay["existing"], replay["rejected"]) == (0, 47, 0)
    mapped = {item["filename"]: item["photo_id"] for item in replay["rows"]}
    assert len(set(mapped.values())) == len(mapped) == 47
    assert set(mapped) == {row["filename"] for row, _ in package_rows}
    assert mapped == {item["filename"]: item["photo_id"] for item in first.json()["rows"]}
    view = credits.client.get(BASE + f"/{study}").json()
    assert (view["photo_count"], view["rating_count"]) == (137, 895)
    assert {
        p["id"]
        for p in view["photos"]
        if p["source_type"] == "external_dataset" and p["review"] == "APPROVED"
    } == set(mapped.values())
    with credits.sessions() as session:
        assert session.scalar(select(func.count()).select_from(Member)) == 11
        assert session.scalar(select(func.count()).select_from(Assignment)) == 895
        audit = session.scalar(
            select(StudyAudit).where(
                StudyAudit.action == "study.external_import",
                StudyAudit.details["batch"].as_string() == replay["batch_id"],
            )
        )
        assert audit is not None and audit.details["existing"] == 47 and audit.details["importer"]

    photo_id = mapped["p091.jpg"]
    inventory = credits.client.get(BASE + f"/{study}/ai-annotations/photos").json()
    rights = next(item for item in inventory if item["photo_id"] == photo_id)
    assert rights["dataset"] == "London Set" and "consent_sha256" not in rights
    labels = {
        **key(),
        "annotations": [
            {
                "photo_id": photo_id,
                "rater_id": "ember-fixture",
                "model_version": "generated-v1",
                "protocol_version": "rubric-v1",
                "score": 3,
            }
        ],
        "review_reference": "ai-rights-review-v1",
        "rights_confirmed": True,
    }
    ai_path = f"/{study}/ai-annotations"
    assert post(credits, ai_path, labels).status_code == 409
    labels["reviewed_external_rights_sha256"] = [rights["external_rights_sha256"]]
    assert post(credits, ai_path, labels).json() == {"accepted": 1, "added": 1}
    assert act(credits, study, "close").status_code == 200
    export = post(
        credits,
        f"/{study}/exports",
        {
            **key(),
            "include_ai": True,
            "include_external": True,
        },
    )
    assert export.status_code == 201, export.text
    export_id = export.json()["id"]
    root = tmp_path / "mixed"
    materialize(data, UUID(export_id), root)
    assert len(list((root / "images").glob("*.jpg"))) == 90
    assert len(list((root / "external-images").glob("*.jpg"))) == 47
    external = json.loads((root / "external-portraits.json").read_text())
    assert {entry["photo_id"] for entry in external} == set(mapped.values())
    external_labels = json.loads((root / "external-labels.json").read_text())
    assert {entry["source"] for entry in external_labels} == {"external_label"}
    if layout != "json":
        for entry in external_labels:
            assert entry["labels"]["manifest_columns"]["ember_score_1to7"] == "4"
            assert entry["labels"]["crowd_mean"] == 3.5
    annotations = list(csv.DictReader((root / "mixed-annotations.csv").read_text().splitlines()))
    assert sum(row["source"] == "human" for row in annotations) == 895
    ai = [row for row in annotations if row["source"] == "ai"]
    assert len(ai) == 1 and ai[0]["source_type"] == "external_dataset"

    assert post(credits, f"/{study}/photos/{photo_id}/delete", key()).status_code == 200
    with credits.sessions() as session:
        assert session.get(ExternalPortrait, UUID(photo_id)) is None
    assert credits.client.get(BASE + f"/{study}/exports/{export_id}/content").status_code == 410


def test_csv_files_report_row_rejections_and_export_external_only(credits, tmp_path):
    data = setup(credits, tmp_path)
    data.settings.study_external_import_enabled = True
    study, _ = create(credits)
    rows = [
        fixture_row("Fixture Dataset", subject, colour)
        for subject, colour in [("valid", 45), ("minor", 60), ("wrong-digest", 80)]
    ]
    rows[1][0]["age"] = 17
    rows[2][0]["sha256"] = "0" * 64
    output = StringIO()
    writer = csv.DictWriter(output, fieldnames=list(rows[0][0]))
    writer.writeheader()
    writer.writerows(
        {**row, "external_labels": json.dumps(row["external_labels"])} for row, _ in rows
    )
    result = upload(
        credits,
        f"/{study}/external-imports",
        [
            ("manifest", ("manifest.csv", output.getvalue(), "text/csv")),
            *(("photos", (row["filename"], payload, "image/jpeg")) for row, payload in rows),
        ],
    ).json()
    assert (result["imported"], result["rejected"]) == (1, 2), result
    assert {row["reason"] for row in result["rows"] if row["status"] == "rejected"} == {
        "invalid_age",
        "sha256_mismatch",
    }
    with credits.sessions() as session:
        audit = session.scalar(
            select(StudyAudit).where(StudyAudit.action == "study.external_import")
        )
        assert len(audit.details["rejections"]) == 2
    assert act(credits, study, "close").status_code == 200
    export = post(credits, f"/{study}/exports", {**key(), "include_external": True})
    assert export.status_code == 201, export.text
    root = tmp_path / "external"
    materialize(data, UUID(export.json()["id"]), root)
    assert len(list((root / "external-images").glob("*.jpg"))) == 1
    assert not (root / "labels.csv").exists()
