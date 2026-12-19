from typing import cast

from aevyra_contracts.accounts import (
    CreditCheckoutRequest,
    CreditCheckoutView,
    CreditPackView,
    CreditPurchaseView,
)
from fastapi import APIRouter, Depends, Request
from starlette.concurrency import run_in_threadpool

from aevyra_api.commercial.state import DomainError
from aevyra_api.config import Settings
from aevyra_api.credits.purchases import CreditPurchaseService
from aevyra_api.payments.stripe_checkout import MAX_WEBHOOK_BYTES, verify_webhook
from aevyra_api.routes.accounts import CurrentUser, csrf, rate

router = APIRouter(prefix="/api/v1", tags=["Credit purchases"])


def enabled(request: Request) -> None:
    if not cast(Settings, request.app.state.settings).stripe_checkout_enabled:
        raise DomainError("Credit purchases are unavailable", 404)


router.dependencies = [Depends(enabled)]


def service(request: Request) -> CreditPurchaseService:
    return cast(CreditPurchaseService, request.app.state.credit_purchases)


@router.get("/credit-packs", response_model=list[CreditPackView])
def credit_packs(request: Request, user: CurrentUser) -> list[CreditPackView]:
    return service(request).packs()


@router.post("/credit-checkout", response_model=CreditCheckoutView, dependencies=[Depends(csrf)])
def start_checkout(
    body: CreditCheckoutRequest, request: Request, user: CurrentUser
) -> CreditCheckoutView:
    rate(request, "checkout", 10, user.public_user_id)
    return service(request).start(user.id, body.pack_slug)


@router.get("/credit-purchases/{public_purchase_id}", response_model=CreditPurchaseView)
def purchase_status(
    public_purchase_id: str, request: Request, user: CurrentUser
) -> CreditPurchaseView:
    return service(request).view(user.id, public_purchase_id)


@router.post("/payments/webhooks/stripe")
async def stripe_webhook(request: Request) -> dict[str, str]:
    # No cookie, Origin or CSRF check: Stripe calls this server-to-server and the
    # signature over the exact raw body is the only authentication.
    declared = request.headers.get("content-length", "0")
    if not declared.isdigit() or int(declared) > MAX_WEBHOOK_BYTES:
        raise DomainError("Payment notification too large", 413)
    payload = await request.body()
    if len(payload) > MAX_WEBHOOK_BYTES:
        raise DomainError("Payment notification too large", 413)
    settings = cast(Settings, request.app.state.settings)
    if settings.stripe_webhook_secret is None:
        raise DomainError("Credit purchases are unavailable", 404)
    event = verify_webhook(
        payload, request.headers, settings.stripe_webhook_secret.get_secret_value()
    )
    outcome = await run_in_threadpool(service(request).handle_event, event)
    return {"outcome": outcome}
