"""Auvylen's own models: own switch and consent. Gemini screens each photo first (owner
decision 2026-12-24); only photos it does not refuse are scored, and only by our model.

A later model (V2) is one more entry in NATIVE_MODELS. It brings its own version, private
directory, release review and score range, and it inherits the screening and every check below.
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from uuid import UUID

from aevyra_contracts.photo_check import (
    MAX_PHOTOS,
    NATIVE_CONSENT_VERSION,
    ModelAvailability,
    NativeCheckPhoto,
    NativeCheckResult,
    NativeConsentRequest,
    PhotoModel,
)
from aevyra_inference.engine import EnginePolicyError
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from aevyra_api.commercial.models import now
from aevyra_api.commercial.state import DomainError
from aevyra_api.config import Settings
from aevyra_api.photo_check.beta import check_release, inference_lock
from aevyra_api.photo_check.models import PhotoCheckConsent
from aevyra_api.photo_check.service import PhotoCheckService, prepare_photo

logger = logging.getLogger("aevyra.photo_check.native")


class Predictor(Protocol):
    def predict(self, payload: bytes) -> float: ...


@dataclass(frozen=True)
class NativeModel:
    slug: str
    version: str
    scale: tuple[int, int]
    directory: str
    files: tuple[str, ...]
    check_release: Callable[[Path, bool], None]
    load: Callable[[Path], Predictor]

    def root(self, settings: Settings) -> Path:
        return settings.private_model_root / self.directory

    def switch(self, settings: Settings) -> Path:
        """Separate from "enabled", which adds the score to the Gemini check."""
        return self.root(settings) / "standalone-enabled"


V1_VERSION = "clip-b32-q8-ridge-all197-v1"


def _load_v1(root: Path) -> Predictor:
    from aevyra_inference.photo_ridge import load_model  # numpy/ONNX only when needed.

    return load_model(root)


V1 = NativeModel(
    slug="auvylen-v1",
    version=V1_VERSION,
    scale=(1, 7),
    directory="photo-check-beta",
    files=("model_ridge_clip_calibrated_all197.npz", "vision_model_quantized.onnx"),
    check_release=lambda root, deployed: check_release(root, V1_VERSION, deployed=deployed),
    load=_load_v1,
)
NATIVE_MODELS = {V1.slug: V1}


class NativeCheckService:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        settings: Settings,
        model: NativeModel,
        screener: PhotoCheckService,
    ) -> None:
        self.sessions, self.settings, self.model = sessions, settings, model
        self.screener = screener

    def availability(self) -> ModelAvailability:
        root = self.model.root(self.settings)
        if not self.model.switch(self.settings).is_file():
            return "disabled"
        if not all((root / name).is_file() for name in self.model.files):
            return "not_installed"
        try:
            self.model.check_release(root, self.settings.api_environment != "test")
        except (OSError, ValidationError, EnginePolicyError):
            return "not_approved"
        if self.screener.configuration() != "ready":
            return "screening_unavailable"
        with self.sessions() as session:
            if self.screener.paused(session, self.screener.today()):
                return "paused"
        return "ready"

    def consented(self, session: Session, user: UUID) -> bool:
        return (
            session.scalar(
                select(PhotoCheckConsent.id).where(
                    PhotoCheckConsent.user_id == user,
                    PhotoCheckConsent.consent_version == NATIVE_CONSENT_VERSION,
                )
            )
            is not None
        )

    def describe(self, user: UUID) -> PhotoModel:
        reason = self.availability()
        with self.sessions() as session:
            consented = self.consented(session, user)
        return PhotoModel(
            slug=self.model.slug,
            kind="native",
            version=self.model.version,
            available=reason == "ready",
            reason=reason,
            consent_version=NATIVE_CONSENT_VERSION,
            consent_required=not consented,
            scale=self.model.scale,
        )

    def accept_consent(self, user: UUID, body: NativeConsentRequest) -> None:
        self.require_ready()
        try:
            with self.sessions.begin() as session:
                if not self.consented(session, user):
                    session.add(
                        PhotoCheckConsent(
                            user_id=user,
                            consent_version=body.consent_version,
                            adult_confirmed=body.adult_confirmed,
                            processing_accepted=body.processing_accepted,
                        )
                    )
        except IntegrityError:
            return  # A concurrent request recorded the same consent.

    def require_ready(self) -> None:
        if self.availability() != "ready":
            raise DomainError("native_check_unavailable", 503)

    def check_submit(self, user: UUID) -> None:
        """Availability and consent, before any photo is read."""
        self.require_ready()
        with self.sessions() as session:
            if not self.consented(session, user):
                raise DomainError("native_check_consent_required", 403)

    def analyze(self, user: UUID, payloads: Sequence[bytes]) -> NativeCheckResult:
        """Validated uploads only. Our server stores neither the photos nor the scores."""
        if not 1 <= len(payloads) <= MAX_PHOTOS:
            raise DomainError("photo_check_invalid_photos", 422)
        self.check_submit(user)
        low, high = self.model.scale
        photos: list[NativeCheckPhoto] = []
        try:
            # Before the local lock, so a slow Gemini reply does not block other work.
            refusals = self.screener.screen(user, [prepare_photo(item) for item in payloads])
            self.require_ready()
            with inference_lock:
                predictor: Predictor | None = None
                for index, (payload, refusal) in enumerate(zip(payloads, refusals, strict=True)):
                    score = raw = None
                    if refusal is None:
                        predictor = predictor or self.model.load(self.model.root(self.settings))
                        raw = float(predictor.predict(payload))
                        score = min(float(high), max(float(low), raw))
                        if score != score:  # NaN
                            raise ValueError("Invalid prediction")
                    photos.append(
                        NativeCheckPhoto(
                            index=index, refusal_reason=refusal, score=score, raw_score=raw
                        )
                    )
        except DomainError as error:
            if error.detail.startswith("native_check_"):
                raise
            paused = error.detail == "photo_check_paused"
            raise DomainError(
                "native_check_paused" if paused else "native_check_failed", 503
            ) from None
        except Exception as error:
            # One failure withholds every score. Never log the photo, user or error text.
            logger.warning(
                "native_check_failed",
                extra={"model_version": self.model.version, "error_type": type(error).__name__},
            )
            raise DomainError("native_check_failed", 503) from None
        self.require_ready()  # Switched off while running: withhold the result.
        scored = sum(photo.score is not None for photo in photos)
        logger.info(
            "native_check_completed",
            extra={
                "model_version": self.model.version,
                "scored": scored,
                "refused": len(photos) - scored,
            },
        )
        return NativeCheckResult(
            model=self.model.slug,
            version=self.model.version,
            scale=self.model.scale,
            created_at=now(),
            photos=photos,
        )
