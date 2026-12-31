"""Repeating a photo check with the same Idempotency-Key returns its result, never a new charge."""

from datetime import timedelta
from uuid import uuid4

from aevyra_api.commercial.models import now
from aevyra_api.photo_check.models import PhotoCheckAnalysis, PhotoCheckBudgetDay
from sqlalchemy import select
from test_credits import credits as credits
from test_credits import csrf_headers, register
from test_photo_check import (
    BASE,
    FakeTransport,
    accept,
    balance,
    configure,
    grant,
    jpeg,
    ledger,
    ok,
    status,
)


def send(fixture, key, *, language="en", size=(400, 500)):
    headers = csrf_headers(fixture.client)
    if key is not None:
        headers["Idempotency-Key"] = str(key)
    body = {"photos": [jpeg(size)], "language": language, "self_and_adult_confirmed": True}
    return fixture.client.post(BASE + "/analyses", json=body, headers=headers)


def paid(fixture, replies, amount=5):
    """A user without free checks, so every new check costs a Credit."""
    user = register(fixture.client)["public_user_id"]
    transport = FakeTransport(replies)
    configure(fixture, transport, photo_check_free_signup=0, photo_check_free_weekly=0)
    accept(fixture)
    grant(fixture, user, amount)
    return user, transport


def rows(fixture):
    with fixture.sessions() as session:
        return list(session.scalars(select(PhotoCheckAnalysis)))


def test_a_repeat_returns_the_same_result_without_a_second_call_or_charge(credits):
    user, transport = paid(credits, [ok(base=7)], amount=1)
    key = uuid4()
    first = send(credits, key)
    assert first.status_code == 200, first.text
    assert balance(credits, user) == 0
    # The daily budget and the empty wallet do not stand between a user and a paid result.
    with credits.sessions.begin() as session:
        session.scalars(select(PhotoCheckBudgetDay)).one().spent_micro_usd = 10**9
    again = send(credits, key)
    assert again.status_code == 200, again.text
    ignored = {"created_at"}
    assert {k: v for k, v in again.json().items() if k not in ignored} == {
        k: v for k, v in first.json().items() if k not in ignored
    }
    assert again.json()["credits_charged"] == 1 and again.json()["advanced"] is True
    assert len(transport.calls) == 1
    assert ledger(credits) == [("PHOTO_CHECK", -1)]


def test_a_free_check_is_not_used_twice(credits):
    register(credits.client)
    configure(credits, FakeTransport([ok()]))
    accept(credits)
    key = uuid4()
    assert send(credits, key).json()["free_checks_now"] == 3
    assert send(credits, key).json()["free_checks_now"] == 3
    assert status(credits)["free_checks_now"] == 3


def test_other_photos_other_settings_and_no_key_are_new_checks(credits):
    user, transport = paid(credits, [ok(), ok(), ok(), ok(), ok()])
    key = uuid4()
    for response in (
        send(credits, key),
        send(credits, key, size=(500, 500)),
        send(credits, key, language="zh-CN"),
        send(credits, None),
        send(credits, None),
    ):
        assert response.status_code == 200, response.text
    assert len(transport.calls) == 5 and balance(credits, user) == 0


def test_a_failed_check_is_refunded_and_the_same_request_can_run_again(credits):
    user, transport = paid(credits, [(500, b"{}"), (500, b"{}"), (500, b"{}"), ok()], amount=1)
    key = uuid4()
    failed = send(credits, key)
    assert failed.json()["detail"] == "photo_check_provider_failed"
    assert balance(credits, user) == 1
    assert all(row.request_key is None for row in rows(credits))
    transport.replies = [ok()]
    assert send(credits, key).status_code == 200
    assert balance(credits, user) == 0


def reserve(fixture, key):
    """Put a completed check back to the state it has while Gemini is still answering."""
    assert send(fixture, key).status_code == 200
    with fixture.sessions.begin() as session:
        row = session.scalars(select(PhotoCheckAnalysis)).one()
        row.status, row.result, row.completed_at = "RESERVED", None, None
        return row.id


def test_a_repeat_while_the_check_runs_waits_instead_of_charging(credits):
    user, transport = paid(credits, [ok()])
    key = uuid4()
    reserve(credits, key)
    response = send(credits, key)
    assert response.status_code == 409
    assert response.json()["detail"] == "photo_check_in_progress"
    assert len(transport.calls) == 1 and balance(credits, user) == 4


def test_an_abandoned_check_is_refunded_before_the_repeat_runs(credits):
    user, transport = paid(credits, [ok(), ok()])
    key = uuid4()
    abandoned = reserve(credits, key)
    with credits.sessions.begin() as session:
        session.get(PhotoCheckAnalysis, abandoned).created_at = now() - timedelta(minutes=11)
    response = send(credits, key)
    assert response.status_code == 200, response.text
    assert response.json()["id"] != str(abandoned)
    assert len(transport.calls) == 2 and balance(credits, user) == 4


def test_another_account_never_receives_the_result(credits):
    _, transport = paid(credits, [ok(), ok()])
    key = uuid4()
    first = send(credits, key)
    credits.client.cookies.clear()
    other = register(credits.client, "someone-else")
    accept(credits)
    refused = send(credits, key)
    assert refused.json()["detail"] == "photo_check_insufficient_credits"
    grant(credits, other["public_user_id"], 1)
    assert send(credits, key).json()["id"] != first.json()["id"]
    assert len(transport.calls) == 2


def test_the_key_is_stored_only_as_a_digest_and_expires_with_the_result(credits):
    _, _ = paid(credits, [ok(), ok()])
    key = uuid4()
    assert send(credits, key).status_code == 200
    (row,) = rows(credits)
    assert row.request_key is not None and len(row.request_key) == 64
    assert str(key) not in row.request_key and key.hex not in row.request_key
    with credits.sessions.begin() as session:
        session.get(PhotoCheckAnalysis, row.id).created_at = now() - timedelta(days=31)
    assert send(credits, uuid4()).status_code == 200  # Any check sweeps old results.
    with credits.sessions() as session:
        old = session.get(PhotoCheckAnalysis, row.id)
        assert old.result is None and old.request_key is None


def test_a_malformed_key_is_refused_before_gemini(credits):
    user, transport = paid(credits, [])
    assert send(credits, "not-a-uuid").status_code == 422
    assert transport.calls == [] and balance(credits, user) == 5
