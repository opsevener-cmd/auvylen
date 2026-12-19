"""Synthetic fixtures exercise source isolation and the 180-row owner import."""

import csv
import json
from uuid import UUID, uuid4

from aevyra_api.studies.exports import materialize
from aevyra_api.studies.models import AIAnnotation, Assignment, ExternalHumanRating
from sqlalchemy import func, select
from test_credits import register
from test_external_study_portraits import archive, fixture_row, seed_counts, upload
from test_studies import BASE, act, create, key, login_owner, post, setup
from test_studies import credits as credits


def test_external_human_acceptance(credits, tmp_path):
    data = setup(credits, tmp_path)
    data.settings.study_external_import_enabled = True
    data.settings.study_ai_import_enabled = True
    study, _ = create(credits)
    seed_counts(credits, data, study)
    portraits = [fixture_row("Generated pilot", f"p{i:03}", i * 3) for i in range(1, 61)]
    response = upload(
        credits,
        f"/{study}/external-imports",
        {"archive": ("fixtures.zip", archive(portraits), "application/zip")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["imported"] == 60
    ids = [row["photo_id"] for row in response.json()["rows"]]
    ratings = [
        {"photo_id": photo_id, "rater_code": f"H{rater}", "score": rater + 3, "scale": "1-7"}
        for photo_id in ids
        for rater in range(1, 4)
    ]
    path = f"/{study}/external-human-ratings"
    body = {
        **key(),
        "ratings": ratings,
        "review_reference": "fixture-review-v1",
        "rights_confirmed": True,
        "independent_adult_humans_confirmed": True,
    }
    register(credits.client, "external-human-non-owner")
    assert post(credits, path, body).status_code == 403
    login_owner(credits)
    assert (
        post(credits, path, {**body, "independent_adult_humans_confirmed": False}).status_code
        == 422
    )
    assert post(credits, path, {**body, "ratings": []}).status_code == 422
    assert post(credits, path, {**body, "ratings": ratings * 3}).status_code == 422
    response = post(credits, path, body)
    assert response.status_code == 200, response.text
    assert response.json() == {"imported": 180, "updated": 0, "rejected": 0, "rejections": []}
    assert post(credits, path, body).json() == response.json()
    view = credits.client.get(BASE + f"/{study}").json()
    assert (view["rating_count"], view["external_human_rating_count"], view["ai_rating_count"]) == (
        895,
        180,
        0,
    )
    assert all(p["external_human_rating_count"] == 3 for p in view["photos"] if p["id"] in ids)
    assert post(credits, path, {**body, **key()}).json()["updated"] == 180

    changed = {**ratings[0], "score": 6.5}
    update = {
        **body,
        **key(),
        "ratings": [
            changed,
            {**changed, "score": 7},
            {**changed, "score": 8},
            {**changed, "photo_id": str(uuid4())},
            {**changed, "scale": "bad"},
            None,
        ],
    }
    result = post(credits, path, update)
    assert result.status_code == 200, result.text
    assert result.json() == {
        "imported": 0,
        "updated": 1,
        "rejected": 5,
        "rejections": [
            {"row": 2, "reason": "duplicate_row"},
            {"row": 3, "reason": "invalid_score"},
            {"row": 4, "reason": "photo_unavailable"},
            {"row": 5, "reason": "invalid_scale"},
            {"row": 6, "reason": "invalid_row"},
        ],
    }
    # A replay of the older batch cannot overwrite the later correction.
    assert post(credits, path, body).json()["imported"] == 180
    with credits.sessions() as session:
        assert session.scalar(select(func.count()).select_from(Assignment)) == 895
        assert session.scalar(select(func.count()).select_from(AIAnnotation)) == 0
        assert session.scalar(select(func.count()).select_from(ExternalHumanRating)) == 180
        rating = session.scalar(
            select(ExternalHumanRating).where(
                ExternalHumanRating.photo_id == UUID(ids[0]), ExternalHumanRating.rater_code == "H1"
            )
        )
        assert rating.score == 6.5 and rating.scale == "1-7"

    assert act(credits, study, "close").status_code == 200
    response = post(credits, f"/{study}/exports", {**key(), "include_external": True})
    assert response.status_code == 201, response.text
    export_id = response.json()["id"]
    root = tmp_path / "export"
    materialize(data, UUID(export_id), root)
    external = list(csv.DictReader((root / "external-human-ratings.csv").read_text().splitlines()))
    assert len(external) == 180
    assert {row["source"] for row in external} == {"external_human"}
    assert {row["rater_code"] for row in external} == {"H1", "H2", "H3"}
    assert {row["scale"] for row in external} == {"1-7"}
    assert any(
        row["photo_id"] == ids[0] and row["rater_code"] == "H1" and row["score"] == "6.5"
        for row in external
    )
    assert len(list(csv.DictReader((root / "annotations.csv").read_text().splitlines()))) == 895
    assert (
        json.loads((root / "manifest.json").read_text())["external_human_ratings"]
        == "external-human-ratings.csv"
    )
    # Any correction invalidates the previous snapshot, as does removal.
    assert (
        post(credits, path, {**body, **key(), "ratings": [{**changed, "score": 7}]}).json()[
            "updated"
        ]
        == 1
    )
    assert credits.client.get(BASE + f"/{study}/exports/{export_id}/content").status_code == 410
    assert post(credits, f"/{study}/photos/{ids[0]}/delete", key()).status_code == 200
    with credits.sessions() as session:
        assert session.scalar(select(func.count()).select_from(ExternalHumanRating)) == 177
        assert session.scalar(select(func.count()).select_from(Assignment)) == 895
