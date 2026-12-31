import base64
import binascii
import hashlib
import hmac
import threading
from typing import Annotated
from uuid import UUID

from aevyra_contracts.photo_check import (
    NativeCheckRequest,
    NativeCheckResult,
    NativeConsentRequest,
    PhotoCheckConsentRequest,
    PhotoCheckRequest,
    PhotoCheckResult,
    PhotoCheckStatus,
    PhotoModel,
)
from fastapi import APIRouter, Depends, Header, Request
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from aevyra_api.accounts import pepper
from aevyra_api.commercial.state import DomainError
from aevyra_api.photo_check.beta import add_beta_scores
from aevyra_api.photo_check.native import NATIVE_MODELS, NativeCheckService
from aevyra_api.photo_check.service import PhotoCheckService, prepare_photo
from aevyra_api.preferences.images import MAX_REQUEST_BYTES, decode_image_bytes
from aevyra_api.routes.accounts import CurrentUser, config, csrf, rate, sessions

router = APIRouter(prefix="/api/v1/photo-check", tags=["photo check"])
# Each call holds up to five decoded photos and waits on Gemini for seconds.
provider_slots = threading.BoundedSemaphore(4)


def service(request: Request) -> PhotoCheckService:
    factory = getattr(request.app.state, "photo_check_provider", None)
    if factory is not None:
        return PhotoCheckService(sessions(request), config(request), factory)
    return PhotoCheckService(sessions(request), config(request))


@router.get("/status", response_model=PhotoCheckStatus)
def status(request: Request, user: CurrentUser) -> PhotoCheckStatus:
    return service(request).status(user.id)


@router.post("/consent", dependencies=[Depends(csrf)])
def consent(body: PhotoCheckConsentRequest, request: Request, user: CurrentUser) -> dict[str, bool]:
    service(request).accept_consent(user.id, body)
    return {"accepted": True}


def decode_photos(body: PhotoCheckRequest) -> list[bytes]:
    photos = []
    for encoded in body.photos:
        try:
            payload = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            raise DomainError("photo_check_invalid_photos", 422) from None
        try:
            photos.append(prepare_photo(payload))
        except DomainError as error:
            raise DomainError("photo_check_invalid_photos", error.status_code) from None
    return photos


async def read_body(request: Request) -> bytes:
    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > MAX_REQUEST_BYTES:
            raise DomainError("photo_check_too_large", 413)
        payload.extend(chunk)
    return bytes(payload)


def request_digest(secret: str, user: UUID, key: UUID, payload: bytes) -> str:
    """Bound to the exact body: a key reused with other photos is simply a new check, so it can
    never return, or add an Auvylen score to, photos that Gemini has not screened."""
    message = b"photo-check-request" + user.bytes + key.bytes + hashlib.sha256(payload).digest()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


@router.post("/analyses", response_model=PhotoCheckResult, dependencies=[Depends(csrf)])
async def analyze(
    request: Request,
    user: CurrentUser,
    idempotency_key: Annotated[UUID | None, Header()] = None,
) -> PhotoCheckResult:
    """An optional Idempotency-Key makes a repeat of the same request safe: it returns the
    first result, without a second Gemini call or charge."""
    data = service(request)
    # Consent and availability are checked before any untrusted photo is read.
    await run_in_threadpool(data.check_submit, user.id)
    await run_in_threadpool(rate, request, "photo-check", 60, user.public_user_id)
    if not provider_slots.acquire(blocking=False):
        raise DomainError("photo_check_busy", 429)
    try:
        payload = await read_body(request)
        try:
            body = PhotoCheckRequest.model_validate_json(payload)
        except ValidationError as error:
            # Own face and 18+ are confirmed on every upload; say so specifically.
            if any(issue["loc"][:1] == ("self_and_adult_confirmed",) for issue in error.errors()):
                raise DomainError("photo_check_confirmation_required", 422) from None
            raise DomainError("photo_check_invalid_photos", 422) from None
        photos = await run_in_threadpool(decode_photos, body)
        key = (
            request_digest(pepper(data.settings), user.id, idempotency_key, payload)
            if idempotency_key is not None
            else None
        )
        result = await run_in_threadpool(
            data.analyze, user.id, photos, body.language, body.roast, key
        )
        await run_in_threadpool(add_beta_scores, data.settings, body, result)
        return result
    finally:
        provider_slots.release()


# Auvylen's own models. Gemini only screens the photos; no quota or Credits are used.
native_slots = threading.BoundedSemaphore(2)


def native_service(request: Request, slug: str) -> NativeCheckService:
    model = NATIVE_MODELS.get(slug)
    if model is None:
        raise DomainError("Not found", 404)
    return NativeCheckService(sessions(request), config(request), model, service(request))


@router.get("/models", response_model=list[PhotoModel])
def models(request: Request, user: CurrentUser) -> list[PhotoModel]:
    """Every entrance, each with its own availability."""
    data = service(request)
    state = data.status(user.id)
    gemini = PhotoModel(
        slug="gemini",
        kind="hosted",
        version=config(request).gemini_model,
        available=state.available,
        reason=state.reason,
        consent_version=state.consent_version,
        consent_required=state.consent_required,
        scale=None,
    )
    return [gemini, *(native_service(request, slug).describe(user.id) for slug in NATIVE_MODELS)]


@router.post("/models/{slug}/consent", dependencies=[Depends(csrf)])
def native_consent(
    slug: str, body: NativeConsentRequest, request: Request, user: CurrentUser
) -> dict[str, bool]:
    native_service(request, slug).accept_consent(user.id, body)
    return {"accepted": True}


def native_payloads(body: NativeCheckRequest) -> list[bytes]:
    payloads = []
    for encoded in body.photos:
        try:
            payload = base64.b64decode(encoded, validate=True)
            decode_image_bytes(payload)  # The existing bounded upload checks.
        except (ValueError, binascii.Error):
            raise DomainError("photo_check_invalid_photos", 422) from None
        except DomainError as error:
            raise DomainError("photo_check_invalid_photos", error.status_code) from None
        payloads.append(payload)
    return payloads


@router.post(
    "/models/{slug}/analyses", response_model=NativeCheckResult, dependencies=[Depends(csrf)]
)
async def native_analyze(slug: str, request: Request, user: CurrentUser) -> NativeCheckResult:
    data = native_service(request, slug)
    # Availability and consent are checked before any untrusted photo is read.
    await run_in_threadpool(data.check_submit, user.id)
    await run_in_threadpool(rate, request, "photo-check-native", 30, user.public_user_id)
    if not native_slots.acquire(blocking=False):
        raise DomainError("photo_check_busy", 429)
    try:
        payload = await read_body(request)
        try:
            body = NativeCheckRequest.model_validate_json(payload)
        except ValidationError as error:
            if any(issue["loc"][:1] == ("self_and_adult_confirmed",) for issue in error.errors()):
                raise DomainError("photo_check_confirmation_required", 422) from None
            raise DomainError("photo_check_invalid_photos", 422) from None
        payloads = await run_in_threadpool(native_payloads, body)
        return await run_in_threadpool(data.analyze, user.id, payloads)
    finally:
        native_slots.release()
