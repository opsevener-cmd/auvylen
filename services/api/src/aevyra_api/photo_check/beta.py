"""Optional enrichment after the existing check has settled. No extra upload or charge."""

import base64
import logging
import threading
from pathlib import Path
from typing import Annotated, Literal

from aevyra_contracts import EngineMetadata
from aevyra_contracts.photo_check import NativeScore, PhotoCheckRequest, PhotoCheckResult
from aevyra_inference.engine import EngineRegistry
from pydantic import BaseModel, ConfigDict, Field

from aevyra_api.config import Settings

logger = logging.getLogger("aevyra.photo_check.beta")
# Limit CPU and peak memory on the small API host, including simultaneous cold starts.
# Shared with the standalone models, so only one local inference runs at a time.
inference_lock = threading.Lock()
Reference = Annotated[str, Field(min_length=3, max_length=200)]


class SourceReview(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    name: Reference
    license: Reference
    terms_url: Reference
    commercial_use_permitted: bool
    subject_consent_reference: Reference
    adult_age_verification: Literal["documented"]
    synthetic: Literal[False] = False


class ReleaseReview(BaseModel):
    """Private evidence for this exact model, separate from the live kill switch."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    model_version: str
    review_reference: Reference
    london: SourceReview
    canada: SourceReview
    synthetic_use_reference: Reference
    encoder_use_reference: Reference
    user_facing_use_approved: bool


def check_release(root: Path, version: str, *, deployed: bool) -> None:
    approved = False
    if deployed:
        from aevyra_inference.aesthetic_checkpoint import rights_failures

        review = ReleaseReview.model_validate_json((root / "release.json").read_bytes())
        approved = (
            review.model_version == version
            and review.user_facing_use_approved
            and not rights_failures(review.london)
            and not rights_failures(review.canada)
        )
    EngineRegistry.check_policy(
        EngineMetadata(
            slug="auvylen-photo-ridge",
            display_name="Auvylen AI score (beta)",
            version=version,
            licensing_status="Private release review required for deployed use",
            provenance="Xenova CLIP ViT-B/32 quantized ONNX, calibrated Ridge on 197 portraits",
            commercial_allowed=approved,
            production_enabled=approved,
            synthetic=False,
        ),
        production=deployed,
    )


def add_beta_scores(settings: Settings, body: PhotoCheckRequest, result: PhotoCheckResult) -> None:
    root = settings.private_model_root / "photo-check-beta"
    enabled = root / "enabled"
    eligible = [p for p in result.photos if p.usable and p.quality_passed]
    if not enabled.is_file():
        logger.info("photo_beta_skipped", extra={"reason": "switched_off"})
        return
    if not eligible or body.self_and_adult_confirmed is not True:
        # Usually a photo below the quality gate or a refusal: explains a missing score.
        logger.info("photo_beta_skipped", extra={"reason": "no_eligible_photo"})
        return

    try:
        with inference_lock:
            if not enabled.is_file():
                logger.info("photo_beta_skipped", extra={"reason": "switched_off"})
                return
            from aevyra_inference.photo_ridge import VERSION, clamp, load_model

            check_release(root, VERSION, deployed=settings.api_environment != "test")
            model = load_model(root)
            predictions = []
            for photo in eligible:
                if not enabled.is_file():
                    return
                # decode_photos already validated every upload. Avoid a second JPEG
                # compression and Gemini's thumbnail resize in CLIP preprocessing.
                original = base64.b64decode(body.photos[photo.index], validate=True)
                raw = model.predict(original)
                predictions.append((photo, raw, NativeScore(version=VERSION, score=clamp(raw))))
            if not enabled.is_file():
                return
            for photo, raw, prediction in predictions:
                photo.native_score = prediction
                logger.info(
                    "photo_beta_scored",
                    extra={"model_version": VERSION, "raw_score": raw, "score": prediction.score},
                )
    except Exception as error:
        # Optional provider boundary, including native runtime errors. Never expose paths,
        # private review details, input data or exception text. Gemini already succeeded.
        logger.warning("photo_beta_unavailable", extra={"error_type": type(error).__name__})
