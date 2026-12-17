"""Owner-reviewed source records for externally collected development portraits."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import AnyHttpUrl, Field, JsonValue, field_validator

from aevyra_contracts.studies import ConsentDigest, Strict, StudyProvenance

PortraitFilename = Annotated[str, Field(max_length=200, pattern=r"\.[jJ][pP](?:[eE])?[gG]$")]
MAX_EXTERNAL_BATCH = 100
MAX_EXTERNAL_REQUEST = 200 * 1024**2
MAX_EXTERNAL_MANIFEST = 1024**2


class ExternalPortraitRow(Strict):
    filename: PortraitFilename
    dataset: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_. -]{0,119}$")
    subject_id: StudyProvenance
    age: int = Field(ge=18, le=2**31 - 1)
    sex: str = Field(min_length=1, max_length=40)
    source_url: AnyHttpUrl
    licence: str = Field(min_length=1, max_length=500)
    attribution: str = Field(min_length=1, max_length=500)
    consent_scope_status: Literal["external_research_allowed"]
    sha256: ConsentDigest
    external_labels: dict[str, JsonValue] = Field(max_length=40)

    @field_validator("source_url")
    @classmethod
    def public_reference(cls, url: AnyHttpUrl) -> AnyHttpUrl:
        if url.username is not None or url.password is not None:
            raise ValueError("Embedded credentials are not allowed")
        return url


class ExternalImportReview(Strict):
    rights_confirmed: Literal[True]
    review_reference: StudyProvenance


class ExternalImportRowResult(Strict):
    filename: str
    status: Literal["imported", "existing", "rejected"]
    photo_id: UUID | None = None
    reason: str | None = None


class ExternalImportResult(Strict):
    batch_id: UUID
    imported: int
    existing: int
    rejected: int
    rows: list[ExternalImportRowResult]


class ExternalImportPreflight(Strict):
    """Server checks passed for an external import; sent before the large upload."""

    ready: Literal[True]
    max_request_bytes: int
    max_files: int
