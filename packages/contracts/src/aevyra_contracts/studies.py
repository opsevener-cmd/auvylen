"""Study collection contracts. Consent is explicit; native labels are always 1–7."""

from datetime import datetime
from typing import Annotated, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class StudyCreate(Strict):
    idempotency_key: UUID
    title: str = Field(min_length=3, max_length=120)
    partition: Literal["development", "holdout"] = "development"
    custodian_public_id: str | None = Field(default=None, max_length=40)
    fixture_only: bool = True
    retention_days: int = Field(default=30, ge=1, le=90)


class ConsentPublish(Strict):
    idempotency_key: UUID
    text_en: str = Field(min_length=100, max_length=12000)
    text_zh: str = Field(min_length=50, max_length=12000)
    contact_en: str = Field(min_length=3, max_length=300)
    contact_zh: str = Field(min_length=3, max_length=300)
    rights_reference: str = Field(min_length=3, max_length=200)


class StudyAction(Strict):
    idempotency_key: UUID
    action: Literal["open", "pause", "close", "rotate_invite", "seal"]
    reason: str = Field(min_length=3, max_length=200)


class InviteResolve(Strict):
    invite_code: str = Field(min_length=32, max_length=120)


class StudyJoin(Strict):
    # Open enrollment (owner decision 2026-12-03): join an OPEN study by its id. The
    # legacy private invitation code is still accepted. Exactly one must be given.
    study_id: UUID | None = None
    invite_code: str | None = Field(default=None, min_length=32, max_length=120)
    consent_id: UUID
    consent_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    role: Literal["contributor", "rater", "custodian"]
    adult_confirmed: Literal[True]
    voluntary: Literal[True]
    understood: Literal[True]
    research_permission: Literal[True]
    fixture_confirmed: bool = False
    # Holdout contributors and raters only: no part in, and not pictured in, earlier studies.
    independence_confirmed: bool = False

    @model_validator(mode="after")
    def one_target(self) -> "StudyJoin":
        if (self.study_id is None) == (self.invite_code is None):
            raise ValueError("Give either study_id or invite_code")
        return self


class MemberReview(Strict):
    idempotency_key: UUID
    approved: bool
    verification_reference: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{2,79}$")


class PhotoUpload(Strict):
    idempotency_key: UUID
    self_portrait: Literal[True]
    adult_confirmed: Literal[True]
    rights_confirmed: Literal[True]
    fixture_confirmed: bool = False
    pose: Literal["frontal", "left", "right", "other"]
    lighting: Literal["diffuse", "side", "low", "other"]


class PhotoReview(Strict):
    idempotency_key: UUID
    approved: bool
    reason: str = Field(min_length=3, max_length=200)


# Five ordered categories, 1 (lowest) to 5 (highest): the aesthetic model's vote scale.
STUDY_RATING_MAX: Final = 5
# V2 holdout campaign floor: distinct verified adult subjects, and independent primary human
# ratings per portrait. A real holdout below either cannot be sealed.
HOLDOUT_TARGET_SUBJECTS: Final = 30
HOLDOUT_MIN_RATERS: Final = 5
# The sealed evaluator refuses larger holdouts, and a seal is permanent.
HOLDOUT_MAX_PORTRAITS: Final = 300


class RatingSubmit(Strict):
    score: int | None = Field(default=None, ge=1, le=STUDY_RATING_MAX, strict=True)
    skip: bool = False


class StudyCommand(Strict):
    idempotency_key: UUID


class ExportCreate(StudyCommand):
    include_adjusted: bool = Field(default=False, strict=True)
    include_ai: bool = Field(default=False, strict=True)
    include_external: bool = Field(default=False, strict=True)
    include_external_human: bool = Field(default=True, strict=True)


StudyProvenance = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_./:@-]{0,79}$")]
ConsentDigest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class StudyAIAnnotation(Strict):
    photo_id: UUID
    rater_id: StudyProvenance
    model_version: StudyProvenance
    protocol_version: StudyProvenance
    score: int = Field(ge=1, le=STUDY_RATING_MAX, strict=True)


class StudyAIImport(StudyCommand):
    annotations: list[StudyAIAnnotation] = Field(min_length=1, max_length=250)
    reviewed_consent_sha256: list[ConsentDigest] = Field(default_factory=list, max_length=250)
    reviewed_external_rights_sha256: list[ConsentDigest] = Field(
        default_factory=list, max_length=250
    )
    review_reference: StudyProvenance
    rights_confirmed: Literal[True]


class StudyAIImportView(Strict):
    accepted: int
    added: int


class StudyExternalHumanRating(Strict):
    photo_id: UUID
    rater_code: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")]
    score: float = Field(strict=True, allow_inf_nan=False)
    scale: str = Field(pattern=r"^(0|[1-9][0-9]{0,2})-[1-9][0-9]{0,2}$")

    @model_validator(mode="after")
    def within_scale(self) -> "StudyExternalHumanRating":
        lower, upper = map(int, self.scale.split("-"))
        if lower >= upper or not lower <= self.score <= upper:
            raise ValueError("Score outside declared scale")
        return self


class StudyExternalHumanImport(StudyCommand):
    # Validate each row independently so malformed rows have individual rejection reasons.
    ratings: list[JsonValue] = Field(min_length=1, max_length=500)
    review_reference: StudyProvenance
    rights_confirmed: Literal[True]
    independent_adult_humans_confirmed: Literal[True]


class StudyExternalHumanRejection(Strict):
    row: int
    reason: Literal[
        "invalid_row",
        "invalid_photo_id",
        "invalid_rater_code",
        "invalid_score",
        "invalid_scale",
        "photo_unavailable",
        "duplicate_row",
    ]


class StudyExternalHumanImportView(Strict):
    imported: int
    updated: int
    rejected: int
    rejections: list[StudyExternalHumanRejection]


class StudyAIPhoto(Strict):
    photo_id: UUID
    consent_sha256: ConsentDigest | None = None
    external_rights_sha256: ConsentDigest | None = None
    dataset: str | None = None
    subject_id: str | None = None


class ConsentView(Strict):
    id: UUID
    version: int
    sha256: str
    text_en: str
    text_zh: str
    contact_en: str
    contact_zh: str
    rights_reference: str
    created_at: datetime


class PhotoView(Strict):
    id: UUID
    source_type: Literal["participant", "external_dataset"] = "participant"
    review: str
    pose: str
    lighting: str
    rating_count: int
    external_human_rating_count: int = 0
    ai_rating_count: int = 0
    # The contributor's receipt code, for the study's manager only.
    member_id: UUID | None = None
    created_at: datetime


class MemberView(Strict):
    id: UUID
    role: str
    approved: bool
    active: bool
    # False once a newer consent version exists that this member has not accepted.
    consent_current: bool = True
    verification_reference: str | None = None


class HoldoutEvaluationState(Strict):
    """Commitment stage and pins only; the aggregate report stays in the custodian's audit."""

    # False when this server refuses evaluation commitments for this study.
    available: bool
    stage: Literal["none", "registered", "approved", "expired", "started", "completed"]
    plan_sha256: str | None = None
    candidate_manifest_sha256: str | None = None
    valid_until: datetime | None = None
    # Audit references are visible only to the custodian.
    approval_id: UUID | None = None
    previous_approval_id: UUID | None = None


class HoldoutProgress(Strict):
    """Counts only: no scores, distributions, identities or photo IDs."""

    target_subjects: int
    target_ratings: int
    custodian_ready: bool
    members_waiting: int
    verified_contributors: int
    verified_raters: int
    portraits_waiting: int
    portraits_approved: int
    # Collected under an earlier consent version, so never sealed or evaluated.
    portraits_superseded: int
    subjects_with_portrait: int
    portraits_complete: int
    subjects_complete: int
    ratings_missing: int
    seal_broken: bool
    evaluation: HoldoutEvaluationState
    earliest_expiry: datetime | None = None


class StudyView(Strict):
    id: UUID
    title: str
    partition: Literal["development", "holdout"]
    status: str
    fixture_only: bool
    retention_days: int
    can_manage: bool
    can_administer: bool
    is_custodian: bool = False
    holdout_progress: HoldoutProgress | None = None
    consent: ConsentView | None
    memberships: list[MemberView]
    members: list[MemberView]
    photos: list[PhotoView]
    seal_sha256: str | None
    revision: int
    photo_count: int
    rating_count: int
    external_human_rating_count: int = 0
    ai_rating_count: int = 0


class AssignmentView(Strict):
    id: UUID
    expires_at: datetime
    not_before: datetime


class ExportView(Strict):
    id: UUID
    status: str
    sha256: str
    images: int
    subjects: int
    expires_at: datetime
