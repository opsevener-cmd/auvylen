import logging
import re
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from aevyra_api.accounts import COOKIE, RedisRateLimiter
from aevyra_api.commercial.events import PaymentEventProcessor
from aevyra_api.commercial.fulfillment import SynchronousFulfillment
from aevyra_api.commercial.orders import OrderService
from aevyra_api.commercial.state import DomainError
from aevyra_api.config import Settings
from aevyra_api.credits.purchases import CreditPurchaseService
from aevyra_api.database import DependencyChecks
from aevyra_api.logging import configure_logging, request_id_context
from aevyra_api.payments.mock import MockPaymentProvider
from aevyra_api.payments.stripe_checkout import UrllibStripeClient
from aevyra_api.routes import (
    accounts,
    aesthetic,
    commercial,
    custom_models,
    health,
    native_preview,
    owner,
    photo_check,
    preferences,
    purchases,
    research,
    scoring,
    studies,
)


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()
    configure_logging(config.log_level)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        checks = DependencyChecks(config)
        application.state.checks = checks
        application.state.sessions = checks.sessions
        application.state.settings = config
        application.state.rate_limiter = RedisRateLimiter(checks.redis)
        application.state.credit_registry = scoring.registry
        provider = MockPaymentProvider(secrets.token_bytes(32))
        application.state.mock_provider = provider
        application.state.orders = OrderService(checks.sessions, provider)
        application.state.fulfillment = SynchronousFulfillment(
            checks.sessions, scoring.registry, production=config.api_environment == "production"
        )
        application.state.payment_events = PaymentEventProcessor(
            checks.sessions, application.state.fulfillment
        )
        if config.stripe_checkout_enabled and config.stripe_secret_key and config.stripe_return_url:
            application.state.credit_purchases = CreditPurchaseService(
                checks.sessions,
                UrllibStripeClient(config.stripe_secret_key.get_secret_value()),
                config.stripe_return_url,
            )
        try:
            yield
        finally:
            checks.close()

    application = FastAPI(
        title="Auvylen API",
        version="0.1.0",
        debug=False,
        lifespan=lifespan,
        docs_url=None if config.api_environment == "production" or config.public_pilot else "/docs",
        openapi_url=None
        if config.api_environment == "production" or config.public_pilot
        else "/openapi.json",
        redoc_url=None,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Request-ID", "X-CSRF-Token"],
        expose_headers=["X-Request-ID"],
    )

    @application.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Generate IDs internally instead of trusting caller-controlled log contents.
        request_id = str(uuid4())
        request.state.request_id = request_id
        token = request_id_context.set(request_id)
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = request_id
            if request.url.path.startswith("/api/v1/owner") and response.status_code >= 400:
                from starlette.concurrency import run_in_threadpool

                from aevyra_api.administration import audit

                def record_denial() -> None:
                    try:
                        # Bound unauthenticated audit floods; do not store attacker paths/bodies.
                        request.app.state.rate_limiter.check("owner-audit-failures", 100, 60)
                        with request.app.state.sessions.begin() as session:
                            route = request.scope.get("route")
                            action = getattr(route, "name", "unknown")
                            actor = getattr(request.state, "admin_actor_id", None)
                            if actor is None:
                                try:
                                    actor = (
                                        accounts.account_service(request)
                                        .authenticate(request.cookies.get(COOKIE))
                                        .id
                                    )
                                except DomainError:
                                    pass  # Unknown/expired identity is recorded as anonymous.
                            target = request.path_params.get("public_id", "")
                            if not re.fullmatch(r"(?:usr|batch)_[0-9a-f]{32}", target):
                                target = "owner-api"
                            audit(
                                session,
                                actor,
                                "http." + action,
                                target,
                                outcome="failure",
                                details={"status": response.status_code},
                            )
                    except Exception as exc:
                        logging.getLogger("aevyra.audit").warning(
                            "admin_denial_audit_unavailable",
                            extra={"error_type": type(exc).__name__},
                        )

                await run_in_threadpool(record_denial)
            if request.url.path.startswith(
                (
                    "/api/v1/auth",
                    "/api/v1/account",
                    "/api/v1/redeem",
                    "/api/v1/credit-",
                    "/api/v1/research",
                    "/api/v1/owner",
                )
            ):
                response.headers["Cache-Control"] = "no-store"
            logging.getLogger("aevyra.requests").info(
                "request_completed", extra={"status_code": response.status_code}
            )
            return response
        finally:
            request_id_context.reset(token)

    @application.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logging.getLogger("aevyra.errors").error(
            "unhandled_error",
            extra={"error_type": type(exc).__name__, "request_id": request.state.request_id},
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error"},
            headers={"X-Request-ID": request.state.request_id},
        )

    @application.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail},
            headers={"X-Request-ID": request.state.request_id},
        )

    @application.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Pydantic's default error payload includes rejected input (passwords/codes).
        return JSONResponse(status_code=422, content={"detail": "Invalid request fields"})

    application.include_router(health.router)
    application.include_router(scoring.router)
    application.include_router(commercial.router)
    application.include_router(accounts.router)
    application.include_router(owner.router)
    application.include_router(research.router)
    application.include_router(preferences.router)
    application.include_router(custom_models.router)
    application.include_router(aesthetic.router)
    application.include_router(native_preview.router)
    application.include_router(studies.router)
    application.include_router(photo_check.router)
    application.include_router(purchases.router)
    return application


app = create_app()
