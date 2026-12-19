"""Stripe Checkout adapter: signature verification and Checkout Session creation.

Test mode only. Settings refuse live keys and the processor refuses live-mode events, so no
real funds can move until the owner records a decision and a later change lifts both guards.
No SDK is used: requests are form-encoded over urllib, as the photo check does for Gemini.
Keys, request bodies and provider responses are never logged.
"""

import hashlib
import hmac
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol, cast

from aevyra_api.commercial.state import DomainError

API_BASE = "https://api.stripe.com/v1"
SIGNATURE_TOLERANCE_SECONDS = 300
MAX_WEBHOOK_BYTES = 256 * 1024


@dataclass(frozen=True)
class CheckoutSessionRequest:
    public_purchase_id: str
    pack_name: str
    amount: int
    currency: str
    success_url: str
    cancel_url: str


@dataclass(frozen=True)
class CheckoutSession:
    session_id: str
    url: str


class StripeClient(Protocol):
    def create_checkout_session(self, request: CheckoutSessionRequest) -> CheckoutSession: ...


class StripeUnavailable(Exception):
    """Stripe could not create a session. Carries no provider text."""


class UrllibStripeClient:
    def __init__(self, secret_key: str, timeout_seconds: int = 20) -> None:
        self._secret_key = secret_key
        self._timeout = timeout_seconds

    def create_checkout_session(self, request: CheckoutSessionRequest) -> CheckoutSession:
        # payment_method_types is omitted on purpose: Checkout then offers the methods
        # enabled in the Dashboard (cards, Apple/Google Pay, Alipay, PayPal...).
        form = {
            "mode": "payment",
            "client_reference_id": request.public_purchase_id,
            "metadata[public_purchase_id]": request.public_purchase_id,
            "line_items[0][quantity]": "1",
            "line_items[0][price_data][currency]": request.currency.lower(),
            "line_items[0][price_data][unit_amount]": str(request.amount),
            "line_items[0][price_data][product_data][name]": request.pack_name,
            "success_url": request.success_url,
            "cancel_url": request.cancel_url,
        }
        http_request = urllib.request.Request(
            f"{API_BASE}/checkout/sessions",
            data=urllib.parse.urlencode(form).encode(),
            method="POST",
            headers={
                "Authorization": f"Bearer {self._secret_key}",
                "Content-Type": "application/x-www-form-urlencoded",
                # One purchase can only ever create one session, even across retries.
                "Idempotency-Key": f"auvylen-purchase-{request.public_purchase_id}",
            },
        )
        try:
            with urllib.request.urlopen(http_request, timeout=self._timeout) as response:
                body = json.loads(response.read(MAX_WEBHOOK_BYTES))
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            raise StripeUnavailable(type(exc).__name__) from None
        if not isinstance(body, dict):
            raise StripeUnavailable("unexpected_response")
        session_id, url = body.get("id"), body.get("url")
        if (
            not isinstance(session_id, str)
            or not session_id.startswith("cs_test_")
            or not isinstance(url, str)
            or not url.startswith("https://")
            or body.get("livemode") is not False
        ):
            raise StripeUnavailable("unexpected_response")
        return CheckoutSession(session_id, url)


def verify_webhook(
    payload: bytes,
    headers: Mapping[str, str],
    webhook_secret: str,
    *,
    now: float | None = None,
) -> dict[str, object]:
    """Verify a Stripe-Signature header and return the parsed event.

    Scheme: v1 = HMAC-SHA256(secret, f"{t}.{raw body}"); any v1 entry may match (secret
    rotation), and t must be within the tolerance window to bound replay.
    """
    header = headers.get("stripe-signature", "")
    timestamp: int | None = None
    signatures: list[str] = []
    for part in header.split(","):
        key, _, value = part.strip().partition("=")
        if key == "t" and value.isdigit():
            timestamp = int(value)
        elif key == "v1" and value:
            signatures.append(value)
    if timestamp is None or not signatures:
        raise DomainError("Invalid payment notification signature", 400)
    current = time.time() if now is None else now
    if abs(current - timestamp) > SIGNATURE_TOLERANCE_SECONDS:
        raise DomainError("Invalid payment notification signature", 400)
    expected = hmac.new(
        webhook_secret.encode(), f"{timestamp}.".encode() + payload, hashlib.sha256
    ).hexdigest()
    if not any(hmac.compare_digest(expected, candidate) for candidate in signatures):
        raise DomainError("Invalid payment notification signature", 400)
    try:
        event = json.loads(payload)
    except ValueError:
        raise DomainError("Invalid payment notification body", 400) from None
    if not isinstance(event, dict):
        raise DomainError("Invalid payment notification body", 400)
    return cast(dict[str, object], event)
