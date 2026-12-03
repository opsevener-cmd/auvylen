from datetime import timedelta
from uuid import UUID, uuid4

from aevyra_api.accounts import COOKIE
from aevyra_api.admin_models import AdminAudit
from aevyra_api.commercial.models import Analysis, AnalysisResult, now
from aevyra_api.credits.ledger import append_credit, lock_wallet
from aevyra_api.credits.models import AccountSession, CreditTransaction, User, Wallet
from aevyra_api.photo_check.models import PhotoCheckAnalysis, PhotoCheckConsent
from aevyra_api.preferences.models import PreferenceDataset, PreferenceProject
from aevyra_api.research.models import ResearchAccess, ResearchJob
from sqlalchemy import func, select
from test_credits import PASSWORD, csrf_headers, register, run_analysis
from test_credits import credits as credits
from test_owner import login_owner, owner, post

IDENTIFIER = "erase.me@example.test"


def seed_usage(credits, public_user_id):
    """A balance, a Credit analysis, a photo check, a research job and a kept dataset."""
    with credits.sessions.begin() as session:
        user = session.scalar(select(User).where(User.public_user_id == public_user_id))
        wallet = lock_wallet(session, user.id)
        append_credit(
            session,
            wallet,
            amount=25,
            kind="PROMOTION",
            reference_type="test",
            reference_id="fixture",
            key=str(uuid4()),
        )
        session.add(
            PhotoCheckConsent(
                user_id=user.id,
                consent_version="v1",
                adult_confirmed=True,
                processing_accepted=True,
            )
        )
        session.add(
            PhotoCheckAnalysis(
                user_id=user.id,
                day=now().date(),
                status="COMPLETED",
                photo_count=1,
                language="en",
                model="synthetic",
                prompt_version="p1",
                consent_version="v1",
                reserved_micro_usd=10,
                result={"technique": 7},
                funding="free_signup",
            )
        )
        session.add(ResearchAccess(user_id=user.id, enabled=True, reason="Synthetic grant"))
        session.add(
            ResearchJob(
                user_id=user.id,
                request_key="job-1",
                provider="synthetic",
                payload={"private": True},
            )
        )
        project = PreferenceProject(user_id=user.id, name="Mine")
        session.add(project)
        session.flush()
        session.add(
            PreferenceDataset(
                project_id=project.id,
                name="Uploads",
                source="self",
                source_url="",
                license="own",
                rating_min=1,
                rating_max=5,
                consent_version="v1",
                expires_at=now() + timedelta(days=30),
            )
        )
    assert run_analysis(credits).status_code == 200


def delete_self(credits, **body):
    return credits.client.post(
        "/api/v1/account/delete",
        json={"password": PASSWORD, "confirmation": "DELETE", **body},
        headers=csrf_headers(credits.client),
    )


def stored(credits, public_user_id):
    with credits.sessions() as session:
        return session.scalar(select(User).where(User.public_user_id == public_user_id))


def assert_erased(credits, public_user_id):
    with credits.sessions() as session:
        user = session.scalar(select(User).where(User.public_user_id == public_user_id))
        assert user.erased_at is not None and user.disabled_at is not None
        assert user.login_identifier == "deleted:" + public_user_id
        wallet = session.scalar(select(Wallet).where(Wallet.user_id == user.id))
        assert wallet.cached_balance == 0
        entries = list(
            session.scalars(
                select(CreditTransaction).where(CreditTransaction.wallet_id == wallet.id)
            )
        )
        # History is kept; the forfeit is a compensating entry, and the ledger reconciles.
        assert sum(e.amount for e in entries) == 0
        assert [e.transaction_type for e in entries].count("ACCOUNT_ERASURE") == 1
        for model in (PhotoCheckAnalysis, PhotoCheckConsent, AccountSession, Analysis):
            assert not session.scalar(
                select(func.count()).select_from(model).where(model.user_id == user.id)
            )
        assert not session.scalar(select(func.count()).select_from(AnalysisResult))
        assert session.get(ResearchAccess, user.id) is None
        assert not session.scalar(
            select(func.count()).select_from(ResearchJob).where(ResearchJob.user_id == user.id)
        )
        return session.scalar(
            select(PreferenceDataset)
            .join(PreferenceProject)
            .where(PreferenceProject.user_id == user.id)
        )


def test_self_erasure_requires_password_and_confirmation(credits):
    user = register(credits.client, IDENTIFIER)
    assert (
        credits.client.post(
            "/api/v1/account/delete",
            json={"password": PASSWORD, "confirmation": "delete"},
            headers=csrf_headers(credits.client),
        ).status_code
        == 422
    )
    wrong = credits.client.post(
        "/api/v1/account/delete",
        json={"password": "not-the-password", "confirmation": "DELETE"},
        headers=csrf_headers(credits.client),
    )
    assert wrong.status_code == 403
    no_csrf = credits.client.post(
        "/api/v1/account/delete", json={"password": PASSWORD, "confirmation": "DELETE"}
    )
    assert no_csrf.status_code == 403
    assert stored(credits, user["public_user_id"]).erased_at is None


def test_self_erasure_removes_usage_and_keeps_photos(credits):
    user = register(credits.client, IDENTIFIER)
    seed_usage(credits, user["public_user_id"])
    balance = credits.client.get("/api/v1/account").json()["wallet"]["balance"]
    assert 0 < balance < 25  # the analysis was paid for
    response = delete_self(credits)
    assert response.status_code == 200, response.text
    assert response.json() == {"erased": True, "photos_deleted": False}
    assert COOKIE not in credits.client.cookies
    dataset = assert_erased(credits, user["public_user_id"])
    assert dataset is not None and dataset.deleted_at is None  # voluntary uploads kept
    assert credits.client.get("/api/v1/auth/me").status_code == 401
    login = credits.client.post(
        "/api/v1/auth/login",
        json={"login_identifier": IDENTIFIER, "password": PASSWORD},
        headers=csrf_headers(credits.client),
    )
    assert login.status_code == 401
    with credits.sessions() as session:
        audit = session.scalar(select(AdminAudit).where(AdminAudit.action == "account.erase"))
        assert audit.target == user["public_user_id"]
        assert audit.details["initiator"] == "self"
        assert audit.details["result"]["counts"]["credits_forfeited"] == balance
    # The released name can be registered again as a brand-new account.
    again = register(credits.client, IDENTIFIER)
    assert again["public_user_id"] != user["public_user_id"]


def test_self_erasure_deletes_photos_only_with_agreement(credits):
    user = register(credits.client, IDENTIFIER)
    seed_usage(credits, user["public_user_id"])
    response = delete_self(credits, delete_photos=True)
    assert response.status_code == 200, response.text
    assert response.json()["photos_deleted"] is True
    dataset = assert_erased(credits, user["public_user_id"])
    assert dataset.deleted_at is not None  # removed by the existing retention purge


def test_owner_cannot_delete_own_account(credits):
    owner(credits)
    from test_owner import OWNER_PASSWORD

    response = credits.client.post(
        "/api/v1/account/delete",
        json={"password": OWNER_PASSWORD, "confirmation": "DELETE"},
        headers=csrf_headers(credits.client),
    )
    assert response.status_code == 403


def test_owner_erases_standard_user_and_keeps_photos(credits):
    user = register(credits.client, IDENTIFIER)
    seed_usage(credits, user["public_user_id"])
    target = user["public_user_id"]
    owner(credits)
    mismatch = post(credits, f"/users/{target}/erase", confirm_public_user_id="usr_wrong")
    assert mismatch.status_code == 422
    key = str(uuid4())
    body = {
        "idempotency_key": key,
        "reason": "User asked by email",
        "confirm_public_user_id": target,
    }
    first = credits.client.post(
        f"/api/v1/owner/users/{target}/erase", json=body, headers=csrf_headers(credits.client)
    )
    assert first.status_code == 200, first.text
    assert first.json()["data"]["photos_deleted"] is False
    replay = credits.client.post(
        f"/api/v1/owner/users/{target}/erase", json=body, headers=csrf_headers(credits.client)
    )
    assert replay.json() == first.json()
    dataset = assert_erased(credits, target)
    assert dataset.deleted_at is None
    again = post(credits, f"/users/{target}/erase", confirm_public_user_id=target)
    assert again.status_code == 409
    assert post(credits, f"/users/{target}/status", disabled=False).status_code == 409
    assert post(credits, f"/users/{target}/credits", amount=5).status_code == 409
    listed = credits.client.get("/api/v1/owner/users?status=deleted").json()
    assert [i["public_user_id"] for i in listed["items"]] == [target]
    assert listed["items"][0]["deleted"] is True
    owner_id = login_owner(credits)["public_user_id"]
    assert (
        post(credits, f"/users/{owner_id}/erase", confirm_public_user_id=owner_id).status_code
        == 403
    )


def test_study_photos_kept_by_default_and_withdrawn_with_agreement(credits, tmp_path):
    from aevyra_api.studies.models import Photo
    from test_studies import approve, create, join, login, photo, setup

    setup(credits, tmp_path)
    study, code = create(credits)
    photos = {}
    for name in ("fixture-keeper", "fixture-leaver"):
        account, member = join(credits, code, "contributor", name)
        approve(credits, study, member, name + "-proof")
        login(credits, name)
        response = photo(credits, study, color=60 if name == "fixture-keeper" else 140)
        assert response.status_code in (200, 201), response.text
        photos[name] = (account["public_user_id"], response.json()["id"])

    login(credits, "fixture-keeper")
    assert delete_self(credits).status_code == 200
    login(credits, "fixture-leaver")
    assert delete_self(credits, delete_photos=True).status_code == 200
    with credits.sessions() as session:
        kept = session.get(Photo, UUID(photos["fixture-keeper"][1]))
        gone = session.get(Photo, UUID(photos["fixture-leaver"][1]))
        assert kept.review != "DELETED" and kept.artifact_id is not None
        assert gone.review == "DELETED" and gone.artifact_id is None
        for public_id, _ in photos.values():
            assert stored(credits, public_id).erased_at is not None
