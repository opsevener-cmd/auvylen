"""Private consent collection API. All mutations retain Origin + CSRF enforcement."""

import logging
import re
from typing import BinaryIO
from urllib.parse import unquote
from uuid import UUID

from aevyra_contracts.external_study import (
    MAX_EXTERNAL_BATCH,
    MAX_EXTERNAL_REQUEST,
    ExternalImportPreflight,
    ExternalImportResult,
    ExternalImportReview,
)
from aevyra_contracts.holdout import HoldoutApproval, HoldoutPlanPin
from aevyra_contracts.studies import (
    AssignmentView,
    ConsentPublish,
    ExportCreate,
    ExportView,
    InviteResolve,
    MemberReview,
    PhotoReview,
    PhotoUpload,
    PhotoView,
    RatingSubmit,
    StudyAction,
    StudyAIImport,
    StudyAIImportView,
    StudyAIPhoto,
    StudyCommand,
    StudyCreate,
    StudyExternalHumanImport,
    StudyExternalHumanImportView,
    StudyJoin,
    StudyView,
)
from fastapi import APIRouter, Depends, Request, Response
from pydantic import ValidationError
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import ClientDisconnect

from aevyra_api.accounts import COOKIE
from aevyra_api.commercial.state import DomainError
from aevyra_api.credits.models import User
from aevyra_api.preferences.images import MAX_UPLOAD_BYTES, decode_image_bytes
from aevyra_api.routes.accounts import CurrentUser, config, csrf, current_user, rate, sessions
from aevyra_api.routes.owner import Owner, owner_user
from aevyra_api.routes.preferences import upload_slots
from aevyra_api.studies.ai_annotations import MAX_AI_IMPORT_BYTES, AIImports, require_ai_import
from aevyra_api.studies.exports import Exports
from aevyra_api.studies.external import ExternalImports, filename
from aevyra_api.studies.external_human import MAX_EXTERNAL_HUMAN_BYTES, ExternalHumanImports
from aevyra_api.studies.holdout_control import authorize, preregister
from aevyra_api.studies.models import ConsentVersion, Receipt, StudyAudit
from aevyra_api.studies.service import Studies
from aevyra_api.upload_body import BodyTooLarge, UploadBody

router = APIRouter(prefix="/api/v1/research/studies", tags=["consented research studies"])
import_log = logging.getLogger("aevyra.studies.external_import")
# A refused external import is drained up to this size/time so the status reaches the
# browser; larger or slower bodies are cut off as before (Caddy caps the route at 210 MB).
EARLY_DRAIN_BYTES = 32 * 1024**2
EARLY_DRAIN_SECONDS = 60.0
# DomainError details are fixed server constants; this also excludes anything with data.
SAFE_DETAIL = re.compile(r"[A-Za-z][A-Za-z _]{0,63}")


def service(request: Request) -> Studies:
    return Studies(sessions(request), config(request))


def token(request: Request) -> str:
    return request.cookies.get(COOKIE, "")


@router.get("/status")
def status(request: Request, user: CurrentUser) -> dict[str, bool | int]:
    s = config(request)
    return {
        "enabled": s.study_collection_enabled and s.research_mode,
        "ai_import_enabled": user.role == "owner" and s.study_ai_import_enabled,
        "external_import_enabled": user.role == "owner" and s.study_external_import_enabled,
        "real_collection_enabled": s.study_real_collection_enabled,
        "owner": user.role == "owner",
        "consumer_scoring_enabled": False,
        "export_min_raters": s.study_export_min_raters,
    }


@router.get("", response_model=list[StudyView])
def listing(request: Request, user: CurrentUser) -> list[StudyView]:
    return service(request).list_studies(user.id)


@router.post("", status_code=201, dependencies=[Depends(csrf)])
def create(body: StudyCreate, request: Request, user: Owner) -> dict[str, str]:
    rate(request, "study-admin", 30, user.public_user_id)
    return {"id": str(service(request).create(user.id, token(request), body))}


@router.post("/resolve-invite", response_model=StudyView, dependencies=[Depends(csrf)])
def resolve(body: InviteResolve, request: Request, user: CurrentUser) -> StudyView:
    rate(request, "study-invite", 20, user.public_user_id)
    return service(request).resolve(user.id, body.invite_code)


@router.post("/join", dependencies=[Depends(csrf)])
def join(body: StudyJoin, request: Request, user: CurrentUser) -> dict[str, str]:
    rate(request, "study-join", 30, user.public_user_id)
    return {"member_id": str(service(request).join(user.id, body))}


@router.get("/{study_id}", response_model=StudyView)
def detail(study_id: UUID, request: Request, user: CurrentUser) -> StudyView:
    return service(request).get(user.id, study_id)


@router.post("/{study_id}/consent", dependencies=[Depends(csrf)])
def consent(study_id: UUID, body: ConsentPublish, request: Request, user: Owner) -> dict[str, bool]:
    service(request).publish(user.id, study_id, token(request), body)
    return {"saved": True}


@router.post("/{study_id}/action", dependencies=[Depends(csrf)])
def action(
    study_id: UUID, body: StudyAction, request: Request, user: CurrentUser
) -> dict[str, str | None]:
    rate(request, "study-admin", 60, user.public_user_id)
    value = service(request).action(user.id, study_id, token(request), body)
    return {"value": value}


@router.post("/{study_id}/members/{member_id}/review", dependencies=[Depends(csrf)])
def member_review(
    study_id: UUID, member_id: UUID, body: MemberReview, request: Request, user: CurrentUser
) -> dict[str, bool]:
    service(request).review_member(user.id, study_id, member_id, token(request), body)
    return {"saved": True}


@router.post(
    "/{study_id}/photos", response_model=PhotoView, status_code=201, dependencies=[Depends(csrf)]
)
async def upload(study_id: UUID, request: Request, user: CurrentUser) -> PhotoView:
    data = service(request)
    data.enabled()
    await run_in_threadpool(rate, request, "study-upload", 20, user.public_user_id)
    if request.headers.get("content-type") not in {"image/jpeg", "image/png"}:
        raise DomainError("study_image_format", 415)
    header = request.headers.get("x-upload-metadata", "")
    try:
        if len(header) > 2048:
            raise ValueError("Metadata limit")
        meta = PhotoUpload.model_validate_json(unquote(header, errors="strict"))
    except (ValidationError, UnicodeError, ValueError):
        raise DomainError("study_upload_attestation", 422) from None
    # Confirm membership before accepting/decoding untrusted image bytes.
    await run_in_threadpool(data.check_upload, user.id, study_id, meta)
    if not upload_slots.acquire(blocking=False):
        raise DomainError("study_busy", 429)
    try:
        payload = bytearray()
        async for chunk in request.stream():
            if len(payload) + len(chunk) > MAX_UPLOAD_BYTES:
                raise DomainError("study_image_size", 413)
            payload.extend(chunk)
        decoded = await run_in_threadpool(decode_image_bytes, bytes(payload))
        return await run_in_threadpool(data.upload, user.id, study_id, meta, decoded)
    finally:
        upload_slots.release()


@router.get("/{study_id}/photos/{photo_id}/content")
def review_content(study_id: UUID, photo_id: UUID, request: Request, user: CurrentUser) -> Response:
    return Response(
        service(request).image(user.id, study_id, photo_id=photo_id),
        media_type="image/jpeg",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.post("/{study_id}/photos/{photo_id}/review", dependencies=[Depends(csrf)])
def photo_review(
    study_id: UUID, photo_id: UUID, body: PhotoReview, request: Request, user: CurrentUser
) -> dict[str, bool]:
    data = service(request)
    data.review_photo(user.id, study_id, photo_id, token(request), body)
    return {"saved": True, "cleanup_pending": not body.approved and data.drain(study_id) > 0}


@router.post("/{study_id}/photos/{photo_id}/delete", dependencies=[Depends(csrf)])
def photo_delete(
    study_id: UUID, photo_id: UUID, body: StudyCommand, request: Request, user: CurrentUser
) -> dict[str, bool]:
    data = service(request)
    data.delete_photo(user.id, study_id, photo_id, token(request), body.idempotency_key)
    return {"deleted": True, "cleanup_pending": data.drain(study_id) > 0}


def safe_detail(detail: object) -> str | None:
    return detail if isinstance(detail, str) and SAFE_DETAIL.fullmatch(detail) else None


def admit_external(request: Request, study_id: UUID) -> User:
    """Every check the import needs before its body is read (same order as the dependencies)."""
    csrf(request)
    user = owner_user(request, current_user(request))
    ExternalImports(service(request)).authorize(user.id, study_id, token(request))
    rate(request, "study-external-import", 15, user.public_user_id)
    return user


@router.post(
    "/{study_id}/external-imports/preflight",
    response_model=ExternalImportPreflight,
    dependencies=[Depends(csrf)],
)
def external_import_preflight(
    study_id: UUID, request: Request, user: Owner
) -> ExternalImportPreflight:
    """Lets the client surface sign-in/permission/state errors before sending a large batch."""
    try:
        rate(request, "study-external-preflight", 30, user.public_user_id)
        ExternalImports(service(request)).authorize(user.id, study_id, token(request))
    except DomainError as error:
        import_log.info(
            "study_external_import_preflight",
            extra={"status_code": error.status_code, "detail": safe_detail(error.detail)},
        )
        raise
    import_log.info("study_external_import_preflight", extra={"status_code": 200})
    return ExternalImportPreflight(
        ready=True, max_request_bytes=MAX_EXTERNAL_REQUEST, max_files=MAX_EXTERNAL_BATCH
    )


def _log_external(
    event: str, body: UploadBody, *, status: int | None = None, **extra: object
) -> None:
    import_log.info(
        event,
        extra={"status_code": status, "received_bytes": body.received, **extra},
    )


async def _refuse_external(body: UploadBody, error: Exception, stage: str) -> None:
    """Drain a refused upload (bounded) so the client receives the status, then log it."""
    drained = await body.discard(EARLY_DRAIN_BYTES, EARLY_DRAIN_SECONDS)
    status = error.status_code if isinstance(error, DomainError) else 500
    detail = error.detail if isinstance(error, DomainError) else None
    _log_external(
        "study_external_import_refused",
        body,
        status=status,
        stage=stage,
        drained=drained,
        detail=safe_detail(detail),
        error_type=type(error).__name__,
    )


@router.post("/{study_id}/external-imports", response_model=ExternalImportResult)
async def import_external(study_id: UUID, request: Request) -> ExternalImportResult:
    body = UploadBody(request, MAX_EXTERNAL_REQUEST)
    try:
        user = await run_in_threadpool(admit_external, request, study_id)
        if request.headers.get("content-type", "").split(";", 1)[0].lower() != (
            "multipart/form-data"
        ):
            raise DomainError("study_external_payload", 415)
        if not upload_slots.acquire(blocking=False):
            raise DomainError("study_busy", 429)
    except Exception as error:
        await _refuse_external(body, error, "admission")
        raise
    _log_external("study_external_import_admitted", body)
    try:
        importer = ExternalImports(service(request))
        auth = (user.id, study_id, token(request))
        try:
            form = await MultiPartParser(
                request.headers,
                body.chunks(),
                max_files=MAX_EXTERNAL_BATCH + 1,
                max_fields=1,
                max_part_size=2048,
            ).parse()
        except BodyTooLarge:
            too_large = DomainError("study_external_size", 413)
            await _refuse_external(body, too_large, "transfer")
            raise too_large from None
        except MultiPartException:
            malformed = DomainError("study_external_payload", 422)
            await _refuse_external(body, malformed, "transfer")
            raise malformed from None
        except ClientDisconnect:
            _log_external("study_external_import_client_disconnected", body, stage="transfer")
            raise DomainError("study_external_disconnected", 400) from None
        _log_external("study_external_import_received", body)
        try:
            review_value = form.get("review")
            if not isinstance(review_value, str):
                raise DomainError("study_external_review", 422)
            try:
                review = ExternalImportReview.model_validate_json(review_value)
            except ValidationError:
                raise DomainError("study_external_review", 422) from None
            manifest: tuple[str, BinaryIO] | None = None
            archive: BinaryIO | None = None
            pictures: dict[str, BinaryIO] = {}
            for key, value in form.multi_items():
                if key == "review":
                    continue
                if not isinstance(value, UploadFile):
                    raise DomainError("study_external_payload", 422)
                name = filename(value.filename)
                if name is None:
                    raise DomainError("study_external_payload", 422)
                file = value.file
                if key == "manifest" and manifest is None:
                    manifest = (name, file)
                elif key == "archive" and archive is None and name.lower().endswith(".zip"):
                    archive = file
                elif key == "photos" and name not in pictures:
                    pictures[name] = file
                else:
                    raise DomainError("study_external_payload", 422)
            if (archive is not None and pictures) or (
                archive is None and (not pictures or not manifest)
            ):
                raise DomainError("study_external_payload", 422)
            result = await run_in_threadpool(
                importer.save, *auth, review, pictures, archive, manifest
            )
        except Exception as error:
            await _refuse_external(body, error, "import")
            raise
        finally:
            await form.close()
    finally:
        upload_slots.release()
    _log_external(
        "study_external_import_completed",
        body,
        status=200,
        detail=f"imported={result.imported},existing={result.existing},rejected={result.rejected}",
    )
    return result


@router.get(
    "/{study_id}/ai-annotations/photos",
    response_model=list[StudyAIPhoto],
    response_model_exclude_none=True,
)
def ai_inventory(study_id: UUID, request: Request, user: Owner) -> list[StudyAIPhoto]:
    rate(request, "study-ai-import", 30, user.public_user_id)
    return AIImports(service(request)).inventory(user.id, study_id, token(request))


@router.post(
    "/{study_id}/ai-annotations",
    response_model=StudyAIImportView,
    dependencies=[Depends(csrf)],
)
async def import_ai(study_id: UUID, request: Request, user: Owner) -> StudyAIImportView:
    data = service(request)
    require_ai_import(data)
    await run_in_threadpool(rate, request, "study-ai-import", 30, user.public_user_id)
    if request.headers.get("content-type", "").split(";", 1)[0].strip() != "application/json":
        raise DomainError("study_ai_invalid_payload", 415)
    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > MAX_AI_IMPORT_BYTES:
            raise DomainError("study_ai_payload_size", 413)
        payload.extend(chunk)
    try:
        body = StudyAIImport.model_validate_json(payload)
    except ValidationError:
        raise DomainError("study_ai_invalid_payload", 422) from None
    return await run_in_threadpool(AIImports(data).save, user.id, study_id, token(request), body)


@router.post(
    "/{study_id}/external-human-ratings",
    response_model=StudyExternalHumanImportView,
    dependencies=[Depends(csrf)],
)
async def import_external_human(
    study_id: UUID, request: Request, user: Owner
) -> StudyExternalHumanImportView:
    data = service(request)
    require_ai_import(data)
    await run_in_threadpool(rate, request, "study-external-human-import", 30, user.public_user_id)
    if request.headers.get("content-type", "").split(";", 1)[0].strip() != "application/json":
        raise DomainError("study_external_human_payload", 415)
    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > MAX_EXTERNAL_HUMAN_BYTES:
            raise DomainError("study_external_human_size", 413)
        payload.extend(chunk)
    try:
        body = StudyExternalHumanImport.model_validate_json(payload)
    except ValidationError:
        raise DomainError("study_external_human_payload", 422) from None
    return await run_in_threadpool(
        ExternalHumanImports(data).save, user.id, study_id, token(request), body
    )


@router.post(
    "/{study_id}/assignments", response_model=AssignmentView | None, dependencies=[Depends(csrf)]
)
def assign(
    study_id: UUID, body: StudyCommand, request: Request, user: CurrentUser
) -> AssignmentView | None:
    rate(request, "study-rating", 120, user.public_user_id)
    return service(request).assignment(user.id, study_id)


@router.get("/{study_id}/assignments/{assignment_id}/content")
def assignment_content(
    study_id: UUID, assignment_id: UUID, request: Request, user: CurrentUser
) -> Response:
    return Response(
        service(request).image(user.id, study_id, assignment_id=assignment_id),
        media_type="image/jpeg",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.post(
    "/{study_id}/assignments/{assignment_id}/view",
    response_model=AssignmentView,
    dependencies=[Depends(csrf)],
)
def viewed(
    study_id: UUID, assignment_id: UUID, body: StudyCommand, request: Request, user: CurrentUser
) -> AssignmentView:
    return service(request).viewed(user.id, study_id, assignment_id)


@router.post("/{study_id}/assignments/{assignment_id}/rating", dependencies=[Depends(csrf)])
def rating(
    study_id: UUID, assignment_id: UUID, body: RatingSubmit, request: Request, user: CurrentUser
) -> dict[str, bool]:
    service(request).save_rating(user.id, study_id, assignment_id, body)
    return {"saved": True}


@router.post("/{study_id}/withdraw", dependencies=[Depends(csrf)])
def withdraw(
    study_id: UUID, body: StudyCommand, request: Request, user: CurrentUser
) -> dict[str, bool]:
    rate(request, "study-withdraw", 30, user.public_user_id)
    data = service(request)
    data.withdraw(user.id, study_id, body.idempotency_key)
    return {"withdrawn": True, "cleanup_pending": data.drain(study_id) > 0}


@router.get("/{study_id}/receipts")
def receipts(study_id: UUID, request: Request, user: CurrentUser) -> list[dict[str, object]]:
    # Receipts/withdrawal remain readable after collection is switched off.
    data = service(request)
    with sessions(request)() as session:
        study = data.study(session, study_id)
        own = data.memberships(session, study, user)
        if not own:
            raise DomainError("study_not_found", 404)
        return [
            {
                "id": str(r.id),
                "role": next(m.role for m in own if m.id == r.member_id),
                "accepted_at": r.created_at.isoformat(),
                "consent": {
                    "study_id": str(study.id),
                    "partition": study.partition,
                    "fixture_only": study.fixture_only,
                    "retention_days": study.retention_days,
                    "version": c.version,
                    **{
                        k: getattr(c, k)
                        for k in (
                            "sha256",
                            "text_en",
                            "text_zh",
                            "contact_en",
                            "contact_zh",
                            "rights_reference",
                        )
                    },
                },
            }
            for r, c in session.execute(
                select(Receipt, ConsentVersion)
                .join(ConsentVersion, Receipt.consent_id == ConsentVersion.id)
                .where(Receipt.member_id.in_([m.id for m in own]))
            )
        ]


@router.get("/{study_id}/quality")
def quality(study_id: UUID, request: Request, user: CurrentUser) -> list[dict[str, object]]:
    return service(request).quality(user.id, study_id)


@router.get("/{study_id}/audit")
def study_audit(study_id: UUID, request: Request, user: CurrentUser) -> list[dict[str, object]]:
    data = service(request)
    data.enabled()
    with sessions(request)() as session:
        study = data.study(session, study_id)
        data.manager(session, study, user)
        return [
            {
                "id": str(row.id),
                "action": row.action,
                "actor_ref": row.actor_ref,
                "created_at": row.created_at.isoformat(),
                "details": row.details,
            }
            for row in session.scalars(
                select(StudyAudit)
                .where(StudyAudit.study_id == study.id)
                .order_by(StudyAudit.created_at.desc())
                .limit(100)
            )
        ]


@router.post(
    "/{study_id}/exports", response_model=ExportView, status_code=201, dependencies=[Depends(csrf)]
)
def export(study_id: UUID, body: ExportCreate, request: Request, user: Owner) -> ExportView:
    rate(request, "study-export", 10, user.public_user_id)
    return Exports(service(request)).create(
        user.id,
        study_id,
        token(request),
        body.idempotency_key,
        include_adjusted=body.include_adjusted,
        include_ai=body.include_ai,
        include_external=body.include_external,
        include_external_human=body.include_external_human,
    )


@router.get("/{study_id}/exports/{export_id}", response_model=ExportView)
def export_status(study_id: UUID, export_id: UUID, request: Request, user: Owner) -> ExportView:
    return Exports(service(request)).info(user.id, study_id, export_id)


@router.get("/{study_id}/exports/{export_id}/content")
def download(study_id: UUID, export_id: UUID, request: Request, user: Owner) -> Response:
    payload = Exports(service(request)).read(user.id, study_id, export_id)
    return Response(
        payload,
        media_type="application/zip",
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": f'attachment; filename="auvylen-development-{export_id}.zip"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/{study_id}/holdout-evaluation/plan", dependencies=[Depends(csrf)])
def holdout_plan(
    study_id: UUID, body: HoldoutPlanPin, request: Request, user: CurrentUser
) -> dict[str, bool]:
    rate(request, "holdout-evaluation-approval", 10, user.public_user_id)
    preregister(service(request), user.id, study_id, token(request), body)
    return {"saved": True}


@router.post("/{study_id}/holdout-evaluation/approve", dependencies=[Depends(csrf)])
def holdout_approve(
    study_id: UUID, body: HoldoutApproval, request: Request, user: CurrentUser
) -> dict[str, bool]:
    rate(request, "holdout-evaluation-approval", 10, user.public_user_id)
    authorize(service(request), user.id, study_id, token(request), body)
    return {"saved": True}


@router.post("/{study_id}/holdout-evaluation/renew", dependencies=[Depends(csrf)])
def holdout_renew(
    study_id: UUID, body: HoldoutApproval, request: Request, user: CurrentUser
) -> dict[str, bool]:
    rate(request, "holdout-evaluation-approval", 10, user.public_user_id)
    authorize(service(request), user.id, study_id, token(request), body, renew=True)
    return {"saved": True}
