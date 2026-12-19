"""Buying Credit packs through Stripe Checkout (test mode only).

Only a verified Stripe webhook can mark a purchase PAID and grant Credits. The browser's
return to success_url is never trusted. Granting is one transaction: purchase row lock,
unique payment_events receipt, wallet lock, append-only ledger entry, PAID transition.
Refunds and disputes are not implemented; they need compensating ledger entries and a
separate design before live payments.
"""

import logging
from uuid import UUID, uuid4

from aevyra_contracts.accounts import CreditCheckoutView, CreditPackView, CreditPurchaseView
from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from aevyra_api.commercial.models import PaymentEvent, now
from aevyra_api.commercial.state import DomainError
from aevyra_api.credits.ledger import append_credit, lock_wallet
from aevyra_api.credits.models import CreditPack, CreditPurchase
from aevyra_api.payments.stripe_checkout import (
    CheckoutSessionRequest,
    StripeClient,
    StripeUnavailable,
)

logger = logging.getLogger("aevyra.purchases")

PROVIDER = "stripe"
PAID_EVENTS = {"checkout.session.completed", "checkout.session.async_payment_succeeded"}
CLOSED_EVENTS = {
    "checkout.session.expired": "EXPIRED",
    "checkout.session.async_payment_failed": "FAILED",
}


class CreditPurchaseService:
    def __init__(
        self, sessions: sessionmaker[Session], client: StripeClient, return_url: str
    ) -> None:
        self.sessions = sessions
        self.client = client
        self.return_url = return_url.rstrip("/")

    def packs(self) -> list[CreditPackView]:
        with self.sessions() as session:
            return [
                CreditPackView(
                    slug=pack.slug,
                    name=pack.name,
                    credits=pack.credits,
                    price_amount=pack.price_amount,
                    currency=pack.currency,
                )
                for pack in session.scalars(
                    select(CreditPack)
                    .where(CreditPack.active.is_(True))
                    .order_by(CreditPack.price_amount)
                )
            ]

    def start(self, user_id: UUID, pack_slug: str) -> CreditCheckoutView:
        # Commit the purchase before the remote call: the database transaction cannot
        # cover Stripe, so a crash leaves a CREATED row rather than an untracked session.
        with self.sessions.begin() as session:
            pack = session.scalar(
                select(CreditPack).where(CreditPack.slug == pack_slug, CreditPack.active.is_(True))
            )
            if pack is None:
                raise DomainError("Credit pack not found", 404)
            purchase = CreditPurchase(
                public_purchase_id=f"cp_{uuid4().hex}",
                user_id=user_id,
                pack_id=pack.id,
                credits=pack.credits,
                amount=pack.price_amount,
                currency=pack.currency,
                provider=PROVIDER,
                status="CREATED",
            )
            session.add(purchase)
            session.flush()
            public_id, pack_name = purchase.public_purchase_id, pack.name
            amount, currency = purchase.amount, purchase.currency
        target = f"{self.return_url}/credits/purchase?purchase={public_id}"
        try:
            checkout = self.client.create_checkout_session(
                CheckoutSessionRequest(
                    public_purchase_id=public_id,
                    pack_name=pack_name,
                    amount=amount,
                    currency=currency,
                    success_url=target + "&result=success",
                    cancel_url=target + "&result=cancelled",
                )
            )
        except StripeUnavailable as exc:
            logger.warning("stripe_session_failed", extra={"error_type": str(exc)})
            with self.sessions.begin() as session:
                failed = self._lock(session, public_id)
                failed.status = "FAILED"
            raise DomainError("Payment provider unavailable, please try again", 502) from None
        with self.sessions.begin() as session:
            pending = self._lock(session, public_id)
            pending.provider_session_id = checkout.session_id
            pending.status = "PENDING"
        return CreditCheckoutView(public_purchase_id=public_id, checkout_url=checkout.url)

    def view(self, user_id: UUID, public_id: str) -> CreditPurchaseView:
        with self.sessions() as session:
            purchase = session.scalar(
                select(CreditPurchase).where(CreditPurchase.public_purchase_id == public_id)
            )
            # Another user's purchase is indistinguishable from a missing one.
            if purchase is None or purchase.user_id != user_id:
                raise DomainError("Purchase not found", 404)
            return CreditPurchaseView(
                public_purchase_id=purchase.public_purchase_id,
                status=purchase.status,  # type: ignore[arg-type]
                credits=purchase.credits,
                price_amount=purchase.amount,
                currency=purchase.currency,
                created_at=purchase.created_at,
                paid_at=purchase.paid_at,
            )

    def handle_event(self, event: dict[str, object]) -> str:
        """Process a verified event. Returns an outcome name; the webhook always gets 200
        for events it understood, so Stripe does not retry deliveries that cannot change."""
        event_id, event_type = event.get("id"), event.get("type")
        data = event.get("data")
        obj = data.get("object") if isinstance(data, dict) else None
        if (
            not isinstance(event_id, str)
            or not 0 < len(event_id) <= 100
            or not isinstance(event_type, str)
            or not isinstance(obj, dict)
        ):
            raise DomainError("Invalid payment notification body", 400)
        if event_type not in PAID_EVENTS and event_type not in CLOSED_EVENTS:
            return "ignored"
        session_id = obj.get("id")
        if not isinstance(session_id, str):
            raise DomainError("Invalid payment notification body", 400)
        with self.sessions.begin() as session:
            purchase = session.scalar(
                select(CreditPurchase)
                .where(
                    CreditPurchase.provider == PROVIDER,
                    CreditPurchase.provider_session_id == session_id,
                )
                .with_for_update()
            )
            if purchase is None:
                # The session call may have timed out after Stripe created it (the purchase
                # was then marked FAILED with no session ID). Payment evidence still wins.
                reference = obj.get("client_reference_id")
                purchase = session.scalar(
                    select(CreditPurchase)
                    .where(
                        CreditPurchase.provider == PROVIDER,
                        CreditPurchase.public_purchase_id == reference,
                        CreditPurchase.provider_session_id.is_(None),
                    )
                    .with_for_update()
                )
                if purchase is None:
                    return "unknown_session"  # e.g. a session from another integration
                purchase.provider_session_id = session_id
            payload: dict[str, JsonValue] = {
                "session_id": session_id,
                "payment_status": str(obj.get("payment_status")),
                "amount_total": obj.get("amount_total")
                if isinstance(obj.get("amount_total"), int)
                else None,
                "currency": str(obj.get("currency")),
                "livemode": event.get("livemode") is True,
            }
            receipt = PaymentEvent(
                provider=PROVIDER,
                provider_event_id=event_id,
                event_type=event_type,
                payload=payload,
                processing_status="RECEIVED",
            )
            try:
                with session.begin_nested():
                    session.add(receipt)
                    session.flush()
            except IntegrityError:
                return "duplicate"  # Stripe redelivery; the first delivery decided.
            if event_type in CLOSED_EVENTS:
                if purchase.status in {"CREATED", "PENDING"}:
                    purchase.status = CLOSED_EVENTS[event_type]
                receipt.processing_status = "PROCESSED"
                receipt.processed_at = now()
                return "closed"
            if obj.get("payment_status") != "paid":
                # Delayed methods complete the session first and pay later.
                receipt.processing_status = "PROCESSED"
                receipt.processed_at = now()
                return "awaiting_payment"
            terms_match = (
                event.get("livemode") is False
                and obj.get("client_reference_id") == purchase.public_purchase_id
                and obj.get("amount_total") == purchase.amount
                and str(obj.get("currency")).upper() == purchase.currency
            )
            if not terms_match:
                receipt.processing_status = "REJECTED"
                receipt.processed_at = now()
                logger.warning(
                    "stripe_event_rejected", extra={"purchase": purchase.public_purchase_id}
                )
                return "rejected"
            if purchase.status == "PAID":
                receipt.processing_status = "PROCESSED"
                receipt.processed_at = now()
                return "already_paid"
            wallet = lock_wallet(session, purchase.user_id)
            entry = append_credit(
                session,
                wallet,
                amount=purchase.credits,
                kind="PURCHASE",
                reference_type="credit_purchase",
                reference_id=purchase.public_purchase_id,
                key=f"stripe-purchase:{purchase.public_purchase_id}",
                metadata={"provider": PROVIDER, "event": event_id},
            )
            purchase.credit_transaction_id = entry.id
            purchase.status = "PAID"
            purchase.paid_at = now()
            receipt.processing_status = "PROCESSED"
            receipt.processed_at = now()
            logger.info("credit_purchase_paid", extra={"purchase": purchase.public_purchase_id})
            return "paid"

    @staticmethod
    def _lock(session: Session, public_id: str) -> CreditPurchase:
        purchase = session.scalar(
            select(CreditPurchase)
            .where(CreditPurchase.public_purchase_id == public_id)
            .with_for_update()
        )
        if purchase is None:
            raise DomainError("Purchase not found", 404)
        return purchase
