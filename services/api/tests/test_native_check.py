"""Standalone Auvylen V1: separate switch, consent and safeguards. Generated pictures only."""

import base64
import json
from io import BytesIO

import pytest
from aevyra_api.logging import JsonFormatter
from aevyra_api.photo_check import native
from aevyra_api.photo_check.models import PhotoCheckAnalysis, PhotoCheckConsent
from aevyra_api.photo_check.monitor import report
from aevyra_api.photo_check.safeguards import REQUIRED, REVIEWED, BasicQuality
from aevyra_contracts.photo_check import NATIVE_CONSENT_VERSION
from PIL import Image, ImageFilter
from sqlalchemy import func, select
from test_credits import credits as credits
from test_credits import csrf_headers, register
from test_photo_check import FakeTransport, accept, configure, jpeg, ok, submit

MODELS = "/api/v1/photo-check/models"
URL = f"{MODELS}/auvylen-v1"
CONSENT = {
    "consent_version": NATIVE_CONSENT_VERSION,
    "adult_confirmed": True,
    "processing_accepted": True,
}


class Guard:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), 0

    def refuse(self, payload):
        self.calls += 1
        answer = self.answers.pop(0) if self.answers else None
        if isinstance(answer, Exception):
            raise answer
        return answer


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
    """Every requirement met, with fake safeguards and a fake model."""
    register(credits.client)
    settings = credits.client.app.state.settings
    settings.private_model_root = tmp_path
    root = tmp_path / native.V1.directory
    root.mkdir()
    for name in native.V1.files:
        (root / name).write_bytes(b"test placeholder")
    credits.switch = native.V1.switch(settings)
    credits.switch.touch()
    credits.guards = {name: Guard() for name in REQUIRED}
    credits.client.app.state.native_safeguards = credits.guards
    credits.model = Model()
    from aevyra_inference import photo_ridge

    monkeypatch.setattr(photo_ridge, "load_model", lambda root: credits.model)
    return credits


def test_v1_stays_closed_without_reviewed_safeguards_even_when_switched_on(ready):
    # Nothing in this release satisfies the safeguards, so nothing can open the entrance.
    assert dict(REVIEWED) == {}
    del ready.client.app.state.native_safeguards
    state = entrances(ready)["auvylen-v1"]
    assert (state["available"], state["reason"]) == (False, "safeguards_pending")
    assert post(ready, f"{URL}/consent", CONSENT).status_code == 503
    response = analyze(ready)
    assert (response.status_code, response.json()["detail"]) == (503, "native_check_unavailable")
    for missing in REQUIRED:
        ready.client.app.state.native_safeguards = {
            name: guard for name, guard in ready.guards.items() if name != missing
        }
        assert entrances(ready)["auvylen-v1"]["reason"] == "safeguards_pending", missing
        assert analyze(ready).status_code == 503
    assert ready.model.seen == []


def test_each_entrance_has_its_own_switch(ready):
    # V1 works while Gemini is off.
    state = entrances(ready)
    assert state["gemini"]["reason"] == "disabled" and state["auvylen-v1"]["available"] is True
    assert (state["auvylen-v1"]["scale"], state["gemini"]["scale"]) == ([1, 7], None)
    # Gemini works while V1 is off, and the switch for the added score does not open V1.
    configure(ready, FakeTransport([ok()]))
    ready.switch.unlink()
    (ready.switch.parent / "enabled").touch()
    state = entrances(ready)
    assert state["gemini"]["available"] is True
    assert state["auvylen-v1"]["reason"] == "disabled"
    assert analyze(ready).status_code == 503
    # Nor does opening V1 add its score to the Gemini check.
    (ready.switch.parent / "enabled").unlink()
    ready.switch.touch()
    accept(ready)
    assert "native_score" not in submit(ready).json()["photos"][0]


def test_missing_files_or_release_review_keep_v1_closed(ready):
    root = ready.switch.parent
    settings = ready.client.app.state.settings
    data = native.NativeCheckService(ready.sessions, settings, native.V1, ready.guards)
    settings.api_environment = "staging"
    assert data.availability() == "not_approved"
    (root / "release.json").write_text("{}")
    assert data.availability() == "not_approved"
    (root / native.V1.files[0]).unlink()
    assert data.availability() == "not_installed"


def test_v1_never_uses_gemini_its_consent_budget_or_quota(ready):
    transport = FakeTransport([])
    configure(ready, transport)
    accept(ready)  # The Gemini terms do not cover V1.
    assert entrances(ready)["auvylen-v1"]["consent_required"] is True
    assert analyze(ready).json()["detail"] == "native_check_consent_required"
    before = ready.client.get("/api/v1/photo-check/status").json()
    assert post(ready, f"{URL}/consent", CONSENT).status_code == 200
    assert post(ready, f"{URL}/consent", CONSENT).status_code == 200
    ready.model.scores = [3.25, 9.0, -2.0]
    result = analyze(ready, 3).json()
    assert [photo["score"] for photo in result["photos"]] == [3.25, 7, 1]
    assert [photo["raw_score"] for photo in result["photos"]] == [3.25, 9, -2]
    assert (result["model"], result["version"]) == ("auvylen-v1", native.V1_VERSION)
    assert ready.model.seen[0] == base64.b64decode(jpeg())
    assert transport.calls == []
    assert ready.client.get("/api/v1/photo-check/status").json() == before
    with ready.sessions() as session:
        assert session.scalar(select(func.count()).select_from(PhotoCheckAnalysis)) == 0
        assert session.scalar(select(func.count()).select_from(PhotoCheckConsent)) == 2


def test_own_adult_confirmation_and_valid_photos_are_required_every_time(ready):
    post(ready, f"{URL}/consent", CONSENT)
    for value in (False, 1, "true", None):
        response = analyze(ready, self_and_adult_confirmed=value)
        assert response.json()["detail"] == "photo_check_confirmation_required"
    for photos in ([], [jpeg()] * 6, ["not base64!"], [base64.b64encode(b"text").decode()]):
        assert analyze(ready, photos=photos).status_code == 422
    assert ready.model.seen == []
    assert all(guard.calls == 0 for guard in ready.guards.values())
    assert post(ready, f"{MODELS}/unknown/analyses", {}).status_code == 404
    ready.client.cookies.clear()
    assert ready.client.get(MODELS).status_code == 401


def test_refused_photos_are_never_scored_and_reasons_stay_neutral(ready):
    post(ready, f"{URL}/consent", CONSENT)
    ready.guards["minor"].answers = ["cannot_analyse"]
    ready.guards["person"].answers = ["no_person"]
    ready.guards["quality"].answers = ["blurry"]
    ready.model.scores = [4.0]
    photos = analyze(ready, 4).json()["photos"]
    assert [p["refusal_reason"] for p in photos] == ["cannot_analyse", "no_person", "blurry", None]
    assert [p["score"] for p in photos] == [None, None, None, 4]
    assert len(ready.model.seen) == 1
    # A safeguard that would reveal why a person was refused is treated as a failure.
    ready.guards["minor"].answers = ["blurry"]
    assert analyze(ready).status_code == 503


@pytest.mark.parametrize("name", REQUIRED)
def test_a_failing_safeguard_withholds_every_score(ready, name, caplog):
    post(ready, f"{URL}/consent", CONSENT)
    ready.guards[name].answers = [None, RuntimeError("private photo details")]
    ready.model.scores = [4.0, 4.0]
    response = analyze(ready, 2)
    assert (response.status_code, response.json()["detail"]) == (503, "native_check_failed")
    assert "score" not in response.text and "private photo details" not in caplog.text


def test_switching_off_mid_request_withholds_the_result_and_logs_are_anonymous(ready, caplog):
    post(ready, f"{URL}/consent", CONSENT)
    caplog.set_level("INFO", logger="aevyra.photo_check.native")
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


def test_basic_quality_rejects_small_dark_bright_and_blurred_pictures():
    def encoded(image):
        output = BytesIO()
        image.save(output, "PNG")
        return output.getvalue()

    picture = Image.effect_noise((640, 800), 60).convert("RGB")
    quality = BasicQuality()
    assert quality.refuse(encoded(picture)) is None
    assert quality.refuse(encoded(picture.resize((200, 250)))) == "too_small"
    assert quality.refuse(encoded(picture.point(lambda v: v // 8))) == "too_dark"
    assert quality.refuse(encoded(picture.point(lambda v: 235 + v // 16))) == "too_bright"
    assert quality.refuse(encoded(picture.filter(ImageFilter.GaussianBlur(12)))) == "blurry"


def test_skipped_scores_are_explained_and_the_monitor_shows_counts_only(ready, caplog):
    caplog.set_level("INFO", logger="aevyra.photo_check.beta")
    settings = configure(ready, FakeTransport([ok(), ok(base=1), ok(refusal="explicit")]))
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
    summary = report(ready.sessions, settings, 7)
    assert summary["photos"] == {"passed_quality": 1, "below_quality": 1, "refused": 1}
    assert summary["gemini_checks"] == {"completed": 3}
    assert summary["v1_score_in_gemini_check"] is True
    assert summary["standalone"] == {"auvylen-v1": "safeguards_pending"}
    text = json.dumps(summary)
    with ready.sessions() as session:
        for row in session.scalars(select(PhotoCheckAnalysis)):
            assert str(row.id) not in text and str(row.user_id) not in text


def test_registered_version_and_files_match_the_pinned_model():
    from aevyra_inference import photo_ridge

    assert native.V1_VERSION == photo_ridge.VERSION
    assert native.V1.files == (photo_ridge.HEAD, photo_ridge.VISION)
