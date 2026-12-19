import hashlib
import hmac
import json
import time

import pytest
from aevyra_api.commercial.models import PaymentEvent
from aevyra_api.commercial.state import DomainError
from aevyra_api.config import Settings
from aevyra_api.credits.models import CreditPurchase, CreditTransaction, User, Wallet
from aevyra_api.credits.purchases import CreditPurchaseService
from aevyra_api.payments.stripe_checkout import (
    CheckoutSession,
    StripeUnavailable,
    verify_webhook,
)
from sqlalchemy import func, select
from test_credits import TestLimiter, csrf_headers, register

WEBHOOK_SECRET = "whsec_test_only_local_secret"
TEST_KEY = "sk_test_" + "x" * 24


class FakeStripe:
    def __init__(self) -> None:
        self.requests = []
        self.fail = False

    def create_checkout_session(self, request):
        self.requests.append(request)
        if self.fail:
            raise StripeUnavailable("URLError")
        return CheckoutSession(
            f"cs_test_{len(self.requests)}", "https://checkout.stripe.com/c/pay/test"
        )


def stripe_settings(**overrides) -> Settings:
    values = {
        "api_environment": "test",
        "stripe_checkout_enabled": True,
        "stripe_secret_key": TEST_KEY,
        "stripe_webhook_secret": WEBHOOK_SECRET,
        "stripe_return_url": "http://localhost:3000",
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)


@pytest.fixture
def shop(commerce):
    app = commerce.client.app
    app.state.rate_limiter = TestLimiter()
    app.state.settings = stripe_settings()
    fake = FakeStripe()
    app.state.credit_purchases = CreditPurchaseService(
        commerce.sessions, fake, "http://localhost:3000"
    )
    commerce.fake_stripe = fake
    return commerce


def sign(payload: bytes, secret: str = WEBHOOK_SECRET, timestamp: int | None = None) -> str:
    t = int(time.time()) if timestamp is None else timestamp
    v1 = hmac.new(secret.encode(), f"{t}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={t},v1={v1}"


def event(
    session_id,
    purchase_id,
    *,
    event_id="evt_1",
    kind="checkout.session.completed",
    amount=199,
    currency="gbp",
    paid=True,
    livemode=False,
):
    return {
        "id": event_id,
        "type": kind,
        "livemode": livemode,
        "data": {
            "object": {
                "id": session_id,
                "client_reference_id": purchase_id,
                "amount_total": amount,
                "currency": currency,
                "payment_status": "paid" if paid else "unpaid",
            }
        },
    }


def deliver(client, body: dict, signature: str | None = None):
    payload = json.dumps(body).encode()
    return client.post(
        "/api/v1/payments/webhooks/stripe",
        content=payload,
        headers={
            "Stripe-Signature": signature or sign(payload),
            "Content-Type": "application/json",
        },
    )


def balance(shop) -> int:
    with shop.sessions() as session:
        return session.scalar(select(Wallet.cached_balance))


def checkout(shop, slug="credits-10-test"):
    register(shop.client)
    response = shop.client.post(
        "/api/v1/credit-checkout", json={"pack_slug": slug}, headers=csrf_headers(shop.client)
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_packs_come_from_server_records(shop) -> None:
    register(shop.client)
    packs = shop.client.get("/api/v1/credit-packs").json()
    assert [(p["slug"], p["credits"], p["price_amount"], p["currency"]) for p in packs] == [
        ("credits-10-test", 10, 199, "GBP"),
        ("credits-30-test", 30, 499, "GBP"),
    ]


def test_checkout_uses_pack_terms_and_redirect_is_not_payment(shop) -> None:
    started = checkout(shop)
    assert started["checkout_url"].startswith("https://checkout.stripe.com/")
    sent = shop.fake_stripe.requests[0]
    assert (sent.amount, sent.currency) == (199, "GBP")
    assert sent.success_url.startswith("http://localhost:3000/credits/purchase?purchase=cp_")
    status = shop.client.get(f"/api/v1/credit-purchases/{started['public_purchase_id']}")
    assert status.json()["status"] == "PENDING"
    assert balance(shop) == 0  # Only the webhook grants Credits.


def test_checkout_rejects_forged_price_fields(shop) -> None:
    register(shop.client)
    response = shop.client.post(
        "/api/v1/credit-checkout",
        json={"pack_slug": "credits-10-test", "price_amount": 1},
        headers=csrf_headers(shop.client),
    )
    assert response.status_code == 422


def test_checkout_requires_csrf_and_login(shop) -> None:
    assert shop.client.post("/api/v1/credit-checkout", json={"pack_slug": "x"}).status_code == 403
    assert shop.client.get("/api/v1/credit-packs").status_code == 401


def test_paid_webhook_grants_credits_once(shop) -> None:
    started = checkout(shop)
    body = event("cs_test_1", started["public_purchase_id"])
    first = deliver(shop.client, body)
    assert first.json() == {"outcome": "paid"}
    assert deliver(shop.client, body).json() == {"outcome": "duplicate"}
    second_id = event("cs_test_1", started["public_purchase_id"], event_id="evt_2")
    assert deliver(shop.client, second_id).json() == {"outcome": "already_paid"}
    assert balance(shop) == 10
    with shop.sessions() as session:
        entries = session.scalars(select(CreditTransaction)).all()
        assert [(e.amount, e.transaction_type) for e in entries if e.amount == 10] == [
            (10, "PURCHASE")
        ]
        purchase = session.scalar(select(CreditPurchase))
        assert purchase.status == "PAID" and purchase.credit_transaction_id is not None
    status = shop.client.get(f"/api/v1/credit-purchases/{started['public_purchase_id']}")
    assert status.json()["status"] == "PAID"


@pytest.mark.parametrize(
    "changes",
    [{"amount": 1}, {"currency": "usd"}, {"livemode": True}, {"purchase_id": "cp_other"}],
)
def test_mismatched_terms_are_rejected(shop, changes) -> None:
    started = checkout(shop)
    purchase_id = changes.pop("purchase_id", started["public_purchase_id"])
    response = deliver(shop.client, event("cs_test_1", purchase_id, **changes))
    assert response.json() == {"outcome": "rejected"}
    assert balance(shop) == 0
    with shop.sessions() as session:
        assert session.scalar(select(PaymentEvent.processing_status)) == "REJECTED"


def test_delayed_payment_waits_for_async_success(shop) -> None:
    started = checkout(shop)
    pid = started["public_purchase_id"]
    assert deliver(shop.client, event("cs_test_1", pid, paid=False)).json() == {
        "outcome": "awaiting_payment"
    }
    assert balance(shop) == 0
    later = event(
        "cs_test_1", pid, event_id="evt_2", kind="checkout.session.async_payment_succeeded"
    )
    assert deliver(shop.client, later).json() == {"outcome": "paid"}
    assert balance(shop) == 10


def test_expired_session_closes_purchase(shop) -> None:
    started = checkout(shop)
    body = event("cs_test_1", started["public_purchase_id"], kind="checkout.session.expired")
    assert deliver(shop.client, body).json() == {"outcome": "closed"}
    status = shop.client.get(f"/api/v1/credit-purchases/{started['public_purchase_id']}")
    assert status.json()["status"] == "EXPIRED"


def test_provider_failure_marks_purchase_failed_and_late_payment_still_counts(shop) -> None:
    register(shop.client)
    shop.fake_stripe.fail = True
    response = shop.client.post(
        "/api/v1/credit-checkout",
        json={"pack_slug": "credits-10-test"},
        headers=csrf_headers(shop.client),
    )
    assert response.status_code == 502
    assert "URLError" not in response.text
    with shop.sessions() as session:
        purchase = session.scalar(select(CreditPurchase))
        assert purchase.status == "FAILED" and purchase.provider_session_id is None
        public_id = purchase.public_purchase_id
    # The session call timed out after Stripe created it and the buyer paid anyway.
    assert deliver(shop.client, event("cs_test_late", public_id)).json() == {"outcome": "paid"}
    assert balance(shop) == 10


def test_bad_signatures_are_refused(shop) -> None:
    started = checkout(shop)
    body = event("cs_test_1", started["public_purchase_id"])
    payload = json.dumps(body).encode()
    for signature in (
        "",
        sign(payload, secret="whsec_wrong"),
        sign(payload, timestamp=int(time.time()) - 3600),
        sign(b"different body"),
    ):
        response = deliver(shop.client, body, signature=signature or "t=1")
        assert response.status_code == 400
    assert balance(shop) == 0


def test_other_users_cannot_read_a_purchase(shop) -> None:
    started = checkout(shop)
    shop.client.cookies.clear()
    register(shop.client, "second@example.test")
    response = shop.client.get(f"/api/v1/credit-purchases/{started['public_purchase_id']}")
    assert response.status_code == 404


def test_unknown_sessions_and_events_are_ignored(shop) -> None:
    assert deliver(shop.client, event("cs_test_none", "cp_none")).json() == {
        "outcome": "unknown_session"
    }
    other = {"id": "evt_x", "type": "customer.created", "data": {"object": {}}}
    assert deliver(shop.client, other).json() == {"outcome": "ignored"}


def test_routes_are_absent_when_disabled(commerce) -> None:
    payload = b"{}"
    response = commerce.client.post(
        "/api/v1/payments/webhooks/stripe",
        content=payload,
        headers={"Stripe-Signature": sign(payload)},
    )
    assert response.status_code == 404
    assert commerce.client.get("/api/v1/credit-packs").status_code == 404


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"stripe_secret_key": "sk_live_" + "x" * 24}, "test-mode"),
        ({"stripe_secret_key": None}, "test-mode"),
        ({"stripe_webhook_secret": None}, "WEBHOOK_SECRET"),
        ({"stripe_return_url": "http://auvylen.example"}, "origin"),
        ({"stripe_return_url": "https://auvylen.example/path"}, "origin"),
    ],
)
def test_settings_refuse_live_keys_and_bad_return_urls(overrides, message) -> None:
    with pytest.raises(ValueError, match=message):
        stripe_settings(**overrides)


def test_signature_verification_accepts_rotated_secrets() -> None:
    payload = b'{"id": "evt_1"}'
    t = int(time.time())
    good = hmac.new(WEBHOOK_SECRET.encode(), f"{t}.".encode() + payload, hashlib.sha256)
    header = f"t={t},v1={'0' * 64},v1={good.hexdigest()}"
    assert verify_webhook(payload, {"stripe-signature": header}, WEBHOOK_SECRET)["id"] == "evt_1"
    with pytest.raises(DomainError):
        verify_webhook(payload, {"stripe-signature": header}, WEBHOOK_SECRET, now=t + 301)


def test_purchase_entries_reconcile_with_wallet(shop) -> None:
    started = checkout(shop, "credits-30-test")
    deliver(shop.client, event("cs_test_1", started["public_purchase_id"], amount=499))
    with shop.sessions() as session:
        user = session.scalar(select(User))
        wallet = session.scalar(select(Wallet).where(Wallet.user_id == user.id))
        total = session.scalar(
            select(func.sum(CreditTransaction.amount)).where(
                CreditTransaction.wallet_id == wallet.id
            )
        )
        assert total == wallet.cached_balance
        assert wallet.cached_balance >= 30
