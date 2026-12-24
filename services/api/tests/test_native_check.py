"""Auvylen V1 entrance: own switch and consent, Gemini screening. Generated pictures only."""

import base64
import json

import pytest
from aevyra_api.logging import JsonFormatter
from aevyra_api.photo_check import native
from aevyra_api.photo_check.models import PhotoCheckAnalysis, PhotoCheckConsent
from aevyra_api.photo_check.monitor import report
from aevyra_api.photo_check.service import SCREENING, PhotoCheckService
from aevyra_contracts.photo_check import NATIVE_CONSENT_VERSION, NATIVE_DAILY_LIMIT
from sqlalchemy import func, select
from test_credits import credits as credits
from test_credits import csrf_headers, register
from test_photo_check import (
    FakeTransport,
    accept,
    configure,
    gemini_reply,
    jpeg,
    ok,
    photo_json,
    submit,
)

MODELS = "/api/v1/photo-check/models"
URL = f"{MODELS}/auvylen-v1"
CONSENT = {
    "consent_version": NATIVE_CONSENT_VERSION,
    "adult_confirmed": True,
    "processing_accepted": True,
}


def screened(*photos):
    """One Gemini reply; each item holds the changes for that photo."""
    return (200, gemini_reply([photo_json(i, **item) for i, item in enumerate(photos)]))


class Model:
    def __init__(self, *scores):
        self.scores, self.seen = list(scores), []

    def predict(self, payload):
        self.seen.append(payload)
        return self.scores.pop(0)


def post(fixture, path, body):
    return fixture.client.post(path, json=body, headers=csrf_headers(fixture.client))


def analyze(fixture, count=1, **changes):
    body = {"photos": [jpeg()] * count, "self_and_adult_confirmed": True, **changes}
    return post(fixture, f"{URL}/analyses", body)


def entrances(fixture):
    return {item["slug"]: item for item in fixture.client.get(MODELS).json()}


@pytest.fixture
def ready(credits, tmp_path, monkeypatch):
    """Every requirement met, with a fake Gemini transport and a fake model."""
    register(credits.client)
    settings = credits.client.app.state.settings
    settings.private_model_root = tmp_path
    root = tmp_path / native.V1.directory
    root.mkdir()
    for name in native.V1.files:
        (root / name).write_bytes(b"test placeholder")
    credits.switch = native.V1.switch(settings)
    credits.switch.touch()
    credits.gemini = FakeTransport([])
    configure(credits, credits.gemini)
    credits.model = Model()
    from aevyra_inference import photo_ridge

    monkeypatch.setattr(photo_ridge, "load_model", lambda root: credits.model)
    return credits


def test_v1_is_closed_whenever_gemini_cannot_screen(ready):
    settings = ready.client.app.state.settings
    post(ready, f"{URL}/consent", CONSENT)
    for name, value in (("free_hook_enabled", False), ("gemini_api_key", None)):
        before = getattr(settings, name)
        setattr(settings, name, value)
        state = entrances(ready)["auvylen-v1"]
        assert (state["available"], state["reason"]) == (False, "screening_unavailable")
        response = analyze(ready)
        assert (response.status_code, response.json()["detail"]) == (
            503,
            "native_check_unavailable",
        )
        setattr(settings, name, before)
    settings.free_hook_daily_budget_usd = 0
    assert entrances(ready)["auvylen-v1"]["reason"] == "paused"
    assert analyze(ready).status_code == 503
    assert ready.model.seen == [] and ready.gemini.calls == []


def test_v1_has_its_own_switch(ready):
    # The switch for the score added to the Gemini check does not open V1.
    ready.switch.unlink()
    (ready.switch.parent / "enabled").touch()
    state = entrances(ready)
    assert state["gemini"]["available"] is True
    assert state["auvylen-v1"]["reason"] == "disabled"
    assert analyze(ready).status_code == 503
    # Nor does opening V1 add its score to the Gemini check.
    (ready.switch.parent / "enabled").unlink()
    ready.switch.touch()
    ready.gemini.replies = [ok()]
    accept(ready)
    assert "native_score" not in submit(ready).json()["photos"][0]


def test_missing_files_or_release_review_keep_v1_closed(ready):
    root = ready.switch.parent
    settings = ready.client.app.state.settings
    data = native.NativeCheckService(
        ready.sessions, settings, native.V1, PhotoCheckService(ready.sessions, settings)
    )
    settings.api_environment = "staging"
    assert data.availability() == "not_approved"
    (root / "release.json").write_text("{}")
    assert data.availability() == "not_approved"
    (root / native.V1.files[0]).unlink()
    assert data.availability() == "not_installed"


def test_gemini_screens_first_and_its_opinion_is_never_kept_or_charged(ready):
    accept(ready)  # The Gemini check's terms do not cover V1.
    assert entrances(ready)["auvylen-v1"]["consent_required"] is True
    assert analyze(ready).json()["detail"] == "native_check_consent_required"
    before = ready.client.get("/api/v1/photo-check/status").json()
    assert post(ready, f"{URL}/consent", CONSENT).status_code == 200
    assert post(ready, f"{URL}/consent", CONSENT).status_code == 200
    ready.gemini.replies = [screened({}, {}, {})]
    ready.model.scores = [3.25, 9.0, -2.0]
    result = analyze(ready, 3).json()
    assert [photo["score"] for photo in result["photos"]] == [3.25, 7, 1]
    assert [photo["raw_score"] for photo in result["photos"]] == [3.25, 9, -2]
    assert set(result["photos"][0]) == {"index", "refusal_reason", "score", "raw_score"}
    assert (result["model"], result["version"]) == ("auvylen-v1", native.V1_VERSION)
    assert ready.model.seen[0] == base64.b64decode(jpeg())
    assert len(ready.gemini.calls) == 1
    # No quota, Credits or roast unlock; the call is still in the spend ledger.
    assert ready.client.get("/api/v1/photo-check/status").json() == before
    with ready.sessions() as session:
        row = session.scalars(select(PhotoCheckAnalysis)).one()
        assert (row.prompt_version, row.consent_version) == (SCREENING, NATIVE_CONSENT_VERSION)
        assert (row.status, row.result, row.funding, row.credits_charged) == (
            "COMPLETED",
            None,
            None,
            0,
        )
        assert row.cost_micro_usd > 0
        assert session.scalar(select(func.count()).select_from(PhotoCheckConsent)) == 2


def test_daily_limit_protects_the_shared_budget(ready):
    post(ready, f"{URL}/consent", CONSENT)
    ready.gemini.replies = [ok() for _ in range(NATIVE_DAILY_LIMIT)]
    ready.model.scores = [4.0] * NATIVE_DAILY_LIMIT
    for _ in range(NATIVE_DAILY_LIMIT):
        assert analyze(ready).status_code == 200
    response = analyze(ready)
    assert (response.status_code, response.json()["detail"]) == (429, "native_check_daily_limit")
    assert len(ready.gemini.calls) == NATIVE_DAILY_LIMIT


def test_own_adult_confirmation_and_valid_photos_are_required_every_time(ready):
    post(ready, f"{URL}/consent", CONSENT)
    for value in (False, 1, "true", None):
        response = analyze(ready, self_and_adult_confirmed=value)
        assert response.json()["detail"] == "photo_check_confirmation_required"
    for photos in ([], [jpeg()] * 6, ["not base64!"], [base64.b64encode(b"text").decode()]):
        assert analyze(ready, photos=photos).status_code == 422
    assert ready.model.seen == []
    assert ready.gemini.calls == []
    assert post(ready, f"{MODELS}/unknown/analyses", {}).status_code == 404
    ready.client.cookies.clear()
    assert ready.client.get(MODELS).status_code == 401


def test_refused_photos_are_never_scored_and_reasons_stay_neutral(ready):
    post(ready, f"{URL}/consent", CONSENT)
    # A possible minor, nudity and several people all give the same neutral reason.
    ready.gemini.replies = [
        screened(
            {"refusal": "appears_under_18"},
            {"refusal": "no_person"},
            {"refusal": "explicit"},
            {"scores": [5] * 6},
            {},
        )
    ]
    ready.model.scores = [4.0]
    photos = analyze(ready, 5).json()["photos"]
    assert [p["refusal_reason"] for p in photos] == [
        "cannot_analyse",
        "no_person",
        "cannot_analyse",
        "low_quality",
        None,
    ]
    assert [p["score"] for p in photos] == [None, None, None, None, 4]
    assert len(ready.model.seen) == 1


@pytest.mark.parametrize(
    "reply",
    [
        (500, b"private photo details"),
        (200, b"not json"),
        (200, gemini_reply([photo_json(0)])),
        (200, gemini_reply([photo_json(0), photo_json(0)])),
        (200, gemini_reply([photo_json(0), photo_json(2)])),
    ],
)
def test_failed_or_incomplete_screening_withholds_every_score(ready, reply, caplog):
    post(ready, f"{URL}/consent", CONSENT)
    ready.gemini.replies = [reply] * 5
    response = analyze(ready, 2)
    assert (response.status_code, response.json()["detail"]) == (503, "native_check_failed")
    assert ready.model.seen == []
    assert "private photo details" not in caplog.text


def test_failing_model_withholds_every_score(ready):
    post(ready, f"{URL}/consent", CONSENT)
    ready.gemini.replies = [screened({}, {})]
    ready.model.scores = [4.0]  # The second photo fails.
    response = analyze(ready, 2)
    assert response.status_code == 503 and "score" not in response.text


def test_switching_off_mid_request_withholds_the_result_and_logs_are_anonymous(ready, caplog):
    post(ready, f"{URL}/consent", CONSENT)
    caplog.set_level("INFO", logger="aevyra.photo_check.native")
    ready.gemini.replies = [ok(), ok()]
    ready.model.scores = [4.0]
    assert analyze(ready).status_code == 200
    record = next(r for r in caplog.records if r.msg == "native_check_completed")
    event = json.loads(JsonFormatter().format(record))
    assert set(event) == {"timestamp", "event", "model_version", "scored", "refused"}

    def off(payload):
        ready.switch.unlink()
        return 4.0

    ready.model.predict = off
    assert analyze(ready).status_code == 503


def test_skipped_scores_are_explained_and_the_monitor_shows_counts_only(ready, caplog):
    caplog.set_level("INFO", logger="aevyra.photo_check.beta")
    settings = configure(ready, FakeTransport([ok(), ok(base=1), ok(refusal="explicit"), ok()]))
    accept(ready)
    submit(ready)
    flag = ready.switch.parent / "enabled"
    flag.touch()
    submit(ready)
    submit(ready)
    events = [json.loads(JsonFormatter().format(r)) for r in caplog.records]
    skipped = [e["reason"] for e in events if e["event"] == "photo_beta_skipped"]
    assert skipped == ["switched_off", "no_eligible_photo", "no_eligible_photo"]
    for event in events:
        if event["event"] == "photo_beta_skipped":
            assert set(event) == {"timestamp", "event", "reason"}
    post(ready, f"{URL}/consent", CONSENT)
    ready.model.scores = [4.0]
    assert analyze(ready).status_code == 200
    summary = report(ready.sessions, settings, 7)
    assert summary["photos"] == {"passed_quality": 1, "below_quality": 1, "refused": 1}
    assert summary["gemini_checks"] == {"completed": 3}
    assert summary["v1_score_in_gemini_check"] is True
    assert summary["v1_screenings"] == {"completed": 1}
    assert summary["standalone"] == {"auvylen-v1": "ready"}
    text = json.dumps(summary)
    with ready.sessions() as session:
        for row in session.scalars(select(PhotoCheckAnalysis)):
            assert str(row.id) not in text and str(row.user_id) not in text


def test_registered_version_and_files_match_the_pinned_model():
    from aevyra_inference import photo_ridge

    assert native.V1_VERSION == photo_ridge.VERSION
    assert native.V1.files == (photo_ridge.HEAD, photo_ridge.VISION)
